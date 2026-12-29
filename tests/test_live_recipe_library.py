"""ЖИВАЯ проверка образцов из библиотеки агента (`mkga/ai/recipes`, A18): каждый строится и сходится со своим `expect`.

    $env:MKGA_LIVE_KOMPAS = "1"; python -m unittest tests.test_live_recipe_library -v

Каждый образец строится в своём скрытом документе, который закрывается без сохранения; на диск ничего не пишется.
`build` сам сверяет объём и габарит с `expect` образца и при расхождении падает.
"""

import json
import os
import unittest
from pathlib import Path

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"
LIBRARY = Path(__file__).resolve().parent.parent / "mkga" / "ai" / "recipes"


def examples() -> list[dict]:
    return json.loads((LIBRARY / "index.json").read_text(encoding="utf-8"))["examples"]


@unittest.skipUnless(LIVE, "живая проверка: задайте MKGA_LIVE_KOMPAS=1 и запустите КОМПАС")
class LiveRecipeLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mkga.core.kompas import connect
        cls.k = connect()

    def test_every_example_builds_and_matches_its_expect(self):
        from mkga.core.recipe import build, evaluate, parse_file

        for item in examples():
            with self.subTest(example=item["name"]):
                count = self.k.app7.Documents.Count
                recipe = evaluate(parse_file(LIBRARY / item["file"]))
                with build(recipe, self.k) as result:
                    print(f"\n{item['name']}: объём {result.volume_mm3:.3f}, габарит {result.bbox_mm}", flush=True)
                    self.assertGreater(result.volume_mm3, 0)
                self.assertEqual(self.k.app7.Documents.Count, count)


if __name__ == "__main__":
    unittest.main()
