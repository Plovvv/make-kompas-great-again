"""T08: данные пользователя переживают обновление мода поверх, миграции форматов."""

import json
import tempfile
import unittest
from pathlib import Path

from mkga.core.migrate import MigrationError, migrate_data, migrate_json_file
from mkga.core.settings import Settings
from mkga.installer import install_zip, uninstall
from mkga.release import build_release

ROOT = Path(__file__).resolve().parent.parent


class UserDataSurvivesUpdateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.mods = self.tmp / "mods"
        self.data = self.tmp / "data"

    def tearDown(self):
        self._tmp.cleanup()

    def _user_files(self, mod_id):
        d = self.data / mod_id
        (d / "standards").mkdir(parents=True)
        files = {
            d / "standards" / "my-part.json": '{"id": "my-part", "имя": "Моя деталь ✓"}'.encode("utf-8"),
            d / "names.json": '{"din-912": {"number": "Т-1"}}'.encode("utf-8"),
            d / "settings.json": json.dumps({"favorites": ["din-912"], "last_standard": "din-933"}).encode("utf-8"),
            d / "history.bin": bytes(range(256)),   # произвольные байты: сравнение побайтовое
        }
        for path, blob in files.items():
            path.write_bytes(blob)
        return files

    def test_catalog_user_files_identical_after_update_over(self):
        mod = ROOT / "mods" / "components"
        info1 = build_release(mod, self.tmp / "r1")
        install_zip(info1.path, self.mods, expected_id="components")
        files = self._user_files("components")
        # «новая версия»: тот же архив ставится поверх, папка мода заменяется целиком
        (self.mods / "components" / "stale.txt").write_text("старый файл мода", encoding="utf-8")
        install_zip(info1.path, self.mods, expected_id="components")
        self.assertFalse((self.mods / "components" / "stale.txt").exists())
        for path, blob in files.items():
            self.assertEqual(path.read_bytes(), blob, path.name)
        # повторное удаление мода тоже не трогает данные
        uninstall("components", self.mods)
        for path, blob in files.items():
            self.assertEqual(path.read_bytes(), blob, path.name)

    def test_failed_update_keeps_old_version_and_data(self):
        info = build_release(ROOT / "mods" / "components", self.tmp / "r")
        install_zip(info.path, self.mods)
        files = self._user_files("components")
        bad = self.tmp / "bad.zip"
        bad.write_bytes(b"not a zip")
        with self.assertRaises(Exception):
            install_zip(bad, self.mods)
        self.assertTrue((self.mods / "components" / "mkga-mod.json").is_file())
        for path, blob in files.items():
            self.assertEqual(path.read_bytes(), blob)


class MigrationTests(unittest.TestCase):
    STEPS = {0: lambda d: {"fav": d.pop("favorites", []), **d}, 1: lambda d: {**d, "units": "mm"}}

    def test_chain_and_version_stamp(self):
        out, changed = migrate_data({"favorites": ["a"]}, self.STEPS, 2)
        self.assertTrue(changed)
        self.assertEqual(out, {"fav": ["a"], "units": "mm", "schema_version": 2})

    def test_current_and_newer_untouched(self):
        for v in (2, 5):
            data = {"schema_version": v, "x": 1}
            self.assertEqual(migrate_data(data, self.STEPS, 2), (data, False))

    def test_missing_step_and_bad_version(self):
        with self.assertRaises(MigrationError):
            migrate_data({}, {}, 1)
        with self.assertRaises(MigrationError):
            migrate_data({"schema_version": "1"}, self.STEPS, 2)

    def test_file_backup_and_failure_keeps_file(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "s.json"
            original = '{"favorites": ["a"]}'
            p.write_text(original, encoding="utf-8")
            self.assertTrue(migrate_json_file(p, self.STEPS, 2))
            self.assertEqual((Path(t) / "s.json.bak0").read_text(encoding="utf-8"), original)
            self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["schema_version"], 2)
            self.assertFalse(migrate_json_file(p, self.STEPS, 2))
            q = Path(t) / "q.json"
            q.write_text(original, encoding="utf-8")
            with self.assertRaises(MigrationError):
                migrate_json_file(q, {}, 1)
            self.assertEqual(q.read_text(encoding="utf-8"), original)
            self.assertFalse((Path(t) / "q.json.bak0").exists())

    def test_settings_migrate_and_stamp(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "settings.json"
            p.write_text('{"favorites": ["a"]}', encoding="utf-8")
            s = Settings(p, schema_version=2, migrations=self.STEPS)
            self.assertEqual(s.get("fav"), ["a"])
            fresh = Settings(Path(t) / "new.json", schema_version=2, migrations=self.STEPS)
            fresh.set("k", 1)
            self.assertEqual(json.loads((Path(t) / "new.json").read_text(encoding="utf-8"))["schema_version"], 2)
            # без schema_version поведение прежнее: поле не добавляется
            old = Settings(Path(t) / "old.json")
            old.set("k", 1)
            self.assertEqual(json.loads((Path(t) / "old.json").read_text(encoding="utf-8")), {"k": 1})


if __name__ == "__main__":
    unittest.main()
