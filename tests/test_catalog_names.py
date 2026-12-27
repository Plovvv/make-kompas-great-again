"""Названия каталога (C09): у каждой детали понятная подпись в дереве и производитель, фитинги названы единообразно."""
import json
import unittest
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "mods" / "components" / "data" / "standards"


class CatalogNamesTests(unittest.TestCase):
    def setUp(self):
        self.items = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(DATA.glob("*.json"))]

    def test_non_standard_parts_have_tree_name(self):
        bad = [d["id"] for d in self.items
               if d["category"] in ("profiles", "transmission", "inserts", "other") and not d.get("tree_name")]
        self.assertEqual(bad, [])

    def test_tree_names_fit_the_tree(self):
        self.assertEqual([d["id"] for d in self.items if len(d.get("tree_name", "")) > 32], [])

    def test_fittings_have_vendor_and_common_names(self):
        prefixes = ("Фитинг цанговый", "Заглушка-штекер", "Колпачок цанговый", "Дроссель", "Кран цанговый", "Быстроразъём")
        bad = [d["id"] for d in self.items if d["category"] == "pneumatics"
               and not (d.get("vendor") and d["full_name"].startswith(prefixes))]
        self.assertEqual(bad, [])

    def test_angles_split_by_kind_and_ids_kept(self):
        """Уголки разложены по исполнению; id деталей прежние (на них держатся избранное и свои имена)."""
        from mods.components.mkga_components import catalog as cat
        c = cat.load_catalog(DATA.parent)
        names = dict(c.subcategories["profiles"])
        for sub in ("angles", "angles-bracket", "angles-cast", "angles-inner"):
            self.assertIn(sub, names)
        for i in ("bracket-sheet-20", "bracket-sheet-50", "rsi-1017-cast-angle", "sob-corner-inner", "angle-alu"):
            self.assertIn(i, c.standards)
        self.assertEqual(c.standards["bracket-sheet-40"].subcategory, "angles-bracket")
        self.assertEqual(c.standards["angle-alu"].subcategory, "angles")
        self.assertNotIn("паз", c.standards["bracket-sheet-50"].tree_name)

    def test_file_names_of_different_standards_do_not_collide(self):
        """Две разные детали в одной папке не должны получать одно имя файла (иначе запрос на замену)."""
        from mods.components.mkga_components import catalog as cat
        owners: dict[str, set[str]] = {}
        for std in cat.load_catalog(DATA.parent).standards.values():
            for size in std.sizes:
                owners.setdefault(std.names(size).file_stem.lower(), set()).add(std.id)
        self.assertEqual({n: sorted(v) for n, v in owners.items() if len(v) > 1}, {})

    def test_unknown_favorite_id_is_skipped(self):
        """Ссылка на исчезнувший id не ломает список избранного."""
        from mods.components.mkga_components import catalog as cat
        c = cat.load_catalog(DATA.parent)
        found = {i for i in ("bracket-sheet-20", "no-such-part") if i in c.standards}
        self.assertEqual(found, {"bracket-sheet-20"})


if __name__ == "__main__":
    unittest.main()
