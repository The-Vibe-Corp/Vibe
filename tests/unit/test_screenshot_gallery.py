"""Screenshot gallery: English UI contract for the documentation captures.

Feature-oriented contract for ``docs/SCREENSHOTS.md`` and the Markdown pages
that embed the same gallery PNGs. The images are real captures of the running
dashboard; this module covers the textual/asset contract that can be checked
without brittle OCR or hard-coded pixel hashes:

* captions and alt text no longer name German UI labels;
* the gallery no longer claims the interface is shown in German;
* every gallery PNG exists and is a valid, non-trivial image;
* every embedded gallery image link resolves.

The visual content of the PNGs (English labels, light/dark palette, populated
demo data) is verified separately by visual inspection; it is deliberately
not encoded as OCR or a pixel hash here.
"""

import re
import struct
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GALLERY_DOC = REPO / "docs" / "SCREENSHOTS.md"
SCREENSHOTS_DIR = REPO / "docs" / "screenshots"

# The ten captures shipped with the gallery.
EXPECTED_IMAGES = (
    "dashboard-light.png",
    "dashboard-dark.png",
    "project-work-dark.png",
    "work-packages-light.png",
    "output-dark.png",
    "agents-light.png",
    "models-dark.png",
    "mcp-light.png",
    "activity-dark.png",
    "costs-light.png",
)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# German UI strings that appeared in the original German-language captures.
# With English captures the captions must name the English labels instead.
# Only screenshot captions / alt text are scanned (see caption_lines), so
# prose that legitimately discusses German stays out of scope.
GERMAN_UI_LABELS = (
    "Entwurf",
    "Bereit zur Implementierung",
    "In Umsetzung",
    "Paket",
    "verfügbar",
    "Läufe",
    "Offene Fragen",
    "Blockiert",
)

# Stale sentences from the gallery introduction that described a German UI.
STALE_GERMAN_CLAIMS = (
    "shown in German",
    "appear in German",
)

IMG_SRC = re.compile(
    r'<img\s+[^>]*src="([^"]*screenshots/[^"]+\.png)"', re.IGNORECASE
)


def caption_lines():
    """Yield ``(path, line_number, line)`` for gallery captions.

    A caption is the ``<img>`` line itself (its ``alt`` text) plus the next
    non-empty line (an italic caption or the paired table caption row). This
    keeps the check on caption text only and avoids false positives from
    surrounding prose.
    """
    for path in sorted(REPO.rglob("*.md")):
        if ".git" in path.parts:
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        if not any(IMG_SRC.search(line) for line in lines):
            continue
        for index, line in enumerate(lines):
            if not IMG_SRC.search(line):
                continue
            yield path, index + 1, line
            following = index + 1
            while following < len(lines) and not lines[following].strip():
                following += 1
            if following < len(lines):
                yield path, following + 1, lines[following]


