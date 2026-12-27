"""Оценка точности ИИ по рецептам деталей: 16 нормативных заданий (задача A10).

Набор заданий и формулы ожидаемого объёма лежат в `docs/benchmarks/tasks.json`; описание формата
рецепта берётся дословно из `docs/AI_AND_VERSIONS.md`, раздел 4.1. Инструмент ничего не пишет, кроме
необязательного отчёта `--json`, и всегда закрывает построенные документы без сохранения.

    python tools/bench_recipes.py prompts                 # готовые тексты запросов для любой модели
    python tools/bench_recipes.py prompt 3                # только задание 3
    python tools/bench_recipes.py score docs/benchmarks/recipes --fake-kompas --json run.json
    python tools/bench_recipes.py table run.json          # Markdown: модель x задание

Папка для `score`: файлы `NN-<модель>.mkga.json`, где NN это номер задания 01..16. Статусы в отчёте:
`ok` (объём сошёлся, расхождение габарита только отмечается), `recipe_error` (рецепт не разобран
или выражения не вычисляются), `build_error` (КОМПАС не построил или не сошёлся `expect`),
`volume_mismatch` (построилось, но объём отличается больше чем на 1e-3 относительно).

Фейковый КОМПАС (`--fake-kompas`) проверяет только разбор и упрощённую геометрию: это НЕ живой прогон,
и отчёт прямо это помечает.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:      # запуск как `python tools/bench_recipes.py`
    sys.path.insert(0, str(ROOT))

TASKS_PATH = ROOT / "docs" / "benchmarks" / "tasks.json"
DOC_PATH = ROOT / "docs" / "AI_AND_VERSIONS.md"
EXAMPLE_PATH = ROOT / "docs" / "recipes" / "01-bushing.mkga.json"

TASK_COUNT = 16             # заданий в tasks.json
VOLUME_TOL = 1e-3           # относительный допуск объёма (как в задании A10)
EXTENTS_TOL_MM = 0.05       # допуск габарита; расхождение отмечается, но не считается провалом
FAKE_NOTE = "фейковый КОМПАС, не живой прогон"
DRAWINGS_DIR = ROOT / "docs" / "benchmarks" / "drawings"
STATUSES = ("ok", "recipe_error", "build_error", "volume_mismatch", "asked", "should_ask", "needless_ask")
_STATUS_LABELS = {"ok": "ок", "recipe_error": "рец.", "build_error": "постр.",
                  "volume_mismatch": "объём", "asked": "вопрос", "should_ask": "не спросил",
                  "needless_ask": "лишний вопрос"}

#: Имя файла рецепта: `NN-<модель>.mkga.json`.
_FILE_RE = re.compile(r"^(?P<task>\d{2})-(?P<model>.+)\.mkga\.json$")
#: Ответ-вопрос на неполный чертёж (A30): `NN-<модель>.question.txt`.
_QUESTION_RE = re.compile(r"^(?P<task>\d{2})-(?P<model>.+)\.question\.txt$")


# --- задания --------------------------------------------------------------------------------------

def load_tasks(path: Path = TASKS_PATH) -> list[dict]:
    """Прочитать и проверить нормативные задания (16 штук, id 1..16)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"не удалось прочитать задания {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise ValueError("tasks.json: ожидается объект с полем schema: 1")
    tasks = data.get("tasks")
    if not isinstance(tasks, list) or len(tasks) != TASK_COUNT:
        raise ValueError(f"tasks.json: ожидается ровно {TASK_COUNT} заданий")
    for index, task in enumerate(tasks, 1):
        if not isinstance(task, dict) or task.get("id") != index:
            raise ValueError(f"tasks.json: задание номер {index} должно иметь id {index}")
        for key in ("prompt", "volume_formula", "extents_mm"):
            if key not in task:
                raise ValueError(f"tasks.json: у задания {index} нет поля {key}")
        if not isinstance(task["prompt"], str) or not task["prompt"].strip():
            raise ValueError(f"tasks.json: у задания {index} пустой текст")
        extents = task["extents_mm"]
        if (not isinstance(extents, list) or len(extents) != 3
                or any(not isinstance(v, (int, float)) or isinstance(v, bool) for v in extents)):
            raise ValueError(f"tasks.json: extents_mm задания {index} это три числа")
    return tasks


