#!/usr/bin/env python3
"""Prüf-Makros eines Projekts: Zustand, Vorlagen, Speichern und Agenten-Prompt.

Die drei Shell-Prüfstufen stehen in ``.vibe/project.env`` als ``VERIFY_QUICK``,
``VERIFY_PACKAGE`` und ``VERIFY_FULL``; hinzu kommt ``VERIFY_TESTS`` mit durch
Leerzeichen getrennten Testverzeichnissen bzw. Spezifikationen (kein
Shell-Befehl). Dieses Modul ist die gemeinsame Quelle für CLI und Dashboard:
Es liest und schreibt ausschließlich diese Schlüssel, erhält alle übrigen
Zeilen der Datei und liefert dieselbe Bewertung (``missing``/``todo``/``valid``)
an jede Oberfläche.

Die höheren Stufen rufen die niedrigeren über ``eval "$VERIFY_QUICK"`` bzw.
``eval "$VERIFY_PACKAGE"`` auf, statt deren Befehle zu duplizieren.
"""

import glob
import os
import re

from vibe import vibe_storage

SCRIPT_KEYS = ("quick", "package", "full", "tests")
ENV_KEYS = {
    "quick": "VERIFY_QUICK",
    "package": "VERIFY_PACKAGE",
    "full": "VERIFY_FULL",
    "tests": "VERIFY_TESTS",
}
PLACEHOLDER_MESSAGE_DE = (
    "Dieser Befehl prüft nichts (Platzhalter). "
    "Bitte einen echten Test- oder Build-Befehl eintragen."
)
PLACEHOLDER_MESSAGE_EN = (
    "This command checks nothing (placeholder). Enter a real test or build command."
)

# Kurzbeschreibung je Stufe für Oberfläche und Prompt.
BASELINES = {
    "quick": (
        "Sekunden bis wenige Minuten: Lint, Format, Typprüfung und Unit-Tests. "
        "Kein Netzwerk, keine schweren Dienste."
    ),
    "package": (
        "Quick plus das Lieferergebnis bauen (Artefakt, Bundle, Image) und auf "
        "Gültigkeit prüfen; optional ein Smoke-Test."
    ),
    "full": (
        "Package plus langsame Prüfungen: Integration, E2E, Sicherheits- und "
        "Abhängigkeits-Audit, Coverage. Für Vorabgabe oder CI."
    ),
    "tests": (
        "Durch Leerzeichen getrennte Testverzeichnisse bzw. Spezifikationen "
        "für den Vollmodus (z. B. tests/unit tests/browser); kein Shell-Befehl."
    ),
}

# Markerdateien in Prüfreihenfolge; "*.csproj" wird als Glob behandelt.
TYPE_MARKERS = (
    ("pubspec.yaml", "flutter"),
    ("package.json", "web"),
    ("pyproject.toml", "python"),
    ("pom.xml", "java-maven"),
    # Vor dem Wrapper: gradlew liegt auch in jedem reinen Java-Gradle-Projekt.
    # Android-Projekte tragen TYPE=android in project.env und gewinnen ohnehin.
    ("build.gradle", "java-gradle"),
    ("gradlew", "android"),
    ("go.mod", "go"),
    ("Cargo.toml", "rust"),
    ("*.csproj", "dotnet"),
    ("composer.json", "php"),
    ("docker-compose.yml", "docker"),
    ("compose.yaml", "docker"),
    ("Dockerfile", "docker"),
)

# Nur diese Projekteinstellungen gehen an den Agenten; Tokens und Zugangsdaten
# bleiben ausdrücklich draußen.
SAFE_SETTINGS = ("TYPE", "SANDBOX", "SANDBOX_TOOLS", "TESTER", "REVIEWER", "GATE_OVERRIDE")

