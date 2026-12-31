#!/usr/bin/env python3
"""Pfadmodell und Konfigurationspriorität für vibe (V-006).

vibe kennt fünf getrennte Rollen von Verzeichnissen:

* **Quellen** (``source``) — der laufende Programmcode. Beim Aufruf aus dem
  Repository ist das das Repository, nach einer Installation der Ordner
  ``_toolchain``. Der Import dieses Moduls liest nur; er legt nichts an.
* **Installation** (``install``) — der bereitgestellte Programmstand mit
  Vorlagen, Prüfskripten und mitgelieferten Katalogen. Standard ist
  ``$VIBE/_toolchain``.
* **Laufzeit** (``runtime``) — schreibbare Laufzeitdaten wie Logs, Token,
  Instanzkennung und Pause-Markierungen. Standard ist ``$VIBE/_logs``.
* **Zustand** (``state``) — schreibbare persönliche Einstellungen und
  Sicherungen (``vibe.json``, ``profiles.json``,
  ``agent-backups``, ``config-backups``). Standard ist der Installationsordner,
  damit bestehende Installationen ihre Daten unverändert wiederfinden.
* **Datenablage** (``data``) — dauerhafte, von der Arbeitskopie unabhängige
  Daten wie das lokale Bare-Repository des Git-Remotes. Standard ist
  ``$VIBE/_data`` (GH-161).

Konfigurationspriorität (niedrig nach hoch):

1. mitgelieferte Defaults (pro Profil)
2. persönliche Datei ``~/.config/vibe/config.json``
   (oder ``$XDG_CONFIG_HOME/vibe/config.json``, ``$VIBE_CONFIG_DIR``,
   ``$VIBE_CONFIG_FILE``)
3. ``<state>/ui.json`` — Dashboard-Einstellungen des Zustandsordners
   (AP13, nur ``ui_port``/``ui_bind``)
4. Umgebungsvariablen (``VIBE``, ``VIBE_PROFILE``, ``VIBE_INSTALL``,
   ``VIBE_RUNTIME``, ``VIBE_STATE``, ``VIBE_DATA``, ``VIBE_UI_PORT``,
   ``VIBE_OPENCODE_PORT``, ``VIBE_UI_BIND``, ``VIBE_CONTAINER``,
   ``VIBE_AGENTS_DIR``)
5. ausdrückliche Übergaben an :func:`resolve`

Das Dev-Profil (``VIBE_PROFILE=dev``) nutzt standardmäßig ``~/VibeCode-dev``,
Port 8788 für das Dashboard und 4097 für den opencode-Server. Es verweigert
Pfade, die mit dem produktiven Arbeitsbereich geteilt würden, damit ein
Entwicklungslauf die laufende Instanz nicht beschreibt.

Fehlende Verzeichnisse sind bei der Auflösung kein Fehler; erst :func:`ensure`
legt die ausdrücklich benötigten Ordner an. Dieses Modul startet niemals
Prozesse und schreibt beim Import keine Dateien.
"""

import functools
import ipaddress
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Optional

DEFAULT_PROFILE = "prod"
PROFILES = ("prod", "dev")
PROFILE_UI_PORTS = {"prod": 8787, "dev": 8788}
PROFILE_OPENCODE_PORTS = {"prod": 4096, "dev": 4097}
DEFAULT_UI_BIND = "127.0.0.1"
DEFAULT_CONTAINER = ""

ENV_KEYS = {
    "workspace": "VIBE",
    "install": "VIBE_INSTALL",
    "runtime": "VIBE_RUNTIME",
    "state": "VIBE_STATE",
    "data": "VIBE_DATA",
    "ui_port": "VIBE_UI_PORT",
    "opencode_port": "VIBE_OPENCODE_PORT",
    "ui_bind": "VIBE_UI_BIND",
    "container": "VIBE_CONTAINER",
    "agents_dir": "VIBE_AGENTS_DIR",
}


class ConfigError(ValueError):
    """Die Pfad- oder Portkonfiguration ist ungültig."""


