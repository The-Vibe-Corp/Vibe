"""Setup-Werkzeug: Harness-Prüfungen der Installation.

Aufruf: python3 -m unittest tests.unit.test_setup_vibe -v
"""


def setUpModule():
    global setup, harness
    loader = importlib.machinery.SourceFileLoader("setup_vibe_under_test", str(SETUP))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    setup = module
    loader = importlib.machinery.SourceFileLoader("setup_vibe_ap04", str(SETUP))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    setup = module

    import sys
    sys.path.insert(0, str(REPO / "src"))
    from vibe import vibe_harness
    harness = vibe_harness


import ast
import contextlib
import http.client
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests.unit import env_support
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SETUP = REPO / "scripts" / "setup-vibe.py"
WRAPPER = REPO / "install-vibe.sh"
CMD_WRAPPER = REPO / "setup-vibe.cmd"
LAUNCHER_FILES = (
    "vibe",
    "vibe-run.sh",
    "vibe-web.py",
)
PACKAGE_FILES = (
    "__init__.py",
    "output.py",
    "opencode_client.py",
    "vibe_agent_rules.py",
    "vibe_agents.py",
    # GH-307: Assistant-Sandbox und Auditprotokoll im Installationssatz.
    "vibe_assistant.py",
    "vibe_audit.py",
    "vibe_autonomous.py",
    "vibe_chat.py",
    "vibe_cli.py",
    "vibe_cli_github.py",
    "vibe_cli_run.py",
    "vibe_cli_sessions.py",
    "vibe_cli_usage.py",
    "vibe_costs.py",
    # GH-291: Distribution und Paketmanager für Doctor-Abhilfen.
    "vibe_distro.py",
    # GH-295: Lesbares Demo-Projekt ohne Modellzugang.
    "vibe_demo.py",
    "vibe_gates.py",
    "vibe_git.py",
    "vibe_github.py",
    "vibe_guide.py",
    # GH-297: geführte Übergangskarten, von vibe_web importiert.
    "vibe_guides.py",
    "vibe_harness.py",
    "vibe_issues.py",
    "vibe_keys.py",
    "vibe_mcp.py",
    "vibe_migrations.py",
    "vibe_models.py",
    "vibe_opencode.py",
    "vibe_packages.py",
    "vibe_paths.py",
    "vibe_permissions.py",
    "vibe_projects.py",
    # GH-315: Anbieterkatalog aus models.dev-Cache mit eingebettetem Fallback.
    "vibe_providers.py",
    "vibe_questions.py",
    # GH-293: Klartext-Ergebnis je Arbeitspaket.
    "vibe_results.py",
    "vibe_remote.py",
    "vibe_runner.py",
    "vibe_runner_git.py",
    "vibe_runner_tmux.py",
    "vibe_runs.py",
    "vibe_sandbox.py",
    "vibe_services.py",
    "vibe_settings.py",
    "vibe_setup.py",
    "vibe_setup_state.py",
    # GH-290: Zustand und Aktionen des OpenCode-Schritts im Erststart-Assistenten.
    "vibe_setup_opencode.py",
    # GH-339: Vibe-Agent-Schritt des Erststart-Assistenten.
    "vibe_setup_vibe_agent.py",
    "vibe_storage.py",
    "vibe_tickets.py",
    "vibe_teams.py",
    "vibe_tmux.py",
    "vibe_ui_config.py",
    "vibe_usage.py",
    "vibe_verify_ai.py",
    "vibe_verify_scripts.py",
    "vibe_web.py",
)
WEB_FILES = (
    "index.html", "nova.css", "i18n.js",
    "nova-core.js", "nova-setup.js", "nova-home.js", "nova-project.js", "nova-output.js",
    "nova-agents.js", "nova-activity.js", "nova-settings.js",
    # F33: Web-Dateien-Einträge auf den Stand von scripts/setup-vibe.py bringen.
    "nova-widgets.js", "vibe.svg",
    # F34-Anpassung: WP3 legt nova-evals.js an; setup-vibe.py liefert sie als
    # /static/nova-evals.js aus, also gehört sie in den Installationssatz.
    "nova-evals.js",
    # GH-294: Glossardaten/Glossarseite und Fehlerkarten mit stabilen Klassen.
    "nova-glossary.js", "nova-errors.js",
    # GH-295: Demo-Knopf, Tour und schreibgeschützte Demo-Aktionen.
    "nova-demo.js",
    # GH-149: ES-Module der Einstiegsdateien; folgen dem Modulgraphen.
    "i18n-core.js", "i18n-en-1.js", "i18n-en-2.js", "i18n-de-1.js", "i18n-de-2.js",
    "nova-core-base.js", "nova-core-shell.js",
    "nova-project-core.js", "nova-project-list.js", "nova-project-actions.js",
    "nova-project-status.js", "nova-project-detail.js",
    "nova-project-verify.js",
    "nova-settings-base.js", "nova-models.js", "nova-settings-mcp.js",
    "nova-settings-teams.js",
    # GH-278: der Support-Chat wird als eigene Webdatei ausgeliefert.
    "nova-chat.js",
    "nova-boot.js",
)


ENTRY_POINTS = ("vibe_cli", "vibe_web")

# GH-296: verbindliche Abschlussmeldungen und der dokumentierte
# Workspace-Standard. Werden von mehreren Tests genutzt.
COMPLETION_DE = "Fertig. Vibe ist eingerichtet."
COMPLETION_EN = "Done. Vibe is set up."
DEFAULT_WORKSPACE_NAME = "vibe-workspace"


def package_imports(module_name):
    """Paketmodule, die ``src/vibe/<module_name>.py`` importiert."""
    tree = ast.parse(
        (REPO / "src" / "vibe" / (module_name + ".py")).read_text(encoding="utf-8")
    )
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "vibe" and len(parts) > 1:
                    modules.add(parts[1])
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if node.module:
                    modules.add(node.module.split(".")[0])
                else:
                    modules.update(alias.name.split(".")[0] for alias in node.names)
            elif node.module == "vibe":
                modules.update(alias.name.split(".")[0] for alias in node.names)
            elif node.module and node.module.startswith("vibe."):
                modules.add(node.module.split(".")[1])
    return modules


def installed_entry_closure():
    """Alle Paketmodule, die von den beiden Launchern aus erreichbar sind."""
    pending = list(ENTRY_POINTS)
    seen = set()
    while pending:
        name = pending.pop()
        if name in seen or not (REPO / "src" / "vibe" / (name + ".py")).is_file():
            continue
        seen.add(name)
        pending.extend(sorted(package_imports(name) - seen))
    return seen