class ScreenshotGalleryEnglishTest(unittest.TestCase):
    """The gallery captions describe an English interface, not a German one."""

    def test_captions_do_not_name_german_ui_labels(self):
        """Precondition: Markdown pages embedding the gallery PNGs.
        Action: scan every gallery caption and image alt text.
        Expected: none of the known German UI labels remains; translating them
        to the English labels is what the feedback asked for.
        Failure: a German label is still described next to an English capture.
        """
        hits = []
        for path, number, line in caption_lines():
            for label in GERMAN_UI_LABELS:
                if label in line:
                    hits.append(
                        "%s:%d contains %r"
                        % (path.relative_to(REPO).as_posix(), number, label)
                    )
        self.assertEqual(
            [], hits,
            "German UI labels remain in screenshot captions:\n" + "\n".join(hits),
        )

    def test_gallery_intro_does_not_claim_a_german_interface(self):
        """Precondition: ``docs/SCREENSHOTS.md`` introduction.
        Action: look for the old "interface shown in German" claim.
        Expected: the introduction no longer says the UI is German.
        Failure: the stale claim survives a regeneration with English UI.
        """
        text = GALLERY_DOC.read_text(encoding="utf-8")
        for phrase in STALE_GERMAN_CLAIMS:
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, text, "stale claim remains: " + phrase)

    def test_all_gallery_pngs_are_valid_images(self):
        """Precondition: ``docs/screenshots/`` with the ten captures.
        Action: read each expected PNG header and size.
        Expected: each file exists, carries a PNG signature and has plausible
        dimensions (no exact hash or dimension is pinned, so regeneration can
        legitimately change the bytes).
        Failure: a capture is missing, corrupt or effectively empty.
        """
        for name in EXPECTED_IMAGES:
            with self.subTest(name=name):
                path = SCREENSHOTS_DIR / name
                self.assertTrue(path.is_file(), str(path) + " fehlt")
                data = path.read_bytes()
                self.assertEqual(
                    PNG_MAGIC, data[:8], str(path) + " has no PNG signature"
                )
                self.assertGreater(len(data), 10_000, str(path) + " is too small")
                width, height = struct.unpack(">II", data[16:24])
                self.assertGreaterEqual(width, 400, str(path) + " width too small")
                self.assertGreaterEqual(height, 300, str(path) + " height too small")

    def test_embedded_gallery_image_links_resolve(self):
        """Precondition: Markdown pages embedding ``screenshots/*.png``.
        Action: resolve every referenced gallery src against the asset folder.
        Expected: each link points to a real file; regeneration must not break
        an embedded image.
        Failure: a gallery doc embeds a PNG path that does not exist.
        """
        broken = []
        for path, number, line in caption_lines():
            for src in IMG_SRC.findall(line):
                name = src.rsplit("screenshots/", 1)[-1]
                target = SCREENSHOTS_DIR / name
                if not target.is_file():
                    broken.append(
                        "%s:%d references missing %s"
                        % (path.relative_to(REPO).as_posix(), number, src)
                    )
        self.assertEqual([], broken, "\n".join(broken))


I18N_JS = REPO / "bin" / "web" / "i18n.js"
HOME_JS = REPO / "bin" / "web" / "nova-home.js"

# Home-view source strings that the English captures must render in English.
# The search-count key is already supplied by nova-home.js via extend(); the
# other two lived only in the German source and were missing from DICTS.en.
HOME_VIEW_KEYS = (
    "Angeheftet",
    "Projekte suchen",
    "{{n}} von {{total}} · Treffer {{n}}",
)

PAIR = re.compile(r"[\"']([^\"']+)[\"']\s*:\s*[\"']([^\"']*)[\"']")


def english_translations():
    """Collect the English translation pairs available to the Home view."""
    pairs = {}
    for path in sorted((REPO / "bin" / "web").glob("i18n-en-*.js")):
        for key, value in PAIR.findall(path.read_text(encoding="utf-8")):
            pairs[key] = value
    home_source = HOME_JS.read_text(encoding="utf-8")
    extend_en = home_source.split("VIBE_I18N.extend({", 1)[1].split("de: {", 1)[0]
    for key, value in PAIR.findall(extend_en):
        pairs[key] = value
    entry_source = I18N_JS.read_text(encoding="utf-8")
    for match in re.finditer(r"\ben\s*:\s*\{", entry_source):
        region = entry_source[match.end():]
        de_pos = region.find("de: {")
        if de_pos >= 0:
            region = region[:de_pos]
        for key, value in PAIR.findall(region):
            pairs[key] = value
    return pairs


class EnglishHomeViewLabelsTest(unittest.TestCase):
    """The English UI has real translations for the Home-view labels in the shots."""

    def test_home_view_labels_have_english_translations(self):
        """Precondition: English dictionary in i18n.js plus Home-view extend().
        Action: look up each Home-view source string among the English pairs.
        Expected: every key resolves to a different (English) value, so an
        English capture cannot silently show the German source text.
        Failure: a key falls back to its German source string in English mode.
        """
        pairs = english_translations()
        for key in HOME_VIEW_KEYS:
            with self.subTest(key=key):
                self.assertIn(key, pairs, "no English entry for " + key)
                self.assertNotEqual(
                    key, pairs[key], "English translation missing for " + key
                )


if __name__ == "__main__":
    unittest.main()
