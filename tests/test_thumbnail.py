import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GdkPixbuf

from agent_usage import characters
from agent_usage.widget import thumbnail_pixbuf

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'


class ThumbnailTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "characters"

    def install(self, name, files):
        path = Path(self.tmp.name) / f"{name}.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for entry, data in files.items():
                archive.writestr(entry, data)
        return characters.load(self.root / characters.import_zip(path, self.root))

    def theme(self, **extra):
        return json.dumps({"name": "T", "viewBox": {"x": 0, "y": 0, "width": 10, "height": 10}, "states": {"idle": ["idle.svg"]}, **extra})

    def test_content_box_is_cropped_into_the_square(self):
        character = self.install("c", {"theme.json": self.theme(layout={"contentBox": {"x": 2, "y": 2, "width": 5, "height": 2.5}}),
                                       "assets/idle.svg": SVG})
        thumb = thumbnail_pixbuf(character, 56)
        self.assertEqual((thumb.get_width(), thumb.get_height()), (56, 28))

    def test_plain_theme_fits(self):
        thumb = thumbnail_pixbuf(self.install("p", {"theme.json": self.theme(), "assets/idle.svg": SVG}), 56)
        self.assertEqual(max(thumb.get_width(), thumb.get_height()), 56)

    def test_codex_pet_uses_first_cell(self):
        sheet = Path(self.tmp.name) / "sheet.png"
        GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 1536, 1872).savev(str(sheet), "png", [], [])
        pet = self.install("dog", {"pet.json": json.dumps({"spritesheetPath": "s.png"}), "s.png": sheet.read_bytes()})
        thumb = thumbnail_pixbuf(pet, 52)
        self.assertEqual((thumb.get_width(), thumb.get_height()), (48, 52))


if __name__ == "__main__":
    unittest.main()
