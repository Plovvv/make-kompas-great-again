"""Сами файлы экспорта (M05): вызовы КОМПАС для STEP, STL, DXF развёртки и PDF чертежа.

Проверено на живом v25 (24.12.2026, переключение исполнений 26.12.2026). Проба: `tools/probe_export_api.py`, живой тест:
`tests/test_live_export.py`, что и откуда взято: `docs/EXPORT.md`.

- STEP, STL: API5 `ksDocument3D.SaveAsToAdditionFormat` на скрыто открытой детали (API7 `SaveAs("x.stp")` пишет
  родной формат, поэтому он не используется).
- PDF: конвертер `Pdf2d.dll` (`Application.Converter(...).Convert`). Берётся ровно этот файл; перебирать библиотеки
  нельзя.
- DXF развёртки: копия детали разворачивается (`SheetMetalBendUnfoldParameters`), из неё делается скрытый чертёж с
  одним видом 1:1, он сохраняется `ksDocument2D.ksSaveToDXF`.

Исходные файлы не сохраняются: всё, что меняется, это копии во временной папке.
"""

from __future__ import annotations

import contextlib
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path

from . import api5, com_iface, constants as C, drawing2d, embodiments, params3d
from .export import ExportError, Item
from .inspect3d import read_bounds
from .kompas import KompasError, com_errors
from .model3d import Part

# Значения поля `format` (ksD3FormatConvType), если библиотеку типов прочитать нельзя. Из примеров на форуме
# АСКОН (3 = STEP AP203, 6 = STL); на своей установке НЕ проверены, проба печатает настоящие.
FALLBACK_FORMATS = {"step": 3, "stl": 6}
_ENUM_NAMES = {"step": "format_STEP", "stl": "format_STL"}
PDF_LIBRARY = "Pdf2d.dll"
_SYSTEM_PATH_BIN = 5          # ksSystemPath(5): папка с библиотеками КОМПАС (по примерам на форуме, не проверено)
_STANDARD_VIEWS = (1, 3, 5)   # спереди, сверху, слева
_HIDE_ANSWER_NO = 2           # IApplication.HideMessage (ksHideMessageEnum): не показывать вопрос, ответить «Нет»


def format_code(fmt: str) -> int:
    """Код формата из библиотеки типов КОМПАС; без неё запасное значение."""
    with contextlib.suppress(Exception):
        from .typelib import read_enums

        for members in read_enums().values():
            if _ENUM_NAMES[fmt] in members:
                return int(members[_ENUM_NAMES[fmt]])
    return FALLBACK_FORMATS[fmt]