def _home(environ: Mapping[str, str]) -> str:
    return environ.get("HOME") or os.path.expanduser("~")


def _expand_user(text: str, home: str) -> str:
    """Ersetzt ``~`` mit dem übergebenen Home, nicht mit dem Prozess-Home."""
    if text == "~":
        return home
    if text.startswith("~/"):
        return os.path.join(home, text[2:])
    return os.path.expanduser(text)


def _path(value: Any, name: str, home: Optional[str] = None) -> str:
    """Normalisiert einen Pfad, ohne ihn anzulegen oder Existenz zu verlangen."""
    if value is None:
        raise ConfigError(f"{name} fehlt")
    if not isinstance(value, str):
        raise ConfigError(f"{name} muss eine Zeichenkette sein: {value!r}")
    if any(char in value for char in ("\x00", "\n", "\r")):
        raise ConfigError(f"{name} enthält ein Steuerzeichen")
    text = value.strip()
    if not text:
        raise ConfigError(f"{name} ist leer")
    return os.path.abspath(_expand_user(text, home or _home(os.environ)))


def validate_port(value: Any) -> int:
    """Liefert einen gültigen TCP-Port oder wirft :class:`ConfigError`."""
    if isinstance(value, bool):
        raise ConfigError(f"Port ist keine ganze Zahl: {value!r}")
    try:
        text = str(value).strip()
        if not text or not text.lstrip("+").isdigit():
            raise ValueError(text)
        port = int(text, 10)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"Port ist keine ganze Zahl: {value!r}") from exc
    if not 1 <= port <= 65535:
        raise ConfigError(f"Port liegt außerhalb von 1..65535: {port}")
    return port


def validate_bind(value: Any) -> str:
    """Akzeptiert IPv4-Adressliterale sowie ``localhost``.

    Der Standard bleibt Loopback. Seit AP13 ist eine ausdrücklich
    konfigurierte Netz-Bindung als IPv4-Adressliteral zulässig
    (``0.0.0.0`` eingeschlossen); IPv6-Bind-Adressen sind ausdrücklich
    ausgeschlossen (Nutzerentscheidung: Heimnetz-Betrieb ist IPv4, der
    Server könnte sie ohnehin nicht annehmen). DNS-Hostnamen außer
    ``localhost`` bleiben abgelehnt. Das ist ein DNS-Rebinding-Schutz:
    Eine Bindung soll an eine konkrete Adresse gehen, nicht an einen
    Namen, dessen Auflösung ein Angreifer beeinflussen kann. Der
    Rückgabewert ist die normalisierte Adresse.
    """
    text = str(value or "").strip()
    if text == "localhost":
        return "127.0.0.1"
    try:
        address = ipaddress.ip_address(text)
    except ValueError as exc:
        raise ConfigError(
            "Bind-Adresse muss ein IPv4-Adressliteral sein (Standard "
            "127.0.0.1, 0.0.0.0 für Netzwerkbetrieb); DNS-Hostnamen werden "
            f"abgelehnt: {text!r} ist keine IP-Adresse"
        ) from exc
    if address.version != 4:
        raise ConfigError(
            f"IPv6-Bind-Adressen werden nicht unterstützt; der Heimnetz-Betrieb ist IPv4: {text!r}"
        )
    return str(address)


def source_root(start: Optional[str] = None) -> str:
    """Quellordner des laufenden Programms (drei Ebenen über dem Modul).

    Im Quellbaum liegt das Modul unter ``<repo>/src/vibe/vibe_paths.py`` und
    die Wurzel ist das Repository; installiert liegt es unter
    ``<install>/src/vibe/vibe_paths.py`` und die Wurzel ist ``<install>``.
    """
    module = os.path.realpath(start or __file__)
    return os.path.dirname(os.path.dirname(os.path.dirname(module)))


def default_workspace(environ: Optional[Mapping[str, str]] = None) -> str:
    """Produktiver Standard-Arbeitsbereich (wie im Setup)."""
    environ = dict(os.environ if environ is None else environ)
    return os.path.join(_home(environ), "VibeCode")


