"""Запись футажей: ffmpeg (весь экран, курсор), плавная мышь, ввод текста, лог событий.

Используется сценами tools/video/scene_*.py. Только Windows. Координаты в физических пикселях экрана.
"""
from __future__ import annotations

import ctypes
import json
import math
import os
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

import win32api
import win32con
import win32gui
import win32process

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:  # noqa: BLE001
    ctypes.windll.user32.SetProcessDPIAware()

FFMPEG = os.environ.get("MKGA_FFMPEG") or (
    str(Path.home() / r"AppData\Local\Packages\PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0") +
    r"\LocalCache\local-packages\Python313\site-packages\imageio_ffmpeg\binaries\ffmpeg-win-x86_64-v9.0.2.exe")
OUT = Path(str(Path.home() / r"Documents\MKGA-Telegram\video-0.4.0"))
SCREEN = (win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1))

user32 = ctypes.windll.user32


# --- окна -------------------------------------------------------------------------------------------

def windows(title_part: str = "", exe: str = "", visible=True):
    out = []

    def cb(h, _):
        if visible and not win32gui.IsWindowVisible(h):
            return True
        t = win32gui.GetWindowText(h)
        if title_part and title_part.lower() not in t.lower():
            return True
        if exe:
            try:
                _, pid = win32process.GetWindowThreadProcessId(h)
                hp = win32api.OpenProcess(0x1000, False, pid)
                name = win32process.GetModuleFileNameEx(hp, 0)
                if exe.lower() not in os.path.basename(name).lower():
                    return True
            except Exception:  # noqa: BLE001
                return True
        out.append((h, t))
        return True

    win32gui.EnumWindows(cb, None)
    return out


def find(title_part: str = "", exe: str = "", timeout: float = 0.0):
    end = time.time() + timeout
    while True:
        w = windows(title_part, exe)
        if w:
            return w[0][0]
        if time.time() >= end:
            return None
        time.sleep(0.2)


def rect(h):
    """Видимый прямоугольник окна (без тени DWM): x, y, w, h."""
    r = wintypes.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 9, ctypes.byref(r), ctypes.sizeof(r)) == 0:
        return [r.left, r.top, r.right - r.left, r.bottom - r.top]
    x1, y1, x2, y2 = win32gui.GetWindowRect(h)
    return [x1, y1, x2 - x1, y2 - y1]


def front(h):
    """Окно на передний план (обход запрета SetForegroundWindow: Alt, AttachThreadInput, topmost)."""
    import win32process as wp
    for attempt in range(3):
        try:
            if win32gui.IsIconic(h):
                win32gui.ShowWindow(h, win32con.SW_RESTORE)
            fg = win32gui.GetForegroundWindow()
            cur = win32api.GetCurrentThreadId()
            other = wp.GetWindowThreadProcessId(fg)[0] if fg else 0
            if other and other != cur:
                ctypes.windll.user32.AttachThreadInput(cur, other, True)
            if attempt > 0:   # Alt подсвечивает меню окна: только если без него не вышло
                win32api.keybd_event(0x12, 0, 0, 0)
                win32api.keybd_event(0x12, 0, 2, 0)
            win32gui.SetWindowPos(h, win32con.HWND_TOPMOST, 0, 0, 0, 0, 0x0001 | 0x0002)
            win32gui.SetWindowPos(h, win32con.HWND_NOTOPMOST, 0, 0, 0, 0, 0x0001 | 0x0002)
            win32gui.BringWindowToTop(h)
            win32gui.SetForegroundWindow(h)
            if other and other != cur:
                ctypes.windll.user32.AttachThreadInput(cur, other, False)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.3)
        if win32gui.GetForegroundWindow() == h:
            return True
    return False


def maximize(h):
    win32gui.ShowWindow(h, win32con.SW_MAXIMIZE)
    time.sleep(0.4)


def place(h, x, y, w, hh):
    win32gui.ShowWindow(h, win32con.SW_RESTORE)
    win32gui.SetWindowPos(h, 0, x, y, w, hh, win32con.SWP_NOZORDER)
    time.sleep(0.3)


def minimize(h):
    win32gui.ShowWindow(h, win32con.SW_MINIMIZE)


# --- мышь и клавиатура --------------------------------------------------------------------------------

def pos():
    return win32api.GetCursorPos()


def move(x, y, dur: float = 0.6):
    x0, y0 = pos()
    n = max(2, int(dur * 120))
    for i in range(1, n + 1):
        t = i / n
        e = t * t * (3 - 2 * t)
        win32api.SetCursorPos((int(x0 + (x - x0) * e), int(y0 + (y - y0) * e)))
        time.sleep(dur / n)


def click(x=None, y=None, dur: float = 0.6, button="left", double=False, pause=0.3):
    if x is not None:
        move(x, y, dur)
    time.sleep(pause)
    down, up = ((win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP) if button == "left"
                else (win32con.MOUSEEVENTF_RIGHTDOWN, win32con.MOUSEEVENTF_RIGHTUP))
    for _ in range(2 if double else 1):
        win32api.mouse_event(down, 0, 0)
        time.sleep(0.05)
        win32api.mouse_event(up, 0, 0)
        time.sleep(0.08)


def drag(x1, y1, x2, y2, dur=1.0, button="left"):
    move(x1, y1, 0.5)
    down, up = ((win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP) if button == "left"
                else (win32con.MOUSEEVENTF_MIDDLEDOWN, win32con.MOUSEEVENTF_MIDDLEUP))
    win32api.mouse_event(down, 0, 0)
    time.sleep(0.1)
    move(x2, y2, dur)
    time.sleep(0.1)
    win32api.mouse_event(up, 0, 0)


