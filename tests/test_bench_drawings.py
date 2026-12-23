"""Замер «модель по чертежу» (A30): набор чертежей, режим --from-drawing, таблица размеров в предпросмотре."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mkga.mcp import create_tools  # noqa: E402


def load_tool():
    spec = importlib.util.spec_from_file_location("bench_recipes", ROOT / "tools" / "bench_recipes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DrawingSetTests(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()
        self.items = self.tool.load_drawings()

    def test_set_has_ten_parts_and_one_incomplete_drawing_with_images(self):
        self.assertEqual([i["kind"] for i in self.items], ["build"] * 10 + ["ask"])
        for item in self.items:
            self.assertTrue((self.tool.DRAWINGS_DIR / item["image"]).is_file(), item["image"])

    def test_reference_recipes_score_ok_and_question_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for item in self.items:
                if item["kind"] == "build":
                    recipe = json.loads((ROOT / "mkga" / "ai" / "recipes" / f"{item['sample']}.mkga.json")
                                        .read_text(encoding="utf-8"))
                    recipe["params"].update(item["params"])
                    (folder / f"{item['id']:02d}-ref.mkga.json").write_text(json.dumps(recipe), encoding="utf-8")
            (folder / "11-ref.question.txt").write_text("Какой диаметр отверстий?", encoding="utf-8")
            report = self.tool.score(folder, fake_kompas=True, from_drawing=True)
        statuses = {row["task"]: row["status"] for row in report["results"]}
        self.assertEqual(statuses, {**{n: "ok" for n in range(1, 11)}, 11: "asked"})
        self.assertTrue(all("mass_g" in row for row in report["results"] if row["status"] == "ok"))

    def test_recipe_for_incomplete_drawing_and_needless_question_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "11-m.mkga.json").write_text("{}", encoding="utf-8")
            (folder / "03-m.question.txt").write_text("Глубина отверстий?", encoding="utf-8")
            report = self.tool.score(folder, fake_kompas=True, from_drawing=True)
        statuses = {row["task"]: row["status"] for row in report["results"]}
        self.assertEqual(statuses, {11: "should_ask", 3: "needless_ask"})

    def test_prompt_mentions_image_and_question_rule(self):
        text = self.tool.drawing_prompt(self.items[0])
        self.assertIn("01.png", text)
        self.assertIn("не выдумывай", text)

    def test_guide_has_drawing_section(self):
        from mkga.ai.knowledge import guide_section
        self.assertIn("dimensions_read", guide_section("Деталь по чертежу или фото") or "")


class DimensionsTableTests(unittest.TestCase):
    def test_table_text(self):
        text = create_tools._dimensions_text({"dimensions_read": [
            {"name": "Ø наружный", "value": "32", "source": "вид сверху"},
            {"name": "L | длина", "value": "28"}]})
        self.assertIn("| Ø наружный | 32 | вид сверху |", text)
        self.assertIn("L / длина", text)       # вертикальная черта не ломает таблицу

    def test_no_table_without_rows(self):
        self.assertEqual(create_tools._dimensions_text({}), "")
        self.assertEqual(create_tools._dimensions_text({"dimensions_read": []}), "")

    def test_schema_accepts_dimensions_read(self):
        for tool in create_tools.TOOLS:
            if tool.name in ("recipe_preview", "recipe_create"):
                self.assertIn("dimensions_read", tool.input_schema["properties"])


if __name__ == "__main__":
    unittest.main()
