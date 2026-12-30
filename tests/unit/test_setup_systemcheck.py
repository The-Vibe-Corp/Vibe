"""Systemcheck: stabile Doctor-Schlüssel, Gruppierung, Abhilfe und Distribution.

Die Doctor-Einträge werden gegen vollständig injizierte Abhängigkeiten
erzeugt: keine persönliche Konfiguration, kein Netz, kein Modellaufruf und
kein echter Paketmanager. Die Frontend-Gruppierung wird statisch aus
``bin/web/nova-setup.js`` gelesen (kein Node, kein Browser).

Aufruf: python3 -m unittest tests.unit.test_setup_systemcheck -v
"""

import contextlib
import inspect
import io
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import vibe_agents, vibe_cli, vibe_distro, vibe_guides, vibe_setup  # noqa: E402

SETUP_JS = REPO / "bin" / "web" / "nova-setup.js"

# Erwartete Zuordnung nach stabilen Schlüsseln — nie nach übersetztem Text.
# Doctor checks only general Vibe requirements: no ``java``, no per-agent
# ``agent_<name>`` rows and no per-project ``sandbox_state_<project>`` rows.
# The single agent check is ``vibe_agent`` (the global agent in role ``vibe``).
FIXED_GROUPS = {
    "workspace_writable": "required",
    "python3": "required",
    "git": "required",
    "tmux": "required",
    "curl": "required",
    "flock": "required",
    "cryptography": "required",
    "port": "required",
    "harness_selection": "required",
    "harness": "required",
    "opencode_version": "required",
    "vibe_agent": "required",
    "models_catalog": "required",
    "models_findings": "required",
    "disk_workspace": "optional",
    "disk_home": "optional",
}
# German fragments that must never appear in English doctor text.
GERMAN_DOCTOR_FRAGMENTS = (
    "installiert", "fehlt", "beschreibbar", "harness-auswahl",
    "opencode-version", "agentendatei", "modellkatalog", "datenpartition",
    "benutzerordner", "arbeitsbereich", "freier platz", "ordner fehlt",
    "unter 10 gb", "unter 5 gb", "wurde nicht gefunden",
    "zeitüberschreitung", "nicht erkannt", "schlüsseltresor",
    "tresorschlüssel", "nicht verschlüsselt werden",
)
# English fragments that must never appear in German doctor text.
ENGLISH_DOCTOR_FRAGMENTS = (
    "installed (", "folder writable", "harness selection",
    "model catalog", "free space", "not found", "dashboard port",
    "agent file missing", "missing agent file",
)
SNAKE_KEY = re.compile(r"[a-z][a-z0-9_]*(?:_[a-z0-9]+)*")
ENTRY_FIELDS = frozenset({"key", "group", "label", "params", "ok", "hint", "remediation"})

OS_RELEASE = {
    "debian": 'ID=debian\nID_LIKE="debian"\nPRETTY_NAME="Debian GNU/Linux"\n',
    "ubuntu": 'ID=ubuntu\nID_LIKE=debian\nPRETTY_NAME="Ubuntu"\n',
    "fedora": 'ID=fedora\nID_LIKE="fedora"\nPRETTY_NAME="Fedora Linux"\n',
    "arch": 'ID=arch\nPRETTY_NAME="Arch Linux"\n',
    "suse": 'ID=opensuse-leap\nID_LIKE="suse suse linux enterprise server"\n',
    "unknown": 'ID=plan9\nPRETTY_NAME="Plan 9"\n',
}
PACKAGE_MANAGER = {
    "debian": "apt-get",
    "ubuntu": "apt-get",
    "fedora": "dnf",
    "arch": "pacman",
    "suse": "zypper",
}


