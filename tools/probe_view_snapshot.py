"""Исследование A37: снимок ТЕКУЩЕГО вида модели в КОМПАС и чтение ориентации вида.

Нужен ЗАПУЩЕННЫЙ КОМПАС (v25). Скрипт создаёт СВОЮ видимую деталь (цилиндр с отверстием), закрывает её без
сохранения и ничего больше не трогает. Документы человека не затрагиваются и не закрываются.

    python tools/probe_view_snapshot.py [папка_для_картинок]

Печатает JSON: что вышло у SaveAsToRasterFormat по активному документу (размер картинки), имена членов
интерфейсов, связанных с видом (View, Orient, Projection, Camera), и значения, которые удалось прочитать.
"""

from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core.api5 import Api5  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402

WORDS = ("view", "orient", "project", "camera", "zoom", "rotat")


def member_names(obj) -> list[str]:
    """Имена членов IDispatch-объекта из его библиотеки типов (только подходящие под WORDS)."""
    names: list[str] = []
    try:
        ti = obj._oleobj_.GetTypeInfo()
        attr = ti.GetTypeAttr()
        for i in range(attr.cFuncs):
            name = ti.GetNames(ti.GetFuncDesc(i).memid)[0]
            if any(w in name.lower() for w in WORDS):
                names.append(name)
    except Exception as e:  # noqa: BLE001
        names.append(f"<ошибка: {e}>")
    return sorted(set(names))


def png_size(data: bytes):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    return None


def snapshot(kompas, api, out_dir: Path, name: str, report: dict) -> None:
    kobj = api.query(kompas.api5, "KompasObject")
    doc3d = api.call(kobj, "ActiveDocument3D")
    if doc3d is None:
        report[name] = "ActiveDocument3D вернул None"
        return
    d3 = api.query(doc3d, "ksDocument3D")
    params = api.call(d3, "RasterFormatParam")
    params.format = 0
    params.colorBPP = 24
    params.extResolution = 150
    params.extScale = 1.0
    target = out_dir / f"{name}.png"
    ok = api.call(d3, "SaveAsToRasterFormat", str(target), params)
    data = target.read_bytes() if target.is_file() else b""
    report[name] = {"ok": bool(ok), "bytes": len(data), "size": png_size(data)}


def main(argv: list[str]) -> int:
    ensure_utf8_output()
    out_dir = Path(argv[0]) if argv else Path(tempfile.mkdtemp(prefix="mkga-viewshot-"))
    out_dir.mkdir(parents=True, exist_ok=True)
    kompas = connect()
    api = Api5()
    report: dict = {"out": str(out_dir), "version": list(kompas.version)}
    part = Part.new(kompas, visible=True)
    try:
        with part.sketch("XOY") as sk:
            sk.circle(0, 0, 10)
        part.extrude(sk, 20)
        with part.sketch("XOY") as hole:
            hole.circle(0, 0, 3)
        part.cut_extrude(hole, direction="both")
        part.verify_volume(math.pi * (10 ** 2 - 3 ** 2) * 20, 1e-6)
        doc = part.doc
        report["api7_doc_members"] = member_names(doc)
        try:
            report["api5_members"] = sorted(
                n for n in api.member_ids("ksDocument3D")[1] if any(w in n.lower() for w in WORDS))
        except Exception as e:  # noqa: BLE001
            report["api5_members"] = f"<ошибка: {e}>"
        for attr in ("ViewProjectionManager", "ViewsAndLayersManager", "Views"):
            try:
                value = getattr(doc, attr)
                report[attr] = member_names(value)
                for sub in ("CurrentProjection", "Current", "ActiveView", "Count"):
                    try:
                        report[f"{attr}.{sub}"] = str(getattr(value, sub))
                    except Exception as e:  # noqa: BLE001
                        report[f"{attr}.{sub}"] = f"<{type(e).__name__}>"
            except Exception as e:  # noqa: BLE001
                report[attr] = f"<ошибка: {type(e).__name__}: {e}>"
        try:
            snapshot(kompas, api, out_dir, "current-view", report)
        except Exception as e:  # noqa: BLE001
            report["current-view"] = f"<ошибка: {e}>"
    finally:
        part.close()
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
