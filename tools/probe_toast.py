"""Проверка на Windows: чьим именем и значком подписано уведомление. КОМПАС не нужен.

Показывает одно уведомление тем же кодом, что и мод (Notifier), и печатает, что записано в реестре.

    python tools/probe_toast.py own   # мод отдельным процессом (идентификатор процесса MKGA.probe)
    python tools/probe_toast.py tab   # мод вкладкой хаба (процесс MKGA.probehub, окно MKGA.probe)
    python tools/probe_toast.py clean # убрать записи пробы из реестра
"""

import ctypes
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.ui import app_identity, mod_icon          # noqa: E402
from mkga.ui.notify import Notifier                 # noqa: E402

AGENT_ICON = Path(__file__).resolve().parent.parent / "mods" / "agent" / "icon.png"


def main(mode: str) -> None:
    if mode == "clean":
        app_identity.unregister("MKGA.probe")
        return
    process_id = "MKGA.probe" if mode == "own" else "MKGA.probehub"
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(process_id)
    import tkinter as tk
    root = tk.Tk()
    root.title(f"probe {mode}")
    icon = mod_icon.IconChoice(mod_icon.FILE, "probe", data=AGENT_ICON.read_bytes())
    identity = app_identity.AppIdentity("MKGA.probe", "ИИ-агент", icon, Path(tempfile.gettempdir()) / "mkga-probe")
    notifier = Notifier(root, identity=identity)
    root.after(1000, lambda: notifier.notify("ИИ-агент", f"закончил ({mode})"))

    def done() -> None:
        print(sys.executable, "problems:", notifier.problems)
        root.destroy()

    root.after(9000, done)
    root.mainloop()


if __name__ == "__main__":
    main(sys.argv[1])