def default_dev_workspace(environ: Optional[Mapping[str, str]] = None) -> str:
    """Eigener Standard-Arbeitsbereich des Dev-Profils."""
    environ = dict(os.environ if environ is None else environ)
    return os.path.join(_home(environ), "VibeCode-dev")


def default_config_path(environ: Optional[Mapping[str, str]] = None) -> str:
    """Ort der persönlichen Einstellungen, ohne die Datei anzulegen."""
    environ = dict(os.environ if environ is None else environ)
    home = _home(environ)
    explicit = environ.get("VIBE_CONFIG_FILE")
    if explicit:
        return _path(explicit, "VIBE_CONFIG_FILE", home)
    directory = environ.get("VIBE_CONFIG_DIR")
    if directory:
        return os.path.join(_path(directory, "VIBE_CONFIG_DIR", home), "config.json")
    xdg = environ.get("XDG_CONFIG_HOME")
    base = _path(xdg, "XDG_CONFIG_HOME", home) if xdg else os.path.join(home, ".config")
    return os.path.join(base, "vibe", "config.json")


def read_config_text(target: str) -> Optional[str]:
    """Liest den Inhalt einer Konfigurationsdatei; fehlt sie, kommt None.

    Eine vorhandene, aber unlesbare Datei wird gemeldet, nicht still
    ignoriert — sonst würden persönliche Einstellungen unbemerkt durch
    Defaults ersetzt (Muster V-006).
    """
    try:
        with open(target, encoding="utf-8") as handle:
            return handle.read()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise ConfigError(f"Konfiguration {target} ist nicht lesbar: {error}") from error


def load_config(
    path: Optional[str] = None, environ: Optional[Mapping[str, str]] = None
) -> dict[str, Any]:
    """Liest die persönliche Konfiguration; eine fehlende Datei ist leer.

    Eine vorhandene, aber unlesbare oder ungültige Datei wird gemeldet, nicht
    still ignoriert — sonst würden persönliche Einstellungen unbemerkt durch
    Defaults ersetzt.
    """
    environ = dict(os.environ if environ is None else environ)
    target = path or default_config_path(environ)
    raw = read_config_text(target)
    if raw is None:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ConfigError(f"Konfiguration {target} ist kein gültiges JSON: {error}") from error
    if not isinstance(data, dict):
        raise ConfigError(f"Konfiguration {target} muss ein JSON-Objekt enthalten")
    return data


def _given(value: Any) -> bool:
    return value is not None and value != ""


def _pick(
    key: str,
    overrides: Mapping[str, Any],
    environ: Mapping[str, str],
    config: Mapping[str, Any],
    default: Any,
) -> Any:
    if overrides and _given(overrides.get(key)):
        return overrides[key]
    env_key = ENV_KEYS[key]
    if _given(environ.get(env_key)):
        return environ[env_key]
    if _given(config.get(key)):
        return config[key]
    return default


def _profile_config(config: Mapping[str, Any], profile: str, config_file: str) -> Mapping[str, Any]:
    """Führt den Profilabschnitt über die allgemeinen Einstellungen zusammen.

    ``{"profiles": {"dev": {"ui_port": 8788}}}`` erlaubt abweichende
    persönliche Einstellungen je Profil, ohne die allgemeinen Werte zu
    verlieren. Eine fehlerhafte Sektion wird gemeldet statt ignoriert.
    """
    sections = config.get("profiles")
    if sections is None:
        return config
    if not isinstance(sections, dict):
        raise ConfigError(f"Konfiguration {config_file}: 'profiles' muss ein Objekt sein")
    section = sections.get(profile, {})
    if section is None:
        section = {}
    if not isinstance(section, dict):
        raise ConfigError(f"Konfiguration {config_file}: 'profiles.{profile}' muss ein Objekt sein")
    merged = dict(config)
    merged.pop("profiles", None)
    merged.update(section)
    return merged


