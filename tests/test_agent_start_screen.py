"""A38: стартовый экран, строка запроса с «+», точка связи с КОМПАС, действия над сообщениями.

Проверяется без настоящего КОМПАСа: стартовый экран нового диалога, меню «+» (только «Прикрепить файл»),
точка связи в шапке (серая без КОМПАС, зелёная после проверки, клик — «Переподключить»), примеры-кнопки и
действия над сообщениями (Копировать / Повторить / Изменить и отправить) со временем.
"""

from __future__ import annotations

import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "agent"
if str(MOD_DIR) not in sys.path:
    sys.path.insert(0, str(MOD_DIR))

from tests.test_ui import display_available  # noqa: E402

from mkga.ai import attachments as ai_attachments  # noqa: E402
from mkga.ai.config import Config, Provider  # noqa: E402
from mkga.ai.credentials import MemoryKeyStore  # noqa: E402
from mkga.ai.history import HistoryStore  # noqa: E402
from mkga.runner import ModContext  # noqa: E402
from mkga.ui.theme import LIGHT  # noqa: E402

from mkga_agent.ui import EXAMPLES, START_TITLE, AgentWindow  # noqa: E402


def _config(base: Path) -> Config:
    config = Config(
        providers=[Provider(name="Тест", kind="openai_compatible",
                            base_url="http://127.0.0.1:9", model="m1", models=["m1"])],
        active="Тест")
    config.path = base / "providers.json"
    config.save()
    return config


class _FakeDoc:
    Name = "Фланец.m3d"


class _FakeKompas:
    is_study = False
    is_home = False
    version = (26, 0, 0)
    active_document = _FakeDoc()


class _FakeMenu:
    """Ловит пункты меню, чтобы проверить содержимое без настоящего всплывающего окна."""

    theme = SimpleNamespace(px=int)

    def __init__(self, *args, **kwargs):
        self.labels: list[str] = []
        self.commands: list = []

    def add_command(self, **kwargs):
        self.labels.append(str(kwargs.get("label") or ""))
        self.commands.append(kwargs.get("command"))

    def add_separator(self):
        pass

    def add_cascade(self, **kwargs):
        self.labels.append(str(kwargs.get("label") or ""))
        self.commands.append(None)

    def submenu(self):
        return self

    def popup(self, *args, **kwargs):
        pass


