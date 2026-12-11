"""Вид в КОМПАС для записи: изометрия, показать всё. Только для съёмки демо."""
import sys

import pythoncom
import win32com.client as w

from pathlib import Path
_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))


def app7():
    pythoncom.CoInitialize()
    return w.Dispatch(w.GetActiveObject("Kompas.Application.7"))


def app5():
    pythoncom.CoInitialize()
    return w.Dispatch(w.GetActiveObject("Kompas.Application.5"))


def doc_names():
    a = app7()
    d = a.Documents
    return [(d.Item(i).PathName or d.Item(i).Name) for i in range(d.Count)]


def view(name="#Изометрия", zoom=True):
    k5 = app5()
    d = k5.ActiveDocument3D
    coll = d.GetViewProjectionCollection()
    ok = False
    for i in range(coll.GetCount()):
        p = coll.GetByIndex(i)
        if p.name == name:
            p.SetCurrent()
            ok = True
            break
    if zoom:
        zoom_all()
    return ok


def iso(zoom=True):
    return view("#Изометрия", zoom)


def zoom_all():
    a = app7()
    fr = a.ActiveDocument.DocumentFrames.Item(0)
    fr.ZoomPrevNextOrAll(2)  # ksZoomAll


def open_doc(path, visible=True):
    a = app7()
    return a.Documents.Open(str(path), visible, False)


def close_active(save=False):
    a = app7()
    doc = a.ActiveDocument
    if doc is not None:
        doc.Close(1 if save else 0)


def projections():
    k5 = app5()
    d = k5.ActiveDocument3D
    coll = d.GetViewProjectionCollection()
    return [coll.GetByIndex(i).name for i in range(coll.GetCount())]


def _norm(v):
    import math
    n = math.sqrt(sum(c * c for c in v))
    return [c / n for c in v]


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def zup(eye=(-1.0, -1.0, 0.8), zoom=True, slot=7):
    """Изометрия «Z вверх»: глаз в направлении eye. Правит проекцию #Изометрия только в демо-документе."""
    v = _norm(eye)
    z = [0.0, 0.0, 1.0]
    dot = sum(a * b for a, b in zip(z, v))
    up = _norm([z[i] - dot * v[i] for i in range(3)])
    right = _norm(_cross(up, v))
    k5 = app5()
    d = k5.ActiveDocument3D
    coll = d.GetViewProjectionCollection()
    p = coll.GetByIndex(slot)
    pl = p.GetPlacement()
    pl.SetAxes(*right, *up)
    p.SetPlacement(pl)
    p.SetCurrent()
    if zoom:
        zoom_all()
    return [round(c, 3) for c in right], [round(c, 3) for c in up]


def set_matrix(right, up, toward, scale=None):
    """Поставить ориентацию вида матрицей через IViewProjectionManager (API7), через mkga.core.com_iface."""
    from mkga.core import com_iface
    from mkga.core.kompas import connect
    m = [*right, 0.0, *up, 0.0, *toward, 0.0, 0.0, 0.0, 0.0, 1.0]
    doc = connect().app7.ActiveDocument
    vpm = com_iface.get(doc, "IKompasDocument3D1", "ViewProjectionManager")
    return vpm.SetMatrix3D(m, 0.0 if scale is None else scale)


def zup2(eye=(-1.0, -1.0, 0.8), zoom=True):
    v = _norm(eye)
    z = [0.0, 0.0, 1.0]
    dot = sum(a * b for a, b in zip(z, v))
    up = _norm([z[i] - dot * v[i] for i in range(3)])
    right = _norm(_cross(up, v))
    r = set_matrix(right, up, v)
    if zoom:
        zoom_all()
    return r


def close_demo_docs(prefix=str(Path.home() / r"Documents\MKGA-Demo"), blank=False):
    """Закрыть без сохранения только демо-документы (путь в MKGA-Demo; blank: и новые без имени)."""
    a = app7()
    closed = []
    for _ in range(50):
        docs = a.Documents
        target = None
        for i in range(docs.Count):
            d = docs.Item(i)
            p = d.PathName or ""
            if p.lower().startswith(prefix.lower()) or (blank and not p):
                target = d
                break
        if target is None:
            break
        p = target.PathName
        target.Active = True
        if not target.Close(0):
            break
        closed.append(p)
    return closed


def activate(path_part):
    a = app7()
    docs = a.Documents
    for i in range(docs.Count):
        d = docs.Item(i)
        if path_part.lower() in (d.PathName or "").lower():
            d.Active = True
            return d
    return None


def motor_faces(doc=None, plate="Плита двигателя"):
    """Грани плиты двигателя в сборке: (отверстия под винты М5, верхняя плоскость)."""
    import sys
    sys.path.insert(0, str(_ROOT))
    from mkga.core import com_iface, selection
    from mkga.core import constants as C
    if doc is None:
        from mkga.core.kompas import connect
        doc = connect().app7.ActiveDocument
    top = doc.TopPart
    parts = top.Parts
    comp = None
    for i in range(parts.Count):
        p = parts.Item(i)
        p = getattr(p, "_oleobj_", None) and __import__("win32com.client.dynamic", fromlist=["x"]).Dispatch(p._oleobj_) or p
        if plate in (p.FileName or ""):
            comp = p
    faces = list(com_iface.get(comp, "IFeature7", "ModelObjects", C.o3d_face))
    info = [(f, selection.describe(f, top)) for f in faces]
    holes = [f for f, d in info if d.get("surface") == "cylinder" and abs(float(d.get("radius", d.get("r", 0)) or 0) - 2.75) < 0.05]
    topf = [f for f, d in info if d.get("surface") == "plane" and d["normal"][2] > 0.5]
    return holes, topf, info


def select_motor_holes():
    import sys
    sys.path.insert(0, str(_ROOT))
    from mkga.core import com_iface
    from mkga.core.kompas import connect
    doc = connect().app7.ActiveDocument
    holes, topf, _ = motor_faces(doc)
    m = com_iface.get(doc, "IKompasDocument3D", "SelectionManager")
    m.UnselectAll()
    return m.Select(holes + topf[:1]), len(holes), len(topf)


def unselect():
    import sys
    sys.path.insert(0, str(_ROOT))
    from mkga.core import com_iface
    from mkga.core.kompas import connect
    doc = connect().app7.ActiveDocument
    com_iface.get(doc, "IKompasDocument3D", "SelectionManager").UnselectAll()


def comp_hidden(name_part, hidden=True, index=None):
    """Скрыть/показать компонент сборки по части имени файла (только вид, файл не меняется)."""
    from mkga.core.kompas import connect
    import sys
    sys.path.insert(0, str(_ROOT))
    doc = connect().app7.ActiveDocument
    parts = doc.TopPart.Parts
    n = 0
    for i in range(parts.Count):
        p = parts.Item(i)
        if name_part in (p.FileName or ""):
            if index is None or n == index:
                p.Hidden = hidden
                p.Update()
            n += 1
    return n


def part_count():
    from mkga.core.kompas import connect
    return int(connect().app7.ActiveDocument.TopPart.Parts.Count)