def _resolve_profile(
    overrides: Mapping[str, Any], environ: Mapping[str, str], config: Mapping[str, Any]
) -> str:
    if overrides and _given(overrides.get("profile")):
        value = overrides["profile"]
    elif _given(environ.get("VIBE_PROFILE")):
        value = environ["VIBE_PROFILE"]
    elif _given(config.get("profile")):
        value = config["profile"]
    else:
        value = DEFAULT_PROFILE
    profile = str(value).strip().lower()
    if profile not in PROFILES:
        raise ConfigError(f"Unbekanntes Profil {value!r}; erlaubt: {', '.join(PROFILES)}")
    return profile


@dataclass(frozen=True)
class Paths:  # pylint: disable=too-many-instance-attributes
    """Aufgelöste Pfade, Ports und Profile für einen vibe-Aufruf.

    Bewusste Ausnahme zur Attributanzahl: Die FIELDS bleiben flache,
    benannte Attribute (14 Werte), weil sie genau die fünf Pfadrollen plus
    die Port-/Bind-Einstellungen des Modulkopfs abbilden. Eine Gruppierung
    in Unterobjekten würde das Kernmodell der Auflösung verkomplizieren
    (KISS): Aufrufer greifen überall direkt auf die Felder wie
    ``paths.runtime`` oder ``paths.ui_port`` zu.

    Das Objekt ist unveränderlich (``frozen``): Ein einmal aufgelöster
    Zustand wird nicht mehr verändert, sondern geteilt. Abgeleitete Orte
    (Vorlagen, Zustandsdateien, Laufzeitkennungen) sind schreibgeschützte
    Eigenschaften aus diesen Feldern.
    """

    profile: str
    workspace: str
    source: str
    install: str
    runtime: str
    state: str
    data: str
    code_bin: str
    config_file: str
    agents_dir: str
    ui_port: int
    opencode_port: int
    ui_bind: str
    container: str

    # ``ClassVar`` hält die Feldliste aus der Dataclass-Definition heraus;
    # sie beschreibt die Werte nur für ``as_dict()`` und ``__repr__``.
    FIELDS: ClassVar[tuple[str, ...]] = (
        "profile",
        "workspace",
        "source",
        "install",
        "runtime",
        "state",
        "data",
        "code_bin",
        "config_file",
        "agents_dir",
        "ui_port",
        "opencode_port",
        "ui_bind",
        "container",
    )

    @property
    def opencode_url(self) -> str:
        """Basis-URL des opencode-Servers für dieses Profil."""
        return f"http://127.0.0.1:{self.opencode_port}"

    @property
    def templates(self) -> str:
        """Vorlagen des installierten Stands."""
        return os.path.join(self.install, "templates")

    @property
    def verify_dir(self) -> str:
        """Prüfskripte des installierten Stands."""
        return os.path.join(self.install, "verify")

    @property
    def conf_file(self) -> str:
        """Persönliche Einstellungen (``vibe.json``) im Zustandsordner."""
        return os.path.join(self.state, "vibe.json")

    @property
    def models_file(self) -> str:
        """Mitgelieferter Modellkatalog des installierten Stands."""
        return os.path.join(self.install, "models.json")

    @property
    def profiles_file(self) -> str:
        """Modellprofile im Zustandsordner."""
        return os.path.join(self.state, "profiles.json")

    @property
    def agent_backups(self) -> str:
        """Ablage der Agentensicherungen im Zustandsordner."""
        return os.path.join(self.state, "agent-backups")

    @property
    def web_instance(self) -> str:
        """Instanzkennung des laufenden Dashboards in der Laufzeit."""
        return os.path.join(self.runtime, "web.instance")

    @property
    def web_token(self) -> str:
        """Zugriffstoken des laufenden Dashboards in der Laufzeit."""
        return os.path.join(self.runtime, "web.token")

    @property
    def agent_meta_file(self) -> str:
        """Agenten-Metadaten im Zustandsordner."""
        return os.path.join(self.state, "agent-meta.json")

    @property
    def models_cache_file(self) -> str:
        """Modell-Cache im Zustandsordner."""
        return os.path.join(self.state, "models-cache.json")

    @property
    def demo_project(self) -> str:
        """Selbstständiges Demo-Projekt im Laufzeitbereich (GH-295)."""
        return os.path.join(self.runtime, "demo-vibe")

    @property
    def demo_data(self) -> str:
        """Sprachpakete des Demo-Projekts im installierten oder Quellstand.

        Nach einer Installation liegen sie unter ``<install>/demo``; im
        Quellbaum (und in Tests mit leerem ``VIBE_INSTALL``) unter
        ``<source>/data/demo``.
        """
        if self.install:
            installed = os.path.join(self.install, "demo")
            if os.path.isdir(installed):
                return installed
        return os.path.join(self.source, "data", "demo")

    @property
    def guides_data(self) -> str:
        """Sprachpakete der Übergangskarten im installierten oder Quellstand.

        Nach einer Installation liegen sie unter ``<install>/guides``; im
        Quellbaum (und in Tests mit leerem ``VIBE_INSTALL``) unter
        ``<source>/data/guides``. GH-297.
        """
        if self.install:
            installed = os.path.join(self.install, "guides")
            if os.path.isdir(installed):
                return installed
        return os.path.join(self.source, "data", "guides")

    @property
    def costs_file(self) -> str:
        """Nutzerpreise je Projekt im installierten Stand."""
        return os.path.join(self.install, "costs.json")

    @property
    def prices_file(self) -> str:
        """Systemische Preise im installierten Stand."""
        return os.path.join(self.install, "prices.json")

    @property
    def global_prices_file(self) -> str:
        """Persönliche globale Modellpreise im Zustandsordner."""
        return os.path.join(self.state, "global-prices.json")

    def as_dict(self) -> dict[str, Any]:
        """Werte aller Felder als freigabefähiges Wörterbuch (enthält URL)."""
        values = {field: getattr(self, field) for field in self.FIELDS}
        values["opencode_url"] = self.opencode_url
        return values

    def child_env(self) -> dict[str, str]:
        """Umgebung, mit der Kindprozesse dieselben Pfade auflösen."""
        return {
            "VIBE": self.workspace,
            "VIBE_PROFILE": self.profile,
            "VIBE_INSTALL": self.install,
            "VIBE_RUNTIME": self.runtime,
            "VIBE_STATE": self.state,
            "VIBE_DATA": self.data,
            "VIBE_UI_PORT": str(self.ui_port),
            "VIBE_OPENCODE_PORT": str(self.opencode_port),
            "VIBE_UI_BIND": self.ui_bind,
            "VIBE_CONTAINER": self.container,
            "VIBE_AGENTS_DIR": self.agents_dir,
            "VIBE_CONFIG_FILE": self.config_file,
        }

    def __repr__(self) -> str:
        values = ", ".join(f"{field}={getattr(self, field)!r}" for field in self.FIELDS)
        return f"Paths({values})"


