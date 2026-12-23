"""Живая проба развёртки листовой детали и сгиба по эскизу (A25), v25. Скрытые НОВЫЕ документы, ничего не сохраняет.

    python tools/probe_unfold_live.py [list|unfold|sketchbend]     (нужен запущенный КОМПАС; одна именованная проба)
list: имена типовой библиотеки со словами Unfold/Flat/Develop/Развёр и члены ISheetMetalContainer.
unfold: отгиб 90 градусов, затем перебор способов получить развёртку, печать объёма и габарита.
sketchbend: сгиб по эскизу на верхней грани (осторожно: прежняя проба на XOY давала серверную ошибку COM).
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import com_iface, inspect3d  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402

PATTERN = re.compile(r"unfold|unbend|flat|develop|sheetmetal|bendsketch|SketchBend", re.I)


def list_names() -> None:
    import pythoncom
    from mkga.core.typelib import _type_name
    tlb = pythoncom.LoadRegTypeLib("{69AC2981-37C0-4379-84FD-5DD2F3C0A520}", 1, 0, 0)
    for i in range(tlb.GetTypeInfoCount()):
        ti = tlb.GetTypeInfo(i)
        attr = ti.GetTypeAttr()
        iname = tlb.GetDocumentation(i)[0]
        hit_iface = PATTERN.search(iname)
        for j in range(attr.cFuncs):
            fd = ti.GetFuncDesc(j)
            name = ti.GetNames(fd.memid)[0]
            if hit_iface or PATTERN.search(name):
                try:
                    ret = _type_name(ti, fd.rettype[0] if isinstance(fd.rettype, tuple) else fd.rettype)
                except Exception:  # noqa: BLE001
                    ret = "?"
                print(f"{iname}.{name} -> {ret}")


def new_bent(kompas):
    part = Part.new(kompas)
    with part.sketch("XOY") as sk:
        sk.rect(-40, -30, 80, 60)
    part.sheet_body(sk, 2.0, 3.0)
    edge = [e for e in part.edges() if e.kind == "line" and abs(e.start[0] - 40) < 1e-6 and abs(e.end[0] - 40) < 1e-6
            and e.length > 59][0]
    part.sheet_flange(edge, 90.0, 20.0, 3.0, up=True)
    return part


def report(part, label):
    try:
        print(f"  {label}: объём {part.volume_mm3:.3f}, габарит {inspect3d.read_bounds(part.top)}")
    except Exception as exc:  # noqa: BLE001
        print(f"  {label}: не прочитано: {exc}")


def unfold(kompas):
    part = new_bent(kompas)
    try:
        report(part, "с отгибом")
        for member in ("SheetMetalUnfolds", "SheetMetalDevelopments", "SheetMetalFlatPatterns", "SheetMetalUnbends",
                       "SheetMetalFlats"):
            try:
                coll = com_iface.get(part.top, "ISheetMetalContainer", member)
                print(member, "Count =", coll.Count, [n for n in dir(coll) if not n.startswith("_")][:30])
            except Exception as exc:  # noqa: BLE001
                print(member, "нет:", str(exc)[:120])
        for holder_name, holder in (("TopPart", part.top), ("doc", part.doc)):
            for member in ("Unfold", "FlatPattern", "Develop", "SheetMetalUnfold"):
                try:
                    print(holder_name, member, "->", getattr(holder, member))
                except Exception as exc:  # noqa: BLE001
                    print(holder_name, member, "нет:", str(exc)[:100])
    finally:
        part.close()


def sketch_bend(kompas):
    part = Part.new(kompas)
    try:
        with part.sketch("XOY") as sk:
            sk.rect(-40, -30, 80, 60)
        part.sheet_body(sk, 2.0, 3.0)
        report(part, "до")
        top_faces = [f for f in part.faces() if getattr(f, "kind", "") == "plane"]
        print("плоские грани:", [(getattr(f, "index", None), getattr(f, "normal", None)) for f in top_faces][:6])
        print("для эскиза на грани нужен API; здесь только перечень членов:")
        coll = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalSketchBends")
        print("  SheetMetalSketchBends Count =", coll.Count)
    except Exception as exc:  # noqa: BLE001
        print("  не вышло:", str(exc)[:250])
    finally:
        part.close()


def members(iface: str) -> list[str]:
    import pythoncom
    tlb = pythoncom.LoadRegTypeLib("{69AC2981-37C0-4379-84FD-5DD2F3C0A520}", 1, 0, 0)
    out = []
    for i in range(tlb.GetTypeInfoCount()):
        if tlb.GetDocumentation(i)[0] == iface:
            ti = tlb.GetTypeInfo(i)
            for j in range(ti.GetTypeAttr().cFuncs):
                out.append(ti.GetNames(ti.GetFuncDesc(j).memid)[0])
    return out


def straighten(kompas):
    """Развёртка внутри детали: ISheetMetalBendedStraightens (и Straighten у отгиба)."""
    for iface in ("ISheetMetalBendedStraightens", "ISheetMetalBendedStraighten", "ISheetMetalBendUnfoldParameters"):
        print(iface, members(iface))
    part = new_bent(kompas)
    try:
        report(part, "с отгибом")
        coll = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBendedStraightens")
        print("Count до:", coll.Count)
        item = coll.Add()
        print("Add ->", item)
        for name in members("ISheetMetalBendedStraighten"):
            try:
                print("  ", name, "=", getattr(item, name))
            except Exception as exc:  # noqa: BLE001
                print("  ", name, "нет:", str(exc)[:80])
        try:
            print("Update:", item.Update(), "Valid:", item.Valid)
        except Exception as exc:  # noqa: BLE001
            print("Update не вышел:", str(exc)[:200])
        report(part, "после")
    except Exception as exc:  # noqa: BLE001
        print("не вышло:", str(exc)[:300])
    finally:
        part.close()


def enum_values(pattern: str) -> list[tuple[str, int]]:
    import pythoncom
    tlb = pythoncom.LoadRegTypeLib("{69AC2981-37C0-4379-84FD-5DD2F3C0A520}", 1, 0, 0)
    out = []
    for i in range(tlb.GetTypeInfoCount()):
        ti = tlb.GetTypeInfo(i)
        attr = ti.GetTypeAttr()
        for j in range(attr.cVars):
            vd = ti.GetVarDesc(j)
            name = ti.GetNames(vd.memid)[0]
            if re.search(pattern, name, re.I):
                out.append((name, vd.value))
    return out


def straighten2(kompas):
    """Add у ISheetMetalBendedStraightens требует параметр: перебор констант типа объекта."""
    found = enum_values("straighten|unfold")
    print("константы:", found)
    for name, value in found:
        part = new_bent(kompas)
        try:
            coll = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBendedStraightens")
            item = coll.Add(value)
            print(f"Add({name}={value}) ->", item, "Count", coll.Count)
            try:
                print("  FoldLinesEnabled:", item.FoldLinesEnabled)
            except Exception as exc:  # noqa: BLE001
                print("  FoldLinesEnabled нет:", str(exc)[:80])
            print("  Update:", item.Update(), "Valid:", item.Valid)
            report(part, "после")
        except Exception as exc:  # noqa: BLE001
            print(f"Add({name}={value}) не вышло:", str(exc)[:200])
        finally:
            part.close()


def straighten3(kompas):
    """Add(параметр): сначала неподвижная плоская грань, потом числа 0..2. Каждый вариант в новой детали."""
    count = None
    for variant in ("face0", "face1", "face2", "face3"):
        part = new_bent(kompas)
        try:
            planes = [f for f in part.faces() if getattr(f, "IsPlanar", False)]
            if count is None:
                count = len(planes)
                print("плоских граней:", count)
            coll = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBendedStraightens")
            arg = {"face0": lambda: planes[0], "face1": lambda: planes[1], "face2": lambda: planes[2], "face3": lambda: planes[-1],
                   }[variant]()
            item = coll.Add(arg)
            print(f"Add({variant}) ->", item, "Count", coll.Count)
            try:
                if variant.startswith("face"):
                    item.FixedFace = arg
            except Exception as exc:  # noqa: BLE001
                print("  FixedFace не записан:", str(exc)[:100])
            print("  Update:", item.Update(), "Valid:", item.Valid)
            report(part, "после")
        except Exception as exc:  # noqa: BLE001
            print(f"Add({variant}) не вышло:", str(exc)[:200])
        finally:
            part.close()


def straighten4(kompas):
    """Add(Type): значение ksObj3dTypeEnum для развёртки берём из библиотеки констант 3D."""
    from mkga.core.typelib import read_enums
    enums = read_enums()
    values = {k: v for k, v in enums.get("ksObj3dTypeEnum", {}).items() if re.search("straighten|unfold|bend", k, re.I)}
    print("ksObj3dTypeEnum:", values)
    for name, value in values.items():
        if "straighten" not in name.lower():
            continue
        part = new_bent(kompas)
        try:
            coll = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBendedStraightens")
            item = coll.Add(value)
            print(f"Add({name}={value}) ->", item, "Count", coll.Count)
            if item is None:
                continue
            flat = [f for f in part.faces() if getattr(f, "IsPlanar", False)]
            try:
                item.FixedFace = flat[0]
                print("  FixedFace записан")
            except Exception as exc:  # noqa: BLE001
                print("  FixedFace не записан:", str(exc)[:100])
            try:
                bends = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBends")
                item.BendObjects = [bends.Item(0)]
                print("  BendObjects записан")
            except Exception as exc:  # noqa: BLE001
                print("  BendObjects не записан:", str(exc)[:100])
            print("  Update:", item.Update(), "Valid:", item.Valid)
            report(part, "после")
        except Exception as exc:  # noqa: BLE001
            print(f"Add({name}) не вышло:", str(exc)[:200])
        finally:
            part.close()


def straighten5(kompas):
    """Add(536): перебор FixedFace (все плоские грани) и BendObjects (объекты типа 540 или 75, в списке и по одному)."""
    probe = new_bent(kompas)
    try:
        n_faces = len([f for f in probe.faces() if getattr(f, "IsPlanar", False)])
        for t in (540, 75, 76, 537):
            try:
                raw = com_iface.get(probe.top, "IFeature7", "ModelObjects", t)
                print("ModelObjects", t, "->", len(list(raw or ())))
            except Exception as exc:  # noqa: BLE001
                print("ModelObjects", t, "нет:", str(exc)[:80])
    finally:
        probe.close()
    done = False
    for kind in (540, 75, "bends.Item"):
        for fi in range(n_faces):
            if done:
                break
            part = new_bent(kompas)
            try:
                flat = [f for f in part.faces() if getattr(f, "IsPlanar", False)]
                if kind == "bends.Item":
                    objs = [com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBends").Item(0)]
                else:
                    objs = list(com_iface.get(part.top, "IFeature7", "ModelObjects", kind) or ())
                if not objs:
                    print(kind, "нет объектов")
                    break
                for as_list in (True, False):
                    item = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBendedStraightens").Add(536)
                    item.FixedFace = flat[fi]
                    item.BendObjects = objs if as_list else objs[0]
                    ok = item.Update()
                    print(f"kind={kind} face={fi} list={as_list}: Update={ok} Valid={item.Valid}")
                    if ok and item.Valid:
                        report(part, "после")
                        done = True
                        break
            except Exception as exc:  # noqa: BLE001
                print(f"kind={kind} face={fi} не вышло:", str(exc)[:150])
            finally:
                part.close()


def straighten6(kompas):
    """Add(536) с Update=True: что на самом деле стало с габаритом (развёртка), даже при Valid False."""
    for fi in (7, 8, 9):
        part = new_bent(kompas)
        try:
            flat = [f for f in part.faces() if getattr(f, "IsPlanar", False)]
            item = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBendedStraightens").Add(536)
            item.FixedFace = flat[fi]
            item.BendObjects = [com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBends").Item(0)]
            ok = item.Update()
            print(f"face={fi}: Update={ok} Valid={item.Valid}")
            report(part, "после")
            try:
                part.doc.RebuildDocument()
                report(part, "после RebuildDocument")
            except Exception as exc:  # noqa: BLE001
                print("  RebuildDocument:", str(exc)[:100])
            try:
                params = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBendUnfoldParameters")
                print("  UnfoldParameters:", params, getattr(params, "Unfold", "?"))
            except Exception as exc:  # noqa: BLE001
                print("  UnfoldParameters нет:", str(exc)[:100])
        except Exception as exc:  # noqa: BLE001
            print(f"face={fi} не вышло:", str(exc)[:150])
        finally:
            part.close()


def unfold_params(kompas):
    """Параметры развёртки (как руками: «основная плоскость» = неподвижная грань/плоскость): UnfoldPlane, FixedFaces,
    UpdateParam, Unfold=True. Кандидаты: плоскость XOY по умолчанию и каждая плоская грань. Печать IsCreated и габарита."""
    probe = new_bent(kompas)
    try:
        n_faces = len([f for f in probe.faces() if getattr(f, "IsPlanar", False)])
    finally:
        probe.close()
    for cand in ["XOY"] + list(range(n_faces)):
        part = new_bent(kompas)
        try:
            params = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBendUnfoldParameters")
            if cand == "XOY":
                target = part.top.DefaultObject(1)
            else:
                target = [f for f in part.faces() if getattr(f, "IsPlanar", False)][cand]
            steps = []
            for label, action in (
                    ("UnfoldPlane", lambda: setattr(params, "UnfoldPlane", target)),
                    ("FixedFaces", lambda: setattr(params, "FixedFaces", [target]) if cand != "XOY" else None),
                    ("UpdateParam", lambda: params.UpdateParam()),
                    ("Unfold=True", lambda: setattr(params, "Unfold", True))):
                try:
                    res = action()
                    steps.append(f"{label}={res}")
                except Exception as exc:  # noqa: BLE001
                    steps.append(f"{label} ошибка {str(exc)[:60]}")
            created = None
            try:
                created = params.IsCreated
            except Exception as exc:  # noqa: BLE001
                created = f"ошибка {str(exc)[:40]}"
            print(f"cand={cand}: {'; '.join(steps)}; IsCreated={created}")
            report(part, "после")
        except Exception as exc:  # noqa: BLE001
            print(f"cand={cand} не вышло:", str(exc)[:150])
        finally:
            part.close()


def drawing_step(kompas, out: Path, with_plane: bool = True) -> None:
    """Шаг 2: своя деталь с отгибом и параметрами развёртки -> файл, чертёж, вид развёртки, PNG, габарит вида.

    Идёт даже при Unfold False. Файлы только в папке `out` (новая, своя). Place пробуем несколькими видами.
    """
    from mkga.core import api5
    from mkga.core import constants as C
    from mkga.core.safe_io import BackupStore
    out.mkdir(parents=True, exist_ok=True)
    store = BackupStore(out / "backups")
    session = store.begin("probe", "проба развёртки")
    source = out / "unfold_part.m3d"
    part = new_bent(kompas)
    try:
        for label, action in () if not with_plane else (
                ("UnfoldPlane", lambda: setattr(com_iface.get(part.top, "ISheetMetalContainer",
                                                              "SheetMetalBendUnfoldParameters"),
                                                "UnfoldPlane", part.top.DefaultObject(1))),
                ("UpdateParam", lambda: com_iface.get(part.top, "ISheetMetalContainer",
                                                      "SheetMetalBendUnfoldParameters").UpdateParam()),
                ("Unfold=True", lambda: setattr(com_iface.get(part.top, "ISheetMetalContainer",
                                                              "SheetMetalBendUnfoldParameters"), "Unfold", True))):
            try:
                print("  модель:", label, action())
            except Exception as exc:  # noqa: BLE001
                print("  модель:", label, "ошибка", str(exc)[:80])
        part.save_as(session, source)
    finally:
        part.close()
    doc = kompas.new_document(C.ksDocumentDrawing, False)
    try:
        views = doc.ViewsAndLayersManager.Views
        ok = views.AddStandartViews(str(source), "#Спереди", (1,), 100.0, 100.0, 1.0, 20.0, 20.0)
        print("основной вид:", ok, "видов", views.Count)
        view = views.View(0)
        print("видов:", views.Count)
        import pythoncom
        tlb = pythoncom.LoadRegTypeLib("{69AC2981-37C0-4379-84FD-5DD2F3C0A520}", 1, 0, 0)
        for i in range(tlb.GetTypeInfoCount()):
            iname = tlb.GetDocumentation(i)[0]
            if iname in ("IView", "IDrawingView", "IAssociationView", "IViewDesignation"):
                ti = tlb.GetTypeInfo(i)
                names = {ti.GetNames(ti.GetFuncDesc(j).memid)[0] for j in range(ti.GetTypeAttr().cFuncs)}
                print(iname, sorted(n for n in names if re.search("gabarit|rect|size|width|height|bound|contour",
                                                                    n, re.I)))
        for mode in ("до развёртки", "Unfold=True+BendLinesVisible"):
            if mode != "до развёртки":
                try:
                    com_iface.call(view, "IAssociationView", "Unfold", True)
                except Exception:  # noqa: BLE001
                    pass
                for name, value in (("Unfold", True), ("BendLinesVisible", True)):
                    try:
                        com_iface.put(view, "IAssociationView", name, value)
                    except Exception as exc:  # noqa: BLE001
                        try:
                            setattr(view, name, value)
                        except Exception as exc2:  # noqa: BLE001
                            print("  не записан", name, str(exc)[:60], str(exc2)[:60])
                print("  Update:", view.Update())
                try:
                    print("  Rebuild:", com_iface.call(view, "IAssociationView", "Rebuild"))
                except Exception as exc:  # noqa: BLE001
                    print("  Rebuild ошибка:", str(exc)[:100])
            for member in ("GetGabarit", "GetGabaritRect", "Gabarit", "GetViewGabarit"):
                try:
                    outs = com_iface.out_doubles(4)
                    res = com_iface.call(view, "IView", member, *outs)
                    print(f"  {mode}: {member} ->", res, [round(o.value, 3) for o in outs])
                    break
                except Exception as exc:  # noqa: BLE001
                    print(f"  {mode}: {member} нет:", str(exc)[:60])
        target = out / "unfold_drawing.cdw"
        kompas.save_as(session, doc, target)
    finally:
        kompas.close_document(doc)
    try:
        png = out / "unfold_drawing.png"
        png.write_bytes(api5.render_drawing(kompas, out / "unfold_drawing.cdw"))
        print("PNG:", png)
    except Exception as exc:  # noqa: BLE001
        print("PNG чертежа не вышел:", str(exc)[:150])


def main() -> int:
    ensure_utf8_output()
    what = sys.argv[1] if len(sys.argv) > 1 else "list"
    if what == "list":
        list_names()
        return 0
    kompas = connect()
    {"unfolddrawing": lambda k: drawing_step(k, Path(sys.argv[2]) if len(sys.argv) > 2 else Path("unfold-out"),
                                                      with_plane=not (len(sys.argv) > 3 and sys.argv[3] == "noplane")),
     "unfoldparams": unfold_params, "straighten6": straighten6, "straighten5": straighten5, "straighten4": straighten4, "straighten3": straighten3, "straighten2": straighten2, "straighten": straighten, "unfold": unfold, "sketchbend": sketch_bend}[what](kompas)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
