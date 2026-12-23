"""Versionsunabhängiger opencode-Adapter (nur Standardbibliothek).

Vibe bindet sich an keine opencode-Zielversion. Immer die installierte
opencode-CLI wird verwendet; es gibt keine geprüften Profile, keine
Versionsermittlung und keine Annahme über eine nicht geprüfte Version. Der
Adapter kapselt ausschließlich die stabilen CLI-Fakten, die vibe tatsächlich
nutzt:

* ``opencode models --standalone`` für das Modelllisting,
* ``opencode serve --hostname <host> --port <port>`` für den Serverstart,
* feste Agentenregeln und das Projektverzeichnis ``.opencode/agents``,
* die aus der vorhandenen Konfiguration erkannte MCP-Struktur.

Die installierte Version darf für Diagnosen angezeigt werden, ist aber keine
Voraussetzung für Modelle, Serverstart, MCP-Schreiben oder Agentenspeichern.

Der Import des Moduls startet keine Prozesse und verändert keine Dateien.
"""

import json
import os
import signal
import subprocess

LAYOUT_SERVERS = "servers"
LAYOUT_CLASSIC = "classic"
LAYOUT_UNKNOWN = "unknown"

AGENT_MODES = ("primary", "subagent", "all")
AGENT_REQUIRED = ("description",)
AGENT_SUBDIR = (".opencode", "agents")

MODELS_COMMAND = ("models", "--standalone")
SERVER_COMMAND = ("serve", "--hostname", "{host}", "--port", "{port}")
CONFIG_NAMES = ("opencode.json", "opencode.jsonc")

SHORT_LIMIT = 200


def _short(text, limit=SHORT_LIMIT):
    """Macht Ausgaben einzeilig und begrenzt sie für Meldungen."""
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


# ---------- JSONC lesen: auch der Läufer braucht die Auswertung ohne die CLI ----------
def _skip_ws(t, i):
    n = len(t)
    while i < n:
        if t[i] in " \t\r\n":
            i += 1
        elif t.startswith("//", i):
            j = t.find("\n", i)
            i = n if j < 0 else j + 1
        elif t.startswith("/*", i):
            j = t.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            break
    return i


def _string_end(t, i):
    i += 1
    while i < len(t):
        if t[i] == "\\":
            i += 2
            continue
        if t[i] == '"':
            return i + 1
        i += 1
    raise ValueError("Nicht beendeter String in der Konfiguration")


def _skip_value(t, i):
    n = len(t)
    if i >= n:
        raise ValueError("Unerwartetes Ende der Konfiguration")
    c = t[i]
    if c == '"':
        return _string_end(t, i)
    if c in "{[":
        close = "}" if c == "{" else "]"
        i += 1
        while True:
            i = _skip_ws(t, i)
            if i >= n:
                raise ValueError("Klammer nicht geschlossen")
            if t[i] == close:
                return i + 1
            if t[i] == ",":
                i += 1
                continue
            if c == "{":
                i = _string_end(t, i)
                i = _skip_ws(t, i)
                if t[i] != ":":
                    raise ValueError("':' erwartet")
                i = _skip_ws(t, i + 1)
            i = _skip_value(t, i)
    j = i
    while j < n and t[j] not in ",}] \t\r\n" and not t.startswith(("//", "/*"), j):
        j += 1
    return j


def jsonc_loads(text):
    """JSONC-Text (JSON mit Kommentaren) als Python-Wert einlesen."""
    out, i, n = [], 0, len(text)

    def strip_trailing(index):
        j = _skip_ws(text, index)
        return j < n and text[j] in "}]"

    while i < n:
        c = text[i]
        if c == '"':
            j = _string_end(text, i)
            out.append(text[i:j])
            i = j
        elif text.startswith("//", i) or text.startswith("/*", i):
            i = _skip_ws(text, i)
        elif c == ",":
            if not strip_trailing(i + 1):
                out.append(c)
            i += 1
        else:
            out.append(c)
            i += 1
    s = "".join(out)
    return json.loads(s) if s.strip() else {}