def _productive_reference(
    base_config: Mapping[str, Any], environ: Mapping[str, str], config_file: str
) -> tuple[str, str, str, str, str]:
    """Pfade, die als produktiv gelten, ohne den aktuellen Dev-Aufruf.

    Nur Defaults und die persönliche Datei zählen. Die Umgebung wird bewusst
    nicht verwendet: ``VIBE`` beschreibt in einem Dev-Aufruf den Dev-Pfad.
    """
    config = _profile_config(base_config, "prod", config_file)
    workspace = _path(
        config.get("workspace") or default_workspace(environ),
        "produktiver Arbeitsbereich",
        _home(environ),
    )
    install = _path(
        config.get("install") or os.path.join(workspace, "_toolchain"),
        "produktive Installation",
        _home(environ),
    )
    runtime = _path(
        config.get("runtime") or os.path.join(workspace, "_logs"),
        "produktive Laufzeit",
        _home(environ),
    )
    state = _path(
        config.get("state") or install,
        "produktiver Zustand",
        _home(environ),
    )
    data = _path(
        config.get("data") or os.path.join(workspace, "_data"),
        "produktive Datenablage",
        _home(environ),
    )
    return workspace, install, runtime, state, data


@dataclass(frozen=True)
class _ConfigLayers:
    """Geladene Konfiguration: Datei, Grundwerte, Profil und zusammengeführte Werte."""

    config_file: str
    base_config: Mapping[str, Any]
    profile: str
    config: Mapping[str, Any]


