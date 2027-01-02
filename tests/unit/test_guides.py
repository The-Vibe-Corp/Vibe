"""Unit tests for the guided transition cards (GH-297).

Run: python3 -m unittest tests.unit.test_guides -v

The cases use only the standard library, isolated temporary paths and injected
platform inputs. They never touch the running installation, the network, the
clipboard or a model. The contract lives in ``GH-297-contract.md``; the public
names under test are ``vibe_guides``, ``vibe_distro.is_immutable``,
``vibe_setup.set_card`` and ``vibe_paths.guides_data``.
"""

import datetime
import importlib.util
import json
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlparse
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
DATA = REPO / "data" / "guides"
WEB = REPO / "bin" / "web"
SETUP_JS = WEB / "nova-setup.js"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import vibe_distro, vibe_guides, vibe_paths, vibe_setup  # noqa: E402

GUIDES = ("dashboard", "provider", "packages")
LANGS = ("de", "en")
ALLOWED_DOMAINS = (
    "opencode.ai", "docs.opencode.ai", "git-scm.com", "www.python.org", "nodejs.org",
)

REQUIRED_KEYS = {
    "schema", "id", "lang", "stand", "title", "why", "duration", "steps",
    "action", "success", "return", "troubleshooting", "skip", "disclaimer",
    "english_only_hint", "links",
}
DASHBOARD_PLATFORMS = {"linux", "windows", "macos"}
PACKAGES_PLATFORMS = {
    "linux-debian", "linux-fedora", "linux-arch", "linux-suse",
    "linux-immutable", "macos", "windows",
}