# ---------- Prozessstart ----------
def _stop_process_group(process):
    """Beendet die Prozessgruppe des Kindes und sammelt es ein."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        try:
            process.kill()
        except OSError:
            pass
    try:
        process.wait(timeout=1)
    except (subprocess.TimeoutExpired, OSError):
        pass


def _run_command_group(argv, timeout, environ, stdin, input_text=None):
    """Wie ``subprocess.run``, beendet bei Zeitüberschreitung aber die Gruppe."""
    # Kein ``with``: der Popen-Kontextmanager wartet beim Verlassen ohne
    # Zeitlimit (auch im Timeout-Pfad) und würde das begrenzte Aufräumen
    # verändern; Prozessgruppe und Streams werden hier explizit behandelt.
    process = subprocess.Popen(  # pylint: disable=consider-using-with
        argv,
        stdin=subprocess.PIPE if input_text is not None else stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=environ,
        start_new_session=True,
    )
    try:
        try:
            if input_text is None:
                stdout, stderr = process.communicate(timeout=timeout)
            else:
                stdout, stderr = process.communicate(input=input_text, timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop_process_group(process)
            raise
        except BaseException:
            _stop_process_group(process)
            raise
        return process.returncode, (stdout + stderr).strip()
    finally:
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                stream.close()


def run_command(argv, timeout=15, environ=None, *, stdin=None, isolate_group=False):
    """Startet ein Programm ohne Shell und liefert ``(Exitcode, Ausgabe)``.

    Die Semantik entspricht ``vibe.run``: 127 = Programm nicht gefunden,
    124 = Zeitüberschreitung, 126 = nicht ausführbar. Der Adapter bleibt
    dadurch unabhängig von ``bin/vibe`` und ohne zirkulären Import.

    ``environ`` ist für Diagnosen mit eigener Umgebung gedacht (z. B. ein
    temporärer PATH in Tests); bei ``None`` erbt das Programm die Umgebung.
    ``stdin`` wird an ``subprocess`` durchgereicht (``None`` = erben wie
    bisher); eine Zeichenkette oder Bytes gelten als Eingabetext für den
    Kindprozess. Mit ``isolate_group=True`` läuft das Kind in einer eigenen
    Sitzung/Gruppe, die bei Zeitüberschreitung samt Nachfahren beendet wird;
    ohne diesen Schalter bleibt das bisherige Verhalten unverändert.
    """
    if (
        not isinstance(argv, (list, tuple))
        or not argv
        or not all(isinstance(arg, str) for arg in argv)
    ):
        raise ValueError("Argumentliste erwartet: Programm und Argumente als Zeichenketten")
    argv = list(argv)
    input_text = None
    if isinstance(stdin, (str, bytes, bytearray)):
        input_text = (
            stdin if isinstance(stdin, str) else bytes(stdin).decode("utf-8", errors="replace")
        )
    try:
        if isolate_group:
            return _run_command_group(argv, timeout, environ, stdin, input_text)
        options = {"input": input_text} if input_text is not None else {"stdin": stdin}
        process = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=environ,
            check=False,
            **options,
        )
        return process.returncode, (process.stdout + process.stderr).strip()
    except FileNotFoundError:
        return 127, "Programm nicht gefunden: " + argv[0]
    except subprocess.TimeoutExpired:
        return 124, f"Zeitüberschreitung nach {timeout:g} s: {argv[0]}"
    except OSError as error:
        return 126, f"Programm nicht ausführbar: {argv[0]}: {error}"


def parse_models(output):
    """Liest Modell-IDs im Format ``anbieter/modell`` aus der CLI-Ausgabe."""
    models = []
    for line in (output or "").splitlines():
        token = line.strip()
        if not token or token.startswith("#"):
            continue
        if "/" not in token or any(character.isspace() for character in token):
            continue
        if token not in models:
            models.append(token)
    return models


def list_models(binary="opencode", timeout=30, runner=None):
    """Liefert die Modelle der verbundenen Anbieter ohne Versionsprüfung."""
    runner = runner or run_command
    result = {"ok": False, "models": [], "error": "", "warning": ""}
    code, output = runner([binary] + list(MODELS_COMMAND), timeout)
    if code == 127:
        result["error"] = "opencode wurde nicht gefunden (PATH prüfen oder installieren)."
    elif code == 124:
        result["error"] = (
            f"Zeitüberschreitung: 'opencode models' antwortet nicht innerhalb von {timeout:g} s."
        )
    elif code != 0:
        result["error"] = f"'opencode models' endete mit Exit {code}: {_short(output)}"
    else:
        models = parse_models(output)
        if not models and (output or "").strip():
            result["error"] = f"Ausgabe von 'opencode models' nicht erkannt: {_short(output)}"
        else:
            result["models"] = models
            result["ok"] = True
    return result


def server_command(port, host="127.0.0.1", binary="opencode"):
    """Baut den Startbefehl des opencode-Servers als Argumentliste."""
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Port muss eine ganze Zahl zwischen 1 und 65535 sein.")
    if not isinstance(host, str) or not host or any(character.isspace() for character in host):
        raise ValueError("Host muss eine nichtleere Zeichenkette ohne Leerzeichen sein.")
    return [binary] + [
        part.replace("{host}", host).replace("{port}", str(port)) for part in SERVER_COMMAND
    ]


# ---------- MCP-Schema ----------
def is_mcp_server(value):
    """Erkennt einen Servereintrag anhand der tatsächlichen Schemamerkmale."""
    if not isinstance(value, dict):
        return False
    if value.get("type") in ("local", "remote"):
        return True
    if isinstance(value.get("command"), list):
        return True
    return isinstance(value.get("url"), str)


def detect_mcp_layout(config):
    """Ermittelt das MCP-Schema ausschließlich aus der vorhandenen Konfiguration.

    Vorhandene Strukturen sind die einzige Evidenz. Eine leere oder fehlende
    Konfiguration verwendet ``mcp.servers``. Gemischte oder unbekannte
    Strukturen ergeben ``LAYOUT_UNKNOWN``; der Aufrufer darf dann nicht
    schreiben. Es wird keine opencode-Version geprüft.
    """
    data = config if isinstance(config, dict) else {}
    mcp = data.get("mcp")
    if "mcp" in data and mcp is not None and not isinstance(mcp, dict):
        return {
            "layout": LAYOUT_UNKNOWN,
            "servers": {},
            "source": "config",
            "message": "Der 'mcp'-Block ist kein Objekt. Die Konfiguration wird nicht verändert.",
        }
    if isinstance(mcp, dict):
        servers = mcp.get("servers")
        if isinstance(servers, dict):
            return {"layout": LAYOUT_SERVERS, "servers": servers, "source": "config", "message": ""}
        entries = {name: value for name, value in mcp.items() if is_mcp_server(value)}
        # Ein gemischter Block (Serverobjekte plus nicht zuordenbare Objekte)
        # darf nicht als schreibbares "classic" gelten: _store würde die
        # unbekannten Objekte sonst stillschweigend verwerfen.
        leftovers = [
            name for name, value in mcp.items() if isinstance(value, dict) and name not in entries
        ]
        if entries and not leftovers:
            return {"layout": LAYOUT_CLASSIC, "servers": entries, "source": "config", "message": ""}
        if mcp:
            return {
                "layout": LAYOUT_UNKNOWN,
                "servers": {},
                "source": "config",
                "message": "Der 'mcp'-Block enthält Einträge, die keinem bekannten Schema "
                "zugeordnet werden können. Die Konfiguration wird nicht verändert.",
            }
    return {"layout": LAYOUT_SERVERS, "servers": {}, "source": "default", "message": ""}


# ---------- Konfigurationspfade und Aktiv-Zustand ----------
def config_candidates(base):
    """Mögliche opencode-Konfigurationsdateien unter ``base`` in Lesereihenfolge."""
    return [os.path.join(base, name) for name in CONFIG_NAMES] + [
        os.path.join(base, ".opencode", name) for name in CONFIG_NAMES
    ]


def config_path(base):
    """Erste vorhandene Konfigurationsdatei, sonst der erste Kandidat."""
    return _first_existing_config(base) or config_candidates(base)[0]


def mcp_active(entry):
    """Aktiv-Zustand eines Servereintrags; beide Schlüssel werden beachtet."""
    if not isinstance(entry, dict):
        return True
    if entry.get("disabled") is True:
        return False
    if entry.get("enabled") is False:
        return False
    return True


def _read_config(path):
    """Liest eine Konfigurationsdatei; ``None`` bei fehlender oder defekter Datei."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        data = jsonc_loads(text)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _first_existing_config(base):
    for path in config_candidates(base):
        if os.path.exists(path):
            return path
    return None