def wheel(n, x=None, y=None):
    if x is not None:
        move(x, y, 0.4)
    for _ in range(abs(n)):
        win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, 120 if n > 0 else -120)
        time.sleep(0.08)


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _I(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _I)]


def _send_unicode(ch):
    code = ord(ch)
    arr = (INPUT * 2)()
    for i, flags in enumerate((0x0004, 0x0004 | 0x0002)):  # KEYEVENTF_UNICODE, KEYUP
        arr[i].type = 1
        arr[i].u.ki = KEYBDINPUT(0, code, flags, 0, 0)
    user32.SendInput(2, arr, ctypes.sizeof(INPUT))


def type_text(text, cps: float = 14.0):
    for ch in text:
        if ch == "\n":
            key("shift+enter")
        else:
            _send_unicode(ch)
        time.sleep(1.0 / cps)


VK = {"enter": 0x0D, "tab": 0x09, "esc": 0x1B, "backspace": 0x08, "delete": 0x2E, "ctrl": 0x11, "shift": 0x10,
      "alt": 0x12, "home": 0x24, "end": 0x23, "down": 0x28, "up": 0x26, "left": 0x25, "right": 0x27,
      "f5": 0x74, "space": 0x20}


def key(combo: str, pause=0.05):
    parts = combo.lower().split("+")
    codes = [VK[p] if p in VK else ord(p.upper()) for p in parts]
    for c in codes:
        win32api.keybd_event(c, 0, 0, 0)
        time.sleep(0.03)
    for c in reversed(codes):
        win32api.keybd_event(c, 0, 2, 0)
        time.sleep(0.03)
    time.sleep(pause)


def sleep(s):
    time.sleep(s)


# --- снимки --------------------------------------------------------------------------------------------

def shot(path, scale=3, box=None):
    from PIL import ImageGrab
    im = ImageGrab.grab(all_screens=True)
    if box:
        im = im.crop((box[0], box[1], box[0] + box[2], box[1] + box[3]))
    if scale != 1:
        im = im.resize((im.width // scale, im.height // scale))
    im.save(path)
    return path


# --- запись ---------------------------------------------------------------------------------------------

class Recorder:
    def __init__(self, name: str, folder: Path | None = None, record: bool = True):
        self.name = name
        self.folder = Path(folder or OUT / "raw")
        self.folder.mkdir(parents=True, exist_ok=True)
        self.record = record
        self.events: list[dict] = []
        self.rects: dict = {}
        self.hide: list = []
        self.notes: list[str] = []
        self.t0 = None
        self.proc = None

    @property
    def mp4(self):
        return self.folder / f"{self.name}.mp4"

    def start(self):
        if self.record:
            cmd = [FFMPEG, "-y", "-loglevel", "error", "-f", "gdigrab", "-framerate", "30", "-draw_mouse", "1",
                   "-i", "desktop", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
                   "-pix_fmt", "yuv420p", str(self.mp4)]
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, creationflags=0x08000000)
            # ffmpeg начинает писать примерно через 0.5-1 с; время отсчитываем от его старта
            time.sleep(1.0)
        self.t0 = time.time() - (1.0 if self.record else 0.0)
        self.ev("запись началась")
        return self

    def t(self):
        return round(time.time() - self.t0, 2)

    def ev(self, text, **kw):
        e = {"t": self.t(), "event": text}
        e.update(kw)
        self.events.append(e)
        print(f"[{e['t']:7.2f}] {text}", flush=True)
        return e

    def zoom(self, text, box, **kw):
        """Шаг с прямоугольником для зума (x, y, w, h в пикселях экрана)."""
        return self.ev(text, zoom_px=[int(v) for v in box], **kw)

    def click(self, text, x, y, **kw):
        e = self.ev(text, click_px=[int(x), int(y)], **kw)
        click(x, y)
        return e

    def window(self, key, h):
        self.rects.setdefault(key, []).append({"t": self.t(), "rect_px": rect(h)})

    def hide_rect(self, box, why, t_from=None, t_to=None):
        self.hide.append({"rect_px": [int(v) for v in box], "why": why, "t_from": t_from, "t_to": t_to})

    def stop(self, extra: dict | None = None):
        self.ev("запись закончилась")
        if self.proc:
            try:
                self.proc.stdin.write(b"q")
                self.proc.stdin.flush()
            except Exception:  # noqa: BLE001
                pass
            try:
                self.proc.wait(30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        data = {"video": self.mp4.name, "screen_px": list(SCREEN), "windows_scale": "200% (192 dpi)", "fps": 30,
                "events": self.events, "window_rects": self.rects, "hide_rects": self.hide, "notes": self.notes}
        if extra:
            data.update(extra)
        (self.folder / f"{self.name}.events.json").write_text(json.dumps(data, ensure_ascii=False, indent=1),
                                                              encoding="utf-8")
        return data


def locate_y(template_path, x0, y_from, y_to, step=2):
    """Найти по вертикали место шаблона (строки окна, которые сдвигаются): вернуть y центра или None."""
    import numpy as np
    from PIL import Image, ImageGrab
    tpl = np.asarray(Image.open(template_path).convert("L"), dtype=np.int16)
    h, w = tpl.shape
    im = np.asarray(ImageGrab.grab(all_screens=True).convert("L"), dtype=np.int16)
    best, by = None, None
    for y in range(y_from, y_to - h, step):
        d = np.abs(im[y:y + h, x0:x0 + w] - tpl).mean()
        if best is None or d < best:
            best, by = d, y
    return (by + h // 2) if best is not None and best < 12 else None
