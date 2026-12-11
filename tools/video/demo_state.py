r"""Демо-состояние MKGA для записи и возврат настроек владельца.

python demo_state.py backup   # один раз: копия настроек в BACKUP (уже сделана вручную)
python demo_state.py apply    # демо-папки, только «Главная», светлая тема, диалоги владельца убраны в BACKUP
python demo_state.py restore  # вернуть настройки и диалоги владельца; демо-диалоги в BACKUP\demo-conversations
Хаб должен быть закрыт.
"""
import json
import shutil
import sys
from pathlib import Path
import os

APP = Path(os.environ["APPDATA"]) / "MKGA"
DEMO = Path(str(Path.home() / r"Documents\MKGA-Demo\0.4.0"))
BACKUP = DEMO / "_backup-appdata"
MOVED = BACKUP / "conversations-owner"
FILES = ["hub-tabs.json", "data/agent/settings.json", "data/bom/profiles.json", "data/chat/providers.json",
         "data/components/settings.json", "data/hub/settings.json", "data/versions/settings.json"]


def rj(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


STAGE = DEMO / "_stage"


def wj(p, d):
    """Python из Microsoft Store подменяет запись в %APPDATA%: пишем в STAGE, копирует install.ps1."""
    rel = Path(p).relative_to(APP)
    out = STAGE / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def apply(sets=None):
    conv = APP / "data/chat/conversations"
    MOVED.mkdir(parents=True, exist_ok=True)
    lst = BACKUP / "owner-conversations.txt"
    if not lst.exists():
        lst.write_text("\n".join(f.name for f in conv.glob("*.json")), encoding="utf-8")
    owner = set(lst.read_text(encoding="utf-8").split())
    for f in conv.glob("*.json"):
        if f.name in owner:
            shutil.move(str(f), MOVED / f.name)
    tabs = rj(BACKUP / "hub-tabs.json")
    w = tabs["windows"][0]
    w["tabs"] = [t for t in w["tabs"] if t["kind"] == "home"]
    w["active"] = w["tabs"][0]["id"]
    wj(APP / "hub-tabs.json", tabs)
    c = rj(BACKUP / "data/components/settings.json")
    c["folder"] = str(DEMO / "Каталог")
    c["last_standard"] = "din-912"
    if sets is not None:
        c["fastener_sets"] = sets
    wj(APP / "data/components/settings.json", c)
    v = rj(BACKUP / "data/versions/settings.json")
    v["folder"] = str(DEMO / "Рама")
    v["recent"] = [str(DEMO / "Рама")]
    wj(APP / "data/versions/settings.json", v)
    h = rj(BACKUP / "data/hub/settings.json")
    h["versions_folder"] = str(DEMO / "Рама")
    h["theme"] = "light"
    wj(APP / "data/hub/settings.json", h)
    (DEMO / "Каталог").mkdir(exist_ok=True)


def restore():
    conv = APP / "data/chat/conversations"
    demo = BACKUP / "demo-conversations"
    demo.mkdir(parents=True, exist_ok=True)
    owner = set((BACKUP / "owner-conversations.txt").read_text(encoding="utf-8").split())
    for f in conv.glob("*.json"):
        if f.name not in owner:
            shutil.move(str(f), demo / f.name)
    for f in MOVED.glob("*.json"):
        shutil.move(str(f), conv / f.name)
    # настройки возвращает PowerShell: Copy-Item BACKUP\<rel> -> %APPDATA%\MKGA\<rel>


if __name__ == "__main__":
    {"apply": apply, "restore": restore}[sys.argv[1]]()
    print("ok", sys.argv[1])
