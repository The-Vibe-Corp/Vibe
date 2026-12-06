"""Referenzdatei des UI-Style-Guides.

Aufruf: python3 -m unittest tests.unit.test_ui_style_reference -v

Der Style-Guide wird als ``docs/style.html`` unverändert aus dem Ticket
abgelegt. Die visuellen Verträge der Oberfläche selbst prüft
``tests.browser.test_new_ui_style_screenshots`` an gerenderten Screenshots.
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


if __name__ == "__main__":
    unittest.main()
