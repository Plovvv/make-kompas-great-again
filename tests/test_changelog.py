"""«Что нового» модов из CHANGELOG, тексты about.md и сведения в индексе поставки."""

import tempfile
import unittest
from pathlib import Path

from mkga.bundled import load_bundled, write_bundle
from mkga.changelog import mod_changes
from mkga import home_model
from mkga.mod_info import about_text, media_bytes, readme_text, zip_manifest, zip_size
from tests.test_ui_browser import write_mod

ROOT = Path(__file__).resolve().parent.parent
LOG = """## Готовится

**Альфа 1.1.0: быстрее.** Стало `быстрее`,
[подробности](docs/A.md).

**Новый мод «Бета» 0.1.0 (M9).** Первый выпуск.

**Хаб и Альфа 1.2.0: меню.** Новое меню.

Обычный абзац про Альфа 9.9.9.
"""


class ChangelogTests(unittest.TestCase):
    def test_entries_of_one_mod_newest_first(self):
        self.assertEqual([v for v, _t in mod_changes(LOG, "Альфа")], ["1.2.0", "1.1.0"])
        self.assertEqual(mod_changes(LOG, "Альфа")[1][1], "Альфа 1.1.0: быстрее. Стало быстрее, подробности.")
        self.assertEqual([v for v, _t in mod_changes(LOG, "Бета")], ["0.1.0"])
        self.assertEqual(mod_changes(LOG, "Гамма"), [])

    def test_bundle_carries_changes_about_and_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            mods = Path(tmp) / "mods"
            write_mod(mods, "alpha", "Альфа")
            (mods / "alpha" / "about.md").write_text("Коротко\nо моде.\n\n## Как\n\nТак.", encoding="utf-8")
            write_bundle([mods / "alpha"], Path(tmp) / "bundled", changelog=LOG)
            bundle = load_bundled(Path(tmp) / "bundled")[0][0]
            self.assertEqual(bundle.changes[0][0], "1.2.0")
            self.assertEqual(bundle.updated, "")             # без репозитория дату не выдумываем
            self.assertEqual(about_text(None, bundle.path), ("Коротко о моде.", "## Как\n\nТак."))
            self.assertEqual(readme_text(None, bundle.path), "")
            self.assertEqual(zip_manifest(bundle.path).name, "Альфа")
            self.assertGreater(zip_size(bundle.path), 0)

    def test_every_bundled_mod_has_plain_about(self):
        from tools.build_exe import BUNDLED_MODS

        for mod_id in BUNDLED_MODS:
            short, rest = about_text(ROOT / "mods" / mod_id)
            self.assertTrue(short and len(short) <= 110, f"{mod_id}: {short!r}")
            self.assertIn("## Как пользоваться", rest, mod_id)
            pictures = home_model.split_about(rest)[0]
            self.assertTrue(pictures, mod_id)
            for _caption, name in pictures:
                self.assertTrue(media_bytes(ROOT / "mods" / mod_id, None, name), f"{mod_id}: {name}")


if __name__ == "__main__":
    unittest.main()