_EMPTY_DEFAULTS = {"quick": "", "package": "", "full": "", "tests": ""}
_TYPE_DEFAULTS = {
    "web": {
        "quick": "npm run lint && npm test",
        "package": 'eval "$VERIFY_QUICK" && npm run build',
        "full": ('eval "$VERIFY_PACKAGE" && npm run test:e2e --if-present && npm audit --omit=dev'),
    },
    "python": {
        "quick": "python3 -m ruff check . && python3 -m mypy . && python3 -m pytest -q",
        "package": 'eval "$VERIFY_QUICK" && python3 -m build',
        "full": (
            'eval "$VERIFY_PACKAGE" && python3 -m pytest tests/integration -q '
            "&& python3 -m pip-audit"
        ),
    },
    "java-maven": {
        "quick": "mvn -q test",
        "package": 'eval "$VERIFY_QUICK" && mvn -q -DskipTests package',
        "full": 'eval "$VERIFY_PACKAGE" && mvn -q verify',
    },
    "java-gradle": {
        "quick": "./gradlew check",
        "package": 'eval "$VERIFY_QUICK" && ./gradlew assemble',
        "full": 'eval "$VERIFY_PACKAGE" && ./gradlew integrationTest',
    },
    "go": {
        "quick": "go vet ./... && go test ./...",
        "package": 'eval "$VERIFY_QUICK" && go build ./...',
        "full": ('eval "$VERIFY_PACKAGE" && go test -race -cover ./... && govulncheck ./...'),
    },
    "rust": {
        "quick": "cargo fmt --check && cargo clippy -- -D warnings && cargo test",
        "package": 'eval "$VERIFY_QUICK" && cargo build --release',
        "full": 'eval "$VERIFY_PACKAGE" && cargo test --all-features && cargo audit',
    },
    "dotnet": {
        "quick": "dotnet test",
        "package": 'eval "$VERIFY_QUICK" && dotnet build -c Release',
        "full": 'eval "$VERIFY_PACKAGE" && dotnet test -c Release',
    },
    "php": {
        "quick": "composer validate --no-check-publish && vendor/bin/phpunit",
        "package": ('eval "$VERIFY_QUICK" && composer install --no-dev --optimize-autoloader'),
        "full": ('eval "$VERIFY_PACKAGE" && vendor/bin/phpunit --coverage-text && composer audit'),
    },
    "docker": {
        "quick": "docker compose config -q",
        "package": 'eval "$VERIFY_QUICK" && docker build -t vibe-verify .',
        "full": 'eval "$VERIFY_PACKAGE" && docker run --rm vibe-verify --version',
    },
    "android": {
        "quick": "./gradlew lint test",
        "package": 'eval "$VERIFY_QUICK" && ./gradlew assembleDebug',
        "full": 'eval "$VERIFY_PACKAGE" && ./gradlew connectedCheck',
    },
    "flutter": {
        "quick": "flutter analyze && flutter test",
        "package": 'eval "$VERIFY_QUICK" && flutter build apk --debug',
        "full": 'eval "$VERIFY_PACKAGE" && flutter test integration_test',
    },
}

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_FENCE = re.compile(r"^\s*(```|~~~)[^\n]*\n(.*?)(?:^\s*\1\s*$)", re.MULTILINE | re.DOTALL)


def quote_value(value):
    """Shell-sichere Schreibform: einfache Anführungszeichen, ``'`` maskiert.

    ``project.env`` wird von bash geladen. Einfache Anführungszeichen erhalten
    ``$``, ``"`` und Backticks unverändert, damit ``eval "$VERIFY_QUICK"`` erst
    beim Ausführen und nicht schon beim Laden expandiert. Eingebettete ``'``
    werden als ``'\\''`` geschrieben (gültige Shell-Verkettung).
    """
    return "'" + str(value).replace("'", "'\\''") + "'"


def unquote_value(value):
    """Kehrt die Maskierung von :func:`quote_value` für die Anzeige um."""
    return str(value or "").replace("'\\''", "'")


def _check_key(key):
    if key not in SCRIPT_KEYS:
        raise ValueError(
            "Unbekannte Prüfstufe: " + str(key) + " (erlaubt: " + ", ".join(SCRIPT_KEYS) + ")"
        )
    return key


def _env_path(project):
    return os.path.join(str(project), ".vibe", "project.env")


def _read_env(project):
    return vibe_storage.read_env_file(_env_path(project))


def status(value):
    """Bewertung eines Prüf-Makros: ``missing``, ``todo`` oder ``valid``."""
    text = str(value or "").strip()
    if not text:
        return "missing"
    if is_placeholder(text):
        return "todo"
    return "valid"


def is_placeholder(value):
    """True, wenn ``value`` gesetzt ist und den exakten Marker ``TODO`` trägt.

    Die Erkennung ist bewusst case-sensitiv und leerwertfrei: Ein No-op wie
    ``true`` und ein Befehl wie ``npm run todo:check`` bleiben gültig.
    """
    text = str(value or "").strip()
    return bool(text) and "TODO" in text


def placeholder_keys(scripts):
    """Stufen mit TODO-Platzhalter in der Reihenfolge ``SCRIPT_KEYS``."""
    scripts = scripts or {}
    return [key for key in SCRIPT_KEYS if is_placeholder(scripts.get(key, ""))]


def validate(value, key="quick"):
    """Liefert ``None`` für ein brauchbares Makro, sonst eine deutsche Meldung."""
    state = status(value)
    if state == "valid":
        return None
    if key == "tests":
        if state == "missing":
            return "Die Testangabe darf nicht leer sein."
        return "Die Testangabe enthält noch einen TODO-Platzhalter."
    if state == "missing":
        return "Der Prüfbefehl darf nicht leer sein."
    return PLACEHOLDER_MESSAGE_DE


