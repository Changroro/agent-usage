import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from gi.repository import GdkPixbuf

from agent_usage import characters

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'


def theme(states=None, **extra):
    return json.dumps({"schemaVersion": 1, "name": "Tester", "version": "1.0.0", "viewBox": {"x": 0, "y": 0, "width": 10, "height": 10},
                       "states": states or {"idle": ["idle.svg"]}, **extra})


class CharacterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "characters"

    def make_zip(self, files, name="pack.zip"):
        path = Path(self.tmp.name) / name
        with zipfile.ZipFile(path, "w") as archive:
            for entry, data in files.items():
                archive.writestr(entry, data)
        return path

    def import_files(self, files, name="pack.zip"):
        return characters.import_zip(self.make_zip(files, name), self.root)

    def test_theme_in_top_folder_imports_and_falls_back_to_idle(self):
        states = {"idle": ["idle.svg"], "sleeping": {"fallbackTo": "error"}, "error": ["sad.svg"]}
        name = self.import_files({"cat/theme.json": theme(states), "cat/assets/idle.svg": SVG, "cat/assets/sad.svg": SVG})
        self.assertEqual(name, "cat")
        character = characters.installed(self.root)[0]["cat"]
        self.assertEqual(character["name"], "Tester")
        self.assertEqual(character["files"]["exhausted"], "assets/sad.svg")
        self.assertEqual(character["files"]["login"], "assets/idle.svg")
        self.assertIn('src="assets/sad.svg"', characters.page(character, "error", 72))

    def test_root_level_theme_takes_zip_name(self):
        self.assertEqual(self.import_files({"theme.json": theme(), "assets/idle.svg": SVG}, "My Pack.zip"), "My-Pack")

    def test_rejections_leave_nothing_behind(self):
        cases = {
            "escape": {"theme.json": theme(), "assets/idle.svg": SVG, "../evil.txt": "x"},
            "two manifests": {"a/theme.json": theme(), "b/theme.json": theme()},
            "no idle": {"theme.json": theme({"working": ["idle.svg"]}), "assets/idle.svg": SVG},
            "missing file": {"theme.json": theme(), "assets/other.svg": SVG},
            "file outside assets": {"theme.json": theme({"idle": ["../theme.json"]}), "assets/idle.svg": SVG},
        }
        for label, files in cases.items():
            with self.subTest(label), self.assertRaises(ValueError):
                self.import_files(files)
            self.assertEqual(list(self.root.iterdir()) if self.root.exists() else [], [])

    def test_symlink_entry_is_rejected(self):
        path = self.make_zip({"theme.json": theme(), "assets/idle.svg": SVG})
        with zipfile.ZipFile(path, "a") as archive:
            link = zipfile.ZipInfo("assets/link.svg")
            link.external_attr = 0o120777 << 16
            archive.writestr(link, "/etc/passwd")
        with self.assertRaises(ValueError):
            characters.import_zip(path, self.root)

    def test_size_limits(self):
        files = {"theme.json": theme(), "assets/idle.svg": SVG}
        with mock.patch.object(characters, "MAX_UNZIPPED_BYTES", 10), self.assertRaises(ValueError):
            self.import_files(files)
        with mock.patch.object(characters, "MAX_ZIP_BYTES", 10), self.assertRaises(ValueError):
            self.import_files(files)

    def test_duplicate_and_reserved_names(self):
        files = {"theme.json": theme(), "assets/idle.svg": SVG}
        self.import_files(files, "cat.zip")
        for name in ("cat.zip", "orb.zip"):
            with self.subTest(name), self.assertRaises(ValueError):
                self.import_files(files, name)

    def test_svg_scripts_and_external_references_are_removed(self):
        dirty = (b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" onload="alert(1)">'
                 b'<script>alert(2)</script><style>@import url(http://x/a.css); .a{fill:url(#g)} .b{background:url(http://x/b.png)}'
                 b' @keyframes k{to{opacity:0}}</style>'
                 b'<use xlink:href="#shape"/><image href="http://x/c.png"/><image href="file:///etc/passwd"/></svg>')
        clean = characters.clean_svg(dirty).decode()
        for gone in ("onload", "<script", "alert", "@import", "http://x", "file://"):
            self.assertNotIn(gone, clean)
        for kept in ("url(#g)", "#shape", "@keyframes"):
            self.assertIn(kept, clean)

    def test_imported_svg_is_cleaned_on_disk(self):
        self.import_files({"theme.json": theme(), "assets/idle.svg": SVG.replace(b"<rect", b"<script>x()</script><rect")}, "c.zip")
        self.assertNotIn(b"script", (self.root / "c" / "assets" / "idle.svg").read_bytes())

    def test_content_box_crop_fills_window(self):
        states = {"idle": ["idle.svg"]}
        self.import_files({"theme.json": theme(states, layout={"contentBox": {"x": 2, "y": 2, "width": 5, "height": 5}}),
                           "assets/idle.svg": SVG}, "c.zip")
        html = characters.page(characters.load(self.root / "c"), "normal", 100)
        # 10 단위 viewBox 중 5 단위가 100px 이 되도록 그림 전체는 200px, 내용 중심(4.5)이 창 중심(50)에 온다.
        self.assertIn("width:200.00px", html)
        self.assertIn("left:-40.00px", html)

    def test_codex_pet_sheet(self):
        sheet = Path(self.tmp.name) / "sheet.png"
        GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 1536, 1872).savev(str(sheet), "png", [], [])
        pet = json.dumps({"id": "dog", "displayName": "Dog", "spritesheetPath": "spritesheet.png"})
        self.assertEqual(self.import_files({"dog/pet.json": pet, "dog/spritesheet.png": sheet.read_bytes()}), "dog")
        character = characters.load(self.root / "dog")
        self.assertEqual(character["name"], "Dog")
        html = characters.page(character, "error", 104)
        # 오류는 failed 행(6번째, 0부터 5)이고 칸 높이는 104px 로 줄어든다.
        self.assertIn("0.00px -520.00px", html)
        self.assertIn("step-end infinite", html)

    def test_codex_pet_with_wrong_sheet_size_is_rejected(self):
        sheet = Path(self.tmp.name) / "sheet.png"
        GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 100, 100).savev(str(sheet), "png", [], [])
        with self.assertRaises(ValueError):
            self.import_files({"pet.json": json.dumps({"spritesheetPath": "s.png"}), "s.png": sheet.read_bytes()})

    def test_image_size_reads_png_and_webp_headers(self):
        folder = Path(self.tmp.name)
        GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 1536, 1872).savev(str(folder / "s.png"), "png", [], [])
        riff = lambda chunk, payload: b"RIFF" + b"\0" * 4 + b"WEBP" + chunk + b"\0" * 4 + payload
        samples = {
            "s.png": None,
            "lossy.webp": riff(b"VP8 ", b"\0" * 3 + b"\x9d\x01\x2a" + (1536).to_bytes(2, "little") + (2288).to_bytes(2, "little")),
            "lossless.webp": riff(b"VP8L", b"\x2f" + (1535 | 2287 << 14).to_bytes(4, "little") + b"\0" * 8),
            "extended.webp": riff(b"VP8X", b"\0" * 4 + (1535).to_bytes(3, "little") + (2287).to_bytes(3, "little")),
        }
        for name, data in samples.items():
            if data:
                (folder / name).write_bytes(data)
        self.assertEqual(characters.image_size(folder / "s.png"), (1536, 1872))
        for name in ("lossy.webp", "lossless.webp", "extended.webp"):
            self.assertEqual(characters.image_size(folder / name), (1536, 2288), name)
        (folder / "x.gif").write_bytes(b"GIF89a" + b"\0" * 30)
        self.assertIsNone(characters.image_size(folder / "x.gif"))

    def test_remove_only_inside_root(self):
        self.import_files({"theme.json": theme(), "assets/idle.svg": SVG}, "c.zip")
        for name in ("orb", "..", ".", "missing", "c/../.."):
            with self.subTest(name), self.assertRaises(ValueError):
                characters.remove(name, self.root)
        characters.remove("c", self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_broken_installed_character_is_reported(self):
        (self.root / "bad").mkdir(parents=True)
        (self.root / "bad" / "theme.json").write_text("{")
        good, broken = characters.installed(self.root)
        self.assertEqual(good, {})
        self.assertIn("bad", broken)


class MoodTest(unittest.TestCase):
    def test_worst_state_wins(self):
        self.assertEqual(characters.mood([("ok", 10)], False, 90), "normal")
        self.assertEqual(characters.mood([("ok", 10)], True, 90), "refreshing")
        self.assertEqual(characters.mood([("ok", 90), ("ok", 10)], True, 90), "low")
        self.assertEqual(characters.mood([("ok", 95), ("error", None)], False, 90), "error")
        self.assertEqual(characters.mood([("error", None), ("ok", 100)], False, 90), "exhausted")
        self.assertEqual(characters.mood([("ok", 100), ("expired", None)], True, 90), "login")

    def test_waiting_and_unknown_usage_stay_normal(self):
        self.assertEqual(characters.mood([("limited", None), ("ok", None)], False, 90), "normal")


if __name__ == "__main__":
    unittest.main()