def disabled_in_base(base):
    """Namen der deaktivierten Server in der ersten vorhandenen Konfiguration."""
    path = _first_existing_config(base)
    if path is None:
        return []
    data = _read_config(path)
    if data is None:
        return []
    layout = detect_mcp_layout(data)
    if layout["layout"] == LAYOUT_UNKNOWN:
        return []
    return sorted(name for name, entry in layout["servers"].items() if not mcp_active(entry))


def _disabled_stub(entry):
    """Geheimnisfreier Ersatz für einen deaktivierten Server."""
    entry = entry if isinstance(entry, dict) else {}
    if entry.get("type") == "local" or isinstance(entry.get("command"), list):
        return {
            "type": "local",
            "command": ["/bin/false"],
            "enabled": False,
            "disabled": True,
        }
    return {
        "type": "remote",
        "url": "http://127.0.0.1:1/",
        "enabled": False,
        "disabled": True,
    }


def mcp_disabled_stubs(bases, inline=""):
    """Ersatz-Einträge für alle deaktivierten Server in ``bases`` und ``inline``.

    Spätere Basen überschreiben frühere Namen: ein aktiver Server einer
    späteren Base hebt einen früheren Stub auf. Ein geerbter aktiver Eintrag
    in ``inline`` kann dagegen keinen Server wieder aktivieren, den eine
    Konfigurationsdatei in ``bases`` deaktiviert hat. Die Stubs enthalten nur
    ``type``, ``command`` oder ``url`` sowie beide Zustandsschlüssel; Befehle,
    URLs, Header, Umgebung und OAuth-Geheimnisse werden nie übernommen.
    """
    result = {}

    def collect(data, allow_enable):
        if not isinstance(data, dict):
            return
        layout = detect_mcp_layout(data)
        if layout["layout"] == LAYOUT_UNKNOWN:
            return
        for name, entry in layout["servers"].items():
            if mcp_active(entry):
                # Spätere Definitionen gewinnen: ein aktiver Server hebt einen
                # früheren Stub desselben Namens auf - außer bei ``inline``.
                if allow_enable:
                    result.pop(name, None)
            else:
                result[name] = _disabled_stub(entry)

    for base in bases or ():
        path = _first_existing_config(base)
        if path is None:
            continue
        collect(_read_config(path), allow_enable=True)
    if isinstance(inline, str) and inline.strip():
        try:
            collect(jsonc_loads(inline), allow_enable=False)
        except (ValueError, RecursionError):
            pass
    return result


# ---------- Agenten ----------
def agent_directory(base):
    """Projektverzeichnis für opencode-Agenten."""
    return os.path.join(base, *AGENT_SUBDIR)


def validate_agent(frontmatter, body):
    """Prüft Frontmatter und Prompt gegen die festen Agentenregeln."""
    if not isinstance(frontmatter, dict):
        raise ValueError("Frontmatter konnte nicht gelesen werden.")
    for name in AGENT_REQUIRED:
        if not str(frontmatter.get(name) or "").strip():
            raise ValueError(f"Im Frontmatter fehlt '{name}' (Pflichtfeld).")
    mode = frontmatter.get("mode")
    if mode and mode not in AGENT_MODES:
        raise ValueError("mode muss " + ", ".join(AGENT_MODES) + " sein.")
    if not str(body or "").strip():
        raise ValueError("Der Prompt (Text nach dem Frontmatter) ist leer.")
    return frontmatter