def evaluate_formula(formula: str) -> float:
    """Вычислить нашу формулу объёма (pi, sqrt) безопасным разбором `mkga.core.expr`."""
    try:
        # Тот же безопасный разбор AST, что и у выражений рецепта (без eval): pi, sqrt, + - * / **.
        from mkga.core.expr import number
        value = number(str(formula), {})
    except Exception as exc:
        raise ValueError(f"формула {formula!r} не вычисляется: {exc}") from exc
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"формула {formula!r} дала не конечное число: {value!r}")
    return float(value)


def expected_volume(task: dict) -> float:
    """Ожидаемый объём задания, мм³."""
    return evaluate_formula(task["volume_formula"])


# --- чертежи (A30) -------------------------------------------------------------------------------

def load_drawings(path: Path | None = None) -> list[dict]:
    """Набор чертежей A30: `docs/benchmarks/drawings/drawings.json` (создаёт `tools/gen_drawing_set.py`)."""
    path = Path(path) if path else DRAWINGS_DIR / "drawings.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"не удалось прочитать набор чертежей {path}: {exc}") from exc
    items = data.get("drawings") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise ValueError("drawings.json: ожидается непустой список drawings")
    for index, item in enumerate(items, 1):
        if not isinstance(item, dict) or item.get("id") != index or item.get("kind") not in ("build", "ask"):
            raise ValueError(f"drawings.json: чертёж номер {index} должен иметь id {index} и kind build|ask")
        if item["kind"] == "build":
            for key in ("volume_mm3", "extents_mm", "mass_g"):
                if key not in item:
                    raise ValueError(f"drawings.json: у чертежа {index} нет поля {key}")
    return items


def drawing_task(item: dict) -> dict:
    """Чертёж как задание для `_score_file` (формула объёма это готовое число)."""
    return {"id": item["id"], "prompt": item["title"], "volume_formula": repr(float(item["volume_mm3"])),
            "extents_mm": item["extents_mm"], "mass_g": item["mass_g"]}


def drawing_prompt(item: dict, section: str | None = None, example: str | None = None,
                   guide: str | None = None) -> str:
    """Запрос по чертежу: картинка прикладывается отдельно (путь в тексте), ответ либо рецепт, либо вопрос."""
    section = recipe_format_section() if section is None else section
    example = example_recipe_text() if example is None else example
    text = "\n".join([
        "Ты инженер-конструктор и помощник, который описывает деталь для КОМПАС-3D "
        "текстовым рецептом MKGA (JSON, schema 1).",
        "",
        f"Чертёж {item['id']}: приложен как картинка {item['image']}. Единицы — миллиметры.",
        "Деталь нужно построить по размерам на чертеже. Если размер, без которого форма неизвестна, не проставлен "
        "или не читается, не выдумывай его: ответь ТОЛЬКО списком вопросов человеку (строки с «?»), без рецепта.",
        "",
        "Формат рецепта (docs/AI_AND_VERSIONS.md, раздел 4.1, нормативный):",
        section,
        "",
        "Пример готового рецепта (docs/recipes/01-bushing.mkga.json):",
        "```json",
        example,
        "```",
        "",
        "Иначе ответь ТОЛЬКО JSON-объектом рецепта: без пояснений, без markdown и без ```.",
    ])
    if guide:
        text += "\n\n" + GUIDE_HEADING + "\n\n" + guide
    return text


# --- тексты запросов ------------------------------------------------------------------------------

