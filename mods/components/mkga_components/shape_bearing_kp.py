"""Корпусной подшипник KP на двух лапах, ось вала OY."""
import math

from . import bearing_insert
from .shapes import Shape, ShapeError, _need, _positive

KEYS = ("d", "a", "b", "e", "g", "h", "s", "w", "Lk", "nk")


def projection(d):
    """Выступ внутреннего кольца перед корпусом относительно плоскости XOZ."""
    return d["Lk"] - d["nk"] - d["b"]/2


def _insert(d):
    """Вставка: радиус корпуса вокруг оси w - h, выступ кольца перед корпусом из Lk, nk и b."""
    return bearing_insert.insert(d["d"], d["w"]-d["h"], projection(d), d["b"], d["Lk"])


def check(d, length):
    _need(d, KEYS, "корпусной подшипник")
    _positive(d, KEYS)
    radius = d["w"] - d["h"]
    if not d["d"]/2 < radius < (d["e"]-d["s"])/2 or d["g"] >= d["h"]-d["d"]/2:
        raise ShapeError("Корпус и отверстие вала должны помещаться между крепёжными отверстиями и над подошвой")
    if d["e"]+d["s"] >= d["a"] or d["s"] >= d["b"]:
        raise ShapeError("Крепёжные отверстия выходят за подошву")
    if projection(d) <= 0 or d["nk"] >= d["b"]/2:
        raise ShapeError("Внутреннее кольцо должно выступать перед корпусом")
    _insert(d)


def outline(d):
    """Ломаная внешнего контура для чертежа (полукруглый верх набран отрезками; в модели это дуга)."""
    r, h, g, a = d["w"]-d["h"], d["h"], d["g"], d["a"]/2
    arc = [(r*math.cos(i*math.pi/24), h+r*math.sin(i*math.pi/24)) for i in range(25)]
    return [(-a,0), (a,0), (a,g), (r,g), *arc, (-r,g), (-a,g)]


def volume(d, length):
    r, b = d["w"]-d["h"], d["b"]
    area = d["a"]*d["g"] + 2*r*(d["h"]-d["g"]) + math.pi*r*r/2
    mounts = 2*math.pi*(d["s"]/2)**2*d["g"]
    return area*b - mounts + bearing_insert.volume_change(_insert(d))


def build(part, d, length):
    """Построить подошву и корпус, затем вставку, крепёжные и стопорные отверстия."""
    front = projection(d)
    r, h, g, a = d["w"]-d["h"], d["h"], d["g"], d["a"]/2
    with part.sketch("XOZ") as body:      # вторая координата эскиза на XOZ равна -z
        body.polyline([(-r,-h), (-r,-g), (-a,-g), (-a,0), (a,0), (a,-g), (r,-g), (r,-h)], closed=False)
        body.arc(0, -h, r, 180, 0)
    part.extrude(body, front+d["b"], direction="reverse")
    with part.sketch("XOY") as trim:
        trim.rect(-d["a"], -front, 2*d["a"], front+1)
    part.cut_extrude(trim, direction="both")
    bearing_insert.build(part, _insert(d), h)
    with part.sketch("XOY") as holes:
        for x in (-d["e"]/2, d["e"]/2):
            holes.circle(x, -front-d["b"]/2, d["s"]/2)
    part.cut_extrude(holes, direction="both")
    bearing_insert.screws(part, _insert(d), h, second_up=False)


def draw(d, length=None):
    """Вид со стороны вала с крепёжными отверстиями в проекции."""
    from .drawing import Circle, Line, HIDDEN, _finish, _poly, dim_h, dim_v, num
    a, w, h = d["a"]/2, d["w"], d["h"]
    gap = d["a"]*0.08
    size = gap/3
    prims = _poly(outline(d))
    prims.extend(Circle(0,h,radius) for radius in bearing_insert.draw_circles(_insert(d)))
    for x in (-d["e"]/2, d["e"]/2):
        for edge in (x-d["s"]/2, x+d["s"]/2):
            prims.append(Line(edge,0,edge,d["g"],HIDDEN))
    dim_h(prims,-a,a,0,-2*gap,f"a {num(2*a)}",size)
    dim_h(prims,-d["e"]/2,d["e"]/2,0,-gap,f"e {num(d['e'])}",size)
    dim_v(prims,0,h,-a,-a-gap,f"h {num(h)}",size)
    dim_v(prims,0,w,a,a+gap,f"w {num(w)}",size)
    return _finish(prims,[(-a-3*gap,-3*gap,a+3*gap,w+gap)])


# допуск объёма: КОМПАС неточно считает массу на пересечениях цилиндров (стопорные отверстия в кольце), живьём не измерено
SHAPES = {"bearing_kp": Shape("bearing_kp", "Подшипник корпусной KP", KEYS, False, "", check, volume, build,
                              volume_tol=2e-3)}
DRAWERS = {"bearing_kp": draw}
LEGENDS = {"bearing_kp": list(zip(KEYS, ("диаметр вала","длина подошвы","ширина подошвы","шаг отверстий",
    "толщина подошвы","высота оси","крепёжное отверстие","общая высота","ширина кольца","до заднего торца кольца"), KEYS))}