def normalize(value, key="quick"):
    """Vereinheitlicht mehrzeilige Eingaben auf eine Zeile für ``project.env``.

    ``VERIFY_TESTS`` listet durch Leerzeichen getrennte Testverzeichnisse bzw.
    Spezifikationen; alle Whitespace-Zeichen werden zu einzelnen Leerzeichen
    zusammengezogen. Für die Befehlsstufen entfallen leere Zeilen; die übrigen
    Zeilen werden mit ``&&`` verbunden, damit ein mehrzeiliger Editor einen
    einzigen, gültigen Shell-Befehl ergibt. Endet eine Zeile bereits mit einem
    Operator (``&&``, ``||``, ``|``, ``;``), wird sie ohne zusätzliches ``&&``
    fortgesetzt.
    """
    if key == "tests":
        return " ".join(str(value or "").split())
    lines = [line.strip() for line in str(value or "").splitlines() if line.strip()]
    result = ""
    for line in lines:
        if not result:
            result = line
        elif result.endswith(("&&", "||", "|", ";")):
            result += " " + line
        else:
            result += " && " + line
    return result


def detect(project):
    """Erkennt den Projekttyp: ``{"type", "marker", "source"}``.

    Eine ausdrückliche ``TYPE``-Zeile in ``project.env`` hat Vorrang, sofern sie
    kein Platzhalter (``generic``/``rebuild``) ist. Sonst zählt die erste
    gefundene Markerdatei; ohne Treffer bleibt der Typ unbekannt.
    """
    project = str(project)
    explicit = (_read_env(project).get("TYPE") or "").strip()
    if explicit and explicit not in ("generic", "rebuild"):
        return {"type": explicit, "marker": None, "source": "env"}
    for marker, project_type in TYPE_MARKERS:
        if marker.startswith("*."):
            found = sorted(glob.glob(os.path.join(project, marker)))
            if found:
                return {
                    "type": project_type,
                    "marker": os.path.basename(found[0]),
                    "source": "marker",
                }
            continue
        if os.path.exists(os.path.join(project, marker)):
            return {"type": project_type, "marker": marker, "source": "marker"}
    return {"type": "generic", "marker": None, "source": "unknown"}


def defaults(project_type):
    """Vorschlag je Stufe für einen Projekttyp; unbekannte Typen bleiben leer."""
    values = _TYPE_DEFAULTS.get(str(project_type or ""), _EMPTY_DEFAULTS)
    return {key: values.get(key, "") for key in SCRIPT_KEYS}


def package_check(scripts):
    """Kernregel der Abschlussschranke für die Paketprüfung.

    True, wenn mindestens ``VERIFY_PACKAGE`` oder ``VERIFY_FULL`` gesetzt ist
    und keine der beiden Stufen ein ``TODO``-Platzhalter ist; ``VERIFY_QUICK``
    bleibt außen vor. ``preflight_errors`` nutzt dieselbe Kernregel, meldet
    Platzhalter zusätzlich auf jeder Stufe inklusive ``VERIFY_QUICK`` und
    berechnet die Präsenzmeldung selbst.
    """
    package = str(scripts.get("package") or "")
    full = str(scripts.get("full") or "")
    if not (package.strip() or full.strip()):
        return False
    return not is_placeholder(package) and not is_placeholder(full)


def tests_check(scripts):
    """Pflichtregel für ``VERIFY_TESTS`` – dieselbe wie in ``preflight_errors``.

    Ein leerer Wert oder ein ``TODO``-Platzhalter lässt die Warnung stehen.
    ``scripts`` ordnet die Stufen ihren Werten zu.
    """
    value = str(scripts.get("tests") or "")
    return status(value) == "valid"


def read_scripts(project):
    """Aktuelle Werte der vier Prüf-Makros aus ``project.env``."""
    env = _read_env(project)
    return {key: unquote_value(env.get(ENV_KEYS[key], "")) for key in SCRIPT_KEYS}


def view(project):
    """Oberflächenform des Prüfstatus für ein Projekt."""
    detected = detect(project)
    scripts = read_scripts(project)
    rows = {
        key: {
            "key": ENV_KEYS[key],
            "value": scripts[key],
            "status": status(scripts[key]),
        }
        for key in SCRIPT_KEYS
    }
    package_ok = package_check(scripts)
    tests_ok = tests_check(scripts)
    return {
        "detected_type": detected["type"],
        "detected_marker": detected["marker"],
        "detected_source": detected["source"],
        "defaults": defaults(detected["type"]),
        "scripts": rows,
        "placeholders": placeholder_keys(scripts),
        "package_ok": package_ok,
        "tests_ok": tests_ok,
        "warning": not (package_ok and tests_ok),
    }