def recipe_format_section(path: Path = DOC_PATH) -> str:
    """Раздел 4.1 `docs/AI_AND_VERSIONS.md` дословно: от заголовка до следующего заголовка."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.startswith("### 4.1."))
    except StopIteration:
        raise ValueError(f"в {path} нет раздела 4.1") from None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("#")), len(lines))
    return "\n".join(lines[start:end]).strip()


def example_recipe_text(path: Path = EXAMPLE_PATH) -> str:
    """Один готовый рецепт из `docs/recipes` (пример формата, а не ответ на задание)."""
    return Path(path).read_text(encoding="utf-8").strip()


GUIDE_HEADING = "## Руководство по моделированию MKGA"


def full_guide() -> str:
    """Полное руководство A18 из пакета (для флага `--guide`)."""
    from mkga.ai.knowledge import guide_text
    return guide_text()


def format_prompt(task: dict, section: str | None = None, example: str | None = None,
                  guide: str | None = None) -> str:
    """Готовый текст запроса для модели: роль, задание, формат, пример, требование только JSON.

    `guide` (флаг `--guide`) добавляется в конец под отдельным заголовком; без него текст не меняется.
    """
    section = recipe_format_section() if section is None else section
    example = example_recipe_text() if example is None else example
    text = "\n".join([
        "Ты инженер-конструктор и помощник, который описывает деталь для КОМПАС-3D "
        "текстовым рецептом MKGA (JSON, schema 1).",
        "",
        f"Задание {task['id']} из {TASK_COUNT}. Единицы — миллиметры.",
        "Текст задания:",
        task["prompt"],
        "",
        "Формат рецепта (docs/AI_AND_VERSIONS.md, раздел 4.1, нормативный):",
        section,
        "",
        "Пример готового рецепта (docs/recipes/01-bushing.mkga.json):",
        "```json",
        example,
        "```",
        "",
        "Ответь ТОЛЬКО JSON-объектом рецепта: без пояснений, без markdown и без ```.",
    ])
    if guide:
        text += "\n\n" + GUIDE_HEADING + "\n\n" + guide
    return text


# --- разбор ответов -------------------------------------------------------------------------------

def strip_fences(text: str) -> str:
    """Убрать обёртку ```json ... ```, если модель её добавила."""
    lines = text.strip().splitlines()
    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def parse_file_name(path: Path) -> tuple[int, str] | None:
    """Номер задания и имя модели из `NN-<модель>.mkga.json` (иначе None)."""
    match = _FILE_RE.match(Path(path).name)
    if not match:
        return None
    return int(match.group("task")), match.group("model")


def sorted_extents(bbox) -> list[float] | None:
    """Отсортированные по возрастанию размеры габарита (модель сама выбирает ориентацию)."""
    if bbox is None or len(bbox) != 6:
        return None
    sizes = [abs(float(bbox[axis + 3]) - float(bbox[axis])) for axis in range(3)]
    return sorted(round(size, 9) for size in sizes)


def extents_match(got, expected, tol_mm: float = EXTENTS_TOL_MM) -> bool:
    if got is None or len(got) != len(expected):
        return False
    return all(abs(float(a) - float(b)) <= tol_mm for a, b in zip(got, expected))


# --- прогон ---------------------------------------------------------------------------------------

def _connect(fake_kompas: bool):
    if fake_kompas:
        from mkga.core.fake import make_fake_kompas
        return make_fake_kompas()
    from mkga.core.kompas import connect
    try:
        return connect()
    except Exception as exc:
        raise SystemExit(f"не удалось подключиться к КОМПАСу: {exc}") from exc


def _score_file(path: Path, task: dict, kompas) -> dict:
    """Разобрать и построить один рецепт; документ закрывается без сохранения в любом случае."""
    from mkga.core.recipe import RecipeError, build, evaluate, parse

    expected = expected_volume(task)
    row = {
        "task": task["id"],
        "model": None,
        "file": path.name,
        "status": None,
        "volume_mm3": None,
        "expected_volume_mm3": round(expected, 6),
        "volume_rel_error": None,
        "extents_mm": None,
        "expected_extents_mm": task["extents_mm"],
        "extents_ok": False,
        "error": "",
    }
    try:
        text = strip_fences(path.read_text(encoding="utf-8-sig"))
        recipe = evaluate(parse(text))
    except RecipeError as exc:
        row["status"] = "recipe_error"
        row["error"] = str(exc)
        return row
    except (OSError, UnicodeError) as exc:
        row["status"] = "recipe_error"
        row["error"] = f"не удалось прочитать файл: {exc}"
        return row

    result = None
    try:
        result = build(recipe, kompas)
        volume = float(result.volume_mm3)
        extents = sorted_extents(result.bbox_mm)
    except RecipeError as exc:
        row["status"] = "build_error"
        row["error"] = str(exc)
        return row
    except Exception as exc:  # отказ КОМПАСа не должен ронять весь прогон
        row["status"] = "build_error"
        row["error"] = f"{type(exc).__name__}: {exc}".strip()
        return row
    finally:
        if result is not None:
            try:
                result.close()      # созданный нами документ закрываем всегда, без сохранения
            except Exception:
                pass

    row["volume_mm3"] = round(volume, 6)
    row["volume_rel_error"] = abs(volume - expected) / expected
    row["extents_mm"] = extents
    row["extents_ok"] = extents_match(extents, task["extents_mm"])
    if row["volume_rel_error"] > VOLUME_TOL:
        row["status"] = "volume_mismatch"
        row["error"] = (f"объём {volume:.4f} мм³ отличается от ожидаемого {expected:.4f} мм³ "
                        f"на {row['volume_rel_error']:.2e} (допуск {VOLUME_TOL:.0e})")
    else:
        row["status"] = "ok"
    return row


def _score_question(path: Path, item: dict) -> dict:
    """Ответ-вопрос на чертёж без нужного размера (задание kind=ask): вопрос с «?» это успех."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        return {"task": item["id"], "model": None, "file": path.name, "status": "recipe_error",
                "error": f"не удалось прочитать файл: {exc}"}
    asked = "?" in text and "{" not in text
    return {"task": item["id"], "model": None, "file": path.name,
            "status": "asked" if asked else "should_ask",
            "error": "" if asked else "ответ не похож на вопрос человеку"}


