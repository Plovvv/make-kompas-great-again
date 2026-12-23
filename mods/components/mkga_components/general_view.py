"""Общий вид (аксонометрия) из плоских граней: чтобы деталь узнавалась, а не угадывалась по проекции.

Тело задаётся выдавленным контуром. Контур (u, v) обходится против часовой стрелки, `at(u, v, w)` переводит его
в координаты детали (x вправо, y вверх, z к зрителю) без зеркального отражения, w растёт вдоль выдавливания.
Порядок отрисовки задаёт вызывающий: дальние тела первыми.
"""
import math

YAW, PITCH = math.radians(-30.0), math.radians(30.0)     # смотрим чуть справа и сверху


def _turn(point):
    x, y, z = point
    x, z = x * math.cos(YAW) + z * math.sin(YAW), z * math.cos(YAW) - x * math.sin(YAW)
    return x, y * math.cos(PITCH) - z * math.sin(PITCH), y * math.sin(PITCH) + z * math.cos(PITCH)


def project(point, shift=(0.0, 0.0)):
    x, y, _ = _turn(point)
    return x + shift[0], y + shift[1]


def circle(cu, cv, r, steps=48):
    return [(cu + r * math.cos(2 * math.pi * i / steps), cv + r * math.sin(2 * math.pi * i / steps)) for i in range(steps)]


def _facing(a, b, c):
    """Косинус угла между нормалью грани (обход a, b, c против часовой снаружи) и взглядом."""
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = _turn(a), _turn(b), _turn(c)
    ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
    n = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
    size = math.sqrt(sum(k * k for k in n))
    return n[2] / size if size else 0.0


def _shade(facing):
    """Чем прямее грань смотрит на зрителя, тем светлее."""
    level = int(160 + 66 * max(0.0, min(1.0, facing)))
    return f"#{level:02X}{level + 3:02X}{level + 7:02X}"


def prism(outline, w0, w1, at=lambda u, v, w: (u, v, w), shift=(0.0, 0.0), holes=()):
    """Примитивы выдавленного тела; holes: отверстия (контуры) на торце w1."""
    from .drawing import FILL, Line, Poly, THIN

    n = len(outline)
    low = [at(u, v, w0) for u, v in outline]
    top = [at(u, v, w1) for u, v in outline]
    to2d = lambda p: project(p, shift)
    sides = []
    for i in range(n):
        j = (i + 1) % n
        sides.append((_facing(low[i], low[j], top[j]), (low[i], low[j], top[j], top[i])))
    prims = []
    for facing, quad in sorted(sides, key=lambda s: sum(_turn(p)[2] for p in s[1])):
        if facing > 0:
            prims.append(Poly(tuple(map(to2d, quad)), _shade(facing), False, FILL))
    for i in range(n):                                    # рёбра боковой поверхности: изломы контура и очерк
        before, after = outline[i - 1], outline[(i + 1) % n]
        a0 = math.atan2(outline[i][1] - before[1], outline[i][0] - before[0])
        a1 = math.atan2(after[1] - outline[i][1], after[0] - outline[i][0])
        sharp = abs((a1 - a0 + math.pi) % (2 * math.pi) - math.pi) > math.radians(25)
        seen = (sides[i - 1][0] > 0, sides[i][0] > 0)
        if any(seen) and (sharp or not all(seen)):
            prims.append(Line(*to2d(low[i]), *to2d(top[i])))
    for i in range(n):
        if sides[i][0] > 0:
            j = (i + 1) % n
            prims.append(Line(*to2d(low[i]), *to2d(low[j])))
            prims.append(Line(*to2d(top[i]), *to2d(top[j])))
    for cap, order in ((top, top), (low, low[::-1])):
        facing = _facing(*_corner(order))
        if facing > 0:
            prims.append(Poly(tuple(map(to2d, cap)), _shade(facing)))
            if cap is top:
                prims += [Poly(tuple(to2d(at(u, v, w1)) for u, v in hole), "#FFFFFF", True, THIN) for hole in holes]
    return prims


def _corner(points):
    """Три вершины выпуклого угла контура (крайняя точка), чтобы нормаль торца не перевернулась."""
    i = max(range(len(points)), key=lambda k: (points[k][0] + 1e-3 * points[k][1] + 1e-6 * points[k][2]))
    return points[i - 1], points[i], points[(i + 1) % len(points)]


def bounds(prims):
    xs, ys = [], []
    for p in prims:
        pts = p.points if hasattr(p, "points") else ((p.x1, p.y1), (p.x2, p.y2))
        xs += [x for x, _ in pts]
        ys += [y for _, y in pts]
    return min(xs), min(ys), max(xs), max(ys)
