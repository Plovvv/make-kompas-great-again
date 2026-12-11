"""Запись «вживую»: ffmpeg держит отдельный процесс, шаги добавляются командами между вызовами.

python live.py start NN-имя            # начать запись в raw/NN-имя.mp4
python live.py ev "подпись" [zoom=x,y,w,h] [click=x,y] [key=value ...]
python live.py note "текст"            # примечание в notes
python live.py hide x,y,w,h "почему"   # прямоугольник, который надо скрыть при монтаже
python live.py stop                    # остановить и собрать NN-имя.events.json
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import rec

STATE = rec.OUT / "raw" / "_live.json"


def _state():
    return json.loads(STATE.read_text(encoding="utf-8"))


def _append(kind, data):
    st = _state()
    with open(st["log"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": kind, **data}, ensure_ascii=False) + "\n")


def serve(name, folder):
    folder = Path(folder)
    mp4 = folder / f"{name}.mp4"
    cmd = [rec.FFMPEG, "-y", "-loglevel", "error", "-f", "gdigrab", "-framerate", "30", "-draw_mouse", "1",
           "-i", "desktop", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p", str(mp4)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, creationflags=0x08000000)
    time.sleep(1.0)
    t0 = time.time() - 1.0
    log = folder / f"{name}.events.jsonl"
    log.write_text("", encoding="utf-8")
    stop = folder / "_live.stop"
    if stop.exists():
        stop.unlink()
    STATE.write_text(json.dumps({"name": name, "folder": str(folder), "t0": t0, "log": str(log),
                                 "pid": os.getpid()}, ensure_ascii=False), encoding="utf-8")
    _append("ev", {"t": 1.0, "event": "запись началась"})
    while not stop.exists():
        time.sleep(0.2)
        if p.poll() is not None:
            break
    t_end = round(time.time() - t0, 2)
    try:
        p.stdin.write(b"q")
        p.stdin.flush()
        p.wait(60)
    except Exception:  # noqa: BLE001
        p.kill()
    events, hide, notes, rects = [], [], [], {}
    for line in log.read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        k = d.pop("kind")
        if k == "ev":
            events.append(d)
        elif k == "hide":
            hide.append(d)
        elif k == "note":
            notes.append(d["text"])
        elif k == "rect":
            rects.setdefault(d["key"], []).append({"t": d["t"], "rect_px": d["rect_px"]})
    events.append({"t": t_end, "event": "запись закончилась"})
    data = {"video": mp4.name, "screen_px": list(rec.SCREEN), "windows_scale": "200% (192 dpi)", "fps": 30,
            "events": events, "window_rects": rects, "hide_rects": hide, "notes": notes}
    (folder / f"{name}.events.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    log.unlink()
    stop.unlink()
    STATE.unlink()


def now():
    return round(time.time() - _state()["t0"], 2)


def ev(text, **kw):
    d = {"t": now(), "event": text}
    for k, v in kw.items():
        if k in ("zoom", "click"):
            d[k + "_px"] = [int(float(x)) for x in str(v).split(",")]
        else:
            d[k] = v
    _append("ev", d)
    print(f"[{d['t']:7.2f}] {text}")


def main():
    cmd = sys.argv[1]
    if cmd == "start":
        name = sys.argv[2]
        folder = sys.argv[3] if len(sys.argv) > 3 else str(rec.OUT / "raw")
        subprocess.Popen([sys.executable, __file__, "_serve", name, folder],
                         creationflags=0x00000008 | 0x00000200 | 0x08000000)
        for _ in range(50):
            if STATE.exists():
                break
            time.sleep(0.2)
        print("started", name, STATE.exists())
    elif cmd == "_serve":
        serve(sys.argv[2], sys.argv[3])
    elif cmd == "ev":
        kw = dict(a.split("=", 1) for a in sys.argv[3:])
        ev(sys.argv[2], **kw)
    elif cmd == "note":
        _append("note", {"text": sys.argv[2]})
    elif cmd == "hide":
        _append("hide", {"t": now(), "rect_px": [int(x) for x in sys.argv[2].split(",")], "why": sys.argv[3]})
    elif cmd == "rect":
        _append("rect", {"t": now(), "key": sys.argv[2], "rect_px": [int(x) for x in sys.argv[3].split(",")]})
    elif cmd == "stop":
        st = _state()
        (Path(st["folder"]) / "_live.stop").write_text("1")
        for _ in range(300):
            if not STATE.exists():
                break
            time.sleep(0.2)
        print("stopped", st["name"])
    elif cmd == "t":
        print(now())


if __name__ == "__main__":
    main()


class LiveR:
    """Тот же интерфейс, что у rec.Recorder, но пишет в живую запись (или просто печатает, если её нет)."""

    def __init__(self):
        self.on = STATE.exists()
        self.notes = []

    def t(self):
        return now() if self.on else 0.0

    def ev(self, text, **kw):
        if self.on:
            d = {"t": now(), "event": text, **kw}
            _append("ev", d)
        print(f"[{self.t():7.2f}] {text}", flush=True)

    def zoom(self, text, box, **kw):
        self.ev(text, zoom_px=[int(v) for v in box], **kw)

    def click(self, text, x, y, **kw):
        self.ev(text, click_px=[int(x), int(y)], **kw)
        rec.click(x, y)

    def window(self, key, h):
        if self.on:
            _append("rect", {"t": now(), "key": key, "rect_px": rec.rect(h)})
