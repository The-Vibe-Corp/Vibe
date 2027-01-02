"""Installationslebenszyklus: Update, Deinstallation und Rollback bei leerem Laufregister sowie Isolation.

Aufruf: python3 -m unittest tests.unit.test_install_lifecycle -v
"""


def setUpModule():
    global setup
    loader = importlib.machinery.SourceFileLoader("setup_vibe_lifecycle", str(SETUP))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    setup = module
    # Eindeutiger Modulname: nicht mit test_install_lifecycle.py kollidieren.
    loader = importlib.machinery.SourceFileLoader("setup_vibe_b4", str(SETUP))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    setup = module
    loader = importlib.machinery.SourceFileLoader("setup_vibe_b17", str(SETUP))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    setup = module


import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SETUP = REPO / "scripts" / "setup-vibe.py"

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
    "nova-agents.js", "nova-activity.js", "nova-settings.js", "nova-evals.js",
    # F33: Web-Dateien-Einträge auf den Stand von scripts/setup-vibe.py bringen.
    "nova-widgets.js", "vibe.svg",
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
# GH-355: statische Abnahme-Artefakte; Quelle ``data/verify/`` im Kit,
# installiert unter ``<install>/verify/``.
VERIFY_FILES = (
    "verify-marker.txt",
    "verify.sha256",
)

setup = None


def make_kit(root, version="0.18.0"):
    """Baut ein minimales Repository-Abbild mit Versionsdatei."""
    root = Path(root)
    (root / "bin").mkdir(parents=True)
    (root / "src" / "vibe").mkdir(parents=True)
    for name in LAUNCHER_FILES:
        path = root / "bin" / name
        path.write_text(f"#!/usr/bin/env python3\n# {name}\n", encoding="utf-8")
    for name in PACKAGE_FILES:
        (root / "src" / "vibe" / name).write_text(
            f'"""Testmodul {name}."""\n', encoding="utf-8")
    (root / "bin" / "web").mkdir()
    for name in WEB_FILES:
        (root / "bin" / "web" / name).write_text(f"/* {name} */\n", encoding="utf-8")
    (root / "VERSION").write_text(version + "\n", encoding="utf-8")
    templates = root / "templates" / "generic" / ".vibe"
    templates.mkdir(parents=True)
    (templates / "project.env").write_text("TYPE=generic\n", encoding="utf-8")
    (root / "templates" / "generic" / "AGENTS.md").write_text("# generic\n", encoding="utf-8")
    (root / "data").mkdir()
    (root / "data" / "models.json").write_text('{"models": []}\n', encoding="utf-8")
    verify_data = root / "data" / "verify"
    verify_data.mkdir()
    marker = verify_data / "verify-marker.txt"
    marker.write_text("ok\n", encoding="utf-8")
    digest = hashlib.sha256(marker.read_bytes()).hexdigest()
    (verify_data / "verify.sha256").write_text(
        f"{digest}  verify-marker.txt\n", encoding="utf-8"
    )
    return root


def assert_verify_artifacts_consistent(testcase, toolchain):
    """Die installierten Abnahme-Artefakte sind vorhanden und stimmig."""
    verify_dir = Path(toolchain) / "verify"
    for name in VERIFY_FILES:
        testcase.assertTrue(
            (verify_dir / name).is_file(),
            f"Abnahme-Artefakt verify/{name} wurde nicht installiert",
        )
    marker = verify_dir / "verify-marker.txt"
    testcase.assertEqual(marker.read_text(encoding="utf-8"), "ok\n")
    digest = hashlib.sha256(marker.read_bytes()).hexdigest()
    testcase.assertEqual(
        (verify_dir / "verify.sha256").read_text(encoding="utf-8"),
        f"{digest}  verify-marker.txt\n",
    )


def platform_info(**overrides):
    base = {
        "system": "Linux",
        "os_release": {"ID": "fedora", "VERSION_ID": "44"},
        "exists": lambda path: False,
        "env": {},
        "proc_version": "",
        "which": lambda name: None,
    }
    base.update(overrides)
    return setup.detect_platform(**base)


class InstallLifecycleBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.kit = make_kit(self.root / "kit")
        self.vibe = self.root / "Vibe"
        self.toolchain = self.vibe / "_toolchain"
        self.home = self.root / "home"
        self.home.mkdir()

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def install(self, mode="update", timestamp="20261101-120000", kit=None):
        return setup.install_program_files(
            kit or self.kit, self.toolchain, mode=mode, timestamp=timestamp
        )

    def run_main(self, args, interactive=False, which=None, runner=None):
        out = io.StringIO()
        # B17: bereinigte Umgebung ohne VIBE_*-Variablen und explizite
        # Temp-Pfade für Installation und Laufzeit. LANG stellt die gemeldeten
        # deutschen Text deterministisch her (setup wertet nur den Präfix aus).
        environ = {"HOME": str(self.home), "PATH": os.environ.get("PATH", ""),
                   "LANG": "de_DE.UTF-8"}
        code = setup.main(
            list(args) + [
                "--install", str(self.toolchain),
                "--logs", str(self.vibe / "_logs"),
            ],
            output=lambda text="": out.write(str(text) + "\n"),
            which=which or (lambda name: None),
            runner=runner or (lambda command, **kwargs: subprocess.CompletedProcess(command, 1, "", "")),
            platform_info=platform_info(),
            home=self.home,
            kit=self.kit,
            interactive=interactive,
            is_root=False,
            has_sudo=False,
            environ=environ,
        )
        return code, out.getvalue()


class VersionTest(InstallLifecycleBase):
    def test_kit_version_and_commit_are_read_from_the_repository(self):
        info = setup.read_kit_version(self.kit)
        self.assertEqual(info["version"], "0.18.0")
        self.assertIsNone(info["commit"])

    def test_update_records_version_commit_and_source(self):
        self.install()
        recorded = json.loads((self.toolchain / "version.json").read_text(encoding="utf-8"))
        self.assertEqual(recorded["version"], "0.18.0")
        self.assertEqual(recorded["mode"], "update")
        self.assertEqual(Path(recorded["source"]), self.kit.resolve())

    def test_missing_version_file_is_reported_as_unknown_not_guessed(self):
        (self.kit / "VERSION").unlink()
        info = setup.read_kit_version(self.kit)
        self.assertEqual(info["version"], "unbekannt")
        self.assertIsNone(info["commit"])

    def test_repository_ships_a_concrete_version_file(self):
        version_file = REPO / "VERSION"
        self.assertTrue(version_file.is_file(), "VERSION fehlt im Repository")
        info = setup.read_kit_version(REPO)
        self.assertRegex(info["version"], r"^\d+\.\d+\.\d+$")
        self.assertNotEqual(info["version"], "unbekannt")


