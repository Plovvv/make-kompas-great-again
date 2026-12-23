"""Снимок текущего вида (A37) на фейковом КОМПАС."""

import unittest

from mkga.core.fake import make_fake_kompas
from mkga.core.kompas import KompasError
from mkga.core.model3d import Part
from mkga.core import viewshot
from mkga.core.viewshot import snapshot_active, view_text


class ViewShotTests(unittest.TestCase):
    def test_no_document(self):
        k = make_fake_kompas()
        with self.assertRaises(KompasError):
            snapshot_active(k)

    def test_snapshot_is_png_with_view_text(self):
        k = make_fake_kompas()
        part = Part.new(k, visible=True)
        self.addCleanup(part.close)
        with part.sketch("XOY") as sk:
            sk.circle(0, 0, 10)
        part.extrude(sk, 20)
        k.app7.active = part.doc
        shot = snapshot_active(k)
        self.assertTrue(shot.png.startswith(b"\x89PNG"))
        self.assertEqual(k.api5.params[-1]["format"], 3)
        text = view_text(shot)
        self.assertIn("Ориентация вида неизвестна", text)

    def test_orientation_from_current_flag(self):
        class Proj:
            def __init__(self, name, current):
                self.Name, self.Current = name, current

        class Manager:
            def __init__(self, items):
                self.items, self.Count = items, len(items)

            def ViewProjection(self, i):
                return self.items[i]

        class Doc:
            def __init__(self, items):
                self.ViewProjectionManager = Manager(items)

        names = [("#Нормально к...", False), ("#Спереди", False), ("#Диметрия", True)]
        self.assertEqual(viewshot._orientation(Doc([Proj(*n) for n in names])), "Диметрия")
        free = [Proj(n, False) for n, _ in names]
        self.assertIn("вручную", viewshot._orientation(Doc(free)))
        self.assertEqual(viewshot._orientation(object()), "")


if __name__ == "__main__":
    unittest.main()
