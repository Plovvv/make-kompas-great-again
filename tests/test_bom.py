"""Мод «Ведомость и раскрой» на фейковом КОМПАС: обход, группировка, профиль, CSV/XLSX.

Живой КОМПАС не нужен. Окна не открываются: проверяются только логические модули.
"""

from __future__ import annotations

import gc
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree as ET

from tests.test_ui import display_available

ROOT = Path(__file__).resolve().parent.parent
MOD_DIR = ROOT / "mods" / "bom"
if str(MOD_DIR) not in sys.path:
    sys.path.insert(0, str(MOD_DIR))

from mkga.core import constants as C  # noqa: E402
from mkga.core.fake import FakeDocument, FakeVariable, make_fake_kompas  # noqa: E402
from mkga.core.safe_io import BackupStore  # noqa: E402
from mkga_bom import collect, export  # noqa: E402
from mkga_bom.collect import ProfileMarks, collect_assembly, cutting_available  # noqa: E402


def spec_xml(section: int) -> str:
    return (f'<?xml version="1.0"?>\n<infObject>\n<property id="SPCSection" value="{section}" type="int">'
            '\n<property id="subSectionNumb" value="0" type="int" />\n</property>\n</infObject>')


def save_part(k, folder: Path, filename: str, *, title: str, marking: str = "",
              material: str = "Сталь", length: float = 100.0, mass_g: float = 100.0,
              section: int = 20, variable: bool = False) -> Path:
    path = folder / filename
    doc = FakeDocument(filename, path)
    doc.DocumentType = C.ksDocumentPart
    doc._app = k.app7
    top = doc.TopPart
    top.Name = title
    top.Marking = marking
    top.Material = material
    top.Density = 2.7 if "алюм" in material.lower() else 7.85
    top.fake_bbox_mm = (0.0, 0.0, 0.0, 20.0, 20.0, float(length))
    top.fake_mass_g = float(mass_g)
    if variable:
        top.variables = [FakeVariable("Длина", length, "Длина заготовки")]
    doc.properties_xml = spec_xml(section)
    doc.SaveAs(str(path))
    return path


def save_assembly(k, folder: Path, filename: str, title: str, components) -> Path:
    path = folder / filename
    doc = FakeDocument(filename, path)
    doc.DocumentType = C.ksDocumentAssembly
    doc._app = k.app7
    top = doc.TopPart
    top.Name = title
    for component, count in components:
        for _ in range(count):
            added = top.Parts.AddFromFile(str(component), True, False)
            assert added is not None, component
    doc.SaveAs(str(path))
    return path


def row_for(rows, filename: str):
    return next(row for row in rows if Path(row.file).name == filename)


def profile_for(profiles, filename: str):
    return next(row for row in profiles if Path(row.file).name == filename)


class BomTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.folder = self.tmp / "проект"
        self.folder.mkdir()
        self.data = self.tmp / "data"
        self.k = make_fake_kompas((25, 0, 5, 0))

        self.profile_1000 = save_part(
            self.k, self.folder, "Профиль 20х20 - 1000.m3d",
            title="Профиль алюминиевый конструкционный (паз 6) 20х20, длина 1000 мм",
            material="AlMgSi 6060 T6 (алюминиевый сплав)", length=1000, mass_g=380, section=30)
        self.profile_500 = save_part(
            self.k, self.folder, "Профиль 20х20 - 500 - чёрный.m3d",
            title="Профиль алюминиевый конструкционный (паз 6) 20х20, длина 500 мм, чёрный",
            material="AlMgSi 6060 T6 (алюминиевый сплав)", length=500, mass_g=190, section=30)
        self.property_profile = save_part(
            self.k, self.folder, "Особенный профиль.m3d", title="Особенный профиль",
            marking="ОСОБ.001", material="Сталь", length=999, mass_g=700, section=30, variable=True)
        self.unmarked_profile = save_part(
            self.k, self.folder, "Гнутый профиль.m3d", title="Гнутый профиль",
            material="Сталь", length=650, mass_g=500, section=30)
        self.fastener = save_part(
            self.k, self.folder, "Винт DIN 912 - M8 x 25.m3d",
            title="Винт с цилиндрической головкой DIN 912 - M8 x 25",
            material="Сталь", length=25, mass_g=1250, section=25)
        self.subassembly = save_assembly(
            self.k, self.folder, "Узел.a3d", "Узел",
            [(self.profile_1000, 2), (self.fastener, 2)])
        self.assembly = save_assembly(
            self.k, self.folder, "Изделие.a3d", "Изделие",
            [(self.subassembly, 2), (self.profile_1000, 1), (self.profile_500, 3),
             (self.property_profile, 1), (self.unmarked_profile, 1), (self.fastener, 4)])

        marks = ProfileMarks(self.data)
        marks.set(self.property_profile, True)
        marks.set(self.unmarked_profile, True)
        # FakeApp7 помнит деталь, но не XML свойств документа. Раздел спецификации
        # подставляем так, как его вернул бы настоящий КОМПАС из сохранённого файла.
        sections = {str(self.fastener.resolve()): 25}
        for path in (self.profile_1000, self.profile_500, self.property_profile, self.unmarked_profile):
            sections[str(path.resolve())] = 30

        def spec_for(doc):
            return sections.get(str(Path(getattr(doc, "Path", "")).resolve()))

        with mock.patch.object(collect.inspect3d, "_spec_section", side_effect=spec_for):
            self.bom = collect_assembly(self.k, self.assembly, data_dir=self.data)

    def tearDown(self):
        self._tmp.cleanup()

    def test_quantities_are_grouped_by_file_through_subassemblies(self):
        self.assertEqual(self.bom.errors, [])
        self.assertEqual(row_for(self.bom.rows, "Узел.a3d").kind, "assembly")
        self.assertEqual(row_for(self.bom.rows, "Узел.a3d").quantity, 2)
        # 1 в сборке + 2 в каждой из двух подсборок = 5
        self.assertEqual(row_for(self.bom.rows, "Профиль 20х20 - 1000.m3d").quantity, 5)
        # 4 в сборке + 2 в каждой из двух подсборок = 8
        self.assertEqual(row_for(self.bom.rows, "Винт DIN 912 - M8 x 25.m3d").quantity, 8)
        self.assertEqual(row_for(self.bom.rows, "Винт DIN 912 - M8 x 25.m3d").kind, "standard")
        self.assertEqual(row_for(self.bom.rows, "Профиль 20х20 - 1000.m3d").kind, "profile")
        self.assertEqual(row_for(self.bom.rows, "Винт DIN 912 - M8 x 25.m3d").section,
                         "Стандартные изделия")
        self.assertEqual(row_for(self.bom.rows, "Винт DIN 912 - M8 x 25.m3d").designation, None)
        self.assertEqual(row_for(self.bom.rows, "Винт DIN 912 - M8 x 25.m3d").name,
                         "Винт с цилиндрической головкой DIN 912 - M8 x 25")

    def test_profile_sources_and_manual_marks(self):
        p1000 = profile_for(self.bom.profiles, "Профиль 20х20 - 1000.m3d")
        p500 = profile_for(self.bom.profiles, "Профиль 20х20 - 500 - чёрный.m3d")
        prop = profile_for(self.bom.profiles, "Особенный профиль.m3d")
        unmarked = profile_for(self.bom.profiles, "Гнутый профиль.m3d")
        self.assertEqual((p1000.quantity, p500.quantity), (5, 3))
        self.assertEqual(p1000.section_key, "Профиль 20х20")
        self.assertEqual(p500.section_key, "Профиль 20х20")
        # Каталог пишет длину в наименование («..., длина 1000 мм»): она и берётся, без пометки «проверьте».
        self.assertEqual((p1000.length_mm, p1000.length_source, p1000.needs_check),
                         (1000.0, "catalog", False))
        self.assertEqual((p500.length_mm, p500.length_source, p500.needs_check),
                         (500.0, "catalog", False))
        self.assertEqual(prop.length_mm, 999.0)
        self.assertEqual(prop.length_source, "property")
        self.assertFalse(prop.needs_check)
        self.assertEqual((unmarked.length_mm, unmarked.length_source, unmarked.needs_check),
                         (650.0, "bbox", True))

    def test_csv_has_bom_semicolon_cyrillic_and_decimal_comma(self):
        data = export.to_csv(self.bom.rows)
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        text = data.decode("utf-8-sig")
        self.assertIn("Наименование;Раздел;Материал;Масса, кг;Количество", text.splitlines()[0])
        self.assertIn("Винт с цилиндрической головкой DIN 912 - M8 x 25", text)
        self.assertIn("1,25", text)                       # 1250 г = 1,25 кг
        self.assertIn("\r\n", text)

    def test_xlsx_is_zip_with_well_formed_xml_and_cyrillic(self):
        data = export.to_xlsx(export.make_sheets(self.bom))
        self.assertTrue(data.startswith(b"PK"))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            self.assertIn("xl/workbook.xml", names)
            for name in names:
                if name.endswith(".xml") or name.endswith(".rels"):
                    ET.fromstring(archive.read(name))
            workbook = ET.fromstring(archive.read("xl/workbook.xml"))
            ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
            sheet_names = [node.get("name") for node in workbook.find(f"{ns}sheets")]
            self.assertEqual(sheet_names, [export.PURCHASED_SHEET, export.PROFILE_SHEET,
                                           export.CUTTING_SHEET])
            xml_texts = "".join(archive.read(name).decode("utf-8") for name in names
                                if name.endswith(".xml"))
            self.assertIn("Винт с цилиндрической головкой", xml_texts)
            self.assertIn("Покупные и стандартные", xml_texts)
            self.assertIn('t="inlineStr"', xml_texts)
            sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
            numeric = [cell for cell in sheet.iter(f"{ns}c")
                       if cell.get("t") is None and cell.find(f"{ns}v") is not None]
            self.assertTrue(numeric, "количество должно быть числовой ячейкой, а не текстом")

    def test_save_writes_only_through_session(self):
        target = self.tmp / "out" / "Ведомость.xlsx"
        store = BackupStore(self.tmp / "backups", trash=lambda path: path.unlink())
        data = export.to_xlsx(export.make_sheets(self.bom))
        with store.begin("bom", "тест экспорта") as session:
            export.save(session, target, data)
        self.assertEqual(target.read_bytes(), data)
        sessions = store.sessions()
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].operations[0].path, str(target.resolve()))

    def test_profile_marks_survive_reload_and_can_exclude(self):
        path = self.tmp / "some" / "Деталь.m3d"
        marks = ProfileMarks(self.tmp / "marks")
        self.assertIsNone(marks.get(path))
        marks.set(path, True)
        self.assertTrue(ProfileMarks(self.tmp / "marks").get(path))
        marks.set(path, False)
        self.assertFalse(ProfileMarks(self.tmp / "marks").get(path))
        self.assertTrue((self.tmp / "marks" / "profiles.json").is_file())

    @unittest.skipUnless(cutting_available(), "нет mkga_bom/cutting.py (пишется отдельной задачей)")
    def test_cut_groups_make_one_piece_per_quantity_unit(self):
        from mkga_bom.cutting import CutSettings
        settings = {row.section_key: CutSettings(bar_length=6000, kerf=3, trim=0)
                    for row in self.bom.profiles}
        plans = collect.cut_groups(self.bom.profiles, settings)
        plan = plans["Профиль 20х20"]
        lengths = sorted(piece.length for bar in plan.bars for piece in bar.pieces)
        self.assertEqual(lengths, [500.0] * 3 + [1000.0] * 5)
        self.assertEqual(len(plan.unplaced), 0)
        self.assertTrue(all(piece.label for bar in plan.bars for piece in bar.pieces))


