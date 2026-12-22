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


if __name__ == "__main__":
    unittest.main()
