"""C06: неразрывные пробелы внутри обозначения стандарта и типоразмера в «Наименовании»."""
import re
import sys
import unittest
from pathlib import Path

from mkga.mcp.components import load_components

ROOT = Path(__file__).resolve().parents[1]
NB = "\u00a0"


class TitleSpacesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parts = load_components()
        cls.catalog = cls.parts.catalog_module.load_catalog(ROOT / "mods/components/data")

    def test_standard_and_size_are_one_piece(self):
        std = next(s for s in self.catalog.standards.values() if s.number == "ISO 7380-1")
        names = std.names("M5", 8)
        self.assertTrue(names.title.startswith(std.full_name + " "))
        self.assertTrue(names.title.endswith(f" ISO{NB}7380-1{NB}-{NB}M5{NB}x{NB}8"), repr(names.title))
        self.assertNotIn(NB, names.file_stem)

    def test_full_catalog(self):
        """Ни в одном изделии нет NBSP в имени файла и «Примечании»; в «Наименовании» текст тот же."""
        for std in self.catalog.standards.values():
            size = std.size_labels[0]
            lengths = std.lengths_for(size) if std.has_length else ()
            length = lengths[0] if lengths else std.length_default
            names = std.names(size, length)
            self.assertNotIn(NB, names.file_stem, std.id)
            self.assertNotIn(NB, std.cut_note(size, length), std.id)
            self.assertNotRegex(names.title, r"\d +x +\d|длина \d|\d мм\b" if "длина" in names.title else r"\d +x +\d",
                                std.id)

    def test_length_in_template(self):
        std = next(s for s in self.catalog.standards.values() if "длина {length} мм" in s.title_template)
        size = std.size_labels[0]
        title = std.names(size, std.length_default or 500).title
        self.assertIsNotNone(re.search(f"длина{NB}\\d+{NB}мм", title), repr(title))

    def test_bom_purchase_name_keeps_bound_spaces(self):
        sys.path.insert(0, str(ROOT / "mods/bom"))
        try:
            from mkga_bom.collect import purchase_name
        finally:
            sys.path.remove(str(ROOT / "mods/bom"))
        std = next(s for s in self.catalog.standards.values() if s.number == "DIN 912")
        bought = purchase_name(std.names("M8", 41).title)
        self.assertTrue(bought.endswith(f"DIN{NB}912{NB}-{NB}M8{NB}x{NB}45"), repr(bought))


if __name__ == "__main__":
    unittest.main()
