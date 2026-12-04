"""Referenzdatei und klassische UI des UI-Style-Guides.

Aufruf: python3 -m unittest tests.unit.test_ui_style_reference -v

Der Style-Guide wird als ``docs/style.html`` unverändert aus dem Ticket
abgelegt. Die klassische Oberfläche darf vom Restyling der neuen Oberfläche
nicht berührt werden; ihre Dateien werden bytegenau gegen den Ausgangsstand
des Pakets gehalten. Die visuellen Verträge der neuen Oberfläche selbst
prüft ``tests.browser.test_new_ui_style_screenshots`` an gerenderten
Screenshots.
"""
import hashlib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REFERENCE = REPO / "docs" / "style.html"

# SHA-256 des zugelieferten Quelltexts (Ticketbeschreibung, Abschnitt
# „Code:“), ohne führende/nachfolgende Leerzeilen. Zeilenende-Unterschiede
# werden vor dem Hash normalisiert.
REFERENCE_SHA256 = "fe915d3cadf84e8319c44acb7701abb62e9836d1be4e76fd0b1c064c32cc8e21"
TITLE = "Vibe UI Style Guide — Precise Frames × Technical Density"

# Bytegenaue Ausgangsstände der klassischen UI im GH-149-Modul-Layout:
# classic.html plus alle app*.js-Module; styles.css bleibt unverändert.
CLASSIC_BASELINE_SHA256 = {
    "bin/web/classic.html": "e69ed641c59d3b7a3c6a98984189351f2e80bfc3653db6c35abdb567350c9ffc",
    "bin/web/styles.css": "daac654a2a524dd49561ba2580419bad6209ed8646670e993409b88f5cb0bb1e",
    "bin/web/app-api.js": "dbdd27b3ba5cc5138c19416ea2c2419e6c523c1110e403bc01d682697e7a4a8f",
    "bin/web/app-core.js": "fc66e1d1654fa3db9dd4b1646617ee479cad3b83c8db8d943898ac2f333200d6",
    "bin/web/app-router.js": "5709e4161d5b492bbd3f6859feb247fb66ecb5f7e18f93e0568ed6d0f43b1960",
    "bin/web/app-shell.js": "3087d3e64cc0ac54e860ce77603a7d747579099f289a0bb35f9a4378d43f8269",
    "bin/web/app-state.js": "301d50cf3fe21ad0f76744c087a439b54b558c25b8a78d879bf6f442e92f4ee1",
    "bin/web/app-ui.js": "c78ae531dcb7b5f7441cc851cadb430740096f9d97c0baea106289a5193244b4",
    "bin/web/app-views.js": "c42993b17807db7b7813db109dfbce54288f4624c3f430bb3cbd1fa8496ebec8",
    "bin/web/app.js": "11ea507ec0409b8768cf37bf0345a83d264ee20e5e819ec5c76ba255cb8198a5",
}


class StyleReferenceFileTest(unittest.TestCase):
    """Die zugelieferte Referenz liegt unverändert in der Dokumentation."""

    def test_reference_style_file_exists(self):
        self.assertTrue(REFERENCE.is_file(),
                        "docs/style.html fehlt als Referenzdatei")

    def test_reference_style_file_matches_supplied_source(self):
        self.assertTrue(REFERENCE.is_file(),
                        "docs/style.html fehlt als Referenzdatei")
        text = REFERENCE.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        self.assertEqual(REFERENCE_SHA256, digest,
                         "docs/style.html ist nicht der zugelieferte Quelltext")
        self.assertIn(TITLE, text)


class ClassicUiUntouchedTest(unittest.TestCase):
    """Das Restyling darf die klassische Oberfläche nicht verändern."""

    def test_classic_assets_are_byte_identical_to_baseline(self):
        for relpath, expected in CLASSIC_BASELINE_SHA256.items():
            with self.subTest(path=relpath):
                path = REPO / relpath
                self.assertTrue(path.is_file(), relpath + " fehlt")
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
                self.assertEqual(expected, actual,
                                 relpath + " wurde verändert")


if __name__ == "__main__":
    unittest.main()