def score(folder: Path, kompas=None, fake_kompas: bool = False, from_drawing: bool = False) -> dict:
    """Построить все рецепты из папки и сверить объём и габарит с заданиями (или чертежами A30)."""
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError(f"папка с рецептами не найдена: {folder}")
    drawings = {item["id"]: item for item in load_drawings()} if from_drawing else {}
    tasks = ({number: drawing_task(item) for number, item in drawings.items() if item["kind"] == "build"}
             if from_drawing else {task["id"]: task for task in load_tasks()})
    if kompas is None:
        kompas = _connect(fake_kompas)
    try:
        version = ".".join(str(part) for part in kompas.version)
    except Exception:
        version = ""

    results = []
    for path in sorted(folder.glob("*.mkga.json")):
        parsed = parse_file_name(path)
        if parsed is not None and from_drawing and drawings.get(parsed[0], {}).get("kind") == "ask":
            results.append({"task": parsed[0], "model": parsed[1], "file": path.name, "status": "should_ask",
                            "error": "чертёж неполный: нужен вопрос, а не рецепт"})
            continue
        if parsed is None or parsed[0] not in tasks:
            print(f"пропущен файл {path.name}: ожидается NN-<модель>.mkga.json, NN = номер задания",
                  file=sys.stderr)
            continue
        number, model = parsed
        row = _score_file(path, tasks[number], kompas)
        row["model"] = model
        if from_drawing and row.get("volume_mm3") is not None:
            row["mass_g"] = round(row["volume_mm3"] * drawings[number]["density_g_cm3"] / 1000, 4)
            row["expected_mass_g"] = drawings[number]["mass_g"]
        results.append(row)
    if from_drawing:
        for path in sorted(folder.glob("*.question.txt")):
            match = _QUESTION_RE.match(path.name)
            item = drawings.get(int(match.group("task"))) if match else None
            if item is None:
                continue
            if item["kind"] != "ask":       # размеры на чертеже есть, а модель спросила: это провал
                results.append({"task": item["id"], "model": match.group("model"), "file": path.name,
                                "status": "needless_ask", "error": "все размеры проставлены, вопрос лишний"})
                continue
            row = _score_question(path, item)
            row["model"] = match.group("model")
            results.append(row)
    return {
        "from_drawing": bool(from_drawing),
        "schema": 1,
        "fake_kompas": bool(fake_kompas),
        "note": FAKE_NOTE if fake_kompas else "",
        "kompas_version": version,
        "tasks_total": len(tasks),
        "results": results,
    }