@dataclass(frozen=True)
class _PathRoles:
    """Die fünf aufgelösten Pfadrollen eines Aufrufs."""

    workspace: str
    install: str
    runtime: str
    state: str
    data: str


@dataclass(frozen=True)
class _Settings:
    """Validierte Ports, Bind-Adresse, Container, Agenten- und Quellordner."""

    ui_port: int
    opencode_port: int
    ui_bind: str
    container: str
    agents_dir: str
    source: str


def _load_layers(
    overrides: Mapping[str, Any],
    environ: Mapping[str, str],
    extra_config: Optional[Mapping[str, Any]],
    home: str,
) -> _ConfigLayers:
    """Lädt die Konfigurationsschichten in der dokumentierten Priorität.

    Defaults und die persönliche Datei bilden die Grundlage; der
    Profilabschnitt wird darübergelegt und ``ui.json`` (``extra_config``)
    zuletzt, aber noch unter Umgebung und ausdrücklichen Übergaben.
    """
    config_file = (
        _path(overrides["config_file"], "config_file", home)
        if _given(overrides.get("config_file"))
        else default_config_path(environ)
    )
    base_config = load_config(config_file, environ)
    selected = _resolve_profile(overrides, environ, base_config)
    config = _profile_config(base_config, selected, config_file)
    if extra_config:
        # AP13: ui.json liegt zwischen persönlicher Datei und Umgebung. Der
        # Merge berührt nur die Arbeitskopie; base_config (Referenz für die
        # Dev-Profil-Konfliktprüfung) bleibt unverändert.
        config = {**config, **extra_config}
    return _ConfigLayers(config_file, base_config, selected, config)


def _resolve_path_roles(
    layers: _ConfigLayers,
    overrides: Mapping[str, Any],
    environ: Mapping[str, str],
    home: str,
) -> _PathRoles:
    """Löst Arbeitsbereich, Installation, Laufzeit, Zustand und Datenablage auf."""
    workspace_default = (
        default_dev_workspace(environ) if layers.profile == "dev" else default_workspace(environ)
    )
    workspace = _path(
        _pick("workspace", overrides, environ, layers.config, workspace_default),
        "Arbeitsbereich",
        home,
    )
    install = _path(
        _pick("install", overrides, environ, layers.config, os.path.join(workspace, "_toolchain")),
        "Installationsordner",
        home,
    )
    runtime = _path(
        _pick("runtime", overrides, environ, layers.config, os.path.join(workspace, "_logs")),
        "Laufzeitordner",
        home,
    )
    state = _path(
        _pick("state", overrides, environ, layers.config, install),
        "Zustandsordner",
        home,
    )
    data = _path(
        _pick("data", overrides, environ, layers.config, os.path.join(workspace, "_data")),
        "Datenablage",
        home,
    )
    return _PathRoles(workspace, install, runtime, state, data)


def _refuse_productive_overlap(
    layers: _ConfigLayers,
    roles: _PathRoles,
    environ: Mapping[str, str],
) -> None:
    """Verhindert, dass ein Dev-Lauf Pfade der produktiven Instanz mitbenutzt."""
    if layers.profile != "dev":
        return
    prod_workspace, prod_install, prod_runtime, prod_state, prod_data = _productive_reference(
        layers.base_config, environ, layers.config_file
    )
    conflicts = [
        f"{label} ({dev_path}, {variable})"
        for label, dev_path, prod_path, variable in (
            ("Installation", roles.install, prod_install, "VIBE_INSTALL"),
            ("Laufzeit", roles.runtime, prod_runtime, "VIBE_RUNTIME"),
            ("Zustand", roles.state, prod_state, "VIBE_STATE"),
            ("Datenablage", roles.data, prod_data, "VIBE_DATA"),
        )
        if dev_path == prod_path
    ]
    if conflicts:
        raise ConfigError(
            "Das Dev-Profil würde Pfade des produktiven Arbeitsbereichs "
            f"{prod_workspace} verwenden: "
            + "; ".join(conflicts)
            + f"; eigene Pfade in {layers.config_file} (profiles.dev) oder über die "
            "genannten Umgebungsvariablen setzen"
        )