def _write_key(path, key, value):
    snapshot = vibe_storage.read_snapshot(path)
    if not snapshot.exists:
        raise ValueError("Nicht für vibe vorbereitet: " + path)
    text = snapshot.text or ""
    newline = "\r\n" if "\r\n" in text else "\n"
    line = ENV_KEYS[key] + "=" + quote_value(value)
    pattern = re.compile(r"^\s*" + re.escape(ENV_KEYS[key]) + r"\s*=")
    lines = text.splitlines(True)
    target = None
    for index, current in enumerate(lines):
        if pattern.match(current):
            target = index
    if target is not None:
        ending = ""
        if lines[target].endswith("\r\n"):
            ending = "\r\n"
        elif lines[target].endswith("\n"):
            ending = "\n"
        lines[target] = line + ending
    else:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += newline
        lines.append(line + newline)
    vibe_storage.write_text(path, "".join(lines), expected=snapshot.digest)


def save_script(project, key, value):
    """Speichert genau ein Prüf-Makro und liefert die aktualisierte Ansicht.

    Andere Zeilen, Kommentare, Leerzeilen und die Zeilenenden der Datei bleiben
    erhalten. Ungültige Werte ändern die Datei nicht.
    """
    _check_key(key)
    normalized = normalize(value, key)
    problem = validate(normalized, key)
    if problem:
        raise ValueError(problem)
    path = _env_path(project)
    _write_key(path, key, normalized)
    return view(project)


def build_prompt(project, key, user_text):
    """Deutscher Prompt für den Vibe-Agenten zur Erstellung eines Prüf-Makros."""
    _check_key(key)
    project = os.path.normpath(os.path.abspath(str(project)))
    detected = detect(project)
    env = _read_env(project)
    scripts = read_scripts(project)
    settings = [
        "- " + name + ": " + env[name] for name in SAFE_SETTINGS if (env.get(name) or "").strip()
    ]
    others = []
    for other in SCRIPT_KEYS:
        if other == key:
            continue
        others.append("- " + ENV_KEYS[other] + ": " + (scripts[other] or "nicht gesetzt"))
    lines = [
        "Du hilfst beim Verfassen eines Prüf-Makros (verify script) für ein Projekt.",
        "",
        "Projekt: " + os.path.basename(project),
        "Pfad: " + project,
        "Erkannter Projekttyp: "
        + detected["type"]
        + " (Quelle: "
        + detected["source"]
        + (", Marker: " + detected["marker"] if detected["marker"] else "")
        + ")",
        "Zielschlüssel: " + ENV_KEYS[key],
        "",
        "Allgemeine Projekteinstellungen:",
        *(settings or ["- keine"]),
        "",
        "Vorhandene Prüf-Makros der anderen Stufen:",
        *others,
        "",
        "Bedeutung der Stufen:",
    ]
    for name in SCRIPT_KEYS:
        lines.append("- " + name + ": " + BASELINES[name])
    if key == "tests":
        rules = [
            "- Gib ausschließlich die Liste der Testverzeichnisse bzw. "
            "Spezifikationen aus, ohne Erklärung.",
            "- Trenne die Einträge durch Leerzeichen, relativ zum "
            "Projektwurzelverzeichnis (z. B. tests/unit tests/browser).",
            "- Verwende keine Zugangsdaten, Tokens oder Kennwörter.",
        ]
    else:
        rules = [
            "- Gib ausschließlich den fertigen Shell-Befehl aus, ohne Erklärung.",
            "- Das Skript läuft im Projektwurzelverzeichnis und muss bei Fehlern "
            "mit einem Exit-Code ungleich 0 enden.",
            '- Höhere Stufen rufen die niedrigeren auf (eval "$VERIFY_QUICK" bzw. '
            'eval "$VERIFY_PACKAGE"), statt Befehle zu duplizieren.',
            "- Verwende keine Zugangsdaten, Tokens oder Kennwörter.",
        ]
    lines.extend(
        [
            "",
            "Auftrag des Nutzers:",
            str(user_text or "").strip(),
            "",
            "Regeln:",
            *rules,
        ]
    )
    return "\n".join(lines)


def extract_script(text):
    """Zieht den Shell-Befehl aus einer Agentenantwort.

    Ein vorhandener Codeblock hat Vorrang; sonst gilt die letzte nichtleere
    Zeile, ein führendes ``$ `` wird entfernt. ANSI-Sequenzen entfallen.
    """
    clean = _ANSI.sub("", str(text or ""))
    match = _FENCE.search(clean)
    if match:
        return match.group(2).strip()
    lines = [line.strip() for line in clean.splitlines() if line.strip()]
    if not lines:
        return ""
    last = lines[-1]
    if last.startswith("$ "):
        last = last[2:].strip()
    return last