class ForeignPartsTests(unittest.TestCase):
    """Модели из чужих библиотек (живой v25, 11.12.2026): раздела в детали нет, он в спецификации сборки."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        folder = tmp / "Модуль"
        folder.mkdir()
        self.k = make_fake_kompas((25, 0, 5, 0))
        self.washer = save_part(self.k, folder, "- Шайба\xa06 DIN\xa0125.m3d", title="", length=1.6, mass_g=1)
        self.nut = save_part(self.k, folder, "Сухарь пазовый М6.m3d", title="Сухарь пазовый М6", length=10)
        self.profile = save_part(self.k, folder, "Профиль конструкционный.m3d", title="Профиль конструкционный",
                                 marking="ИТМО.425045.746612.001", material="Д16", length=240)
        self.execution = save_part(self.k, folder, "ИТМО.425045.746612.001-01.m3d", title="",
                                   marking="ИТМО.425045.746612.001-01", material="Д16", length=520)
        self.bracket = save_part(self.k, folder, "Кронштейн.m3d", title="Кронштейн", marking="ИТМО.001", length=50)
        self.assembly = save_assembly(self.k, folder, "Модуль каркаса.a3d", "Модуль каркаса",
                                      [(self.washer, 4), (self.nut, 4), (self.profile, 2), (self.execution, 1),
                                       (self.bracket, 1)])
        sections = {collect.file_key(self.nut): 30, collect.file_key(self.profile): 20,
                    collect.file_key(self.execution): 20, collect.file_key(self.bracket): 20}
        with mock.patch.object(collect.inspect3d, "_spec_section", return_value=None), \
                mock.patch.object(collect, "spec_sections", return_value=sections) as spec:
            self.bom = collect_assembly(self.k, self.assembly, data_dir=tmp / "data")
        self.spec_calls = spec.call_count

    def test_sections_from_assembly_spec_and_fastener_names(self):
        self.assertEqual(self.bom.errors, [])
        washer = row_for(self.bom.rows, self.washer.name)
        nut = row_for(self.bom.rows, self.nut.name)
        self.assertEqual((washer.kind, washer.section, washer.quantity), ("standard", "Стандартные изделия", 4))
        self.assertEqual((nut.kind, nut.section, nut.quantity), ("purchased", "Прочие изделия", 4))
        self.assertEqual(row_for(self.bom.rows, self.bracket.name).kind, "part")
        self.assertEqual(self.spec_calls, 1)          # спецификация верхней сборки читается один раз

    def test_profile_family_by_designation_is_one_section(self):
        base = profile_for(self.bom.profiles, self.profile.name)
        execution = profile_for(self.bom.profiles, self.execution.name)
        self.assertEqual(base.section_key, "ИТМО.425045.746612.001")
        self.assertEqual(execution.section_key, base.section_key)
        self.assertEqual((base.length_mm, base.length_source, base.needs_check), (240.0, "bbox", True))
        self.assertEqual((execution.length_mm, execution.quantity), (520.0, 1))
        plans = collect.cut_groups(self.bom.profiles)
        self.assertEqual(list(plans), ["ИТМО.425045.746612.001"])

    def test_spec_sections_reads_base_objects(self):
        from types import SimpleNamespace as NS

        class Coll:
            def __init__(self, items): self.items = items
            @property
            def Count(self): return len(self.items)
            def Item(self, i): return self.items[i]

        part = NS(FileName=str(self.nut))
        broken = NS(Geometry=None)                       # без Section: пропускается
        doc = NS(SpecificationDescriptions=Coll([NS(BaseObjects=(NS(Section=30, Geometry=part), broken,
                                                                NS(Section=25, Geometry=(NS(FileName=""),))))]))
        self.assertEqual(collect.spec_sections(doc), {collect.file_key(self.nut): 30})
        self.assertEqual(collect.spec_sections(NS()), {})

    def test_helpers(self):
        self.assertTrue(collect.looks_standard("- Винт ISO\xa07380-1 М6x20"))
        self.assertFalse(collect.looks_standard("Сухарь пазовый М6"))
        self.assertEqual(collect.base_designation("АБВ.001-05"), "АБВ.001")
        self.assertEqual(collect.base_designation("АБВ.001"), "АБВ.001")


class HelpTextTests(unittest.TestCase):
    """Тексты справки (T12) покрывают нужные темы и не выдумывают возможностей."""

    def test_steps_cover_choose_collect_save(self):
        from mkga_bom import help as help_mod
        self.assertEqual(len(help_mod.STEPS), 3)
        text = " ".join(t + " " + b for t, b in help_mod.STEPS).casefold()
        for topic in ("активный документ", "собрать ведомость", "csv", "excel"):
            self.assertIn(topic, text)
        self.assertIn("собрать ведомость", help_mod.STEPS_SUMMARY.casefold())

    def test_cutting_text_covers_stock_kerf_length_and_result(self):
        from mkga_bom import help as help_mod
        text = " ".join(t + " " + b for t, b in help_mod.CUTTING).casefold()
        for topic in ("хлыст", "пропил", "габарит", "указать длину", "остаток", "отходы", "торцовка"):
            self.assertIn(topic, text)

    def test_dark_palette_keeps_text_off_the_button_surface(self):
        from mkga.ui.theme import DARK
        # суть бага: текст кнопок не должен совпадать с фоном кнопок (surface) в тёмной теме
        self.assertNotEqual(DARK.text.casefold(), DARK.surface.casefold())
        self.assertNotEqual(DARK.muted.casefold(), DARK.surface.casefold())
        self.assertNotEqual(DARK.on_accent.casefold(), DARK.accent.casefold())


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class ExportTargetTests(unittest.TestCase):
    """Одна кнопка «Скачать…» (замечание владельца 16.12.2026): формат по расширению или выбранному типу файла."""

    def test_by_extension_and_chosen_type(self):
        try:
            from mkga_bom.ui import export_target
        except ImportError:  # нет tkinter
            self.skipTest("нет tkinter")
        self.assertEqual(export_target("C:/a/Ведомость.csv"), ("csv", "C:/a/Ведомость.csv"))
        self.assertEqual(export_target("C:/a/В.XLSX", "CSV"), ("xlsx", "C:/a/В.XLSX"))
        self.assertEqual(export_target("C:/a/Ведомость", "CSV, UTF-8 с «;» (*.csv)"), ("csv", "C:/a/Ведомость.csv"))
        self.assertEqual(export_target("C:/a/Ведомость", "Excel (*.xlsx)"), ("xlsx", "C:/a/Ведомость.xlsx"))
        self.assertEqual(export_target("C:/a/Ведомость"), ("xlsx", "C:/a/Ведомость.xlsx"))


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class BomSourceButtonsTests(unittest.TestCase):
    def test_layout_b_source_bar_on_top_cut_settings_in_tab(self):
        """Раскладка «Б» (выбор владельца 16.12.2026): сборка сверху, настройки раскроя во вкладке «Раскрой»."""
        from mkga.runner import ModContext
        from mkga_bom.ui import BomWindow
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ctx = ModContext(mod_dir=MOD_DIR, data_dir=Path(tmp.name) / "data", mod_id="bom")
        ctx.data_dir.mkdir(parents=True, exist_ok=True)
        win = BomWindow(ctx)
        self.addCleanup(win.close)
        win.root.geometry("1400x900")
        win.root.update()
        texts = [str(b.cget("text")) for b in self._buttons(win.page)]
        self.assertTrue(any("Скачать…" in x for x in texts))
        self.assertFalse(any(x.endswith("CSV…") or x.endswith("Excel…") for x in texts))
        footer = [str(b.cget("text")) for b in self._buttons(win._actions)]
        self.assertEqual(len(footer), 1, footer)       # внизу только «Скачать…»
        # кнопки источника и «Собрать ведомость» в полосе сверху, целиком
        for btn in (win.active_btn, win.file_btn, win.collect_btn):
            self.assertTrue(str(btn).startswith(str(win.params)), btn.cget("text"))
            self.assertGreaterEqual(btn.winfo_width(), btn.winfo_reqwidth() - 1, btn.cget("text"))
        # поля раскроя и «Рассчитать раскрой» на вкладке «Раскрой»
        self.assertTrue(str(win.section_box).startswith(str(win.cut_split)))
        self.assertTrue(str(win.cut_btn).startswith(str(win.cut_split)))

    @classmethod
    def _buttons(cls, widget):
        from tkinter import ttk
        for child in widget.winfo_children():
            if isinstance(child, ttk.Button):
                yield child
            yield from cls._buttons(child)


class BomWindowTests(unittest.TestCase):
    """Окно мода: тёмная тема и подвижные границы (T12, T16). Нужен дисплей."""

    def setUp(self):
        from mkga.runner import ModContext
        from mkga.ui.theme import DARK
        from mkga_bom.ui import BomWindow
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.ctx = ModContext(mod_dir=MOD_DIR, data_dir=self.tmp / "data", mod_id="bom")
        self.ctx.data_dir.mkdir(parents=True, exist_ok=True)
        self.win = BomWindow(self.ctx, palette=DARK)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        self.win.close()
        self.win = None
        gc.collect()
        self._tmp.cleanup()

    @staticmethod
    def _walk(widget, cls):
        if isinstance(widget, cls):
            yield widget
        for child in widget.winfo_children():
            yield from BomWindowTests._walk(child, cls)

    def test_dark_theme_buttons_and_tabs_have_distinct_colours(self):
        from tkinter import ttk
        self.win.root.update()
        style = ttk.Style(self.win.root)
        buttons = list(self._walk(self.win.page, ttk.Button))
        self.assertTrue(buttons, "в окне должны быть кнопки")
        for btn in buttons:
            name = btn.cget("style") or btn.winfo_class()
            fg = str(style.lookup(name, "foreground") or "").strip().casefold()
            bg = str(style.lookup(name, "background") or "").strip().casefold()
            self.assertNotEqual(fg, bg, f"кнопка {name!r}: текст и фон совпадают в тёмной теме")
        for state in (None, ["selected"], ["active"]):
            fg = str(style.lookup("TNotebook.Tab", "foreground", state) or "").strip().casefold()
            bg = str(style.lookup("TNotebook.Tab", "background", state) or "").strip().casefold()
            self.assertNotEqual(fg, bg, f"вкладка {state or 'обычная'}: текст и фон совпадают в тёмной теме")

    def test_splits_have_panes_minimums_and_saved_key(self):
        from mkga.ui import split
        self.win.root.update()
        self.win.fit_min_size()            # окно не меньше суммы минимумов блоков (как при показе, mainloop)
        self.win.root.update()
        right, cut = self.win.right_split, self.win.cut_split
        self.assertEqual(len(right.panes()), 2, "split: вкладки | журнал")
        self.assertEqual(len(cut.panes()), 2, "вкладка «Раскрой»: таблица | настройки")
        self.win.notebook.select(2)
        self.win.root.update()
        total = cut.total()
        self.assertGreater(total, 1)
        cut.set_positions([total])         # попытка закрыть панель настроек
        self.win.root.update()
        sizes = split.sizes_from_positions(cut.positions(), total, cut.sash_px)
        self.assertTrue(all(s >= m for s, m in zip(sizes, cut._current_mins())), (sizes, cut._current_mins()))
        cut._save()
        saved = self.ctx.settings.get("split.bom.cut")
        self.assertIsNotNone(saved)
        self.assertEqual(len(saved), 1)   # одна граница между двумя блоками
        right._save()
        self.assertIsNotNone(self.ctx.settings.get("split.bom.right"))

if __name__ == "__main__":
    unittest.main()