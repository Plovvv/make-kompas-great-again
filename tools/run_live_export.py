"""Живой тест экспорта по группам с ограничением по времени: зависшая группа не держит очередь на КОМПАС.

    python tools/run_live_export.py [секунд_на_группу]

КОМПАС должен быть уже запущен и без открытых документов. Каждая группа идёт отдельным процессом python: по истечении
времени он печатает, на какой строке стоял (`faulthandler`), и завершается сам; сам КОМПАС скрипт не трогает и не
закрывает. После первого зависания остальные группы не запускаются. DXF развёртки (он зависал) идёт последним.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GROUPS = (
    "tests.test_live_export.LiveAgentExportTests",
    "tests.test_live_export.LiveEmbodimentTests.test_recipe_table",
    "tests.test_live_export.LiveEmbodimentTests.test_kompas_embodiment",
    "tests.test_live_export.LiveExportTests",          # здесь развёртка листовой детали
)
_CHILD = ("import faulthandler, sys, unittest; faulthandler.dump_traceback_later(float(sys.argv[2]), exit=True); "
          "unittest.main(module=None, argv=['live', '-v', sys.argv[1]])")


def open_documents() -> int:
    sys.path.insert(0, str(ROOT))
    from mkga.core.kompas import connect

    return int(connect().app7.Documents.Count)


def run(limit: float) -> int:
    count = open_documents()
    if count:
        print(f"В КОМПАС открыто документов: {count}. Тест не запускался.")
        return 2
    env = dict(os.environ, MKGA_LIVE_KOMPAS="1", MKGA_LIVE_STEP_REOPEN="1", PYTHONUTF8="1")
    failed = 0
    for group in GROUPS:
        print(f"\n=== {time.strftime('%H:%M:%S')} {group}", flush=True)
        started = time.monotonic()
        try:
            code = subprocess.run([sys.executable, "-u", "-c", _CHILD, group, str(limit)], cwd=ROOT, env=env,
                                  timeout=limit + 30).returncode
        except subprocess.TimeoutExpired:
            code = -1
        seconds = time.monotonic() - started
        print(f"=== код {code}, {seconds:.0f} с", flush=True)
        if seconds >= limit:
            print("ЗАВИСАНИЕ: дальше не запускаю. Проверьте окна КОМПАС; принудительно его не закрывайте.")
            return 3
        failed += code != 0
    print(f"\nГрупп с ошибками: {failed} из {len(GROUPS)}. Открыто документов после: {open_documents()}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run(float(sys.argv[1]) if len(sys.argv) > 1 else 120.0))
