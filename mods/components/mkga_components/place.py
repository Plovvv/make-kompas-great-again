"""Расстановка набора крепежа в открытую сборку (M03, шаг 3): создание деталей и постановка в отверстия.

Каждая деталь создаётся `builder.create_part` в папку `folder` (существующий файл того же типоразмера
используется повторно, иначе деталь строится один раз), затем ставится `fasten.place_in_hole` в то же
отверстие с накопленным посадочным местом. Документ сборки этот модуль не сохраняет; файлы деталей пишутся
через `session` (сессию отката) внутри `builder.create_part`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Mapping, Sequence

from mkga.core import com_iface, fasten, selection

from . import sets
from .builder import Request, create_part, plan
from .catalog import Standard


class PlaceError(RuntimeError):
    """Набор расставить не удалось (текст понятен человеку)."""


class _BuildContext:
    """Минимальный контекст для `builder.create_part`: ей нужны только `kompas()` и `session()`."""

    def __init__(self, kompas, session: Callable[..., object]):
        self._kompas = kompas
        self._session = session

    def kompas(self):
        return self._kompas

    def session(self, title: str, dry_run: bool = False):
        return self._session(title, dry_run=dry_run)


def _folder(folder) -> Path:
    folder = Path(folder)
    if not folder.is_dir():
        raise PlaceError(f"папки нет: {folder}")
    return folder


def place_set(kompas, session, standards: Mapping[str, Standard], doc, folder, fastener_set,
              hole_raw, plane_raw, plane_low_raw=None, swap: bool = False):
    """Создать детали набора и поставить их в одно отверстие; возвращает вставленные компоненты (по порядку).

    `kompas` это подключённый КОМПАС (`ctx.kompas()`), `session` — фабрика сессий отката (`ctx.session`),
    `doc` — открытая сборка, `folder` — папка для файлов деталей, `hole_raw`/`plane_raw` — грани КОМПАС из
    `selection.selected_raw(doc)`.

    `plane_low_raw` (необязательно): вторая опорная грань пакета с другой стороны. Тогда деталь `seat` и всё выше
    ложатся на одну из двух граней (верхней считается грань с нормалью вдоль +Y, `swap` меняет их местами), а детали
    ниже `seat` ставятся на другую грань, от неё наружу, без расстояния до первой: при смене толщины пакета они
    остаются на своей грани."""
    folder = _folder(folder)
    components: list = []
    try:
        if plane_low_raw is None:
            _place_group(kompas, session, standards, doc, folder, fastener_set, hole_raw, plane_raw, components)
        else:
            upper_raw, lower_raw, _thickness = two_planes(doc, plane_raw, plane_low_raw, swap)
            upper, lower = sets.split_for_planes(fastener_set)
            _place_group(kompas, session, standards, doc, folder, upper, hole_raw, upper_raw, components)
            _place_group(kompas, session, standards, doc, folder, lower, hole_raw, lower_raw, components)
    except BaseException:
        _remove_quietly(components)     # набор целиком или никак: уже поставленные детали убираются
        raise
    return components


def two_planes(doc, plane_a_raw, plane_b_raw, swap: bool = False):
    """(верхняя грань, нижняя грань, толщина пакета, мм) из двух выделенных граней КОМПАС."""
    top = doc.TopPart
    da, db = selection.describe(plane_a_raw, top), selection.describe(plane_b_raw, top)
    try:
        upper, thickness = fasten.order_planes(da, db, swap)
    except fasten.FastenError as e:
        raise PlaceError(str(e)) from e
    return (plane_a_raw, plane_b_raw, thickness) if upper == 0 else (plane_b_raw, plane_a_raw, thickness)


def two_plane_warning(standards, doc, fastener_set, plane_a_raw, plane_b_raw, swap: bool = False) -> str:
    """Предупреждение «винт короткий» для набора на двух гранях (пусто, если винт доходит)."""
    _up, _low, thickness = two_planes(doc, plane_a_raw, plane_b_raw, swap)
    return sets.screw_warning_planes(standards, fastener_set, thickness)


def _place_group(kompas, session, standards, doc, folder, fastener_set, hole_raw, plane_raw, components) -> None:
    resolved = sets.resolve(standards, fastener_set)
    cumulative = sets.offsets(standards, fastener_set)      # начало каждой детали над плоскостью (зазоры, деталь на плоскости)
    flipped = sets.flips(standards, fastener_set)            # самоконтрящаяся гайка под стенкой: буртиком от неё
    build_ctx = _BuildContext(kompas, session)
    _place_items(kompas, doc, folder, fastener_set, hole_raw, plane_raw, resolved, cumulative, build_ctx,
                 components, flipped)


def _remove_quietly(components) -> None:
    for raw in reversed(list(components)):
        try:
            com_iface.call(raw, "IFeature7", "Delete")
        except Exception:      # noqa: BLE001 - исходная ошибка важнее
            pass


def _place_items(kompas, doc, folder, fastener_set, hole_raw, plane_raw, resolved, cumulative, build_ctx,
                 components, flipped) -> None:
    for (std, size, dims, length), seat, flip in zip(resolved, cumulative, flipped):
        req = Request(std, size, length, folder, open_after=False)
        p = plan(req)                     # имя файла и проверка размеров без записи
        if not p.path.exists():           # существующую деталь того же типоразмера используем повторно
            create_part(build_ctx, req)
        # потайной винт: верх головки на `seat`, а при зенковке у отверстия касание конусов (18.12.2026)
        raw = fasten.place_in_hole(kompas, doc, p.path, hole_raw, plane_raw, seat_mm=seat, mates=True,
                                   countersunk=sets.countersunk_head(std, dims), flip=flip)
        components.append(raw)


def place_many(kompas, session, standards: Mapping[str, Standard], doc, folder, fastener_set,
               holes, plane, plane_low=None, swap: bool = False):
    """Один набор в каждое отверстие на одной плоскости (или на двух гранях пакета, см. `place_set`);
    возвращает все вставленные компоненты."""
    components: list = []
    try:
        for hole in holes:
            components.extend(place_set(kompas, session, standards, doc, folder, fastener_set, hole, plane,
                                        plane_low, swap))
    except BaseException:
        _remove_quietly(components)     # при ошибке в любом отверстии сборка остаётся как была
        raise
    return components


def undo_last(doc, components: Sequence) -> None:
    """Удалить компоненты, вставленные последним вызовом `place_set`/`place_many` (в обратном порядке).

    Удаление `IFeature7.Delete` (живой v25, 11.12.2026): у IPart7 своего Delete нет, а обращение `raw.Delete` при
    позднем связывании уже удаляет компонент и отдаёт bool, поэтому только через `com_iface.call`. Сопряжения
    удалённых компонентов КОМПАС убирает сам.
    """
    for raw in reversed(list(components)):
        if not com_iface.call(raw, "IFeature7", "Delete"):
            raise PlaceError("КОМПАС не удалил компонент")


# --- запись для отмены ------------------------------------------------------------------------------------
# COM-объекты принадлежат потоку, который их получил: после конца рабочего потока окна вызов на них даёт
# 0x8001010E («интерфейс относится к другому потоку», живой v25, 11.12.2026). Поэтому для отмены
# запоминаются не объекты, а документ, номера и файлы вставленных компонентов; при отмене компоненты
# берутся заново из `TopPart.Parts` в текущем потоке.

def _doc_key(doc) -> str:
    from mkga.core.api5 import document_path
    path = document_path(doc)
    if path is not None:
        return str(path)
    name = getattr(doc, "Name", "")
    return str(name) if isinstance(name, str) else ""


def _file_key(name) -> str:
    return str(name or "").replace("/", "\\").lower()


def part_count(doc) -> int:
    """Сколько компонентов в верхнем уровне сборки (до расстановки, для `make_record`)."""
    return int(doc.TopPart.Parts.Count)


def make_record(doc, start: int) -> dict:
    """Запись последней расстановки: документ, номер первого вставленного компонента и их файлы."""
    parts = doc.TopPart.Parts
    files = [str(parts.Part(i).FileName) for i in range(start, int(parts.Count))]
    return {"doc": _doc_key(doc), "start": int(start), "files": files}


def components_from_record(doc, record: Mapping) -> list:
    """Компоненты последней расстановки, взятые заново в текущем потоке; при расхождении PlaceError."""
    if _doc_key(doc) != record.get("doc"):
        raise PlaceError("Активна другая сборка: откройте ту, в которую ставился набор.")
    parts = doc.TopPart.Parts
    start, files = int(record.get("start", 0)), list(record.get("files", []))
    if int(parts.Count) != start + len(files):
        raise PlaceError("Состав сборки изменился после расстановки: отмените вручную (Ctrl+Z в КОМПАС).")
    found = [parts.Part(start + i) for i in range(len(files))]
    if [_file_key(c.FileName) for c in found] != [_file_key(f) for f in files]:
        raise PlaceError("Компоненты сборки не совпадают с последней расстановкой: отмените вручную.")
    return found