class DoctorFixture(unittest.TestCase):
    """Ein deterministischer Doctor-Lauf ohne echte Umgebung."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        fake_paths = types.SimpleNamespace(
            workspace=str(root / "workspace"),
            state=str(root / "state"),
            verify_dir=str(root / "verify"),
            agents_dir=str(root / "agents"),
            container="vibe-test",
            # ``vibe_guides.card()`` loest die Kartenpakete ueber genau dieses
            # Feld auf; ohne Eintrag scheitert der Card-Aufruf unter diesem
            # Fixture-Mock, statt den zu pruefenden Uebergang zu bauen.
            guides_data=str(REPO / "data" / "guides"),
        )
        # The ok path of the ``vibe_agent`` check: a global agent in role
        # ``vibe`` whose markdown file exists under the agents dir. The
        # ``alpha``/``beta`` roles prove other roles are never checked.
        agents_dir = Path(fake_paths.agents_dir)
        agents_dir.mkdir(parents=True, exist_ok=True)
        self.vibe_agent_file = agents_dir / "vibe-agent.md"
        self.vibe_agent_file.write_text("# Vibe agent\n", encoding="utf-8")
        self.profiles = {
            "rollen": {
                "vibe-agent": "vibe",
                "alpha": "dev",
                "beta": "review",
            }
        }
        user_prefix_patcher = mock.patch.object(
            vibe_cli.vibe_harness, "user_npm_prefix", return_value=None
        )
        patchers = (
            mock.patch.object(vibe_cli.vibe_paths, "current", return_value=fake_paths),
            mock.patch.object(
                vibe_cli, "profiles_load", return_value=self.profiles
            ),
            mock.patch.object(
                vibe_agents, "profiles_load", return_value=self.profiles
            ),
            # Hermetic legacy seams: the general doctor must not emit
            # per-project rows from these; keeping them patched ensures a
            # regression would surface as extra keys, not as a crash.
            mock.patch.object(vibe_cli, "projects", return_value=["demo", "second"]),
            mock.patch.object(vibe_cli, "sandbox_status", return_value={"state_bytes": 0}),
            mock.patch.object(
                vibe_cli, "models_info",
                return_value={"models": {"m": {}}, "findings": ["stale catalog"]},
            ),
            mock.patch.object(vibe_cli.vibe_harness, "read_selection", return_value="opencode"),
            mock.patch.object(
                vibe_cli.vibe_harness, "definition",
                return_value={
                    "name": "OpenCode",
                    "binary": "opencode",
                    "npm_package": "@opencode/cli",
                    "hint": "install opencode",
                    "official": "https://example.invalid/docs",
                },
            ),
            mock.patch.object(
                vibe_cli.vibe_harness, "probe",
                return_value={
                    "status": "ready",
                    "version": "1.2.3",
                    "installed": True,
                    "message": "",
                },
            ),
            # Hermetisch: Die Harness-Remediation fragt den globalen
            # npm-Prefix ab, sobald das Binary fehlt. Ohne diese Attrappe
            # würde jeder Doctor-Lauf einen echten npm-Prozess starten;
            # die Prefix-Fälle selbst patchen die Abfrage gezielt enger.
            user_prefix_patcher,
            # Hermetic disk usage: ``doctor_entries()`` reports the real
            # free space in ``params["bytes"]`` (and the ok flag and the
            # GB label derive from it), so successive calls under load
            # can disagree and break full-entry equality. A constant
            # value (as in ``test_ui_language_consistency``) keeps the
            # comparisons deterministic without weakening any assertion.
            mock.patch.object(
                vibe_cli.shutil, "disk_usage",
                lambda _path: types.SimpleNamespace(free=100 * 2**30),
            ),
        )
        for patcher in patchers:
            started = patcher.start()
            self.addCleanup(patcher.stop)
            if patcher is user_prefix_patcher:
                self.detected_user_prefix = started

    def entries(self, lang=None):
        if lang is None:
            return vibe_cli.doctor_entries()
        return vibe_cli.doctor_entries(lang=lang)

    def with_profiles(self, rollen):
        """Patch ``profiles_load`` on both seams (cli and agents module)."""
        profiles = {"rollen": dict(rollen)}
        stack = contextlib.ExitStack()
        stack.enter_context(
            mock.patch.object(vibe_cli, "profiles_load", return_value=profiles)
        )
        stack.enter_context(
            mock.patch.object(vibe_agents, "profiles_load", return_value=profiles)
        )
        return stack


class DoctorEntryTest(DoctorFixture):
    """Form und Abhilfe der Einträge."""

    def test_entries_have_unique_stable_keys(self):
        entries = self.entries()
        keys = [entry["key"] for entry in entries]

        self.assertEqual(len(keys), len(set(keys)), keys)
        for key in keys:
            with self.subTest(key=key):
                self.assertIsInstance(key, str)
                self.assertIsNotNone(SNAKE_KEY.fullmatch(key), key)

    def test_entries_have_the_contract_shape(self):
        entries = self.entries()
        self.assertGreater(len(entries), 0)

        for entry in entries:
            with self.subTest(key=entry.get("key")):
                self.assertIsInstance(entry, dict)
                self.assertTrue(ENTRY_FIELDS <= set(entry), entry)
                self.assertIn(entry["group"], ("required", "optional"))
                self.assertIsInstance(entry["label"], str)
                self.assertTrue(entry["label"].strip())
                self.assertIsInstance(entry["params"], dict)
                self.assertIsInstance(entry["ok"], bool)
                self.assertIsInstance(entry["hint"], str)
                self.assertIsInstance(entry["remediation"], str)

    def test_every_failing_entry_has_a_copyable_remediation(self):
        entries = self.entries()
        failing = [entry for entry in entries if not entry["ok"]]

        # Das injizierte Workspace-Verzeichnis existiert nicht: ohne diesen
        # Fehlschlag wäre die Abhilfe-Prüfung leer und damit wirkungslos.
        self.assertTrue(failing, "Kein fehlgeschlagener Eintrag in der Prüfung")
        for entry in failing:
            with self.subTest(key=entry["key"]):
                self.assertTrue(entry["remediation"].strip(), entry)
                self.assertNotIn("{{", entry["remediation"], entry)
                self.assertNotIn("\n", entry["remediation"], entry)

    def test_grouping_comes_from_stable_keys_not_from_labels(self):
        entries = self.entries()
        by_key = {entry["key"]: entry for entry in entries}

        # Exactly the general checks: no java, no per-agent rows and no
        # per-project sandbox rows may appear.
        self.assertEqual(set(FIXED_GROUPS), set(by_key), sorted(by_key))
        self.assertNotIn("java", by_key)
        for key in by_key:
            with self.subTest(key=key):
                self.assertFalse(
                    key.startswith("agent_"), "per-agent row: " + key)
                self.assertFalse(
                    key.startswith("sandbox_state_"), "per-project row: " + key)
        for key, group in FIXED_GROUPS.items():
            with self.subTest(key=key):
                self.assertEqual(group, by_key[key]["group"])

    def test_vibe_agent_row_is_ok_with_vibe_role_and_existing_file(self):
        """The single agent check passes for the global ``vibe`` agent."""
        entries = self.entries()
        self.assertIn("vibe_agent", {e["key"] for e in entries}, entries)
        entry = next(e for e in entries if e["key"] == "vibe_agent")

        self.assertEqual("required", entry["group"], entry)
        self.assertTrue(entry["ok"], entry)
        self.assertEqual("", entry["remediation"], entry)

    def test_vibe_agent_row_fails_without_a_vibe_role(self):
        """Other roles (dev/review/...) never satisfy or replace the check."""
        with self.with_profiles({"alpha": "dev", "beta": "review"}):
            entries = self.entries()
        by_key = {entry["key"]: entry for entry in entries}

        self.assertNotIn("agent_alpha", by_key)
        self.assertNotIn("agent_beta", by_key)
        entry = by_key["vibe_agent"]
        self.assertFalse(entry["ok"], entry)
        self.assertEqual("required", entry["group"], entry)
        self.assertTrue(entry["remediation"].strip(), entry)

    def test_vibe_agent_row_fails_when_the_agent_file_is_missing(self):
        """A ``vibe`` role whose markdown file is absent fails with remedy."""
        with self.with_profiles({"ghost": "vibe", "alpha": "dev"}):
            entries = self.entries()
        self.assertIn("vibe_agent", {e["key"] for e in entries}, entries)
        entry = next(e for e in entries if e["key"] == "vibe_agent")

        self.assertFalse(entry["ok"], entry)
        self.assertTrue(entry["remediation"].strip(), entry)

    def test_doctor_entries_are_english_by_default_and_german_on_request(self):
        """``doctor_entries(lang=...)`` localizes labels and owned hints.

        English is the default (CLI); German is the UI localization. Tool
        names (git, tmux, ...) legitimately read the same in both.

        The harness probe is mocked hermetically in this fixture, so its
        message text is not asserted per language here; probe localization
        through doctor entries is covered with the real probe in
        ``test_ui_language_consistency``.
        """
        with mock.patch.object(vibe_cli.vibe_github, "AESGCM", None):
            en = {e["key"]: e for e in self.entries(lang="en")}
            de = {e["key"]: e for e in self.entries(lang="de")}
            default = {e["key"]: e for e in self.entries()}

        self.assertEqual(en, default, "default doctor entries must be English")
        self.assertEqual(set(en), set(de))
        for key in en:
            with self.subTest(key=key):
                self.assertEqual(en[key]["group"], de[key]["group"])
                self.assertEqual(en[key]["ok"], de[key]["ok"])

        textual = (
            "workspace_writable", "cryptography", "port",
            "harness_selection", "harness", "opencode_version",
            "vibe_agent", "models_catalog", "models_findings",
            "disk_workspace", "disk_home",
        )
        for key in textual:
            with self.subTest(key=key):
                self.assertNotEqual(
                    en[key]["label"], de[key]["label"], (en[key], de[key]))

        for key, entry in en.items():
            with self.subTest(lang="en", key=key):
                text = entry["label"] + " " + entry["hint"]
                self.assertNotRegex(text, r"[ÄÖÜäöüß]", text)
                for fragment in GERMAN_DOCTOR_FRAGMENTS:
                    self.assertNotIn(fragment, text.lower(), text)
        for key in textual:
            with self.subTest(lang="de", key=key):
                text = de[key]["label"] + " " + de[key]["hint"]
                for fragment in ENGLISH_DOCTOR_FRAGMENTS:
                    self.assertNotIn(fragment, text.lower(), text)

        # Production-owned failing hints differ and stay in their language.
        for key in ("workspace_writable", "cryptography", "models_findings"):
            with self.subTest(hint=key):
                self.assertTrue(en[key]["hint"].strip(), en[key])
                self.assertTrue(de[key]["hint"].strip(), de[key])
                self.assertNotEqual(en[key]["hint"], de[key]["hint"])
        self.assertIn("github", en["cryptography"]["hint"].lower())
        self.assertIn("vault", en["cryptography"]["hint"].lower())
        self.assertIn("github", de["cryptography"]["hint"].lower())
        self.assertRegex(
            de["cryptography"]["hint"].lower(),
            r"tresorschlüssel|schlüsseltresor",
            de["cryptography"]["hint"],
        )

    def test_doctor_checks_are_derived_from_the_entries(self):
        entries = self.entries()
        checks = vibe_cli.doctor_checks()

        self.assertEqual(len(entries), len(checks))
        self.assertEqual(
            [(entry["label"], entry["ok"]) for entry in entries],
            [(label, ok) for label, ok, _hint in checks],
        )

    def test_cryptography_row_tracks_importability_and_shows_remedy(self):
        """Die Pflichtzeile meldet fehlendes cryptography sichtbar mit Abhilfe."""
        with mock.patch.object(vibe_cli.vibe_github, "AESGCM", object()):
            available = next(e for e in self.entries() if e["key"] == "cryptography")
        with mock.patch.object(vibe_cli.vibe_github, "AESGCM", None):
            missing = next(e for e in self.entries() if e["key"] == "cryptography")

        self.assertTrue(available["ok"])
        self.assertFalse(missing["ok"])
        self.assertEqual("required", missing["group"])
        self.assertIn("cryptography", missing["hint"])
        # Ohne sudo lautet der Befehl ``pip install --user cryptography``;
        # geprüft wird deshalb nur die pip-Zuordnung, nicht der Abstand.
        self.assertIn("pip install", missing["remediation"])
        self.assertIn("cryptography", missing["remediation"])

    def test_cryptography_row_names_github_tokens_and_keeps_vault_key_independent(self):
        """cryptography encrypts new GitHub tokens; the vault key does not need it."""
        with mock.patch.object(vibe_cli.vibe_github, "AESGCM", None):
            missing = next(
                e for e in self.entries(lang="de") if e["key"] == "cryptography"
            )

        label = missing["label"]
        hint = missing["hint"]
        self.assertIn("github", label.lower(), label)
        for forbidden in ("schlüsseltresor", "tresorschlüssel", "vault"):
            self.assertNotIn(forbidden, label.lower(), label)

        low = hint.lower()
        self.assertIn("github", low, hint)
        self.assertRegex(low, r"tresorschlüssel|schlüsseltresor", hint)
        self.assertRegex(
            low,
            r"unabhängig|weiter|bleibt|unberührt|funktioniert|nicht betroffen|"
            r"nicht nötig|nicht erforderlich|nicht benötigt|"
            r"benötigt.*nicht|erfordert.*nicht",
            hint,
        )

    def test_cryptography_detail_and_transition_name_the_same_command(self):
        """AC2: Übergangskarte und Doctor-Detailzeile nennen für
        ``cryptography`` denselben Befehl (vor B5 widersprachen sie sich:
        Detailzeile pip, Karte ``sudo dnf install -y cryptography``)."""
        with mock.patch.object(vibe_cli.vibe_github, "AESGCM", None):
            missing = next(e for e in self.entries() if e["key"] == "cryptography")

        transition = vibe_guides.package_commands(
            ["cryptography"], platform="linux-fedora"
        )[0]

        self.assertEqual(missing["remediation"], transition["command"])
        self.assertNotIn("dnf", transition["command"])

    def test_cryptography_remediation_comes_from_the_shared_pip_command(self):
        """Beide Flächen bauen den Befehl über dieselbe Funktion, mit und
        ohne sudo; die Karte übernimmt zusätzlich Label und Remediation
        der Doctor-Prüfung."""
        with mock.patch.object(vibe_cli.vibe_github, "AESGCM", None):
            missing = next(e for e in self.entries() if e["key"] == "cryptography")

        plain = vibe_distro.pip_install_command("cryptography", sudo=True)
        user_local = vibe_distro.pip_install_command("cryptography", sudo=False)
        self.assertIn(missing["remediation"], (plain, user_local))

        transition = vibe_guides.package_commands(
            ["cryptography"],
            platform="linux-fedora",
            doctor_entries=[missing],
            sudo=missing["remediation"] == plain,
        )[0]
        self.assertEqual(missing["remediation"], transition["command"])
        self.assertEqual(missing["label"], transition["label"])

    def test_cryptography_card_and_doctor_detail_match_with_and_without_sudo(self):
        """AC2 am Übergang selbst: die Paketkarte (``card()``) und die
        Doctor-Detailzeile nennen für ``cryptography`` denselben Befehl —
        mit sudo ``pip install``, ohne sudo die nutzerlokale ``--user``-
        Variante. Bisher war die Gleichheit nur direkt über
        ``package_commands()`` geprüft; der Durchstich über die Karte mit
        dem echten Doctor-Eintrag war offen."""
        for sudo, expected in (
            (True, "python3 -m pip install cryptography"),
            (False, "python3 -m pip install --user cryptography"),
        ):
            with self.subTest(sudo=sudo), mock.patch.object(
                vibe_cli.vibe_github, "AESGCM", None
            ), mock.patch.object(
                vibe_distro, "sudo_available", return_value=sudo
            ):
                missing = next(
                    e for e in self.entries(lang="de")
                    if e["key"] == "cryptography"
                )
                self.assertEqual(expected, missing["remediation"])
                for platform in ("linux-fedora", "macos", "windows"):
                    with self.subTest(platform=platform):
                        card = vibe_guides.card(
                            "packages", "de", platform=platform,
                            doctor_entries=[missing],
                        )
                        entry = {
                            command["key"]: command
                            for command in card["action"]["commands"]
                        }["cryptography"]
                        self.assertEqual(
                            missing["remediation"], entry["command"], entry
                        )
                        self.assertEqual(missing["label"], entry["label"], entry)
                        self.assertNotIn("dnf", entry["command"], entry)

    def test_opencode_install_remediation_uses_the_current_npm_package(self):
        """Die Doctor-Abhilfe installiert denselben 2.x-Pfad wie die anderen Flächen."""
        missing = {"status": "missing", "version": "", "installed": False,
                   "message": "opencode not found"}
        with mock.patch.object(vibe_cli.vibe_harness, "probe", return_value=missing):
            entries = self.entries()

        installs = [entry for entry in entries if "npm install" in entry["remediation"]]
        self.assertTrue(installs, entries)
        for entry in installs:
            with self.subTest(key=entry["key"]):
                self.assertFalse(entry["ok"], entry)
                self.assertEqual("npm install -g @opencode/cli", entry["remediation"])

    def harness_entry_without_binary(self, user_prefix):
        """Harness-Zeile ohne Binary im PATH, mit vorgegebener Prefix-Abfrage.

        HOME und PATH zeigen auf leere Temp-Verzeichnisse, damit weder
        ``which`` noch ``~/.local/bin`` ein Binary finden (sonst wäre die
        Zeile ok und ohne Remediation). ``user_npm_prefix`` ist ersetzt,
        sodass kein echter npm-Prozess läuft.
        """
        root = Path(self.tmp.name)
        home = root / "no-binary-home"
        home.mkdir(exist_ok=True)
        empty_path = root / "empty-path"
        empty_path.mkdir(exist_ok=True)
        with mock.patch.dict(
            os.environ, {"HOME": str(home), "PATH": str(empty_path)}
        ), mock.patch.object(
            vibe_cli.vibe_harness, "user_npm_prefix", return_value=user_prefix
        ) as detected:
            entry = next(e for e in self.entries() if e["key"] == "harness")
        return entry, detected

    def test_harness_remediation_uses_user_local_prefix_when_global_unwritable(self):
        """Die globale npm-Installation scheitert ohne Schreibrechte (EACCES).

        Erwartung: Die Harness-Remediation bietet stattdessen den
        nutzerlokalen Befehl ``npm install -g <pkg> --prefix <prefix>``.
        """
        entry, detected = self.harness_entry_without_binary("/home/test/.local")

        self.assertFalse(entry["ok"], entry)
        self.assertEqual(
            "npm install -g @opencode/cli --prefix /home/test/.local",
            entry["remediation"],
        )
        detected.assert_called()

    def entries_without_opencode(self, user_prefix, lang=None):
        """Alle Doctor-Einträge mit fehlendem OpenCode und Prefix-Attrappe."""
        root = Path(self.tmp.name)
        home = root / "missing-home"
        home.mkdir(exist_ok=True)
        empty_path = root / "empty-path"
        empty_path.mkdir(exist_ok=True)
        missing = {
            "status": "missing",
            "version": "",
            "installed": False,
            "message": "opencode not found",
        }
        with mock.patch.dict(
            os.environ, {"HOME": str(home), "PATH": str(empty_path)}
        ), mock.patch.object(
            vibe_cli.vibe_harness, "user_npm_prefix", return_value=user_prefix
        ), mock.patch.object(
            vibe_cli.vibe_harness, "probe", return_value=missing
        ):
            return self.entries(lang=lang)

    def test_missing_opencode_offers_one_prefixed_install_command(self):
        """Ohne Schreibrecht auf den globalen npm-Prefix erscheint genau ein
        nutzerlokaler OpenCode-Installationsbefehl, kein doppelter Eintrag."""
        entries = self.entries_without_opencode("/home/test/.local")
        installs = [
            entry for entry in entries
            if "npm install -g @opencode/cli" in entry["remediation"]
        ]
        self.assertEqual(1, len(installs), entries)
        self.assertEqual(
            "npm install -g @opencode/cli --prefix /home/test/.local",
            installs[0]["remediation"], installs[0],
        )
        self.assertFalse(installs[0]["ok"], installs[0])
        for entry in entries:
            self.assertNotEqual(
                "npm install -g @opencode/cli",
                entry["remediation"].strip(), entry,
            )

        failed_open = [
            entry for entry in entries
            if not entry["ok"] and (
                "opencode" in entry["label"].lower()
                or entry["key"] in ("harness", "opencode_version")
            )
        ]
        self.assertEqual(1, len(failed_open), failed_open)

    def test_missing_opencode_offers_one_global_install_command(self):
        """Ist der globale npm-Prefix beschreibbar, bleibt der globale Befehl
        und erscheint trotzdem nur einmal."""
        entries = self.entries_without_opencode(None)
        installs = [
            entry for entry in entries
            if "npm install -g @opencode/cli" in entry["remediation"]
        ]
        self.assertEqual(1, len(installs), entries)
        self.assertEqual(
            "npm install -g @opencode/cli",
            installs[0]["remediation"], installs[0],
        )
        self.assertNotIn("--prefix", installs[0]["remediation"], installs[0])

        failed_open = [
            entry for entry in entries
            if not entry["ok"] and (
                "opencode" in entry["label"].lower()
                or entry["key"] in ("harness", "opencode_version")
            )
        ]
        self.assertEqual(1, len(failed_open), failed_open)

    def test_missing_opencode_hint_and_label_are_english_by_default(self):
        """Default doctor entries show the missing-opencode diagnostic in
        English (label and probe-derived hint), never in German."""
        entries = self.entries_without_opencode(None, lang="en")
        harness = next(e for e in entries if e["key"] == "harness")

        self.assertFalse(harness["ok"], harness)
        self.assertIn("installed", harness["label"].lower(), harness)
        self.assertIn("not found", harness["hint"].lower(), harness)
        self.assertNotIn("installiert", harness["label"].lower(), harness)
        self.assertNotIn("nicht gefunden", harness["hint"].lower(), harness)

    def test_installed_opencode_version_stays_diagnostic_with_distinct_label(self):
        """Eine installierte Version bleibt eine erfolgreiche Diagnosezeile
        ohne Remediation und ohne doppeltes Label."""
        entries = self.entries()
        by_key = {entry["key"]: entry for entry in entries}
        harness = by_key["harness"]
        version = by_key["opencode_version"]
        self.assertTrue(harness["ok"], harness)
        self.assertTrue(version["ok"], version)
        self.assertEqual("", version["remediation"], version)
        self.assertNotEqual(harness["label"], version["label"])
        self.assertIn("1.2.3", version["label"], version)
        self.assertIn("opencode version", version["label"].lower(), version)
        self.assertIn("installed", harness["label"].lower(), harness)

    def test_harness_remediation_stays_global_when_no_user_prefix_needed(self):
        """Vorbedingung: globaler Prefix beschreibbar oder npm ohne Antwort.

        Erwartung: Die bisherige globale Remediation bleibt unverändert.
        """
        entry, _detected = self.harness_entry_without_binary(None)

        self.assertFalse(entry["ok"], entry)
        self.assertEqual(
            "npm install -g @opencode/cli", entry["remediation"]
        )

    def test_user_local_opencode_is_reported_ok_without_path_entry(self):
        """Nur ``~/.local/bin/opencode`` genügt: PATH muss es nicht enthalten.

        Vorbedingung: ein ausführbares OpenCode nur unter dem temporären
        HOME in ``.local/bin`` und ein PATH ohne dieses Verzeichnis.
        Erwartung: Der ``harness``-Eintrag ist ok, sein ``path`` ist der
        aufgelöste absolute Pfad und die Probe erhält genau diesen Pfad
        als ``binary=`` — ausgeführt wird kein echtes Binary.
        """
        root = Path(self.tmp.name)
        home = root / "doctor-home"
        candidate = home / ".local" / "bin" / "opencode"
        candidate.parent.mkdir(parents=True)
        candidate.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        candidate.chmod(0o755)
        empty_path = root / "empty-path"
        empty_path.mkdir()
        self.assertNotIn(str(candidate.parent), str(empty_path))

        ready = {
            "status": "ready",
            "version": "1.2.3",
            "installed": True,
            "message": "",
        }
        with mock.patch.dict(
            os.environ, {"HOME": str(home), "PATH": str(empty_path)}
        ), mock.patch.object(
            vibe_cli.vibe_harness, "probe", return_value=ready
        ) as probe:
            entries = self.entries()

        by_key = {entry["key"]: entry for entry in entries}
        self.assertTrue(by_key["harness"]["ok"], by_key["harness"])
        self.assertEqual(by_key["harness"]["params"]["path"], str(candidate))
        self.assertTrue(by_key["opencode_version"]["ok"], by_key["opencode_version"])
        probe_binaries = [
            call.kwargs.get("binary")
            for call in probe.call_args_list
        ]
        self.assertIn(str(candidate), probe_binaries)

    def test_doctor_does_not_query_npm_prefix_when_harness_installed(self):
        """Vorbedingung: OpenCode nur unter ``~/.local/bin`` installiert.

        Erwartung: Die Harness-Zeile ist ok und die (fixture-weit
        ersetzte) Prefix-Abfrage wird nicht aufgerufen – ohne fehlendes
        Binary gibt es keine Remediation, für die sie gebraucht würde.
        """
        root = Path(self.tmp.name)
        home = root / "installed-home"
        candidate = home / ".local" / "bin" / "opencode"
        candidate.parent.mkdir(parents=True)
        candidate.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        candidate.chmod(0o755)
        empty_path = root / "empty-path"
        empty_path.mkdir(exist_ok=True)

        with mock.patch.dict(
            os.environ, {"HOME": str(home), "PATH": str(empty_path)}
        ):
            entries = self.entries()

        harness = next(e for e in entries if e["key"] == "harness")
        self.assertTrue(harness["ok"], harness)
        self.detected_user_prefix.assert_not_called()


BARE_KEY = re.compile(r"(?:^|[{,]\s*)([a-z][a-z0-9_]*)\s*:", re.MULTILINE)
QUOTED_KEY = re.compile(r"""["']([a-z][a-z0-9_]*)["']\s*:""")
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")


def _object_bodies(text):
    """Alle balancierten ``{...}``-Rümpfe, ohne Zeichenketten-Inhalte."""
    for index, char in enumerate(text):
        if char != "{":
            continue
        depth = 0
        quote = None
        escaped = False
        for position in range(index, len(text)):
            current = text[position]
            if quote:
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == quote:
                    quote = None
            elif current in "'\"`":
                quote = current
            elif current == "{":
                depth += 1
            elif current == "}":
                depth -= 1
                if depth == 0:
                    yield text[index + 1:position]
                    break


def _doctor_label_maps():
    """DE- und EN-Label-Maps, anhand ihrer stabilen Doctor-Schlüssel gefunden.

    Die Maps sind bewusst nicht über einen Variablennamen gesucht: entscheidend
    ist, dass beide Sprachen dieselben stabilen Schlüssel und dieselben
    Platzhalter abdecken. Da die Gruppierung aus dem Backend-Feld ``group``
    stammt und das Frontend das Label über den Schlüssel auflöst, beweist die
    Übereinstimmung der Maps identische DE/EN-Gruppierung ohne Label-Text-
    vergleich.
    """
    if not SETUP_JS.is_file():
        return []
    text = SETUP_JS.read_text(encoding="utf-8")
    maps = []
    for body in _object_bodies(text):
        keys = set(BARE_KEY.findall(body)) | set(QUOTED_KEY.findall(body))
        found = keys & set(FIXED_GROUPS)
        if not found:
            continue
        placeholders = {key: set() for key in found}
        for line in body.splitlines():
            match = re.match(r"\s*(?:['\"])?([a-z][a-z0-9_]*)(?:['\"])?\s*:", line)
            if match and match.group(1) in found:
                placeholders[match.group(1)].update(PLACEHOLDER.findall(line))
        maps.append((found, placeholders, keys))
    return maps


class FrontendLabelMapTest(unittest.TestCase):
    """DE und EN benutzen dieselben Schlüssel und Platzhalter."""

    def test_de_and_en_label_maps_are_complete_and_identical(self):
        maps = _doctor_label_maps()
        complete = [(keys, placeholders, all_keys)
                    for keys, placeholders, all_keys in maps
                    if set(FIXED_GROUPS) <= keys]

        self.assertGreaterEqual(
            len(complete), 2,
            "Es fehlen DE/EN-Label-Maps für alle stabilen Doctor-Schlüssel; "
            "gefunden: " + repr([sorted(keys) for keys, _, _ in maps]),
        )
        # Both tables cover exactly the final doctor keys: ``vibe_agent``
        # is present, ``java`` (and any other removed key) is not.
        for _keys, _placeholders, all_keys in complete:
            with self.subTest(all_keys=sorted(all_keys)):
                self.assertEqual(set(FIXED_GROUPS), all_keys)
                self.assertIn("vibe_agent", all_keys)
                self.assertNotIn("java", all_keys)
        first_keys, first_placeholders, _all = complete[0]
        for keys, placeholders, _all_keys in complete[1:]:
            self.assertEqual(first_keys, keys)
            for key in sorted(first_keys):
                with self.subTest(key=key):
                    self.assertEqual(
                        first_placeholders[key], placeholders[key],
                        "Unterschiedliche Platzhalter in " + key,
                    )


class FrontendDoctorRemediationHeadingTest(unittest.TestCase):
    """Failed doctor rows distinguish user-local commands from system packages."""

    def test_failed_row_heading_distinguishes_user_local_commands(self):
        text = SETUP_JS.read_text(encoding="utf-8")
        body = _function_body(text, "function nvDoctorRow")
        self.assertTrue(body.strip(), "nvDoctorRow nicht gefunden")
        region = _js_reachable_region(text, body)
        self.assertRegex(
            region, r"--user|--prefix|\bpip\b|\bnpm\b|category",
            "nvDoctorRow klassifiziert den Remediationsbefehl nicht nach "
            "system- und benutzerlokal",
        )
        strings = [
            match.group(2)
            for match in re.finditer(
                r"""(["'])((?:\\.|(?!\1).)*)\1""", region
            )
        ]
        user_headings = [
            value for value in strings
            if re.search(
                r"benutzerlokal|ohne\s+(?:administrator|admin)rechte",
                value, re.IGNORECASE,
            )
        ]
        self.assertTrue(
            user_headings,
            "Keine benutzerlokale Überschrift im Doctor-Zeilen-Renderpfad; "
            "gefunden: " + repr(strings),
        )
        for heading in user_headings:
            with self.subTest(heading=heading):
                self.assertNotIn("Systempaket", heading)
        self.assertRegex(region, r"Systempaket installieren")


# ---------------------------------------------------------------------------
# Frische Auswertung: Nachinstallation nach dem Start des Dashboard-Prozesses
# ---------------------------------------------------------------------------
#
# Ein langlebiger Dashboard-Prozess hält den Importzustand (``AESGCM``) und
# den PATH des Startmoments fest. ``doctor_fresh`` muss die Prüfung deshalb
# in einem kurzlebigen Login-Shell-Subprozess wiederholen: Was danach
# installiert wurde, sieht nur der frische Lauf, nicht der Prozesszustand.


def _doctor_entry(key, ok=True, group="required"):
    """Minimaler Doctor-Eintrag mit den stabilen Vertragsfeldern."""
    return {
        "key": key,
        "group": group,
        "label": key,
        "params": {},
        "ok": bool(ok),
        "hint": "",
        "remediation": "",
    }


def _doctor_fresh_attr():
    """Name und Funktion der Frischprüfung, über ihre Signatur gefunden.

    Der Vertrag nennt die Funktion ``doctor_fresh`` in ``vibe_cli``. Die
    Auflösung über den Namen hält die Fälle lesbar, wenn die Funktion unter
    einem ``doctor``/``fresh``-Namen gebunden ist; fehlt sie ganz, scheitern
    die Fälle mit dieser Stelle als Grund.
    """
    fn = getattr(vibe_cli, "doctor_fresh", None)
    if fn is not None:
        return "doctor_fresh", fn
    for name in sorted(dir(vibe_cli)):
        candidate = getattr(vibe_cli, name)
        if "doctor" in name and "fresh" in name and callable(candidate):
            return name, candidate
    return None, None


def _call_doctor_fresh(environ=None, runner=None, timeout=None, lang=None):
    """Ruft die Frischprüfung mit den in ihrer Signatur vorgesehenen Namen.

    Unterstützt werden die Repo-Konventionen aus ``vibe_harness.probe``
    und ``vibe_opencode.run_command``: Umgebung, Prozessstarter und
    Zeitgrenze sind über benannte Parameter injizierbar.
    """
    _name, fn = _doctor_fresh_attr()
    if fn is None:
        raise AssertionError(
            "vibe_cli.doctor_fresh fehlt: Die frische Doctor-Auswertung "
            "(neuer Vertrag) ist nicht vorhanden"
        )
    params = inspect.signature(fn).parameters
    accepts_kwargs = any(
        param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values()
    )

    def pick(candidates, value):
        if value is None:
            return {}
        for candidate in candidates:
            if candidate in params or accepts_kwargs:
                return {candidate: value}
        return {}

    kwargs = {}
    kwargs.update(pick(("environ", "env", "environment"), environ))
    kwargs.update(pick(("runner", "run", "run_command", "command_runner"), runner))
    kwargs.update(pick(("timeout", "timeout_s", "timeout_seconds"), timeout))
    kwargs.update(pick(("lang", "language"), lang))
    return fn(**kwargs)


class _FakeCompleted(tuple):
    """Prozessattrappe, die als ``(code, output)`` und als Objekt lesbar ist."""

    def __new__(cls, code, output):
        obj = super().__new__(cls, (code, output))
        obj.returncode = code
        obj.stdout = output
        obj.stderr = ""
        obj.args = []
        return obj


class _FakeRunner:
    """Prozessstarter-Attrappe nach dem Muster von ``run_command``.

    Sie verträgt Aufrufe als ``runner(argv, timeout)``,
    ``runner(argv, timeout, environ=...)`` und reine Keyword-Form und
    merkt sich jeden Aufruf.
    """

    def __init__(self, code=0, output="", error=None):
        self._result = _FakeCompleted(code, output)
        self._error = error
        self.calls = []

    def __call__(self, *args, **kwargs):
        argv = list(args[0]) if args else list(kwargs.get("argv") or [])
        timeout = args[1] if len(args) > 1 else kwargs.get("timeout")
        environ = args[2] if len(args) > 2 else None
        if environ is None:
            environ = kwargs.get("environ", kwargs.get("env"))
        self.calls.append({"argv": argv, "timeout": timeout, "environ": environ})
        if self._error is not None:
            raise self._error
        return self._result


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _isolated_doctor_environ(root, home, **overrides):
    """Voll isolierte Umgebung: temporäres HOME/VIBE, kein Runner-Erbe."""
    env = dict(os.environ)
    for key in [name for name in env if name == "HOME" or name.startswith("VIBE_")]:
        env.pop(key, None)
    env.update(
        {
            "HOME": str(home),
            "VIBE": str(root),
            "VIBE_NO_CONTAINER": "1",
            "VIBE_INSTALL": str(root / "_toolchain"),
            "VIBE_RUNTIME": str(root / "_logs"),
            "VIBE_STATE": str(root / "_toolchain"),
            "VIBE_DATA": str(root / "_data"),
            "VIBE_CONFIG_FILE": str(home / ".config" / "vibe" / "config.json"),
            "VIBE_UI_PORT": str(_free_port()),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    env.update(overrides)
    return env


def _write_fake_cryptography(directory):
    """Minimales importierbares ``cryptography``-Paket im Temp-Verzeichnis."""
    directory = Path(directory)
    pkg = directory / "cryptography"
    (pkg / "hazmat" / "primitives" / "ciphers").mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "exceptions.py").write_text(
        "class InvalidTag(Exception):\n    pass\n", encoding="utf-8"
    )
    for init in (
        pkg / "hazmat" / "__init__.py",
        pkg / "hazmat" / "primitives" / "__init__.py",
        pkg / "hazmat" / "primitives" / "ciphers" / "__init__.py",
    ):
        init.write_text("", encoding="utf-8")
    (pkg / "hazmat" / "primitives" / "ciphers" / "aead.py").write_text(
        "class AESGCM:\n    def __init__(self, key):\n        self.key = key\n",
        encoding="utf-8",
    )
    return directory


def _write_fake_opencode(directory):
    """Ausführbare opencode-Attrappe, die nur ``--version`` beantwortet."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "opencode"
    path.write_text(
        "#!/usr/bin/env bash\n"
        "if [ \"$1\" = \"--version\" ]; then\n"
        "  printf 'opencode v2.1.4\\n'\n"
        "  exit 0\n"
        "fi\n"
        "exit 2\n",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _sysbin(root):
    """Ordner nur mit ``bash``: der veraltete PATH des Dashboard-Prozesses."""
    bindir = Path(root) / "sysbin"
    bindir.mkdir(parents=True, exist_ok=True)
    bash = shutil.which("bash")
    if not bash:
        raise unittest.SkipTest("bash für die Login-Shell nicht gefunden")
    link = bindir / "bash"
    if not link.exists():
        os.symlink(os.path.realpath(bash), link)
    return bindir


class FreshDoctorRunnerTest(DoctorFixture):
    """Die frische Auswertung über injizierten Prozessstarter (ohne Subprozess)."""

    def test_fresh_check_returns_the_child_entries(self):
        """Vorbedingung: Elternprozess meldet ``cryptography`` als fehlend.

        Aktion: frische Auswertung mit Attrappe, die beide Zeilen frisch
        liefert. Erwartung: ``fresh`` ist wahr, die Einträge sind exakt die
        des Subprozesses und die Zeitgrenze wird weitergereicht.
        """
        child = [_doctor_entry("cryptography", True), _doctor_entry("git", False)]
        runner = _FakeRunner(0, json.dumps(child))

        result = _call_doctor_fresh(runner=runner, timeout=9)

        self.assertIsInstance(result, dict, repr(result))
        self.assertIs(result.get("fresh"), True, repr(result))
        self.assertEqual(
            [("cryptography", True), ("git", False)],
            [(entry["key"], entry["ok"]) for entry in result["entries"]],
        )
        self.assertEqual([9], [call["timeout"] for call in runner.calls])

    def test_fresh_check_accepts_a_valid_array_between_profile_noise(self):
        """Vorbedingung: Die Login-Shell schreibt Profilhinweise vor und
        nach die eigentliche Doctor-Ausgabe (``_doctor_json``-Zweck).
        Aktion: frische Auswertung mit einer Attrappe, deren Ausgabe aus
        Rauschen, einem vertragsgültigen JSON-Array und weiterem Rauschen
        besteht. Erwartung: ``fresh`` ist wahr und die Einträge sind exakt
        die des Arrays — Rauschen allein macht das Ergebnis nicht zum
        Fallback.
        """
        child = [_doctor_entry("cryptography", True), _doctor_entry("git", True)]
        output = (
            "Profilhinweis: Die Login-Shell meldet sich zu Wort.\n"
            + json.dumps(child)
            + "\nnachlaufendes Rauschen ohne Bedeutung\n"
        )
        runner = _FakeRunner(0, output)

        result = _call_doctor_fresh(runner=runner, timeout=9)

        self.assertIsInstance(result, dict, repr(result))
        self.assertIs(result.get("fresh"), True, repr(result))
        self.assertEqual(
            child,
            result.get("entries"),
            "Das Array zwischen dem Profilrauschen wurde nicht gelesen",
        )

    def test_fresh_check_falls_back_when_the_child_returns_an_empty_array(self):
        """Vorbedingung: Der Subprozess meldet Erfolg mit leerem Array.
        Aktion: frische Auswertung mit Ausgabe ``[]``.
        Erwartung: Ein leeres Array trägt keinen Doctor-Vertrag und gilt
        nicht als frisches Ergebnis; die Prozess-internen Einträge werden
        mit ``fresh`` falsch zurückgegeben (Fallback statt leerer Liste).
        """
        sentinel = [_doctor_entry("cryptography", False)]
        runner = _FakeRunner(0, "[]")

        with mock.patch.object(
            vibe_cli, "doctor_entries", return_value=list(sentinel)
        ):
            result = _call_doctor_fresh(runner=runner, timeout=9)

        self.assertIsInstance(result, dict, repr(result))
        self.assertIs(result.get("fresh"), False, repr(result))
        self.assertEqual(sentinel, result.get("entries"))

    def test_fresh_check_falls_back_when_entries_lack_the_doctor_contract(self):
        """Vorbedingung: Der Subprozess liefert ein nicht-leeres Array,
        dessen Objekte den Doctor-Vertrag nicht tragen.
        Fälle: Objekte ohne Vertragsfelder, fehlendes ``key``/``group``/
        ``ok``, ``ok`` kein bool und eine Gruppe außerhalb
        required/optional. Erwartung: Kein Fall gilt als frisch; jeder
        fällt auf die Prozess-internen Einträge mit ``fresh`` falsch
        zurück, statt fremde Objekte als Doctor-Zeilen zu zeigen.
        """
        sentinel = [_doctor_entry("cryptography", False)]
        cases = {
            "objects_without_contract_fields": [{"name": "git"}, {"foo": True}],
            "missing_ok": [{"key": "git", "group": "required"}],
            "ok_is_not_bool": [
                {"key": "git", "group": "required", "ok": "yes"}
            ],
            "group_outside_required_optional": [
                {"key": "git", "group": "mandatory", "ok": True}
            ],
        }
        for name, output_entries in cases.items():
            with self.subTest(case=name):
                runner = _FakeRunner(0, json.dumps(output_entries))
                with mock.patch.object(
                    vibe_cli, "doctor_entries", return_value=list(sentinel)
                ):
                    result = _call_doctor_fresh(runner=runner, timeout=9)

                self.assertIsInstance(result, dict, repr(result))
                self.assertIs(result.get("fresh"), False, repr(result))
                self.assertEqual(sentinel, result.get("entries"), name)

    def test_fresh_check_command_uses_a_login_shell(self):
        """Vorbedingung: keine. Aktion: frische Auswertung mit Attrappe.

        Erwartung: Der Aufruf geht über eine Login-Shell (``bash -lc``),
        lädt die Nutzerkonfiguration (``.bashrc``) nach und startet die
        Doctor-JSON-Ausgabe; ein übergebener PYTHONPATH zeigt auf ``src``.
        Die Attrappe liefert ein vertragsgültiges Array, kein leeres ``[]``:
        Seit Runde 2 gilt ein leeres Array als unbrauchbar und würde den
        Fallbackpfad statt der frischen Auswertung auslösen.
        """
        runner = _FakeRunner(
            0, json.dumps([_doctor_entry("cryptography", True)])
        )

        _call_doctor_fresh(runner=runner, timeout=9)

        self.assertTrue(runner.calls, "Die Frischprüfung startete keinen Prozess")
        argv = runner.calls[0]["argv"]
        joined = " ".join(argv)
        self.assertIn("bash", os.path.basename(argv[0]), joined)
        self.assertTrue(
            "-lc" in argv or "--login" in argv,
            "Keine Login-Shell: " + joined,
        )
        self.assertIn(".bashrc", joined)
        self.assertIn("vibe.vibe_cli", joined)
        self.assertIn("doctor", joined)
        # The fresh transport may be the CLI ``--json`` surface or a direct
        # ``doctor_entries`` call (needed to localize the child entries);
        # either way a doctor JSON/entries payload must be requested.
        self.assertTrue(
            "--json" in joined or "doctor_entries" in joined, joined)
        environ = runner.calls[0]["environ"]
        if environ is not None:
            self.assertIn(str(SRC), environ.get("PYTHONPATH", ""))

    def test_fresh_check_forwards_the_requested_language_to_the_child(self):
        """``doctor_fresh(lang="de")`` must carry the language into the
        child invocation (argv or environment) so the fresh entries come
        back localized, and must return the child's German entries."""
        _name, fn = _doctor_fresh_attr()
        params = inspect.signature(fn).parameters if fn else {}
        self.assertTrue(
            "lang" in params or "language" in params,
            "doctor_fresh accepts no lang/language parameter: "
            + repr(sorted(params)),
        )
        child = [_doctor_entry("git", False)]
        child[0]["label"] = "git fehlt"
        child[0]["hint"] = "Git nicht gefunden"
        runner = _FakeRunner(0, json.dumps(child))

        result = _call_doctor_fresh(runner=runner, timeout=9, lang="de")

        self.assertIs(result.get("fresh"), True, repr(result))
        self.assertEqual(child, result.get("entries"))
        self.assertTrue(runner.calls, "fresh check started no process")
        call = runner.calls[0]
        argv_text = " ".join(call["argv"])
        lang_values = " ".join(
            str(value)
            for key, value in (call["environ"] or {}).items()
            if "LANG" in str(key).upper() or "DOCTOR" in str(key).upper()
        )
        tokens = [
            t.lower()
            for t in re.split(r"[^A-Za-z0-9]+", argv_text + " " + lang_values)
            if t
        ]
        self.assertTrue(
            "de" in tokens or "lang" in argv_text.lower()
            or "language" in argv_text.lower(),
            "requested language 'de' does not reach the child: "
            + argv_text + " | " + lang_values,
        )

    def test_fresh_check_falls_back_to_the_process_entries(self):
        """Vorbedingung: Der Subprozess schafft die Auswertung nicht.

        Fälle: Zeitüberschreitung (Ausnahme und Code), Startfehler,
        ungültiges JSON, leere Ausgabe bei Fehlercode. Erwartung: kein
        Abbruch, sondern die Prozess-internen Einträge mit ``fresh`` falsch.
        """
        sentinel = [_doctor_entry("cryptography", False)]
        cases = {
            "timeout-exception": _FakeRunner(
                error=subprocess.TimeoutExpired(["bash"], 9)
            ),
            "start-error": _FakeRunner(error=OSError("bash fehlt")),
            "invalid-json": _FakeRunner(0, "das ist kein json"),
            "empty-output": _FakeRunner(1, ""),
            "timeout-code": _FakeRunner(124, "Zeitüberschreitung"),
        }
        for name, runner in cases.items():
            with self.subTest(case=name):
                with mock.patch.object(
                    vibe_cli, "doctor_entries", return_value=list(sentinel)
                ):
                    result = _call_doctor_fresh(runner=runner, timeout=9)

                self.assertIsInstance(result, dict, repr(result))
                self.assertIs(result.get("fresh"), False, repr(result))
                self.assertEqual(
                    [("cryptography", False)],
                    [(e["key"], e["ok"]) for e in result["entries"]],
                    name,
                )


class FreshDoctorSubprocessTest(DoctorFixture):
    """Echte kurzlebige Login-Shell: Nachinstallation nach dem Prozessstart."""

    def test_package_installed_after_process_start_is_seen_fresh(self):
        """Vorbedingung: Dieser Prozess band ``AESGCM`` beim Import auf None
        (der Stand des gestarteten Dashboards), das Paket ist danach per
        PYTHONPATH verfügbar.
        Aktion: Prozess-interne Einträge und frische Auswertung.
        Erwartung: Intern bleibt ``cryptography`` fehlend; der frische Lauf
        meldet es vorhanden, ohne dass dieser Prozess neu startet, und erbt
        die isolierte VIBE-Umgebung (Arbeitsbereich der Kindumgebung).
        """
        case = Path(self.tmp.name) / "freshcase"
        home = case / "home"
        home.mkdir(parents=True)
        fakelib = _write_fake_cryptography(case / "fakelib")
        path = os.pathsep.join([str(_sysbin(case)), "/usr/bin", "/bin"])
        environ = _isolated_doctor_environ(
            case, home, PYTHONPATH=str(fakelib), PATH=path
        )

        with mock.patch.object(vibe_cli.vibe_github, "AESGCM", None):
            parent = next(
                e for e in self.entries() if e["key"] == "cryptography"
            )
        self.assertFalse(parent["ok"], "Vorbedingung: Stale-Bindung fehlt: "
                                       + repr(parent))

        with mock.patch.dict(os.environ, environ):
            result = _call_doctor_fresh(environ=environ, timeout=60)

        self.assertIsInstance(result, dict, repr(result))
        self.assertIs(result.get("fresh"), True, repr(result))
        child = next(e for e in result["entries"] if e["key"] == "cryptography")
        self.assertTrue(child["ok"], repr(child))
        workspace = next(
            e for e in result["entries"] if e["key"] == "workspace_writable"
        )
        self.assertEqual(
            os.path.realpath(str(case)),
            os.path.realpath(str(workspace["params"]["path"])),
            "Die Kindumgebung erbte die VIBE-Konfiguration nicht: "
            + repr(workspace),
        )

    def test_tool_from_login_profile_installed_after_start_is_seen_fresh(self):
        """Vorbedingung: Der laufende Prozess hat einen PATH ohne das
        Werkzeugverzeichnis; das Login-Profil des isolierten HOME stellt
        das danach angelegte Verzeichnis voran.
        Aktion: Prozess-interne Einträge und frische Auswertung.
        Erwartung: Intern bleibt der Harness fehlend; der frische Lauf
        findet das Werkzeug im Profil-Verzeichnis.
        """
        case = Path(self.tmp.name) / "pathcase"
        home = case / "home"
        fakebin = case / "fakebin"
        home.mkdir(parents=True)
        fakebin.mkdir(parents=True)
        _write_fake_opencode(fakebin)
        (home / ".profile").write_text(
            'export PATH="' + str(fakebin) + ':$PATH"\n', encoding="utf-8"
        )
        sysbin = _sysbin(case)
        environ = _isolated_doctor_environ(
            case, home, PATH=str(sysbin), VIBE_HARNESS="opencode"
        )

        with mock.patch.dict(os.environ, {"PATH": str(sysbin), "HOME": str(home)}):
            self.assertIsNone(
                shutil.which("opencode"),
                "Vorbedingung verletzt: opencode im stale-PATH sichtbar",
            )
            parent = next(e for e in self.entries() if e["key"] == "harness")
        self.assertFalse(parent["ok"], "Vorbedingung: stale-PATH sieht das "
                                       "Werkzeug: " + repr(parent))

        with mock.patch.dict(os.environ, environ):
            result = _call_doctor_fresh(environ=environ, timeout=60)

        self.assertIsInstance(result, dict, repr(result))
        self.assertIs(result.get("fresh"), True, repr(result))
        child = next(e for e in result["entries"] if e["key"] == "harness")
        self.assertTrue(child["ok"], repr(child))
        self.assertIn(str(fakebin), str(child["params"].get("path") or ""))

    def test_fresh_entries_follow_the_requested_language(self):
        """Real login-shell fresh runs localize the whole entry set:
        English by default/request, German on ``lang="de"`` — including
        the real probe message of the missing harness. The fresh runs
        carry exactly the final doctor keys in both languages."""
        case = Path(self.tmp.name) / "langcase"
        home = case / "home"
        home.mkdir(parents=True)
        sysbin = _sysbin(case)
        environ = _isolated_doctor_environ(
            case, home, PATH=str(sysbin), VIBE_HARNESS="opencode"
        )

        results = {}
        with mock.patch.dict(os.environ, environ):
            for lang in ("en", "de"):
                results[lang] = _call_doctor_fresh(
                    environ=environ, timeout=60, lang=lang)

        for lang, result in results.items():
            with self.subTest(lang=lang):
                self.assertIs(result.get("fresh"), True, repr(result))
                keys = {e["key"] for e in result["entries"]}
                self.assertEqual(set(FIXED_GROUPS), keys, sorted(keys))

        en = {e["key"]: e for e in results["en"]["entries"]}
        de = {e["key"]: e for e in results["de"]["entries"]}
        self.assertIn("not found", en["harness"]["hint"].lower(), en["harness"])
        self.assertIn(
            "nicht gefunden", de["harness"]["hint"].lower(), de["harness"])
        self.assertNotIn("not found", de["harness"]["hint"].lower())
        self.assertIn(
            "writable", en["workspace_writable"]["label"].lower())
        self.assertRegex(
            de["workspace_writable"]["label"].lower(), r"beschreibbar")
        for key in ("harness", "workspace_writable", "vibe_agent"):
            with self.subTest(key=key):
                self.assertNotEqual(en[key]["label"], de[key]["label"])


class SystemcheckStepTest(unittest.TestCase):
    """Der Schrittzähler folgt dem frischen Ergebnis ohne Dashboard-Neustart."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        home = root / "home"
        home.mkdir()
        self.paths = vibe_cli.vibe_paths.resolve(
            environ=_isolated_doctor_environ(root, home)
        )

    @staticmethod
    def _open(_paths):
        return {
            "state": "open",
            "code": "open",
            "params": {},
            "message": "",
            "hint": "",
        }

    @staticmethod
    def _step(result, step_id):
        for step in result["steps"]:
            if step["id"] == step_id:
                return step
        raise AssertionError("Schritt fehlt: " + step_id)

    def state_with_fresh(self, fresh_result):
        """Setup-Stand mit allen Fremdschritten offen, Systemcheck echt."""
        probes = {
            step: self._open
            for step in ("opencode", "vibe_agent", "security", "workspace",
                         "project")
        }
        name, _fn = _doctor_fresh_attr()
        if name is None:
            self.fail("vibe_cli.doctor_fresh fehlt für den Systemcheck-Schritt")
        targets = [(vibe_cli, name)]
        if hasattr(vibe_setup, name):
            targets.append((vibe_setup, name))
        with contextlib.ExitStack() as stack:
            for module, attr in targets:
                stack.enter_context(
                    mock.patch.object(module, attr, return_value=fresh_result)
                )
            return vibe_setup.state(paths=self.paths, probes=probes)

    def test_step_counter_increments_immediately_when_fresh_check_passes(self):
        """Vorbedingung: frisch fehlt ``cryptography``, dann erfüllt die
        frische Auswertung alle Pflichtprüfungen.
        Aktion: Setup-Stand je frischem Ergebnis (kein Neustart).
        Erwartung: Der Systemcheck wechselt von ``systemcheck_missing`` auf
        ``systemcheck_ok``/done und der Zähler steigt sofort um genau eins.
        """
        missing = self.state_with_fresh(
            {"entries": [_doctor_entry("cryptography", False)], "fresh": True}
        )
        passing = self.state_with_fresh(
            {"entries": [_doctor_entry("cryptography", True)], "fresh": True}
        )

        self.assertEqual("error", self._step(missing, "systemcheck")["state"])
        self.assertEqual(
            "systemcheck_missing", self._step(missing, "systemcheck")["code"]
        )
        passing_step = self._step(passing, "systemcheck")
        self.assertEqual("done", passing_step["state"], passing_step)
        self.assertEqual("systemcheck_ok", passing_step["code"], passing_step)
        self.assertEqual(missing["total"], passing["total"])
        self.assertEqual(missing["done"] + 1, passing["done"])

    def test_missing_step_demands_a_dashboard_restart_when_not_fresh(self):
        """Vorbedingung: Frische Auswertung unmöglich (Fallback), eine
        Pflichtprüfung fehlt auch intern.
        Aktion: Setup-Stand. Erwartung: Code ``systemcheck_restart`` im
        Fehlerzustand und eine Meldung, die den Dashboard-Neustart mit
        ``vibe ui stop`` und ``vibe ui start`` ausdrücklich verlangt.
        """
        result = self.state_with_fresh(
            {"entries": [_doctor_entry("cryptography", False)], "fresh": False}
        )

        step = self._step(result, "systemcheck")
        self.assertEqual("error", step["state"], step)
        self.assertEqual("systemcheck_restart", step["code"], step)
        text = step["message"] + " " + step["hint"]
        self.assertIn("vibe ui stop", text, text)
        self.assertIn("vibe ui start", text, text)

    def test_passing_process_entries_stay_done_without_fresh_check(self):
        """Vorbedingung: Fallback ohne frische Auswertung, aber die
        Prozess-internen Einträge erfüllen bereits alle Pflichtprüfungen.
        Erwartung: Der Schritt bleibt erledigt; ein Neustart wird nicht
        verlangt, wenn er nichts verbessern kann.
        """
        result = self.state_with_fresh(
            {"entries": [_doctor_entry("cryptography", True)], "fresh": False}
        )

        step = self._step(result, "systemcheck")
        self.assertEqual("done", step["state"], step)
        self.assertEqual("systemcheck_ok", step["code"], step)


class DoctorApiResponseTest(DoctorFixture):
    """``GET /api/doctor``: Form und Parität zu ``doctor_entries()``."""

    def doctor_payload(self, fresh_result):
        """Ruft den Handler direkt und fängt seine ``_send``-Antwort ab."""
        from vibe import vibe_web  # noqa: PLC0415 - Import erst im Fall

        handler = vibe_web.H.__new__(vibe_web.H)
        captured = {}

        def fake_send(code, body, *_args, **_kwargs):
            captured["code"] = code
            captured["body"] = body

        handler._send = fake_send
        name, _fn = _doctor_fresh_attr()
        if name is None:
            self.fail("vibe_cli.doctor_fresh fehlt für /api/doctor")
        targets = [(vibe_cli, name)]
        if hasattr(vibe_web, name):
            targets.append((vibe_web, name))
        with contextlib.ExitStack() as stack:
            for module, attr in targets:
                if callable(fresh_result):
                    patcher = mock.patch.object(
                        module, attr, side_effect=fresh_result
                    )
                else:
                    patcher = mock.patch.object(
                        module, attr, return_value=fresh_result
                    )
                stack.enter_context(patcher)
            handler._get_doctor({})
        return captured

    def test_doctor_api_matches_doctor_entries_at_the_same_state(self):
        """Vorbedingung: deterministische Doctor-Einträge (Fixture).
        Aktion: Handler mit exakt diesen Einträgen als frischem Ergebnis.
        Erwartung: 200 mit denselben Schlüsseln und ok-Werten wie
        ``doctor_entries()``, ``fresh`` wahr, kein Neustart nötig.
        """
        entries = self.entries()
        captured = self.doctor_payload({"entries": entries, "fresh": True})

        self.assertEqual(200, captured.get("code"))
        body = captured.get("body")
        self.assertIsInstance(body, dict, repr(body))
        self.assertEqual(
            [(e["key"], e["ok"]) for e in entries],
            [(e["key"], e["ok"]) for e in body["entries"]],
        )
        self.assertIs(body.get("fresh"), True, repr(body))
        self.assertIs(body.get("restart_required"), False, repr(body))

    def test_doctor_api_reports_restart_when_the_check_is_not_fresh(self):
        """Vorbedingung: Fallback-Ergebnis ohne frische Auswertung und
        mit mindestens einem fehlenden Pflichteintrag
        (``group == "required"``, ``ok`` falsch) — nur diese Verbindung
        macht seit Runde 2 einen Neustart nötig; „nicht frisch“ allein
        genügt nicht mehr (siehe der folgende Gegenfall).
        Erwartung: ``restart_required`` ist wahr und ``fresh`` falsch,
        die Einträge bleiben die internen.
        """
        entries = [_doctor_entry("cryptography", False, group="required")]
        captured = self.doctor_payload({"entries": entries, "fresh": False})

        self.assertEqual(200, captured.get("code"))
        body = captured.get("body")
        self.assertIsInstance(body, dict, repr(body))
        self.assertEqual(entries, body.get("entries"))
        self.assertIs(body.get("fresh"), False, repr(body))
        self.assertIs(body.get("restart_required"), True, repr(body))

    def test_doctor_api_no_restart_when_not_fresh_but_required_entries_pass(self):
        """Vorbedingung: Fallback-Ergebnis ohne frische Auswertung, aber
        kein Pflichteintrag fehlt.
        Fälle: alle Pflichtzeilen ``ok``; sowie nur eine optionale Zeile
        fehlgeschlagen (die darf keinen Neustart auslösen).
        Erwartung: ``fresh`` bleibt falsch (unveränderter Vertrag), aber
        ``restart_required`` ist falsch — kein Neustart-Banner neben
        „Alles bereit“, wenn ein Neustart nichts verbessern könnte.
        """
        cases = {
            "all_required_ok": [
                _doctor_entry("cryptography", True, group="required"),
                _doctor_entry("git", True, group="required"),
            ],
            "only_optional_failing": [
                _doctor_entry("cryptography", True, group="required"),
                _doctor_entry("disk_home", False, group="optional"),
            ],
        }
        for name, entries in cases.items():
            with self.subTest(case=name):
                captured = self.doctor_payload(
                    {"entries": entries, "fresh": False}
                )

                self.assertEqual(200, captured.get("code"), name)
                body = captured.get("body")
                self.assertIsInstance(body, dict, repr(body))
                self.assertEqual(entries, body.get("entries"), name)
                self.assertIs(body.get("fresh"), False, repr(body))
                self.assertIs(
                    body.get("restart_required"), False, repr(body)
                )

    def test_doctor_api_forwards_the_active_ui_language(self):
        """``/api/doctor`` returns entries in the active UI language.

        The fake ``doctor_fresh`` implements the ``doctor_fresh(lang=...)``
        contract (localized sentinel per requested language) and records
        the language the handler forwards. All established UI language
        channels are set: ``ui.json`` in the fixture state dir,
        ``VIBE_UI_LANGUAGE`` and ``vibe_web.UI_DATA``.
        """
        from vibe import vibe_web  # noqa: PLC0415 - Import erst im Fall

        seen = {}

        def fake_fresh(*args, **kwargs):
            lang = kwargs.get("lang") or kwargs.get("language") or "en"
            seen["lang"] = lang
            entry = _doctor_entry("git", True)
            entry["label"] = "git fehlt" if lang == "de" else "git missing"
            entry["hint"] = (
                "Git nicht gefunden" if lang == "de" else "git not found"
            )
            return {"entries": [entry], "fresh": True}

        state_dir = Path(self.tmp.name) / "state"
        for lang, expected_label in (("de", "git fehlt"), ("en", "git missing")):
            with self.subTest(lang=lang):
                seen.clear()
                state_dir.mkdir(parents=True, exist_ok=True)
                (state_dir / "ui.json").write_text(
                    json.dumps({"language": lang}), encoding="utf-8")
                with mock.patch.dict(
                    vibe_web.UI_DATA, {"language": lang}
                ), mock.patch.dict(
                    os.environ, {"VIBE_UI_LANGUAGE": lang}
                ):
                    captured = self.doctor_payload(fake_fresh)

                self.assertEqual(lang, seen.get("lang"), seen)
                self.assertEqual(200, captured.get("code"))
                body = captured.get("body") or {}
                entries = body.get("entries") or []
                self.assertEqual(1, len(entries), body)
                self.assertEqual(expected_label, entries[0]["label"], body)


class DoctorJsonCliTest(unittest.TestCase):
    """``vibe doctor --json`` als maschinenlesbare Paritätsfläche."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        home = root / "home"
        home.mkdir()
        self.environ = _isolated_doctor_environ(root, home)

    def test_doctor_json_flag_outputs_the_entries_as_a_json_array(self):
        """Vorbedingung: isolierte Umgebung (HOME/VIBE ohne Runner-Erbe).
        Aktion: ``vibe doctor --json`` über den echten Launcher.
        Erwartung: Exit 0, das ist ein JSON-Array der Doctor-Einträge mit
        ``cryptography``-Zeile und booleschen ``ok``-Werten — derselbe
        Stand wie die frische Auswertung der Oberfläche.
        """
        proc = subprocess.run(
            [sys.executable, str(REPO / "bin" / "vibe"), "doctor", "--json"],
            capture_output=True,
            text=True,
            timeout=90,
            cwd=str(REPO),
            env=self.environ,
            check=False,
        )

        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        parsed = json.loads(proc.stdout)
        self.assertIsInstance(parsed, list, proc.stdout[:500])
        self.assertGreater(len(parsed), 0, proc.stdout[:500])
        keys = [entry["key"] for entry in parsed]
        self.assertIn("cryptography", keys)
        for entry in parsed:
            with self.subTest(key=entry.get("key")):
                self.assertIsInstance(entry, dict, repr(entry))
                self.assertIsInstance(entry.get("ok"), bool, repr(entry))

    def test_doctor_cli_stays_english_when_the_ui_language_is_german(self):
        """Precondition: the isolated state configures German as the UI
        language (``ui.json`` plus ``VIBE_UI_LANGUAGE``/``VIBE_LANGUAGE``).
        Action: run ``vibe doctor --json`` and ``vibe doctor`` through the
        real launcher. Expected: the CLI is English regardless — exactly
        the final general keys in JSON (no java/agent/sandbox rows),
        English labels/hints, the ``Environment`` heading and the
        ``OK``/``FAIL``/``HINT`` status words in text mode.
        Failure: the configured UI language leaks into the CLI.
        """
        environ = dict(self.environ)
        environ.update(
            {"VIBE_UI_LANGUAGE": "de", "VIBE_LANGUAGE": "de"})
        state_dir = Path(environ["VIBE_STATE"])
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / "ui.json").write_text(
            json.dumps({"language": "de"}), encoding="utf-8")

        def run_doctor(*arguments):
            return subprocess.run(
                [sys.executable, str(REPO / "bin" / "vibe"), "doctor",
                 *arguments],
                capture_output=True,
                text=True,
                timeout=90,
                cwd=str(REPO),
                env=environ,
                check=False,
            )

        proc = run_doctor("--json")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        parsed = json.loads(proc.stdout)
        keys = {entry["key"] for entry in parsed}
        self.assertEqual(set(FIXED_GROUPS), keys, sorted(keys))
        for entry in parsed:
            with self.subTest(key=entry.get("key")):
                text = entry["label"] + " " + entry["hint"]
                self.assertNotRegex(text, r"[ÄÖÜäöüß]", text)
                for fragment in GERMAN_DOCTOR_FRAGMENTS:
                    self.assertNotIn(fragment, text.lower(), text)
        vibe_agent = next(e for e in parsed if e["key"] == "vibe_agent")
        self.assertFalse(
            vibe_agent["ok"], vibe_agent,
        )
        self.assertTrue(vibe_agent["remediation"].strip(), vibe_agent)

        text_proc = run_doctor()
        self.assertEqual(
            0, text_proc.returncode, text_proc.stdout + text_proc.stderr)
        output = text_proc.stdout
        self.assertIn("Environment", output)
        self.assertNotIn("Umgebung", output)
        # Fully English CLI: the release line's origin word (here the
        # source checkout) must not leak German either.
        self.assertNotIn("Quelle", output)
        self.assertNotIn("unbekannt", output)
        self.assertNotRegex(output, r"\bFEHL\b")
        self.assertNotRegex(output, r"\bHINW\b")
        self.assertRegex(output, r"\b(OK|FAIL|HINT)\b", output)


class DoctorCliOutputTest(unittest.TestCase):
    """``vibe doctor``: optionale Fehlschläge sind Hinweise, keine Fehler."""

    @staticmethod
    def _output(entries):
        out = io.StringIO()
        with mock.patch.object(
            vibe_cli, "doctor_entries", return_value=list(entries)
        ), mock.patch.object(
            vibe_cli.vibe_paths, "current",
            return_value=types.SimpleNamespace(),
        ), mock.patch.object(
            vibe_cli.vibe_paths, "release_info",
            return_value={"origin": "installation",
                          "version": "test", "commit": ""},
        ), contextlib.redirect_stdout(out):
            vibe_cli.cmd_doctor()
        return out.getvalue()

    def test_failing_optional_check_prints_hint_and_failing_required_prints_error(self):
        """Precondition: ``git`` (required) and ``disk_home`` (optional)
        fail, ``python3`` passes.
        Action: run ``cmd_doctor`` with exactly these entries.
        Expected: the CLI is English throughout — the ``Environment``
        heading, the optional line starts with ``HINT`` and contains no
        ``FAIL``, the required line starts with ``FAIL`` and contains no
        ``HINT``, the passing line stays ``OK``.
        """
        git = _doctor_entry("git", False, group="required")
        git["hint"] = "git not found"
        disk_home = _doctor_entry("disk_home", False, group="optional")
        disk_home["hint"] = "less than 5 GB free"
        python3 = _doctor_entry("python3", True, group="required")

        output = self._output([python3, git, disk_home])

        self.assertIn("Environment", output)
        self.assertNotIn("Umgebung", output)

        def line_for(word):
            return next(
                line for line in output.splitlines()
                if re.search(r"\b" + word + r"\b", line)
            )

        disk_line = line_for("disk_home")
        self.assertRegex(disk_line, r"^\s*HINT\b", disk_line)
        self.assertNotIn("FAIL", disk_line, disk_line)
        git_line = line_for("git")
        self.assertRegex(git_line, r"^\s*FAIL\b", git_line)
        self.assertNotIn("HINT", git_line, git_line)
        self.assertRegex(line_for("python3"), r"^\s*OK\b", output)

    def test_doctor_usage_is_english(self):
        """An invalid ``vibe doctor`` call prints the English usage line."""
        with self.assertRaises(SystemExit) as raised:
            vibe_cli.cmd_doctor("bogus")

        message = str(raised.exception.code)
        self.assertIn("Usage: vibe doctor [--json]", message)
        self.assertNotIn("Aufruf", message)


def _balanced_block(text, brace):
    """Body of the balanced ``{...}`` starting at ``brace`` (without braces)."""
    depth = 0
    quote = None
    escaped = False
    for position in range(brace, len(text)):
        char = text[position]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "'\"`":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[brace + 1:position]
    return ""


def _js_reachable_region(text, entry_body):
    """``entry_body`` plus bodies of functions/tables it references directly."""
    fn_positions = {
        match.group(1): match.start()
        for match in re.finditer(
            r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\(", text
        )
    }
    var_positions = {
        match.group(1): match.start()
        for match in re.finditer(
            r"\bvar\s+([A-Za-z_$][\w$]*)\s*=\s*\{", text
        )
    }
    parts = [entry_body]
    seen = set()
    for identifier in sorted(
        set(re.findall(r"\b([A-Za-z_$][\w$]*)\b", entry_body))
    ):
        if identifier in seen:
            continue
        seen.add(identifier)
        start = fn_positions.get(identifier, var_positions.get(identifier))
        if start is None:
            continue
        brace = text.find("{", start)
        if brace < 0:
            continue
        body = _balanced_block(text, brace)
        if body:
            parts.append(body)
    return "\n".join(parts)


def _function_body(text, marker):
    """Balancierter Rumpf der Funktion ab ``marker`` (ohne Klammerpaare)."""
    start = text.find(marker)
    if start < 0:
        return ""
    brace = text.find("{", start)
    if brace < 0:
        return ""
    depth = 0
    quote = None
    escaped = False
    for position in range(brace, len(text)):
        char = text[position]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "'\"`":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[brace + 1 : position]
    return ""


class RecheckReloadsSetupTest(unittest.TestCase):
    """„Erneut prüfen“ lädt auch den Einrichtungsstand für den Zähler neu."""

    def test_recheck_reloads_the_setup_state(self):
        """Vorbedingung: ``nova-setup.js`` mit Systemcheck-Panel.
        Aktion: ``loadSystemcheck`` und den Klick des Re-Check-Knopfes
        statisch lesen (Muster von ``FrontendLabelMapTest``).
        Erwartung: Neben ``/api/doctor`` wird auch der Einrichtungszustand
        neu geladen (``syncOnce`` oder ``/api/setup``), damit der
        Schrittzähler sofort und nicht erst nach einem Neustart steigt.
        """
        text = SETUP_JS.read_text(encoding="utf-8")
        body = _function_body(text, "async function loadSystemcheck")
        self.assertIn(
            "/api/doctor", body,
            "loadSystemcheck-Körper nicht gefunden; Extraktionsanker prüfen",
        )
        markers = ("syncOnce", "/api/setup")
        in_load = any(marker in body for marker in markers)

        anchor = text.find("data-nv-doctor-recheck")
        self.assertGreaterEqual(anchor, 0, "Re-Check-Knopf fehlt im Frontend")
        click_region = text[max(0, anchor - 100) : anchor + 800]
        in_click = any(marker in click_region for marker in markers)

        self.assertTrue(
            in_load or in_click,
            "Weder loadSystemcheck() noch der Re-Check-Klick lädt den "
            "Einrichtungszustand (/api/setup) neu; der Schrittzähler "
            "bliebe bis zum Neustart veraltet",
        )


class DistroFixture(unittest.TestCase):
    """Simulierte os-release-Dateien statt echter Paketmanager."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def module(self):
        try:
            from vibe import vibe_distro  # noqa: PLC0415
        except ImportError as error:
            self.fail("vibe_distro fehlt (fehlende API): " + str(error))
        return vibe_distro

    def os_release(self, name):
        target = self.root / (name + ".os-release")
        target.write_text(OS_RELEASE[name], encoding="utf-8")
        return target


class DistroDetectionTest(DistroFixture):
    """Erkennung und installing commands rein aus injizierten Dateien."""

    def test_detect_maps_every_supported_distribution(self):
        distro = self.module()
        for name in ("debian", "ubuntu", "fedora", "arch", "suse"):
            with self.subTest(name=name):
                detected = str(distro.detect(path=self.os_release(name))).lower()
                self.assertEqual(name, detected)

    def test_unknown_distribution_is_reported_as_unknown(self):
        distro = self.module()

        self.assertEqual("unknown", str(distro.detect(path=self.os_release("unknown"))).lower())

    def test_install_command_uses_the_distribution_package_manager(self):
        distro = self.module()
        for name, manager in PACKAGE_MANAGER.items():
            with self.subTest(name=name):
                command = distro.install_command(
                    ["tmux", "curl"], path=self.os_release(name)
                )
                self.assertIsInstance(command, str)
                self.assertIn(manager, command)
                for package in ("tmux", "curl"):
                    self.assertIn(package, command)

    def test_install_command_is_a_single_copyable_line(self):
        distro = self.module()
        command = distro.install_command(["tmux"], path=self.os_release("debian"))

        self.assertEqual(command, command.strip())
        self.assertNotIn("\n", command)
        self.assertNotIn("{{", command)


class DistroPipAndSudoTest(DistroFixture):
    """B5: ``pip_install_command`` und ``sudo_available`` aus ``vibe_distro``.

    Beide Funktionen führen nichts aus; die Umgebung wird über die
    injizierbaren Parameter von ``sudo_available`` ersetzt, damit kein
    echter sudo/root-Zustand des Testrechners die Fälle kippt.
    """

    def _sudo_available(self, distro, system="Linux", has_sudo=True, euid=1000):
        def which(command):
            return "/usr/bin/sudo" if (has_sudo and command == "sudo") else None

        return distro.sudo_available(system=system, which=which, euid=euid)

    def test_pip_install_command_with_sudo_has_no_user_flag(self):
        distro = self.module()
        self.assertEqual(
            "python3 -m pip install cryptography",
            distro.pip_install_command("cryptography", sudo=True),
        )

    def test_pip_install_command_without_sudo_uses_the_user_flag(self):
        distro = self.module()
        self.assertEqual(
            "python3 -m pip install --user cryptography",
            distro.pip_install_command("cryptography", sudo=False),
        )
        self.assertEqual(
            "python3 -m pip install --user requests",
            distro.pip_install_command("requests", sudo=False),
        )

    def test_sudo_available_on_linux_needs_root_or_a_sudo_binary(self):
        distro = self.module()
        cases = (
            # (has_sudo, euid, erwartet)
            (False, 1000, False),  # weder sudo-Binary noch root
            (True, 1000, True),  # sudo-Binary vorhanden
            (False, 0, True),  # root braucht kein sudo
            (True, 0, True),
        )
        for has_sudo, euid, expected in cases:
            with self.subTest(has_sudo=has_sudo, euid=euid):
                self.assertIs(
                    expected,
                    self._sudo_available(
                        distro, system="Linux", has_sudo=has_sudo, euid=euid
                    ),
                )

    def test_sudo_available_outside_linux_is_true(self):
        """Windows/macOS kennen kein sudo-Konzept der Linux-Karte; die
        Funktion meldet dort immer verfügbar."""
        distro = self.module()
        for system in ("Windows", "Darwin"):
            with self.subTest(system=system):
                self.assertIs(
                    True,
                    self._sudo_available(
                        distro, system=system, has_sudo=False, euid=1000
                    ),
                )


if __name__ == "__main__":
    unittest.main()
