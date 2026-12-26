"""Картинки и гифки страниц модов (mods/<мод>/media) из снимков docs/images и записей КОМПАС.

    python tools/make_mod_media.py [папка с 05-catalog-din912.mp4, 06-catalog-series.mp4, 04-agent-edit.mp4]

Записи лежат в ветке video-0.4.0 (`video/`). Из них берётся только область 3D-модели КОМПАС: без вкладок, дерева
и окон. Без папки обновляются только снимки окон. Нужны Pillow и ffmpeg (инструменты разработки).
"""
import io
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
WINDOWS = {"components": "components", "agent": "agent", "bom": "bom", "export": "export",
           "materials": "materials-window", "visibility": "visibility", "versions": "versions",
           "automations": "automations", "explorer": "explorer",
           "oldversion": "oldversion"}
VIEWPORT = (620, 245, 1800, 965)      # область модели в кадре 1920x1080
VIEWPORT_SIZE = (VIEWPORT[2] - VIEWPORT[0], VIEWPORT[3] - VIEWPORT[1])
PARTS = (("05-catalog-din912", 28), ("06-catalog-series", 41), ("06-catalog-series", 57),
         ("06-catalog-series", 80), ("06-catalog-series", 98), ("06-catalog-series", 121))


def save(image: Image.Image, mod: str, name: str) -> None:
    path = ROOT / "mods" / mod / "media" / name
    path.parent.mkdir(exist_ok=True)
    image.quantize(256, dither=Image.Dither.NONE).save(path)
    print(path.relative_to(ROOT), image.size, path.stat().st_size // 1024, "KB")


def frame(video: Path, second: float, box=VIEWPORT) -> Image.Image:
    data = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(second), "-i", str(video), "-frames:v", "1",
                           "-f", "image2pipe", "-c:v", "png", "-"], check=True, capture_output=True).stdout
    return Image.open(io.BytesIO(data)).convert("RGB").crop(box)


def main() -> None:
    for mod, shot in WINDOWS.items():
        image = Image.open(ROOT / "docs" / "images" / f"{shot}-light.png").convert("RGB")
        small = image.copy()
        small.thumbnail((960, 620), Image.Resampling.LANCZOS)
        save(small, mod, "window.png")
        image.thumbnail((1600, 1040), Image.Resampling.LANCZOS)     # для масштаба экрана от 150 %
        save(image, mod, "window@2x.png")
    if len(sys.argv) < 2:
        return
    videos = Path(sys.argv[1])
    parts = [frame(videos / f"{name}.mp4", at) for name, at in PARTS]
    for name, size, colors in (("kompas.gif", (720, 439), 128), ("kompas@2x.gif", VIEWPORT_SIZE, 128)):
        frames = [f.resize(size, Image.Resampling.LANCZOS).quantize(colors, dither=Image.Dither.NONE) for f in parts]
        path = ROOT / "mods" / "components" / "media" / name
        frames[0].save(path, save_all=True, append_images=frames[1:], duration=1500, loop=0)
        print(path.relative_to(ROOT), size, path.stat().st_size // 1024, "KB")
    agent = frame(videos / "04-agent-edit.mp4", 557, (590, 220, 1810, 1070))
    save(agent.resize((760, 530), Image.Resampling.LANCZOS), "agent", "kompas.png")
    save(agent, "agent", "kompas@2x.png")


if __name__ == "__main__":
    main()
