"""Полоса результата в окнах модов и тексты ошибок простыми словами."""

from __future__ import annotations

import errno
import sys
import tempfile
import unittest
from pathlib import Path

from mkga.core.explain import explain, humanize

from tests import test_fastener_sets, test_ui


def setUpModule():
    test_fastener_sets.setUpModule()


def tearDownModule():
    test_fastener_sets.tearDownModule()


class ExplainTests(unittest.TestCase):
    def test_missing_folder(self):
        text = explain(FileNotFoundError(errno.ENOENT, "No such file or directory", "C:\\Детали\\болт.m3d"))
        self.assertIn("C:\\Детали\\болт.m3d", text)
        self.assertIn("выберите заново", text)
        self.assertNotIn("Errno", text)

    def test_text_of_os_error_inside_mod_message(self):
        text = humanize("Не удалось сохранить файл: [WinError 32] Процесс не может получить доступ к файлу: "
                        "'C:\\\\a\\\\b.xlsx'")
        self.assertIn("Не удалось сохранить файл: Нет доступа: C:\\a\\b.xlsx", text)
        self.assertNotIn("WinError", text)

    def test_kompas_busy(self):
        text = humanize("чтение документа: Call was rejected by callee., код 0x80010001")
        self.assertIn("КОМПАС занят", text)
        self.assertNotIn("0x8001", text)

    def test_unknown_error_is_not_shown_raw(self):
        text = explain(KeyError("shape"))
        self.assertIn("Внутренняя ошибка мода (KeyError)", text)
        self.assertIn("Подробности", text)

    def test_russian_message_is_kept(self):
        self.assertEqual(explain(RuntimeError("набор пуст")), "Набор пуст")


class ResultBarTests(unittest.TestCase):
    setUp = test_ui.DemoWindowTests.setUp

    def run_action(self, win, fn, title="Действие"):
        win.run_in_background(fn, title)
        win.wait_idle()
        return win.result_bar

    def test_success_failure_and_partial(self):
        win = self.win
        bar = self.run_action(win, lambda ctx: ctx.log("Файл сохранён", tag="ok"))
        self.assertEqual((bar.kind, bar.text), ("ok", "Действие: готово\nФайл сохранён"))

        def fail(ctx):
            raise FileNotFoundError(errno.ENOENT, "no", "нет.txt")

        bar = self.run_action(win, fail)
        self.assertEqual(bar.kind, "error")
        self.assertIn("нет.txt", bar.text)
        self.assertNotIn("Traceback", bar.text)
        self.assertIn("Traceback", win.journal_text())

        def partly(ctx):
            ctx.log("Сделано 2 из 3", tag="ok")
            ctx.log("Третий файл открыт в КОМПАС", tag="error")

        bar = self.run_action(win, partly)
        self.assertEqual(bar.kind, "warn")
        self.assertIn("сделано не всё", bar.title)

    def test_message_outside_action_and_quiet_action(self):
        win = self.win
        win.log("Сначала выберите строку.", tag="error")
        win.wait_idle()
        self.assertEqual(win.result_bar.kind, "error")
        bar = self.run_action(win, lambda ctx: ctx.log("служебное", tag="muted"))
        self.assertEqual(bar.kind, "")

    def test_broken_button_handler_is_visible(self):
        win = self.win
        try:
            raise ValueError("boom")
        except ValueError:
            win.root.report_callback_exception(*sys.exc_info())
        win.wait_idle()
        self.assertEqual(win.result_bar.kind, "error")


class DeletedFolderTests(unittest.TestCase):
    setUp = test_fastener_sets.WindowSmokeTests.setUp
    _cleanup = test_fastener_sets.WindowSmokeTests._cleanup

    def test_deleted_folder_is_explained_before_placement(self):
        w = self.win
        w._toggle_sets()
        gone = Path(tempfile.mkdtemp()) / "удалённая"
        w.folder_var.set(str(gone))
        w.ask = lambda *a, **k: False
        w._place_selected()
        w.wait_idle()
        self.assertEqual(w.result_bar.kind, "error")
        self.assertIn("нет", w.result_bar.text)
        self.assertIn("Папка…", w.result_bar.text)

    def test_deleted_folder_can_be_created_again(self):
        w = self.win
        w._toggle_sets()
        gone = Path(tempfile.mkdtemp()) / "удалённая"
        w.folder_var.set(str(gone))
        w.ask = lambda *a, **k: True
        self.assertEqual(w._ready_folder(), gone)
        self.assertTrue(gone.is_dir())


if __name__ == "__main__":
    unittest.main()
