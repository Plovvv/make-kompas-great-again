"""Живая проверка автоматизаций (A34): нужен запущенный КОМПАС и `MKGA_LIVE_KOMPAS=1`.

Скрипт «Плита по размерам» сохраняется (окно подтверждения заменено на «да»), затем запускается без ИИ дважды
с разными размерами и папками; объём сверяется с расчётом, откат убирает файл. Всё во временной папке,
документы человека не трогаются.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.automation_samples import PLATE_CODE, PLATE_NAME, PLATE_PARAMS

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"


@unittest.skipUnless(LIVE, "нужен живой КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveAutomationsTests(unittest.TestCase):
    def test_save_and_run_twice_then_undo(self):
        from mkga.core.kompas import connect
        from mkga.core.safe_io import BackupStore
        from mkga.mcp import automation_tools as T
        from mkga.mcp.tools import ToolEnv

        tmp = Path(tempfile.mkdtemp(prefix="mkga-a34-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        os.environ["MKGA_HOME"] = str(tmp / "home")
        self.addCleanup(os.environ.pop, "MKGA_HOME", None)
        kompas = connect()
        store = BackupStore(tmp / "backups")
        env = ToolEnv(kompas=lambda: kompas, confirm=lambda p: True, store=store, work_dir=tmp / "w")
        self.assertIn("сохранена", T.automation_save(env, {"name": PLATE_NAME, "code": PLATE_CODE,
                                                           "params": PLATE_PARAMS}).text())
        for (w, h, t), volume in (((40, 30, 5), 6000.0), ((25, 20, 8), 4000.0)):
            out = tmp / f"o{w}"
            out.mkdir()
            r = T.automation_run(env, {"id": "plita-po-razmeram",
                                       "params": {"w": w, "h": h, "t": t, "folder": str(out)}})
            self.assertIn(f"Результат: {volume}", r.text())
            files = list(out.glob("*.m3d"))
            self.assertEqual(len(files), 1)
            sid = store.sessions()[0].id
            store.undo(sid)
            self.assertFalse(files[0].exists(), "откат должен убрать файл")

    def test_remix_version_and_merge_with_rollback(self):
        """«Доработать» даёт версию 2 и возврат к 1; «Объединить» строит две плиты по общей форме, сбой откатывает."""
        from mkga import automations as A
        from mkga.core.kompas import connect
        from mkga.core.safe_io import BackupStore
        from mkga.mcp import automation_tools as T
        from mkga.mcp.tools import ToolEnv

        tmp = Path(tempfile.mkdtemp(prefix="mkga-a34m-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        os.environ["MKGA_HOME"] = str(tmp / "home")
        self.addCleanup(os.environ.pop, "MKGA_HOME", None)
        kompas = connect()
        store = BackupStore(tmp / "backups")
        env = ToolEnv(kompas=lambda: kompas, confirm=lambda p: True, store=store, work_dir=tmp / "w")
        thick = PLATE_CODE.replace("Плита_{w:g}", "Толстая_{w:g}").replace("depth\": t", "depth\": t * 2")
        self.assertNotEqual(thick, PLATE_CODE)
        T.automation_save(env, {"name": PLATE_NAME, "code": PLATE_CODE, "params": PLATE_PARAMS})
        r = T.automation_save(env, {"name": PLATE_NAME, "code": thick, "params": PLATE_PARAMS, "replace": True})
        self.assertIn("версия 2", r.text())
        self.assertIn("версия 3", T.automation_restore(env, {"id": "plita-po-razmeram", "version": 1}).text())
        T.automation_save(env, {"name": "Толстая плита", "code": thick, "params": PLATE_PARAMS})
        r = T.automation_merge(env, {"ids": ["plita-po-razmeram", "tolstaya-plita"], "name": "Две плиты"})
        self.assertIn("сохранена", r.text())
        merged = A.load(A.automations_dir() / "dve-plity")
        self.assertEqual([p.name for p in merged.params], ["w", "h", "t", "folder"])
        out = tmp / "o"
        out.mkdir()
        r = T.automation_run(env, {"id": "dve-plity", "params": {"w": 40, "h": 30, "t": 5, "folder": str(out)}})
        self.assertIn("Готово", r.text())
        self.assertEqual(sorted(p.name.split("_")[0] for p in out.glob("*.m3d")), ["Плита", "Толстая"])
        # сбой второго шага откатывает первый
        broken = A.build("Сбой", "def run(ctx, params):\n    raise RuntimeError('нарочно')\n",
                         params=PLATE_PARAMS)
        A.save(broken, store)
        first = A.load(A.automations_dir() / "plita-po-razmeram")
        m2 = A.merge([first, A.load(A.automations_dir() / "sboy")], "Плита и сбой")
        A.save(m2, store)
        out2 = tmp / "o2"
        out2.mkdir()
        r = T.automation_run(env, {"id": "plita-i-sboy", "params": {"w": 40, "h": 30, "t": 5, "folder": str(out2)}})
        self.assertIn("откачено", r.text())
        self.assertEqual(list(out2.glob("*.m3d")), [])


if __name__ == "__main__":
    unittest.main()
