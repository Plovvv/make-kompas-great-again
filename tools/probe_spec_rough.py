"""Проба: неуказанная шероховатость в правом верхнем углу чертежа КОМПАС v25 (задача A29).

Создаёт СВОЙ пустой чертёж (скрытый, закрывается без сохранения), чужие документы не трогает. Ищет, где в API
живёт «Неуказанная шероховатость»: свойства и методы документа с «Rough» в имени (библиотека типов), затем пробует
прочитать и задать текст. Результат печатается; ничего не записывается на диск.

    python tools/probe_spec_rough.py
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import constants as C  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402


def step(name, func):
    print(f"\n=== {name} ===")
    try:
        out = func()
        print("ОК", "" if out is None else out)
        return out
    except Exception:      # noqa: BLE001 - проба: записать и идти дальше
        traceback.print_exc()
        return None


def main() -> int:
    ensure_utf8_output()
    kompas = connect()
    doc = kompas.new_document(C.ksDocumentDrawing, False)
    try:
        step("имена с Rough у документа", lambda: sorted(n for n in dir(doc) if "ough" in n))
        for name in ("SpecRough", "SpecRoughness", "UnspecifiedRoughness", "Rough"):
            step(f"doc.{name}", lambda n=name: repr(getattr(doc, n)))
        spec = step("SpecRough объект", lambda: getattr(doc, "SpecRough"))
        if spec is not None:
            step("члены SpecRough", lambda: sorted(n for n in dir(spec) if not n.startswith("_")))
            for prop in ("Text", "Type", "Sign", "SignType", "Parameter", "Present", "Show", "Visible"):
                step(f"SpecRough.{prop}", lambda p=prop: repr(getattr(spec, p)))
            step("SpecRough.Text='Ra 10'", lambda: setattr(spec, "Text", "Ra 10"))
            step("SpecRough.Update", lambda: spec.Update())
            step("после Update Text", lambda: repr(spec.Text))
    finally:
        kompas.close_document(doc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
