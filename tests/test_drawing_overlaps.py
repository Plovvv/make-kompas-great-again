"""Чертежи всего каталога в окне: ни одна надпись не наезжает на другую, на линии и не выходит за холст.

Проверяются все стандарты с крайними типоразмерами и длинами (на них размеры сталкиваются чаще всего), на маленьком
и обычном холсте, при 100 % и 200 %. КОМПАС и окна не нужны: ширина надписей берётся с запасом.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "mods" / "components"))

from mkga_components import drawing, layout, pictures  # noqa: E402
from mkga_components.catalog import load_catalog  # noqa: E402

DATA = REPO / "mods" / "components" / "data"
CANVASES = ((320, 240, 1.0), (440, 320, 1.0), (640, 480, 2.0), (880, 640, 2.0),     # ширина, высота, масштаб экрана
            (420, 208, 1.0), (522, 275, 1.0))   # холст в тесном окне: наименьшее 1000x625 и 1100x700


def extreme_cases():
    """(стандарт, типоразмер, длина): наименьший и наибольший типоразмер, самая короткая и самая длинная длина."""
    for std in load_catalog(DATA).standards.values():
        sizes = list(std.sizes)
        cases = []
        for size in {sizes[0], sizes[-1]}:
            lengths = list(std.lengths_for(size)) or [std.length_default] if std.has_length else [None]
            cases += [(size, lengths[0]), (size, lengths[-1])]
        if std.has_length:
            cases.append(max(((s, (list(std.lengths_for(s)) or [std.length_default])[-1]) for s in sizes),
                             key=lambda case: case[1] or 0))
        for size, length in sorted(set(cases), key=str):
            yield std, size, length


class OverlapTests(unittest.TestCase):
    def test_no_text_overlaps_anywhere_in_catalog(self) -> None:
        bad: list[str] = []
        for std, size, length in extreme_cases():
            picture = drawing.draw(std.shape, std.dims(size), length)
            areas = list(CANVASES)
            if (pictures.FOLDER / f"{std.id}.png").is_file():     # рядом с общим видом чертежу достаётся меньше места
                areas += [(*area, unit) for width, height, unit in CANVASES
                          for _side, area, _spot in pictures.places(width, height, unit)]
            for width, height, unit in areas:
                placed = layout.layout(picture, width, height, unit=unit)
                found = layout.overlaps(placed, width, height)
                if found:
                    bad.append(f"{std.id} {size} {length} на {width}x{height}: {found[:3]}")
        self.assertEqual(bad, [], f"наложений: {len(bad)}\n" + "\n".join(bad[:20]))

    def test_every_dimension_is_shown(self) -> None:
        for std, size, length in extreme_cases():
            picture = drawing.draw(std.shape, std.dims(size), length)
            wanted = sorted(p.text for p in picture.prims if isinstance(p, drawing.Text))
            shown = sorted(p.text for p in layout.layout(picture, 440, 320).prims if isinstance(p, layout.Label))
            self.assertEqual(shown, wanted, f"{std.id} {size} {length}")


class LayoutTests(unittest.TestCase):
    def test_narrow_dimension_goes_outside_its_arrows(self) -> None:
        prims: list = [drawing.Poly(((0, 0), (100, 0), (100, 40), (0, 40)))]
        drawing.dim_h(prims, 0, 1, 40, 50, "a 1", 1)
        picture = drawing.Drawing(tuple(prims), 100, 60, 0, 0)
        placed = layout.layout(picture, 400, 300)
        label = next(p for p in placed.prims if isinstance(p, layout.Label))
        arrows = [p.x for p in placed.prims if isinstance(p, drawing.Arrow)]
        self.assertFalse(min(arrows) <= label.x <= max(arrows), "число на тесном размере стоит сбоку")
        self.assertEqual(layout.overlaps(placed, 400, 300), [])

    def test_long_part_is_shortened_with_a_break(self) -> None:
        prims: list = [drawing.Poly(((0, 0), (1000, 0), (1000, 10), (0, 10)))]
        drawing.dim_h(prims, 0, 1000, 0, -10, "L 1000", 1)
        placed = layout.layout(drawing.Drawing(tuple(prims), 1000, 30, 0, -10), 400, 300)
        self.assertTrue(any(isinstance(p, drawing.Poly) and p.fill == layout.MASK for p in placed.prims))
        label = next(p for p in placed.prims if isinstance(p, layout.Label))
        self.assertEqual(label.text, "L 1000", "подпись остаётся настоящей")


if __name__ == "__main__":
    unittest.main()