def _load_secret_patterns():
    """Reuse the repository secret scanner patterns for the data packages."""
    spec = importlib.util.spec_from_file_location(
        "vibe_guides_no_secrets", REPO / "scripts" / "check-no-secrets.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.PATTERNS


SECRET_PATTERNS = _load_secret_patterns()


def _paths(root, source=None):
    """Resolve isolated Paths without touching os.environ or the current() cache."""
    home = root / "home"
    environ = {
        "HOME": str(home),
        "VIBE": str(root),
        "VIBE_INSTALL": str(root / "_toolchain"),
        "VIBE_RUNTIME": str(root / "_logs"),
        "VIBE_STATE": str(root / "_toolchain"),
        "VIBE_DATA": str(root / "_data"),
        "VIBE_CONFIG_FILE": str(home / ".config" / "vibe" / "config.json"),
    }
    return vibe_paths.resolve(
        environ=environ, source=str(source) if source is not None else None
    )


def _raw(guide_id, lang):
    return json.loads((DATA / f"{guide_id}.{lang}.json").read_text(encoding="utf-8"))


def _error_code(error):
    code = getattr(error, "code", None)
    if code is None and error.args:
        code = error.args[0]
    return code


def _is_iso_timestamp(value):
    if not isinstance(value, str) or not value:
        return False
    try:
        datetime.datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


class PathsFixture(unittest.TestCase):
    """Temporary toolchain/source roots for path- and persistence-dependent tests."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.root / "home").mkdir()
        self.paths = _paths(self.root, source=self.source)

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def progress_file(self):
        return Path(vibe_setup.progress_path(self.paths))

    def stored(self):
        return json.loads(self.progress_file().read_text(encoding="utf-8"))


class GuideDataTest(unittest.TestCase):
    """All six packages exist, validate, and are identical across DE and EN."""

    def test_catalog_lists_every_guide_in_both_languages(self):
        catalog = vibe_guides.catalog()
        by_id = {entry["id"]: set(entry["langs"]) for entry in catalog}

        self.assertEqual(set(GUIDES), set(by_id))
        for guide_id in GUIDES:
            self.assertTrue(set(LANGS) <= by_id[guide_id], (guide_id, by_id[guide_id]))

    def test_every_file_loads_validates_and_has_the_required_shape(self):
        for guide_id in GUIDES:
            for lang in LANGS:
                with self.subTest(guide=guide_id, lang=lang):
                    data = vibe_guides.load(guide_id, lang)
                    self.assertEqual([], vibe_guides.validate(data), data)
                    self.assertEqual(guide_id, data["id"])
                    self.assertEqual(lang, data["lang"])
                    self.assertEqual(1, data["schema"])
                    self.assertTrue(REQUIRED_KEYS <= set(data), sorted(set(data)))
                    self.assertRegex(data["stand"], r"^\d{4}-\d{2}-\d{2}$")
                    if lang == "de":
                        self.assertEqual(
                            "Die Anbieterseite kann sich ändern.", data["disclaimer"]
                        )
                    else:
                        self.assertTrue(data["disclaimer"].strip())
                        self.assertNotEqual(
                            "Die Anbieterseite kann sich ändern.", data["disclaimer"]
                        )
                    self.assertIsInstance(data["duration"], str)
                    self.assertTrue(data["duration"].strip())
                    self.assertTrue(data["title"].strip())
                    self.assertTrue(data["why"].strip())
                    self.assertTrue(data["success"].strip())
                    self.assertTrue(data["english_only_hint"].strip())

                    self.assertTrue(data["steps"])
                    for step in data["steps"]:
                        self.assertIn("title", step)
                        self.assertIn("text", step)
                        self.assertTrue(step["title"].strip(), step)
                        self.assertTrue(step["text"].strip(), step)
                    self.assertTrue(data["troubleshooting"])
                    for item in data["troubleshooting"]:
                        self.assertIn("title", item)
                        self.assertIn("text", item)
                    self.assertIn("kind", data["action"])
                    self.assertIn("label", data["action"])
                    if data["action"]["kind"] == "link":
                        self.assertIn("url", data["action"])
                    self.assertIn("label", data["return"])
                    self.assertIn("label", data["skip"])
                    self.assertIn("text", data["skip"])
                    self.assertIsInstance(data["links"], list)
                    for link in data["links"]:
                        self.assertIn("label", link)
                        self.assertIn("url", link)

    def test_de_and_en_share_keys_step_counts_links_and_platforms(self):
        for guide_id in GUIDES:
            with self.subTest(guide=guide_id):
                de = _raw(guide_id, "de")
                en = _raw(guide_id, "en")
                self.assertEqual(set(de), set(en))
                self.assertEqual(len(de["steps"]), len(en["steps"]))
                self.assertEqual(
                    [link["url"] for link in de["links"]],
                    [link["url"] for link in en["links"]],
                )
                self.assertEqual(set(de.get("platforms", {})), set(en.get("platforms", {})))
                self.assertEqual(de["action"]["kind"], en["action"]["kind"])
                self.assertEqual(de["schema"], en["schema"])

    def test_dashboard_and_packages_have_the_required_platform_sections(self):
        dashboard = _raw("dashboard", "de")
        self.assertEqual(DASHBOARD_PLATFORMS, set(dashboard["platforms"]))
        for name, entry in dashboard["platforms"].items():
            with self.subTest(platform=name):
                self.assertIn("label", entry)
                self.assertIn("terminal", entry)
                self.assertIn("note", entry)
                self.assertTrue(entry["checklist"])
                self.assertTrue(all(isinstance(item, str) for item in entry["checklist"]))

        for lang in LANGS:
            packages = _raw("packages", lang)
            self.assertTrue(PACKAGES_PLATFORMS <= set(packages["platforms"]), packages["platforms"])
            for name in PACKAGES_PLATFORMS:
                entry = packages["platforms"][name]
                self.assertIn("label", entry)
                self.assertIn("terminal", entry)
                self.assertIn("note", entry)

    def test_provider_steps_cover_the_documented_journey(self):
        needles = {
            "de": ("anbieter", "anmeld", "registr", "abrechnung",
                   "schlüssel", "kopier", "zurück", "einfüg"),
            "en": ("provider", "sign in", "register", "billing",
                   "api key", "copy", "return", "paste"),
        }
        for lang in LANGS:
            with self.subTest(lang=lang):
                data = _raw("provider", lang)
                text = " ".join(
                    [data["title"], data["why"]]
                    + [step["title"] + " " + step["text"] for step in data["steps"]]
                ).lower()
                for needle in needles[lang]:
                    self.assertIn(needle, text, (lang, needle))

    def test_provider_carries_the_security_notes(self):
        needles = {
            "de": ("tresor", "widerruf", "vibe"),
            "en": ("vault", "revok", "vibe"),
        }
        for lang in LANGS:
            with self.subTest(lang=lang):
                data = _raw("provider", lang)
                text = " ".join(
                    [step["title"] + " " + step["text"] for step in data["steps"]]
                    + [item["title"] + " " + item["text"]
                       for item in data["troubleshooting"]]
                ).lower()
                for needle in needles[lang]:
                    self.assertIn(needle, text, (lang, needle))

    def test_provider_quotes_original_button_name_with_translation(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                data = _raw("provider", lang)
                text = " ".join(
                    [step["title"] + " " + step["text"] for step in data["steps"]]
                    + [item["title"] + " " + item["text"]
                       for item in data["troubleshooting"]]
                )
                self.assertRegex(text, r'"Create API key"\s*\(')

    def test_every_link_is_https_with_an_allowed_host(self):
        for guide_id in GUIDES:
            for lang in LANGS:
                with self.subTest(guide=guide_id, lang=lang):
                    data = _raw(guide_id, lang)
                    urls = [link["url"] for link in data["links"]]
                    if data["action"]["kind"] == "link":
                        urls.append(data["action"]["url"])
                    self.assertTrue(urls, (guide_id, lang))
                    for url in urls:
                        self.assertTrue(url.startswith("https://"), url)
                        self.assertIn(urlparse(url).hostname, ALLOWED_DOMAINS, url)

    def test_packages_have_no_clipboard_read_instruction(self):
        for guide_id in GUIDES:
            for lang in LANGS:
                with self.subTest(guide=guide_id, lang=lang):
                    text = (DATA / f"{guide_id}.{lang}.json").read_text(
                        encoding="utf-8"
                    ).lower()
                    self.assertNotIn("clipboard.readtext", text)
                    self.assertNotIn("navigator.clipboard.read", text)

    def test_no_data_package_contains_secret_looking_values(self):
        for guide_id in GUIDES:
            for lang in LANGS:
                path = DATA / f"{guide_id}.{lang}.json"
                text = path.read_text(encoding="utf-8")
                for label, pattern in SECRET_PATTERNS:
                    with self.subTest(guide=guide_id, lang=lang, pattern=label):
                        self.assertIsNone(pattern.search(text), f"{path}: {label}")


class GuideLoadingTest(PathsFixture):
    """load()/validate() error codes and guides directory resolution."""

    def test_unknown_guide_and_lang_have_stable_error_codes(self):
        with self.assertRaises(Exception) as raised:
            vibe_guides.load("gibtsnicht")
        self.assertEqual("unknown_guide", _error_code(raised.exception))

        with self.assertRaises(Exception) as raised:
            vibe_guides.load("dashboard", "fr")
        self.assertEqual("unknown_lang", _error_code(raised.exception))

    def test_missing_data_file_reports_guide_missing(self):
        with self.assertRaises(Exception) as raised:
            vibe_guides.load("dashboard", "de", paths=self.paths)
        self.assertEqual("guide_missing", _error_code(raised.exception))

    def test_invalid_data_file_reports_guide_invalid(self):
        target = self.source / "data" / "guides"
        target.mkdir(parents=True)
        (target / "dashboard.de.json").write_text("{kein json", encoding="utf-8")

        with self.assertRaises(Exception) as raised:
            vibe_guides.load("dashboard", "de", paths=self.paths)
        self.assertEqual("guide_invalid", _error_code(raised.exception))

    def test_validate_flags_broken_data_and_accepts_a_real_package(self):
        self.assertTrue(vibe_guides.validate({}))
        self.assertEqual([], vibe_guides.validate(vibe_guides.load("dashboard", "de")))

    @staticmethod
    def _guides_data(paths):
        # vibe_paths.guides_data is a derived location like demo_data; accept
        # both a property and a callable as the contract spells it with ().
        value = paths.guides_data
        return str(value() if callable(value) else value)

    def test_installed_guides_win_otherwise_source_data_is_used(self):
        installed = self.root / "_toolchain" / "guides"
        from_source = self.source / "data" / "guides"
        self.assertEqual(str(from_source), vibe_guides.guides_dir(self.paths))
        self.assertEqual(str(from_source), self._guides_data(self.paths))

        installed.mkdir(parents=True)
        from_source.mkdir(parents=True)
        self.assertEqual(str(installed), vibe_guides.guides_dir(self.paths))
        self.assertEqual(str(installed), self._guides_data(self.paths))


class PlatformTest(unittest.TestCase):
    """detect_platform() returns the stable platform ids from the contract."""

    def _detect(self, system="Linux", os_release=None, exists=None, env=None):
        # The contract documents paths=None; the os-release/exists/system
        # injections mirror setup-vibe.py's detect_platform for deterministic
        # unit tests (see report for the concern about the narrow signature).
        values = {
            "system": system,
            "os_release": os_release if os_release is not None else {},
            "exists": exists or (lambda path: False),
            "env": env if env is not None else {},
        }
        try:
            return vibe_guides.detect_platform(**values)
        except TypeError:
            # Alternate interface: an injectable paths-like object for the
            # documented paths=None signature.
            return vibe_guides.detect_platform(paths=types.SimpleNamespace(**values))

    def test_linux_distribution_ids(self):
        cases = (
            ({"ID": "debian"}, "linux-debian"),
            ({"ID": "ubuntu"}, "linux-debian"),
            ({"ID": "fedora"}, "linux-fedora"),
            ({"ID": "arch"}, "linux-arch"),
            ({"ID": "opensuse-leap"}, "linux-suse"),
            ({"ID": "sles"}, "linux-suse"),
            ({"ID": "nixos"}, "linux-generic"),
        )
        for release, expected in cases:
            with self.subTest(release=release):
                self.assertEqual(expected, self._detect(os_release=release))

    def test_immutable_host_id(self):
        self.assertEqual(
            "linux-immutable",
            self._detect(os_release={"ID": "fedora", "VARIANT_ID": "ostree"}),
        )
        self.assertEqual(
            "linux-immutable",
            self._detect(os_release={"ID": "fedora", "ID_LIKE": "ostree"}),
        )
        self.assertEqual(
            "linux-immutable",
            self._detect(os_release={"ID": "ostree", "ID_LIKE": "fedora"}),
        )
        self.assertEqual(
            "linux-immutable",
            self._detect(
                os_release={"ID": "fedora"},
                exists=lambda path: path == "/run/ostree-booted",
            ),
        )

    def test_windows_macos_and_other_ids(self):
        self.assertEqual("windows", self._detect(system="Windows"))
        self.assertEqual("macos", self._detect(system="Darwin"))
        self.assertEqual("other", self._detect(system="Plan9"))

    def test_default_detection_normalizes_raw_distro_aliases(self):
        """Regression: without injected os-release, aliases use the same mapping.

        ``vibe_distro.detect()`` returns ``ubuntu`` for Debian derivatives; the
        platform id must still be ``linux-debian``, not ``linux-generic``.
        """
        for raw, expected in (("ubuntu", "linux-debian"), ("fedora", "linux-fedora")):
            with self.subTest(distro=raw):
                with mock.patch(
                    "vibe.vibe_distro.detect", return_value=raw
                ) as detected, mock.patch(
                    "vibe.vibe_distro.is_immutable", return_value=False
                ):
                    result = vibe_guides.detect_platform(system="Linux")

                # The default (non-injected) branch was actually exercised.
                detected.assert_called_once_with()
                self.assertEqual(expected, result)


class ImmutableHostTest(unittest.TestCase):
    """vibe_distro.is_immutable() with injected os-release and exists()."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def _release(self, text):
        path = self.root / "os-release"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_immutable_variant_and_ids(self):
        cases = (
            ("VARIANT_ID=ostree", "ID=fedora\nVARIANT_ID=ostree\n"),
            ("ID=ostree", "ID=ostree\n"),
            ("ID_LIKE=ostree", "ID=fedora\nID_LIKE=ostree\n"),
            ("ID_LIKE token ostree", "ID=fedora\nID_LIKE=fedora ostree\n"),
        )
        for label, text in cases:
            with self.subTest(identifier=label):
                path = self._release(text)
                self.assertTrue(
                    vibe_distro.is_immutable(path=path, exists=lambda name: False)
                )

    def test_ostree_boot_marker_makes_it_immutable(self):
        path = self._release("ID=fedora\n")
        self.assertTrue(
            vibe_distro.is_immutable(
                path=path, exists=lambda name: name == "/run/ostree-booted"
            )
        )

    def test_regular_distribution_is_not_immutable(self):
        path = self._release("ID=fedora\nVARIANT_ID=workstation\n")
        self.assertFalse(vibe_distro.is_immutable(path=path, exists=lambda name: False))


class PackageCommandTest(unittest.TestCase):
    """package_commands() picks the right manager and handles immutable hosts."""

    def test_manager_per_platform(self):
        cases = (
            ("linux-debian", "apt-get"),
            ("linux-fedora", "dnf"),
            ("linux-arch", "pacman"),
            ("linux-suse", "zypper"),
        )
        for platform, manager in cases:
            with self.subTest(platform=platform):
                commands = vibe_guides.package_commands(["git"], platform=platform)
                self.assertEqual(1, len(commands))
                self.assertIn(manager, commands[0]["command"])
                self.assertEqual(["git"], commands[0]["packages"])

    def test_package_name_mapping_mirrors_the_setup_plan(self):
        for key, package in (
            ("tmux", "tmux"), ("flock", "util-linux"),
            ("curl", "curl"), ("bwrap", "bubblewrap"),
        ):
            with self.subTest(key=key):
                command = vibe_guides.package_commands([key], platform="linux-debian")[0]
                self.assertIn(package, command["command"])
        for platform in ("linux-debian", "linux-fedora", "linux-arch"):
            with self.subTest(platform=platform):
                command = vibe_guides.package_commands(["npm"], platform=platform)[0]
                self.assertIn("nodejs", command["command"])
                self.assertIn("npm", command["command"])

    def test_internal_key_without_remediation_gets_no_command_but_a_note(self):
        """B5/AC1: ein interner Prüfschlüssel ohne Doctor-Abhilfe wird nie zu
        seinem eigenen Paketnamen; ohne Befehl verweist ``note`` auf die
        Prüfzeile statt eine falsche Installationszeile zu zeigen."""
        for key in ("harness", "opencode_version", "x-custom"):
            with self.subTest(key=key):
                entry = vibe_guides.package_commands(
                    [key], platform="linux-fedora", sudo=True
                )[0]
                self.assertIsNone(entry["command"], entry)
                self.assertNotIn(key, entry["packages"], entry)
                self.assertIsInstance(entry["note"], str, entry)
                self.assertTrue(entry["note"].strip(), entry)
                self.assertTrue(
                    any(
                        word in entry["note"].lower()
                        for word in ("prüf", "check", "doctor", "zeile")
                    ),
                    entry,
                )

    def test_no_package_manager_line_contains_a_check_key(self):
        """AC1: keine Paketmanager-Zeile enthält einen Prüfschlüssel.

        Dieser Aufruf nutzt bewusst nur die alte Signatur (ohne
        ``doctor_entries``/``sudo``), damit er auch ohne injizierte
        Doctor-Daten gilt: ``cryptography`` bleibt ein pip-Befehl, die
        internen Schlüssel bekommen weder Paketname noch Befehl.
        """
        managers = ("dnf", "apt-get", "pacman", "zypper", "brew", "winget")
        for platform in ("linux-fedora", "linux-debian", "linux-arch", "linux-suse"):
            for key in ("cryptography", "harness", "opencode_version"):
                with self.subTest(platform=platform, key=key):
                    entry = vibe_guides.package_commands([key], platform=platform)[0]
                    command = entry["command"] or ""
                    for manager in managers:
                        self.assertNotRegex(
                            command,
                            r"\b" + manager + r"\b.*\b" + re.escape(key) + r"\b",
                            entry,
                        )
                    if key == "cryptography":
                        self.assertIn("pip install", command, entry)
                        self.assertIn("cryptography", command, entry)
                    else:
                        self.assertNotIn(key, entry["packages"], entry)

    def test_mapping_per_check_key_and_platform_covers_every_os(self):
        """AC3: die Zuordnung je Prüfschlüssel und Betriebssystem gilt für
        alle Karten-Plattformen, nicht nur für die vier Linux-Manager.

        Systemschlüssel kommen je Plattform vom passenden Manager (auf
        unveränderlichen Systemen ohne kopierbaren Befehl), ``cryptography``
        überall aus pip (mit/ohne sudo) und jeder interne Pflichtschlüssel
        nie als Paketname — ohne Doctor-Eintrag ohne Befehl mit Hinweis,
        mit Eintrag mit dessen Abhilfe.
        """
        system_packages = {
            "git": ["git"], "tmux": ["tmux"], "flock": ["util-linux"],
            "curl": ["curl"], "bwrap": ["bubblewrap"],
            "npm": ["nodejs", "npm"], "python3": ["python3"],
        }
        managers = {
            "linux-debian": "apt-get", "linux-fedora": "dnf",
            "linux-arch": "pacman", "linux-suse": "zypper",
            "macos": "brew", "windows": "winget",
        }
        # Die internen (nicht als System-/Python-Paket abgebildeten)
        # Pflichtschlüssel des Doctor.
        internal_keys = (
            "harness", "opencode_version", "workspace_writable", "port",
            "harness_selection", "models_catalog", "models_findings",
            "vibe_agent",
        )
        doctor_entries = [
            {
                "key": key, "label": "L-" + key, "group": "required",
                "ok": False, "remediation": "remedy-" + key,
            }
            for key in internal_keys
        ]
        for platform in sorted(PACKAGES_PLATFORMS):
            with self.subTest(platform=platform):
                for key, packages in system_packages.items():
                    entry = vibe_guides.package_commands(
                        [key], platform=platform, sudo=True
                    )[0]
                    self.assertEqual(packages, entry["packages"], entry)
                    if platform == "linux-immutable":
                        self.assertIsNone(entry["command"], entry)
                        self.assertTrue(entry["container"], entry)
                    else:
                        self.assertIn(managers[platform], entry["command"], entry)
                        for package in packages:
                            self.assertIn(package, entry["command"], entry)

                for sudo, expected in (
                    (True, "python3 -m pip install cryptography"),
                    (False, "python3 -m pip install --user cryptography"),
                ):
                    entry = vibe_guides.package_commands(
                        ["cryptography"], platform=platform, sudo=sudo
                    )[0]
                    self.assertEqual(expected, entry["command"], entry)
                    self.assertEqual([], entry["packages"], entry)
                    if not sudo:
                        self.assertIn("user", entry["note"].lower(), entry)

                for key in internal_keys:
                    entry = vibe_guides.package_commands(
                        [key], platform=platform, sudo=True
                    )[0]
                    self.assertEqual([], entry["packages"], entry)
                    self.assertIsNone(entry["command"], entry)
                    self.assertTrue(entry["note"].strip(), entry)

                entries = vibe_guides.package_commands(
                    list(internal_keys), platform=platform,
                    doctor_entries=doctor_entries, sudo=True,
                )
                for entry in entries:
                    self.assertEqual(
                        "remedy-" + entry["key"], entry["command"], entry
                    )
                    self.assertEqual([], entry["packages"], entry)
                    for manager in managers.values():
                        self.assertNotRegex(
                            entry["command"] or "",
                            r"\b" + manager + r"\b.*\b"
                            + re.escape(entry["key"]) + r"\b",
                            entry,
                        )

    def test_cryptography_is_offered_via_pip_with_and_without_sudo(self):
        """Python-Pakete kommen aus der pip-Zuordnung, nie vom Paketmanager;
        ohne sudo ist die nutzerlokale ``--user``-Alternative der Befehl."""
        with_sudo = vibe_guides.package_commands(
            ["cryptography"], platform="linux-fedora", sudo=True
        )[0]
        self.assertEqual("python3 -m pip install cryptography", with_sudo["command"])
        self.assertIsInstance(with_sudo["note"], str, with_sudo)

        without_sudo = vibe_guides.package_commands(
            ["cryptography"], platform="linux-fedora", sudo=False
        )[0]
        self.assertEqual(
            "python3 -m pip install --user cryptography", without_sudo["command"]
        )
        self.assertIsInstance(without_sudo["note"], str, without_sudo)
        self.assertTrue(without_sudo["note"].strip(), without_sudo)
        self.assertIn("user", without_sudo["note"].lower(), without_sudo)

    def test_python3_is_a_system_package(self):
        """``python3`` gehört zur Systempaket-Zuordnung wie git/tmux."""
        for platform, manager in (
            ("linux-debian", "apt-get"),
            ("linux-fedora", "dnf"),
        ):
            with self.subTest(platform=platform):
                entry = vibe_guides.package_commands(
                    ["python3"], platform=platform, sudo=True
                )[0]
                self.assertEqual(["python3"], entry["packages"], entry)
                self.assertIn(manager, entry["command"], entry)
                self.assertIn("python3", entry["command"], entry)

    def test_internal_keys_use_the_doctor_remediation_and_label(self):
        """Die Zuordnung je Prüfung: interne Schlüssel zeigen die
        ``remediation`` ihrer Doctor-Prüfung und deren Label, kein Paket."""
        doctor_entries = [
            {
                "key": "harness",
                "label": "OpenCode installiert (opencode)",
                "group": "required",
                "ok": False,
                "remediation": "npm install -g @opencode/cli --prefix /home/test/.local",
            },
            {
                "key": "workspace_writable",
                "label": "Arbeitsordner",
                "group": "required",
                "ok": False,
                "remediation": "mkdir -p /tmp/vibe-test",
            },
        ]
        entries = vibe_guides.package_commands(
            ["harness", "workspace_writable"],
            platform="linux-fedora",
            doctor_entries=doctor_entries,
            sudo=True,
        )
        by_key = {entry["key"]: entry for entry in entries}
        for doctor_entry in doctor_entries:
            with self.subTest(key=doctor_entry["key"]):
                entry = by_key[doctor_entry["key"]]
                self.assertEqual(doctor_entry["remediation"], entry["command"], entry)
                self.assertEqual(doctor_entry["label"], entry["label"], entry)
                self.assertNotIn(doctor_entry["key"], entry["packages"], entry)
                self.assertNotIn("dnf", entry["command"], entry)
                self.assertIsInstance(entry["note"], str, entry)

    def test_duplicate_opencode_install_remediation_is_listed_once(self):
        """Harness and version entries naming the same OpenCode install
        command collapse into one command record."""
        prefixed = "npm install -g @opencode/cli --prefix /home/test/.local"
        doctor_entries = [
            {
                "key": "harness",
                "label": "OpenCode installiert (opencode)",
                "group": "required",
                "ok": False,
                "remediation": prefixed,
            },
            {
                "key": "opencode_version",
                "label": "opencode-Version 1.2.3",
                "group": "required",
                "ok": False,
                "remediation": prefixed,
            },
        ]
        entries = vibe_guides.package_commands(
            ["harness", "opencode_version"],
            platform="linux-fedora",
            doctor_entries=doctor_entries,
            sudo=True,
        )
        self.assertEqual(1, len(entries), entries)
        self.assertEqual(prefixed, entries[0]["command"], entries[0])
        self.assertEqual("user", entries[0]["category"], entries[0])

        global_entries = [
            dict(entry, remediation="npm install -g @opencode/cli")
            for entry in doctor_entries
        ]
        global_commands = vibe_guides.package_commands(
            ["harness", "opencode_version"],
            platform="linux-fedora",
            doctor_entries=global_entries,
            sudo=True,
        )
        self.assertEqual(1, len(global_commands), global_commands)
        self.assertEqual(
            "npm install -g @opencode/cli",
            global_commands[0]["command"], global_commands[0],
        )

    def test_without_sudo_a_package_command_carries_a_clear_note(self):
        """Ohne sudo bleibt der Paketmanager-Befehl lesbar, trägt aber einen
        Hinweis, der ihn als nicht ohne Weiteres ausführbar kennzeichnet."""
        entry = vibe_guides.package_commands(
            ["git"], platform="linux-fedora", sudo=False
        )[0]
        self.assertIn("dnf", entry["command"], entry)
        self.assertIn("git", entry["command"], entry)
        self.assertIsInstance(entry["note"], str, entry)
        self.assertTrue(entry["note"].strip(), entry)
        self.assertIn("sudo", entry["note"].lower(), entry)

        with_sudo = vibe_guides.package_commands(
            ["git"], platform="linux-fedora", sudo=True
        )[0]
        self.assertIsInstance(with_sudo["note"], str, with_sudo)

    def test_no_sudo_note_only_for_commands_that_need_sudo(self):
        """F-004: der „Ohne sudo nicht ausführbar“-Hinweis erscheint nur bei
        Befehlen, die tatsächlich ``sudo`` brauchen.

        Deterministisch über den ``sudo``-Parameter (kein Testrechner-
        Zustand): macOS/Windows kommen ohne sudo-Token aus und tragen
        keinen Hinweis, Fedora ohne sudo trägt ihn, mit sudo nicht.

        Rot-Nachweis ohne die F-004-Korrektur: die vorherige Regel
        ``note = "" if resolved_sudo else notes["no_sudo"]`` hätte auf
        macos+sudo=False einen nicht-leeren Hinweis geliefert — die
        ``assertEqual("", entry["note"])``-Fälle unten wären damit rot;
        inhaltlich belegt, ohne Code zurückzudrehen.
        """
        for platform, expected_command in (
            ("macos", "brew install git"),
            ("windows", "winget install git"),
        ):
            with self.subTest(platform=platform, sudo=False):
                entry = vibe_guides.package_commands(
                    ["git"], platform=platform, sudo=False
                )[0]
                self.assertEqual(expected_command, entry["command"], entry)
                self.assertNotIn(
                    "sudo", (entry["command"] or "").split(), entry
                )
                self.assertEqual("", entry["note"], entry)

        without_sudo = vibe_guides.package_commands(
            ["git"], platform="linux-fedora", sudo=False
        )[0]
        self.assertEqual("sudo dnf install -y git", without_sudo["command"], without_sudo)
        self.assertIn("sudo", (without_sudo["command"] or "").split(), without_sudo)
        self.assertTrue(without_sudo["note"].strip(), without_sudo)
        self.assertIn("Ohne sudo nicht ausführbar", without_sudo["note"], without_sudo)
        self.assertIn("sudo", without_sudo["note"].lower(), without_sudo)

        with_sudo = vibe_guides.package_commands(
            ["git"], platform="linux-fedora", sudo=True
        )[0]
        self.assertEqual("sudo dnf install -y git", with_sudo["command"], with_sudo)
        self.assertEqual("", with_sudo["note"], with_sudo)

    def test_notes_follow_the_requested_language(self):
        """B5-Lokalisierung: die Hinweis-Texte je Befehlsart sind lokalisiert.

        ``lang="en"`` liefert englische ``note``-Texte (ohne deutsche
        Marker, mit den gepinnten Schlüsselwörtern ``sudo``/``user``/
        ``doctor``), ``lang="de"`` und der Default bleiben deutsch — die
        bisherigen deutschen Fälle rufen ohne ``lang`` auf und müssen
        unverändert grün bleiben.
        """
        scenarios = (
            # (Schlüssel, kwargs, EN-Alternativen, DE-Alternativen, deutsche Marker)
            (
                ["git"],
                {"platform": "linux-fedora", "sudo": False},
                ("sudo",),
                ("sudo",),
                ("ausführbar",),
            ),
            (
                ["cryptography"],
                {"platform": "linux-fedora", "sudo": False},
                ("user",),
                ("user",),
                ("nutzerlokal",),
            ),
            (
                ["harness"],
                {"platform": "linux-fedora", "sudo": True},
                ("doctor", "check"),
                ("prüfzeile", "prüf", "zeile"),
                ("prüfzeile", "abhilfe"),
            ),
            (
                ["git"],
                {"platform": "linux-immutable", "sudo": True},
                ("container", "toolbx", "distrobox", "immutable"),
                ("container", "unveränderlich"),
                ("unveränderlichen",),
            ),
        )
        for keys, kwargs, en_alternatives, de_alternatives, markers in scenarios:
            with self.subTest(keys=keys, kwargs=kwargs):
                english = vibe_guides.package_commands(keys, lang="en", **kwargs)[0]
                german = vibe_guides.package_commands(keys, lang="de", **kwargs)[0]
                default = vibe_guides.package_commands(keys, **kwargs)[0]

                # Default bleibt Deutsch; Englisch ist ein eigener Text.
                self.assertEqual(german["note"], default["note"], default)
                self.assertNotEqual(german["note"], english["note"], english)
                self.assertTrue(english["note"].strip(), english)
                self.assertTrue(
                    any(word in english["note"].lower() for word in en_alternatives),
                    english,
                )
                self.assertTrue(
                    any(word in german["note"].lower() for word in de_alternatives),
                    german,
                )
                for marker in markers:
                    self.assertNotIn(marker, english["note"].lower(), english)

    def test_entry_shape_is_stable(self):
        for entry in vibe_guides.package_commands(["git", "npm"], platform="linux-fedora"):
            self.assertEqual(
                {
                    "key", "packages", "command", "container", "label",
                    "note", "category",
                },
                set(entry),
            )
            self.assertIsInstance(entry["note"], str, entry)
            self.assertIn(entry["category"], ("system", "user"), entry)

    def test_command_categories_separate_system_packages_from_user_local_tools(self):
        """System package-manager commands belong to the admin category;
        pip and prefixed npm tool installs do not."""
        for key in ("git", "tmux", "flock", "curl", "bwrap", "npm", "python3"):
            with self.subTest(system_key=key):
                entry = vibe_guides.package_commands(
                    [key], platform="linux-fedora", sudo=False
                )[0]
                self.assertEqual("system", entry["category"], entry)

        for sudo, command in (
            (True, "python3 -m pip install cryptography"),
            (False, "python3 -m pip install --user cryptography"),
        ):
            with self.subTest(cryptography_sudo=sudo):
                entry = vibe_guides.package_commands(
                    ["cryptography"], platform="linux-fedora", sudo=sudo
                )[0]
                self.assertEqual(command, entry["command"], entry)
                self.assertEqual("user", entry["category"], entry)

        doctor_entries = [
            {
                "key": "harness",
                "label": "OpenCode installiert (opencode)",
                "group": "required",
                "ok": False,
                "remediation": "npm install -g @opencode/cli --prefix /home/test/.local",
            },
        ]
        entry = vibe_guides.package_commands(
            ["harness"], platform="linux-fedora",
            doctor_entries=doctor_entries, sudo=False,
        )[0]
        self.assertEqual(
            "npm install -g @opencode/cli --prefix /home/test/.local",
            entry["command"], entry,
        )
        self.assertEqual("user", entry["category"], entry)

    def test_immutable_host_has_no_sudo_dnf_and_hints_a_container(self):
        entries = vibe_guides.package_commands(
            ["git", "npm"], platform="linux-immutable"
        )
        self.assertTrue(entries)
        for entry in entries:
            with self.subTest(key=entry["key"]):
                # Kein kopierbarer Befehl: insbesondere kein sudo/dnf-Befehl.
                self.assertIsNone(entry["command"])
                self.assertTrue(entry["container"])
                self.assertIsInstance(entry["note"], str, entry)
        combined = json.dumps(entries, ensure_ascii=False).lower()
        self.assertTrue(
            any(word in combined for word in ("container", "toolbx", "distrobox")),
            combined,
        )


def _call_with_key_check(fn, check_result, *args, **kwargs):
    """Call ``fn`` with the provider-key check result in its ``key_check`` parameter.

    The check result is passed as the bare result string; the functions
    under test accept it directly. A missing ``key_check`` parameter is
    a clear assertion failure instead of a cryptic ``TypeError``.
    """
    try:
        return fn(*args, key_check=check_result, **kwargs)
    except TypeError as error:
        if "key_check" not in str(error):
            raise
        raise AssertionError(
            "%s accepts no provider-key check parameter; the check result "
            "cannot reach the return state" % fn.__qualname__
        ) from error


class ReturnStateTest(unittest.TestCase):
    """return_state() recognises the return from each external place."""

    def _check(self, state, guide_id, *args, **kwargs):
        result = vibe_guides.return_state(guide_id, *args, **kwargs)
        self.assertEqual({"state", "code", "params"}, set(result))
        self.assertEqual(state, result["state"])
        return result

    def test_dashboard_is_always_open(self):
        result = self._check("open", "dashboard")
        self.assertEqual("dashboard_terminal", result["code"])

    def test_provider_done_done_and_blocked_letters(self):
        for letter in ("E", "F"):
            with self.subTest(letter=letter):
                result = self._check("done", "provider", opencode_letter=letter)
                self.assertEqual("provider_connected", result["code"])
        for letter in ("A", "B", "X"):
            with self.subTest(letter=letter):
                result = self._check("blocked", "provider", opencode_letter=letter)
                self.assertEqual("provider_harness_" + letter, result["code"])
        for letter in ("D", None, "C"):
            with self.subTest(letter=letter):
                result = self._check("open", "provider", opencode_letter=letter)
                self.assertEqual("provider_key_missing", result["code"])

    def test_provider_rejected_key_blocks_even_when_the_letter_is_ready(self):
        """A provider-rejected key is blocked, never ``done``.

        Precondition: OpenCode letter ``F`` (ready) plus check result
        ``rejected``. Expected: ``blocked``/``provider_key_rejected``.
        Failure: the card reports ``provider_connected`` for a key the
        provider refused.
        """
        result = _call_with_key_check(
            vibe_guides.return_state, "rejected", "provider", opencode_letter="F"
        )
        self.assertEqual(
            {"state": "blocked", "code": "provider_key_rejected", "params": {}},
            result,
        )

    def test_provider_rejected_key_blocks_from_the_missing_letter(self):
        """The check result wins over the letter ``D`` as well.

        With gating, a rejected vault key yields letter ``D``. Expected:
        still ``blocked``/``provider_key_rejected``, not the generic
        ``provider_key_missing``.
        """
        result = _call_with_key_check(
            vibe_guides.return_state, "rejected", "provider", opencode_letter="D"
        )
        self.assertEqual("blocked", result["state"])
        self.assertEqual("provider_key_rejected", result["code"])

    def test_provider_unchecked_and_pending_keys_stay_open(self):
        """``unchecked``/``pending`` stay open with the unchecked code.

        Precondition: letter ``F`` plus an inconclusive check. Expected:
        ``open``/``provider_key_unchecked`` – neither done nor blocked,
        because no provider verdict was reached (e.g. offline).
        """
        for check_result in ("unchecked", "pending"):
            with self.subTest(check=check_result):
                result = _call_with_key_check(
                    vibe_guides.return_state, check_result,
                    "provider", opencode_letter="F",
                )
                self.assertEqual("open", result["state"])
                self.assertEqual("provider_key_unchecked", result["code"])

    def test_provider_ok_or_missing_check_keeps_the_letter_mapping(self):
        """``ok`` and no check result behave exactly as before.

        The unchecked mapping is already covered by the existing letter
        test; here only the new parameter's neutral values are pinned:
        an ``ok`` result (and ``None``) keeps ``F`` done and ``D`` open
        with ``provider_key_missing``.
        """
        for check_result in ("ok", None):
            with self.subTest(check=check_result, letter="F"):
                result = _call_with_key_check(
                    vibe_guides.return_state, check_result,
                    "provider", opencode_letter="F",
                )
                self.assertEqual(
                    {"state": "done", "code": "provider_connected", "params": {}},
                    result,
                )
            with self.subTest(check=check_result, letter="D"):
                result = _call_with_key_check(
                    vibe_guides.return_state, check_result,
                    "provider", opencode_letter="D",
                )
                self.assertEqual("open", result["state"])
                self.assertEqual("provider_key_missing", result["code"])

    def test_key_check_result_does_not_change_the_other_guides(self):
        """Dashboard and packages ignore the provider-key check result."""
        dashboard = _call_with_key_check(
            vibe_guides.return_state, "rejected", "dashboard"
        )
        self.assertEqual("open", dashboard["state"])
        self.assertEqual("dashboard_terminal", dashboard["code"])

        packages = _call_with_key_check(
            vibe_guides.return_state, "rejected", "packages",
            doctor_entries=[{"key": "git", "group": "required", "ok": True}],
        )
        self.assertEqual("done", packages["state"])
        self.assertEqual("packages_ok", packages["code"])

    def test_packages_detect_missing_required_entries(self):
        entries = [
            {"key": "bwrap", "group": "required", "ok": False},
            {"key": "git", "group": "required", "ok": True},
            {"key": "optional", "group": "optional", "ok": False},
        ]
        result = self._check("open", "packages", doctor_entries=entries)
        self.assertEqual("packages_missing", result["code"])
        self.assertEqual(["bwrap"], result["params"]["keys"])

        ok = [
            {"key": "bwrap", "group": "required", "ok": True},
            {"key": "git", "group": "required", "ok": True},
        ]
        result = self._check("done", "packages", doctor_entries=ok)
        self.assertEqual("packages_ok", result["code"])


class CardViewTest(unittest.TestCase):
    """card() merges guide data, platform info, progress and return state."""

    def test_card_exposes_the_contract_keys(self):
        result = vibe_guides.card(
            "dashboard", "de", platform="linux-debian",
            progress={"state": "waiting", "updated": "2026-01-01T00:00:00+00:00"},
        )
        self.assertEqual({
            "id", "lang", "platform", "title", "why", "duration", "steps",
            "action", "success", "return", "troubleshooting", "skip", "stand",
            "disclaimer", "english_only_hint", "links", "platform_info",
            "progress", "return_state",
        }, set(result))
        self.assertEqual("dashboard", result["id"])
        self.assertEqual(_raw("dashboard", "de")["title"], result["title"])
        self.assertEqual("linux-debian", result["platform"])
        self.assertEqual("waiting", result["progress"]["state"])
        self.assertEqual("open", result["return_state"]["state"])

    def test_provider_card_return_state_uses_the_key_check(self):
        """The card forwards the check result into its ``return_state``.

        Precondition: provider card, letter ``F``. Expected: ``rejected``
        blocks the card, ``unchecked`` keeps it open with the unchecked
        code, ``ok`` keeps the previous done mapping. Failure: the card
        reports ``provider_connected`` for a refused key because the web
        layer's check value never reaches ``return_state``.
        """
        cases = (
            ("rejected", "blocked", "provider_key_rejected"),
            ("unchecked", "open", "provider_key_unchecked"),
            ("ok", "done", "provider_connected"),
        )
        for check_result, state, code in cases:
            with self.subTest(check=check_result):
                result = _call_with_key_check(
                    vibe_guides.card, check_result,
                    "provider", "de", platform="linux-debian",
                    opencode_letter="F",
                )
                self.assertEqual(state, result["return_state"]["state"])
                self.assertEqual(code, result["return_state"]["code"])

    def test_command_action_carries_commands_and_privilege_note(self):
        result = vibe_guides.card(
            "packages", "de", platform="linux-immutable",
            doctor_entries=[{"key": "git", "group": "required", "ok": False}],
        )
        self.assertEqual("command", result["action"]["kind"])
        self.assertTrue(result["action"]["commands"])
        # Kein angezeigter Befehl (Container): kein Privileghinweis, aber
        # der Schlüssel bleibt für eine stabile Payload erhalten.
        self.assertEqual("", result["action"]["privilege_note"])
        for entry in result["action"]["commands"]:
            self.assertTrue(entry["container"])
            self.assertIsNone(entry["command"])
            self.assertIsInstance(entry["note"], str, entry)

        # Positiver Vertrag: Ein angezeigter sudo-Befehl (Debian/git) trägt
        # den deutschen Privileghinweis weiterhin. Das sudo-Token im
        # Paketmanager-Befehl ist unabhängig vom sudo-Zustand des Hosts.
        with_sudo = vibe_guides.card(
            "packages", "de", platform="linux-debian",
            doctor_entries=[{"key": "git", "group": "required", "ok": False}],
        )
        self.assertEqual("command", with_sudo["action"]["kind"])
        self.assertTrue(
            any("sudo" in (entry["command"] or "").split()
                for entry in with_sudo["action"]["commands"]),
            with_sudo["action"]["commands"],
        )
        self.assertEqual(
            "Dieser Befehl braucht Administratorrechte. Gib im Terminal dein "
            "Passwort ein, wenn danach gefragt wird.",
            with_sudo["action"]["privilege_note"],
        )

    def test_privilege_note_only_when_a_displayed_command_uses_sudo(self):
        """Der Privileghinweis folgt den angezeigten Befehlen, nicht der
        Kartenart: pip-only und container-only bekommen keinen pauschalen
        Hinweis, sobald ein Befehl sudo enthält, schon.

        ``card()`` hat keinen sudo-Parameter und reicht ``None`` an
        ``package_commands()`` weiter; dort entscheidet
        ``vibe_distro.sudo_available()``. Der Test mockt genau diese Naht
        (wie ``test_setup_systemcheck``), damit die pip-Variante und ihr
        Eintragshinweis nicht vom Testrechner abhängen.
        """
        with mock.patch.object(vibe_distro, "sudo_available", return_value=False):
            pip_only = vibe_guides.card(
                "packages", "de", platform="linux-fedora",
                doctor_entries=[
                    {"key": "cryptography", "group": "required", "ok": False}
                ],
            )
        crypto = pip_only["action"]["commands"][0]
        self.assertEqual("cryptography", crypto["key"], crypto)
        self.assertEqual(
            "python3 -m pip install --user cryptography", crypto["command"], crypto
        )
        self.assertNotIn("sudo", (crypto["command"] or "").split(), crypto)
        # Der Eintragshinweis bleibt vorhanden, die Karte widerspricht ihm
        # mit keinem zusätzlichen Privileghinweis.
        self.assertEqual(
            "Ohne Administratorrechte nutzerlokal installiert (--user); "
            "sudo ist nicht nötig.",
            crypto["note"],
        )
        self.assertEqual("", pip_only["action"]["privilege_note"])

        mixed_entries = [
            {"key": "git", "group": "required", "ok": False},
            {"key": "cryptography", "group": "required", "ok": False},
        ]
        with mock.patch.object(vibe_distro, "sudo_available", return_value=True):
            mixed = vibe_guides.card(
                "packages", "de", platform="linux-fedora",
                doctor_entries=mixed_entries,
            )
            english = vibe_guides.card(
                "packages", "en", platform="linux-fedora",
                doctor_entries=mixed_entries,
            )
        by_key = {entry["key"]: entry for entry in mixed["action"]["commands"]}
        self.assertIn(
            "sudo", (by_key["git"]["command"] or "").split(), by_key["git"]
        )
        self.assertEqual(
            "python3 -m pip install cryptography",
            by_key["cryptography"]["command"], by_key["cryptography"],
        )
        self.assertEqual(
            "Dieser Befehl braucht Administratorrechte. Gib im Terminal dein "
            "Passwort ein, wenn danach gefragt wird.",
            mixed["action"]["privilege_note"],
        )
        self.assertEqual(
            "This command needs administrator rights. Enter your password in "
            "the terminal when prompted.",
            english["action"]["privilege_note"],
        )
        self.assertNotIn(
            "Administratorrechte", english["action"]["privilege_note"]
        )

        immutable = vibe_guides.card(
            "packages", "de", platform="linux-immutable",
            doctor_entries=[{"key": "git", "group": "required", "ok": False}],
        )
        self.assertTrue(immutable["action"]["commands"], immutable["action"])
        self.assertTrue(
            all(not entry["command"] for entry in immutable["action"]["commands"]),
            immutable["action"]["commands"],
        )
        self.assertEqual("", immutable["action"]["privilege_note"])

    def test_packages_card_commands_follow_the_per_check_mapping(self):
        """Die Karte reicht die Doctor-Prüfungen an die Zuordnung weiter:
        Systempakete per Manager, cryptography per pip, interne Schlüssel
        per Remediation der jeweiligen Prüfung (B5, AC1/AC2)."""
        doctor_entries = [
            {
                "key": "git",
                "label": "git",
                "group": "required",
                "ok": False,
                "remediation": "sudo dnf install -y git",
            },
            {
                "key": "cryptography",
                "label": "Python-Paket cryptography (Schlüsseltresor)",
                "group": "required",
                "ok": False,
                "remediation": "python3 -m pip install cryptography",
            },
            {
                "key": "harness",
                "label": "OpenCode installiert (opencode)",
                "group": "required",
                "ok": False,
                "remediation": "npm install -g @opencode/cli",
            },
            {
                "key": "opencode_version",
                "label": "opencode-Version",
                "group": "required",
                "ok": False,
                "remediation": "npm install -g @opencode/cli",
            },
        ]
        result = vibe_guides.card(
            "packages", "de", platform="linux-fedora",
            doctor_entries=doctor_entries,
        )
        by_key = {entry["key"]: entry for entry in result["action"]["commands"]}

        git = by_key["git"]
        self.assertIn("dnf", git["command"], git)
        self.assertIn("git", git["command"], git)
        self.assertEqual("system", git["category"], git)

        crypto = by_key["cryptography"]
        self.assertIn(
            crypto["command"],
            (
                "python3 -m pip install cryptography",
                "python3 -m pip install --user cryptography",
            ),
            crypto,
        )
        self.assertNotIn("dnf", crypto["command"], crypto)
        self.assertEqual("user", crypto["category"], crypto)

        opencode = [
            entry for entry in result["action"]["commands"]
            if entry["command"] == "npm install -g @opencode/cli"
        ]
        self.assertEqual(1, len(opencode), result["action"]["commands"])
        doctor_by_key = {entry["key"]: entry for entry in doctor_entries}
        self.assertIn(opencode[0]["key"], ("harness", "opencode_version"), opencode[0])
        self.assertEqual(
            doctor_by_key[opencode[0]["key"]]["label"],
            opencode[0]["label"], opencode[0],
        )

        system_keys = {"git", "tmux", "flock", "curl", "bwrap", "npm", "python3"}
        for entry in result["action"]["commands"]:
            if entry["key"] not in system_keys:
                self.assertNotIn(entry["key"], entry["packages"], entry)
            self.assertIsInstance(entry["note"], str, entry)

        combined = json.dumps(result["action"]["commands"], ensure_ascii=False)
        for key in ("cryptography", "harness", "opencode_version"):
            self.assertNotIn("install -y " + key, combined, combined)

    def test_packages_card_carries_categories_and_one_opencode_install_command(self):
        """Card payload keeps the system/user category per command and lists
        one prefixed OpenCode command when both doctor entries name it."""
        prefixed = "npm install -g @opencode/cli --prefix /home/test/.local"
        doctor_entries = [
            {
                "key": "git",
                "label": "git",
                "group": "required",
                "ok": False,
                "remediation": "sudo dnf install -y git",
            },
            {
                "key": "cryptography",
                "label": "Python-Paket cryptography (GitHub-Token)",
                "group": "required",
                "ok": False,
                "remediation": "python3 -m pip install --user cryptography",
            },
            {
                "key": "harness",
                "label": "OpenCode installiert (opencode)",
                "group": "required",
                "ok": False,
                "remediation": prefixed,
            },
            {
                "key": "opencode_version",
                "label": "opencode-Version 1.2.3",
                "group": "required",
                "ok": False,
                "remediation": prefixed,
            },
        ]
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                card = vibe_guides.card(
                    "packages", lang, platform="linux-fedora",
                    doctor_entries=doctor_entries,
                )
                commands = card["action"]["commands"]
                by_key = {entry["key"]: entry for entry in commands}
                self.assertEqual("system", by_key["git"]["category"], by_key["git"])
                self.assertEqual(
                    "user", by_key["cryptography"]["category"],
                    by_key["cryptography"],
                )
                opencode = [
                    entry for entry in commands if entry["command"] == prefixed
                ]
                self.assertEqual(1, len(opencode), commands)
                self.assertEqual("user", opencode[0]["category"], opencode[0])
                self.assertNotIn(
                    "npm install -g @opencode/cli",
                    [entry["command"] for entry in commands],
                    commands,
                )

    def test_packages_card_notes_follow_the_card_language(self):
        """``card(..., lang)`` reicht die Sprache an die Hinweise weiter:
        die EN-Karte zeigt keinen deutschen Hinweis (B5-Lokalisierung).

        Der interne Schlüssel ohne Remediation trägt immer den
        Prüfzeilen-Hinweis — unabhängig vom sudo-Zustand des Testrechners.
        """
        entries = [{"key": "harness", "group": "required", "ok": False}]
        german = vibe_guides.card(
            "packages", "de", platform="linux-fedora", doctor_entries=entries
        )
        english = vibe_guides.card(
            "packages", "en", platform="linux-fedora", doctor_entries=entries
        )
        de_note = german["action"]["commands"][0]["note"]
        en_note = english["action"]["commands"][0]["note"]

        self.assertTrue(
            any(word in de_note.lower() for word in ("prüf", "zeile")), de_note
        )
        self.assertTrue(
            any(word in en_note.lower() for word in ("doctor", "check")), en_note
        )
        self.assertNotEqual(de_note, en_note)
        self.assertNotIn("prüfzeile", en_note.lower(), en_note)

    def test_unknown_guide_is_reported_with_a_stable_code(self):
        with self.assertRaises(Exception) as raised:
            vibe_guides.card("gibtsnicht", "de")
        self.assertEqual("unknown_guide", _error_code(raised.exception))


class PackagesGuidePresentationTest(unittest.TestCase):
    """Packages card title and frontend sections separate admin and user-local."""

    @staticmethod
    def _frontend_sources(lang):
        parts = [SETUP_JS.read_text(encoding="utf-8")]
        for path in sorted(WEB.glob("i18n-" + lang + "-*.js")):
            parts.append(path.read_text(encoding="utf-8"))
        parts.append(json.dumps(_raw("packages", lang), ensure_ascii=False))
        return "\n".join(parts)

    def test_card_title_does_not_claim_administrator_rights_for_all_commands(self):
        for lang, forbidden in (
            ("de", "administratorrechte"),
            ("en", "administrator rights"),
        ):
            with self.subTest(lang=lang):
                title = _raw("packages", lang)["title"]
                self.assertNotIn(forbidden, title.lower(), title)
                words = ("paket", "werkzeug") if lang == "de" else ("package", "tool")
                self.assertTrue(any(word in title.lower() for word in words), title)

        card = vibe_guides.card(
            "packages", "de", paths=types.SimpleNamespace(guides_data=str(DATA)),
            platform="linux-fedora", doctor_entries=[],
        )
        self.assertEqual(_raw("packages", "de")["title"], card["title"])

    def test_frontend_separates_system_packages_from_user_local_tools(self):
        german = self._frontend_sources("de")
        english = self._frontend_sources("en")
        self.assertRegex(german, r"Systempakete\s*\(Administratorrechte\)")
        self.assertRegex(german, r"Benutzerlokale Werkzeuge\s*\(ohne Administratorrechte\)")
        self.assertRegex(english, r"(?i)system packages\s*\(administrator rights\)")
        self.assertRegex(
            english,
            r"(?i)user[- ]local\s+(?:tools|packages)\s*\(?(?:without|no) administrator rights\)?",
        )


class CardProgressTest(PathsFixture):
    """set_card() persists waiting/skipped and supports resume/reset."""

    def test_wait_skip_resume_and_reset(self):
        vibe_setup.set_card("provider", "wait", paths=self.paths)
        self.assertEqual("waiting", self.stored()["cards"]["provider"]["state"])
        self.assertTrue(_is_iso_timestamp(self.stored()["cards"]["provider"]["updated"]))

        vibe_setup.set_card("provider", "skip", paths=self.paths)
        self.assertEqual("skipped", self.stored()["cards"]["provider"]["state"])

        vibe_setup.set_card("provider", "resume", paths=self.paths)
        self.assertNotIn("provider", self.stored()["cards"])

        vibe_setup.set_card("provider", "wait", paths=self.paths)
        vibe_setup.set_card("dashboard", "wait", paths=self.paths)
        vibe_setup.set_card("provider", "reset", paths=self.paths)
        self.assertNotIn("provider", self.stored()["cards"])
        self.assertIn("dashboard", self.stored()["cards"])

        vibe_setup.set_card(None, "reset", paths=self.paths)
        self.assertEqual({}, self.stored()["cards"])

    def test_cards_survive_a_fresh_load(self):
        vibe_setup.set_card("packages", "wait", paths=self.paths)

        loaded = vibe_setup.load_progress(self.paths)
        self.assertEqual("waiting", loaded["cards"]["packages"]["state"])

    def test_foreign_card_change_is_refused_as_progress_conflict(self):
        vibe_setup.set_card("provider", "wait", paths=self.paths)
        data = self.stored()
        data["cards"]["provider"]["state"] = "skipped"
        self.progress_file().write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )
        before = self.progress_file().read_bytes()

        with self.assertRaises(Exception) as raised:
            vibe_setup.set_card("provider", "skip", paths=self.paths)
        self.assertEqual("progress_conflict", _error_code(raised.exception))
        self.assertEqual(before, self.progress_file().read_bytes())

    def test_unknown_guide_and_action_have_stable_codes(self):
        with self.assertRaises(Exception) as raised:
            vibe_setup.set_card("gibtsnicht", "wait", paths=self.paths)
        self.assertEqual("unknown_guide", _error_code(raised.exception))

        with self.assertRaises(Exception) as raised:
            vibe_setup.set_card("provider", "gibtsnicht", paths=self.paths)
        self.assertEqual("unknown_action", _error_code(raised.exception))


if __name__ == "__main__":
    unittest.main()
