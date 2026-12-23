import gc
import os
import sys
import tempfile
import unittest
from pathlib import Path

from tests.test_ui import display_available

MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "automations"
if str(MOD_DIR) not in sys.path:
    sys.path.insert(0, str(MOD_DIR))

CODE = 'def run(ctx, params):\n    ctx.log("n=%d" % params["n"])\n'


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class AutomationsWindowTests(unittest.TestCase):
    def setUp(self):
        from mkga import automations as A
        from mkga.core.safe_io import BackupStore
        from mkga.runner import ModContext
        from mkga_automations.ui import AutomationsWindow
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.environ["MKGA_HOME"] = str(Path(self.tmp.name) / "home")
        self.addCleanup(os.environ.pop, "MKGA_HOME", None)
        store = BackupStore(Path(self.tmp.name) / "b", trash=lambda p: p.unlink())
        for name, cat in (("Чертежи в PDF", "Чертежи"), ("Переименовать детали", "Файлы")):
            A.save(A.build(name, CODE, description="Тестовое задание", category=cat, params=[
                {"name": "n", "label": "Сколько", "type": "int", "default": 2},
                {"name": "folder", "label": "Папка", "type": "folder"}]), store)
        ctx = ModContext(mod_dir=MOD_DIR, data_dir=Path(self.tmp.name) / "data", mod_id="automations", backups=store)
        ctx.data_dir.mkdir(parents=True, exist_ok=True)
        self.win = AutomationsWindow(ctx)
        self.addCleanup(self._close)

    def _close(self):
        self.win.close()
        self.win = None
        gc.collect()

    def test_list_search_and_form(self):
        w = self.win
        w.root.update()
        self.assertEqual(len(w.tree.get_children()), 2)
        self.assertEqual(set(w.vars), {"n", "folder"})
        w.query.set("pdf")
        w.root.update()
        self.assertEqual(len(w.tree.get_children()), 1)
        w.query.set("")
        w.category.set("Файлы")
        w._render()
        self.assertEqual(w.shown[0].name, "Переименовать детали")


if __name__ == "__main__":
    unittest.main()
