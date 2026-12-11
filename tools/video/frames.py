"""Кадры из mp4 для проверки: python frames.py <mp4> <out.png> [n=6] [times...]
Склеивает n кадров в одну картинку 3x2 (каждый 640 px шириной)."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

import rec


def duration(mp4):
    out = subprocess.run([rec.FFMPEG, "-i", str(mp4)], capture_output=True, text=True, errors="replace").stderr
    for line in out.splitlines():
        if "Duration:" in line:
            h, m, s = line.split("Duration:")[1].split(",")[0].strip().split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    return 0.0


def grab(mp4, t, w=640):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "f.png"
        subprocess.run([rec.FFMPEG, "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(mp4), "-frames:v", "1",
                        "-vf", f"scale={w}:-1", str(p)], check=True)
        return Image.open(p).copy()


def sheet(mp4, out, times):
    ims = [grab(mp4, t) for t in times]
    cols = 3
    rows = (len(ims) + cols - 1) // cols
    W, H = ims[0].size
    s = Image.new("RGB", (W * cols, H * rows), "white")
    for i, im in enumerate(ims):
        s.paste(im, ((i % cols) * W, (i // cols) * H))
    s.save(out)
    return out


if __name__ == "__main__":
    mp4 = Path(sys.argv[1])
    out = sys.argv[2]
    rest = sys.argv[3:]
    if rest and "." in rest[0]:
        times = [float(x) for x in rest]
    else:
        n = int(rest[0]) if rest else 6
        d = duration(mp4)
        times = [d * (i + 0.5) / n for i in range(n)]
    print(round(duration(mp4), 2), [round(t, 1) for t in times])
    sheet(mp4, out, times)