def free_loopback_port():
    """Reserviert einen freien Loopback-Port für einen Testserver."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


setup = None


def make_kit(root, models=True):
    """Baut ein minimales Repository-Abbild für Installationstests."""
    root = Path(root)
    (root / "bin").mkdir(parents=True)
    (root / "src" / "vibe").mkdir(parents=True)
    for name in LAUNCHER_FILES:
        path = root / "bin" / name
        path.write_text(f"#!/usr/bin/env python3\n# {name}\nprint({name!r})\n", encoding="utf-8")
    for name in PACKAGE_FILES:
        (root / "src" / "vibe" / name).write_text(
            f'"""Testmodul {name}."""\n', encoding="utf-8")
    (root / "bin" / "web").mkdir()
    for name in WEB_FILES:
        (root / "bin" / "web" / name).write_text(f"/* {name} */\n", encoding="utf-8")
    templates = root / "templates" / "generic" / ".vibe"
    templates.mkdir(parents=True)
    (templates / "project.env").write_text("TYPE=generic\n", encoding="utf-8")
    (root / "templates" / "generic" / "AGENTS.md").write_text("# generic\n", encoding="utf-8")
    if models:
        (root / "data").mkdir()
        (root / "data" / "models.json").write_text('{"models": []}\n', encoding="utf-8")
    return root


def platform_info(**overrides):
    base = {
        "system": "Linux",
        "os_release": {},
        "exists": lambda path: False,
        "env": {},
        "proc_version": "",
        "which": lambda name: None,
    }
    base.update(overrides)
    return setup.detect_platform(**base)


def hermetic_environ(home, path, overrides=None):
    """Hermetische Testumgebung mit ausdrücklich deutscher Locale.

    GH-296: Die Alt-Tests prüfen deutsche Meldungen (FEHLER, Fertig,
    "nicht geändert" …). Die Sprache wird deshalb über LANG=de_DE.UTF-8
    explizit gesetzt statt auf den veralteten Deutsch-Rückfall ohne Locale
    zu vertrauen. Ein ``None``-Wert in ``overrides`` entfernt den Schlüssel;
    damit kann ein Sprach-Test eine wirklich locale-freie Umgebung prüfen.
    """
    environ = {"HOME": str(home), "PATH": path, "LANG": "de_DE.UTF-8"}
    for key, value in (overrides or {}).items():
        if value is None:
            environ.pop(key, None)
        else:
            environ[key] = value
    return environ


def start_injections(ready=True, opened=None, probed=None, opener_result=None):
    """GH-296: Fakes für Health-Probe, Browser und Zeitverzögerung.

    Damit kein Test echte Prozesse, Netzwerkzugriffe oder Browser öffnet,
    werden diese drei Abhängigkeiten von ``main()`` injiziert. ``ready``
    bestimmt, ob die Bereitschaftsprüfung erfolgreich ist; ``opener_result``
    gibt den Rückgabewerk des Browsers vor (``False`` = Fehlschlag, ``None``
    wie bisher = Erfolg).
    """
    opened = [] if opened is None else opened
    probed = [] if probed is None else probed

    def health_probe(*args, **kwargs):
        probed.append((args, kwargs))
        return ready

    def opener(url):
        opened.append(url)
        return opener_result

    def sleep(*args, **kwargs):
        return None

    return {"health_probe": health_probe, "opener": opener, "sleep": sleep}, opened, probed


class PlatformDetectionTest(unittest.TestCase):
    def test_ubuntu_uses_apt(self):
        info = platform_info(os_release={"ID": "ubuntu", "VERSION_ID": "24.04", "NAME": "Ubuntu"})
        self.assertEqual(info["os"], "linux")
        self.assertEqual(info["family"], "debian")
        self.assertEqual(info["manager"], "apt-get")
        self.assertFalse(info["container"])
        self.assertIn("Ubuntu", info["label"])

    def test_fedora_uses_dnf(self):
        info = platform_info(os_release={"ID": "fedora", "VERSION_ID": "44", "NAME": "Fedora Linux"})
        self.assertEqual(info["family"], "fedora")
        self.assertEqual(info["manager"], "dnf")
        self.assertFalse(info["immutable"])

    def test_immutable_ostree_host_needs_a_container(self):
        info = platform_info(
            os_release={"ID": "fedora", "VARIANT_ID": "workstation"},
            exists=lambda path: path == "/run/ostree-booted",
        )
        self.assertEqual(info["distro"], "fedora")
        self.assertEqual(info["family"], "fedora")
        self.assertTrue(info["immutable"])
        self.assertIsNone(info["manager"])

    def test_ostree_token_marks_a_host_immutable(self):
        cases = (
            {"ID": "fedora", "VARIANT_ID": "ostree"},
            {"ID": "fedora", "ID_LIKE": "ostree"},
            {"ID": "ostree", "ID_LIKE": "fedora"},
        )
        for release in cases:
            with self.subTest(release=release):
                info = platform_info(os_release=release)
                self.assertTrue(info["immutable"])
                self.assertEqual(info["family"], "fedora")
                self.assertIsNone(info["manager"])

    def test_docker_container_is_detected_but_keeps_its_family(self):
        info = platform_info(
            os_release={"ID": "debian", "VERSION_ID": "12", "NAME": "Debian GNU/Linux"},
            exists=lambda path: path == "/.dockerenv",
        )
        self.assertTrue(info["container"])
        self.assertEqual(info["family"], "debian")
        self.assertEqual(info["manager"], "apt-get")
        self.assertIn("Container", info["label"])

    def test_windows_uses_winget_and_reports_wsl_availability(self):
        info = platform_info(
            system="Windows",
            which=lambda name: r"C:\Windows\System32\wsl.exe" if name == "wsl.exe" else None,
        )
        self.assertEqual(info["os"], "windows")
        self.assertEqual(info["family"], "windows")
        self.assertEqual(info["manager"], "winget")
        self.assertFalse(info["wsl"])
        self.assertTrue(info["wsl_available"])

    def test_wsl_is_detected_inside_linux(self):
        info = platform_info(
            os_release={"ID": "ubuntu", "VERSION_ID": "24.04"},
            env={"WSL_DISTRO_NAME": "Ubuntu"},
        )
        self.assertEqual(info["os"], "linux")
        self.assertTrue(info["wsl"])
        self.assertEqual(info["family"], "debian")

    def test_unknown_distribution_has_no_guessed_package_manager(self):
        info = platform_info(os_release={"ID": "nixos", "NAME": "NixOS"})
        self.assertIsNone(info["family"])
        self.assertIsNone(info["manager"])


class DependencyPlanTest(unittest.TestCase):
    def ubuntu(self):
        return platform_info(os_release={"ID": "ubuntu", "VERSION_ID": "24.04"})

    def report(self, info, present=True):
        return {
            item["name"]: item
            for item in setup.dependency_report(
                info, which=(lambda name: "/usr/bin/" + name) if present else (lambda name: None)
            )
        }

    def test_present_tools_need_no_installation(self):
        info = self.ubuntu()
        report = self.report(info)
        self.assertTrue(all(item["present"] for item in report.values()))
        self.assertEqual(setup.install_commands(info, [], ["sudo"]), [])

    def test_missing_linux_tools_become_one_argument_list(self):
        info = self.ubuntu()
        report = self.report(info, present=False)
        self.assertFalse(report["tmux"]["present"])
        self.assertTrue(report["tmux"]["installable"])
        self.assertEqual(
            setup.install_commands(info, ["tmux", "flock"], ["sudo"]),
            [["sudo", "apt-get", "install", "-y", "tmux", "util-linux"]],
        )

    def test_opencode_is_reported_but_never_installed_silently(self):
        info = self.ubuntu()
        report = self.report(info, present=False)
        self.assertFalse(report["opencode"]["installable"])
        self.assertIn("opencode.ai", report["opencode"]["hint"])
        self.assertEqual(setup.install_commands(info, ["opencode"], ["sudo"]), [])

    def test_opencode_is_installed_through_npm_when_npm_is_available(self):
        info = platform_info(
            os_release={"ID": "ubuntu", "VERSION_ID": "24.04"},
            which=lambda name: "/usr/bin/npm" if name == "npm" else None,
        )
        report = {
            item["name"]: item for item in setup.dependency_report(info, which=lambda name: None)
        }
        self.assertTrue(report["opencode"]["installable"])
        # Das Paketmanager-Präfix gilt nur für Systempakete. npm installiert
        # OpenCode als normaler Benutzer und erhält deshalb kein sudo.
        self.assertEqual(
            setup.install_commands(info, ["git", "opencode"], ["sudo"]),
            [
                ["sudo", "apt-get", "install", "-y", "git"],
                ["npm", "install", "-g", "@opencode/cli"],
            ],
        )

    def test_pi_is_installed_through_npm_without_the_privilege_prefix(self):
        info = platform_info(
            os_release={"ID": "ubuntu", "VERSION_ID": "24.04"},
            which=lambda name: "/usr/bin/npm" if name == "npm" else None,
        )
        self.assertEqual(
            setup.install_commands(info, ["pi"], ["sudo"]),
            [["npm", "install", "-g", "--ignore-scripts", "@earendil-works/pi-coding-agent"]],
        )

    def test_npm_commands_carry_the_user_prefix_only_when_one_is_given(self):
        info = platform_info(
            os_release={"ID": "fedora", "VERSION_ID": "44"},
            which=lambda name: "/usr/bin/npm" if name == "npm" else None,
        )
        prefix = "/home/test/.local"

        self.assertEqual(
            setup.install_commands(info, ["opencode"], ["sudo"], npm_prefix=prefix),
            [["npm", "install", "-g", "@opencode/cli", "--prefix", prefix]],
        )
        self.assertEqual(
            setup.install_commands(info, ["pi"], ["sudo"], npm_prefix=prefix),
            [[
                "npm", "install", "-g", "--ignore-scripts",
                "@earendil-works/pi-coding-agent", "--prefix", prefix,
            ]],
        )
        # Ohne nutzerlokales Prefix bleibt der bisherige Befehl unverändert
        # und erhält weiterhin kein Privileg-Präfix.
        self.assertEqual(
            setup.install_commands(info, ["opencode"], ["sudo"]),
            [["npm", "install", "-g", "@opencode/cli"]],
        )
        self.assertEqual(
            setup.install_commands(info, ["git", "opencode"], ["sudo"], npm_prefix=prefix),
            [
                ["sudo", "dnf", "install", "-y", "git"],
                ["npm", "install", "-g", "@opencode/cli", "--prefix", prefix],
            ],
        )

    def test_npm_tools_are_offered_without_privileges(self):
        info = platform_info(
            os_release={"ID": "ubuntu", "VERSION_ID": "24.04"},
            which=lambda name: "/usr/bin/npm" if name == "npm" else None,
        )
        # Ohne root/sudo entfällt nur das Systempaket; der npm-Befehl ist
        # weiterhin ein normaler Benutzerbefehl und bleibt installierbar.
        self.assertEqual(
            setup.install_commands(info, ["git", "opencode"], None),
            [["npm", "install", "-g", "@opencode/cli"]],
        )

    def test_missing_privileges_prevent_package_installation(self):
        info = self.ubuntu()
        self.assertIsNone(setup.privilege_prefix(info, is_root=False, has_sudo=False))
        self.assertEqual(setup.privilege_prefix(info, is_root=True, has_sudo=False), [])
        self.assertEqual(setup.privilege_prefix(info, is_root=False, has_sudo=True), ["sudo"])
        self.assertEqual(setup.install_commands(info, ["git"], None), [])

    def test_windows_installs_git_but_needs_wsl_for_tmux(self):
        info = platform_info(system="Windows")
        report = self.report(info, present=False)
        self.assertTrue(report["git"]["installable"])
        self.assertFalse(report["tmux"]["installable"])
        self.assertIn("WSL", report["tmux"]["hint"])
        self.assertEqual(
            setup.install_commands(info, ["git", "tmux", "flock"], []),
            [["winget", "install", "--id", "Git.Git", "-e"]],
        )

    def test_windows_npm_installation_stays_unprefixed(self):
        info = platform_info(
            system="Windows",
            which=lambda name: r"C:\Program Files\nodejs\npm.cmd" if name == "npm" else None,
        )
        self.assertTrue(info["npm_available"])
        self.assertEqual(
            setup.install_commands(info, ["git", "opencode"], []),
            [
                ["winget", "install", "--id", "Git.Git", "-e"],
                ["npm", "install", "-g", "@opencode/cli"],
            ],
        )

    def test_immutable_host_is_not_layered_but_points_to_distrobox(self):
        info = platform_info(
            os_release={"ID": "fedora", "VARIANT_ID": "workstation"},
            exists=lambda path: path == "/run/ostree-booted",
        )
        report = self.report(info, present=False)
        self.assertFalse(report["tmux"]["installable"])
        self.assertIn("distrobox", report["tmux"]["hint"].lower())
        self.assertIn("setup-vibe.py", report["tmux"]["hint"])
        self.assertNotIn("setup-vibe.sh", report["tmux"]["hint"])
        self.assertEqual(setup.install_commands(info, ["tmux"], ["sudo"]), [])

    def test_immutable_hint_names_an_existing_setup_script(self):
        info = platform_info(
            os_release={"ID": "fedora", "VARIANT_ID": "workstation"},
            exists=lambda path: path == "/run/ostree-booted",
        )
        hint = self.report(info, present=False)["tmux"]["hint"]
        self.assertIn("scripts/setup-vibe.py", hint)
        referenced = re.findall(r"[\w./-]+\.(?:py|sh)", hint)
        self.assertTrue(referenced, hint)
        for relative in referenced:
            self.assertTrue((REPO / relative).is_file(), f"{relative} fehlt im Repository")

    def test_python_version_is_checked(self):
        self.assertTrue(setup.python_ok((3, 8)))
        self.assertTrue(setup.python_ok((3, 14)))
        self.assertFalse(setup.python_ok((3, 7)))
        self.assertFalse(setup.python_ok((2, 7)))


class InstallFilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.kit = make_kit(self.root / "kit")
        self.vibe = self.root / "Mein Vibe Ordner"

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def test_web_files_cover_all_shipped_web_files(self):
        """WEB_FILES installiert sämtliche Dateien aus ``bin/web``.

        AP21 v2: ``i18n.js`` muss Teil des Installationssatzes sein — ohne
        diesen fehlt ``/static/i18n.js`` im Dashboard und der Sprachumschalter
        reagiert nicht. Der Vergleich ist auf den Verzeichnisinhalt von
        ``bin/web`` (kein Datei fällt unter den Mangel).
        """
        shipped = sorted(p.name for p in (REPO / "bin" / "web").iterdir()
                         if p.is_file())
        self.assertEqual(shipped, sorted(WEB_FILES),
                         "WEB_FILES stimmt nicht mit den Dateien von bin/web überein: "
                         + repr((shipped, WEB_FILES)))

    def test_program_files_cover_all_shipped_program_files(self):
        """Launcher- und Paketlisten decken den Quellstand vollständig ab.

        GH-122: ``vibe_settings.py`` fehlte im Installationssatz, obwohl das
        Dashboard es beim Start importiert. Der Vergleich mit den
        Verzeichnisinhalten verhindert, dass ein neuer Launcher oder ein neues
        Paketmodul erneut vergessen wird.
        """
        shipped_launchers = sorted(
            path.name for path in (REPO / "bin").iterdir()
            if path.is_file() and path.name != "__pycache__"
        )
        self.assertEqual(
            shipped_launchers, sorted(setup.LAUNCHER_FILES),
            "LAUNCHER_FILES stimmt nicht mit den Dateien von bin/ überein: "
            + repr((shipped_launchers, setup.LAUNCHER_FILES)),
        )
        shipped_packages = sorted(
            path.name for path in (REPO / "src" / "vibe").glob("*.py")
        )
        self.assertEqual(
            shipped_packages, sorted(setup.PACKAGE_FILES),
            "PACKAGE_FILES stimmt nicht mit src/vibe überein: "
            + repr((shipped_packages, setup.PACKAGE_FILES)),
        )

    def test_fresh_install_copies_programs_templates_and_catalog(self):
        result = setup.install_program_files(self.kit, self.vibe / "_toolchain", mode="update", timestamp="20261026-120000")
        toolchain = self.vibe / "_toolchain"
        for name in LAUNCHER_FILES:
            self.assertTrue((toolchain / "bin" / name).is_file(), name)
        for name in PACKAGE_FILES:
            self.assertTrue((toolchain / "src" / "vibe" / name).is_file(), name)
        for name in WEB_FILES:
            self.assertTrue((toolchain / "bin" / "web" / name).is_file(), name)
        self.assertTrue(os.access(toolchain / "bin" / "vibe", os.X_OK))
        self.assertTrue((toolchain / "templates" / "generic" / "AGENTS.md").is_file())
        self.assertTrue((toolchain / "templates" / "generic" / ".vibe" / "project.env").is_file())
        self.assertTrue((toolchain / "models.json").is_file())
        self.assertIn("bin/vibe", result["copied"])
        self.assertEqual(result["skipped"], [])

    def test_every_module_imported_by_the_installed_entry_points_is_installed(self):
        """Beide Launcher dürfen nach einer Installation kein Modul vermissen."""
        closure = installed_entry_closure()
        self.assertIn("vibe_settings", closure)
        installed = set(setup.PACKAGE_FILES)
        missing = sorted({name + ".py" for name in closure} - installed)
        self.assertEqual(
            missing, [],
            "Setup installiert für die Launcher nicht: " + ", ".join(missing),
        )

    def test_installed_launcher_starts_with_all_options(self):
        """Reproduziert den Startfehler nach einem Update mit dem echten Quellstand."""
        setup.install_program_files(REPO, self.vibe / "_toolchain", mode="update", timestamp="20261026-120000")
        installed = self.vibe / "_toolchain" / "bin"
        home = self.root / "home"
        home.mkdir()
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(home),
            "VIBE": str(self.vibe),
            "VIBE_NO_CONTAINER": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        result = subprocess.run(
            [sys.executable, str(installed / "vibe"), "types"],
            cwd=str(installed),
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("generic", result.stdout)

    def test_installed_web_entry_point_starts_without_missing_modules(self):
        """GH-122: Das installierte Dashboard startet ohne ModuleNotFoundError.

        ``bin/vibe-web.py`` importiert ``vibe_settings``. Fehlt das Modul im
        Installationssatz, endet der Prozess sofort beim Import und das
        Dashboard ist nach einem Update nicht erreichbar. Der Test installiert
        den echten Quellstand in einen Temp-Ordner und wartet auf
        ``/api/health``; erst der laufende Server beweist den vollständigen
        Satz installierter Programmodule.
        """
        setup.install_program_files(
            REPO, self.vibe / "_toolchain", mode="update",
            timestamp="20261026-120000",
        )
        installed = self.vibe / "_toolchain" / "bin"
        home = self.root / "home"
        home.mkdir()
        runtime = self.vibe / "_logs"
        runtime.mkdir(parents=True, exist_ok=True)
        port = free_loopback_port()
        # Ausschließlich Temp-Pfade: kein Produktiv-HOME, keine produktive
        # Konfiguration, kein geerbter Port und kein Container-Eintritt.
        env = env_support.isolated_environ(
            HOME=str(home),
            XDG_CONFIG_HOME=str(home / ".config"),
            VIBE=str(self.vibe),
            VIBE_INSTALL=str(self.vibe / "_toolchain"),
            VIBE_STATE=str(self.vibe / "_toolchain"),
            VIBE_RUNTIME=str(runtime),
            VIBE_UI_PORT=str(port),
            VIBE_UI_BIND="127.0.0.1",
            VIBE_NO_CONTAINER="1",
            PYTHONDONTWRITEBYTECODE="1",
            # Kein Rückfall auf das Quell-``bin`` über eine geerbte Suchliste:
            # der Test muss die installierten Dateien prüfen.
            PYTHONPATH=None,
            PYTHONHOME=None,
        )
        process = subprocess.Popen(
            [sys.executable, str(installed / "vibe-web.py")],
            cwd=str(installed),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

        def stop():
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            if process.stdout is not None:
                process.stdout.close()

        self.addCleanup(stop)

        deadline = time.time() + 30
        health = None
        while time.time() < deadline:
            if process.poll() is not None:
                output = process.communicate(timeout=5)[0]
                self.assertNotIn(
                    "ModuleNotFoundError", output,
                    "Das installierte Dashboard beendet sich wegen eines "
                    "fehlenden Moduls:\n" + output,
                )
                self.fail(
                    "Das installierte Dashboard endete vor dem Health-Check "
                    f"(Code {process.returncode}):\n{output}"
                )
            try:
                connection = http.client.HTTPConnection(
                    "127.0.0.1", port, timeout=1
                )
                connection.request("GET", "/api/health")
                response = connection.getresponse()
                body = response.read()
                connection.close()
            except OSError:
                time.sleep(0.1)
                continue
            if response.status == 200:
                health = json.loads(body)
                break
            time.sleep(0.1)

        self.assertIsNotNone(
            health, "Das installierte Dashboard wurde nicht erreichbar"
        )
        self.assertEqual(health.get("app"), "vibe")
        self.assertEqual(health.get("port"), port)
        self.assertTrue((runtime / "web.token").is_file())

    def test_missing_catalog_is_a_warning_not_an_abort(self):
        kit = make_kit(self.root / "kit_ohne_katalog", models=False)
        result = setup.install_program_files(kit, self.vibe / "_toolchain", mode="update", timestamp="20261026-120000")
        toolchain = self.vibe / "_toolchain"
        self.assertTrue((toolchain / "bin" / "vibe").is_file())
        self.assertFalse((toolchain / "models.json").exists())
        self.assertTrue(any("models.json" in warning for warning in result["warnings"]))

    def test_runtime_data_is_never_overwritten(self):
        toolchain = self.vibe / "_toolchain"
        toolchain.mkdir(parents=True)
        (toolchain / "vibe.json").write_text('{"roots": ["/eigenes"]}\n', encoding="utf-8")
        (toolchain / "models.json").write_text('{"models": [{"id": "lokal"}]}\n', encoding="utf-8")
        (toolchain / "profiles.json").write_text('{"profile": {"eigen": true}}\n', encoding="utf-8")
        (toolchain / "costs.json").write_text('{"rate": 1.25}\n', encoding="utf-8")
        logs = self.vibe / "_logs"
        logs.mkdir()
        (logs / "projekt.log").write_text("lauf\n", encoding="utf-8")

        setup.install_program_files(self.kit, self.vibe / "_toolchain", mode="update", timestamp="20261026-120000")

        self.assertEqual((toolchain / "vibe.json").read_text(encoding="utf-8"), '{"roots": ["/eigenes"]}\n')
        self.assertEqual((toolchain / "models.json").read_text(encoding="utf-8"), '{"models": [{"id": "lokal"}]}\n')
        self.assertEqual((toolchain / "profiles.json").read_text(encoding="utf-8"), '{"profile": {"eigen": true}}\n')
        self.assertEqual((toolchain / "costs.json").read_text(encoding="utf-8"), '{"rate": 1.25}\n')
        self.assertEqual((logs / "projekt.log").read_text(encoding="utf-8"), "lauf\n")

    def test_reuse_keeps_existing_programs_and_only_adds_missing_ones(self):
        toolchain = self.vibe / "_toolchain"
        (toolchain / "bin").mkdir(parents=True)
        (toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")

        result = setup.install_program_files(self.kit, self.vibe / "_toolchain", mode="reuse", timestamp="20261026-120000")

        self.assertEqual((toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")
        self.assertTrue((toolchain / "src" / "vibe" / "vibe_mcp.py").is_file())
        self.assertIn("bin/vibe", result["skipped"])
        self.assertIn("src/vibe/vibe_mcp.py", result["copied"])
        self.assertFalse((toolchain / "backup-20261026-120000").exists())

    def test_update_backs_up_changed_programs_and_templates(self):
        toolchain = self.vibe / "_toolchain"
        (toolchain / "bin").mkdir(parents=True)
        (toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        (toolchain / "templates" / "generic").mkdir(parents=True)
        (toolchain / "templates" / "generic" / "AGENTS.md").write_text("ALTE REGEL\n", encoding="utf-8")

        result = setup.install_program_files(self.kit, self.vibe / "_toolchain", mode="update", timestamp="20261026-120000")

        self.assertNotEqual((toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")
        backup = toolchain / "backup-20261026-120000"
        self.assertEqual((backup / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")
        self.assertEqual((backup / "templates" / "generic" / "AGENTS.md").read_text(encoding="utf-8"), "ALTE REGEL\n")
        self.assertIn("bin/vibe", result["backed_up"])
        self.assertIn("templates/generic/AGENTS.md", result["backed_up"])

    def test_no_temporary_files_remain(self):
        setup.install_program_files(self.kit, self.vibe / "_toolchain", mode="update", timestamp="20261026-120000")
        leftovers = [path for path in (self.vibe / "_toolchain").rglob("*") if ".vibe-setup-" in path.name]
        self.assertEqual(leftovers, [])

    def test_unknown_mode_is_rejected_before_writing(self):
        with self.assertRaises(setup.SetupError):
            setup.install_program_files(self.kit, self.vibe / "_toolchain", mode="kaputt", timestamp="20261026-120000")
        self.assertFalse((self.vibe / "_toolchain").exists())


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vibe = self.root / "Vibe"
        self.home = self.root / "home"
        (self.vibe / "_toolchain" / "bin").mkdir(parents=True)
        (self.vibe / "_toolchain" / "bin" / "vibe").write_text("#!/bin/sh\n", encoding="utf-8")

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def test_posix_launcher_is_a_symlink_to_the_installed_program(self):
        result = setup.install_launcher(
            self.vibe / "_toolchain", self.home, platform_info(os_release={"ID": "ubuntu"}), timestamp="20261026-120000"
        )
        launcher = self.home / ".local" / "bin" / "vibe"
        self.assertTrue(launcher.is_symlink())
        self.assertEqual(launcher.resolve(), (self.vibe / "_toolchain" / "bin" / "vibe").resolve())
        self.assertEqual(result["path"], str(launcher))

    def test_existing_launcher_file_is_backed_up(self):
        launcher = self.home / ".local" / "bin" / "vibe"
        launcher.parent.mkdir(parents=True)
        launcher.write_text("ALT\n", encoding="utf-8")

        setup.install_launcher(
            self.vibe / "_toolchain", self.home, platform_info(os_release={"ID": "ubuntu"}), timestamp="20261026-120000"
        )

        self.assertTrue(launcher.is_symlink())
        backup = launcher.with_name("vibe.bak-20261026-120000")
        self.assertEqual(backup.read_text(encoding="utf-8"), "ALT\n")

    def test_windows_launcher_starts_the_python_program(self):
        result = setup.install_launcher(
            self.vibe / "_toolchain", self.home, platform_info(system="Windows"), timestamp="20261026-120000"
        )
        launcher = self.vibe / "_toolchain" / "vibe.cmd"
        content = launcher.read_text(encoding="utf-8")
        self.assertIn("py -3", content)
        # Der Startbefehl liegt im Installationsort und ruft das dort
        # installierte Programm über seinen eigenen Ordner (%~dp0) auf.
        self.assertIn("%~dp0bin\\vibe", content)
        self.assertFalse((self.vibe / "vibe.cmd").exists())
        self.assertFalse((self.home / ".local" / "bin" / "vibe").exists())
        self.assertEqual(result["path"], str(launcher))

    def test_windows_launcher_is_not_rewritten_on_a_second_run(self):
        setup.install_launcher(
            self.vibe / "_toolchain", self.home, platform_info(system="Windows"), timestamp="20261026-120000"
        )
        second = setup.install_launcher(
            self.vibe / "_toolchain", self.home, platform_info(system="Windows"), timestamp="20261026-130000"
        )
        self.assertIsNone(second["backed_up"])
        self.assertEqual(
            sorted(path.name for path in (self.vibe / "_toolchain").glob("vibe.cmd*")),
            ["vibe.cmd"],
        )


class ProjectRegistrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vibe = Path(self.tmp.name) / "Vibe"
        self.vibe.mkdir()
        (self.vibe / "_toolchain" / "templates" / "generic" / ".vibe").mkdir(parents=True)
        (self.vibe / "_toolchain" / "templates" / "generic" / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8"
        )
        (self.vibe / "_toolchain" / "templates" / "android" / ".vibe").mkdir(parents=True)
        (self.vibe / "_toolchain" / "templates" / "android" / ".vibe" / "project.env").write_text(
            "TYPE=android\n", encoding="utf-8"
        )
        common_agent = (
            self.vibe / "_toolchain" / "templates" / "common" / ".opencode" / "agents"
        )
        common_agent.mkdir(parents=True)
        (common_agent / "test-agent.md").write_text(
            "---\ndescription: Test-Agent\nmode: subagent\n---\n\nPrompt\n",
            encoding="utf-8",
        )

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def test_existing_project_configuration_is_kept_and_new_projects_are_registered(self):
        existing = self.vibe / "bestand"
        (existing / ".git").mkdir(parents=True)
        (existing / ".vibe").mkdir()
        (existing / ".vibe" / "project.env").write_text("TYPE=web\n", encoding="utf-8")

        new = self.vibe / "neu"
        (new / ".git").mkdir(parents=True)

        worktree = self.vibe / "worktree"
        worktree.mkdir()
        (worktree / ".git").write_text("gitdir: /pfad\n", encoding="utf-8")

        android = self.vibe / "app"
        (android / ".git").mkdir(parents=True)
        (android / "gradlew").write_text("#!/bin/sh\n", encoding="utf-8")

        hidden = self.vibe / ".versteckt"
        (hidden / ".git").mkdir(parents=True)
        no_git = self.vibe / "ohne-git"
        no_git.mkdir()

        result = setup.register_projects(self.vibe, self.vibe / "_toolchain")

        self.assertEqual((existing / ".vibe" / "project.env").read_text(encoding="utf-8"), "TYPE=web\n")
        self.assertEqual((new / ".vibe" / "project.env").read_text(encoding="utf-8"), "TYPE=generic\n")
        self.assertEqual((worktree / ".vibe" / "project.env").read_text(encoding="utf-8"), "TYPE=generic\n")
        self.assertEqual((android / ".vibe" / "project.env").read_text(encoding="utf-8"), "TYPE=android\n")
        self.assertFalse((hidden / ".vibe").exists())
        self.assertFalse((no_git / ".vibe").exists())
        names = {entry["project"] for entry in result["projects"]}
        self.assertEqual(names, {"bestand", "neu", "worktree", "app"})
        self.assertEqual(result["created"], ["app", "neu", "worktree"])

    def test_registration_does_not_create_a_hardcoded_test_agent(self):
        """35233ff: kein hartkodierter Test-Agent und kein TESTER beim Eintragen.

        Der Installer legt nur fehlende ``.vibe/project.env`` an. Eine
        Test-Agent-Vorlage im Installationsort darf nicht automatisch in
        bestehende oder neue Projekte kopiert werden; das ist Aufgabe des
        Projektstarts und nur, wenn eine Vorlage die Datei tatsächlich liefert.
        """
        existing = self.vibe / "bestand"
        (existing / ".git").mkdir(parents=True)
        (existing / ".vibe").mkdir()
        (existing / ".vibe" / "project.env").write_text("TYPE=web\n", encoding="utf-8")
        new = self.vibe / "neu"
        (new / ".git").mkdir(parents=True)

        result = setup.register_projects(self.vibe, self.vibe / "_toolchain")

        for project in (existing, new):
            self.assertFalse(
                (project / ".opencode" / "agents" / "test-agent.md").exists(),
                project,
            )
            env_text = (project / ".vibe" / "project.env").read_text(encoding="utf-8")
            self.assertNotIn("TESTER=", env_text, project)
        # Die vorhandene Projektkonfiguration bleibt unverändert.
        self.assertEqual(
            (existing / ".vibe" / "project.env").read_text(encoding="utf-8"),
            "TYPE=web\n",
        )
        self.assertNotIn("test_agent_created", result)

    def test_register_projects_keeps_an_existing_test_agent(self):
        project = self.vibe / "bestand"
        (project / ".git").mkdir(parents=True)
        (project / ".vibe").mkdir()
        (project / ".vibe" / "project.env").write_text("TYPE=web\n", encoding="utf-8")
        agent = project / ".opencode" / "agents" / "test-agent.md"
        agent.parent.mkdir(parents=True)
        agent.write_text("# eigener Test-Agent\n", encoding="utf-8")

        result = setup.register_projects(self.vibe, self.vibe / "_toolchain")

        self.assertEqual(agent.read_text(encoding="utf-8"), "# eigener Test-Agent\n")
        self.assertNotIn("test_agent_created", result)


class TargetValidationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.kit = make_kit(self.root / "kit")
        self.home = self.root / "home"
        self.home.mkdir()

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def test_unsafe_targets_are_rejected(self):
        for bad in ("/", "/usr", "/etc", str(self.home), str(self.kit)):
            with self.assertRaises(setup.SetupError, msg=bad):
                setup.validate_target(bad, self.kit, self.home)

    def test_existing_file_as_target_is_rejected(self):
        target = self.root / "datei"
        target.write_text("x", encoding="utf-8")
        with self.assertRaises(setup.SetupError):
            setup.validate_target(str(target), self.kit, self.home)

    def test_path_with_spaces_is_accepted(self):
        target = self.root / "Mein Vibe Ordner"
        result = setup.validate_target(str(target), self.kit, self.home)
        self.assertEqual(Path(result), target.absolute())

    def test_symlink_to_system_directory_is_rejected(self):
        link = self.root / "usr-link"
        link.symlink_to("/usr", target_is_directory=True)
        with self.assertRaises(setup.SetupError):
            setup.validate_target(str(link), self.kit, self.home)


class CliFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.kit = make_kit(self.root / "kit")
        self.vibe = self.root / "Vibe"
        self.home = self.root / "home"
        self.home.mkdir()
        self.platform = platform_info(os_release={"ID": "fedora", "VERSION_ID": "44"})
        self.calls = []

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def runner(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def run_main(self, args, answers=None, which=None, interactive=True, runner=None,
                 environ_extra=None, platform=None, no_start=True, injections=None,
                 extra_paths=True, npm_prefix_answer=None):
        out = io.StringIO()
        answers = answers or {}
        prompts = []
        args = list(args)
        # B17: bereinigte Umgebung ohne VIBE_*-Variablen; alle Pfade liegen
        # ausdrücklich unter dem Temp-Root des Tests.
        environ = hermetic_environ(
            self.home, os.environ.get("PATH", ""), environ_extra
        )
        if no_start and "--no-start" not in args:
            # GH-296: Erfolgreiche Installationen dürfen im Test keinen
            # Dashboard-Prozess und keinen Browser starten.
            args.append("--no-start")
        if extra_paths:
            args += [
                "--install", str(self.vibe / "_toolchain"),
                "--logs", str(self.vibe / "_logs"),
            ]

        self.last_environ = environ

        def input_fn(prompt):
            prompts.append(prompt)
            if npm_prefix_answer is not None and (
                "[j/N]" in prompt or "[y/N]" in prompt
            ) and "Fehlende Abhängigkeiten" not in prompt \
                    and "missing dependencies" not in prompt.lower():
                return npm_prefix_answer
            for needle, answer in answers.items():
                if needle in prompt:
                    return answer
            return ""

        kwargs = dict(
            input_fn=input_fn,
            output=lambda text="": out.write(str(text) + "\n"),
            which=which or (lambda name: None),
            runner=runner or self.runner,
            platform_info=platform or self.platform,
            home=self.home,
            kit=self.kit,
            interactive=interactive,
            is_root=False,
            has_sudo=True,
            environ=environ,
        )
        # Injizierbare Start-Hilfen (opener/health_probe/sleep/ui_language/
        # python_version) werden unverändert an main() durchgereicht.
        kwargs.update(injections or {})
        with contextlib.redirect_stdout(out):
            code = setup.main(args, **kwargs)
        return code, out.getvalue(), prompts

    def npm_platform(self):
        return platform_info(
            os_release={"ID": "fedora", "VERSION_ID": "44"},
            which=lambda name: "/usr/bin/npm" if name == "npm" else None,
        )

    @staticmethod
    def system_tools_present(name):
        return "/fake/" + name if name in ("git", "tmux", "flock", "curl") else None

    def unwritable_prefix_runner(self):
        """Runner, dessen ``npm config get prefix`` einen fehlenden Pfad meldet."""
        unwritable = str(self.root / "system-prefix" / "lib")

        def runner(command, *args, **kwargs):
            command = list(command)
            self.calls.append((command, kwargs))
            if command == ["npm", "config", "get", "prefix"]:
                return subprocess.CompletedProcess(command, 0, unwritable + "\n", "")
            return subprocess.CompletedProcess(command, 0, "", "")

        return runner

    def install_call_commands(self):
        """Tatsächliche Installations-/Startbefehle ohne die Prefix-Abfrage."""
        return [
            command for command, _kwargs in self.calls
            if command != ["npm", "config", "get", "prefix"]
        ]

    @staticmethod
    def message_static_prefix(key, lang):
        template = setup.MESSAGES[lang][key]
        return template.split("{", 1)[0].strip()

    def assert_harness_warning_shown(self, output):
        for lang in ("de", "en"):
            self.assertIn(
                "incomplete_harness_warning", setup.MESSAGES[lang], lang
            )
        prefix = self.message_static_prefix("incomplete_harness_warning", "de")
        self.assertTrue(prefix, "Die Warnung beginnt mit einem Platzhalter")
        self.assertIn(prefix, output)
        self.assertNotIn("Unvollständig: folgende Werkzeuge fehlen noch", output)

    def assert_prefix_prompt_shown(self, prompts):
        prefix_prompts = [
            prompt for prompt in prompts
            if ("[j/N]" in prompt or "[y/N]" in prompt)
            and "Fehlende Abhängigkeiten" not in prompt
            and "missing dependencies" not in prompt.lower()
        ]
        self.assertTrue(
            prefix_prompts,
            "Keine Rückfrage zum nutzerlokalen npm-Prefix: " + repr(prompts),
        )

    def test_non_interactive_mode_requires_yes(self):
        code, output, _ = self.run_main(["--vibe", str(self.vibe)], interactive=False)
        self.assertEqual(code, 1)
        self.assertIn("--yes", output)
        self.assertFalse(self.vibe.exists())

    def test_dry_run_writes_nothing_and_runs_no_commands(self):
        notes = platform_info(os_release={"ID": "ubuntu"})
        out = io.StringIO()
        code = setup.main(
            ["--yes", "--dry-run", "--vibe", str(self.vibe),
             "--install", str(self.vibe / "_toolchain"),
             "--logs", str(self.vibe / "_logs")],
            output=lambda text="": out.write(str(text) + "\n"),
            which=lambda name: None,
            runner=self.runner,
            platform_info=notes,
            home=self.home,
            kit=self.kit,
            interactive=False,
            is_root=False,
            has_sudo=True,
            environ=hermetic_environ(self.home, os.environ.get("PATH", "")),
        )
        self.assertEqual(code, 0)
        self.assertFalse(self.vibe.exists())
        self.assertEqual(self.calls, [])
        self.assertIn("apt-get", out.getvalue())

    def test_declining_dependency_install_runs_no_command(self):
        code, output, _ = self.run_main(
            ["--vibe", str(self.vibe), "--no-register"],
            answers={"installieren": "n"},
        )
        self.assertEqual(code, 2)
        self.assertEqual(self.install_call_commands(), [])
        self.assertTrue((self.vibe / "_toolchain" / "bin" / "vibe").is_file())
        self.assertIn("opencode.ai", output)

    def test_consent_installs_dependencies_as_argument_lists(self):
        code, output, _ = self.run_main(
            ["--vibe", str(self.vibe), "--no-register"],
            answers={"installieren": "j"},
        )
        self.assertEqual(code, 2)  # opencode bleibt manuell
        self.assertTrue(self.install_call_commands())
        command, kwargs = next(
            (cmd, kw) for cmd, kw in self.calls
            if cmd != ["npm", "config", "get", "prefix"]
        )
        self.assertIsInstance(command, list)
        self.assertEqual(command, ["sudo", "dnf", "install", "-y", "git", "tmux", "util-linux", "curl"])
        self.assertNotIn("shell", kwargs)
        self.assertTrue((self.vibe / "_toolchain" / "bin" / "vibe").is_file())

    def test_npm_dependency_install_runs_without_sudo(self):
        platform = platform_info(
            os_release={"ID": "fedora", "VERSION_ID": "44"},
            which=lambda name: "/usr/bin/npm" if name == "npm" else None,
        )
        self.assertTrue(platform["npm_available"])
        scenarios = (
            (
                "consent",
                self.root / "consent",
                ["--vibe", str(self.root / "consent"), "--no-register"],
                {"installieren": "j"},
            ),
            (
                "install-deps",
                self.root / "deps",
                ["--yes", "--install-deps", "--no-register", "--vibe", str(self.root / "deps")],
                {},
            ),
        )
        for label, vibe, args, answers in scenarios:
            with self.subTest(label):
                self.calls = []
                code, output, _ = self.run_main(
                    args + [
                        "--install", str(vibe / "_toolchain"),
                        "--logs", str(vibe / "_logs"),
                    ],
                    answers=answers,
                    platform=platform,
                    extra_paths=False,
                )
                self.assertEqual(code, 2, output)  # Systemwerkzeuge bleiben nach dem Lauf fehlend
                npm_commands = [
                    command for command in self.install_call_commands()
                    if command[:2] == ["npm", "install"]
                ]
                self.assertEqual(
                    npm_commands,
                    [["npm", "install", "-g", "@opencode/cli"]],
                    output,
                )
                self.assertNotIn("sudo", npm_commands[0])
                self.assertIn("npm install -g @opencode/cli", output)
                self.assertNotIn("sudo npm install", output)

    def test_user_local_prefix_translations_exist_in_both_languages(self):
        for lang in ("de", "en"):
            for key in (
                "npm_prefix_note",
                "npm_prefix_prompt",
                "npm_prefix_declined",
                "incomplete_harness_warning",
            ):
                with self.subTest(lang=lang, key=key):
                    self.assertIn(key, setup.MESSAGES[lang])
                    self.assertTrue(setup.MESSAGES[lang][key].strip())

    def test_fedora_without_writable_prefix_installs_opencode_locally_and_starts_dashboard(self):
        injections, opened, probed = start_injections(ready=True)
        local_prefix = str(self.home / ".local")

        code, output, prompts = self.run_main(
            ["--yes", "--install-deps", "--no-register", "--vibe", str(self.vibe)],
            which=self.system_tools_present,
            platform=self.npm_platform(),
            runner=self.unwritable_prefix_runner(),
            no_start=False,
            injections=injections,
        )

        self.assertEqual(code, 0, output)
        self.assertEqual(prompts, [], "Rückfragen trotz --yes: " + repr(prompts))
        self.assertIn(["npm", "config", "get", "prefix"],
                      [command for command, _ in self.calls])
        self.assertEqual(
            [c for c in self.install_call_commands() if c[:2] == ["npm", "install"]],
            [["npm", "install", "-g", "@opencode/cli", "--prefix", local_prefix]],
        )
        self.assertIn(
            "npm install -g @opencode/cli --prefix " + local_prefix, output
        )
        self.assertIn(local_prefix, output)
        note_prefix = self.message_static_prefix("npm_prefix_note", "de")
        self.assertTrue(note_prefix, "Der Prefix-Hinweis beginnt mit einem Platzhalter")
        self.assertIn(note_prefix, output)
        self.assert_harness_warning_shown(output)
        self.assertIn(COMPLETION_DE, output)
        self.assertTrue(
            any(command[-2:] == ["ui", "start"] for command, _ in self.calls),
            repr(self.calls),
        )
        self.assertTrue(probed, "Die Bereitschaft wurde nicht über /api/health geprüft")
        self.assertEqual(len(opened), 1, repr(opened))
        self.assertEqual(
            self.last_environ["PATH"].split(os.pathsep)[0],
            str(self.home / ".local" / "bin"),
        )
        self.assertTrue((self.vibe / "_toolchain" / "bin" / "vibe").is_file())

    def test_declining_user_local_prefix_prompt_skips_the_npm_install(self):
        code, output, prompts = self.run_main(
            ["--vibe", str(self.vibe), "--no-register"],
            answers={"installieren": "j"},
            npm_prefix_answer="n",
            which=self.system_tools_present,
            platform=self.npm_platform(),
            runner=self.unwritable_prefix_runner(),
        )

        self.assert_prefix_prompt_shown(prompts)
        self.assertIn(str(self.home / ".local"), output)
        declined_prefix = self.message_static_prefix("npm_prefix_declined", "de")
        self.assertTrue(declined_prefix, "Die Ablehnung beginnt mit einem Platzhalter")
        self.assertIn(declined_prefix, output)
        self.assertEqual(
            [c for c in self.install_call_commands() if c[:2] == ["npm", "install"]],
            [],
        )
        self.assertEqual(code, 0, output)
        self.assert_harness_warning_shown(output)
        self.assertTrue((self.vibe / "_toolchain" / "bin" / "vibe").is_file())

    def test_accepting_user_local_prefix_prompt_installs_with_it(self):
        local_prefix = str(self.home / ".local")

        code, output, prompts = self.run_main(
            ["--vibe", str(self.vibe), "--no-register"],
            answers={"installieren": "j"},
            npm_prefix_answer="j",
            which=self.system_tools_present,
            platform=self.npm_platform(),
            runner=self.unwritable_prefix_runner(),
        )

        self.assert_prefix_prompt_shown(prompts)
        self.assertEqual(
            [c for c in self.install_call_commands() if c[:2] == ["npm", "install"]],
            [["npm", "install", "-g", "@opencode/cli", "--prefix", local_prefix]],
        )
        self.assertEqual(code, 0, output)
        self.assert_harness_warning_shown(output)
        self.assertTrue((self.vibe / "_toolchain" / "bin" / "vibe").is_file())

    def test_missing_system_tool_besides_opencode_still_exits_2(self):
        def which(name):
            if name == "git":
                return None
            return self.system_tools_present(name)

        injections, opened, probed = start_injections(ready=True)
        local_prefix = str(self.home / ".local")

        code, output, _ = self.run_main(
            ["--yes", "--install-deps", "--no-register", "--vibe", str(self.vibe)],
            which=which,
            platform=self.npm_platform(),
            runner=self.unwritable_prefix_runner(),
            no_start=False,
            injections=injections,
        )

        self.assertEqual(code, 2, output)
        self.assertIn("Unvollständig", output)
        self.assertNotIn(COMPLETION_DE, output)
        self.assertIn(
            ["npm", "install", "-g", "@opencode/cli", "--prefix", local_prefix],
            self.install_call_commands(),
        )
        self.assertIn(
            ["sudo", "dnf", "install", "-y", "git"],
            self.install_call_commands(),
        )
        self.assertFalse(
            any(command[-2:] == ["ui", "start"] for command, _ in self.calls),
            repr(self.calls),
        )
        self.assertEqual(opened, [])
        self.assertEqual(probed, [])

    def test_failed_npm_install_with_only_opencode_missing_aborts_without_dashboard_start(self):
        def failing_npm(command, *args, **kwargs):
            command = list(command)
            self.calls.append((command, kwargs))
            if command == ["npm", "config", "get", "prefix"]:
                unwritable = str(self.root / "system-prefix" / "lib")
                return subprocess.CompletedProcess(command, 0, unwritable + "\n", "")
            if command[:2] == ["npm", "install"]:
                return subprocess.CompletedProcess(command, 1, "", "npm kaputt")
            return subprocess.CompletedProcess(command, 0, "", "")

        injections, opened, probed = start_injections(ready=True)
        local_prefix = str(self.home / ".local")

        code, output, _ = self.run_main(
            ["--yes", "--install-deps", "--no-register", "--vibe", str(self.vibe)],
            which=self.system_tools_present,
            platform=self.npm_platform(),
            runner=failing_npm,
            no_start=False,
            injections=injections,
        )

        self.assertEqual(code, 2, output)
        self.assertIn(
            "Unvollständig: folgende Werkzeuge fehlen noch: opencode", output
        )
        self.assertIn(
            ["npm", "install", "-g", "@opencode/cli", "--prefix", local_prefix],
            self.install_call_commands(),
        )
        self.assertNotIn(COMPLETION_DE, output)
        self.assertNotIn(
            self.message_static_prefix("incomplete_harness_warning", "de"), output
        )
        self.assertFalse(
            any(command[-2:] == ["ui", "start"] for command, _ in self.calls),
            repr(self.calls),
        )
        self.assertEqual(opened, [])
        self.assertEqual(probed, [])

    def test_only_missing_opencode_without_install_starts_dashboard_with_warning(self):
        injections, opened, probed = start_injections(ready=True)

        code, output, _ = self.run_main(
            ["--yes", "--no-register", "--vibe", str(self.vibe)],
            which=self.system_tools_present,
            platform=self.npm_platform(),
            no_start=False,
            injections=injections,
        )

        self.assertEqual(code, 0, output)
        self.assertEqual(
            [c for c in self.install_call_commands() if c[:2] == ["npm", "install"]],
            [],
        )
        self.assertFalse(
            any(c[:2] == ["sudo", "dnf"] for c in self.install_call_commands()),
            repr(self.calls),
        )
        self.assert_harness_warning_shown(output)
        self.assertIn(COMPLETION_DE, output)
        self.assertTrue(
            any(command[-2:] == ["ui", "start"] for command, _ in self.calls),
            repr(self.calls),
        )
        self.assertTrue(probed, "Die Bereitschaft wurde nicht über /api/health geprüft")
        self.assertEqual(len(opened), 1, repr(opened))
        self.assertTrue((self.vibe / "_toolchain" / "bin" / "vibe").is_file())

    def test_opencode_in_user_local_bin_counts_as_present(self):
        candidate = self.home / ".local" / "bin" / "opencode"
        candidate.parent.mkdir(parents=True)
        candidate.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        candidate.chmod(0o755)

        code, output, _ = self.run_main(
            ["--yes", "--no-register", "--vibe", str(self.vibe)],
            which=self.system_tools_present,
            platform=self.npm_platform(),
        )

        self.assertEqual(code, 0, output)
        self.assertIn(COMPLETION_DE, output)
        self.assertNotIn("Unvollständig", output)
        self.assertEqual(
            [c for c in self.install_call_commands() if c[:2] == ["npm", "install"]],
            [],
        )

    def test_failed_package_command_is_reported(self):
        def failing(command, **kwargs):
            self.calls.append((command, kwargs))
            return subprocess.CompletedProcess(command, 1, "", "paket kaputt")

        code, output, _ = self.run_main(
            ["--vibe", str(self.vibe), "--no-register"],
            answers={"installieren": "j"},
            runner=failing,
        )
        self.assertEqual(code, 2)
        self.assertIn("endete mit Code 1", output)
        self.assertIn("paket kaputt", output)

    def test_missing_package_program_is_reported(self):
        def raising(command, **kwargs):
            self.calls.append((command, kwargs))
            raise OSError("kein Programm")

        code, output, _ = self.run_main(
            ["--vibe", str(self.vibe), "--no-register"],
            answers={"installieren": "j"},
            runner=raising,
        )
        self.assertEqual(code, 2)
        self.assertIn("FEHLER beim Start", output)

    def test_package_command_timeout_is_reported(self):
        def timing_out(command, **kwargs):
            self.calls.append((command, kwargs))
            raise subprocess.TimeoutExpired(command, 1800)

        code, output, _ = self.run_main(
            ["--vibe", str(self.vibe), "--no-register"],
            answers={"installieren": "j"},
            runner=timing_out,
        )
        self.assertEqual(code, 2)
        self.assertIn("30 Minuten", output)

    def test_install_deps_flag_works_without_terminal(self):
        code, _, _ = self.run_main(
            ["--yes", "--install-deps", "--no-register", "--vibe", str(self.vibe)],
            interactive=False,
        )
        self.assertEqual(code, 2)
        self.assertEqual(
            self.install_call_commands()[0],
            ["sudo", "dnf", "install", "-y", "git", "tmux", "util-linux", "curl"],
        )

    def test_successful_install_with_all_tools_returns_zero(self):
        code, output, _ = self.run_main(
            ["--yes", "--no-register", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
        )
        self.assertEqual(code, 0)
        self.assertIn("Fertig", output)
        self.assertTrue((self.vibe / "_toolchain" / "bin" / "vibe").is_file())
        self.assertEqual(self.calls, [])

    # --- GH-447: Startbefehl, wenn ~/.local/bin nicht im PATH liegt ---------
    def _launcher_path(self):
        return self.home / ".local" / "bin" / "vibe"

    def _next_steps_line(self, output, prefix):
        lines = [
            line.strip() for line in output.splitlines()
            if line.strip().startswith(prefix)
        ]
        self.assertEqual(len(lines), 1, output)
        return lines[0]

    def _assert_path_hint(self, output, lang="de"):
        # Sofort nutzbare PATH-Ergänzung für diese Shell ...
        self.assertRegex(output, r"export PATH=[^\n]*\.local/bin[^\n]*")
        # ... und der Hinweis auf die dauerhafte Ergänzung im Profil.
        self.assertRegex(output, r"(?:~|\$HOME)/\.(?:bashrc|profile)\b")
        # Der Hinweis gilt auch für nutzerlokal installierte Befehle.
        self.assertTrue(
            "pip install --user" in output or "~/.local/bin" in output,
            "Kein Bezug auf pip install --user bzw. ~/.local/bin:\n" + output,
        )
        if lang == "de":
            self.assertRegex(
                output,
                r"(?i)nicht[^\n]*PATH|PATH[^\n]*nicht|fehlt[^\n]*PATH|PATH[^\n]*fehlt",
            )
        else:
            self.assertRegex(
                output,
                r"(?i)not (in|on)[^\n]*PATH|PATH[^\n]*not|missing from[^\n]*PATH"
                r"|PATH[^\n]*missing|does not[^\n]*PATH|is not[^\n]*PATH",
            )

    def _run_copied_next_steps(self, line, prefix):
        """Führt die ausgegebene Befehlszeile unverändert in einer Shell aus."""
        command = line[len(prefix):].strip()
        self.assertTrue(command, line)
        env = {
            "HOME": str(self.home),
            "PATH": "/usr/bin:/bin",
            "LANG": "de_DE.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        result = subprocess.run(
            command, shell=True, executable="/bin/sh", env=env,
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(
            result.returncode, 0,
            f"Copy-Paste-Befehl {command!r} fehlgeschlagen: "
            f"stdout={result.stdout!r} stderr={result.stderr!r}",
        )
        return result

    def test_next_steps_use_absolute_launcher_path_when_local_bin_not_in_path(self):
        launcher = self._launcher_path()
        code, output, _ = self.run_main(
            ["--yes", "--no-register", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"PATH": "/usr/bin:/bin", "LANG": "de_DE.UTF-8"},
        )
        self.assertEqual(code, 0, output)
        self.assertIn(COMPLETION_DE, output)
        self.assertTrue(launcher.is_symlink(), output)
        line = self._next_steps_line(output, "Nächste Schritte: ")
        self.assertIn(
            f"{launcher} list | {launcher} doctor | {launcher} ui", line
        )
        self.assertNotIn("Nächste Schritte: vibe list", output)
        self.assertNotIn("vibe list | vibe doctor | vibe ui", output)
        self._assert_path_hint(output, "de")
        # Das Shell-Profil wird nicht automatisch verändert.
        self.assertFalse((self.home / ".profile").exists())
        self.assertFalse((self.home / ".bashrc").exists())
        # Die ausgegebene Zeile funktioniert per Copy-Paste bei unverändertem PATH.
        self._run_copied_next_steps(line, "Nächste Schritte: ")

    def test_next_steps_use_absolute_launcher_path_in_english_when_local_bin_not_in_path(self):
        launcher = self._launcher_path()
        code, output, _ = self.run_main(
            ["--yes", "--lang", "en", "--no-register", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"PATH": "/usr/bin:/bin"},
        )
        self.assertEqual(code, 0, output)
        self.assertIn(COMPLETION_EN, output)
        self.assertTrue(launcher.is_symlink(), output)
        line = self._next_steps_line(output, "Next steps: ")
        self.assertIn(
            f"{launcher} list | {launcher} doctor | {launcher} ui", line
        )
        self.assertNotIn("Next steps: vibe list", output)
        self.assertNotIn("vibe list | vibe doctor | vibe ui", output)
        self._assert_path_hint(output, "en")
        self._run_copied_next_steps(line, "Next steps: ")

    def test_next_steps_quote_launcher_path_with_spaces_when_local_bin_not_in_path(self):
        self.home = self.root / "home mit leerzeichen"
        self.home.mkdir()
        launcher = self._launcher_path()
        code, output, _ = self.run_main(
            ["--yes", "--no-register", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"PATH": "/usr/bin:/bin", "LANG": "de_DE.UTF-8"},
        )
        self.assertEqual(code, 0, output)
        self.assertTrue(launcher.is_symlink(), output)
        line = self._next_steps_line(output, "Nächste Schritte: ")
        quoted = shlex.quote(str(launcher))
        double_quoted = '"' + str(launcher) + '"'
        self.assertTrue(
            any(
                expected in line
                for expected in (
                    f"{quoted} list | {quoted} doctor | {quoted} ui",
                    f"{double_quoted} list | {double_quoted} doctor | {double_quoted} ui",
                )
            ),
            "Launcher-Pfad mit Leerzeichen nicht shell-quoted:\n" + line,
        )
        self.assertNotIn("Nächste Schritte: vibe list", output)
        self._run_copied_next_steps(line, "Nächste Schritte: ")

    def test_next_steps_keep_bare_commands_when_local_bin_in_path(self):
        launcher_dir = self.home / ".local" / "bin"
        launcher = self._launcher_path()
        code, output, _ = self.run_main(
            ["--yes", "--no-register", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={
                "PATH": f"/usr/bin:{launcher_dir}:/bin",
                "LANG": "de_DE.UTF-8",
            },
        )
        self.assertEqual(code, 0, output)
        self.assertIn(COMPLETION_DE, output)
        line = self._next_steps_line(output, "Nächste Schritte: ")
        self.assertEqual(line, "Nächste Schritte: vibe list | vibe doctor | vibe ui")
        self.assertNotIn(f"{launcher} list", output)
        self.assertNotIn("export PATH=", output)
        self.assertNotIn("pip install --user", output)

    def test_next_steps_unchanged_on_windows_when_local_bin_not_in_path(self):
        launcher = self._launcher_path()
        code, output, _ = self.run_main(
            ["--yes", "--no-register", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            platform=platform_info(system="Windows"),
            environ_extra={"PATH": "/usr/bin:/bin", "LANG": "de_DE.UTF-8"},
        )
        self.assertEqual(code, 0, output)
        line = self._next_steps_line(output, "Nächste Schritte: ")
        self.assertEqual(line, "Nächste Schritte: vibe list | vibe doctor | vibe ui")
        self.assertNotIn(f"{launcher} list", output)
        self.assertNotIn("export PATH=", output)

    def test_no_launcher_does_not_print_absolute_path_command_when_local_bin_not_in_path(self):
        launcher = self._launcher_path()
        code, output, _ = self.run_main(
            ["--yes", "--no-launcher", "--no-register", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"PATH": "/usr/bin:/bin", "LANG": "de_DE.UTF-8"},
        )
        self.assertEqual(code, 0, output)
        self.assertFalse(launcher.exists())
        self.assertFalse(launcher.is_symlink())
        for suffix in ("list", "doctor", "ui"):
            self.assertNotIn(f"{launcher} {suffix}", output)

    def test_next_steps_use_caller_path_not_mutated_environ_after_user_local_npm_install(self):
        # Der Aufrufer-PATH enthält ~/.local/bin nicht; erst die nutzerlokale
        # npm-Installation stellt es in die (mutierte) Kopie von environ voran.
        # Maßgeblich für die Next-Steps-Ausgabe bleibt der Aufrufer-PATH.
        launcher_dir = self.home / ".local" / "bin"
        launcher = self._launcher_path()
        local_prefix = str(self.home / ".local")

        code, output, _ = self.run_main(
            ["--yes", "--install-deps", "--no-register", "--vibe", str(self.vibe)],
            which=self.system_tools_present,
            platform=self.npm_platform(),
            runner=self.unwritable_prefix_runner(),
            environ_extra={"PATH": "/usr/bin:/bin", "LANG": "de_DE.UTF-8"},
        )

        self.assertEqual(code, 0, output)
        # Vorbedingung: Die nutzerlokale npm-Installation hat stattgefunden und
        # <home>/.local/bin an den Anfang des mutierten environ-PATH gestellt.
        self.assertIn(
            ["npm", "install", "-g", "@opencode/cli", "--prefix", local_prefix],
            self.install_call_commands(),
        )
        self.assertEqual(
            self.last_environ["PATH"].split(os.pathsep)[0],
            str(launcher_dir),
            output,
        )
        # Trotz des mutierten environ bleiben die Next Steps an den
        # Aufrufer-PATH gebunden: voller Launcher-Pfad plus PATH-Hinweis.
        line = self._next_steps_line(output, "Nächste Schritte: ")
        self.assertIn(
            f"{launcher} list | {launcher} doctor | {launcher} ui", line
        )
        self.assertNotIn("Nächste Schritte: vibe list", output)
        self.assertNotIn("vibe list | vibe doctor | vibe ui", output)
        self._assert_path_hint(output, "de")

    def test_abort_on_mode_question_changes_nothing(self):
        toolchain = self.vibe / "_toolchain" / "bin"
        toolchain.mkdir(parents=True)
        (toolchain / "vibe").write_text("ALT\n", encoding="utf-8")
        code, output, _ = self.run_main(
            ["--vibe", str(self.vibe)],
            answers={"Bestehende": "q"},
        )
        self.assertEqual(code, 1)
        self.assertIn("abgebrochen", output.lower())
        self.assertEqual((toolchain / "vibe").read_text(encoding="utf-8"), "ALT\n")

    def test_reuse_is_default_for_existing_installation_without_terminal(self):
        toolchain = self.vibe / "_toolchain" / "bin"
        toolchain.mkdir(parents=True)
        (toolchain / "vibe").write_text("ALT\n", encoding="utf-8")
        code, _, _ = self.run_main(
            ["--yes", "--no-register", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            interactive=False,
        )
        self.assertEqual(code, 0)
        self.assertEqual((toolchain / "vibe").read_text(encoding="utf-8"), "ALT\n")

    # --- GH-296 A: Sprache -------------------------------------------------
    def test_lang_flag_en_produces_english_completion(self):
        code, output, _ = self.run_main(
            ["--yes", "--lang", "en", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
        )
        self.assertEqual(code, 0, output)
        self.assertIn(COMPLETION_EN, output)
        self.assertNotIn(COMPLETION_DE, output)

    def test_lang_flag_de_produces_german_completion(self):
        code, output, _ = self.run_main(
            ["--yes", "--lang", "de", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
        )
        self.assertEqual(code, 0, output)
        self.assertIn(COMPLETION_DE, output)
        self.assertNotIn(COMPLETION_EN, output)

    def test_lang_from_lang_environment_is_german(self):
        code, output, _ = self.run_main(
            ["--yes", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"LANG": "de_DE.UTF-8"},
        )
        self.assertEqual(code, 0, output)
        self.assertIn(COMPLETION_DE, output)

    def test_lang_from_lang_environment_is_english(self):
        code, output, _ = self.run_main(
            ["--yes", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"LANG": "en_US.UTF-8"},
        )
        self.assertEqual(code, 0, output)
        self.assertIn(COMPLETION_EN, output)

    def test_lang_from_lc_all_is_used_without_lang(self):
        code, output, _ = self.run_main(
            ["--yes", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"LANG": "", "LC_ALL": "de_DE.UTF-8"},
        )
        self.assertEqual(code, 0, output)
        self.assertIn(COMPLETION_DE, output)

    def test_lang_falls_back_to_english_without_locale(self):
        # ``None`` entfernt die Schlüssel: keine Locale im strengen Sinn.
        # Der Installer muss auf Englisch zurückfallen, nicht auf Deutsch.
        code, output, _ = self.run_main(
            ["--yes", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"LANG": None, "LC_ALL": None},
        )
        self.assertEqual(code, 0, output)
        self.assertIn(COMPLETION_EN, output)

    def test_lang_flag_overrides_the_environment(self):
        code, output, _ = self.run_main(
            ["--yes", "--lang", "en", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"LANG": "de_DE.UTF-8"},
        )
        self.assertEqual(code, 0, output)
        self.assertIn(COMPLETION_EN, output)
        self.assertNotIn(COMPLETION_DE, output)

    def test_windows_ui_language_is_used_only_on_windows(self):
        win = platform_info(system="Windows")
        code, output, _ = self.run_main(
            ["--yes", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            platform=win,
            environ_extra={"LANG": "", "LC_ALL": ""},
            injections={"ui_language": "de-DE"},
        )
        self.assertEqual(code, 0, output)
        self.assertIn(COMPLETION_DE, output)

    def test_ui_language_is_ignored_on_linux(self):
        code, output, _ = self.run_main(
            ["--yes", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"LANG": "", "LC_ALL": ""},
            injections={"ui_language": "de-DE"},
        )
        self.assertEqual(code, 0, output)
        self.assertIn(COMPLETION_EN, output)

    # --- GH-412 A: Sprache in ui.json übernehmen -------------------------
    def _ui_json(self):
        """Inhalt der ``ui.json`` im (Test-)Installationszustand."""
        path = self.vibe / "_toolchain" / "ui.json"
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def test_lang_flag_de_saves_the_resolved_language_to_ui_json(self):
        """Vorbedingung: frische Installation ohne ``ui.json``.
        Aktion: Setup mit ``--lang de``. Erwartung: Der Installer schreibt
        die aufgelöste Sprache nach ``<state>/ui.json`` (hier das
        Installationsziel ``_toolchain``), sodass das Dashboard komplett
        deutsch startet. Fehlerfall heute: ``ui.json`` fehlt und das
        Dashboard fällt auf den englischen Standard zurück.
        """
        code, output, _ = self.run_main(
            ["--yes", "--lang", "de", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
        )
        self.assertEqual(code, 0, output)
        self.assertEqual(
            "de", (self._ui_json() or {}).get("language"),
            "Der Installer hat die --lang-Sprache nicht in ui.json "
            "gespeichert: " + repr(self._ui_json()))

    def test_lang_from_the_environment_is_saved_to_ui_json(self):
        """Vorbedingung: frische Installation ohne ``ui.json``, keine
        ``--lang``-Angabe, aber deutsche Locale. Aktion: Setup nur mit
        ``LANG=de_DE.UTF-8``. Erwartung: Die aufgelöste Sprache (nicht nur
        ein ausdrückliches Flag) landet in ``ui.json``. Fehlerfall heute:
        die Locale beeinflusst nur die Installer-Ausgabe, das Dashboard
        startet englisch.
        """
        code, output, _ = self.run_main(
            ["--yes", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"LANG": "de_DE.UTF-8"},
        )
        self.assertEqual(code, 0, output)
        self.assertEqual(
            "de", (self._ui_json() or {}).get("language"),
            "Die aus der Locale aufgelöste Sprache steht nicht in "
            "ui.json: " + repr(self._ui_json()))

    def test_existing_ui_language_is_never_overwritten_by_the_installer(self):
        """Vorbedingung: bestehende Installation mit ``ui.json``
        (``language: en`` plus Password-Hash und Allowlist aus der
        Dashboard-Nutzung). Aktion: Erneuter Setup mit ``--lang de``.
        Erwartung: Die bestehende Nutzerwahl bleibt ``en`` und die
        übrigen Felder (Passwort-Hash, Allowlist) sind unverändert
        erhalten. Fehlerfall: der Installer überschreibt die vorhandene
        Sprache oder löscht andere ``ui.json``-Felder.
        """
        code, output, _ = self.run_main(
            ["--yes", "--lang", "en", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
        )
        self.assertEqual(code, 0, output)
        path = self.vibe / "_toolchain" / "ui.json"
        self.assertTrue(path.is_file(), output)
        data = json.loads(path.read_text(encoding="utf-8"))
        password_hash = {
            "algo": "pbkdf2_sha256", "salt": "00ff", "hash": "aabb",
            "iterations": 200000,
        }
        data.update({"password_hash": password_hash,
                     "allowlist": ["127.0.0.1"]})
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

        code, output, _ = self.run_main(
            ["--yes", "--lang", "de", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            interactive=False,
        )
        self.assertEqual(code, 0, output)
        data = self._ui_json() or {}
        self.assertEqual(
            "en", data.get("language"),
            "Der Installer hat eine vorhandene ui.json-Sprache "
            "überschrieben: " + repr(data))
        self.assertEqual(password_hash, data.get("password_hash"))
        self.assertEqual(["127.0.0.1"], data.get("allowlist"))

    def test_dry_run_with_lang_de_writes_no_ui_json(self):
        """Vorbedingung: frische Installation. Aktion: Setup mit
        ``--dry-run --lang de``. Erwartung: Die Vorschau schreibt nichts,
        auch keine ``ui.json``. Fehlerfall: die Sprachübernahme läuft
        schon vor dem Trockenlauf-Zweig und verändert die Installation.
        """
        code, output, _ = self.run_main(
            ["--yes", "--dry-run", "--lang", "de", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
        )
        self.assertEqual(code, 0, output)
        self.assertIsNone(
            self._ui_json(),
            "Der Trockenlauf hat eine ui.json geschrieben")

    # --- GH-296 B: Workspace-Standard --------------------------------------
    def test_non_interactive_default_workspace_is_documented_path(self):
        code, output, _ = self.run_main(
            ["--yes"],
            interactive=False,
            which=lambda name: "/fake/" + name,
            environ_extra={"LANG": "de_DE.UTF-8"},
        )
        default_ws = self.home / DEFAULT_WORKSPACE_NAME
        self.assertEqual(code, 0, output)
        self.assertIn(str(default_ws), output)
        self.assertIn("VIBE", output)
        self.assertIn("Standard", output)
        self.assertTrue(default_ws.is_dir(), output)
        self.assertNotIn("VibeCode", output)

    def test_interactive_workspace_prompt_shows_default_and_enter_accepts(self):
        code, output, prompts = self.run_main(
            [],
            interactive=True,
            answers={},
            which=lambda name: "/fake/" + name,
            environ_extra={"LANG": "de_DE.UTF-8"},
        )
        workspace_prompts = [p for p in prompts if "Workspace (Projektordner)" in p]
        self.assertTrue(workspace_prompts, repr(prompts))
        self.assertIn("[" + str(self.home / DEFAULT_WORKSPACE_NAME) + "]", workspace_prompts[0])
        self.assertEqual(code, 0, output)
        self.assertTrue((self.home / DEFAULT_WORKSPACE_NAME).is_dir(), output)

    def test_yes_without_vibe_keeps_the_configured_workspace(self):
        configured = self.root / "Konfiguriert"
        config = self.home / ".config" / "vibe" / "config.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"profiles": {"prod": {
            "workspace": str(configured),
            "install": str(self.vibe / "_toolchain"),
            "runtime": str(self.vibe / "_logs"),
        }}}, indent=2) + "\n", encoding="utf-8")

        code, output, _ = self.run_main(
            ["--yes"],
            interactive=False,
            which=lambda name: "/fake/" + name,
            environ_extra={"LANG": "de_DE.UTF-8"},
        )

        self.assertEqual(code, 0, output)
        self.assertIn(str(configured), output)
        self.assertNotIn(str(self.home / DEFAULT_WORKSPACE_NAME), output)
        self.assertEqual(
            json.loads(config.read_text(encoding="utf-8"))["profiles"]["prod"]["workspace"],
            str(configured),
        )

    def test_vibe_environment_workspace_wins_over_the_default(self):
        from_environment = self.root / "AusUmgebung"
        code, output, _ = self.run_main(
            ["--yes"],
            interactive=False,
            which=lambda name: "/fake/" + name,
            environ_extra={"VIBE": str(from_environment), "LANG": "de_DE.UTF-8"},
        )
        self.assertEqual(code, 0, output)
        self.assertIn(str(from_environment), output)
        self.assertNotIn(str(self.home / DEFAULT_WORKSPACE_NAME), output)

    # --- GH-296 C: Harness-Frage ------------------------------------------
    def test_interactive_harness_prompt_offers_only_opencode(self):
        code, output, prompts = self.run_main(
            ["--vibe", str(self.vibe)],
            interactive=True,
            answers={},
            which=lambda name: "/fake/" + name,
            environ_extra={"LANG": "de_DE.UTF-8"},
        )
        harness_prompts = [p for p in prompts if "Harness" in p]
        self.assertTrue(harness_prompts, repr(prompts))
        self.assertIn("Harness für Agentenläufe: OpenCode [opencode]: ", harness_prompts[0])
        self.assertNotIn("opencode/pi", harness_prompts[0])
        self.assertEqual(code, 0, output)
        selection = json.loads(
            (self.vibe / "_toolchain" / "harness.json").read_text(encoding="utf-8")
        )
        self.assertEqual(selection["harness"], "opencode")

    def test_harness_prompt_names_opencode_prerequisites(self):
        code, output, prompts = self.run_main(
            ["--vibe", str(self.vibe)],
            interactive=True,
            answers={},
            which=lambda name: "/fake/" + name,
            environ_extra={"LANG": "de_DE.UTF-8"},
        )
        combined = output + "\n" + "\n".join(prompts)
        self.assertIn("npm install -g @opencode/cli", combined)
        self.assertIn("vibe models", combined)
        self.assertIn("OAuth", combined)

    # --- GH-296 D: Abhängigkeiten -----------------------------------------
    def test_old_python_fails_early_with_an_update_hint(self):
        from unittest import mock
        out = io.StringIO()
        with mock.patch.object(setup, "python_ok", return_value=False):
            code = setup.main(
                ["--yes", "--vibe", str(self.vibe),
                 "--install", str(self.vibe / "_toolchain"),
                 "--logs", str(self.vibe / "_logs")],
                input_fn=lambda prompt: "",
                output=lambda text="": out.write(str(text) + "\n"),
                which=lambda name: "/fake/" + name,
                runner=self.runner,
                platform_info=self.platform,
                home=self.home,
                kit=self.kit,
                interactive=False,
                is_root=False,
                has_sudo=True,
                environ=hermetic_environ(self.home, os.environ.get("PATH", "")),
            )
        output = out.getvalue()
        self.assertEqual(code, 1, output)
        self.assertIn("Python", output)
        self.assertIn("3.8", output)
        self.assertFalse((self.vibe / "_toolchain").exists())

    def test_missing_tools_show_a_copyable_collective_command_linux(self):
        code, output, _ = self.run_main(
            ["--vibe", str(self.vibe), "--no-register"],
            answers={"installieren": "n"},
            which=lambda name: None,
            environ_extra={"LANG": "de_DE.UTF-8"},
        )
        self.assertEqual(code, 2, output)
        self.assertIn("sudo dnf install -y git tmux util-linux curl", output)

    def test_missing_tools_show_a_copyable_collective_command_windows(self):
        win = platform_info(
            system="Windows",
            which=lambda name: "/fake/npm" if name == "npm" else None,
        )
        code, output, _ = self.run_main(
            ["--vibe", str(self.vibe), "--no-register"],
            answers={"installieren": "n"},
            which=lambda name: None,
            platform=win,
            environ_extra={"LANG": "de_DE.UTF-8"},
        )
        self.assertEqual(code, 2, output)
        self.assertIn("winget install --id Git.Git -e", output)
        self.assertIn("npm install -g @opencode/cli", output)

    # --- GH-296 E: Abschluss und Start ------------------------------------
    def test_successful_install_starts_dashboard_and_opens_setup_url(self):
        injections, opened, probed = start_injections(ready=True)
        code, output, _ = self.run_main(
            ["--yes", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"VIBE_UI_BIND": "127.0.0.1", "VIBE_UI_PORT": "8791"},
            no_start=False,
            injections=injections,
        )
        self.assertEqual(code, 0, output)
        self.assertTrue(COMPLETION_DE in output or COMPLETION_EN in output, output)
        self.assertTrue(
            any(command[-2:] == ["ui", "start"] for command, _ in self.calls),
            repr(self.calls),
        )
        self.assertTrue(probed, "Die Bereitschaft wurde nicht über /api/health geprüft")
        self.assertEqual(len(opened), 1, repr(opened))
        self.assertIn("#/setup", opened[0])
        self.assertIn("127.0.0.1:8791", opened[0])

    def test_opener_result_controls_manual_setup_hint(self):
        """opener() False meldet die manuelle Adresse, None bleibt Erfolg.

        Die Erfolgsmeldung enthält dieselbe URL; daher wird nicht auf die URL,
        sondern auf den eindeutigen Hinweistext geprüft.
        """
        manual_hints = ("Bitte die Einrichtung manuell", "Please open the setup manually")
        manual_url = "http://127.0.0.1:8791/#/setup"
        for opener_result in (False, None):
            with self.subTest(opener_result=opener_result):
                self.calls.clear()
                injections, opened, probed = start_injections(
                    ready=True, opener_result=opener_result
                )
                code, output, _ = self.run_main(
                    ["--yes", "--vibe", str(self.vibe)],
                    which=lambda name: "/fake/" + name,
                    environ_extra={"VIBE_UI_BIND": "127.0.0.1", "VIBE_UI_PORT": "8791"},
                    no_start=False,
                    injections=injections,
                )
                self.assertEqual(code, 0, output)
                self.assertTrue(
                    any(command[-2:] == ["ui", "start"] for command, _ in self.calls),
                    repr(self.calls),
                )
                self.assertTrue(probed, "Die Bereitschaft wurde nicht über /api/health geprüft")
                self.assertEqual(len(opened), 1, repr(opened))
                self.assertIn("#/setup", opened[0])
                self.assertIn(manual_url, output)
                has_manual_hint = any(hint in output for hint in manual_hints)
                if opener_result is False:
                    self.assertTrue(has_manual_hint, output)
                else:
                    self.assertFalse(has_manual_hint, output)

    def test_probe_timeout_names_manual_url_and_keeps_success(self):
        injections, opened, probed = start_injections(ready=False)
        code, output, _ = self.run_main(
            ["--yes", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"VIBE_UI_BIND": "127.0.0.1", "VIBE_UI_PORT": "8791"},
            no_start=False,
            injections=injections,
        )
        self.assertEqual(code, 0, output)
        self.assertIn("http://127.0.0.1:8791/#/setup", output)
        self.assertEqual(opened, [], "Bei fehlgeschlagener Bereitschaft darf kein Browser geöffnet werden")

    def test_failed_dashboard_start_names_manual_url_and_keeps_success(self):
        def failing_start(command, **kwargs):
            self.calls.append((command, kwargs))
            if command[-2:] == ["ui", "start"]:
                return subprocess.CompletedProcess(command, 1, "", "start fehlgeschlagen")
            return subprocess.CompletedProcess(command, 0, "", "")

        injections, opened, probed = start_injections(ready=True)
        code, output, _ = self.run_main(
            ["--yes", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            environ_extra={"VIBE_UI_BIND": "127.0.0.1", "VIBE_UI_PORT": "8791"},
            no_start=False,
            injections=injections,
            runner=failing_start,
        )
        self.assertEqual(code, 0, output)
        self.assertIn("http://127.0.0.1:8791/#/setup", output)
        self.assertEqual(opened, [])

    def test_no_start_skips_dashboard_and_browser(self):
        injections, opened, probed = start_injections(ready=True)
        code, output, _ = self.run_main(
            ["--yes", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            no_start=True,
            injections=injections,
        )
        self.assertEqual(code, 0, output)
        self.assertFalse(
            any(command[-2:] == ["ui", "start"] for command, _ in self.calls),
            repr(self.calls),
        )
        self.assertEqual(opened, [])
        self.assertEqual(probed, [])

    def test_dry_run_does_not_start_dashboard(self):
        injections, opened, probed = start_injections(ready=True)
        code, output, _ = self.run_main(
            ["--yes", "--dry-run", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            no_start=False,
            injections=injections,
        )
        self.assertEqual(code, 0, output)
        self.assertEqual(opened, [])
        self.assertEqual(probed, [])
        self.assertFalse(
            any(command[-2:] == ["ui", "start"] for command, _ in self.calls),
            repr(self.calls),
        )


class YesFlagPromptTest(unittest.TestCase):
    """F1-5: ``--yes`` darf keine Rückfragen mehr auslösen.

    Ursache des 120-s-Timeouts: ``setup-vibe.py`` fragte Installationsort,
    Logverzeichnis und fehlende Abhängigkeiten ab, sobald stdin ein TTY war —
    unabhängig von ``--yes``. Im Terminal blockierte das bis zum Testlimit,
    ohne TTY brach der Lauf mit ``EOFError`` ab. Die Tests rufen ``main()``
    deshalb mit ``interactive=True`` auf und zeichnen jeden ``input_fn``-Aufruf
    auf; jede Rückfrage ist hier der Fehler.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.kit = make_kit(self.root / "kit")
        self.vibe = self.root / "Vibe"
        self.home = self.root / "home"
        self.home.mkdir()
        self.platform = platform_info(os_release={"ID": "fedora", "VERSION_ID": "44"})
        self.calls = []
        self.prompts = []

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def runner(self, command, **kwargs):
        self.calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "", "")

    def run_main(self, args, which=None, extra_paths=True, no_start=True,
                 environ_extra=None, injections=None):
        out = io.StringIO()
        args = list(args)
        if no_start and "--no-start" not in args:
            args.append("--no-start")
        if extra_paths:
            args += [
                "--install", str(self.vibe / "_toolchain"),
                "--logs", str(self.vibe / "_logs"),
            ]
        environ = hermetic_environ(
            self.home, os.environ.get("PATH", ""), environ_extra
        )

        def input_fn(prompt):
            self.prompts.append(prompt)
            return ""

        kwargs = dict(
            input_fn=input_fn,
            output=lambda text="": out.write(str(text) + "\n"),
            which=which,
            runner=self.runner,
            platform_info=self.platform,
            home=self.home,
            kit=self.kit,
            interactive=True,
            is_root=False,
            has_sudo=True,
            environ=environ,
        )
        kwargs.update(injections or {})
        code = setup.main(args, **kwargs)
        return code, out.getvalue()

    def test_yes_does_not_ask_for_install_or_log_directories(self):
        # Ohne --install/--logs wären Installationsort und Logverzeichnis
        # genau die beiden Rückfragen, die den Wrapper-Test blockierten.
        code, output = self.run_main(
            ["--yes", "--update", "--no-launcher", "--no-register",
             "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
            extra_paths=False,
        )

        self.assertEqual(self.prompts, [], "Rückfragen trotz --yes: " + repr(self.prompts))
        self.assertEqual(code, 0, output)
        self.assertTrue((self.vibe / "_toolchain" / "bin" / "vibe").is_file())

    def test_yes_with_install_deps_installs_without_asking(self):
        code, output = self.run_main(
            ["--yes", "--install-deps", "--no-launcher", "--no-register",
             "--vibe", str(self.vibe)],
            which=lambda name: None,
        )

        self.assertEqual(self.prompts, [], "Rückfragen trotz --yes: " + repr(self.prompts))
        # Die übrigen Werkzeuge werden installiert; eine lesende
        # npm-Prefix-Abfrage ist kein Installationsbefehl.
        self.assertEqual(code, 2, output)
        self.assertEqual(
            [
                command for command, _ in self.calls
                if command != ["npm", "config", "get", "prefix"]
            ],
            [["sudo", "dnf", "install", "-y", "git", "tmux", "util-linux", "curl"]],
        )

    def test_yes_without_install_deps_neither_asks_nor_installs(self):
        code, output = self.run_main(
            ["--yes", "--no-launcher", "--no-register", "--vibe", str(self.vibe)],
            which=lambda name: None,
        )

        self.assertEqual(self.prompts, [], "Rückfragen trotz --yes: " + repr(self.prompts))
        self.assertEqual(
            [
                command for command, _ in self.calls
                if command != ["npm", "config", "get", "prefix"]
            ],
            [],
            "--yes ohne --install-deps darf nichts installieren",
        )
        self.assertEqual(code, 2, output)


class DefaultProfileProtectionTest(unittest.TestCase):
    """F1-7: Ein eigenes Installationsziel darf ``profiles.prod`` nicht umschreiben.

    Die persönliche Konfiguration gehört der laufenden Installation. Ein Setup
    in ein anderes Ziel überschrieb ``profiles.prod`` bisher kommentarlos
    (B17-Lücke). Ohne ``--set-default`` bleibt die Datei deshalb byte-gleich;
    der Lauf endet erfolgreich und nennt den Ausweg. Ist das Ziel gleich oder
    fehlt der ``install``-Eintrag, bleibt das bisherige Schreibverhalten.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.kit = make_kit(self.root / "kit")
        self.home = self.root / "home"
        self.home.mkdir()
        self.config = self.home / ".config" / "vibe" / "config.json"
        self.platform = platform_info(os_release={"ID": "fedora", "VERSION_ID": "44"})
        self.configured_workspace = self.root / "Bestand" / "Workspace"
        self.configured_install = self.root / "Bestand" / "Toolchain"
        self.configured_runtime = self.root / "Bestand" / "Logs"
        self.workspace = self.root / "Neu" / "Workspace"
        self.install = self.root / "Neu" / "Toolchain"
        self.logs = self.root / "Neu" / "Logs"

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def seed_config(self, prod):
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(
            json.dumps({"profiles": {"prod": prod}}, indent=2) + "\n",
            encoding="utf-8",
        )

    def seed_existing_installation(self):
        self.seed_config(
            {
                "workspace": str(self.configured_workspace),
                "install": str(self.configured_install),
                "runtime": str(self.configured_runtime),
            }
        )

    def prod(self):
        return json.loads(self.config.read_text(encoding="utf-8"))["profiles"]["prod"]

    def run_main(self, *extra):
        out = io.StringIO()
        prompts = []

        def input_fn(prompt):
            prompts.append(prompt)
            return ""

        code = setup.main(
            ["--yes", "--update", "--no-launcher", "--no-register", "--no-start",
             "--vibe", str(self.workspace),
             "--install", str(self.install),
             "--logs", str(self.logs), *extra],
            input_fn=input_fn,
            output=lambda text="": out.write(str(text) + "\n"),
            which=lambda name: "/fake/" + name,
            runner=lambda command, **kwargs: subprocess.CompletedProcess(
                command, 0, "", ""
            ),
            platform_info=self.platform,
            home=self.home,
            kit=self.kit,
            interactive=True,
            is_root=False,
            has_sudo=True,
            environ=hermetic_environ(self.home, os.environ.get("PATH", "")),
        )
        return code, out.getvalue(), prompts

    def test_a_different_install_target_leaves_the_default_profile_untouched(self):
        self.seed_existing_installation()
        before = self.config.read_bytes()

        code, output, prompts = self.run_main()

        self.assertEqual(prompts, [], "Rückfragen trotz --yes: " + repr(prompts))
        self.assertEqual(code, 0, output)
        self.assertEqual(
            self.config.read_bytes(), before,
            "profiles.prod wurde trotz abweichendem Installationsziel umgeschrieben",
        )
        # Auch keine Sicherungskopie anlegen: die Datei bleibt unangetastet.
        self.assertEqual(
            sorted(path.name for path in self.config.parent.iterdir()),
            ["config.json"],
        )
        self.assertIn("nicht geändert", output)
        self.assertIn("--set-default", output)

    def test_set_default_repoints_the_default_profile(self):
        self.seed_existing_installation()

        code, output, _ = self.run_main("--set-default")

        self.assertEqual(code, 0, output)
        prod = self.prod()
        self.assertEqual(prod["workspace"], str(self.workspace))
        self.assertEqual(prod["install"], str(self.install))
        self.assertEqual(prod["runtime"], str(self.logs))

    def test_the_same_install_target_is_written_as_before(self):
        self.seed_config(
            {
                "workspace": str(self.configured_workspace),
                "install": str(self.install),
                "runtime": str(self.configured_runtime),
            }
        )

        code, output, _ = self.run_main()

        self.assertEqual(code, 0, output)
        prod = self.prod()
        self.assertEqual(prod["workspace"], str(self.workspace))
        self.assertEqual(prod["install"], str(self.install))
        self.assertEqual(prod["runtime"], str(self.logs))

    def test_a_profile_without_an_install_key_is_written(self):
        self.seed_config({"workspace": str(self.configured_workspace)})

        code, output, _ = self.run_main()

        self.assertEqual(code, 0, output)
        prod = self.prod()
        self.assertEqual(prod["workspace"], str(self.workspace))
        self.assertEqual(prod["install"], str(self.install))
        self.assertEqual(prod["runtime"], str(self.logs))

    def test_dry_run_states_that_the_default_profile_stays_unchanged(self):
        self.seed_existing_installation()
        before = self.config.read_bytes()

        code, output, _ = self.run_main("--dry-run")

        self.assertEqual(code, 0, output)
        self.assertEqual(self.config.read_bytes(), before)
        flat = " ".join(output.split())
        self.assertIn("--set-default", flat)
        self.assertIn(str(self.configured_install), flat)
        self.assertTrue(
            "unverändert" in flat or "nicht geändert" in flat,
            "Vorschau verschweigt die unveränderte Konfiguration:\n" + output,
        )


class DataDirectorySetupTest(unittest.TestCase):
    """GH-174: Die Datenablage ist wie Workspace, Installation und Logs wählbar.

    Der Setup fragte bisher nur Workspace, Installationsort und Logverzeichnis
    ab; ein abweichender Datenordner ließ sich nicht angeben. Die Datenablage
    (``profiles.prod.data`` / ``VIBE_DATA``, Standard ``<Workspace>/_data``)
    gehört zur Installation, weil dort die lokalen Git-Repos liegen.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.kit = make_kit(self.root / "kit")
        self.vibe = self.root / "Vibe"
        self.home = self.root / "home"
        self.home.mkdir()
        self.config = self.home / ".config" / "vibe" / "config.json"
        self.platform = platform_info(os_release={"ID": "fedora", "VERSION_ID": "44"})

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def seed_config(self, prod, extra=None):
        data = {"profiles": {"prod": prod}}
        if extra:
            data.update(extra)
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def prod(self):
        return json.loads(self.config.read_text(encoding="utf-8"))["profiles"]["prod"]

    def backups(self):
        return sorted(path.name for path in self.config.parent.glob("config.json.bak-*"))

    def run_main(self, args, answers=None, environ_extra=None, interactive=True,
                 no_start=True, injections=None):
        out = io.StringIO()
        prompts = []
        answers = answers or {}
        environ = hermetic_environ(
            self.home, os.environ.get("PATH", ""), environ_extra
        )
        args = list(args)
        if no_start and "--no-start" not in args:
            args.append("--no-start")

        def input_fn(prompt):
            prompts.append(prompt)
            for needle, answer in answers.items():
                if needle in prompt:
                    return answer
            return ""

        kwargs = dict(
            input_fn=input_fn,
            output=lambda text="": out.write(str(text) + "\n"),
            which=lambda name: "/fake/" + name,
            runner=lambda command, **kwargs: subprocess.CompletedProcess(
                command, 0, "", ""
            ),
            platform_info=self.platform,
            home=self.home,
            kit=self.kit,
            interactive=interactive,
            is_root=False,
            has_sudo=True,
            environ=environ,
        )
        kwargs.update(injections or {})
        with contextlib.redirect_stdout(out):
            code = setup.main(
                args + [
                    "--install", str(self.vibe / "_toolchain"),
                    "--logs", str(self.vibe / "_logs"),
                ],
                **kwargs,
            )
        return code, out.getvalue(), prompts

    def test_default_data_directory_is_created_but_not_written_to_the_configuration(self):
        code, output, _ = self.run_main(
            ["--yes", "--no-launcher", "--no-register", "--vibe", str(self.vibe)]
        )

        self.assertEqual(code, 0, output)
        self.assertTrue((self.vibe / "_data").is_dir(), output)
        self.assertIn(str(self.vibe / "_data"), output)
        self.assertNotIn("data", self.prod(),
                         "Der Standard <Workspace>/_data gehört nicht in die Konfiguration")

    def test_custom_data_directory_is_persisted_with_backup_and_keeps_other_settings(self):
        target = self.vibe / "_toolchain"
        self.seed_config(
            {
                "workspace": str(self.vibe),
                "install": str(target),
                "eigene_einstellung": "bleibt",
            }
        )
        custom = self.root / "Eigene Daten"

        code, output, _ = self.run_main(
            ["--yes", "--no-launcher", "--no-register",
             "--vibe", str(self.vibe), "--data", str(custom)]
        )

        self.assertEqual(code, 0, output)
        self.assertTrue(custom.is_dir(), output)
        prod = self.prod()
        self.assertEqual(Path(prod["data"]), custom)
        self.assertEqual(prod["eigene_einstellung"], "bleibt")
        self.assertEqual(len(self.backups()), 1,
                         "Geänderte Konfiguration muss gesichert werden")

    def test_choosing_the_default_removes_a_stale_data_entry(self):
        target = self.vibe / "_toolchain"
        self.seed_config(
            {
                "workspace": str(self.vibe),
                "install": str(target),
                "data": str(self.root / "alte Daten"),
                "eigene_einstellung": "bleibt",
            }
        )

        code, output, _ = self.run_main(
            ["--yes", "--no-launcher", "--no-register",
             "--vibe", str(self.vibe), "--data", str(self.vibe / "_data")]
        )

        self.assertEqual(code, 0, output)
        prod = self.prod()
        self.assertNotIn("data", prod, "Der Standard darf den alten Eintrag nicht behalten")
        self.assertEqual(prod["eigene_einstellung"], "bleibt")
        self.assertEqual(len(self.backups()), 1)

    def test_configured_data_directory_is_honored_without_an_option(self):
        target = self.vibe / "_toolchain"
        configured = self.root / "Daten aus der Konfiguration"
        self.seed_config(
            {
                "workspace": str(self.vibe),
                "install": str(target),
                "data": str(configured),
            }
        )

        code, output, _ = self.run_main(
            ["--yes", "--no-launcher", "--no-register", "--vibe", str(self.vibe)]
        )

        self.assertEqual(code, 0, output)
        self.assertTrue(configured.is_dir(), output)
        self.assertIn(str(configured), output)
        self.assertEqual(Path(self.prod()["data"]), configured)

    def test_vibe_data_is_honored_and_takes_precedence_over_the_configuration(self):
        target = self.vibe / "_toolchain"
        self.seed_config(
            {
                "workspace": str(self.vibe),
                "install": str(target),
                "data": str(self.root / "Daten aus der Konfiguration"),
            }
        )
        from_environment = self.root / "Daten aus der Umgebung"

        code, output, _ = self.run_main(
            ["--yes", "--no-launcher", "--no-register", "--vibe", str(self.vibe)],
            environ_extra={"VIBE_DATA": str(from_environment)},
        )

        self.assertEqual(code, 0, output)
        self.assertTrue(from_environment.is_dir(), output)
        self.assertEqual(Path(self.prod()["data"]), from_environment)

    def test_vibe_data_override_is_reported(self):
        chosen = self.root / "Gewählte Daten"
        other = self.root / "Andere Daten"

        code, output, _ = self.run_main(
            ["--yes", "--no-launcher", "--no-register",
             "--vibe", str(self.vibe), "--data", str(chosen)],
            environ_extra={"VIBE_DATA": str(other)},
        )

        self.assertEqual(code, 0, output)
        self.assertIn(
            "VIBE_DATA", output,
            "Abweichendes VIBE_DATA muss wie VIBE/VIBE_INSTALL/VIBE_RUNTIME gemeldet werden",
        )

    def test_empty_data_value_is_rejected(self):
        code, output, _ = self.run_main(
            ["--yes", "--no-launcher", "--no-register",
             "--vibe", str(self.vibe), "--data", ""]
        )

        self.assertEqual(code, 1, output)
        self.assertIn("FEHLER", output)
        self.assertFalse((self.vibe / "_toolchain").exists())

    def test_data_must_differ_from_workspace_install_logs_and_kit(self):
        conflicting = {
            "Workspace": self.vibe,
            "Installationsort": self.vibe / "_toolchain",
            "Logverzeichnis": self.vibe / "_logs",
            "Quellordner": self.kit,
        }
        for label, path in conflicting.items():
            with self.subTest(label=label):
                code, output, _ = self.run_main(
                    ["--yes", "--no-launcher", "--no-register",
                     "--vibe", str(self.vibe), "--data", str(path)]
                )
                self.assertEqual(code, 1, output)
                self.assertIn("FEHLER", output)
        self.assertFalse((self.vibe / "_toolchain").exists())

    def test_dry_run_reports_the_data_directory_and_writes_nothing(self):
        code, output, _ = self.run_main(
            ["--yes", "--dry-run", "--no-launcher", "--no-register",
             "--vibe", str(self.vibe)]
        )

        self.assertEqual(code, 0, output)
        self.assertIn(str(self.vibe / "_data"), output)
        self.assertFalse((self.vibe / "_data").exists())
        self.assertFalse((self.vibe / "_toolchain").exists())
        self.assertFalse(self.config.exists())

    def test_interactive_setup_asks_for_the_data_directory_with_its_default(self):
        custom = self.root / "Eigene Daten"

        code, output, prompts = self.run_main(
            ["--no-launcher", "--no-register", "--vibe", str(self.vibe)],
            answers={"Daten": str(custom)},
        )

        data_prompts = [prompt for prompt in prompts
                        if "Datenablage" in prompt or "Daten" in prompt]
        self.assertTrue(
            data_prompts,
            "Der interaktive Setup fragt die Datenablage nicht ab: " + repr(prompts),
        )
        self.assertIn(str(self.vibe / "_data"), " ".join(data_prompts),
                      "Die Rückfrage muss den Standard anzeigen")
        self.assertEqual(code, 0, output)
        self.assertTrue(custom.is_dir(), output)
        self.assertEqual(Path(self.prod()["data"]), custom)


class WrapperTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vibe = self.root / "Vibe"
        self.home = self.root / "home"
        self.home.mkdir()
        self.fakebin = self.root / "fakebin"
        self.fakebin.mkdir()
        for name in ("git", "tmux", "flock", "curl", "opencode"):
            path = self.fakebin / name
            path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            path.chmod(0o755)

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def wrapper_env(self):
        """Bereinigte Umgebung: ausschließlich Temp-Pfade, kein Produktiv-VIBE."""
        env = os.environ.copy()
        # B17: Der Wrapper startet den echten Setup. Erbte der Test eine
        # Produktivumgebung, würde install-vibe.sh die reale Installation
        # aktualisieren. Deshalb ausschließlich Temp-Pfade übergeben.
        for key in (
            "VIBE", "VIBE_PROFILE", "VIBE_INSTALL", "VIBE_STATE",
            "VIBE_RUNTIME", "VIBE_CONFIG_FILE", "VIBE_AGENTS_DIR",
        ):
            env.pop(key, None)
        # Hermetik: vibe_paths.default_config_path respektiert XDG_CONFIG_HOME
        # und VIBE_CONFIG_DIR. Geerbte Werte würden die Konfigurationsdatei
        # außerhalb des Temp-HOME anlegen.
        env.pop("XDG_CONFIG_HOME", None)
        env.pop("VIBE_CONFIG_DIR", None)
        env.update(
            {
                "VIBE": str(self.vibe),
                "HOME": str(self.home),
                "PATH": str(self.fakebin) + os.pathsep + env.get("PATH", ""),
                # GH-296: Alt-Tests prüfen deutsche Meldungen; die Sprache
                # explizit setzen statt auf den veralteten Rückfall zu bauen.
                "LANG": "de_DE.UTF-8",
            }
        )
        env.pop("VIBE_NO_CONTAINER", None)
        return env

    def run_wrapper(self, env, timeout, extra_args=("--no-start",)):
        """Startet den Wrapper ohne stdin und meldet Timeouts mit Kindausgabe.

        ``--no-start`` wird über die ``"$@"``-Weitergabe des Wrappers an den
        Setup gereicht: der echte bash-Lauf soll keinen Browser öffnen.
        """
        try:
            return subprocess.run(
                ["bash", str(WRAPPER), *extra_args],
                cwd=str(REPO),
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as error:
            partial = "".join(
                part.decode("utf-8", "replace") if isinstance(part, bytes) else (part or "")
                for part in (error.stdout, error.stderr)
            )
            self.fail(
                "install-vibe.sh hat blockiert (Zeitlimit "
                f"{error.timeout} s); bisherige Ausgabe:\n{partial}"
            )

    def test_install_vibe_sh_uses_the_python_setup(self):
        # F1-6: stdin ist kein TTY. Sonst fragte setup-vibe.py (trotz --yes)
        # nach Installationsort und Logverzeichnis und liefe in den Timeout.
        result = self.run_wrapper(self.wrapper_env(), timeout=120)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        self.assertIn(str(self.vibe), combined)
        self.assertTrue((self.vibe / "_toolchain" / "bin" / "vibe").is_file())
        self.assertTrue((self.home / ".local" / "bin" / "vibe").is_symlink())

    def test_install_vibe_sh_without_vibe_uses_the_documented_default(self):
        # GH-296: VIBE ist nicht mehr Pflicht. Der Wrapper ruft den Setup
        # weiterhin mit --yes auf; ohne VIBE gilt ~/vibe-workspace unter dem
        # temporären HOME. Kein Netz (fakebin-Werkzeuge) und kein Browser
        # (--no-start über "$@").
        env = self.wrapper_env()
        env.pop("VIBE", None)

        result = self.run_wrapper(env, timeout=120)

        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        default_ws = self.home / DEFAULT_WORKSPACE_NAME
        self.assertIn(str(default_ws), combined)
        self.assertTrue((default_ws / "_toolchain" / "bin" / "vibe").is_file(), combined)
        self.assertTrue((self.home / ".local" / "bin" / "vibe").is_symlink())
        self.assertFalse((self.home / "VibeCode").exists())

    def test_windows_wrapper_bootstraps_python_and_calls_the_setup(self):
        self.assertTrue(CMD_WRAPPER.is_file())
        content = CMD_WRAPPER.read_text(encoding="utf-8")
        self.assertIn("py -3", content)
        self.assertIn("scripts\\setup-vibe.py", content)
        self.assertIn("winget install", content)


# ===========================================================================
# Tests für die Harness-Auswahl im Setup
# ===========================================================================

import importlib.machinery
import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path


harness = None


def fake_which(name):
    return "/tmp/" + name


def platform_info_ap04():
    return {
        "os": "linux",
        "distro": "ubuntu",
        "family": "debian",
        "manager": "apt-get",
        "container": True,
        "immutable": False,
        "wsl": False,
        "wsl_available": False,
        "npm_available": True,
        "label": "Test-Container",
        "release": {},
    }


class SetupHarnessTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.target = self.root / "vibe"
        self.home = self.root / "home"
        self.home.mkdir()

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def run_setup(self, *extra, which=fake_which, no_start=True):
        # B17: Der Setup erhält eine bereinigte Umgebung ohne VIBE_*-Variablen
        # und explizite Temp-Pfade. Ein geerbtes Produktiv-VIBE_* darf den
        # Testlauf nicht mehr auf die echte Installation lenken.
        output = io.StringIO()
        environ = hermetic_environ(self.home, os.environ.get("PATH", ""))
        args = ["--vibe", str(self.target),
                "--install", str(self.target / "_toolchain"),
                "--logs", str(self.target / "_logs"),
                "--yes", "--skip-deps", "--no-launcher",
                "--no-register"]
        if no_start and "--no-start" not in extra:
            args.append("--no-start")
        args.extend(extra)
        code = setup.main(
            args,
            output=lambda text="": output.write(str(text) + "\n"),
            which=which,
            platform_info=platform_info_ap04(),
            home=self.home,
            kit=REPO,
            interactive=False,
            is_root=True,
            has_sudo=False,
            environ=environ,
        )
        return code, output.getvalue()

    def test_dry_run_explains_pi_and_its_install_command(self):
        code, output = self.run_setup("--dry-run", "--harness", "pi")

        self.assertEqual(code, 0, output)
        self.assertIn("Harness: pi", output)
        self.assertIn("@earendil-works/pi-coding-agent", output)
        self.assertFalse((self.target / "_toolchain").exists())

    def test_first_install_stores_the_chosen_harness(self):
        code, output = self.run_setup("--harness", "pi")

        self.assertEqual(code, 0, output)
        selection = self.target / "_toolchain" / "harness.json"
        self.assertTrue(selection.is_file(), output)
        self.assertEqual(harness.read_selection(self.target / "_toolchain", environ={}), "pi")

    def test_update_without_a_new_choice_keeps_the_stored_harness(self):
        first, output = self.run_setup("--harness", "pi")
        self.assertEqual(first, 0, output)

        second, output = self.run_setup("--update")

        self.assertEqual(second, 0, output)
        self.assertEqual(harness.read_selection(self.target / "_toolchain", environ={}), "pi")

    def test_harness_flag_opencode_is_still_accepted(self):
        code, output = self.run_setup("--harness", "opencode")

        self.assertEqual(code, 0, output)
        self.assertIn("Harness: opencode", output)
        self.assertEqual(harness.read_selection(self.target / "_toolchain", environ={}), "opencode")

    def test_pi_is_the_required_dependency_only_for_the_pi_harness(self):
        report = setup.dependency_report(platform_info_ap04(), which=lambda name: None, harness="pi")
        required = {item["name"] for item in report if item["required"]}

        self.assertIn("pi", required)
        self.assertIn("node", required)
        self.assertNotIn("opencode", required)

    def test_opencode_stays_required_for_the_opencode_harness(self):
        report = setup.dependency_report(platform_info_ap04(), which=lambda name: None, harness="opencode")
        required = {item["name"] for item in report if item["required"]}

        self.assertIn("opencode", required)
        self.assertNotIn("pi", required)

    def test_pi_install_command_is_an_argument_list(self):
        commands = setup.install_commands(
            platform_info_ap04(), ["pi"], prefix=[]
        )

        self.assertEqual(
            commands,
            [["npm", "install", "-g", "--ignore-scripts", "@earendil-works/pi-coding-agent"]],
        )


class InstallerGuideTest(CliFlowTest):
    """GH-297: Der Installer führt vor dem Dashboard durch die Voraussetzungen.

    Die Karteninhalte kommen aus ``data/guides/dashboard.<lang>.json``; die
    Checkliste richtet sich nach der erkannten Plattform, nicht nach der
    UI-Sprache. Fehlt die Datei, bleibt die bisherige Ausgabe erhalten.
    """

    def guide(self, lang):
        path = REPO / "data" / "guides" / f"dashboard.{lang}.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def guide_output(self, lang, platform):
        code, output, _ = self.run_main(
            ["--yes", "--lang", lang, "--vibe", str(self.vibe), "--no-register"],
            which=lambda name: "/fake/" + name,
            platform=platform,
            environ_extra={"LANG": lang + "_DE.UTF-8" if lang == "de" else "en_US.UTF-8"},
        )
        self.assertEqual(code, 0, output)
        return output

    def test_german_guide_text_comes_from_the_data_package(self):
        data = self.guide("de")
        output = self.guide_output("de", platform_info(os_release={"ID": "ubuntu"}))

        self.assertIn(data["why"], output)
        self.assertIn(data["success"], output)

    def test_english_guide_text_comes_from_the_data_package(self):
        data = self.guide("en")
        output = self.guide_output("en", platform_info(os_release={"ID": "ubuntu"}))

        self.assertIn(data["why"], output)
        self.assertIn(data["success"], output)

    def test_linux_checklist_is_platform_specific(self):
        data = self.guide("de")
        output = self.guide_output("de", platform_info(os_release={"ID": "ubuntu"}))

        checklist = data["platforms"]["linux"]["checklist"]
        self.assertTrue(any(item in output for item in checklist), output)

    def test_windows_checklist_is_platform_specific(self):
        data = self.guide("de")
        output = self.guide_output("de", platform_info(system="Windows"))

        checklist = data["platforms"]["windows"]["checklist"]
        self.assertTrue(any(item in output for item in checklist), output)

    def test_macos_checklist_is_platform_specific(self):
        data = self.guide("de")
        output = self.guide_output("de", platform_info(system="Darwin"))

        checklist = data["platforms"]["macos"]["checklist"]
        self.assertTrue(any(item in output for item in checklist), output)

    def test_missing_guide_data_does_not_crash_the_installer(self):
        """Ohne ``data/guides`` bleibt der Installer lauffähig."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, tmp)
        root = Path(tmp.name)
        scripts = root / "scripts"
        scripts.mkdir()
        script = scripts / "setup-vibe.py"
        script.write_text(SETUP.read_text(encoding="utf-8"), encoding="utf-8")
        # Der Installer liest die Daten relativ zu seinem eigenen Stand.
        (root / "src").symlink_to(REPO / "src", target_is_directory=True)
        self.assertFalse((root / "data" / "guides").exists())

        loader = importlib.machinery.SourceFileLoader(
            "setup_vibe_without_guides", str(script)
        )
        spec = importlib.util.spec_from_loader(loader.name, loader)
        fallback = importlib.util.module_from_spec(spec)
        loader.exec_module(fallback)

        out = io.StringIO()
        code = fallback.main(
            ["--yes", "--lang", "de", "--vibe", str(self.vibe),
             "--install", str(self.vibe / "_toolchain"),
             "--logs", str(self.vibe / "_logs"),
             "--no-start", "--no-register"],
            input_fn=lambda prompt: "",
            output=lambda text="": out.write(str(text) + "\n"),
            which=lambda name: "/fake/" + name,
            runner=self.runner,
            platform_info=platform_info(os_release={"ID": "ubuntu"}),
            home=self.home,
            kit=self.kit,
            interactive=False,
            is_root=False,
            has_sudo=True,
            environ=hermetic_environ(
                self.home, os.environ.get("PATH", ""), {"LANG": "de_DE.UTF-8"}
            ),
        )

        self.assertEqual(code, 0, out.getvalue())
        self.assertTrue(
            COMPLETION_DE in out.getvalue() or COMPLETION_EN in out.getvalue(),
            out.getvalue(),
        )


if __name__ == "__main__":
    unittest.main()
