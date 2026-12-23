"""Снимки окна ИИ-агента (A38) на демонстрационном разговоре: светлая и тёмная тема, узкая и широкая раскладка.

    xvfb-run -a -s "-screen 0 1700x1100x24" python3.12 tools/shoot_agent_window.py <папка>
    xvfb-run -a -s "-screen 0 1700x1100x24" python3.12 tools/shoot_agent_window.py --bench   # замер изменения размера

Нужны Tk и Pillow (инструмент разработки). Данных пользователя не читает: всё во временной папке.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "mods" / "agent"))
os.environ["MKGA_NO_UPDATE_CHECK"] = "1"

from PIL import ImageGrab  # noqa: E402

from mkga.ai.config import Config, Provider  # noqa: E402
from mkga.ai.credentials import MemoryKeyStore  # noqa: E402
from mkga.ai.history import HistoryStore  # noqa: E402
from mkga.runner import ModContext  # noqa: E402
from mkga.ui.theme import DARK, LIGHT  # noqa: E402
from mkga_agent.ui import AgentWindow  # noqa: E402

BENCH = "--bench" in sys.argv
OUT = Path(sys.argv[1]) if not BENCH else Path(tempfile.mkdtemp(prefix="mkga-agent-bench-"))
OUT.mkdir(parents=True, exist_ok=True)

DEMO = [
    ("user", "Сделай винт с шестигранником под ключ M8, длина 25"),
    ("assistant", "Нашёл в каталоге: **винт DIN 912**, типоразмер M8, длина 25. Перед созданием покажу, что получится:\n"
                  "- резьба M8, шаг 1,25\n- головка диаметром 13, высотой 8\n- шестигранник под ключ 6\n\n"
                  "Если всё верно, напишите «создавай»: запись файла откроет окно подтверждения."),
    ("user", "Создавай. И сделай отдельный файл с фаской 1 мм на конце."),
]


def bench(tmp: Path, messages: int = 30, steps: int = 24) -> None:
    """Время шага изменения ширины окна на длинной переписке с пузырями: медиана, p95, максимум (мс)."""
    import statistics
    config = Config(providers=[Provider(name="Ollama", kind="openai_compatible", base_url="http://127.0.0.1:9",
                                        model="qwen3", models=["qwen3"])], active="Ollama")
    config.path = tmp / "providers-bench.json"
    config.save()
    ctx = ModContext(mod_dir=tmp, data_dir=tmp / "data", mod_id="agent", connect=lambda: None)
    window = AgentWindow(ctx, palette=LIGHT, config=config, history=HistoryStore(tmp / "conv-bench"),
                         keys=MemoryKeyStore(), tools=[], auto_kompas=False)
    root = window.root
    root.geometry("1000x800+0+0")
    for _ in range(20):
        root.update()
    window._hide_start_screen()
    for index in range(messages):
        for role, text in DEMO[:2]:
            message = {"role": role, "content": [{"type": "text", "text": f"{text} ({index})"}]}
            (window.render.add_user if role == "user" else window.render.add_assistant)(f"{text} ({index})", message=message)
    widths = [380 + int(i * (1300 - 380) / steps) for i in range(steps)]
    widths += widths[::-1]
    times = []
    for width in widths:
        root.geometry(f"{width}x800")
        busy = 0.0
        deadline = time.perf_counter() + 0.3
        while time.perf_counter() < deadline:
            begin = time.perf_counter()
            root.update()
            busy += time.perf_counter() - begin
            time.sleep(0.01)
        times.append(busy * 1000)
    times.sort()
    print(f"шагов {len(times)}: медиана {statistics.median(times):.0f} мс, p95 {times[int(len(times)*0.95)-1]:.0f} мс, "
          f"максимум {times[-1]:.0f} мс (работа окна за шаг, без ожидания)")
    window.close()


def shoot(theme_name: str, size: str, tmp: Path) -> None:
    palette = DARK if theme_name == "dark" else LIGHT
    config = Config(providers=[Provider(name="Ollama", kind="openai_compatible", base_url="http://127.0.0.1:9",
                                        model="qwen3", models=["qwen3"], preset="openai")], active="Ollama")
    config.path = tmp / f"providers-{theme_name}-{size}.json"
    config.save()
    ctx = ModContext(mod_dir=tmp, data_dir=tmp / "data", mod_id="agent", connect=lambda: None)
    window = AgentWindow(ctx, palette=palette, config=config, history=HistoryStore(tmp / f"conv-{theme_name}-{size}"),
                         keys=MemoryKeyStore(), tools=[], auto_kompas=False)
    root = window.root
    width, height = (1450, 820) if size == "wide" else (460, 860)
    root.geometry(f"{width}x{height}+0+0")

    def pump(n=30):
        for _ in range(n):
            root.update()
            time.sleep(0.03)

    pump()
    window._hide_start_screen()
    for role, text in DEMO:
        message = {"role": role, "content": [{"type": "text", "text": text}]}
        if role == "user":
            window.render.add_user(text, message=message)
        else:
            window.render.add_assistant(text, message=message)
    window._input_set = None
    window._fill_input("Добавь отверстие под штифт")
    pump(40)
    time.sleep(0.4)
    root.update()
    x, y = root.winfo_rootx(), root.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + root.winfo_width(), y + root.winfo_height())).save(OUT / f"agent-{theme_name}-{size}.png")
    print("shot", theme_name, size)
    window.close()


tmp = Path(tempfile.mkdtemp(prefix="mkga-agent-shots-"))
if BENCH:
    bench(tmp)
    sys.exit(0)
for theme_name in ("light", "dark"):
    for size in ("narrow", "wide"):
        shoot(theme_name, size, tmp)
