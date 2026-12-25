"""Голосовой ввод без окна, сети и микрофона: установка из архивов, удаление, нарезка, разбор вывода."""

from __future__ import annotations

import array
import hashlib
import io
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from mkga.ai import voice


def _archive(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:bz2") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class VoiceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "voice"
        self.data = _archive({"dist/bin/sherpa-onnx-offline.exe": b"exe", "dist/model.onnx": b"model",
                              "dist/extra.txt": b"x", "../evil.txt": b"evil"})
        self.pin = {"version": "t1", "parts": [{
            "url": "https://example.invalid/a.tar.bz2", "size": len(self.data),
            "sha256": hashlib.sha256(self.data).hexdigest(),
            "files": {"dist/bin/sherpa-onnx-offline.exe": voice.EXE, "dist/model.onnx": "model.onnx"}}]}

    def opener(self, data=None):
        return lambda request, timeout: io.BytesIO(self.data if data is None else data)

    def install(self, **kw):
        kw.setdefault("opener", self.opener())
        return voice.install(folder=self.folder, pin=self.pin, **kw)

    def test_install_takes_only_listed_files_and_remove_deletes_all(self):
        seen = []
        self.install(progress=lambda done, total: seen.append((done, total)))
        self.assertTrue(voice.is_installed(self.folder, self.pin))
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()),
                         sorted([voice.EXE, "model.onnx", voice.MARKER]))
        self.assertEqual(seen[-1], (len(self.data), len(self.data)))
        self.assertFalse((self.folder.parent / "evil.txt").exists())
        voice.remove(self.folder)
        self.assertFalse(self.folder.exists())

    def test_damaged_download_and_cancel_leave_nothing(self):
        with self.assertRaisesRegex(voice.VoiceError, "контрольная сумма"):
            self.install(opener=self.opener(self.data[:-1] + b"?"))
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(voice.Cancelled):
            self.install(cancel=cancel)
        self.assertEqual(list(self.folder.parent.iterdir()), [])

    def test_split_cuts_long_record_at_quiet_place(self):
        loud = array.array("h", [3000]) * (voice.RATE * 20)
        quiet = array.array("h", [0]) * voice.RATE
        pcm = (loud + quiet + loud).tobytes()
        chunks = voice.split_pcm(pcm)
        self.assertEqual(b"".join(chunks), pcm)
        self.assertEqual(len(chunks), 2)
        self.assertTrue(20 * voice.RATE * 2 <= len(chunks[0]) <= 21 * voice.RATE * 2)
        self.assertEqual(voice.split_pcm(b"\0\0" * 100), [b"\0\0" * 100])

    def test_transcribe_uses_relative_names_and_deletes_records(self):
        self.install()
        real = voice.is_installed
        voice.is_installed = lambda folder=None, pin=None: True
        self.addCleanup(setattr, voice, "is_installed", real)
        calls = []

        def run(argv, **kw):
            calls.append((argv, kw))
            self.assertTrue((self.folder / argv[-1]).is_file())
            out = '{"lang": "", "text": " Фаска 2 мм."}\n'.encode("utf-8")
            return SimpleNamespace(returncode=0, stdout=b"", stderr=out)

        self.assertEqual(voice.transcribe(b"\0\0" * voice.RATE, folder=self.folder, run=run), "Фаска 2 мм.")
        argv, kw = calls[0]
        self.assertEqual(kw["cwd"], str(self.folder))
        self.assertNotIn(str(self.folder), " ".join(argv[1:]))
        self.assertEqual(list(self.folder.glob("*.wav")), [])
        with self.assertRaises(voice.VoiceError):
            voice.transcribe(b"\0\0", folder=self.folder,
                             run=lambda argv, **kw: SimpleNamespace(returncode=1, stdout=b"", stderr=b"boom"))
        self.assertEqual(list(self.folder.glob("*.wav")), [])

    def test_real_pin_is_complete(self):
        pin = voice.load_pin()
        for part in pin["parts"]:
            self.assertTrue(part["url"].startswith("https://github.com/k2-fsa/sherpa-onnx/releases/download/"))
            self.assertRegex(part["sha256"], "^[0-9a-f]{64}$")
        self.assertIn(voice.EXE, voice._files(pin))
        self.assertEqual(voice.megabytes(voice.download_bytes(pin)), 194)


if __name__ == "__main__":
    unittest.main()
