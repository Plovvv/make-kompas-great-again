"""Голосовой ввод в окне агента: кнопка и согласие на скачивание, вставка текста, понятные причины отказа."""

from __future__ import annotations

import array
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.test_agent_window import AgentWindow, HistoryStore, LIGHT, MemoryKeyStore, ModContext, display_available

from mkga.ai import voice
from tests.test_agent_start_screen import _config

SPEECH = array.array("h", [2000]) * voice.RATE


class FakeRecorder:
    pcm = SPEECH.tobytes()

    def start(self):
        pass

    def stop(self):
        return self.pcm


@unittest.skipUnless(display_available(), "нужен дисплей для tkinter")
class VoiceWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        for name, value in (("supported", None), ("is_installed", True), ("installed_bytes", 254_000_000)):
            patch = mock.patch.object(voice, name, lambda *a, _v=value, **k: _v)
            patch.start()
            self.addCleanup(patch.stop)
        ctx = ModContext(mod_dir=base, data_dir=base / "data", mod_id="agent", connect=lambda: None)
        self.window = AgentWindow(ctx, palette=LIGHT, config=_config(base),
                                  history=HistoryStore(base / "conversations"), keys=MemoryKeyStore(), tools=[],
                                  auto_kompas=False)
        self.addCleanup(self.window.close)
        self.voice = self.window.voice
        self.voice.recorder_factory = FakeRecorder
        self.window.root.update()

    def pump(self):
        end = time.monotonic() + 3
        while self.voice.button.mode != "idle" and time.monotonic() < end:
            self.window.root.update()
            time.sleep(0.01)

    def shown(self) -> bool:
        return bool(self.voice.button.grid_info())

    def test_button_is_there_and_first_click_asks_before_download(self):
        self.assertTrue(self.shown())
        with mock.patch.object(voice, "is_installed", lambda *a, **k: False), \
                mock.patch.object(voice, "install") as install:
            self.voice.toggle()
            dialog = self.voice._dialog
            self.assertIn("install", dialog.buttons)
            self.assertEqual(self.voice.button.mode, "idle")
            install.assert_not_called()
            dialog.close()
        self.voice.show_button(False)
        self.assertFalse(self.shown())

    def test_speech_is_inserted_but_not_sent(self):
        self.voice.transcribe = lambda pcm: "Фаска 2 мм."
        self.window._fill_input("Втулка")
        self.window.input.mark_set("insert", "end-1c")
        self.voice.toggle()
        self.assertEqual(self.voice.button.mode, "recording")
        self.voice.toggle()
        self.pump()
        self.assertEqual(self.window._input_text(), "Втулка Фаска 2 мм.")
        self.assertIn("Проверьте", self.voice.status.cget("text"))
        self.assertFalse(self.window._running)

    def test_silence_failure_and_cancel_say_why(self):
        before = self.window._input_text()
        with mock.patch.object(FakeRecorder, "pcm", b"\0\0" * voice.RATE):
            self.voice.toggle()
            self.voice.toggle()
        self.assertIn("Микрофон молчит", self.voice.status.cget("text"))

        def broken(pcm):
            raise voice.VoiceError("Распознавание не сработало")

        self.voice.transcribe = broken
        self.voice.toggle()
        self.voice.toggle()
        self.pump()
        self.assertEqual(self.voice.status.cget("text"), "Распознавание не сработало")
        self.voice.toggle()
        self.voice.cancel()
        self.assertEqual((self.voice.button.mode, self.window._input_text()), ("idle", before))

    def test_dialog_warns_with_size_before_download_and_removes_model(self):
        with mock.patch.object(voice, "is_installed", lambda *a, **k: False):
            self.voice.open_dialog()
            dialog = self.voice._dialog
            self.assertEqual(dialog.buttons["install"].cget("text"), "Скачать 194 МБ и включить")
            dialog.close()
        self.voice.open_dialog()
        dialog = self.voice._dialog
        with mock.patch.object(voice, "remove") as remove, \
                mock.patch("mkga_agent.voice_ui.messagebox.askyesno", return_value=True):
            dialog.remove()
        remove.assert_called_once_with()
        dialog.close()


if __name__ == "__main__":
    unittest.main()