@unittest.skipUnless(display_available(), "нужен дисплей для tkinter")
class StartScreenTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.ctx = ModContext(mod_dir=self.base, data_dir=self.base / "data",
                              mod_id="agent", connect=lambda: None)
        self.window = AgentWindow(self.ctx, palette=LIGHT, config=_config(self.base),
                                  history=HistoryStore(self.base / "conversations"),
                                  keys=MemoryKeyStore(), tools=[], auto_kompas=False)
        self.window.root.update()

    def tearDown(self) -> None:
        try:
            self.window.close()
        except Exception:  # noqa: BLE001 - окно могло уже закрыться
            pass
        self.window = None
        self._tmp.cleanup()

    def _pump(self, seconds: float = 5.0, until=None) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                self.window.root.update()
            except tk.TclError:
                return bool(until()) if until is not None else True
            if until is not None and until():
                return True
            time.sleep(0.01)
        return bool(until()) if until is not None else True

    @staticmethod
    def _texts(widget) -> list[str]:
        from tkinter import ttk

        texts: list[str] = []

        def walk(node):
            for child in node.winfo_children():
                if isinstance(child, (tk.Label, ttk.Label, ttk.Button)):
                    try:
                        texts.append(str(child.cget("text")))
                    except tk.TclError:
                        pass
                walk(child)

        walk(widget)
        return texts

    # ------------------------------------------------------------------ стартовый экран

    def test_start_screen_shows_title_examples_and_prompt(self) -> None:
        window = self.window
        self.assertTrue(window.start_card.winfo_ismapped())
        self.assertFalse(window.transcript_card.winfo_ismapped())
        self.assertTrue(window.examples_frame.winfo_ismapped())
        self.assertFalse(window.start_connect_btn.winfo_ismapped())  # провайдер уже подключён
        labels = self._texts(window.start_card)
        self.assertIn(START_TITLE, labels)
        for example in EXAMPLES:
            self.assertIn(example, labels)
        # строка запроса видна всегда, вместе с «+» и «Отправить»
        self.assertTrue(window.input.winfo_ismapped())
        self.assertTrue(window.plus_btn.winfo_ismapped())
        self.assertTrue(window.send_btn.winfo_ismapped())

    def test_start_screen_shows_connect_when_no_provider(self) -> None:
        window = self.window
        window.config.providers = []
        window._provider = None
        window._model = ""
        window._acp_spec = None
        window.new_conversation()
        window.root.update()
        self.assertTrue(window.start_connect_btn.winfo_ismapped())
        self.assertFalse(window.examples_frame.winfo_ismapped())

    def test_example_button_fills_input(self) -> None:
        window = self.window
        window._use_example(EXAMPLES[0])
        window.root.update()
        self.assertEqual(window._input_text(), EXAMPLES[0])

    def test_start_screen_hides_on_first_message(self) -> None:
        window = self.window
        message = {"role": "user", "content": [{"type": "text", "text": "Сделай втулку"}]}
        window._hide_start_screen()
        window.render.add_user("Сделай втулку", message=message)
        window.root.update()
        self.assertTrue(window.transcript_card.winfo_ismapped())
        self.assertFalse(window.start_card.winfo_ismapped())

    # ------------------------------------------------------------------ строка запроса и «+»

    def test_plus_menu_has_only_attach_file(self) -> None:
        window = self.window
        menu = _FakeMenu()
        with mock.patch("mkga_agent.ui.PopupMenu", lambda *a, **k: menu):
            window._show_plus_menu()
        self.assertEqual(menu.labels, ["Прикрепить файл", "Приложить выделенное", "Набросок на виде",
                                       "Новая папка знаний…", "Знания",
                                       "Голосовой ввод…", "Сделать автоматизацию", "Доработать автоматизацию",
                                       "Объединить автоматизации", "Вернуть прежнюю версию"])
        self.assertEqual(menu.commands[0], window.attachments.choose)

    # ------------------------------------------------------------------ строка запроса: модель, вложения

    def test_model_selector_sits_in_composer(self) -> None:
        window = self.window
        self.assertEqual(window.model_frame.master, window.input_card)
        self.assertTrue(window.model_box.winfo_ismapped())

    def test_composer_bottom_row_stays_one_row_when_narrow(self) -> None:
        """«+», модель и круглая «Отправить» всегда в одной строке (A38): список сжимается, а не уезжает вниз."""
        window = self.window
        for width in (10_000, window.theme.px(200)):
            window._place_selectors(width)
            self.assertEqual(int(window.model_frame.grid_info()["row"]), 3)
        self.assertEqual(int(window.compose_left.grid_info()["row"]), 3)
        self.assertEqual(int(window.send_btn.grid_info()["row"]), 3)
        self.assertEqual(window.send_btn.cget("text"), "Отправить")

    def test_effort_selector_only_for_providers_that_take_it(self) -> None:
        """Глубина размышлений видна, только если пресет её принимает (A38); выбор запоминается."""
        window = self.window
        window._refresh_acp_model_box()
        self.assertEqual(window.acp_effort_box.grid_info(), {})          # «Тест» без пресета: выбора нет
        window._provider = Provider(name="Тест", kind="openai_compatible", base_url="http://127.0.0.1:9",
                                    model="m1", models=["m1"], preset="openai")
        window._refresh_acp_model_box()
        window.root.update()
        self.assertNotEqual(window.acp_effort_box.grid_info(), {})
        self.assertEqual(window._saved_api_effort(), "")
        window._acp_effort_var.set("глубоко")
        window._on_acp_effort_selected()
        self.assertEqual(window._saved_api_effort(), "high")

    def test_user_message_is_rounded_bubble(self) -> None:
        window = self.window
        window._hide_start_screen()
        message = {"role": "user", "content": [{"type": "text", "text": "Сделай втулку"}]}
        window.render.add_user("Сделай втулку", message=message)
        window.root.update()
        self.assertEqual(len(window.render._bubbles), 1)
        bubble = window.render._bubbles[0]
        self.assertTrue(bubble.winfo_ismapped())
        before = int(bubble.cget("width"))
        window.root.geometry("500x700")
        self._pump(1.0)
        self.assertNotEqual(int(bubble.cget("width")), before)       # перерисовывается по ширине переписки
        self.assertIn("Сделай втулку", window.text.get("1.0", "end"))

    def test_message_actions_show_on_hover_and_stay_on_last(self) -> None:
        """Действия под сообщением видны при наведении; постоянно только у последнего сообщения (A38)."""
        window = self.window
        window._hide_start_screen()
        render = window.render
        for text in ("Первое", "Второе"):
            message = {"role": "user", "content": [{"type": "text", "text": text}]}
            render.add_user(text, message=message)
        window.root.update()
        first, last = render._meta_lines
        hidden = lambda tag: "meta_hidden" in window.text.tag_names(window.text.tag_ranges(tag)[0])  # noqa: E731
        self.assertTrue(hidden(first))
        self.assertFalse(hidden(last))
        render._hover_meta(first)
        self.assertFalse(hidden(first))
        render._hover_meta(None)
        self.assertTrue(hidden(first))
        self.assertFalse(hidden(last))        # у последнего остаётся

    def test_usage_menu_replaces_info_column(self) -> None:
        window = self.window
        window._apply_layout(window.theme.px(1500))
        window.root.update()
        self.assertFalse(window.info.winfo_ismapped())
        menu = _FakeMenu()
        with mock.patch("mkga_agent.ui.PopupMenu", lambda *a, **k: menu):
            window._show_usage_menu()
        self.assertTrue(any("токен" in label.lower() or "диалог" in label.lower() for label in menu.labels))

    def test_chips_replace_comboboxes_and_pick_from_menu(self) -> None:
        window = self.window
        window.model_box.configure(values=["А", "Б"])
        picked = []
        window.model_box.bind("<<ComboboxSelected>>", lambda _e: picked.append(window._model_var.get()), add="+")
        window.model_box._choose("Б")
        window.root.update()
        self.assertEqual(picked[-1], "Б")
        self.assertIn("Б", window.model_box.cget("text"))

    def test_attachments_are_above_input(self) -> None:
        window = self.window
        window.attachments.add(ai_attachments.from_bytes("вал.txt", b"abc"))
        window.root.update()
        self.assertLess(int(window.attachments.frame.grid_info()["row"]), int(window.input.grid_info()["row"]))
        # кнопки строки запроса не выталкиваются за край блока ввода
        self.assertLessEqual(window.send_btn.winfo_y() + window.send_btn.winfo_height(),
                             window.input_card.winfo_height())

    # ------------------------------------------------------------------ точка связи с КОМПАС

    def test_kompas_dot_grey_by_default(self) -> None:
        window = self.window
        self.assertEqual(window.doc_var.get(), "КОМПАС не подключён")
        self.assertEqual(window.kompas_dot.cget("foreground"), window.theme.palette.muted)

    def test_kompas_dot_turns_green_and_shows_document(self) -> None:
        window = self.window
        with mock.patch.object(window.ctx, "kompas", return_value=_FakeKompas()):
            window.check_kompas()
            self.assertTrue(self._pump(5, lambda: window._kompas_connected), "проверка не завершилась")
        self.assertTrue(window._kompas_connected)
        self.assertEqual(window.kompas_dot.cget("foreground"), window.theme.palette.ok)
        self.assertEqual(window.doc_var.get(), "Фланец.m3d")

    def test_kompas_menu_has_reconnect(self) -> None:
        window = self.window
        menu = _FakeMenu()
        with mock.patch("mkga_agent.ui.PopupMenu", lambda *a, **k: menu):
            window._show_kompas_menu()
        self.assertIn("КОМПАС не подключён", menu.labels)
        self.assertIn("Переподключить", menu.labels)
        self.assertEqual(menu.commands[menu.labels.index("Переподключить")], window.check_kompas)

    # ------------------------------------------------------------------ действия над сообщениями

    def test_messages_show_time_and_actions(self) -> None:
        window = self.window
        user = {"role": "user", "content": [{"type": "text", "text": "Сделай втулку"}]}
        window.render.add_user("Сделай втулку", message=user)
        window.render.add_assistant("Готово", message={"role": "assistant",
                                                       "content": [{"type": "text", "text": "Готово"}]})
        window.root.update()
        transcript = window.text.get("1.0", "end")
        self.assertIn("Копировать", transcript)
        self.assertIn("Повторить", transcript)
        self.assertIn("Изменить", transcript)
        self.assertIn("time", user)  # время записано в сообщение и уйдёт в историю

    def test_copy_action_copies_text(self) -> None:
        window = self.window
        window._message_action({"role": "assistant",
                                "content": [{"type": "text", "text": "Ответ"}]}, "copy")
        window.root.update()
        self.assertEqual(window.root.clipboard_get(), "Ответ")

    def test_edit_action_fills_input(self) -> None:
        window = self.window
        window._message_action({"role": "user",
                                "content": [{"type": "text", "text": "Вал по чертежу"}]}, "edit")
        window.root.update()
        self.assertEqual(window._input_text(), "Вал по чертежу")


if __name__ == "__main__":
    unittest.main()
