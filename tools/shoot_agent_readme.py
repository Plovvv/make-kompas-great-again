"""Снимки ИИ-агента для mods/agent/README.md и корневого README: окно, меню «+», карточка автоматизации, набросок.

    xvfb-run -a -s "-screen 0 1700x1100x24" python3.12 tools/shoot_agent_readme.py docs/images

Нужны Tk и Pillow (инструмент разработки). Данные демонстрационные, всё во временной папке.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "mods" / "agent"))
TMP = Path(tempfile.mkdtemp(prefix="mkga-agent-readme-"))
os.environ["MKGA_NO_UPDATE_CHECK"] = "1"
os.environ["MKGA_HOME"] = str(TMP / "home")

from PIL import ImageGrab  # noqa: E402

from mkga import automations  # noqa: E402
from mkga.ai import sketch as sk  # noqa: E402
from mkga.ai import voice  # noqa: E402
from mkga.ai.config import Config, Provider  # noqa: E402
from mkga.ai.credentials import MemoryKeyStore  # noqa: E402
from mkga.ai.history import HistoryStore  # noqa: E402
from mkga.core.safe_io import BackupStore  # noqa: E402
from mkga.runner import ModContext  # noqa: E402
from mkga.ui.popup import PopupMenu  # noqa: E402
from mkga.ui.theme import DARK, LIGHT  # noqa: E402
from mkga_agent.sketch_ui import SketchWindow  # noqa: E402
from mkga_agent.ui import AgentWindow  # noqa: E402

OUT = Path(sys.argv[1])
AgentWindow._beside_text = lambda self: "Рядом с КОМПАС"      # снимок показывает окно, как в Windows
voice.supported = lambda: None                                  # и кнопку микрофона, как в Windows
store = BackupStore(TMP / "backups", trash=lambda p: p.unlink())


def automation(aid, name, description, params):
    return automations.Automation(id=aid, name=name, description=description, params=params,
                                  code="def run(ctx, params):\n    pass\n")


plate = automation("plita", "Плита по размерам",
                   "Строит плиту по ширине, высоте и толщине и сохраняет .m3d в выбранную папку.",
                   [automations.Param("width", "Ширина, мм", "number", 100),
                    automations.Param("height", "Высота, мм", "number", 60),
                    automations.Param("thickness", "Толщина, мм", "number", 8),
                    automations.Param("folder", "Папка результата", "folder")])
pdf = automation("pdf", "Чертежи в PDF", "Сохраняет чертежи из папки в PDF.", [])
automations.save(plate, store)
automations.save(pdf, store)
automations.save(pdf, store, replace=True)


def make(theme, size, tag):
    config = Config(providers=[Provider(name="Ollama", kind="openai_compatible", base_url="http://127.0.0.1:9",
                                        model="qwen3", models=["qwen3"], preset="openai")], active="Ollama")
    config.path = TMP / f"providers-{tag}.json"
    config.save()
    ctx = ModContext(mod_dir=TMP, data_dir=TMP / "data", mod_id="agent", connect=lambda: None)
    window = AgentWindow(ctx, palette=DARK if theme == "dark" else LIGHT, config=config,
                         history=HistoryStore(TMP / f"conv-{tag}"), keys=MemoryKeyStore(), tools=[],
                         auto_kompas=False)
    window.root.geometry(f"{size}+0+0")
    pump(window)
    return window


def pump(window, n=30):
    for _ in range(n):
        window.root.update()
        time.sleep(0.03)


def say(window, role, text):
    message = {"role": role, "content": [{"type": "text", "text": text}]}
    (window.render.add_user if role == "user" else window.render.add_assistant)(text, message=message)


def grab(window, widget, name, crop=None):
    pump(window)
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    image = ImageGrab.grab(bbox=(x, y, x + widget.winfo_width(), y + widget.winfo_height()))
    (image.crop(crop(image)) if crop else image).save(OUT / f"{name}.png")
    print("shot", name)


for theme in ("light", "dark"):
    window = make(theme, "1150x660", f"main-{theme}")
    window._hide_start_screen()
    say(window, "user", "Сделай винт с шестигранником под ключ M8, длина 25")
    say(window, "assistant", "Нашёл в каталоге: **винт DIN 912 M8 × 25**. Перед созданием покажу, что получится:\n"
                             "- резьба M8, шаг 1,25\n- головка диаметром 13, высотой 8\n- шестигранник под ключ 6\n\n"
                             "Если всё верно, напишите «создавай»: перед записью файла появится окно подтверждения.")
    say(window, "user", "Создавай. И добавь фаску 1 мм на конце.")
    window._fill_input("Добавь отверстие под штифт")
    grab(window, window.root, f"agent-{theme}")
    window.close()

    window = make(theme, "1000x700", f"menu-{theme}")
    window._show_plus_menu()
    pump(window)
    session = PopupMenu._active
    labels = [item.label for item in session.menu.items]
    index = labels.index("Вернуть прежнюю версию")
    session.open_submenu(0, index)
    pump(window)
    session.open_submenu(1, 0)
    pump(window)
    right = max(p.x + p.width for p in session.panels) - window.root.winfo_rootx()
    top = min(p.y for p in session.panels) - window.root.winfo_rooty()
    grab(window, window.root, f"agent-menu-{theme}",
         crop=lambda im: (0, max(0, top - 30), min(im.width, right + 30), im.height))
    session.menu.close()
    window.close()

    window = make(theme, "760x620", f"card-{theme}")
    window._hide_start_screen()
    say(window, "user", "Сделай автоматизацию: плита по моим размерам")
    say(window, "assistant", "Готово, сохранил автоматизацию «Плита по размерам». Запустить можно кнопкой ниже.")
    window.render.add_automation_card(plate)
    grab(window, window.root, f"agent-automation-card-{theme}")
    window.close()

    window = make(theme, "1000x700", f"sketch-{theme}")
    base = (ROOT / "mods" / "agent" / "media" / "kompas.png").read_bytes()
    top = SketchWindow(window.root, base, "Изометрия", theme=window.theme)
    pump(window)
    w, h = top.img_w, top.img_h
    red = (230, 40, 40)
    top.sketch.add(sk.Shape("circle", [(w * .42, h * .40), (w * .54, h * .56)], red, 5))
    top.sketch.add(sk.Shape("label", [(w * .72, h * .26)], red, 5, "здесь отверстие"))
    top.sketch.add(sk.Shape("line", [(w * .54, h * .45), (w * .70, h * .29)], red, 5))
    top._redraw()
    grab(window, top, f"agent-sketch-{theme}")
    top.destroy()
    window.close()