class PreviewTest(InstallLifecycleBase):
    def test_plan_lists_new_changed_and_unchanged_files(self):
        self.toolchain.mkdir(parents=True)
        (self.toolchain / "bin").mkdir()
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        (self.toolchain / "src" / "vibe").mkdir(parents=True)
        (self.toolchain / "src" / "vibe" / "vibe_questions.py").write_text(
            (self.kit / "src" / "vibe" / "vibe_questions.py").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (self.toolchain / "models.json").write_text('{"models": [{"id": "lokal"}]}\n', encoding="utf-8")

        plan = setup.build_install_plan(self.kit, self.toolchain, mode="update")
        actions = {entry["path"]: entry["action"] for entry in plan["files"]}
        self.assertEqual(actions["bin/vibe"], "backup")
        self.assertEqual(actions["src/vibe/vibe_questions.py"], "skip")
        self.assertEqual(actions["src/vibe/vibe_storage.py"], "copy")
        self.assertEqual(actions["models.json"], "skip")
        self.assertEqual(plan["version"]["from"], None)
        self.assertEqual(plan["version"]["to"]["version"], "0.18.0")

    def test_preview_does_not_write_anything(self):
        code, output = self.run_main(["--yes", "--preview", "--vibe", str(self.vibe)])
        self.assertEqual(code, 0)
        self.assertIn("Vorschau", output)
        self.assertIn("bin/vibe", output)
        self.assertIn("Version", output)
        self.assertFalse(self.vibe.exists())

    def test_preview_works_while_a_run_is_live(self):
        runtime = self.vibe / "_logs"
        runtime.mkdir(parents=True)
        (runtime / "runs.json").write_text(
            json.dumps({"runs": [{"id": "lauf-1", "state": "running"}]}), encoding="utf-8"
        )
        code, output = self.run_main(["--yes", "--preview", "--vibe", str(self.vibe)])
        self.assertEqual(code, 0)
        self.assertIn("Vorschau", output)


class FreshInstallTest(InstallLifecycleBase):
    def test_fresh_install_copies_all_program_modules_and_writes_version(self):
        self.assertEqual(
            set(LAUNCHER_FILES),
            set(setup.LAUNCHER_FILES),
            "Testabbild und Setup müssen dieselben Launcher kennen",
        )
        self.assertEqual(
            set(PACKAGE_FILES),
            set(setup.PACKAGE_FILES),
            "Testabbild und Setup müssen dieselben Paketmodule kennen",
        )
        result = self.install()
        for name in LAUNCHER_FILES:
            self.assertTrue((self.toolchain / "bin" / name).is_file(), name)
        for name in PACKAGE_FILES:
            self.assertTrue((self.toolchain / "src" / "vibe" / name).is_file(), name)
        for name in WEB_FILES:
            self.assertTrue((self.toolchain / "bin" / "web" / name).is_file(), name)
        self.assertTrue((self.toolchain / "templates" / "generic" / "AGENTS.md").is_file())
        self.assertTrue((self.toolchain / "models.json").is_file())
        assert_verify_artifacts_consistent(self, self.toolchain)
        self.assertTrue((self.toolchain / "version.json").is_file())
        # +3: zwei Vorlagen und models.json; +VERIFY_FILES: Abnahme-Artefakte.
        self.assertEqual(
            len(result["copied"]),
            len(LAUNCHER_FILES) + len(PACKAGE_FILES) + len(WEB_FILES)
            + len(VERIFY_FILES) + 3,
        )

    def test_verify_installation_reports_a_missing_web_asset(self):
        self.install()
        (self.toolchain / "bin" / "web" / "nova-output.js").unlink()

        failed = [
            check["label"]
            for check in setup.verify_installation(self.toolchain)
            if not check["ok"]
        ]

        self.assertIn("Webdatei bin/web/nova-output.js", failed)

    def failed_checks(self):
        return [
            check for check in setup.verify_installation(self.toolchain)
            if not check["ok"]
        ]

    def assert_incomplete_with_setup_hint(self):
        failed = self.failed_checks()
        self.assertTrue(
            failed,
            "verify_installation meldet die unvollständige Installation nicht",
        )
        self.assertTrue(
            any("Setup" in check.get("hint", "") for check in failed),
            f"Kein Setup-Hinweis bei unvollständiger Installation: {failed}",
        )

    def test_verify_installation_reports_missing_verify_artifacts(self):
        self.install()
        assert_verify_artifacts_consistent(self, self.toolchain)
        self.assertEqual([], self.failed_checks())

        for name in VERIFY_FILES:
            with self.subTest(artifact=name):
                (self.toolchain / "verify" / name).unlink()
                self.assert_incomplete_with_setup_hint()

                self.install()
                assert_verify_artifacts_consistent(self, self.toolchain)
                self.assertEqual([], self.failed_checks())

    def test_verify_installation_reports_a_tampered_verify_marker(self):
        self.install()
        assert_verify_artifacts_consistent(self, self.toolchain)
        self.assertEqual([], self.failed_checks())

        (self.toolchain / "verify" / "verify-marker.txt").write_text(
            "manipuliert\n", encoding="utf-8"
        )

        self.assert_incomplete_with_setup_hint()

    def test_fresh_install_keeps_existing_runtime_data(self):
        self.toolchain.mkdir(parents=True)
        (self.toolchain / "vibe.json").write_text('{"roots": ["/eigenes"]}\n', encoding="utf-8")
        (self.toolchain / "models.json").write_text('{"models": [{"id": "lokal"}]}\n', encoding="utf-8")
        (self.toolchain / "profiles.json").write_text('{"profile": {"eigen": true}}\n', encoding="utf-8")
        logs = self.vibe / "_logs"
        logs.mkdir()
        (logs / "projekt.log").write_text("lauf\n", encoding="utf-8")

        self.install()

        self.assertEqual((self.toolchain / "vibe.json").read_text(encoding="utf-8"), '{"roots": ["/eigenes"]}\n')
        self.assertEqual((self.toolchain / "models.json").read_text(encoding="utf-8"), '{"models": [{"id": "lokal"}]}\n')
        self.assertEqual((self.toolchain / "profiles.json").read_text(encoding="utf-8"), '{"profile": {"eigen": true}}\n')
        self.assertEqual((logs / "projekt.log").read_text(encoding="utf-8"), "lauf\n")


class UpdateTest(InstallLifecycleBase):
    def prepare_old_install(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        (self.toolchain / "templates" / "generic" / "AGENTS.md").write_text(
            "# eigene Regel\n", encoding="utf-8"
        )
        (self.toolchain / "vibe.json").write_text('{"roots": ["/eigenes"]}\n', encoding="utf-8")
        (self.toolchain / "models.json").write_text('{"models": [{"id": "lokal"}]}\n', encoding="utf-8")

    def test_update_backs_up_program_and_user_template_and_keeps_runtime(self):
        self.prepare_old_install()
        result = self.install(timestamp="20261101-130000")
        backup = self.toolchain / "backup-20261101-130000"
        self.assertEqual((backup / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")
        self.assertEqual(
            (backup / "templates" / "generic" / "AGENTS.md").read_text(encoding="utf-8"),
            "# eigene Regel\n",
        )
        self.assertNotEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")
        self.assertEqual(
            (self.toolchain / "templates" / "generic" / "AGENTS.md").read_text(encoding="utf-8"),
            "# generic\n",
        )
        self.assertEqual((self.toolchain / "vibe.json").read_text(encoding="utf-8"), '{"roots": ["/eigenes"]}\n')
        self.assertEqual((self.toolchain / "models.json").read_text(encoding="utf-8"), '{"models": [{"id": "lokal"}]}\n')
        meta = json.loads((backup / "backup.json").read_text(encoding="utf-8"))
        self.assertIn("bin/vibe", meta["backed_up"])
        self.assertIn("templates/generic/AGENTS.md", meta["backed_up"])
        self.assertEqual(meta["version_before"]["version"], "0.18.0")

    def test_reuse_on_an_empty_target_records_the_version(self):
        self.install(mode="reuse", timestamp="20261101-141500")
        recorded = json.loads((self.toolchain / "version.json").read_text(encoding="utf-8"))
        self.assertEqual(recorded["version"], "0.18.0")
        self.assertEqual(recorded["mode"], "reuse")
        assert_verify_artifacts_consistent(self, self.toolchain)
        self.assertEqual(
            [check["label"] for check in setup.verify_installation(self.toolchain) if not check["ok"]],
            [],
        )

    def test_reuse_keeps_user_templates_and_programs(self):
        self.prepare_old_install()
        self.install(mode="reuse", timestamp="20261101-140000")
        self.assertEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")
        self.assertEqual(
            (self.toolchain / "templates" / "generic" / "AGENTS.md").read_text(encoding="utf-8"),
            "# eigene Regel\n",
        )
        self.assertFalse((self.toolchain / "backup-20261101-140000").exists())

    def test_update_without_changed_files_still_records_the_new_version(self):
        self.install(timestamp="20261101-100000")
        kit = make_kit(self.root / "kit-neu", version="0.19.0")
        self.install(kit=kit, timestamp="20261101-150000")
        recorded = json.loads((self.toolchain / "version.json").read_text(encoding="utf-8"))
        self.assertEqual(recorded["version"], "0.19.0")
        backup = self.toolchain / "backup-20261101-150000"
        self.assertTrue((backup / "backup.json").is_file())


class AbortTest(InstallLifecycleBase):
    def prepare_old_install(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        (self.toolchain / "templates" / "generic" / "AGENTS.md").write_text(
            "# eigene Regel\n", encoding="utf-8"
        )

    def test_aborted_update_restores_previous_files_and_keeps_backup(self):
        self.prepare_old_install()
        original_copy = setup._copy_file
        calls = {"count": 0}

        def failing(source, destination):
            calls["count"] += 1
            if calls["count"] == 2:
                raise PermissionError("keine Rechte")
            return original_copy(source, destination)

        setup._copy_file = failing
        try:
            with self.assertRaises(setup.SetupError) as caught:
                self.install(timestamp="20261101-160000")
        finally:
            setup._copy_file = original_copy

        self.assertIn("wiederhergestellt", str(caught.exception))
        self.assertEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")
        self.assertEqual(
            (self.toolchain / "templates" / "generic" / "AGENTS.md").read_text(encoding="utf-8"),
            "# eigene Regel\n",
        )
        self.assertTrue((self.toolchain / "backup-20261101-160000" / "backup.json").is_file())

    def test_backup_failure_is_reported_as_setup_error_and_changes_nothing(self):
        self.prepare_old_install()
        original = setup._backup_file

        def denied(*args, **kwargs):
            raise PermissionError("keine Rechte")

        setup._backup_file = denied
        try:
            with self.assertRaises(setup.SetupError) as caught:
                self.install(timestamp="20261101-175000")
        finally:
            setup._backup_file = original

        self.assertIn("Sicherung", str(caught.exception))
        self.assertEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")
        self.assertFalse((self.toolchain / "backup-20261101-175000").exists())

    def test_launcher_failure_restores_the_previous_installation(self):
        self.prepare_old_install()
        old_version = (self.toolchain / "version.json").read_text(encoding="utf-8")
        original = setup.install_launcher

        def denied(*args, **kwargs):
            raise setup.SetupError("Startbefehl konnte nicht angelegt werden")

        setup.install_launcher = denied
        try:
            code, output = self.run_main(
                ["--yes", "--update", "--vibe", str(self.vibe)],
                which=lambda name: "/fake/" + name,
            )
        finally:
            setup.install_launcher = original

        self.assertEqual(code, 1)
        self.assertIn("wiederhergestellt", output)
        self.assertEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")
        self.assertEqual(
            (self.toolchain / "templates" / "generic" / "AGENTS.md").read_text(encoding="utf-8"),
            "# eigene Regel\n",
        )
        self.assertEqual(
            (self.toolchain / "version.json").read_text(encoding="utf-8"), old_version
        )

    def test_reuse_failure_keeps_the_version_of_an_untouched_installation(self):
        self.install(timestamp="20261101-100000")
        old_version = (self.toolchain / "version.json").read_text(encoding="utf-8")
        original = setup.install_launcher

        def denied(*args, **kwargs):
            raise setup.SetupError("Startbefehl konnte nicht angelegt werden")

        setup.install_launcher = denied
        try:
            code, output = self.run_main(
                ["--yes", "--reuse", "--vibe", str(self.vibe)],
                which=lambda name: "/fake/" + name,
            )
        finally:
            setup.install_launcher = original

        self.assertEqual(code, 1)
        self.assertIn("nichts geändert", output)
        self.assertEqual(
            (self.toolchain / "version.json").read_text(encoding="utf-8"), old_version
        )

    def test_launcher_failure_on_a_fresh_install_removes_the_partial_installation(self):
        original = setup.install_launcher

        def denied(*args, **kwargs):
            raise setup.SetupError("Startbefehl konnte nicht angelegt werden")

        setup.install_launcher = denied
        try:
            code, output = self.run_main(
                ["--yes", "--update", "--vibe", str(self.vibe), "--no-register"],
                which=lambda name: "/fake/" + name,
            )
        finally:
            setup.install_launcher = original

        self.assertEqual(code, 1)
        self.assertIn("nichts geändert", output)
        self.assertFalse((self.toolchain / "version.json").exists())
        self.assertFalse((self.toolchain / "bin" / "vibe").exists())
        self.assertFalse((self.toolchain / "bin" / "web" / "nova-output.js").exists())
        self.assertFalse((self.toolchain / "bin" / "web").exists())
        self.assertFalse((self.toolchain / "templates").exists())
        self.assertFalse(self.toolchain.exists(), "leerer _toolchain-Ordner bleibt zurück")

    def test_missing_permissions_do_not_leave_a_partial_install(self):
        self.prepare_old_install()
        original_copy = setup._copy_file

        def denied(source, destination):
            raise PermissionError("keine Rechte")

        setup._copy_file = denied
        try:
            with self.assertRaises(setup.SetupError):
                self.install(timestamp="20261101-170000")
        finally:
            setup._copy_file = original_copy

        self.assertEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")
        recorded = json.loads((self.toolchain / "version.json").read_text(encoding="utf-8"))
        self.assertEqual(recorded["version"], "0.18.0")


class RollbackTest(InstallLifecycleBase):
    def test_rollback_restores_programs_templates_and_version(self):
        self.install(timestamp="20261101-100000")
        old_version = (self.toolchain / "version.json").read_text(encoding="utf-8")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        (self.toolchain / "templates" / "generic" / "AGENTS.md").write_text(
            "# eigene Regel\n", encoding="utf-8"
        )
        (self.toolchain / "vibe.json").write_text('{"roots": ["/eigenes"]}\n', encoding="utf-8")

        kit = make_kit(self.root / "kit-neu", version="0.19.0")
        (kit / "templates" / "generic" / "NEU.md").write_text("# neu\n", encoding="utf-8")
        self.install(kit=kit, timestamp="20261101-180000")
        self.assertTrue((self.toolchain / "templates" / "generic" / "NEU.md").is_file())
        report = setup.rollback(self.toolchain)

        self.assertEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")
        self.assertEqual(
            (self.toolchain / "templates" / "generic" / "AGENTS.md").read_text(encoding="utf-8"),
            "# eigene Regel\n",
        )
        self.assertFalse((self.toolchain / "templates" / "generic" / "NEU.md").exists())
        self.assertEqual((self.toolchain / "version.json").read_text(encoding="utf-8"), old_version)
        self.assertEqual((self.toolchain / "vibe.json").read_text(encoding="utf-8"), '{"roots": ["/eigenes"]}\n')
        self.assertEqual(report["backup"], "backup-20261101-180000")

    def test_rollback_without_backup_fails_without_changes(self):
        self.install(timestamp="20261101-100000")
        before = (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8")
        with self.assertRaises(setup.SetupError):
            setup.rollback(self.toolchain)
        self.assertEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), before)

    def test_cli_rollback_restores_the_previous_installation(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        self.install(timestamp="20261101-190000")
        code, output = self.run_main(["--yes", "--rollback", "--vibe", str(self.vibe)])
        self.assertEqual(code, 0)
        self.assertIn("Rollback", output)
        self.assertEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")

    def test_rollback_refuses_while_a_run_is_live(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        self.install(timestamp="20261101-110000")
        (self.toolchain / "bin" / "vibe").write_text("LAUFEND\n", encoding="utf-8")
        runtime = self.vibe / "_logs"
        runtime.mkdir(exist_ok=True)
        (runtime / "runs.json").write_text(
            json.dumps({"runs": [{"id": "lauf-2", "state": "running"}]}), encoding="utf-8"
        )

        code, output = self.run_main(["--yes", "--rollback", "--vibe", str(self.vibe)])

        self.assertEqual(code, 1)
        self.assertIn("wird gerade verwendet", output)
        self.assertEqual(
            (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "LAUFEND\n"
        )

    def test_select_backup_orders_numeric_suffixes_numerically(self):
        self.install(timestamp="20261101-100000")
        for suffix in ("2", "10"):
            backup = self.toolchain / f"backup-20261101-100000-{suffix}"
            backup.mkdir()

        chosen = setup.select_backup(self.toolchain)

        self.assertEqual(chosen.name, "backup-20261101-100000-10")

    def test_select_backup_ignores_uninstall_backups(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "backup-20261101-100000").mkdir()
        leftover = self.toolchain / "backup-uninstall-20261231-235959"
        (leftover / "templates" / "generic").mkdir(parents=True)
        (leftover / "templates" / "generic" / "AGENTS.md").write_text("# alt\n", encoding="utf-8")

        chosen = setup.select_backup(self.toolchain)

        self.assertEqual(chosen.name, "backup-20261101-100000")

    def test_rollback_rejects_a_backup_with_parent_paths(self):
        self.install(timestamp="20261101-100000")
        backup = self.toolchain / "backup-20261101-200000"
        backup.mkdir()
        (backup / "backup.json").write_text(
            json.dumps({"backed_up": ["../ausserhalb.txt"], "created": []}),
            encoding="utf-8",
        )
        outside = self.vibe / "ausserhalb.txt"
        outside.write_text("original\n", encoding="utf-8")

        with self.assertRaises(setup.SetupError):
            setup.rollback(self.toolchain)

        self.assertEqual(outside.read_text(encoding="utf-8"), "original\n")


class UninstallTest(InstallLifecycleBase):
    def test_uninstall_removes_programs_and_templates_but_keeps_runtime_and_projects(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "vibe.json").write_text('{"roots": ["/eigenes"]}\n', encoding="utf-8")
        (self.toolchain / "models.json").write_text('{"models": [{"id": "lokal"}]}\n', encoding="utf-8")
        (self.toolchain / "costs.json").write_text("{}\n", encoding="utf-8")
        project = self.vibe / "mein-projekt"
        project.mkdir()
        (project / "README.md").write_text("projekt\n", encoding="utf-8")
        logs = self.vibe / "_logs"
        logs.mkdir()
        (logs / "projekt.log").write_text("lauf\n", encoding="utf-8")

        report = setup.uninstall(self.toolchain)

        self.assertFalse((self.toolchain / "bin" / "vibe").exists())
        self.assertFalse((self.toolchain / "templates").exists())
        self.assertFalse((self.toolchain / "version.json").exists())
        self.assertEqual((self.toolchain / "vibe.json").read_text(encoding="utf-8"), '{"roots": ["/eigenes"]}\n')
        self.assertEqual((self.toolchain / "models.json").read_text(encoding="utf-8"), '{"models": [{"id": "lokal"}]}\n')
        self.assertEqual((self.toolchain / "costs.json").read_text(encoding="utf-8"), "{}\n")
        self.assertEqual((project / "README.md").read_text(encoding="utf-8"), "projekt\n")
        self.assertEqual((logs / "projekt.log").read_text(encoding="utf-8"), "lauf\n")
        self.assertIn("vibe.json", report["kept"])

    def test_uninstall_requires_yes_without_terminal(self):
        self.install()
        code, output = self.run_main(["--uninstall", "--vibe", str(self.vibe)])
        self.assertEqual(code, 1)
        self.assertIn("--yes", output)
        self.assertTrue((self.toolchain / "bin" / "vibe").is_file())

    def test_uninstall_removes_only_its_own_launcher_symlink(self):
        self.install()
        launcher = self.home / ".local" / "bin" / "vibe"
        launcher.parent.mkdir(parents=True)
        launcher.symlink_to(self.toolchain / "bin" / "vibe")
        other = self.home / ".local" / "bin" / "anderes"
        other.symlink_to(self.root / "irgendwo")

        report = setup.uninstall(self.toolchain, home=self.home, remove_launcher=True)

        self.assertFalse(launcher.is_symlink())
        self.assertTrue(other.is_symlink())
        self.assertIn(str(launcher), report["launchers"])

    def test_uninstall_reports_every_removed_launcher(self):
        self.install()
        launcher = self.home / ".local" / "bin" / "vibe"
        launcher.parent.mkdir(parents=True)
        launcher.symlink_to(self.toolchain / "bin" / "vibe")
        command = self.toolchain / "vibe.cmd"
        command.write_text("vibe\n", encoding="utf-8")

        report = setup.uninstall(self.toolchain, home=self.home, remove_launcher=True)

        self.assertFalse(launcher.is_symlink())
        self.assertFalse(command.exists())
        self.assertEqual(
            sorted(report["launchers"]), sorted([str(launcher), str(command)])
        )

    def test_uninstall_backs_up_changed_templates_before_removal(self):
        self.install(timestamp="20261101-100000")
        edited = self.toolchain / "templates" / "generic" / "AGENTS.md"
        edited.write_text("# eigene Regel\n", encoding="utf-8")

        report = setup.uninstall(self.toolchain, timestamp="20261102-090000")

        self.assertFalse((self.toolchain / "templates").exists())
        backup = Path(report["backup"])
        self.assertEqual(backup.name, "backup-uninstall-20261102-090000")
        self.assertEqual(
            (backup / "templates" / "generic" / "AGENTS.md").read_text(encoding="utf-8"),
            "# eigene Regel\n",
        )
        self.assertEqual(
            (backup / "templates" / "generic" / ".vibe" / "project.env").read_text(encoding="utf-8"),
            "TYPE=generic\n",
        )

    def test_uninstall_does_nothing_for_a_missing_installation(self):
        report = setup.uninstall(self.toolchain)
        self.assertTrue(report["missing"])
        self.assertEqual(report["removed"], [])

    def test_uninstall_preview_does_not_require_yes(self):
        self.install()
        code, output = self.run_main(["--uninstall", "--dry-run", "--vibe", str(self.vibe)])
        self.assertEqual(code, 0)
        self.assertIn("dry-run", output)
        self.assertTrue((self.toolchain / "bin" / "vibe").is_file())

    def test_uninstall_refuses_while_a_run_is_live(self):
        self.install()
        runtime = self.vibe / "_logs"
        runtime.mkdir(exist_ok=True)
        (runtime / "runs.json").write_text(
            json.dumps({"runs": [{"id": "lauf-3", "state": "running"}]}), encoding="utf-8"
        )

        code, output = self.run_main(["--yes", "--uninstall", "--vibe", str(self.vibe)])

        self.assertEqual(code, 1)
        self.assertIn("wird gerade verwendet", output)
        self.assertTrue((self.toolchain / "bin" / "vibe").is_file())


class RunningGuardTest(InstallLifecycleBase):
    def write_runs(self, records):
        runtime = self.vibe / "_logs"
        runtime.mkdir(exist_ok=True)
        (runtime / "runs.json").write_text(
            json.dumps({"runs": records}), encoding="utf-8"
        )

    def tmux_check(self, live_sessions=()):
        """Fake-tmux: nur die genannten Sitzungen gelten als vorhanden.

        Alle Werkzeuge gelten als vorhanden, damit die Werkzeugprüfung des
        Setups nicht vor der Installationssperre abbricht. Die eigentliche
        Sitzungsprüfung steuert ausschließlich ``runner``.
        """
        live = set(live_sessions)

        def which(name):
            return "/fake/" + name

        def runner(command, **kwargs):
            exists = "has-session" in command and command[-1] in live
            return subprocess.CompletedProcess(command, 0 if exists else 1, "", "")

        return which, runner

    def test_update_refuses_while_a_run_is_live(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        self.write_runs(
            [
                {
                    "id": "lauf-1",
                    "state": "running",
                    "session": "vibe-lauf-1",
                    "project": str(self.root / "proj"),
                }
            ]
        )
        which, runner = self.tmux_check({"vibe-lauf-1"})

        code, output = self.run_main(
            ["--yes", "--update", "--vibe", str(self.vibe)],
            which=which,
            runner=runner,
        )

        self.assertEqual(code, 1, output)
        self.assertIn("wird gerade verwendet", output)
        self.assertIn("lauf-1", output)
        self.assertEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")

    def test_update_refuses_while_a_starting_run_is_live(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        self.write_runs(
            [
                {
                    "id": "lauf-start",
                    "state": "starting",
                    "session": "vibe-lauf-start",
                    "project": str(self.root / "proj"),
                }
            ]
        )
        which, runner = self.tmux_check({"vibe-lauf-start"})

        code, output = self.run_main(
            ["--yes", "--update", "--vibe", str(self.vibe)],
            which=which,
            runner=runner,
        )

        self.assertEqual(code, 1, output)
        self.assertIn("wird gerade verwendet", output)
        self.assertIn("lauf-start", output)
        self.assertEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")

    def test_update_proceeds_when_a_running_record_has_no_session(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        self.write_runs(
            [
                {
                    "id": "lauf-weg",
                    "state": "running",
                    "session": "vibe-lauf-weg",
                    "project": str(self.root / "proj"),
                }
            ]
        )
        which, runner = self.tmux_check()

        code, output = self.run_main(
            ["--yes", "--update", "--vibe", str(self.vibe)],
            which=which,
            runner=runner,
        )

        self.assertEqual(code, 0, output)
        self.assertNotIn("wird gerade verwendet", output)
        self.assertNotEqual(
            (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n"
        )

    def test_update_proceeds_when_a_starting_record_has_no_session(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        self.write_runs(
            [
                {
                    "id": "lauf-start-weg",
                    "state": "starting",
                    "session": "vibe-lauf-start-weg",
                    "project": str(self.root / "proj"),
                }
            ]
        )
        which, runner = self.tmux_check()

        code, output = self.run_main(
            ["--yes", "--update", "--vibe", str(self.vibe)],
            which=which,
            runner=runner,
        )

        self.assertEqual(code, 0, output)
        self.assertNotIn("wird gerade verwendet", output)
        self.assertNotEqual(
            (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n"
        )

    def test_update_refuses_conservatively_when_tmux_is_unavailable(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        self.write_runs(
            [
                {
                    "id": "lauf-1",
                    "state": "running",
                    "session": "vibe-lauf-1",
                    "project": str(self.root / "proj"),
                }
            ]
        )

        code, output = self.run_main(
            ["--yes", "--update", "--vibe", str(self.vibe)],
            which=lambda name: None,
        )

        self.assertEqual(code, 1, output)
        self.assertIn("wird gerade verwendet", output)
        self.assertEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")

    def test_update_refuses_when_the_run_state_is_unreadable(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        runtime = self.vibe / "_logs"
        runtime.mkdir(exist_ok=True)
        (runtime / "runs.json").write_text("{kein json", encoding="utf-8")

        code, output = self.run_main(["--yes", "--update", "--vibe", str(self.vibe)])

        self.assertEqual(code, 1)
        self.assertIn("nicht lesbar", output)
        self.assertEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")

    def test_force_allows_the_update_of_a_running_installation(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        runtime = self.vibe / "_logs"
        runtime.mkdir(exist_ok=True)
        (runtime / "runs.json").write_text(
            json.dumps({"runs": [{"id": "lauf-1", "state": "running"}]}), encoding="utf-8"
        )

        code, output = self.run_main(
            ["--yes", "--update", "--force", "--vibe", str(self.vibe)],
            which=lambda name: "/fake/" + name,
        )

        self.assertEqual(code, 0)
        self.assertNotEqual((self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n")

    def test_force_bypasses_the_guard_of_a_live_session(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        self.write_runs(
            [
                {
                    "id": "lauf-live",
                    "state": "running",
                    "session": "vibe-lauf-live",
                    "project": str(self.root / "proj"),
                }
            ]
        )
        which, runner = self.tmux_check({"vibe-lauf-live"})

        blocked, blocked_output = self.run_main(
            ["--yes", "--update", "--vibe", str(self.vibe)],
            which=which,
            runner=runner,
        )

        self.assertEqual(blocked, 1, blocked_output)
        self.assertIn("wird gerade verwendet", blocked_output)
        self.assertEqual(
            (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n"
        )

        forced, forced_output = self.run_main(
            ["--yes", "--update", "--force", "--vibe", str(self.vibe)],
            which=which,
            runner=runner,
        )

        self.assertEqual(forced, 0, forced_output)
        self.assertNotEqual(
            (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n"
        )


# ===========================================================================
# Installer-Sperre bei leerem Laufregister (``runs.json``)
# ===========================================================================

import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


# Muss zum Programmabbild von scripts/setup-vibe.py passen; die Integrationstests
# installieren damit eine echte (temporäre) Installation.


def make_b4_kit(root, version="0.18.0"):
    """Baut ein minimales Repository-Abbild mit Versionsdatei."""
    root = Path(root)
    (root / "bin").mkdir(parents=True)
    (root / "src" / "vibe").mkdir(parents=True)
    for name in LAUNCHER_FILES:
        (root / "bin" / name).write_text(
            f"#!/usr/bin/env python3\n# {name}\n", encoding="utf-8"
        )
    for name in PACKAGE_FILES:
        (root / "src" / "vibe" / name).write_text(
            f'"""Testmodul {name}."""\n', encoding="utf-8")
    (root / "bin" / "web").mkdir()
    for name in WEB_FILES:
        (root / "bin" / "web" / name).write_text(f"/* {name} */\n", encoding="utf-8")
    (root / "VERSION").write_text(version + "\n", encoding="utf-8")
    templates = root / "templates" / "generic" / ".vibe"
    templates.mkdir(parents=True)
    (templates / "project.env").write_text("TYPE=generic\n", encoding="utf-8")
    (root / "templates" / "generic" / "AGENTS.md").write_text(
        "# generic\n", encoding="utf-8"
    )
    (root / "data").mkdir()
    (root / "data" / "models.json").write_text('{"models": []}\n', encoding="utf-8")
    verify_data = root / "data" / "verify"
    verify_data.mkdir()
    marker = verify_data / "verify-marker.txt"
    marker.write_text("ok\n", encoding="utf-8")
    digest = hashlib.sha256(marker.read_bytes()).hexdigest()
    (verify_data / "verify.sha256").write_text(
        f"{digest}  verify-marker.txt\n", encoding="utf-8"
    )
    return root


class RuntimeFixture(unittest.TestCase):
    """Nur ein temporärer Laufzeitordner; keine Installation nötig."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.logs = self.root / "logs"
        self.logs.mkdir()

    def tearDown(self):
        cleanup_temporary(self.tmp)

    @property
    def runs_path(self):
        return self.logs / "runs.json"

    @property
    def instances_path(self):
        return self.logs / "instances.json"

    def write_instances(self, entries, version=1):
        self.logs.mkdir(parents=True, exist_ok=True)
        self.instances_path.write_text(
            json.dumps({"version": version, "instances": entries}, indent=1) + "\n",
            encoding="utf-8",
        )

    def instance_entry(
        self, instance_id, kind="ui", session=None, tmux_tmpdir=None, pid=None, **extra
    ):
        runtime = self.logs
        entry = {
            "id": instance_id,
            "kind": kind,
            "profile": "prod",
            "session": session or ("vibe-ui" if kind == "ui" else "vibe-server"),
            "tmux_server": "default",
            "tmux_tmpdir": str(tmux_tmpdir or (runtime / "tmux")),
            "socket": "",
            "pid": pid,
            "started": "2026-12-30T00:00:00+0000",
            "runtime": str(runtime),
            "install": str(self.root / "_toolchain"),
            "workspace": str(self.root / "Vibe"),
        }
        if kind == "ui":
            entry["ui_port"] = 18400
            entry["ui_bind"] = "127.0.0.1"
        else:
            entry["opencode_port"] = 18401
        entry.update(extra)
        return entry

    def write_runs_text(self, text):
        self.runs_path.write_text(text, encoding="utf-8")

    def write_live_run(self, run_id, state="running"):
        session = "vibe-" + run_id
        self.write_runs_text(
            json.dumps(
                {
                    "runs": [
                        {
                            "id": run_id,
                            "state": state,
                            "session": session,
                            "project": str(self.root / "proj"),
                        }
                    ]
                }
            )
        )
        return session

    @staticmethod
    def no_tmux(name):
        return None

    @staticmethod
    def fake_tmux(live_sessions=()):
        """Fake-tmux: nur genannte Sitzungen gelten als vorhanden."""
        live = set(live_sessions)

        def which(name):
            return "/fake/tmux" if name == "tmux" else None

        def runner(command, **kwargs):
            exists = "has-session" in command and command[-1] in live
            return subprocess.CompletedProcess(command, 0 if exists else 1, "", "")

        return which, runner


class EmptyRunStateDirectTest(RuntimeFixture):
    """Direkte Vertragsprüfung von ``running_installation`` (AK1, AK2, AK4, AK6)."""

    def reasons(self):
        return setup.running_installation(self.logs, which=self.no_tmux)

    def test_missing_runs_file_is_not_a_block_reason(self):
        # Bestandsvertrag / Schutzwache: fehlende Datei sperrt nicht.
        self.assertFalse(self.runs_path.exists())
        self.assertEqual([], self.reasons())

    def test_empty_runs_file_is_not_a_block_reason(self):
        # AK1: vorhandene 0-Byte-Datei enthält nachweislich keine Läufe.
        self.write_runs_text("")
        self.assertEqual(0, self.runs_path.stat().st_size)
        self.assertEqual([], self.reasons())

    def test_whitespace_only_runs_file_is_not_a_block_reason(self):
        # AK2: reiner Leerraum ist wie leer zu behandeln.
        for content in ("\n", "  \n\t \n"):
            with self.subTest(content=content):
                self.write_runs_text(content)
                self.assertEqual([], self.reasons())

    def test_non_empty_unreadable_runs_file_remains_a_block_reason(self):
        # AK3: nicht-leerer, kaputter Inhalt sperrt konservativ.
        self.write_runs_text("{kein json")
        reasons = self.reasons()
        self.assertEqual(1, len(reasons))
        self.assertIn("ist nicht lesbar", reasons[0])
        self.assertIn(str(self.runs_path), reasons[0])

    def test_oserror_when_reading_the_runs_path_remains_a_block_reason(self):
        # AK4: ein Verzeichnis anstelle der Datei erzwingt beim Lesen
        # IsADirectoryError (OSError). Kein chmod, weil Rechteänderungen auf
        # FUSE/NTFS nicht verlässlich wirken.
        self.runs_path.mkdir()
        self.assertTrue(self.runs_path.is_dir())
        reasons = self.reasons()
        self.assertEqual(1, len(reasons))
        self.assertIn("ist nicht lesbar", reasons[0])
        self.assertIn(str(self.runs_path), reasons[0])

    def test_live_run_with_existing_session_remains_a_block_reason(self):
        # AK6: running-Eintrag mit existierender tmux-Sitzung sperrt weiterhin.
        session = self.write_live_run("lauf-live", state="running")
        which, runner = self.fake_tmux({session})
        reasons = setup.running_installation(self.logs, runner=runner, which=which)
        self.assertEqual(1, len(reasons))
        self.assertIn("lauf-live", reasons[0])
        self.assertIn("running", reasons[0])


class InstanceRegistryGuardTest(RuntimeFixture):
    """Der Guard liest das Instanzregister und unterscheidet ``nicht prüfbar``."""

    def default_which(self, name):
        return "/fake/tmux" if name == "tmux" else None

    def connection_error_runner(self, unreachable_sessions=()):
        targets = set(unreachable_sessions)

        def runner(command, **kwargs):
            if "has-session" in command:
                target = command[-1]
                if target in targets:
                    return subprocess.CompletedProcess(
                        command, 1, "",
                        "error connecting to /missing/tmux-1/default "
                        "(No such file or directory)",
                    )
                return subprocess.CompletedProcess(command, 1, "", "can't find session")
            if "show-environment" in command:
                return subprocess.CompletedProcess(command, 1, "", "can't find session")
            return subprocess.CompletedProcess(command, 1, "", "")

        return runner

    def test_live_registry_entries_with_unreachable_namespace_block_as_not_checkable(self):
        for kind, session, instance_id in (
            ("ui", "vibe-ui", "inst-ui-1"),
            ("server", "vibe-server", "inst-server-1"),
        ):
            with self.subTest(kind=kind):
                entry = self.instance_entry(
                    instance_id,
                    kind=kind,
                    session=session,
                    tmux_tmpdir=self.root / "missing-tmux",
                    pid=None,
                )
                self.write_instances([entry])
                runner = self.connection_error_runner({session})
                reasons = setup.running_installation(
                    self.logs, runner=runner, which=self.default_which
                )
                text = " ".join(reasons)
                self.assertTrue(reasons, "Die nicht prüfbare Live-Instanz muss sperren")
                self.assertTrue(
                    instance_id in text or session in text, reasons
                )
                self.assertTrue(
                    "nicht prüfbar" in text.lower() or "nicht erreichbar" in text.lower(),
                    reasons,
                )
                self.assertNotIn("verwaist", text.lower(), reasons)

    def test_live_run_record_with_unreachable_recorded_namespace_blocks(self):
        session = self.write_live_run("lauf-unklar", state="running")
        record = json.loads(self.runs_path.read_text(encoding="utf-8"))
        record["runs"][0]["tmux_tmpdir"] = str(self.root / "missing-tmux")
        self.write_runs_text(json.dumps(record))
        runner = self.connection_error_runner({session})
        reasons = setup.running_installation(
            self.logs, runner=runner, which=self.default_which
        )
        text = " ".join(reasons)
        self.assertTrue(reasons, "Ein nicht prüfbarer Live-Lauf muss sperren")
        self.assertIn("lauf-unklar", text)
        self.assertTrue(
            "nicht prüfbar" in text.lower() or "nicht erreichbar" in text.lower(), reasons
        )
        self.assertNotIn("verwaist", text.lower(), reasons)

    def test_stale_registry_entry_without_session_and_dead_pid_is_ignored(self):
        process = subprocess.Popen([sys.executable, "-c", "pass"])
        process.wait()
        entry = self.instance_entry(
            "inst-ui-alt",
            kind="ui",
            session="vibe-ui",
            tmux_tmpdir=self.logs / "tmux",
            pid=process.pid,
        )
        self.write_instances([entry])

        def runner(command, **kwargs):
            return subprocess.CompletedProcess(command, 1, "", "")

        reasons = setup.running_installation(
            self.logs, runner=runner, which=self.default_which
        )
        self.assertEqual([], reasons)

    def test_live_registry_pid_with_absent_session_blocks_conservatively(self):
        entry = self.instance_entry(
            "inst-ui-race",
            kind="ui",
            session="vibe-ui",
            tmux_tmpdir=self.logs / "tmux",
            pid=os.getpid(),
        )
        self.write_instances([entry])

        def runner(command, **kwargs):
            return subprocess.CompletedProcess(command, 1, "", "can't find session")

        reasons = setup.running_installation(
            self.logs, runner=runner, which=self.default_which
        )
        self.assertTrue(reasons, "Lebende PID ohne nachweisbar fehlende Sitzung sperrt")
        self.assertNotIn("verwaist", " ".join(reasons).lower())

    def test_corrupt_registry_blocks_as_unreadable(self):
        self.write_instances([])
        self.instances_path.write_text("{kein json", encoding="utf-8")
        reasons = setup.running_installation(self.logs, which=self.no_tmux)
        self.assertTrue(reasons)
        self.assertTrue(any("nicht lesbar" in reason for reason in reasons), reasons)
        self.assertTrue(any(str(self.instances_path) in reason for reason in reasons), reasons)

    def test_missing_empty_or_whitespace_registry_is_not_a_block_reason(self):
        for content in (None, "", "\n \t \n"):
            with self.subTest(content=content):
                if content is None:
                    if self.instances_path.exists():
                        self.instances_path.unlink()
                else:
                    self.write_instances([])
                    self.instances_path.write_text(content, encoding="utf-8")
                self.assertEqual(
                    [], setup.running_installation(self.logs, which=self.no_tmux)
                )

    def identity_runner(self, runtime_marker):
        def runner(command, **kwargs):
            target = None
            if "-t" in command:
                target = command[command.index("-t") + 1]
            if "has-session" in command:
                if target == "vibe-ui":
                    return subprocess.CompletedProcess(command, 0, "", "")
                return subprocess.CompletedProcess(command, 1, "", "can't find session")
            if "show-environment" in command:
                if target != "vibe-ui":
                    return subprocess.CompletedProcess(command, 1, "", "can't find session")
                if "VIBE_RUNTIME" in command:
                    if runtime_marker is None:
                        return subprocess.CompletedProcess(
                            command, 1, "unknown variable: VIBE_RUNTIME", ""
                        )
                    return subprocess.CompletedProcess(
                        command, 0, "VIBE_RUNTIME=" + runtime_marker + "\n", ""
                    )
                if "VIBE_MANAGED" in command:
                    return subprocess.CompletedProcess(command, 0, "VIBE_MANAGED=ui\n", "")
                lines = ["VIBE_MANAGED=ui"]
                if runtime_marker is not None:
                    lines.append("VIBE_RUNTIME=" + runtime_marker)
                return subprocess.CompletedProcess(command, 0, "\n".join(lines) + "\n", "")
            return subprocess.CompletedProcess(command, 1, "", "")

        return runner

    def test_fixed_session_of_another_runtime_does_not_block(self):
        runner = self.identity_runner(str(self.root / "other-runtime"))
        reasons = setup.running_installation(
            self.logs, runner=runner, which=self.default_which
        )
        self.assertEqual([], reasons)

    def test_fixed_session_with_own_runtime_marker_blocks(self):
        runner = self.identity_runner(str(self.logs))
        reasons = setup.running_installation(
            self.logs, runner=runner, which=self.default_which
        )
        self.assertTrue(any("vibe-ui" in reason for reason in reasons), reasons)

    def test_fixed_session_without_runtime_marker_still_blocks(self):
        runner = self.identity_runner(None)
        reasons = setup.running_installation(
            self.logs, runner=runner, which=self.default_which
        )
        self.assertTrue(any("vibe-ui" in reason for reason in reasons), reasons)


class RuntimeNamespaceGuardTest(unittest.TestCase):
    """Guard sieht echte Sitzungen in ``<runtime>/tmux`` und recorded namespaces.

    Ein PATH-Waechter weist tmux-Aufrufe ohne effektives ``TMUX_TMPDIR`` ab,
    damit weder der alte Stand noch ein Fehler den gemeinsamen Server unter
    ``/tmp`` anfassen kann.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.logs = self.root / "logs"
        self.logs.mkdir()
        real_tmux = shutil.which("tmux")
        self.assertIsNotNone(real_tmux)
        self.guard_bin = self.root / "tmux-guard-bin"
        self.guard_bin.mkdir()
        script = self.guard_bin / "tmux"
        script.write_text(
            "#!/bin/bash\n"
            'if [ -n "${TMUX:-}" ] || [ -n "${TMUX_PANE:-}" ]; then\n'
            '  echo "test-tmux-guard: inherited TMUX/TMUX_PANE" >&2\n'
            "  exit 97\n"
            "fi\n"
            'if [ -z "${TMUX_TMPDIR:-}" ]; then\n'
            '  echo "test-tmux-guard: TMUX_TMPDIR unset" >&2\n'
            "  exit 96\n"
            "fi\n"
            "exec " + shlex.quote(real_tmux) + ' "$@"\n',
            encoding="utf-8",
        )
        script.chmod(0o755)
        self.tmux_dirs = []
        self.saved_env = {}
        for key in ("TMUX", "TMUX_PANE", "TMUX_TMPDIR"):
            self.saved_env[key] = os.environ.pop(key, None)

    def tearDown(self):
        for directory in self.tmux_dirs:
            if directory.is_dir():
                subprocess.run(
                    ["tmux", "kill-server"],
                    env=self.clean_env(directory),
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
        for key, value in self.saved_env.items():
            if value is not None:
                os.environ[key] = value
        cleanup_temporary(self.tmp)

    @staticmethod
    def clean_env(directory):
        env = dict(os.environ)
        env.pop("TMUX", None)
        env.pop("TMUX_PANE", None)
        env["TMUX_TMPDIR"] = str(directory)
        return env

    def make_namespace(self, name):
        directory = self.root / name
        directory.mkdir()
        directory.chmod(0o700)
        self.tmux_dirs.append(directory)
        return directory

    def start_session(self, directory, session, kind, runtime, socket_name=None):
        env = self.clean_env(directory)
        prefix = ["-L", socket_name] if socket_name else []
        result = subprocess.run(
            [
                "tmux", *prefix, "new-session", "-d", "-s", session,
                "-e", "VIBE_MANAGED=" + kind,
                "-e", "VIBE_RUNTIME=" + str(runtime),
                "-e", "VIBE_PROFILE=prod",
                "--", "bash", "-lc", "sleep 120",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def guard_which(self, name):
        if name == "tmux":
            return str(self.guard_bin / "tmux")
        return "/fake/" + name

    def write_instances(self, entries):
        (self.logs / "instances.json").write_text(
            json.dumps({"version": 1, "instances": entries}, indent=1) + "\n",
            encoding="utf-8",
        )

    def entry(self, instance_id, kind, session, tmux_tmpdir, pid=None):
        data = {
            "id": instance_id,
            "kind": kind,
            "profile": "prod",
            "session": session,
            "tmux_server": "default",
            "tmux_tmpdir": str(tmux_tmpdir),
            "socket": "",
            "pid": pid,
            "started": "2026-12-30T00:00:00+0000",
            "runtime": str(self.logs),
            "install": str(self.root / "_toolchain"),
            "workspace": str(self.root / "Vibe"),
        }
        if kind == "ui":
            data["ui_port"] = 18400
            data["ui_bind"] = "127.0.0.1"
        else:
            data["opencode_port"] = 18401
        return data

    def test_live_entries_in_runtime_tmux_are_detected_without_caller_env(self):
        runtime_tmux = self.logs / "tmux"
        runtime_tmux.mkdir()
        runtime_tmux.chmod(0o700)
        self.tmux_dirs.append(runtime_tmux)
        self.start_session(runtime_tmux, "vibe-ui", "ui", self.logs)
        self.start_session(runtime_tmux, "vibe-server", "server", self.logs)
        self.write_instances(
            [
                self.entry("inst-ui-live", "ui", "vibe-ui", runtime_tmux),
                self.entry("inst-server-live", "server", "vibe-server", runtime_tmux),
            ]
        )

        reasons = setup.running_installation(self.logs, which=self.guard_which)

        text = " ".join(reasons)
        self.assertTrue(
            "vibe-ui" in text or "inst-ui-live" in text,
            "Die UI-Sitzung in <runtime>/tmux muss der Guard sehen:\n" + text,
        )
        self.assertTrue(
            "vibe-server" in text or "inst-server-live" in text,
            "Die Server-Sitzung in <runtime>/tmux muss der Guard sehen:\n" + text,
        )

    def test_live_entry_in_recorded_namespace_is_detected_without_caller_env(self):
        recorded = self.make_namespace("recorded-tmux")
        self.start_session(recorded, "vibe-ui-alt", "ui", self.logs)
        self.write_instances(
            [
                self.entry("inst-ui-recorded", "ui", "vibe-ui-alt", recorded),
            ]
        )

        reasons = setup.running_installation(self.logs, which=self.guard_which)

        text = " ".join(reasons)
        self.assertTrue(
            "inst-ui-recorded" in text or "vibe-ui-alt" in text,
            "Der Guard muss das aufgezeichnete Namensraum nutzen:\n" + text,
        )

    def test_live_run_record_in_recorded_namespace_is_detected(self):
        recorded = self.make_namespace("run-recorded")
        self.start_session(
            recorded, "vibe-lauf", "run", self.logs, socket_name="vibe-lauf"
        )
        (self.logs / "runs.json").write_text(
            json.dumps(
                {
                    "runs": [
                        {
                            "id": "lauf-recorded",
                            "state": "running",
                            "session": "vibe-lauf",
                            "project": str(self.root / "proj"),
                            "tmux_tmpdir": str(recorded),
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

        reasons = setup.running_installation(self.logs, which=self.guard_which)

        text = " ".join(reasons)
        self.assertIn("lauf-recorded", text)
        self.assertIn("running", text)
        self.assertNotIn("nicht prüfbar", text.lower())


class InstallerFixture(RuntimeFixture):
    """Echte temporäre Installation plus bereinigter CLI-Harness."""

    def setUp(self):
        super().setUp()
        self.kit = make_b4_kit(self.root / "kit")
        self.vibe = self.root / "Vibe"
        self.toolchain = self.vibe / "_toolchain"
        self.home = self.root / "home"
        self.home.mkdir()
        # Die CLI prüft das Laufregister im Logverzeichnis ``--logs``.
        self.logs = self.vibe / "_logs"

    def install(self, mode="update", timestamp="20261101-100000"):
        # ``install_program_files`` erwartet das Installationsziel (Toolchain),
        # genau wie ``main`` es mit ``--install`` übergibt.
        return setup.install_program_files(
            self.kit, self.toolchain, mode=mode, timestamp=timestamp
        )

    def prepare_update(self):
        """Bestehende Installation mit klar erkennbarer alter Programmdatei."""
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")

    def run_main(self, args, which=None, runner=None):
        out = io.StringIO()
        # Bereinigte Umgebung: kein VIBE_INSTALL, kein produktives HOME.
        # Die Assertions dieses Moduls erwarten deutsche Meldungen.
        environ = {"HOME": str(self.home), "PATH": os.environ.get("PATH", ""),
                   "LANG": "de_DE.UTF-8"}
        code = setup.main(
            list(args) + [
                "--install", str(self.toolchain),
                "--logs", str(self.vibe / "_logs"),
            ],
            output=lambda text="": out.write(str(text) + "\n"),
            which=which or (lambda name: None),
            runner=runner or (
                lambda command, **kwargs: subprocess.CompletedProcess(
                    command, 1, "", ""
                )
            ),
            platform_info=platform_info(),
            home=self.home,
            kit=self.kit,
            interactive=False,
            is_root=False,
            has_sudo=False,
            environ=environ,
        )
        return code, out.getvalue()

    @staticmethod
    def all_tools(name):
        return "/fake/" + name


class InstanceRegistryUpdateGuardTest(InstallerFixture):
    """Ein nicht prüfbarer Registereintrag sperrt das Update als solcher."""

    def test_update_refuses_when_registry_namespace_is_unreachable(self):
        self.prepare_update()
        self.logs.mkdir(parents=True)
        self.logs.joinpath("instances.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "instances": [
                        {
                            "id": "inst-ui-unklar",
                            "kind": "ui",
                            "profile": "prod",
                            "session": "vibe-ui",
                            "tmux_server": "default",
                            "tmux_tmpdir": str(self.root / "missing-tmux"),
                            "socket": "",
                            "pid": None,
                            "ui_port": 18400,
                            "ui_bind": "127.0.0.1",
                            "started": "2026-12-30T00:00:00+0000",
                            "runtime": str(self.vibe / "_logs"),
                            "install": str(self.toolchain),
                            "workspace": str(self.vibe),
                        }
                    ],
                },
                indent=1,
            )
            + "\n",
            encoding="utf-8",
        )

        def which(name):
            return "/fake/" + name

        def runner(command, **kwargs):
            if "has-session" in command:
                return subprocess.CompletedProcess(
                    command, 1, "",
                    "error connecting to /missing/tmux-1/default "
                    "(No such file or directory)",
                )
            return subprocess.CompletedProcess(command, 1, "", "")

        code, output = self.run_main(
            ["--yes", "--update", "--vibe", str(self.vibe)],
            which=which,
            runner=runner,
        )

        self.assertEqual(1, code, output)
        self.assertIn("wird gerade verwendet", output)
        self.assertTrue(
            "nicht prüfbar" in output.lower() or "nicht erreichbar" in output.lower(),
            output,
        )
        self.assertEqual(
            "ALT\n", (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8")
        )


class UpdateWithEmptyRunsTest(InstallerFixture):
    """AK1/AK2/AK3/AK4 aus Sicht des ``--update``-Pfads."""

    def test_update_runs_through_with_an_empty_runs_file(self):
        self.prepare_update()
        self.logs.mkdir(parents=True)
        self.write_runs_text("")
        self.assertEqual(0, self.runs_path.stat().st_size)

        code, output = self.run_main(
            ["--yes", "--update", "--vibe", str(self.vibe)],
            which=self.all_tools,
        )

        self.assertEqual(0, code, output)
        self.assertNotIn("wird gerade verwendet", output)
        self.assertNotIn("nicht lesbar", output)
        self.assertNotEqual(
            "ALT\n", (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8")
        )

    def test_update_runs_through_with_a_whitespace_only_runs_file(self):
        self.prepare_update()
        self.logs.mkdir(parents=True)
        self.write_runs_text("\n")

        code, output = self.run_main(
            ["--yes", "--update", "--vibe", str(self.vibe)],
            which=self.all_tools,
        )

        self.assertEqual(0, code, output)
        self.assertNotIn("wird gerade verwendet", output)
        self.assertNotEqual(
            "ALT\n", (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8")
        )

    def test_update_still_refuses_a_non_empty_unreadable_runs_file(self):
        # AK3: Bestandsvertrag RunningGuardTest bleibt ungeschwächt.
        self.prepare_update()
        self.logs.mkdir(parents=True)
        self.write_runs_text("{kein json")

        code, output = self.run_main(
            ["--yes", "--update", "--vibe", str(self.vibe)],
            which=self.all_tools,
        )

        self.assertEqual(1, code, output)
        self.assertIn("wird gerade verwendet", output)
        self.assertIn("nicht lesbar", output)
        self.assertEqual(
            "ALT\n", (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8")
        )

    def test_update_still_refuses_when_the_runs_path_is_unreadable(self):
        # AK4: OSError beim Lesen (hier: Verzeichnis statt Datei).
        self.prepare_update()
        self.logs.mkdir(parents=True)
        self.runs_path.mkdir()

        code, output = self.run_main(
            ["--yes", "--update", "--vibe", str(self.vibe)],
            which=self.all_tools,
        )

        self.assertEqual(1, code, output)
        self.assertIn("wird gerade verwendet", output)
        self.assertIn("nicht lesbar", output)
        self.assertEqual(
            "ALT\n", (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8")
        )

    def test_update_still_refuses_a_running_run_with_live_session(self):
        # AK6: running + existierende tmux-Sitzung sperrt weiterhin.
        self.prepare_update()
        self.logs.mkdir(parents=True)
        session = self.write_live_run("lauf-live", state="running")
        which, runner = RuntimeFixture.fake_tmux({session})

        code, output = self.run_main(
            ["--yes", "--update", "--vibe", str(self.vibe)],
            which=which,
            runner=runner,
        )

        self.assertEqual(1, code, output)
        self.assertIn("wird gerade verwendet", output)
        self.assertIn("lauf-live", output)
        self.assertEqual(
            "ALT\n", (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8")
        )

    def test_update_still_refuses_a_starting_run_with_live_session(self):
        # AK6: starting + existierende tmux-Sitzung sperrt weiterhin.
        self.prepare_update()
        self.logs.mkdir(parents=True)
        session = self.write_live_run("lauf-start", state="starting")
        which, runner = RuntimeFixture.fake_tmux({session})

        code, output = self.run_main(
            ["--yes", "--update", "--vibe", str(self.vibe)],
            which=which,
            runner=runner,
        )

        self.assertEqual(1, code, output)
        self.assertIn("wird gerade verwendet", output)
        self.assertIn("lauf-start", output)
        self.assertEqual(
            "ALT\n", (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8")
        )


class UninstallWithEmptyRunsTest(InstallerFixture):
    """AK5: Uninstall wird durch ein leeres Register nicht blockiert."""

    def test_uninstall_runs_through_with_an_empty_runs_file(self):
        self.install()
        self.logs.mkdir(parents=True)
        self.write_runs_text("")

        code, output = self.run_main(
            ["--yes", "--uninstall", "--vibe", str(self.vibe)],
            which=self.all_tools,
        )

        self.assertEqual(0, code, output)
        self.assertNotIn("wird gerade verwendet", output)
        self.assertFalse((self.toolchain / "bin" / "vibe").exists())

    def test_uninstall_still_refuses_a_running_run_with_live_session(self):
        self.install()
        self.logs.mkdir(parents=True)
        session = self.write_live_run("lauf-live", state="running")
        which, runner = RuntimeFixture.fake_tmux({session})

        code, output = self.run_main(
            ["--yes", "--uninstall", "--vibe", str(self.vibe)],
            which=which,
            runner=runner,
        )

        self.assertEqual(1, code, output)
        self.assertIn("wird gerade verwendet", output)
        self.assertIn("lauf-live", output)
        self.assertTrue((self.toolchain / "bin" / "vibe").is_file())


class RollbackWithEmptyRunsTest(InstallerFixture):
    """AK5: Rollback wird durch ein leeres Register nicht blockiert."""

    def prepare_rollback(self):
        self.install(timestamp="20261101-100000")
        (self.toolchain / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")
        self.install(timestamp="20261101-180000")

    def test_rollback_runs_through_with_an_empty_runs_file(self):
        self.prepare_rollback()
        self.logs.mkdir(parents=True, exist_ok=True)
        self.write_runs_text("")

        code, output = self.run_main(
            ["--yes", "--rollback", "--vibe", str(self.vibe)],
            which=self.all_tools,
        )

        self.assertEqual(0, code, output)
        self.assertNotIn("wird gerade verwendet", output)
        self.assertIn("Rollback", output)
        self.assertEqual(
            "ALT\n", (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8")
        )

    def test_rollback_still_refuses_a_running_run_with_live_session(self):
        self.prepare_rollback()
        self.logs.mkdir(parents=True, exist_ok=True)
        session = self.write_live_run("lauf-live", state="running")
        which, runner = RuntimeFixture.fake_tmux({session})

        code, output = self.run_main(
            ["--yes", "--rollback", "--vibe", str(self.vibe)],
            which=which,
            runner=runner,
        )

        self.assertEqual(1, code, output)
        self.assertIn("wird gerade verwendet", output)
        self.assertIn("lauf-live", output)
        self.assertNotEqual(
            "ALT\n", (self.toolchain / "bin" / "vibe").read_text(encoding="utf-8")
        )


# ===========================================================================
# Abnahme: Testläufe dürfen die laufende Instanz nicht verändern
# ===========================================================================

import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

WRAPPER = REPO / "install-vibe.sh"


# Variablen, die im Vorfall Produktivpfade trugen. Ein Test darf sie nie aus
# dem Prozess erben; die Vorfall-Umgebung wird nur als ``environ`` übergeben.
INCIDENT_KEYS = (
    "VIBE",
    "VIBE_PROFILE",
    "VIBE_INSTALL",
    "VIBE_STATE",
    "VIBE_RUNTIME",
    "VIBE_CONFIG_FILE",
    "VIBE_AGENTS_DIR",
)


def make_b17_kit(root, version="0.18.0"):
    """Minimales Kit-Abbild; alle Programmdateien und Vorlagen sind vorhanden."""
    root = Path(root)
    (root / "bin").mkdir(parents=True)
    (root / "src" / "vibe").mkdir(parents=True)
    for name in LAUNCHER_FILES:
        (root / "bin" / name).write_text(
            "#!/usr/bin/env python3\n# " + name + "\n", encoding="utf-8"
        )
    for name in PACKAGE_FILES:
        (root / "src" / "vibe" / name).write_text(
            '"""Testmodul ' + name + '."""\n', encoding="utf-8")
    (root / "bin" / "web").mkdir()
    for name in WEB_FILES:
        (root / "bin" / "web" / name).write_text("/* " + name + " */\n", encoding="utf-8")
    (root / "VERSION").write_text(version + "\n", encoding="utf-8")
    templates = root / "templates" / "generic" / ".vibe"
    templates.mkdir(parents=True)
    (templates / "project.env").write_text("TYPE=generic\n", encoding="utf-8")
    (root / "templates" / "generic" / "AGENTS.md").write_text("# generic\n", encoding="utf-8")
    (root / "data").mkdir()
    (root / "data" / "models.json").write_text('{"models": []}\n', encoding="utf-8")
    verify_data = root / "data" / "verify"
    verify_data.mkdir()
    marker = verify_data / "verify-marker.txt"
    marker.write_text("ok\n", encoding="utf-8")
    digest = hashlib.sha256(marker.read_bytes()).hexdigest()
    (verify_data / "verify.sha256").write_text(
        f"{digest}  verify-marker.txt\n", encoding="utf-8"
    )
    return root


def essential_which(name):
    """Alle benötigten Werkzeuge gelten als vorhanden, tmux aber nicht.

    ``tmux`` bleibt absichtlich unsichtbar: ``running_installation`` soll keine
    Sitzung prüfen und damit keine echte Umgebung des Rechners anfassen.
    """
    return None if name == "tmux" else "/fake/" + name


def platform_info_for_isolation():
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


def snapshot(root):
    """SHA-256 je Datei relativ zum Wurzelordner."""
    root = Path(root)
    digests = {}
    if not root.exists():
        return digests
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digests[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return digests


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")


class B17Base(unittest.TestCase):
    """Fake-Produktivbereich und ein davon getrennter Temp-Prüfbereich."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)

        # Fake-Produktivbereich: sieht aus wie die laufende Installation des
        # Vorfalls, liegt aber vollständig unter tempfile.
        self.prod_root = self.root / "produktion"
        self.fake_home = self.prod_root / "home"
        self.fake_workspace = self.prod_root / "VibeCode"
        self.fake_install = self.fake_workspace / "_toolchain"
        # Eigener Laufzeitordner (nicht <workspace>/_logs), damit ein
        # unveränderter Reuse-Lauf die Fake-Konfiguration nicht neu schreibt.
        self.fake_runtime = self.prod_root / "runtime"
        self.fake_config = self.fake_home / ".config" / "vibe" / "config.json"
        self._make_fake_installation()

        # Prüfbereich: alle schreibenden Soll-Pfade.
        self.temp_root = self.root / "pruefung"
        self.temp_root.mkdir()

        self.kit = make_b17_kit(self.root / "kit")

        self.incident_environ = {
            "HOME": str(self.fake_home),
            "VIBE": str(self.fake_workspace),
            "VIBE_INSTALL": str(self.fake_install),
            "VIBE_STATE": str(self.fake_install),
            "VIBE_RUNTIME": str(self.fake_runtime),
            "VIBE_CONFIG_FILE": str(self.fake_config),
            "PATH": os.environ.get("PATH", ""),
        }

    def _make_fake_installation(self):
        (self.fake_install / "bin").mkdir(parents=True)
        (self.fake_install / "bin" / "vibe").write_text(
            "#!/bin/sh\necho vibe\n", encoding="utf-8"
        )
        write_json(self.fake_install / "harness.json", {"harness": "opencode"})
        write_json(
            self.fake_install / "version.json",
            {"version": "0.1.0", "mode": "update", "source": str(self.fake_install)},
        )
        write_json(
            self.fake_config,
            {
                "profiles": {
                    "prod": {
                        "workspace": str(self.fake_workspace),
                        "install": str(self.fake_install),
                        "state": str(self.fake_install),
                        "runtime": str(self.fake_runtime),
                    }
                }
            },
        )

    def runner(self, command, **kwargs):
        return subprocess.CompletedProcess(command, 1, "", "")

    def run_main(self, args, environ=None, kit=None):
        out = io.StringIO()
        # Auch explizit übergebene Environs erhalten deutschsprachige Meldungen;
        # alle Assertions in diesem Modul erwarten die deutsche Fassung.
        environ = dict(self.incident_environ if environ is None else environ)
        environ.setdefault("LANG", "de_DE.UTF-8")
        code = setup.main(
            list(args),
            output=lambda text="": out.write(str(text) + "\n"),
            which=essential_which,
            runner=self.runner,
            platform_info=platform_info_for_isolation(),
            kit=kit or self.kit,
            interactive=False,
            is_root=True,
            has_sudo=False,
            environ=self.incident_environ if environ is None else environ,
        )
        return code, out.getvalue()

    def clean_environ(self, home):
        return {"HOME": str(home), "PATH": os.environ.get("PATH", "")}

    def assert_prod_unchanged(self, before):
        self.assertEqual(before, snapshot(self.prod_root),
                         "Der Fake-Produktivbereich wurde verändert")
        self.assertEqual(
            [], sorted(self.fake_install.glob("backup-*")),
            "Im Fake-Produktivbereich entstand eine Sicherung",
        )


class MainEnvironTest(B17Base):
    """AK1: main löst alle Pfade aus dem übergebenen environ auf."""

    def test_dry_run_resolves_defaults_from_the_given_environ(self):
        home = self.temp_root / "home"
        workspace = self.temp_root / "Workspace"
        install = self.temp_root / "toolchain"
        runtime = self.temp_root / "logs"
        environ = {
            "HOME": str(home),
            "VIBE": str(workspace),
            "VIBE_INSTALL": str(install),
            "VIBE_RUNTIME": str(runtime),
            "PATH": os.environ.get("PATH", ""),
        }

        code, output = self.run_main(["--yes", "--dry-run"], environ=environ)

        self.assertEqual(code, 0, output)
        self.assertIn(str(workspace), output)
        self.assertIn(str(install), output)
        self.assertIn(str(runtime), output)
        self.assertIn(
            str(home / ".config" / "vibe" / "config.json"), output,
            "Die dry-run-Ausgabe nennt nicht den Konfigurationspfad aus environ",
        )
        # Eine Vorschau schreibt nichts.
        self.assertFalse(workspace.exists(), output)
        self.assertFalse(install.exists(), output)

    def test_closing_hint_reads_the_given_environ(self):
        home = self.temp_root / "home"
        workspace = self.temp_root / "Workspace"
        install = self.temp_root / "toolchain"
        runtime = self.temp_root / "logs"
        other_vibe = self.temp_root / "andere-quelle"
        environ = {
            "HOME": str(home),
            "VIBE": str(other_vibe),
            "PATH": os.environ.get("PATH", ""),
        }

        code, output = self.run_main(
            ["--yes", "--skip-deps", "--no-launcher", "--no-register",
             "--vibe", str(workspace), "--install", str(install),
             "--logs", str(runtime)],
            environ=environ,
        )

        self.assertEqual(code, 0, output)
        self.assertIn("Hinweis: VIBE=" + str(other_vibe), output)
        self.assertFalse(other_vibe.exists(), output)


class UpdateGuardTest(B17Base):
    """AK2: --update auf die laufende Instanz wird ohne --source verweigert."""

    def test_update_on_the_running_instance_is_refused_without_writes(self):
        before = snapshot(self.prod_root)
        temp_workspace = self.temp_root / "Arbeitsbereich"

        code, output = self.run_main([
            "--vibe", str(temp_workspace), "--update", "--yes",
            "--skip-deps", "--no-launcher", "--no-register",
        ])

        self.assertEqual(code, 1, output)
        self.assertIn("--source", output,
                      "Die Verweigerung muss die autorisierte Quelle nennen")
        self.assert_prod_unchanged(before)
        self.assertFalse(temp_workspace.exists(),
                         "Trotz Verweigerung wurde ein Workspace angelegt")

    def test_update_with_an_explicit_install_on_the_running_instance_is_refused(self):
        """Review 1/Medium: Ein explizites ``--install`` befreit den Guard nicht.

        Zeigt ``--install`` auf die erkannte laufende Installation, ist das
        ebenso eine Aktualisierung der laufenden Instanz wie das implizit
        aufgelöste Ziel. Ohne ``--source`` darf sie nichts schreiben.
        """
        before = snapshot(self.prod_root)

        code, output = self.run_main([
            "--vibe", str(self.fake_workspace), "--install", str(self.fake_install),
            "--update", "--yes", "--skip-deps", "--no-launcher", "--no-register",
        ])

        self.assertEqual(code, 1, output)
        self.assertIn("--source", output,
                      "Die Verweigerung muss die autorisierte Quelle nennen")
        self.assert_prod_unchanged(before)

    def test_update_with_an_explicit_install_and_source_is_allowed(self):
        """Gegenprobe: ``--source`` autorisiert dasselbe explizite Ziel."""
        kit = make_b17_kit(self.temp_root / "kit-quelle", version="9.9.9")

        code, output = self.run_main([
            "--vibe", str(self.fake_workspace), "--install", str(self.fake_install),
            "--update", "--yes", "--skip-deps", "--no-launcher", "--no-register",
            "--source", str(kit),
        ])

        self.assertEqual(code, 0, output)
        recorded = json.loads(
            (self.fake_install / "version.json").read_text(encoding="utf-8")
        )
        self.assertEqual(recorded["version"], "9.9.9",
                         "Das autorisierte Update hat die Installation nicht aktualisiert")
        self.assertEqual(Path(recorded["source"]), kit.resolve())

    def test_dry_run_on_the_running_instance_is_allowed_and_explains_the_guard(self):
        before = snapshot(self.prod_root)

        code, output = self.run_main(["--yes", "--dry-run", "--update"])

        self.assertEqual(code, 0, output)
        self.assertIn("--source", output,
                      "Auch die Vorschau muss den Guard-Hinweis zeigen")
        self.assert_prod_unchanged(before)

    def test_reuse_on_the_running_instance_is_not_blocked(self):
        """``--reuse`` ist keine autorisierte Aktualisierung.

        Der Guard betrifft nur ``--update``. Wiederverwenden darf fehlende
        Dateien ergänzen, aber keine vorhandenen überschreiben und keine
        Sicherung anlegen. Die globale Konfiguration bleibt unverändert.
        """
        config_before = snapshot(self.fake_home)
        existing = {}
        for name in ("bin/vibe", "harness.json", "version.json"):
            path = self.fake_install / name
            existing[name] = path.read_bytes()

        code, output = self.run_main([
            "--reuse", "--yes", "--skip-deps", "--no-launcher", "--no-register",
            "--vibe", str(self.fake_workspace), "--logs", str(self.fake_runtime),
        ])

        self.assertEqual(code, 0, output)
        for name, content in existing.items():
            self.assertEqual(
                (self.fake_install / name).read_bytes(), content,
                "Wiederverwenden hat " + name + " überschrieben",
            )
        self.assertEqual(
            [], sorted(self.fake_install.glob("backup-*")),
            "Wiederverwenden legte eine Sicherung an",
        )
        self.assertEqual(
            config_before, snapshot(self.fake_home),
            "Wiederverwenden hat die Konfiguration neu geschrieben",
        )


class IsolatedUpdateTest(B17Base):
    """AK4/AK5: Ein Test-Update schreibt ausschließlich unter den Temp-Root."""

    def test_test_update_writes_only_into_the_temp_root(self):
        """AK5: Ein Test--update schreibt ausschließlich in den Temp-Root.

        Die Prüf-Installation simuliert eine bestehende Installation. Nach dem
        Update liegen Programmdateien, Sicherung, ``version.json`` und die
        Konfiguration unter dem Temp-Root; der Fake-Produktivbereich bleibt
        byte-identisch.
        """
        before = snapshot(self.prod_root)
        home = self.temp_root / "home"
        workspace = self.temp_root / "Workspace"
        install = self.temp_root / "toolchain"
        runtime = self.temp_root / "logs"
        (install / "bin").mkdir(parents=True)
        (install / "bin" / "vibe").write_text("ALT\n", encoding="utf-8")

        code, output = self.run_main(
            ["--update", "--yes", "--skip-deps", "--no-launcher",
             "--no-register", "--vibe", str(workspace),
             "--install", str(install), "--logs", str(runtime)],
            environ=self.clean_environ(home),
        )

        self.assertEqual(code, 0, output)
        self.assertNotEqual(
            (install / "bin" / "vibe").read_text(encoding="utf-8"), "ALT\n",
            "Das Test--update hat die Prüf-Installation nicht aktualisiert",
        )
        self.assertTrue((install / "harness.json").is_file(), output)
        self.assertTrue((install / "version.json").is_file(), output)
        self.assertTrue(
            list(install.glob("backup-*")),
            "Das Update legte keine Sicherung unter dem Temp-Root an",
        )
        recorded = json.loads(
            (install / "version.json").read_text(encoding="utf-8")
        )
        self.assertEqual(Path(recorded["source"]), self.kit.resolve())
        config_path = home / ".config" / "vibe" / "config.json"
        self.assertTrue(config_path.is_file(), output)
        data = json.loads(config_path.read_text(encoding="utf-8"))
        prod = data["profiles"]["prod"]
        self.assertEqual(prod["workspace"], str(workspace))
        self.assertEqual(prod["install"], str(install))
        self.assertEqual(prod["runtime"], str(runtime))
        self.assert_prod_unchanged(before)

    def test_environ_install_target_wins_without_a_cli_option(self):
        before = snapshot(self.prod_root)
        home = self.temp_root / "home"
        workspace = self.temp_root / "EnvironWorkspace"
        install = self.temp_root / "environ-toolchain"
        runtime = self.temp_root / "environ-logs"
        environ = {
            "HOME": str(home),
            "VIBE": str(workspace),
            "VIBE_INSTALL": str(install),
            "VIBE_RUNTIME": str(runtime),
            "PATH": os.environ.get("PATH", ""),
        }

        code, output = self.run_main(
            ["--yes", "--skip-deps", "--no-launcher", "--no-register"],
            environ=environ,
        )

        self.assertEqual(code, 0, output)
        self.assertTrue((install / "bin" / "vibe").is_file(),
                        "Das Installationsziel kam nicht aus environ:\n" + output)
        self.assertFalse(
            (home / "VibeCode" / "_toolchain").exists(),
            "Das Standardziel der Prozessumgebung wurde verwendet",
        )
        config_path = home / ".config" / "vibe" / "config.json"
        self.assertTrue(config_path.is_file(), output)
        data = json.loads(config_path.read_text(encoding="utf-8"))
        self.assertEqual(data["profiles"]["prod"]["install"], str(install))
        self.assertEqual(data["profiles"]["prod"]["runtime"], str(runtime))
        self.assert_prod_unchanged(before)


class SourceOptionTest(B17Base):
    """AK3: --source benennt die autorisierte Quelle ausdrücklich."""

    def test_update_with_an_explicit_source_updates_the_instance(self):
        kit = make_b17_kit(self.temp_root / "kit-quelle", version="9.9.9")

        code, output = self.run_main([
            "--update", "--yes", "--skip-deps", "--no-launcher",
            "--no-register", "--vibe", str(self.fake_workspace),
            "--source", str(kit),
        ])

        self.assertEqual(code, 0, output)
        recorded = json.loads(
            (self.fake_install / "version.json").read_text(encoding="utf-8")
        )
        self.assertEqual(recorded["version"], "9.9.9")
        self.assertEqual(Path(recorded["source"]), kit.resolve(),
                         "version.json nennt nicht die benannte Quelle")

    def test_source_with_a_broken_directory_changes_nothing(self):
        before = snapshot(self.prod_root)
        broken = self.temp_root / "kaputte-quelle"
        broken.mkdir()

        code, output = self.run_main([
            "--update", "--yes", "--skip-deps", "--no-launcher",
            "--no-register", "--vibe", str(self.fake_workspace),
            "--source", str(broken),
        ])

        self.assertEqual(code, 1, output)
        self.assertIn("Unvollständiges Quellverzeichnis", output)
        self.assert_prod_unchanged(before)

    def test_install_wrapper_names_its_own_source(self):
        text = WRAPPER.read_text(encoding="utf-8")

        self.assertIn("--source", text)
        self.assertIn('"$KIT"', text)


if __name__ == "__main__":
    unittest.main()
