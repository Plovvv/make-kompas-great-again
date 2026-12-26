"""Вызовы КОМПАС для M06: пересохранение копии в старый формат и проверка компонентов.

Что подтверждено на живом v25 (26.12.2026): `IKompasDocument1.SaveAsEx(путь, версия)` на скрыто открытой копии
пишет старый формат без окон. Оригиналы этот модуль не открывает.
"""

from __future__ import annotations

from contextlib import contextmanager, suppress
from pathlib import Path

from . import com_iface
from .inspect3d import document_path, read_tree
from .kompas import KompasError, com_errors
from .model3d import Part


class KompasBackend:
    def __init__(self, kompas):
        self.kompas = kompas

    def open_names(self) -> list[str]:
        with com_errors("чтение списка открытых документов"):
            docs = self.kompas.app7.Documents
            paths = [document_path(docs.Item(i)) for i in range(int(docs.Count))]
        return [p.name for p in paths if p is not None]

    @contextmanager
    def _opened(self, path: Path):
        with com_errors(f"открытие {path.name}"):
            doc = self.kompas.app7.Documents.Open(str(path), False, False)
        if doc is None:
            raise KompasError(f"КОМПАС не открыл {path.name}")
        try:
            yield doc
        finally:
            with suppress(Exception):
                doc.Close(0)

    def _info(self, doc, path: Path) -> dict:
        """Масса и число операций детали или сборки; чего прочитать нельзя, того не сравниваем."""
        info: dict = {}
        if path.suffix.lower() in (".m3d", ".a3d"):
            part = Part(self.kompas, doc, owned=False)
            with suppress(Exception):
                info["mass_g"] = part.mass_g
            if path.suffix.lower() == ".m3d":
                with suppress(Exception):
                    info["features"] = len(read_tree(part.top))
        return info

    def convert(self, path: Path, code: int) -> dict:
        with self._opened(path) as doc:
            before = self._info(doc, path)
            with com_errors(f"сохранение {path.name}"):
                ok = com_iface.call(doc, "IKompasDocument1", "SaveAsEx", str(path), code)
            if ok is False:
                raise KompasError("КОМПАС отказался сохранить в эту версию")
        with self._opened(path) as doc:
            return {"before": before, "after": self._info(doc, path)}

    def missing_links(self, path: Path) -> list[str]:
        folder = path.parent.resolve()
        out = []
        with self._opened(path) as doc:
            with com_errors(f"компоненты {path.name}"):
                parts = doc.TopPart.Parts
                for i in range(int(parts.Count)):
                    name = str(parts.Part(i).FileName or "")
                    if not name:
                        continue
                    file = Path(name)
                    # Ссылка на старое место (оригинал в подпапке) не беда, пока копия лежит рядом: после
                    # переноса КОМПАС берёт одноимённый файл из папки сборки (проверено на v25).
                    if not (folder / file.name).is_file():
                        out.append(name)
        return out