class KompasExporter:
    """`make(item, fmt, target)`: записать один файл в `target` (временная папка)."""

    def __init__(self, kompas):
        self.kompas = kompas
        self._codes: dict[str, int] = {}

    def make(self, item: Item, fmt: str, target: Path) -> None:
        if fmt != "pdf" and item.embodiment is not None and item.embodiment != item.current_embodiment:
            with tempfile.TemporaryDirectory(prefix="mkga-emb-", ignore_cleanup_errors=True) as tmp:
                copy = self.embodiment_copy(item.path, item.embodiment, Path(tmp))
                self._make(replace(item, path=copy, embodiment=None), fmt, target)
            return
        self._make(item, fmt, target)

    def embodiment_copy(self, source: Path, index: int, folder: Path) -> Path:
        """Копия детали в `folder`, в которой текущим сохранено исполнение `index`; оригинал не трогается."""
        copy = folder / source.name
        shutil.copy2(source, copy)
        with params3d._opened(self.kompas, copy, read_only=False) as doc:
            manager = "IEmbodimentsManager"
            part = Part.existing(self.kompas, doc)
            with com_errors("переключение исполнения"):
                current = int(com_iface.get(doc, manager, "CurrentEmbodimentIndex"))
                count = int(com_iface.get(doc, manager, "EmbodimentCount"))
                table = False
                with contextlib.suppress(KompasError):     # нет таблицы переменных: геометрию меняет сам КОМПАС
                    table = embodiments.row_follows_embodiments(part, current, count)
                com_iface.call(doc, manager, "SetCurrentEmbodiment", index)
                if int(com_iface.get(doc, manager, "CurrentEmbodimentIndex")) != index:
                    raise ExportError(f"КОМПАС не переключил исполнение {index}")
                if table:                                   # КОМПАС переменные сам не переключает (детали из рецепта)
                    # TopPart берётся заново: взятый до переключения относится к прежнему исполнению, и строка на
                    # нём не действует (живой v25, 26.12.2026).
                    embodiments.apply_row(Part.existing(self.kompas, doc), index)
                # Дважды, как в развёртке: после пересчёта v25 может считать копию изменённой.
                for _ in range(2):
                    doc.RebuildDocument()
                    if doc.Save() is False:
                        raise ExportError("КОМПАС не сохранил копию с исполнением")
        return copy

    def _make(self, item: Item, fmt: str, target: Path) -> None:
        if fmt in ("step", "stl"):
            self.model(item.path, fmt, target)
        elif fmt == "pdf":
            if item.drawing is None or not item.drawing.is_file():
                raise ExportError("чертёж не найден")
            self.drawing_pdf(item.drawing, target)
        elif fmt == "dxf":
            self.flat_dxf(item.path, target)
        else:
            raise ExportError(f"неизвестный формат: {fmt}")

    def _api(self):
        api = api5.Api5()
        source = self.kompas.api5
        if api5._hook(source) is None and api5._hook(self.kompas) is not None:
            source = self.kompas
        return api, api.query(source, "KompasObject")

    # --- STEP и STL -------------------------------------------------------------------------------
    def model(self, source: Path, fmt: str, target: Path) -> None:
        api, kobj = self._api()
        with tempfile.TemporaryDirectory(prefix="mkga-export-", ignore_cleanup_errors=True) as tmp:
            path = source
            if api5.is_open(self.kompas, source):      # открытую у человека деталь не трогаем: берём копию файла
                path = Path(tmp) / source.name
                shutil.copy2(source, path)
            with api5._open_hidden(api, kobj, path) as doc:
                params = api.call(doc, "AdditionFormatParam")
                if params is None:
                    raise KompasError("КОМПАС не вернул параметры экспорта")
                if fmt not in self._codes:
                    self._codes[fmt] = format_code(fmt)
                with com_errors("параметры экспорта"):
                    params.Init()
                    params.format = self._codes[fmt]
                    if fmt == "stl":
                        params.formatBinary = True
                if not api.call(doc, "SaveAsToAdditionFormat", str(target), params):
                    raise KompasError(f"КОМПАС не сохранил {fmt.upper()}")

    # --- PDF --------------------------------------------------------------------------------------
    def pdf_library(self) -> Path:
        api, kobj = self._api()
        folder = str(api.call(kobj, "ksSystemPath", _SYSTEM_PATH_BIN) or "")
        library = Path(folder) / PDF_LIBRARY
        if not folder or not library.is_file():
            raise ExportError(f"не найден конвертер {PDF_LIBRARY} в папке КОМПАС")
        return library

    def drawing_pdf(self, drawing: Path, target: Path) -> None:
        library = self.pdf_library()
        with com_errors("экспорт PDF"):
            converter = self.kompas.app7.Converter(str(library))
            if converter is None:
                raise KompasError("КОМПАС не загрузил конвертер PDF")
            if not converter.Convert(str(drawing), str(target), 0, False):
                raise KompasError(f"конвертер не сохранил PDF для {drawing.name}")

    # --- DXF развёртки ----------------------------------------------------------------------------
    def _refuse_unsaved(self) -> None:
        """На время чертежа КОМПАС отвечает «Нет» на вопросы (:meth:`_quiet`), поэтому несохранённых документов
        в это время быть не должно: иначе такой ответ мог бы отбросить чужие правки. Не прочиталось: считаем, что есть.
        """
        unsaved = []
        with com_errors("открытые документы"):
            docs = self.kompas.app7.Documents
            for index in range(int(docs.Count)):
                doc = docs.Item(index)
                changed = True
                with contextlib.suppress(Exception):
                    changed = bool(doc.Changed)
                if changed:
                    unsaved.append(str(getattr(doc, "Name", "") or "без имени"))
        if unsaved:
            raise ExportError("для DXF развёртки сначала сохраните или закройте документы в КОМПАС: "
                              + ", ".join(unsaved[:3]))

    def flat_dxf(self, source: Path, target: Path) -> None:
        self._refuse_unsaved()
        with tempfile.TemporaryDirectory(prefix="mkga-flat-", ignore_cleanup_errors=True) as tmp:
            copy = Path(tmp) / source.name
            shutil.copy2(source, copy)
            drawing = Path(tmp) / "flat.cdw"
            # Копия остаётся открытой (скрыто), пока чертёж ссылается на неё: живой v25 (A25) иначе при открытии
            # развёрнутой копии в чертеже спрашивает «Обновлены массо-центровочные характеристики. Сохранить?»
            # и зависает на AddStandartViews. Закрывается копия без сохранения.
            with params3d._opened(self.kompas, copy, read_only=False) as doc:
                thin = self._unfold_copy(doc)
                with self._quiet():
                    self._flat_drawing(copy, thin, drawing)
            self._save_dxf(drawing, target)

    @contextlib.contextmanager
    def _quiet(self):
        """Пока строится чертёж по временной копии, КОМПАС сам отвечает «Нет» на вопросы.

        Живой v25 (26.12.2026): внутри `AddStandartViews` появлялся вопрос «Обновлены массо-центровочные
        характеристики. Сохранить изменения в документе …\\sheet.m3d?» и держал вызов без конца. Прежняя настройка
        возвращается сразу после чертежа; в остальное время сообщения КОМПАС не подавляются.
        """
        app = self.kompas.app7
        previous = None
        with contextlib.suppress(Exception):
            previous = int(app.HideMessage)
            app.HideMessage = _HIDE_ANSWER_NO
        try:
            yield
        finally:
            if previous is not None:
                with contextlib.suppress(Exception):
                    app.HideMessage = previous

    def _unfold_copy(self, doc) -> int:
        """Развернуть открытую КОПИЮ детали и сохранить её; вернуть ось толщины листа (0 X, 1 Y, 2 Z)."""
        with com_errors("развёртка"):
            top = doc.TopPart
            faces = [f for f in com_iface.get(top, "IFeature7", "ModelObjects", C.o3d_face) or ()
                     if f.IsPlanar]
            if not faces:
                raise ExportError("у детали нет плоских граней: развернуть не от чего")
            base = max(faces, key=lambda f: float(f.GetArea(C.ksLUnMM)))
            params = com_iface.get(top, "ISheetMetalContainer", "SheetMetalBendUnfoldParameters")
            params.FixedFaces = base          # живой v25 (A25): без неподвижной грани развёртка не меняет деталь
            params.Unfold = True
            doc.RebuildDocument()
            box = read_bounds(top)
            # Дважды: после пересчёта v25 может считать копию изменённой. Последним идёт сохранение, а не пересчёт.
            # Save() в живом v25 возвращает None, а не True: ошибкой считаем только False.
            for _ in range(2):
                doc.RebuildDocument()
                if doc.Save() is False:
                    raise ExportError("КОМПАС не сохранил копию с развёрткой")
        sizes = [box[i + 3] - box[i] for i in range(3)]
        return sizes.index(min(sizes))

    def _flat_drawing(self, copy: Path, thin: int, target: Path) -> None:
        """Скрытый чертёж с одним видом развёртки 1:1, смотрящим вдоль толщины листа."""
        for kind in _STANDARD_VIEWS:
            doc = self.kompas.new_document(C.ksDocumentDrawing, False)
            try:
                with com_errors("вид развёртки"):
                    views = doc.ViewsAndLayersManager.Views
                    before = int(views.Count)
                    if not views.AddStandartViews(str(copy), drawing2d.PROJECTION_NAME, (kind,),
                                                  0.0, 0.0, 1.0, 20.0, 20.0):
                        raise ExportError("КОМПАС не построил вид развёртки")
                    # Без рамки и основной надписи: в DXF только контур и линии сгиба (живой v25: стиль оформления 0).
                    sheet = doc.LayoutSheets.ItemByNumber(1)
                    sheet.LayoutStyleNumber = 0.0
                    sheet.Update()
                    view = views.View(before)
                    origin = drawing2d._project(view, (0, 0, 0))
                    unit = [0.0, 0.0, 0.0]
                    unit[thin] = 1.0
                    tip = drawing2d._project(view, unit)
                    if abs(tip[0] - origin[0]) > 1e-6 or abs(tip[1] - origin[1]) > 1e-6:
                        continue                   # толщина видна сбоку: не тот вид
                    view.Unfold = True
                    view.BendLinesVisible = True
                    if not view.Update():
                        raise ExportError("КОМПАС не обновил вид развёртки")
                    com_iface.call(view, "IAssociationView", "Rebuild")
                    doc.SaveAs(str(target))   # живой v25: SaveAs возвращает None, успех проверяем по файлу
                    if not target.is_file():
                        raise ExportError("КОМПАС не сохранил временный чертёж развёртки")
                    return
            finally:
                self.kompas.close_document(doc)
        raise ExportError("грань развёртки не параллельна ни одной основной плоскости")

    def _save_dxf(self, drawing: Path, target: Path) -> None:
        api, kobj = self._api()
        doc = api.query(api.call(kobj, "Document2D"), "ksDocument2D")
        if not api.call(doc, "ksOpenDocument", str(drawing), True):
            raise KompasError("КОМПАС не открыл временный чертёж развёртки")
        try:
            if not api.call(doc, "ksSaveToDXF", str(target)):
                raise KompasError("КОМПАС не сохранил DXF")
        finally:
            api.call(doc, "ksCloseDocument")
