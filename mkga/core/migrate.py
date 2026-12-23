"""Миграции форматов файлов данных мода (T08, п. 7).

Файл данных с полем версии формата (по умолчанию ``schema_version``) при чтении приводится к текущей
версии цепочкой шагов. Перед первой миграцией старый файл копируется в ``<имя>.bak<версия>``
(например ``settings.json.bak1``), копия никогда не перезаписывается. Файл без поля версии считается
версией 0. Файл новее, чем знает программа (после отката на старую версию), не трогается и не
понижается: данные читаются как есть. Неудачный шаг оставляет файл на диске прежним.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Callable, Mapping

VERSION_KEY = "schema_version"

#: Шаг миграции: получает словарь версии N и возвращает словарь версии N+1.
Step = Callable[[dict], dict]


class MigrationError(RuntimeError):
    """Не удалось перевести файл данных на новую версию формата."""


def migrate_data(data: dict, steps: Mapping[int, Step], current: int, *, key: str = VERSION_KEY) -> tuple[dict, bool]:
    """Привести словарь к версии `current`. Возвращает (данные, менялись ли они)."""
    version = data.get(key, 0)
    if isinstance(version, bool) or not isinstance(version, int) or version < 0:
        raise MigrationError(f"поле {key!r} должно быть неотрицательным целым, а не {version!r}")
    if version >= current:
        return data, False
    out = dict(data)
    while version < current:
        step = steps.get(version)
        if step is None:
            raise MigrationError(f"нет шага миграции с версии {version} на {version + 1}")
        out = step(dict(out))
        if not isinstance(out, dict):
            raise MigrationError(f"шаг {version} → {version + 1} вернул не объект")
        version += 1
        out[key] = version
    return out, True


def migrate_json_file(path: str | Path, steps: Mapping[int, Step], current: int, *, key: str = VERSION_KEY,
                      log: Callable[[str], None] = lambda _m: None) -> bool:
    """Мигрировать JSON-файл на месте (с копией ``.bak<версия>``). True, если файл изменён.

    Нет файла или он не JSON-объект: ничего не делается (повреждённый файл обрабатывает владелец данных).
    """
    path = Path(path)
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return False
    if not isinstance(data, dict):
        return False
    old_version = data.get(key, 0)
    new_data, changed = migrate_data(data, steps, current, key=key)
    if not changed:
        return False
    backup = path.with_name(f"{path.name}.bak{old_version}")
    if not backup.exists():
        shutil.copy2(path, backup)
    payload = json.dumps(new_data, ensure_ascii=False, indent=2).encode("utf-8")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".migrate-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    log(f"{path.name}: формат {old_version} → {current}, копия {backup.name}")
    return True