# --- сводная таблица ------------------------------------------------------------------------------

def load_report(path: Path) -> dict:
    """Прочитать отчёт `score` (только чтение)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"не удалось прочитать отчёт {path}: {exc}") from exc
    if (not isinstance(data, dict) or data.get("schema") != 1
            or not isinstance(data.get("results"), list)):
        raise ValueError(f"отчёт {path}: ожидается schema: 1 и список results")
    return data


def _cell(statuses: list[str] | None) -> str:
    if not statuses:
        return "—"
    ok = sum(1 for status in statuses if status in ("ok", "asked"))
    if ok == len(statuses):
        return _STATUS_LABELS[statuses[0]] if statuses[0] == "asked" else "ок"
    if ok:
        return f"ок {ok}/{len(statuses)}"
    label = _STATUS_LABELS[statuses[0]]
    return label if len(statuses) == 1 else f"{label} 0/{len(statuses)}"


def render_table(reports: list[dict], from_drawing: bool = False) -> str:
    """Markdown-таблица «модель × задание»; доля успешных — средняя по прогонам модели."""
    ids = [item["id"] for item in load_drawings()] if from_drawing else [task["id"] for task in load_tasks()]
    cells: dict[tuple[str, int], list[str]] = {}
    shares: dict[str, list[float]] = {}
    for report in reports:
        by_model: dict[str, list[dict]] = {}
        for row in report["results"]:
            by_model.setdefault(row["model"], []).append(row)
        for model, rows in by_model.items():
            shares.setdefault(model, []).append(
                sum(1 for row in rows if row["status"] == "ok") / len(rows))
            for row in rows:
                cells.setdefault((model, row["task"]), []).append(row["status"])
            shares[model][-1] = (sum(1 for row in rows if row["status"] in ("ok", "asked")) / len(rows)
                                 if from_drawing else shares[model][-1])

    lines = []
    if any(report.get("fake_kompas") for report in reports):
        lines.append(f"**Внимание: {FAKE_NOTE}.**")
        lines.append("")
    lines.append("| Модель | " + " | ".join(str(number) for number in ids) + " | Успешных |")
    lines.append("|" + "---|" * (len(ids) + 2))
    for model in sorted(shares):
        row = [f"| {model} "]
        for number in ids:
            row.append(f"| {_cell(cells.get((model, number)))} ")
        mean = sum(shares[model]) / len(shares[model])
        row.append(f"| {mean * 100:.1f}% |")
        lines.append("".join(row))
    return "\n".join(lines)


# --- командная строка -----------------------------------------------------------------------------

def _print_result(row: dict) -> None:
    if row["status"] == "asked":
        text = "ок: модель задала вопрос, как и нужно"
    elif row["status"] in ("should_ask", "needless_ask"):
        text = f"{row['status']}: {row['error']}"
    elif row["status"] == "ok":
        note = "" if row["extents_ok"] else " (габарит отличается, не провал)"
        text = f"ok, объём {row['volume_mm3']:.3f} мм³{note}"
    elif row["status"] == "volume_mismatch":
        text = (f"volume_mismatch: объём {row['volume_mm3']:.3f} вместо "
                f"{row['expected_volume_mm3']:.3f} мм³")
    else:
        text = f"{row['status']}: {row['error']}"
    print(f"{row['file']}: {text}")


def main(argv: list[str] | None = None) -> int:
    from mkga.console import ensure_utf8_output
    ensure_utf8_output()

    parser = argparse.ArgumentParser(
        prog="bench_recipes.py",
        description="Оценка точности ИИ по 16 заданиям на рецепты деталей (A10).")
    commands = parser.add_subparsers(dest="cmd", required=True)

    prompts = commands.add_parser("prompts", help="напечатать тексты запросов для всех 16 заданий")
    prompts.add_argument("--guide", action="store_true",
                         help="добавить в конец полное руководство по моделированию (A18)")
    single = commands.add_parser("prompt", help="напечатать текст запроса одного задания")
    single.add_argument("number", type=int, help="номер задания 1..16")
    single.add_argument("--guide", action="store_true",
                        help="добавить в конец полное руководство по моделированию (A18)")

    scoring = commands.add_parser("score", help="построить рецепты из папки и сверить с формулами")
    scoring.add_argument("folder", type=Path, help="папка с файлами NN-<модель>.mkga.json")
    scoring.add_argument("--from-drawing", action="store_true",
                         help="задания из чертежей docs/benchmarks/drawings (A30): объём, габарит и масса")
    scoring.add_argument("--fake-kompas", action="store_true", help="фейковый КОМПАС (не живой прогон)")
    scoring.add_argument("--json", dest="json_out", type=Path, help="записать отчёт в этот файл")

    table = commands.add_parser("table", help="Markdown-таблица по отчётам score")
    table.add_argument("reports", nargs="+", type=Path, help="отчёты score.json")
    table.add_argument("--from-drawing", action="store_true", help="колонки по чертежам A30")

    drawing = commands.add_parser("drawing-prompt", help="текст запроса по чертежу A30 (картинку приложить)")
    drawing.add_argument("number", type=int, help="номер чертежа")
    drawing.add_argument("--guide", action="store_true", help="добавить полное руководство по моделированию")

    args = parser.parse_args(argv)
    if args.cmd == "prompts":
        tasks = load_tasks()
        section, example = recipe_format_section(), example_recipe_text()
        guide = full_guide() if args.guide else None
        for task in tasks:
            print(format_prompt(task, section, example, guide))
            print("\n" + "=" * 72 + "\n")
        return 0
    if args.cmd == "prompt":
        tasks = {task["id"]: task for task in load_tasks()}
        if args.number not in tasks:
            raise SystemExit("номер задания должен быть от 1 до 16")
        guide = full_guide() if args.guide else None
        print(format_prompt(tasks[args.number], guide=guide))
        return 0
    if args.cmd == "drawing-prompt":
        items = {item["id"]: item for item in load_drawings()}
        if args.number not in items:
            raise SystemExit(f"номер чертежа должен быть от 1 до {len(items)}")
        print(drawing_prompt(items[args.number], guide=full_guide() if args.guide else None))
        return 0
    if args.cmd == "score":
        try:
            report = score(args.folder, fake_kompas=args.fake_kompas, from_drawing=args.from_drawing)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        if report["fake_kompas"]:
            print(f"Внимание: {FAKE_NOTE}.")
        for row in report["results"]:
            _print_result(row)
        ok = sum(1 for row in report["results"] if row["status"] in ("ok", "asked"))
        print(f"Итого: {ok}/{len(report['results'])} ok"
              + (f", КОМПАС {report['kompas_version']}" if report["kompas_version"] else ""))
        if args.json_out is not None:
            args.json_out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                     encoding="utf-8")
        return 0
    try:
        reports = [load_report(path) for path in args.reports]
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print(render_table(reports, from_drawing=args.from_drawing))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