def _validate_settings(
    layers: _ConfigLayers,
    overrides: Mapping[str, Any],
    environ: Mapping[str, str],
    home: str,
    source: Optional[str],
) -> _Settings:
    """Prüft Ports, Bindung, Container sowie Agenten- und Quellordner."""
    ui_port = validate_port(
        _pick("ui_port", overrides, environ, layers.config, PROFILE_UI_PORTS[layers.profile])
    )
    opencode_port = validate_port(
        _pick(
            "opencode_port",
            overrides,
            environ,
            layers.config,
            PROFILE_OPENCODE_PORTS[layers.profile],
        )
    )
    ui_bind = validate_bind(_pick("ui_bind", overrides, environ, layers.config, DEFAULT_UI_BIND))
    raw_container = _pick("container", overrides, environ, layers.config, DEFAULT_CONTAINER)
    container = str(raw_container).strip()
    if raw_container != "" and (not container or any(char.isspace() for char in container)):
        raise ConfigError(f"Container-Name ist leer oder enthält Leerraum: {raw_container!r}")
    agents_default = os.path.join(home, ".config", "opencode", "agents")
    agents_dir = _path(
        _pick("agents_dir", overrides, environ, layers.config, agents_default),
        "Agentenordner",
        home,
    )
    source_dir = _path(source if source is not None else source_root(), "Quellordner", home)
    return _Settings(ui_port, opencode_port, ui_bind, container, agents_dir, source_dir)


def resolve(
    profile: Optional[str] = None,
    overrides: Optional[Mapping[str, Any]] = None,
    environ: Optional[Mapping[str, str]] = None,
    source: Optional[str] = None,
    extra_config: Optional[Mapping[str, Any]] = None,
) -> Paths:
    """Löst Defaults, persönliche Datei, ui.json, Umgebung und Übergaben auf.

    ``profile`` ist eine Kurzform für ``overrides={"profile": ...}``. Es werden
    keine Verzeichnisse angelegt und keine Programme gestartet.

    ``extra_config`` sind die Felder aus ``<state>/ui.json`` (AP13, nur
    ``ui_port``/``ui_bind``). Sie liegen in der Priorität über der
    persönlichen Datei und unter den Umgebungsvariablen; ungültige Werte
    werden über die übliche Validierung abgelehnt. Die Dev-Profil-Konflikt-
    prüfung sieht extra_config bewusst nicht — sie vergleicht nur die
    Pfadquellen Defaults und persönliche Datei.
    """
    if extra_config is not None and not isinstance(extra_config, dict):
        raise ConfigError("extra_config muss ein Objekt mit ui_port/ui_bind sein")
    environ = dict(os.environ if environ is None else environ)
    home = _home(environ)
    overrides = dict(overrides or {})
    if profile is not None:
        overrides["profile"] = profile

    layers = _load_layers(overrides, environ, extra_config, home)
    roles = _resolve_path_roles(layers, overrides, environ, home)
    _refuse_productive_overlap(layers, roles, environ)
    settings = _validate_settings(layers, overrides, environ, home, source)

    return Paths(
        profile=layers.profile,
        workspace=roles.workspace,
        source=settings.source,
        install=roles.install,
        runtime=roles.runtime,
        state=roles.state,
        data=roles.data,
        code_bin=os.path.join(settings.source, "bin"),
        config_file=layers.config_file,
        agents_dir=settings.agents_dir,
        ui_port=settings.ui_port,
        opencode_port=settings.opencode_port,
        ui_bind=settings.ui_bind,
        container=settings.container,
    )


