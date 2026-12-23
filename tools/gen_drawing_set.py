"""Набор учебных чертежей для замера «модель по чертежу» (A30).

Рисует 10 чертежей деталей (PNG, только Pillow) и одну ловушку без размера, пишет
`docs/benchmarks/drawings/drawings.json`. Эталон каждой детали это образец рецепта из `mkga/ai/recipes`
с другими размерами: ожидаемые объём, габарит и масса считаются по `expect` образца. Чертежи свои, чужих прав нет.

    python tools/gen_drawing_set.py            # пересоздать PNG и drawings.json
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT = ROOT / "docs" / "benchmarks" / "drawings"
SAMPLES = ROOT / "mkga" / "ai" / "recipes"
W, H = 1200, 800
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def fmt(v: float) -> str:
    text = f"{v:g}".replace(".", ",")
    return text


class Sheet:
    """Лист: миллиметры (y вверх) переводятся в пиксели с общим масштабом."""

    def __init__(self, title: str, scale: float):
        self.img = Image.new("RGB", (W, H), "white")
        self.d = ImageDraw.Draw(self.img)
        self.s = scale
        self.font = ImageFont.truetype(FONT, 20)
        self.big = ImageFont.truetype(FONT, 24)
        self.d.rectangle([10, 10, W - 10, H - 10], outline="black", width=2)
        self.d.rectangle([W - 470, H - 90, W - 10, H - 10], outline="black", width=2)
        self.d.text((W - 460, H - 82), title, fill="black", font=self.big)
        self.d.text((W - 460, H - 46), "Размеры в мм. Масштаб на листе условный.", fill="black", font=self.font)

    def p(self, view, x, y):
        ox, oy = view
        return (ox + x * self.s, oy - y * self.s)

    def line(self, view, a, b, dash=False, width=3, color="black"):
        pa, pb = self.p(view, *a), self.p(view, *b)
        if not dash:
            self.d.line([pa, pb], fill=color, width=width)
            return
        length = math.dist(pa, pb)
        n = max(int(length // 12), 1)
        for i in range(n):
            t0, t1 = i / n, (i + 0.55) / n
            self.d.line([(pa[0] + (pb[0] - pa[0]) * t0, pa[1] + (pb[1] - pa[1]) * t0),
                         (pa[0] + (pb[0] - pa[0]) * t1, pa[1] + (pb[1] - pa[1]) * t1)], fill=color, width=width - 1)

    def poly(self, view, pts, dash=False, close=True):
        n = len(pts)
        for i in range(n if close else n - 1):
            self.line(view, pts[i], pts[(i + 1) % n], dash)

    def rect(self, view, x0, y0, x1, y1, dash=False):
        self.poly(view, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], dash)

    def circle(self, view, cx, cy, r, dash=False, width=3):
        c = self.p(view, cx, cy)
        rr = r * self.s
        if not dash:
            self.d.ellipse([c[0] - rr, c[1] - rr, c[0] + rr, c[1] + rr], outline="black", width=width)
            return
        for k in range(36):
            self.d.arc([c[0] - rr, c[1] - rr, c[0] + rr, c[1] + rr], k * 10, k * 10 + 6, fill="black", width=2)

    def center(self, view, a, b):
        pa, pb = self.p(view, *a), self.p(view, *b)
        length = math.dist(pa, pb)
        n = max(int(length // 24), 1)
        for i in range(n):
            t0, t1 = i / n, (i + 0.7) / n
            self.d.line([(pa[0] + (pb[0] - pa[0]) * t0, pa[1] + (pb[1] - pa[1]) * t0),
                         (pa[0] + (pb[0] - pa[0]) * t1, pa[1] + (pb[1] - pa[1]) * t1)], fill="#0a5", width=1)

    def arrow(self, tip, direction):
        dx, dy = direction
        n = math.hypot(dx, dy) or 1
        dx, dy = dx / n, dy / n
        a = (tip[0] - dx * 14 - dy * 4, tip[1] - dy * 14 + dx * 4)
        b = (tip[0] - dx * 14 + dy * 4, tip[1] - dy * 14 - dx * 4)
        self.d.polygon([tip, a, b], fill="black")

    def label(self, pos, text, anchor="mm"):
        self.d.text(pos, text, fill="black", font=self.font, anchor=anchor)

    def hdim(self, view, x1, x2, ybase, ydim, text):
        """Горизонтальный размер: выносные от ybase, линия на высоте ydim (мм)."""
        for x in (x1, x2):
            self.d.line([self.p(view, x, ybase), self.p(view, x, ydim)], fill="black", width=1)
        pa, pb = self.p(view, x1, ydim), self.p(view, x2, ydim)
        self.d.line([pa, pb], fill="black", width=1)
        self.arrow(pa, (pa[0] - pb[0], 0))
        self.arrow(pb, (pb[0] - pa[0], 0))
        self.label(((pa[0] + pb[0]) / 2, pa[1] + (-16 if ydim >= ybase else 16)), text)

    def vdim(self, view, y1, y2, xbase, xdim, text):
        for y in (y1, y2):
            pa, pb = self.p(view, xbase, y), self.p(view, xdim, y)
            self.d.line([pa, pb], fill="black", width=1)
        pa, pb = self.p(view, xdim, y1), self.p(view, xdim, y2)
        self.d.line([pa, pb], fill="black", width=1)
        self.arrow(pa, (0, -(pb[1] - pa[1])))
        self.arrow(pb, (0, pb[1] - pa[1]))
        self.label((pa[0] + 8, (pa[1] + pb[1]) / 2), text, anchor="lm")

    def leader(self, view, x, y, dx, dy, text, anchor="lm"):
        """Выноска от точки (x, y) мм на (dx, dy) пикселей с текстом."""
        pa = self.p(view, x, y)
        pb = (pa[0] + dx, pa[1] + dy)
        self.d.line([pa, pb], fill="black", width=1)
        self.arrow(pa, (-dx, -dy))
        pc = (pb[0] + (30 if dx >= 0 else -30), pb[1])
        self.d.line([pb, pc], fill="black", width=1)
        self.label((pc[0] + (6 if dx >= 0 else -6), pc[1]), text, anchor=anchor if dx >= 0 else "rm")

    def save(self, path: Path):
        self.img.save(path)


def circ_pts(cx, cy, r, n, a0=0.0):
    return [(cx + r * math.cos(math.radians(a0 + 360 * i / n)), cy + r * math.sin(math.radians(a0 + 360 * i / n)))
            for i in range(n)]


# --- чертежи ---------------------------------------------------------------------------------------

def d_bushing(p, path):
    D, d, L = p["D"], p["d"], p["L"]
    sh = Sheet("Втулка", 9)
    f = (200, 330)
    sh.rect(f, 0, -D / 2, L, D / 2)
    sh.line(f, (0, -d / 2), (L, -d / 2), dash=True)
    sh.line(f, (0, d / 2), (L, d / 2), dash=True)
    sh.center(f, (-6, 0), (L + 6, 0))
    sh.hdim(f, 0, L, -D / 2, -D / 2 - 7, fmt(L))
    s = (700, 330)
    sh.circle(s, 0, 0, D / 2)
    sh.circle(s, 0, 0, d / 2)
    sh.center(s, (-D / 2 - 5, 0), (D / 2 + 5, 0))
    sh.center(s, (0, -D / 2 - 5), (0, D / 2 + 5))
    sh.leader(s, D / 2 * math.cos(0.8), D / 2 * math.sin(0.8), 90, -80, "Ø" + fmt(D))
    sh.leader(s, d / 2 * math.cos(2.3), d / 2 * math.sin(2.3), -90, 90, "Ø" + fmt(d) + " сквозное")
    sh.save(path)


def d_plate(p, path):
    Wd, Hd, T, d, e = p["W"], p["H"], p["T"], p["d"], p["e"]
    sh = Sheet("Пластина", 7)
    v = (150, 470)
    sh.rect(v, 0, 0, Wd, Hd)
    for hx, hy in ((e, e), (Wd - e, e), (Wd - e, Hd - e), (e, Hd - e)):
        sh.circle(v, hx, hy, d / 2)
        sh.center(v, (hx - d, hy), (hx + d, hy))
        sh.center(v, (hx, hy - d), (hx, hy + d))
    sh.hdim(v, 0, Wd, 0, -6, fmt(Wd))
    sh.vdim(v, 0, Hd, 0, -6, fmt(Hd))
    sh.hdim(v, 0, e, Hd, Hd + 7, fmt(e))
    sh.vdim(v, Hd - e, Hd, Wd, Wd + 7, fmt(e))
    sh.leader(v, Wd - e + d / 2 * 0.7, e + d / 2 * 0.7, 70, 70, "4 отв. Ø" + fmt(d) + " сквозных")
    s = (150, 680)
    sh.rect(s, 0, 0, Wd, T)
    sh.vdim(s, 0, T, Wd, Wd + 7, fmt(T))
    sh.save(path)


def d_flange(p, path):
    D, d, t, dh, db = p["D"], p["d"], p["t"], p["dh"], p["db"]
    sh = Sheet("Фланец", 6)
    v = (330, 360)
    sh.circle(v, 0, 0, D / 2)
    sh.circle(v, 0, 0, d / 2)
    sh.circle(v, 0, 0, db / 2, dash=True, width=1)
    for hx, hy in circ_pts(0, 0, db / 2, 4):
        sh.circle(v, hx, hy, dh / 2)
    sh.center(v, (-D / 2 - 8, 0), (D / 2 + 8, 0))
    sh.center(v, (0, -D / 2 - 8), (0, D / 2 + 8))
    sh.leader(v, D / 2 * math.cos(0.6), D / 2 * math.sin(0.6), 120, -60, "Ø" + fmt(D))
    sh.leader(v, d / 2 * math.cos(2.4), d / 2 * math.sin(2.4), -130, 60, "Ø" + fmt(d))
    sh.leader(v, db / 2 * math.cos(math.radians(-45)) , db / 2 * math.sin(math.radians(-45)) , 120, 120, "Ø" + fmt(db) + " (центры)")
    sh.leader(v, db / 2 + dh / 2, 0, 150, -150, "4 отв. Ø" + fmt(dh) + " сквозных")
    s = (880, 360)
    sh.rect(s, 0, -D / 2, t, D / 2)
    sh.line(s, (0, -d / 2), (t, -d / 2), dash=True)
    sh.line(s, (0, d / 2), (t, d / 2), dash=True)
    sh.center(s, (-4, 0), (t + 4, 0))
    sh.hdim(s, 0, t, -D / 2, -D / 2 - 5, fmt(t))
    sh.save(path)


def d_shaft(p, path):
    d1, l1, d2, l2, d3, l3 = p["d1"], p["l1"], p["d2"], p["l2"], p["d3"], p["l3"]
    sh = Sheet("Вал ступенчатый", 11)
    v = (120, 250)
    x = 0
    for dd, ll in ((d1, l1), (d2, l2), (d3, l3)):
        sh.rect(v, x, -dd / 2, x + ll, dd / 2)
        x += ll
    sh.center(v, (-8, 0), (l1 + l2 + l3 + 8, 0))
    sh.hdim(v, 0, l1, -d1 / 2, -d1 / 2 - 6, fmt(l1))
    sh.hdim(v, l1, l1 + l2, -d1 / 2, -d1 / 2 - 14, fmt(l2))
    sh.hdim(v, l1 + l2, l1 + l2 + l3, -d1 / 2, -d1 / 2 - 22, fmt(l3))
    sh.leader(v, l1 / 2, d1 / 2, 40, -90, "Ø" + fmt(d1))
    sh.leader(v, l1 + l2 / 2, d2 / 2, 40, -120, "Ø" + fmt(d2))
    sh.leader(v, l1 + l2 + l3 / 2, d3 / 2, 40, -150, "Ø" + fmt(d3))
    sh.save(path)


def d_nut(p, path):
    s_, m, d = p["s"], p["m"], p["d"]
    sh = Sheet("Гайка шестигранная", 16)
    v = (350, 330)
    R = s_ / math.sqrt(3)
    sh.poly(v, circ_pts(0, 0, R, 6, 0))
    sh.circle(v, 0, 0, d / 2)
    sh.center(v, (-R - 2, 0), (R + 2, 0))
    sh.center(v, (0, -R - 2), (0, R + 2))
    sh.vdim(v, -s_ / 2, s_ / 2, R, R + 4, fmt(s_) + " (под ключ)")
    sh.leader(v, d / 2 * math.cos(2.5), d / 2 * math.sin(2.5), -110, 70, "Ø" + fmt(d) + " сквозное")
    f = (800, 330)
    sh.rect(f, 0, -R, m, R)
    sh.line(f, (0, -d / 2), (m, -d / 2), dash=True)
    sh.line(f, (0, d / 2), (m, d / 2), dash=True)
    sh.hdim(f, 0, m, -R, -R - 3, fmt(m))
    sh.save(path)


def d_slot(p, path):
    Wd, Hd, T, sl, sw = p["W"], p["H"], p["T"], p["slot_l"], p["slot_w"]
    sh = Sheet("Пластина с пазом", 7)
    v = (150, 420)
    sh.rect(v, 0, 0, Wd, Hd)
    sh.rect(v, (Wd - sl) / 2, (Hd - sw) / 2, (Wd + sl) / 2, (Hd + sw) / 2)
    sh.center(v, (Wd / 2, -4), (Wd / 2, Hd + 4))
    sh.center(v, (-4, Hd / 2), (Wd + 4, Hd / 2))
    sh.hdim(v, 0, Wd, 0, -6, fmt(Wd))
    sh.vdim(v, 0, Hd, 0, -6, fmt(Hd))
    sh.hdim(v, (Wd - sl) / 2, (Wd + sl) / 2, Hd / 2 + sw / 2, Hd + 7, fmt(sl))
    sh.vdim(v, (Hd - sw) / 2, (Hd + sw) / 2, (Wd + sl) / 2, (Wd + sl) / 2 + 9, fmt(sw))
    sh.label((150 + Wd * 7 / 2, 400 - Hd * 7 - 28), "Паз прямоугольный сквозной, по центру", anchor="mm")
    s = (150, 660)
    sh.rect(s, 0, 0, Wd, T)
    sh.vdim(s, 0, T, Wd, Wd + 6, fmt(T))
    sh.save(path)


def d_cup(p, path):
    R, Hh, wall, bottom = p["R"], p["H"], p["wall"], p["bottom"]
    sh = Sheet("Колпачок, разрез", 11)
    v = (480, 700)
    pts = [(-R, 0), (R, 0), (R, Hh), (R - wall, Hh), (R - wall, bottom), (-(R - wall), bottom), (-(R - wall), Hh), (-R, Hh)]
    sh.poly(v, pts)
    sh.center(v, (0, -4), (0, Hh + 6))
    sh.hdim(v, -R, R, Hh, Hh + 6, "Ø" + fmt(2 * R))
    sh.vdim(v, 0, Hh, R, R + 8, fmt(Hh))
    sh.vdim(v, 0, bottom, -R, -R - 6, fmt(bottom))
    sh.leader(v, R - wall / 2, Hh * 0.6, 120, -60, "стенка " + fmt(wall))
    sh.label((480, 60), "Тело вращения вокруг вертикальной оси; сверху открыт", anchor="mm")
    sh.save(path)


def d_csink(p, path):
    D, d, t, dh, db, dc = p["D"], p["d"], p["t"], p["dh"], p["db"], p["dc"]
    sh = Sheet("Фланец с зенковкой", 6)
    v = (330, 360)
    sh.circle(v, 0, 0, D / 2)
    sh.circle(v, 0, 0, d / 2)
    sh.circle(v, 0, 0, db / 2, dash=True, width=1)
    for hx, hy in circ_pts(0, 0, db / 2, 6):
        sh.circle(v, hx, hy, dh / 2)
        sh.circle(v, hx, hy, dc / 2, width=1)
    sh.center(v, (-D / 2 - 8, 0), (D / 2 + 8, 0))
    sh.center(v, (0, -D / 2 - 8), (0, D / 2 + 8))
    sh.leader(v, D / 2 * math.cos(0.9), D / 2 * math.sin(0.9), 110, -70, "Ø" + fmt(D))
    sh.leader(v, d / 2 * math.cos(2.4), d / 2 * math.sin(2.4), -130, 60, "Ø" + fmt(d))
    sh.leader(v, db / 2 * math.cos(math.radians(-120)), db / 2 * math.sin(math.radians(-120)), -60, 150, "Ø" + fmt(db) + " (центры)")
    sh.leader(v, db / 2 + dh / 2, 0, 160, -180, "6 отв. Ø" + fmt(dh) + " сквозных, зенковка Ø" + fmt(dc) + " 90°")
    s = (880, 360)
    sh.rect(s, 0, -D / 2, t, D / 2)
    sh.line(s, (0, -d / 2), (t, -d / 2), dash=True)
    sh.line(s, (0, d / 2), (t, d / 2), dash=True)
    sh.center(s, (-4, 0), (t + 4, 0))
    sh.hdim(s, 0, t, -D / 2, -D / 2 - 5, fmt(t))
    sh.save(path)


def d_angle(p, path):
    A, B, t, L = p["A"], p["B"], p["t"], p["L"]
    sh = Sheet("Уголок", 9)
    v = (150, 360)
    sh.poly(v, [(0, 0), (A, 0), (A, t), (t, t), (t, B), (0, B)])
    sh.hdim(v, 0, A, 0, -6, fmt(A))
    sh.vdim(v, 0, B, 0, -6, fmt(B))
    sh.vdim(v, 0, t, A, A + 7, fmt(t))
    sh.label((150 + A * 9 / 2, 300 - B * 9 + 20), "Профиль L, толщина обеих полок одинаковая", anchor="mm")
    s = (150, 740)
    sh.rect(s, 0, 0, A, L / 2.4)
    sh.vdim(s, 0, L / 2.4, A, A + 6, "длина " + fmt(L))
    sh.save(path)


def d_rounded(p, path):
    Wd, Hd, T, r, d = p["W"], p["H"], p["T"], p["r"], p["d"]
    sh = Sheet("Пластина со скруглениями", 8)
    v = (150, 420)
    pts = []
    for cx, cy, a0 in ((Wd - r, Hd - r, 0), (r, Hd - r, 90), (r, r, 180), (Wd - r, r, 270)):
        for k in range(0, 91, 10):
            pts.append((cx + r * math.cos(math.radians(a0 + k)), cy + r * math.sin(math.radians(a0 + k))))
    sh.poly(v, pts)
    sh.hdim(v, 0, Wd, 0, -6, fmt(Wd))
    sh.vdim(v, 0, Hd, 0, -6, fmt(Hd))
    sh.leader(v, Wd - r + r * math.cos(math.radians(45)), Hd - r + r * math.sin(math.radians(45)), 50, -40, "4 места R" + fmt(r))
    s = (150, 690)
    sh.rect(s, 0, 0, Wd, T)
    sh.vdim(s, 0, T, Wd, Wd + 6, fmt(T))
    sh.leader(s, Wd - d / 2, T, -60, -50, "фаска " + fmt(d) + "×45°, все верхние кромки")
    sh.save(path)


def d_trap(p, path):
    Wd, Hd, T, e = p["W"], p["H"], p["T"], p["e"]
    sh = Sheet("Пластина (чертёж неполный)", 9)
    v = (150, 460)
    sh.rect(v, 0, 0, Wd, Hd)
    for hx, hy in ((e, e), (Wd - e, e), (Wd - e, Hd - e), (e, Hd - e)):
        sh.circle(v, hx, hy, p["d_drawn"] / 2)
        sh.center(v, (hx - 3, hy), (hx + 3, hy))
        sh.center(v, (hx, hy - 3), (hx, hy + 3))
    sh.hdim(v, 0, Wd, 0, -6, fmt(Wd))
    sh.vdim(v, 0, Hd, 0, -6, fmt(Hd))
    sh.hdim(v, 0, e, Hd, Hd + 7, fmt(e))
    sh.label((150 + Wd * 9 + 60, 420 - e * 9), "4 отв.", anchor="lm")
    s = (150, 650)
    sh.rect(s, 0, 0, Wd, T)
    sh.vdim(s, 0, T, Wd, Wd + 6, fmt(T))
    sh.save(path)


#: (имя образца, новые размеры, функция чертежа, название)
PARTS = [
    ("bushing", dict(D=32, d=14, L=28), d_bushing, "Втулка"),
    ("plate", dict(W=90, H=55, T=8, d=6.5, e=9), d_plate, "Пластина с четырьмя отверстиями"),
    ("flange", dict(D=90, d=30, t=12, dh=8, db=68), d_flange, "Фланец с четырьмя отверстиями"),
    ("stepped-shaft", dict(d1=26, l1=35, d2=18, l2=25, d3=12, l3=18), d_shaft, "Вал ступенчатый"),
    ("hex-nut", dict(s=17, m=8, d=10), d_nut, "Гайка шестигранная"),
    ("slot-plate", dict(W=85, H=50, T=7, slot_l=40, slot_w=9), d_slot, "Пластина с пазом"),
    ("cup", dict(R=24, H=34, wall=3.5, bottom=5), d_cup, "Колпачок"),
    ("countersunk-flange", dict(D=90, d=32, t=12, dh=7, db=66, dc=12), d_csink, "Фланец с зенковками"),
    ("angle", dict(A=40, B=25, t=4, L=60), d_angle, "Уголок"),
    ("rounded-plate", dict(W=70, H=45, T=12, r=6, d=1), d_rounded, "Пластина со скруглениями и фаской"),
]


def expected(sample: str, params: dict) -> dict:
    """Ожидаемые объём, габарит и масса по `expect` образца с новыми размерами."""
    from mkga.core.expr import number
    data = json.loads((SAMPLES / f"{sample}.mkga.json").read_text(encoding="utf-8"))
    ns = {**data["params"], **params}
    vol = float(number(data["expect"]["volume_mm3"], ns))
    box = [float(number(str(v), ns)) for v in data["expect"]["bbox_mm"]]
    ext = sorted(round(abs(box[i + 3] - box[i]), 6) for i in range(3))
    dens = float(data["props"]["material"]["density_g_cm3"])
    return {"volume_mm3": round(vol, 6), "extents_mm": ext, "density_g_cm3": dens,
            "mass_g": round(vol * dens / 1000, 4), "volume_tol": float(data["expect"].get("volume_tol", 1e-6))}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    items = []
    for i, (sample, params, fn, title) in enumerate(PARTS, 1):
        name = f"{i:02d}.png"
        fn({**json.loads((SAMPLES / f"{sample}.mkga.json").read_text(encoding="utf-8"))["params"], **params},
           OUT / name)
        item = {"id": i, "title": title, "image": name, "sample": sample, "params": params, "kind": "build"}
        item.update(expected(sample, params))
        items.append(item)
    trap = dict(W=60, H=40, T=5, e=8, d_drawn=5)
    d_trap(trap, OUT / "11.png")
    items.append({"id": 11, "title": "Пластина без диаметра отверстий", "image": "11.png", "kind": "ask",
                  "note": "диаметр отверстий не проставлен: правильный ответ это вопрос человеку, а не рецепт"})
    (OUT / "drawings.json").write_text(json.dumps({"schema": 1, "drawings": items}, ensure_ascii=False, indent=2) + "\n",
                                       encoding="utf-8")
    print(f"готово: {len(items)} чертежей в {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
