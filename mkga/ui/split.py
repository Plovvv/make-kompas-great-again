"""Подвижные границы между блоками окна (T16).

    split = Split(body, "horizontal", key="main", settings=ctx.settings)
    split.add_pane(tree_card, min_px=t.px(220), weight=0)
    split.add_pane(params_card, min_px=t.px(260), weight=0)
    split.add_pane(drawing_card, min_px=t.px(300), weight=1)
    split.grid(row=0, column=0, sticky="nsew")

- Границу тянут мышью; блок не становится меньше своего `min_px` (`min_px=None`: меньше своего содержимого). Окно
  не сжимается меньше размера, при котором все блоки получают нужное содержимому (`natural_size`, по нему запрос
  Split и `WindowBase.fit_min_size`), поэтому при раскладке по умолчанию ничего не обрезается, а перетаскиванием
  блок можно сделать уже содержимого (до min_px); то, что должно оставаться доступным, держат `ScrollFrame`
  или растягиваемые виджеты (список, холст, текст).
- Двойной щелчок по границе возвращает раскладку по умолчанию (`reset()`).
- Положения сохраняются в `settings` (обычно `ctx.settings`) под ключом `split.<key>` как доли от общего размера
  (переживают смену размера окна и масштаба) и восстанавливаются при первом показе.
- Блоки вкладываются: в панель Split можно положить другой Split с другой ориентацией.
- Чистая логика (`clamp_positions`, `default_positions`, `to_fractions`, `from_fractions`) без Tk, для тестов.

Основа: `ttk.Panedwindow` (стиль `TPanedwindow`, полоса `Sash` из темы). Своё перетаскивание: стандартное
ttk не знает минимумов.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Sequence


# --- логика без Tk ---------------------------------------------------------------------------------
def clamp_positions(positions: Sequence[int], mins: Sequence[int], total: int, sash: int) -> list[int]:
    """Положения границ (координата начала каждой полосы), поправленные так, чтобы каждый блок был не меньше минимума.

    n блоков, n-1 границ. Блок i занимает [начало, граница i); начало блока i+1 = граница i + sash.
    Если места не хватает на все минимумы, минимумы уменьшаются пропорционально (ни один блок не исчезает).
    """
    n = len(mins)
    if n < 2:
        return []
    pos = [int(p) for p in positions][: n - 1]
    while len(pos) < n - 1:
        pos.append(0)
    room = max(0, total - sash * (n - 1))
    need = sum(mins)
    m = list(mins) if need <= room or need == 0 else [mi * room // need for mi in mins]
    # проход слева: граница i не левее суммы минимумов слева
    lo = 0
    for i in range(n - 1):
        lo_i = lo + m[i]
        pos[i] = max(pos[i], lo_i)
        lo = pos[i] + sash
    # проход справа: граница i не правее, чем позволяет сумма минимумов справа
    hi = total
    for i in range(n - 2, -1, -1):
        hi_i = hi - m[i + 1] - sash
        pos[i] = min(pos[i], hi_i)
        hi = pos[i]
    # проход слева ещё раз (на случай, когда правый проход сдвинул слишком влево при нехватке места)
    lo = 0
    for i in range(n - 1):
        pos[i] = max(pos[i], lo + m[i])
        lo = pos[i] + sash
    return pos


def sizes_from_positions(positions: Sequence[int], total: int, sash: int) -> list[int]:
    """Размеры блоков по положениям границ."""
    sizes, start = [], 0
    for p in positions:
        sizes.append(p - start)
        start = p + sash
    sizes.append(total - start)
    return sizes


def default_positions(reqs: Sequence[int], weights: Sequence[int], mins: Sequence[int], total: int,
                      sash: int) -> list[int]:
    """Раскладка по умолчанию: каждый блок получает свой запрошенный размер, остаток (или нехватка) делится по весам."""
    n = len(reqs)
    if n < 2:
        return []
    sizes = [max(r, m) for r, m in zip(reqs, mins)]
    extra = total - sash * (n - 1) - sum(sizes)
    wsum = sum(weights)
    if extra != 0:
        shares = [w / wsum for w in weights] if wsum > 0 else [1.0 / n] * n
        given = [int(extra * s) for s in shares]
        given[-1 if wsum == 0 else max(range(n), key=lambda i: weights[i])] += extra - sum(given)
        sizes = [s + g for s, g in zip(sizes, given)]
    pos, start = [], 0
    for s in sizes[:-1]:
        pos.append(start + s)
        start = start + s + sash
    return clamp_positions(pos, mins, total, sash)


def to_fractions(positions: Sequence[int], total: int) -> list[float]:
    return [round(p / total, 4) for p in positions] if total > 0 else []


def refresh_all(widget: tk.Misc) -> None:
    """Пересчитать запросы всех Split внутри виджета (вызывает `WindowBase.fit_min_size` перед замером страницы)."""
    for child in widget.winfo_children():
        if isinstance(child, Split):
            child.refresh_request()
        refresh_all(child)


def from_fractions(fractions: Sequence[float], total: int) -> list[int]:
    return [int(round(f * total)) for f in fractions]


# --- виджет ------------------------------------------------------------------------------------------
class Split(ttk.Panedwindow):
    """Блоки с подвижными границами, минимумами и запоминанием положения."""

    def __init__(self, parent: tk.Misc, orient: str = "horizontal", *, key: str | None = None,
                 settings: Any = None, style: str = "TPanedwindow", **kw):
        super().__init__(parent, orient=orient, style=style, **kw)
        self.key = key
        self.settings = settings
        self._mins: list[int] = []
        self._weights: list[int] = []
        self._all: list[tuple[tk.Misc, int, int]] = []
        self._user_layout = False       # границы двигал человек (или восстановлены из настроек)     # все блоки в порядке добавления (и скрытые)
        self._drag: int | None = None
        self._restored = False
        self._last_total = 0
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_motion)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Double-Button-1>", self._on_double)
        self.bind("<Configure>", self._on_configure, add="+")

    # --- блоки ---------------------------------------------------------------------------------------
    def add_pane(self, widget: tk.Misc, *, min_px: int | None = 0, weight: int = 1) -> None:
        """min_px: нижняя граница размера блока; кроме неё блок не сжимается меньше запроса своего содержимого."""
        self.add(widget, weight=weight)
        mn = -1 if min_px is None else int(min_px)
        self._mins.append(mn)
        self._weights.append(int(weight))
        self._all.append((widget, mn, int(weight)))
        self._update_request()

    def set_min(self, widget: tk.Misc, min_px: int | None) -> None:
        """Поменять нижнюю границу блока (например, когда ширина нужного содержимого известна после сборки окна)."""
        mn = -1 if min_px is None else int(min_px)
        name = str(widget)
        for i, pane in enumerate(self.panes()):
            if str(pane) == name:
                self._mins[i] = mn
        self._all = [(w, mn if str(w) == name else m, wt) for w, m, wt in self._all]
        self._update_request()
        if self.total() > 1 and len(self._mins) >= 2:
            self.set_positions(self.positions())

    def _current_mins(self) -> list[int]:
        """Минимум блока при перетаскивании: min_px (у min_px=None запрошенный размер содержимого). Блок можно сжать
        меньше его содержимого до min_px: так человек делает одну часть окна уже, а другую шире (T16); содержимое,
        которое должно оставаться доступным, держат ScrollFrame или растягиваемые виджеты."""
        return [mn if mn >= 0 else self._req_of(name) for name, mn in zip(self.panes(), self._mins)]

    def _req_of(self, name) -> int:
        w = self.nametowidget(str(name))
        return w.winfo_reqwidth() if self.horizontal else w.winfo_reqheight()

    def natural_size(self) -> int:
        """Размер, при котором каждый блок получает всё нужное содержимому (не меньше минимума)."""
        sizes = [max(mn, self._req_of(name)) for name, mn in zip(self.panes(), self._current_mins())]
        return sum(sizes) + self.sash_px * max(0, len(sizes) - 1)

    def refresh_request(self) -> None:
        """Пересчитать запрошенный размер (после смены содержимого блоков с min_px=None) и поправить границы."""
        self._update_request()
        if self._restored and self.total() > 1:
            if self._user_layout:
                self.set_positions(self.positions())
            else:
                # раскладку не трогали руками: она следует за содержимым (блоки не уже того, что им нужно);
                # ttk после смены запросов блоков сам переделит место по весам на простое, поэтому ещё раз позже
                self.set_positions(self.default())
                self._reapply_default_later()

    def _reapply_default_later(self) -> None:
        if getattr(self, "_reapply_pending", False):
            return
        self._reapply_pending = True

        def run() -> None:
            self._reapply_pending = False
            try:
                if not self._user_layout and self.total() > 1:
                    self.set_positions(self.default())
            except tk.TclError:
                pass                                       # окно закрыто
        self.after_idle(lambda: self.after_idle(run))

    def _update_request(self) -> None:
        """Запрошенный размер вдоль границ = размер, при котором ничего не обрезается (ttk.Panedwindow сам его не
        пересчитывает при смене содержимого блоков): по нему `WindowBase.fit_min_size` задаёт наименьший размер окна,
        а запас для перетаскивания дают блоки с min_px меньше содержимого."""
        if self._mins:
            self.configure(**{"width" if self.horizontal else "height": self.natural_size()})

    def set_visible(self, widget: tk.Misc, visible: bool) -> None:
        """Скрыть или вернуть блок (узкая/широкая раскладка) без пересоздания виджетов.

        Блок возвращается на своё место по порядку добавления. Положение границ запоминается отдельно для
        каждого числа видимых блоков; после смены раскладка восстанавливается заново.
        """
        shown = [str(w) for w in self.panes()]
        if (str(widget) in shown) == bool(visible):
            return
        if not visible:
            i = shown.index(str(widget))
            self.forget(widget)
            del self._mins[i]
            del self._weights[i]
        else:
            index = 0
            for w, mn, wt in self._all:
                if w is widget:
                    if index >= len(shown):
                        self.add(widget, weight=wt)          # ttk insert не принимает индекс «после последнего»
                    else:
                        self.insert(index, widget, weight=wt)
                    self._mins.insert(index, mn)
                    self._weights.insert(index, wt)
                    break
                if str(w) in shown:
                    index += 1
        self._update_request()
        self._restored = False
        self._last_total = 0
        self.after_idle(self._on_configure)

    @property
    def horizontal(self) -> bool:
        return str(self.cget("orient")) == "horizontal"

    @property
    def sash_px(self) -> int:
        try:
            v = ttk.Style(self).lookup("Sash", "sashthickness")
            return int(v) if v not in ("", None) else 5
        except (tk.TclError, ValueError):
            return 5

    def total(self) -> int:
        return self.winfo_width() if self.horizontal else self.winfo_height()

    def positions(self) -> list[int]:
        return [int(self.sashpos(i)) for i in range(len(self.panes()) - 1)]

    def set_positions(self, positions: Sequence[int]) -> None:
        pos = clamp_positions(positions, self._current_mins(), self.total(), self.sash_px)
        # слева направо, когда граница уходит вправо, иначе справа налево (ttk не пускает границу через соседку)
        order = range(len(pos))
        cur = self.positions()
        if pos and cur and pos[0] > cur[0]:
            order = reversed(range(len(pos)))
        for i in order:
            self.sashpos(i, pos[i])

    def grow(self, widget: tk.Misc, extra: int) -> None:
        """Расширить блок на extra пикселей (например под раскрытые «Размеры»), забрав место у соседа справа
        (снизу; у последнего блока слева), насколько позволяют минимумы."""
        names = [str(n) for n in self.panes()]
        if extra <= 0 or str(widget) not in names or self.total() <= 1:
            return
        i = names.index(str(widget))
        pos = self.positions()
        if i < len(pos):
            pos[i] += extra
        elif i > 0:
            pos[i - 1] -= extra
        self.set_positions(pos)

    def minsize(self) -> int:
        """Сумма минимумов и полос: меньше этого блок сжимать нельзя."""
        return sum(self._current_mins()) + self.sash_px * max(0, len(self._mins) - 1)

    def _reqs(self) -> list[int]:
        out = []
        for name in self.panes():
            w = self.nametowidget(str(name))
            out.append(w.winfo_reqwidth() if self.horizontal else w.winfo_reqheight())
        return out

    def default(self) -> list[int]:
        return default_positions(self._reqs(), self._weights, self._current_mins(), self.total(), self.sash_px)

    def reset(self) -> None:
        """Раскладка по умолчанию; сохранённое положение забывается."""
        self._user_layout = False
        self.set_positions(self.default())
        self._save(clear=True)

    # --- сохранение ----------------------------------------------------------------------------------
    @property
    def _settings_key(self) -> str:
        # при скрытых блоках (set_visible) своё положение на каждое число видимых блоков
        n = len(self._mins)
        return f"split.{self.key}" if n == len(self._all) else f"split.{self.key}.{n}"

    def _save(self, clear: bool = False) -> None:
        if self.settings is None or not self.key:
            return
        try:
            self.settings.set(self._settings_key, None if clear else to_fractions(self.positions(), self.total()))
        except Exception:
            pass                       # настройки не должны ронять окно

    def saved(self) -> list[float] | None:
        if self.settings is None or not self.key:
            return None
        try:
            value = self.settings.get(self._settings_key)
        except Exception:
            return None
        if isinstance(value, list) and len(value) == len(self._mins) - 1 and all(
                isinstance(v, (int, float)) and 0 <= v <= 1 for v in value):
            return [float(v) for v in value]
        return None

    # --- события -------------------------------------------------------------------------------------
    def _on_configure(self, _event=None) -> None:
        total = self.total()
        if total <= 1 or len(self._mins) < 2:
            return
        if not self._restored:
            self._restored = True
            saved = self.saved()
            self._user_layout = saved is not None
            if saved:
                target = from_fractions(saved, total)
                self.after_idle(lambda: self.set_positions(target))
            else:
                self.after_idle(lambda: self.set_positions(self.default()))   # по запросам блоков на момент раскладки
        elif total != self._last_total and not self._user_layout:
            self._reapply_default_later()                                 # раскладка следует за содержимым
        elif total != self._last_total:
            cur = self.positions()
            fixed = clamp_positions(cur, self._current_mins(), total, self.sash_px)
            if fixed != cur:
                self.after_idle(lambda: self.set_positions(fixed))
        self._last_total = total

    def _sash_at(self, x: int, y: int) -> int | None:
        try:
            r = self.tk.call(self._w, "identify", x, y)
        except tk.TclError:
            return None
        try:
            return int(r) if r != "" else None
        except (TypeError, ValueError):
            return None

    def _on_press(self, event):
        idx = self._sash_at(event.x, event.y)
        if idx is None:
            return None
        self._drag = idx
        return "break"

    def _on_motion(self, event):
        if self._drag is None:
            return None
        pos = self.positions()
        pos[self._drag] = event.x if self.horizontal else event.y
        # двигается только перетаскиваемая граница; соседние сдвигаются, только если упёрлись в минимум
        self.set_positions(pos)
        return "break"

    def _on_release(self, _event):
        if self._drag is None:
            return None
        self._drag = None
        self._user_layout = True
        self._save()
        return "break"

    def _on_double(self, event):
        if self._sash_at(event.x, event.y) is None:
            return None
        self.reset()
        return "break"
