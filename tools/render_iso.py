"""Общий вид (изометрия) каждой детали каталога: картинки `mods/components/data/iso/`.

У каждого типоразмера своя картинка: `<id>.png` (средний типоразмер и свои стандарты той же формы) и `<id>~<n>.png`
для типоразмеров, которые выглядят иначе; какая чья, записано в `sizes.json`. Типоразмеры, отличающиеся только
масштабом (и на глаз неразличимые), делят одну картинку.

Только для разработки (нужны numpy и Pillow), КОМПАС не нужен. Картинка строится из тех же операций, что и
3D-модель (`Shape.build` на записи из `tests/csg_eval.py`), поэтому показывает именно то, что построится. Луч из
каждой точки пересекается с гранями выдавливаний и тел вращения, вырезы учитываются честно (CSG по интервалам).
Условно добавляются только штрихи резьбы (в модели она условная).

    python tools/render_iso.py                 # все стандарты, у которых картинка устарела или отсутствует
    python tools/render_iso.py din-912 ...     # только названные
    python tools/render_iso.py --all
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD_DIR = ROOT / "mods" / "components"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(MOD_DIR))

from tests import csg_eval  # noqa: E402

OUT = MOD_DIR / "data" / "iso"
INDEX = OUT / "index.json"
SIZES = OUT / "sizes.json"                  # id -> {типоразмер: номер картинки}; без записи это `<id>.png`
# Одна картинка на два типоразмера, только если они различаются не больше чем этой долей точек. У профилей и пластин
# пазы и отверстия мелкие, поэтому им общая картинка только при совпадении построения с точностью до масштаба.
ALIKE, EXACT = 0.05, {"tslot_profile", "plate_poly", "angle_profile", "angle_bracket"}
SIZE, SS, TILE = 420, 3, 48                 # сторона картинки, сглаживание, плитка лучей
ARC_STEPS = 96                              # для картинки дуги грубее, чем для объёма

# Поворот детали перед взглядом (градусы вокруг X, затем Y, затем Z): чтобы характерная сторона смотрела на зрителя.
TURN: dict[str, tuple[float, float, float]] = {
    "latch_bolt": (-90.0, 0.0, 0.0),
    "base_bracket": (-90.0, 0.0, 0.0),
    "end_cap_grid": (-90.0, 0.0, 0.0),
    "base_cross": (-90.0, 0.0, 0.0),
    "flat_nut": (180.0, 0.0, 0.0),                # бобышка снизу пластины
    "end_cap": (180.0, 0.0, 0.0),                     # штырями к зрителю, иначе это просто пластинка
    "end_cap_l": (180.0, 0.0, 0.0),
    "end_cap_quarter": (180.0, 0.0, 0.0),
    "end_cap_sector": (180.0, 0.0, 0.0),
    "end_cap_triangle": (180.0, 0.0, 0.0),
    "end_cap_bend": (180.0, 0.0, 0.0),
}


# Простой крепёж читается по видам с размерами, картинка ему не нужна (решение владельца 24.12.2026).
# Барашковая гайка исключение: без общего вида она плохо читается.
PLAIN = {
    "button_screw", "cap_screw", "carriage_bolt", "csk_screw", "csk_slot_screw", "cyl_slot_screw", "flange_button_screw",
    "hex_bolt", "hex_flange_bolt", "set_screw", "stud", "eye_bolt", "t_bolt", "lead_screw",
    "nut_cap", "nut_hex", "nut_hex_flange", "nut_nyloc", "nut_square",
    "washer_flat", "washer_spring", "washer_tab", "washer_tooth_ext", "washer_tooth_int", "washer_tooth_ser",
    "circlip_ext", "circlip_int", "pin_dowel", "pin_spring", "pin_taper",
    "sleeve", "thread_bushing", "insert_knurled", "standoff_hex", "shaft_round", "bearing_ball",
}


def representative(std):
    """Средний типоразмер."""
    sizes = list(std.sizes)
    return sizes[len(sizes) // 2]


def shown(std, size):
    """Размеры и длина, при которой деталь не превращается в палку."""
    dims = std.dims(size)
    length = None
    if std.has_length:
        lengths = list(std.lengths_for(size)) or [std.length_default]
        across = max(dims.get(k, 0.0) for k in ("d", "D", "dk", "s", "a", "H", "W", "B")) or 10.0
        length = min(lengths, key=lambda v: abs(v - 3.0 * across))
    return dims, length


def body_of(shape, dims, length):
    before, csg_eval.ARC_STEPS = csg_eval.ARC_STEPS, ARC_STEPS
    try:
        return csg_eval.record(shape, dims, length)
    finally:
        csg_eval.ARC_STEPS = before                     # тестам объёма нужна своя точность дуг


def signature(body, scale: float = 1.0) -> str:
    """Отпечаток построения: картинка устарела, когда форма или размеры изменились."""
    def r(v):
        # Сдвиг уводит границу округления от «круглых» чисел: там sin и cos из libm Linux и Windows, различаясь
        # в последнем знаке, давали разные отпечатки. +0.0: без «-0.0».
        return round(v / scale + 0.000137, 3) + 0.0 if math.isfinite(v) else str(v)

    parts = []
    for op in body.ops:
        sk = op.sketch
        parts.append([op.kind, sk.plane, op.cut, r(op.lo), r(op.hi), op.axis,
                      [[r(a) for a in c] for c in sk.circles], [[[r(a) for a in p] for p in loop] for loop in sk.loops]])
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]


def bodies(std):
    """(типоразмер, размеры, тело) по всем типоразмерам."""
    for size in std.sizes:
        dims, length = shown(std, size)
        yield size, dims, body_of(std.shape_obj, dims, length)


def stamp(built) -> str:
    """Отпечаток всех типоразмеров стандарта по результату `bodies`."""
    text = json.dumps([[size, signature(body)] for size, _dims, body in built])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# --- грани ---------------------------------------------------------------------------------------------
def _faces(body, np):
    """Список граней: (номер операции, габарит (lo, hi), пересечь(o, d) -> t, нормаль(p) -> n, цилиндр)."""
    faces = []
    lo_all, hi_all = (np.array(v, float) for v in body.bbox())
    far = float(np.linalg.norm(hi_all - lo_all)) * 4 + 10
    for index, op in enumerate(body.ops):
        eu, ev, n = (np.array(v) for v in csg_eval.PLANES[op.sketch.plane])
        sk = op.sketch
        if op.kind == "extrude":
            made = _extrusion(index, op, sk, eu, ev, n, far, lo_all, hi_all, np)
        else:
            made = _revolution(index, op, sk, eu, ev, far, np)
        faces += [_turned(face, op.turn, np) for face in made] if op.turn else made
    return faces


def _turned(face, degrees, np):
    """Грань копии кругового массива: лучи поворачиваются обратно, нормали вперёд (поворот вокруг OY)."""
    index, (lo, hi), hit, normal, _cylinder = face
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    back = np.array([[c, 0.0, -s], [0.0, 1.0, 0.0], [s, 0.0, c]])       # деталь -> исходная операция
    far = max(math.hypot(x, z) for x in (lo[0], hi[0]) for z in (lo[2], hi[2]))
    box = (np.array([-far, lo[1], -far]), np.array([far, hi[1], far]))
    return (index, box, lambda o, d: hit(o @ back.T, back @ d), lambda p: normal(p @ back.T) @ back, None)


def _extrusion(index, op, sk, eu, ev, n, far, lo_all, hi_all, np):
    reach = [float(abs(c @ n)) for c in (lo_all, hi_all)]
    lo = op.lo if math.isfinite(op.lo) else -max(reach) - far
    hi = op.hi if math.isfinite(op.hi) else max(reach) + far

    def box(points):
        corners = np.array([u * eu + v * ev + w * n for u, v in points for w in (lo, hi)])
        return corners.min(0), corners.max(0)

    def side(a, b):
        a, b = np.array(a), np.array(b)
        e = b - a

        def hit(o, d):
            ou, ov, du, dv = o @ eu - a[0], o @ ev - a[1], d @ eu, d @ ev
            den = du * e[1] - dv * e[0]
            if abs(den) < 1e-12:
                return np.full(len(o), np.inf)
            t = -(ou * e[1] - ov * e[0]) / den
            s = ((ou + t * du) * e[0] + (ov + t * dv) * e[1]) / (e @ e)
            w = o @ n + t * (d @ n)
            return np.where((s >= 0) & (s < 1) & (w >= lo) & (w <= hi), t, np.inf)

        normal = e[1] * eu - e[0] * ev
        normal = normal / np.linalg.norm(normal)
        return index, box((a, b)), hit, lambda p: np.broadcast_to(normal, p.shape), None

    def barrel(cx, cy, r):
        def hit(o, d):
            ou, ov, du, dv = o @ eu - cx, o @ ev - cy, d @ eu, d @ ev
            qa = du * du + dv * dv
            if qa < 1e-12:
                return np.full((len(o), 2), np.inf)
            qb = ou * du + ov * dv
            disc = qb * qb - qa * (ou * ou + ov * ov - r * r)
            root = np.sqrt(np.where(disc > 0, disc, np.nan))
            t = np.stack([(-qb - root) / qa, (-qb + root) / qa], 1)
            w = (o @ n)[:, None] + t * (d @ n)
            return np.where((w >= lo) & (w <= hi), t, np.inf)

        def normal(p):
            v = np.outer(p @ eu - cx, eu) + np.outer(p @ ev - cy, ev)
            return v / np.linalg.norm(v, axis=1, keepdims=True)

        return index, box(((cx - r, cy - r), (cx + r, cy + r))), hit, normal, (cx * eu + cy * ev, n, r)

    def cap(w, sign):
        u0, v0, u1, v1 = sk.bbox()

        def hit(o, d):
            den = d @ n
            if abs(den) < 1e-12:
                return np.full(len(o), np.inf)
            t = (w - o @ n) / den
            u, v = o @ eu + t * (d @ eu), o @ ev + t * (d @ ev)
            inside = np.zeros(len(o), bool)
            for cx, cy, r in sk.circles:
                inside ^= (u - cx) ** 2 + (v - cy) ** 2 <= r * r
            for loop in sk.loops:
                for (x1, y1), (x2, y2) in zip(loop, loop[1:] + loop[:1]):
                    if y1 != y2:
                        inside ^= ((y1 > v) != (y2 > v)) & (u < x1 + (v - y1) * (x2 - x1) / (y2 - y1))
            return np.where(inside, t, np.inf)

        corners = np.array([u * eu + v * ev + w * n for u in (u0, u1) for v in (v0, v1)])
        return index, (corners.min(0), corners.max(0)), hit, lambda p: np.broadcast_to(sign * n, p.shape), None

    faces = [side(a, b) for loop in sk.loops for a, b in zip(loop, loop[1:] + loop[:1])]
    faces += [barrel(*c) for c in sk.circles]
    faces += [cap(lo, -1.0), cap(hi, 1.0)]
    return faces


def _revolution(index, op, sk, eu, ev, far, np):
    axis = np.array(csg_eval.AXES[op.axis])
    along = 1 if op.axis == "OY" else 0                 # какая координата эскиза идёт вдоль оси
    loops = [list(loop) for loop in sk.loops]
    loops += [[(cx + r * math.cos(2 * math.pi * i / 48), cy + r * math.sin(2 * math.pi * i / 48)) for i in range(48)]
              for cx, cy, r in sk.circles]
    faces = []
    for loop in loops:
        points = [(p[along], abs(p[1 - along])) for p in loop]       # (вдоль оси, радиус)
        for (h1, r1), (h2, r2) in zip(points, points[1:] + points[:1]):
            if max(r1, r2) < 1e-9:
                continue
            faces.append(_cone(index, axis, h1, r1, h2, r2, np))
    return faces


def _cone(index, axis, h1, r1, h2, r2, np):
    rmax, hlo, hhi = max(r1, r2), min(h1, h2), max(h1, h2)
    lo = axis * hlo - rmax * (1 - axis)
    hi = axis * hhi + rmax * (1 - axis)
    if abs(h2 - h1) < 1e-9:                             # плоское кольцо
        rlo = min(r1, r2)

        def hit(o, d):
            den = d @ axis
            if abs(den) < 1e-12:
                return np.full(len(o), np.inf)
            t = (h1 - o @ axis) / den
            p = o + t[:, None] * d
            rho = np.linalg.norm(p - (p @ axis)[:, None] * axis, axis=1)
            return np.where((rho >= rlo) & (rho < rmax), t, np.inf)

        return index, (lo, hi), hit, lambda p: np.broadcast_to(axis, p.shape), None
    k = (r2 - r1) / (h2 - h1)

    def hit(o, d):
        oh, dh = o @ axis, d @ axis
        op, dp = o - oh[:, None] * axis, d - dh * axis
        base, slope = r1 + k * (oh - h1), k * dh
        qa = dp @ dp - slope * slope
        qb = op @ dp - base * slope
        qc = (op * op).sum(1) - base * base
        if abs(qa) < 1e-12:
            return np.full(len(o), np.inf)
        disc = qb * qb - qa * qc
        root = np.sqrt(np.where(disc > 0, disc, np.nan))
        t = np.stack([(-qb - root) / qa, (-qb + root) / qa], 1)
        h = oh[:, None] + t * dh
        keep = ((h >= h1) & (h < h2) if h2 > h1 else (h > h2) & (h <= h1)) & (r1 + k * (h - h1) >= 0)
        return np.where(keep, t, np.inf)

    def normal(p):
        radial = p - np.outer(p @ axis, axis)
        radial /= np.linalg.norm(radial, axis=1, keepdims=True) + 1e-30
        v = radial - k * axis
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    cylinder = (np.zeros(3), axis, r1) if abs(r1 - r2) < 1e-9 else None
    return index, (lo, hi), hit, normal, cylinder


# --- картинка ------------------------------------------------------------------------------------------
def render(shape_id, body, dims, side=SIZE, ss=SS):
    import numpy as np
    from PIL import Image

    def rot(axis, deg):
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        m = np.eye(3)
        i, j = [(1, 2), (2, 0), (0, 1)][axis]
        m[i, i], m[i, j], m[j, i], m[j, j] = c, -s, s, c
        return m

    rx, ry, rz = TURN.get(shape_id, (0.0, 0.0, 0.0))
    turn = rot(2, rz) @ rot(1, ry) @ rot(0, rx)
    camera = rot(0, 30.0) @ rot(1, -32.0)                 # деталь -> экран (x вправо, y вверх, z к зрителю)
    view = camera @ turn
    right, up, back = view[0], view[1], view[2]           # в координатах детали

    faces = _faces(body, np)
    lo, hi = (np.array(v, float) for v in body.bbox())
    corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    xs, ys, zs = corners @ right, corners @ up, corners @ back
    span = max(np.ptp(xs), np.ptp(ys)) * 1.02
    n = side * ss
    step = span / n
    cx, cy = (xs.max() + xs.min()) / 2, (ys.max() + ys.min()) / 2
    depth0 = zs.max() + span
    # крошечный перекос, чтобы луч не проходил ровно по рёбрам и общим граням
    d = -back + right * 1.3e-7 + up * 1.7e-7
    d /= np.linalg.norm(d)

    boxes = []
    for _i, (flo, fhi), *_rest in faces:
        c = np.array([[x, y, z] for x in (flo[0], fhi[0]) for y in (flo[1], fhi[1]) for z in (flo[2], fhi[2])])
        u = (c @ right - cx) / step + n / 2
        v = n / 2 - (c @ up - cy) / step
        boxes.append((u.min() - 1, v.min() - 1, u.max() + 1, v.max() + 1))
    boxes = np.array(boxes)
    face_op = np.array([f[0] for f in faces])

    depth = np.full((n, n), np.inf)
    face_hit = np.full((n, n), -1)
    for ty in range(0, n, TILE):
        for tx in range(0, n, TILE):
            near = np.nonzero((boxes[:, 0] < tx + TILE) & (boxes[:, 2] > tx) & (boxes[:, 1] < ty + TILE)
                              & (boxes[:, 3] > ty))[0]
            if not len(near):
                continue
            h, w = min(TILE, n - ty), min(TILE, n - tx)
            gx, gy = np.meshgrid(np.arange(tx, tx + w), np.arange(ty, ty + h))
            u = ((gx.ravel() + 0.5) - n / 2) * step + cx
            v = (n / 2 - (gy.ravel() + 0.5)) * step + cy
            origin = np.outer(u, right) + np.outer(v, up) + back * depth0
            columns, owners = [], []
            for f in near:
                t = faces[f][2](origin, d)
                t = t[:, None] if t.ndim == 1 else t
                t = np.where(np.isfinite(t), t, np.inf)
                if np.isfinite(t).any():
                    columns.append(t)
                    owners += [f] * t.shape[1]
            if not columns:
                continue
            t = np.concatenate(columns, 1)
            order = np.argsort(t, 1)
            most = int(np.isfinite(t).sum(1).max())
            order = order[:, :most]
            t = np.take_along_axis(t, order, 1)
            who = np.array(owners)[order]
            ops = face_op[who]
            real = np.isfinite(t)
            state = np.zeros(t.shape, bool)
            for index in sorted(set(face_op[near].tolist())):
                inside = (np.cumsum((ops == index) & real, 1) % 2).astype(bool)
                cut = body.ops[index].cut
                state = (state & ~inside) if cut else (state | inside)
            gap = np.concatenate([t[:, 1:], np.full((len(t), 1), np.inf)], 1)
            with np.errstate(invalid="ignore"):
                solid = state & real & (gap - t > span * 1e-6)
            found = solid.any(1)
            first = solid.argmax(1)
            rows = np.arange(len(t))
            depth[ty:ty + h, tx:tx + w] = np.where(found, t[rows, first], np.inf).reshape(h, w)
            face_hit[ty:ty + h, tx:tx + w] = np.where(found, who[rows, first], -1).reshape(h, w)

    mask = face_hit >= 0
    if not mask.any():
        raise ValueError("ничего не видно")
    gx, gy = np.meshgrid(np.arange(n), np.arange(n))
    u = (gx + 0.5 - n / 2) * step + cx
    v = (n / 2 - gy - 0.5) * step + cy
    points = u[..., None] * right + v[..., None] * up + back * depth0 + np.where(mask, depth, 0.0)[..., None] * d
    normals = np.zeros((n, n, 3))
    stripes = np.zeros((n, n), bool)
    threads = [t[0] for t in body.threads]
    pitch = float(dims.get("P", 0.0))
    for f in np.unique(face_hit[mask]):
        sel = face_hit == f
        p = points[sel]
        normals[sel] = faces[f][3](p)
        cylinder = faces[f][4]
        if cylinder is not None and threads:
            center, axis, radius = cylinder
            if any(abs(radius - r) < 0.02 * r + 1e-6 for r in threads):
                q = p - center
                h = q @ axis
                other = np.array([axis[1], axis[2], axis[0]])
                angle = np.arctan2(q @ np.cross(axis, other), q @ other) / (2 * math.pi)
                period = max(pitch or 0.25 * radius, span / 90)
                stripes[sel] = np.mod(h / period + angle, 1.0) < 0.22
    facing = normals @ back
    normals = np.where((facing < 0)[..., None], -normals, normals)
    facing = np.abs(facing)

    edge = np.zeros((n, n), bool)
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        a = (slice(0, n - dy), slice(max(0, -dx), n - max(0, dx)))
        b = (slice(dy, n), slice(max(0, dx), n - max(0, -dx)))
        both = mask[a] & mask[b]
        bend = (normals[a] * normals[b]).sum(-1) < math.cos(math.radians(24))
        gap = points[b] - points[a]
        off = np.maximum(np.abs((gap * normals[a]).sum(-1)), np.abs((gap * normals[b]).sum(-1)))
        e = (mask[a] != mask[b]) | (both & (bend | (off > step * 2.5)))
        edge[a] |= e
    width = max(1, ss - 1)
    wide = edge.copy()
    for k in range(1, width + 1):
        wide[k:, :] |= edge[:-k, :]
        wide[:, k:] |= edge[:, :-k]

    light = np.array([-0.35, 0.75, 0.56])
    light /= np.linalg.norm(light)
    lit = np.clip((normals @ view.T) @ light, 0, 1)
    gray = np.where(mask, 138 + 98 * lit, 0.0)
    gray = np.where(stripes, gray * 0.62, gray)
    gray = np.where(wide, 30.0, gray)
    alpha = np.where(mask | wide, 255.0, 0.0)

    def shrink(a):
        return a.reshape(side, ss, side, ss).mean((1, 3))

    a = shrink(alpha)
    g = shrink(gray * alpha / 255.0) * 255.0 / np.maximum(a, 1e-9)
    image = Image.merge("LA", [Image.fromarray(np.clip(np.round(x / 16) * 16, 0, 255).astype(np.uint8)) for x in (g, a)])
    return image.crop(image.getchannel("A").getbbox())


def differs(a, b) -> float:
    """Доля заметно разных точек двух картинок (по отношению к точкам детали)."""
    import numpy as np
    from PIL import Image

    wa, wb = a.width / a.height, b.width / b.height
    if abs(wa - wb) > 0.04 * max(wa, wb):
        return 1.0
    side = (160, max(1, round(160 / wa)))
    x, y = (np.asarray(i.resize(side, Image.BOX), float) for i in (a, b))
    change = np.maximum(np.abs(x[..., 1] - y[..., 1]), np.abs(x[..., 0] * x[..., 1] - y[..., 0] * y[..., 1]) / 255.0)
    body = max(1, int(((x[..., 1] > 64) | (y[..., 1] > 64)).sum()))
    return float((change > 60).sum()) / body


def pictures_of(std, built):
    """Картинки стандарта и номер картинки каждого типоразмера; первая картинка у среднего типоразмера."""
    middle = representative(std)
    built = sorted(built, key=lambda item: item[0] != middle)
    images, looks, numbers, seen = [], [], {}, {}
    exact = std.shape_obj.id in EXACT
    for size, dims, body in built:
        lo, hi = body.bbox()
        key = signature(body, max(b - a for a, b in zip(lo, hi)))
        if key not in seen:
            n = None
            if not exact:                                   # сравниваются быстрые маленькие наброски
                look = render(std.shape_obj.id, body, dims, side=160, ss=2)
                close = min(((differs(look, other), i) for i, other in enumerate(looks)), default=(1.0, 0))
                n = close[1] if close[0] <= ALIKE else None
                if n is None:
                    looks.append(look)
            if n is None:
                n = len(images)
                images.append(render(std.shape_obj.id, body, dims))
            seen[key] = n
        numbers[size] = seen[key]
    return images, numbers


def file_name(std_id: str, number: int) -> str:
    return f"{std_id}~{number}.png" if number else f"{std_id}.png"


def _one(job):
    from mkga_components.catalog import load_catalog

    std_id, force, old, old_numbers = job
    std = load_catalog(MOD_DIR / "data").standards[std_id]
    built = list(bodies(std))
    sig = stamp(built)
    files = [OUT / file_name(std_id, n) for n in {0, *old_numbers.values()}]
    if not force and old == sig and all(f.exists() for f in files):
        return std_id, sig, old_numbers, "без изменений"
    images, numbers = pictures_of(std, built)
    for stale in OUT.glob(f"{std_id}~*.png"):
        stale.unlink()
    for n, image in enumerate(images):
        image.save(OUT / file_name(std_id, n), optimize=True)
    return std_id, sig, {size: numbers[size] for size in std.sizes if numbers[size]}, f"готово, картинок {len(images)}"


def main(argv=None) -> int:
    from mkga_components.catalog import load_catalog

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    index = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else {}
    sizes = json.loads(SIZES.read_text(encoding="utf-8")) if SIZES.exists() else {}
    catalog = load_catalog(MOD_DIR / "data")
    ids = args.ids or sorted(i for i, s in catalog.standards.items() if s.shape_obj.id not in PLAIN)
    jobs = [(i, args.all or bool(args.ids), index.get(i), sizes.get(i, {})) for i in ids]
    failed = 0
    with ProcessPoolExecutor(args.jobs) as pool:
        futures = {job[0]: pool.submit(_one, job) for job in jobs}
        for std_id, future in futures.items():
            try:
                _, sig, numbers, state = future.result()
                index[std_id] = sig
                sizes[std_id] = numbers
                print(std_id, state, flush=True)
            except Exception as error:                      # одна сломанная форма не должна прятать остальные
                failed += 1
                print(std_id, "ОШИБКА", type(error).__name__, error, flush=True)

    def kept(table):
        return {k: table[k] for k in sorted(table) if k in ids or (args.ids and k in catalog.standards)}

    for path, table in ((INDEX, kept(index)), (SIZES, {k: v for k, v in kept(sizes).items() if v})):
        lines = ",\n".join(f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in table.items())
        path.write_text("{\n" + lines + "\n}\n", encoding="utf-8", newline="\n")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
