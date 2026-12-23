"""Образец автоматизации для тестов и docs/AUTOMATIONS.md: плита по размерам, сохраняется .m3d в выбранную папку."""

PLATE_NAME = "Плита по размерам"
PLATE_PARAMS = [
    {"name": "w", "label": "Ширина, мм", "type": "float", "default": 40},
    {"name": "h", "label": "Высота, мм", "type": "float", "default": 30},
    {"name": "t", "label": "Толщина, мм", "type": "float", "default": 5},
    {"name": "folder", "label": "Папка результата", "type": "folder"},
]
PLATE_CODE = '''
from pathlib import Path

from mkga.core.recipe_build import build


def run(ctx, params):
    w, h, t = params["w"], params["h"], params["t"]
    recipe = {"schema": 1, "name": "Плита", "ops": [
        {"op": "sketch", "id": "s", "plane": "XOY",
         "shapes": [{"rect": {"x": -w / 2, "y": -h / 2, "w": w, "h": h}}]},
        {"op": "extrude", "sketch": "s", "depth": t}]}
    result = build(recipe, ctx.kompas())
    try:
        path = Path(params["folder"]) / f"Плита_{w:g}x{h:g}x{t:g}.m3d"
        with ctx.session("Плита по размерам") as s:
            result.part.save_as(s, path)
        ctx.log(f"Сохранено: {path.name}, объём {result.volume_mm3:.1f} мм3")
        return round(result.volume_mm3, 3)
    finally:
        result.close()
'''
