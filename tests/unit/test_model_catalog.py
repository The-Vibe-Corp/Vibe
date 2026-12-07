"""Tests für den versionierten Modellkatalog (V-011).

Der Katalog ``data/models.json`` ist die einzige Quelle für Modell-Fakten,
Preise und Einschätzungen im Dashboard und in der CLI. Diese Tests sichern:

* jede nicht triviale Angabe braucht Quelle und Datum,
* unbekannte Werte sind ausdrücklich erlaubt und brauchen keine Quelle,
* Fakten und Einschätzungen sind getrennt,
* unbestätigte Modell-IDs und veraltete Preise werden gemeldet,
* Währung, Einheit, Tarife und Gültigkeitsdatum sind Pflicht,
* der ausgelieferte Katalog ist selbst fehlerfrei und übernimmt keine
  ungeprüften Altpreise,
* der alte lokale Katalog (Schema 1) wird lesbar, aber als Altbestand markiert,
* entfernte und unbekannte Modelle werden gegen die aktuelle Modellliste
  abgeglichen,
* die CLI zeigt Quelle und Datum.

Alle Tests arbeiten ohne Netzwerk und ohne Modellaufrufe.
"""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
BIN = REPO / "bin"
SRC = REPO / "src"
PKG = SRC / "vibe"
MODULE = PKG / "vibe_models.py"
CLI = BIN / "vibe"
SHIPPED = REPO / "data" / "models.json"
HEUTE = date(2026, 10, 30)

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tests.unit import tty_support  # noqa: E402


def load_module(path, name):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def assertion(value, art="fakt", quelle="models.dev", datum="2026-10-30"):
    node = {"wert": value, "art": art}
    if quelle is not None:
        node["quelle"] = quelle
    if datum is not None:
        node["datum"] = datum
    return node


def entry(model_id="opencode/test-free"):
    return {
        "id": model_id,
        "name": "Test Free",
        "anbieter": "OpenCode Zen",
        "id_status": "bestaetigt",
        "id_beleg": {"quelle": "opencode models --standalone, opencode 2.2.2",
                     "datum": "2026-10-30"},
        "preis": {
            "status": "kostenlos",
            "waehrung": "USD",
            "einheit": "1 Mio. Tokens",
            "stand": "2026-10-30",
            "quelle": "models.dev, Anbieter opencode",
            "tarife": {"eingabe": 0, "ausgabe": 0, "cache_lesen": 0},
        },
        "fakten": {
            "kontext": assertion("200000 Token"),
            "bild": assertion("nein"),
            "daten": assertion("unbekannt"),
        },
        "einschaetzungen": {
            "tempo": assertion("schnell", art="einschaetzung",
                               quelle="Altkatalog 2026-10-25", datum="2026-10-25"),
            "staerken": [{"text": "Schnell im Test", "art": "messung",
                          "quelle": "bigiron.cc-Test 2026-10-19", "datum": "2026-10-19"}],
            "schwaechen": [],
        },
    }


def catalog(*models):
    return {
        "schema": 2,
        "version": "1.0",
        "stand": "2026-10-30",
        "waehrung": "USD",
        "einheit": "1 Mio. Tokens",
        "hinweis": "Testkatalog",
        "modelle": list(models) or [entry()],
        "nicht_uebernommen": [],
    }


def codes(findings):
    return {finding["code"] for finding in findings}


class ModelCatalogValidationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.models = load_module(MODULE, "vibe_models")

    def validate(self, data, **kwargs):
        kwargs.setdefault("heute", HEUTE)
        return self.models.validate(data, **kwargs)

    def test_valid_catalog_has_no_findings(self):
        self.assertEqual(self.validate(catalog()), [])

    def test_missing_source_is_reported(self):
        data = catalog()
        data["modelle"][0]["fakten"]["kontext"] = assertion(
            "200000 Token", quelle=None)
        self.assertIn("quelle_fehlt", codes(self.validate(data)))

    def test_missing_date_is_reported(self):
        data = catalog()
        data["modelle"][0]["einschaetzungen"]["tempo"] = assertion(
            "schnell", art="einschaetzung", datum=None)
        self.assertIn("datum_fehlt", codes(self.validate(data)))

    def test_invalid_date_is_reported(self):
        data = catalog()
        data["modelle"][0]["fakten"]["kontext"]["datum"] = "gestern"
        self.assertIn("datum_ungueltig", codes(self.validate(data)))

    def test_unknown_values_are_allowed_without_source(self):
        data = catalog()
        data["modelle"][0]["fakten"]["kontext"] = {"wert": "unbekannt"}
        data["modelle"][0]["fakten"]["bild"] = {"wert": "unklar"}
        data["modelle"][0]["einschaetzungen"]["tempo"] = {"wert": "keine Daten"}
        self.assertEqual(self.validate(data), [])

    def test_facts_and_assessments_must_stay_separated(self):
        data = catalog()
        data["modelle"][0]["fakten"]["kontext"]["art"] = "einschaetzung"
        data["modelle"][0]["einschaetzungen"]["tempo"]["art"] = "fakt"
        found = codes(self.validate(data))
        self.assertIn("art_falsch", found)

    def test_unknown_art_is_reported(self):
        data = catalog()
        data["modelle"][0]["fakten"]["kontext"]["art"] = "gefuehl"
        self.assertIn("art_ungueltig", codes(self.validate(data)))

    def test_outdated_price_is_reported(self):
        data = catalog()
        data["modelle"][0]["preis"]["stand"] = "2025-01-01"
        self.assertIn("preis_veraltet", codes(self.validate(data)))

    def test_price_without_currency_or_unit_is_reported(self):
        data = catalog()
        data["modelle"][0]["preis"].pop("waehrung")
        data["modelle"][0]["preis"].pop("einheit")
        found = codes(self.validate(data))
        self.assertIn("waehrung_fehlt", found)
        self.assertIn("einheit_fehlt", found)

    def test_known_price_requires_validity_date_and_source(self):
        data = catalog()
        data["modelle"][0]["preis"].update({
            "status": "bekannt", "stand": None, "quelle": "",
            "tarife": {"eingabe": 0.15, "ausgabe": 0.5}})
        found = codes(self.validate(data))
        self.assertIn("preis_beleg_fehlt", found)

    def test_free_price_requires_separate_tariffs(self):
        # "kostenlos" ist ein Preisstatus, keine Erlaubnis, die Tarife
        # wegzulassen: Eingabe und Ausgabe muessen getrennt belegt sein.
        data = catalog()
        data["modelle"][0]["preis"] = {
            "status": "kostenlos", "waehrung": "USD",
            "einheit": "1 Mio. Tokens", "stand": "2026-10-30",
            "quelle": "models.dev, Anbieter opencode",
        }
        found = codes(self.validate(data))
        self.assertIn("tarif_ungueltig", found)
        data["modelle"][0]["preis"]["tarife"] = {"eingabe": 0, "ausgabe": 0}
        self.assertEqual(self.validate(data), [])

    def test_cache_write_tariff_is_checked_even_when_cache_read_exists(self):
        # Getrennte Cachepreise: ein ungueltiger Schreibtarif darf nicht
        # deshalb durchrutschen, weil ein Lesetarif vorhanden ist.
        data = catalog()
        data["modelle"][0]["preis"]["status"] = "bekannt"
        data["modelle"][0]["preis"]["tarife"] = {
            "eingabe": 0.15, "ausgabe": 0.5,
            "cache_lesen": 0.03, "cache_schreiben": "n/a",
        }
        found = codes(self.validate(data))
        self.assertIn("tarif_ungueltig", found)
        data["modelle"][0]["preis"]["tarife"]["cache_schreiben"] = 0.05
        self.assertEqual(self.validate(data), [])

    def test_price_tiers_are_checked_individually(self):
        data = catalog()
        data["modelle"][0]["preis"]["status"] = "bekannt"
        data["modelle"][0]["preis"]["tarife"] = {
            "eingabe": 2.0, "ausgabe": 10.0,
            "staffeln": [{"ab_kontext": 272000, "eingabe": 5.0, "ausgabe": 22.5}],
            "cache_lesen": 0.5,
        }
        self.assertEqual(self.validate(data), [])
        data["modelle"][0]["preis"]["tarife"]["staffeln"][0].pop("ab_kontext")
        self.assertIn("tarif_ungueltig", codes(self.validate(data)))

    def test_unverified_model_id_is_reported(self):
        data = catalog()
        data["modelle"][0]["id_status"] = "unbestaetigt"
        self.assertIn("unbestaetigte_id", codes(self.validate(data)))

    def test_id_evidence_is_required(self):
        data = catalog()
        data["modelle"][0].pop("id_beleg")
        self.assertIn("id_beleg_fehlt", codes(self.validate(data)))

    def test_removed_model_requires_own_date_and_source(self):
        data = catalog()
        data["modelle"][0]["id_status"] = "entfernt"
        data["modelle"][0].pop("id_beleg")
        self.assertIn("entfernt_beleg_fehlt", codes(self.validate(data)))
        data["modelle"][0]["entfernt_am"] = "2026-10-30"
        data["modelle"][0]["entfernt_quelle"] = "opencode models --standalone"
        self.assertEqual(self.validate(data), [])

    def test_removed_model_is_reported_against_current_list(self):
        data = catalog(entry("opencode/weg"))
        found = codes(self.validate(data, aktuell=["opencode/da"]))
        self.assertIn("modell_entfernt", found)
        self.assertIn("modell_unbekannt", found)

    def test_duplicate_ids_are_reported(self):
        data = catalog(entry("opencode/doppelt"), entry("opencode/doppelt"))
        self.assertIn("doppelte_id", codes(self.validate(data)))

    def test_legacy_catalog_is_readable_but_marked(self):
        legacy = {
            "stand": "2026-10-25",
            "hinweis": "Altbestand",
            "models": [{
                "id": "opencode/alt-free", "name": "Alt", "lab": "Test",
                "preis": "kostenlos", "ctx": "1 Mio.", "tempo": "schnell",
                "aufwand": "gering", "daten": "gut", "daten_text": "kein Training",
                "vision": "ja", "coder": "geeignet", "reviewer": "bedingt",
                "staerken": ["schnell"], "schwaechen": ["keine Messung"],
                "quellen": "Altkatalog",
            }],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            path.write_text(json.dumps(legacy), encoding="utf-8")
            view = self.models.load(str(path))
        self.assertTrue(view["legacy"])
        self.assertIn("altkatalog", codes(view["findings"]))
        model = view["models"][0]
        self.assertEqual(model["id"], "opencode/alt-free")
        self.assertEqual(model["id_status"], "unbestaetigt")
        # Der kostenlose Status bleibt aus Kompatibilitätsgründen erhalten;
        # alle nicht-trivialen Altangaben tragen Quelle und Datum.
        self.assertEqual(model["preis"]["status"], "kostenlos")
        self.assertEqual(model["fakten"]["kontext"]["datum"], "2026-10-25")
        self.assertEqual(model["einschaetzungen"]["tempo"]["art"], "altbestand")

    def test_legacy_paid_price_is_not_adopted(self):
        legacy = {"stand": "2026-10-25", "models": [{
            "id": "opencode/alt-paid", "preis": "$1,40 / $4,40"}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            path.write_text(json.dumps(legacy), encoding="utf-8")
            view = self.models.load(str(path))
        price = view["models"][0]["preis"]
        self.assertEqual(price["status"], "unbekannt")
        self.assertNotIn("1,40", json.dumps(price, ensure_ascii=False))

    def test_price_text_contains_currency_and_unit(self):
        preis = dict(entry()["preis"])
        preis["status"] = "bekannt"
        preis["tarife"] = {"eingabe": 0.15, "ausgabe": 0.5}
        text = self.models.price_text(preis)
        self.assertIn("USD", text)
        self.assertIn("1 Mio. Tokens", text)
        self.assertIn("0,15", text)
        self.assertIn("0,50", text)

    def test_unknown_price_text_is_explicit(self):
        self.assertEqual(
            self.models.price_text({"status": "unbekannt"}), "unbekannt")

    def test_assertion_text_marks_unknown(self):
        self.assertEqual(
            self.models.assertion_text({"wert": "unbekannt"}), "unbekannt")
        self.assertEqual(
            self.models.assertion_text({"wert": "schnell"}), "schnell")


class ShippedCatalogTest(unittest.TestCase):
    """Der ausgelieferte Katalog muss selbst alle Regeln erfüllen."""

    @classmethod
    def setUpClass(cls):
        cls.models = load_module(MODULE, "vibe_models")
        cls.raw = json.loads(SHIPPED.read_text(encoding="utf-8"))
        cls.view = cls.models.load(str(SHIPPED))

    def test_catalog_uses_versioned_schema(self):
        self.assertEqual(self.raw["schema"], 2)
        self.assertTrue(self.raw.get("version"))
        self.assertRegex(self.raw.get("stand", ""), r"^\d{4}-\d{2}-\d{2}$")

    def test_catalog_matches_its_own_rules(self):
        self.assertEqual(self.models.validate(self.raw, heute=HEUTE), [])

    def test_every_model_has_evidence_for_id_and_price(self):
        for model in self.raw["modelle"]:
            self.assertIn(model["id_status"], ("bestaetigt", "entfernt"))
            self.assertTrue(model["id_beleg"]["quelle"])
            self.assertTrue(model["id_beleg"]["datum"])
            price = model["preis"]
            self.assertIn(price["status"], ("kostenlos", "bekannt", "unbekannt"))
            if price["status"] == "unbekannt":
                self.assertTrue(price.get("grund"))
            else:
                self.assertEqual(price["waehrung"], "USD")
                self.assertEqual(price["einheit"], "1 Mio. Tokens")
                self.assertTrue(price["quelle"])
                self.assertTrue(price["stand"])

    def test_legacy_paid_ids_are_not_adopted(self):
        ids = {model["id"] for model in self.raw["modelle"]}
        # Diese IDs standen im Altkatalog, sind aber am Prüftag nicht in
        # ``opencode models --standalone`` erschienen.
        for legacy_id in ("opencode/glm-5.3", "opencode/deepseek-v4-pro",
                          "opencode/claude-sonnet-5-5",
                          "opencode/nemotron-3-ultra-free"):
            self.assertNotIn(legacy_id, ids)
            self.assertIn(legacy_id, json.dumps(
                self.raw["nicht_uebernommen"], ensure_ascii=False))

    def test_no_legacy_price_strings_are_used_as_facts(self):
        text = json.dumps(self.raw["modelle"], ensure_ascii=False)
        for legacy_price in ("$1,40", "$4,40", "$0,30", "$1,20", "$2,00"):
            self.assertNotIn(legacy_price, text)

    def test_catalog_contains_only_confirmed_models(self):
        for model in self.raw["modelle"]:
            self.assertEqual(model["id_status"], "bestaetigt")
            self.assertTrue(model["id"].startswith("opencode/"))

    def test_catalog_names_unknown_data_terms_explicitly(self):
        # Datenschutzbedingungen stammen aus dem Altbestand und sind als
        # solche mit Quelle und Datum markiert.
        model = self.raw["modelle"][0]
        daten = model["fakten"]["daten"]
        self.assertEqual(daten["art"], "altbestand")
        self.assertTrue(daten["quelle"])
        self.assertTrue(daten["datum"])


# Byte-Snapshots von ``vibe models <id>`` mit dem festen Testkatalog. Die
# Erwartung ist das Verhalten vor der Auslagerung aus ``vibe_core``; ANSI-Codes
# (1 = fett, 2 = gedimmt) erscheinen nur auf einem TTY.
MODEL_DETAIL_PLAIN = (
    "Test Free  opencode/test-free\n"
    "Anbieter: OpenCode Zen | ID-Status: bestaetigt\n"
    "  ID-Beleg: opencode models --standalone, opencode 2.2.2 (2026-10-30)\n"
    "Preis: kostenlos (Eingabe 0,00 / Ausgabe 0,00 USD je 1 Mio. Tokens)"
    " | Quelle: models.dev, Anbieter opencode | Stand: 2026-10-30\n"
    "Fakten:\n"
    "  kontext: 200000 Token [fakt] Quelle: models.dev, Datum: 2026-10-30\n"
    "  bild: nein [fakt] Quelle: models.dev, Datum: 2026-10-30\n"
    "  daten: unbekannt\n"
    "Einschätzungen:\n"
    "  tempo: schnell [einschaetzung] Quelle: Altkatalog 2026-10-25,"
    " Datum: 2026-10-25\n"
    "Stärken:\n"
    "  - Schnell im Test [messung] Quelle: bigiron.cc-Test 2026-10-19,"
    " Datum: 2026-10-19\n"
    "Schwächen:\n"
    "  keine Angaben\n"
).encode()

MODEL_DETAIL_TTY = (
    "\033[1mTest Free\033[0m  \033[2mopencode/test-free\033[0m\n"
    "Anbieter: OpenCode Zen | ID-Status: bestaetigt\n"
    "\033[2m  ID-Beleg: opencode models --standalone, opencode 2.2.2"
    " (2026-10-30)\033[0m\n"
    "Preis: kostenlos (Eingabe 0,00 / Ausgabe 0,00 USD je 1 Mio. Tokens)"
    " | Quelle: models.dev, Anbieter opencode | Stand: 2026-10-30\n"
    "Fakten:\n"
    "  kontext: 200000 Token [fakt] Quelle: models.dev, Datum: 2026-10-30\n"
    "  bild: nein [fakt] Quelle: models.dev, Datum: 2026-10-30\n"
    "  daten: unbekannt\n"
    "Einschätzungen:\n"
    "  tempo: schnell [einschaetzung] Quelle: Altkatalog 2026-10-25,"
    " Datum: 2026-10-25\n"
    "Stärken:\n"
    "  - Schnell im Test [messung] Quelle: bigiron.cc-Test 2026-10-19,"
    " Datum: 2026-10-19\n"
    "Schwächen:\n"
    "  keine Angaben\n"
).encode()


class CatalogCliTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.models = load_module(MODULE, "vibe_models")

    def cli_env(self, root):
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("SANDBOX"):
                env.pop(key, None)
        env.update({
            "VIBE": str(root),
            "VIBE_STATE": str(Path(root) / "_toolchain"),
            "VIBE_NO_CONTAINER": "1",
            "HOME": str(Path(root) / "home"),
            "PATH": "/usr/bin:/bin",
        })
        return env

    def write_catalog(self, root):
        (root / "_toolchain").mkdir()
        (root / "_toolchain" / "models.json").write_text(
            json.dumps(catalog(), ensure_ascii=False), encoding="utf-8")

    def run_cli(self, root, *args):
        return subprocess.run(
            [sys.executable, str(CLI), "models", *args],
            env=self.cli_env(root), text=True, capture_output=True, timeout=60)

    def run_cli_bytes(self, root, *args):
        return subprocess.run(
            [sys.executable, str(CLI), "models", *args],
            env=self.cli_env(root), capture_output=True, timeout=60)

    def run_cli_tty(self, root, *args):
        return tty_support.run_in_pty(
            [sys.executable, str(CLI), "models", *args],
            self.cli_env(root), root)

    def test_detail_output_without_tty_is_byte_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_catalog(root)
            result = self.run_cli_bytes(root, "opencode/test-free")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(b"", result.stderr)
        self.assertEqual(MODEL_DETAIL_PLAIN, result.stdout)

    def test_detail_output_with_tty_keeps_text_and_adds_ansi(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_catalog(root)
            code, output = self.run_cli_tty(root, "opencode/test-free")
        self.assertEqual(code, 0, output)
        self.assertEqual(MODEL_DETAIL_TTY, output)

    def test_cli_lists_sources_and_dates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "_toolchain").mkdir()
            (root / "_toolchain" / "models.json").write_text(
                json.dumps(catalog(), ensure_ascii=False), encoding="utf-8")
            result = self.run_cli(root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("opencode/test-free", result.stdout)
        self.assertIn("2026-10-30", result.stdout)
        self.assertIn("models.dev", result.stdout)

    def test_cli_detail_shows_facts_and_assessments_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "_toolchain").mkdir()
            (root / "_toolchain" / "models.json").write_text(
                json.dumps(catalog(), ensure_ascii=False), encoding="utf-8")
            result = self.run_cli(root, "opencode/test-free")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Fakten", result.stdout)
        self.assertIn("Einschätzungen", result.stdout)
        self.assertIn("Altkatalog 2026-10-25", result.stdout)
        self.assertIn("bigiron.cc-Test 2026-10-19", result.stdout)

    def test_cli_marks_missing_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_cli(Path(tmp))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("kein modellkatalog", result.stdout.lower())


class ModelDetailDataTest(unittest.TestCase):
    """Modelldetails als reine Daten, getrennt von der Ausgabe (GH-230)."""

    @classmethod
    def setUpClass(cls):
        cls.models = load_module(MODULE, "vibe_models_detail_data")

    def model(self):
        return self.models.view(catalog())["models"][0]

    def test_model_value_returns_the_visible_fact_and_assessment(self):
        model = self.model()
        self.assertEqual(
            "200000 Token",
            self.models.model_value(model, "fakten", "kontext"))
        self.assertEqual(
            "schnell",
            self.models.model_value(model, "einschaetzungen", "tempo"))

    def test_model_value_names_missing_and_unknown_values(self):
        model = self.model()
        self.assertEqual(
            "unbekannt", self.models.model_value(model, "fakten", "daten"))
        self.assertEqual(
            "unbekannt", self.models.model_value(model, "fakten", "fehlt"))
        self.assertEqual(
            "unbekannt", self.models.model_value(model, "fehlt", "x"))

    def test_model_sources_fall_back_to_the_evidence_of_each_assertion(self):
        info = self.models.view(catalog())
        self.assertEqual(
            [("models.dev", "2026-10-30"),
             ("Altkatalog 2026-10-25", "2026-10-25")],
            self.models.model_sources(info))

    def test_model_sources_prefer_the_catalog_header_and_deduplicate(self):
        info = {
            "quellen": [
                {"name": "models.dev", "datum": "2026-10-30"},
                {"name": "models.dev", "datum": "2026-10-30"},
                {"name": "Anbieter", "datum": "2026-10-29"},
                {"datum": "2026-10-28"},
                "kein objekt",
            ],
            "models": [self.model()],
        }
        self.assertEqual(
            [("models.dev", "2026-10-30"), ("Anbieter", "2026-10-29")],
            self.models.model_sources(info))

    def test_model_sources_are_empty_without_evidence(self):
        info = {"models": [{"fakten": {"kontext": {"wert": "unbekannt"}},
                            "einschaetzungen": {}}]}
        self.assertEqual([], self.models.model_sources(info))

    def test_model_detail_lines_render_facts_and_assessments_separately(self):
        self.assertEqual(
            [
                "Test Free  opencode/test-free",
                "Anbieter: OpenCode Zen | ID-Status: bestaetigt",
                "  ID-Beleg: opencode models --standalone, opencode 2.2.2"
                " (2026-10-30)",
                "Preis: kostenlos (Eingabe 0,00 / Ausgabe 0,00 USD je 1 Mio."
                " Tokens) | Quelle: models.dev, Anbieter opencode"
                " | Stand: 2026-10-30",
                "Fakten:",
                "  kontext: 200000 Token [fakt] Quelle: models.dev,"
                " Datum: 2026-10-30",
                "  bild: nein [fakt] Quelle: models.dev, Datum: 2026-10-30",
                "  daten: unbekannt",
                "Einschätzungen:",
                "  tempo: schnell [einschaetzung] Quelle: Altkatalog 2026-10-25,"
                " Datum: 2026-10-25",
                "Stärken:",
                "  - Schnell im Test [messung] Quelle: bigiron.cc-Test"
                " 2026-10-19, Datum: 2026-10-19",
                "Schwächen:",
                "  keine Angaben",
            ],
            self.models.model_detail_lines(self.model()),
        )

    def test_model_detail_lines_contain_no_ansi_escapes(self):
        lines = self.models.model_detail_lines(self.model())
        self.assertTrue(lines)
        for line in lines:
            self.assertNotIn("\033", line)

    def test_model_detail_lines_name_unknown_price_and_empty_lists(self):
        model = {
            "id": "opencode/minimal",
            "name": "Minimal",
            "anbieter": "",
            "id_status": "",
            "id_beleg": {},
            "preis": {"status": "unbekannt", "grund": "kein Preis im Katalog"},
            "fakten": {},
            "einschaetzungen": {},
            "staerken": [],
            "schwaechen": [],
        }
        self.assertEqual(
            [
                "Minimal  opencode/minimal",
                "Anbieter: unbekannt | ID-Status: unbekannt",
                "Preis: unbekannt | Grund: kein Preis im Katalog",
                "Fakten:",
                "Einschätzungen:",
                "Stärken:",
                "  keine Angaben",
                "Schwächen:",
                "  keine Angaben",
            ],
            self.models.model_detail_lines(model),
        )


# ---------------------------------------------------------------------------
# GH-130: models.dev laden und Harness-IDs mit Details abgleichen
# ---------------------------------------------------------------------------

# Antwortkörper im Format von https://models.dev/api.json. Zwei Anbieter mit
# überlappenden Modell-IDs, damit sowohl exakte Treffer als auch die eindeutige
# Anbieter-Zuordnung geprüft werden können.
MODELS_DEV_ANTWORT = {
    "openai": {
        "name": "OpenAI",
        "models": {
            "gpt-x": {
                "name": "GPT X",
                "limit": {"context": 200000, "output": 8192},
                "modalities": {"input": ["text", "image"], "output": ["text"]},
                "release_date": "2026-01-15",
                "last_updated": "2026-02-01",
                "status": "stable",
                "cost": {"input": 0.15, "output": 0.6},
            },
            "gpt-mini": {
                "name": "GPT Mini",
                "limit": {"context": 16000},
            },
        },
    },
    "anthropic": {
        "name": "Anthropic",
        "models": {
            "claude-y": {"name": "Claude Y", "limit": {"context": 100000}},
        },
    },
}


class ModelsDevLoadTest(unittest.TestCase):
    """``load_models_dev``: url, Fetcher, Fehler — alles ohne Netzwerk."""

    @classmethod
    def setUpClass(cls):
        cls.models = load_module(MODULE, "vibe_models_gh130_load")

    def fetcher(self, body):
        calls = []

        def fetch(url, timeout):
            calls.append((url, timeout))
            if isinstance(body, Exception):
                raise body
            return body if isinstance(body, bytes) else body.encode("utf-8")

        return fetch, calls

    def test_fetcher_bytes_become_providers_and_url_timeout_are_passed(self):
        fetch, calls = self.fetcher(json.dumps(MODELS_DEV_ANTWORT))

        result = self.models.load_models_dev(
            url="https://example.invalid/api.json", timeout=7, fetcher=fetch)

        self.assertTrue(result["ok"], str(result))
        self.assertEqual("", result["error"])
        self.assertEqual(MODELS_DEV_ANTWORT, result["providers"])
        self.assertEqual([("https://example.invalid/api.json", 7)], calls)

    def test_default_url_and_environment_override(self):
        fetch, calls = self.fetcher("{}")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.models.load_models_dev(fetcher=fetch)
        self.assertEqual("https://models.dev/api.json", calls[-1][0])

        with mock.patch.dict(os.environ,
                             {"VIBE_MODELS_DEV_URL": "https://test.local/api.json"}):
            self.models.load_models_dev(fetcher=fetch)
        self.assertEqual("https://test.local/api.json", calls[-1][0],
                         "VIBE_MODELS_DEV_URL ersetzt die Standard-URL")

    def test_local_file_url_needs_no_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "api.json"
            path.write_text(json.dumps(MODELS_DEV_ANTWORT), encoding="utf-8")
            with mock.patch.dict(os.environ, {"VIBE_MODELS_DEV_URL": path.as_uri()}):
                result = self.models.load_models_dev(timeout=1)

        self.assertTrue(result["ok"], str(result))
        self.assertEqual(set(MODELS_DEV_ANTWORT), set(result["providers"]))

    def test_invalid_json_is_reported_without_raising(self):
        fetch, _calls = self.fetcher("{kein json")

        result = self.models.load_models_dev(fetcher=fetch)

        self.assertFalse(result["ok"])
        self.assertEqual({}, result["providers"])
        self.assertTrue(result["error"], "Ungültiges JSON nennt einen Fehler")

    def test_unexpected_shape_is_reported_without_raising(self):
        for body in ("[]", '"text"', '{"providers": 42}'):
            with self.subTest(body=body):
                fetch, _calls = self.fetcher(body)
                result = self.models.load_models_dev(fetcher=fetch)
                self.assertFalse(result["ok"], body)
                self.assertEqual({}, result["providers"])
                self.assertTrue(result["error"])

    def test_fetch_errors_are_collected_instead_of_raised(self):
        for error in (OSError("kein Netz"), TimeoutError("zu langsam")):
            with self.subTest(error=error):
                fetch, _calls = self.fetcher(error)
                result = self.models.load_models_dev(fetcher=fetch)
                self.assertFalse(result["ok"])
                self.assertEqual({}, result["providers"])
                self.assertIn(str(error), result["error"])

    def test_default_urllib_path_sends_request_with_user_agent_and_timeout(self):
        """models.dev liefert ohne User-Agent HTTP 403; der Standardpfad muss
        deshalb ein ``Request``-Objekt mit gesetztem User-Agent übergeben."""
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(
            MODELS_DEV_ANTWORT).encode("utf-8")
        response.__exit__.return_value = False

        with mock.patch.object(urllib.request, "urlopen",
                               return_value=response) as urlopen:
            result = self.models.load_models_dev(
                url="https://example.invalid/api.json", timeout=7)

        self.assertTrue(result["ok"], str(result))
        self.assertEqual(1, urlopen.call_count)
        args, kwargs = urlopen.call_args
        self.assertEqual(1, len(args),
                         f"urlopen erhält genau ein Zielobjekt, bekam {args!r}")
        request = args[0]
        self.assertIsInstance(request, urllib.request.Request,
                              "Standardpfad übergibt ein urllib Request statt einer URL")
        headers = {name.lower(): value for name, value in request.header_items()}
        user_agent = (headers.get("user-agent") or "").strip()
        self.assertTrue(user_agent, "Request trägt einen nichtleeren User-Agent")
        self.assertEqual(7, kwargs.get("timeout"),
                         "Zeitlimit wird an urlopen weitergegeben")

    def test_http_error_is_collected_instead_of_raised(self):
        error = urllib.error.HTTPError(
            "https://example.invalid/api.json", 403, "Forbidden", {}, None)

        with mock.patch.object(urllib.request, "urlopen", side_effect=error):
            result = self.models.load_models_dev(
                url="https://example.invalid/api.json", timeout=5)

        self.assertFalse(result["ok"])
        self.assertEqual({}, result["providers"])
        self.assertIn("403", result["error"])


class ModelsDevMatchTest(unittest.TestCase):
    """``match_models_dev``: Treffer, Eindeutigkeit und echte Feldwerte."""

    @classmethod
    def setUpClass(cls):
        cls.models = load_module(MODULE, "vibe_models_gh130_match")

    def test_exact_provider_model_match_populates_all_detail_fields(self):
        today = date.today().isoformat()

        result = self.models.match_models_dev(
            MODELS_DEV_ANTWORT, ["openai/gpt-x"])

        self.assertEqual([], result["unmatched"])
        detail = result["details"]["openai/gpt-x"]
        self.assertEqual("GPT X", detail["name"])
        self.assertEqual("openai", detail["anbieter"])
        self.assertIn("200000", str(detail["kontext"]).replace(".", ""))
        self.assertIn("8192", str(detail["max_output"]).replace(".", ""))
        self.assertTrue(detail["bild"], "models.dev meldet Bild-Eingabe")
        self.assertEqual("2026-01-15", detail["veroeffentlicht"])
        self.assertEqual("2026-02-01", detail["aktualisiert"])
        self.assertEqual("stable", detail["status"])
        preis = detail["preis"]
        for key in ("status", "text", "quelle", "stand"):
            self.assertIn(key, preis)
        self.assertEqual("models.dev", preis["quelle"])
        self.assertRegex(preis["stand"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertTrue(preis["text"], "Ein Preis mit Tarif hat einen Text")
        self.assertTrue(preis["status"], "Ein Preis mit Tarif hat einen Status")
        self.assertIn("200000", str(detail["fakten"]["kontext"]["wert"]).replace(".", ""))
        for field, fact in detail["fakten"].items():
            with self.subTest(field=field):
                self.assertEqual("fakt", fact["art"])
                self.assertEqual("models.dev", fact["quelle"])
                self.assertEqual(today, fact["datum"])
        self.assertEqual({"name": "models.dev", "datum": today},
                         detail["quelldaten"])

    def test_unique_provider_is_used_when_only_model_id_is_given(self):
        result = self.models.match_models_dev(
            MODELS_DEV_ANTWORT, ["claude-y"])

        self.assertEqual([], result["unmatched"])
        self.assertEqual("anthropic", result["details"]["claude-y"]["anbieter"])
        self.assertEqual("Claude Y", result["details"]["claude-y"]["name"])

    def test_missing_fields_are_not_invented(self):
        result = self.models.match_models_dev(
            MODELS_DEV_ANTWORT, ["openai/gpt-mini"])

        detail = result["details"]["openai/gpt-mini"]
        self.assertFalse(detail["bild"], "Ohne modalities bleibt bild=false")
        self.assertIn(str(detail.get("veroeffentlicht", "")), ("", "None"))
        self.assertIn(str(detail.get("aktualisiert", "")), ("", "None"))
        self.assertEqual("bekannt", detail["status"])
        self.assertIn("preis", detail)

    def test_unknown_ids_are_reported_as_unmatched(self):
        result = self.models.match_models_dev(
            MODELS_DEV_ANTWORT,
            ["openai/gpt-x", "openai/gibts-nicht", "unbekannt/irgendwas"])

        self.assertEqual(["openai/gibts-nicht", "unbekannt/irgendwas"],
                         result["unmatched"])
        self.assertEqual(["openai/gpt-x"], list(result["details"]))


if __name__ == "__main__":
    unittest.main()