# ARCH-002: Die eine gemeinsame Auflösung für den laufenden Prozess. Der
# Schlüssel ist die Umgebung, nicht der Zeitpunkt: Dieselbe Umgebung liefert
# dasselbe unveränderliche ``Paths``-Objekt, eine andere Umgebung löst
# unabhängig auf. Es wird nichts beim Import aufgelöst.
_CURRENT_ENV_KEYS = (
    "VIBE",
    "VIBE_PROFILE",
    "VIBE_INSTALL",
    "VIBE_RUNTIME",
    "VIBE_STATE",
    "VIBE_DATA",
    "VIBE_UI_PORT",
    "VIBE_OPENCODE_PORT",
    "VIBE_UI_BIND",
    "VIBE_CONTAINER",
    "VIBE_AGENTS_DIR",
    "VIBE_CONFIG_FILE",
    "VIBE_CONFIG_DIR",
    "XDG_CONFIG_HOME",
    "HOME",
)


@functools.cache
def _resolve_current(key: tuple[Optional[str], ...]) -> Paths:
    """Löst einen Umgebungsschlüssel genau einmal zu Pfaden auf."""
    environ = {name: value for name, value in zip(_CURRENT_ENV_KEYS, key) if value is not None}
    return resolve(environ=environ)


def current() -> Paths:
    """Liefert die zur aktuellen Umgebung gehörenden Pfade (gecacht).

    Der Aufruf ist der gemeinsame Ersatz für die früheren prozessweiten
    Modul-Globals in ``vibe_web``. Eine ungültige
    Konfiguration wird als :class:`ConfigError` weitergereicht; die CLI
    übersetzt sie in den gewohnten ``Pfadkonfiguration: ...``-Abbruch.
    """
    key = tuple(os.environ.get(name) for name in _CURRENT_ENV_KEYS)
    return _resolve_current(key)


def ensure(paths: Paths, *roles: str) -> list[str]:
    """Legt die ausdrücklich genannten Verzeichnisse an und meldet sie."""
    created = []
    for role in roles:
        if role not in ("workspace", "install", "runtime", "state", "data", "agents_dir"):
            raise ConfigError(f"Unbekannte Pfadrolle: {role}")
        target = getattr(paths, role)
        if os.path.isdir(target):
            continue
        try:
            os.makedirs(target, exist_ok=True)
        except OSError as error:
            raise ConfigError(
                f"Verzeichnis {target} konnte nicht angelegt werden: {error}"
            ) from error
        created.append(target)
    return created


RELEASE_META = "version.json"
UNKNOWN_VERSION = "unbekannt"


def release_info(paths: Paths) -> dict[str, str]:
    """Version und Commit des laufenden Stands, ohne Angaben zu erfinden.

    Bevorzugt wird die Kennung einer Installation (``version.json`` im
    Zustandsordner). Fehlt sie oder ist sie unlesbar, wird die ``VERSION``
    des laufenden Quellstands gelesen. Ist beides nicht vorhanden, lautet die
    Version ausdrücklich ``unbekannt``; ein Commit wird nie geraten.
    """
    meta_path = os.path.join(paths.state, RELEASE_META)
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict) and data.get("version") not in (None, ""):
            return {
                "version": str(data.get("version")),
                "commit": str(data.get("commit") or ""),
                "installed_at": str(data.get("installed_at") or ""),
                "origin": "installation",
            }
    version_file = os.path.join(paths.source, "VERSION")
    if os.path.isfile(version_file):
        try:
            with open(version_file, encoding="utf-8") as handle:
                version = handle.read().strip()
        except OSError:
            version = ""
        if version:
            return {
                "version": version,
                "commit": "",
                "installed_at": "",
                "origin": "quelle",
            }
    return {
        "version": UNKNOWN_VERSION,
        "commit": "",
        "installed_at": "",
        "origin": "unbekannt",
    }
