"""Запись с микрофона по умолчанию средствами Windows (winmm, через ctypes): 16 кГц, моно, 16 бит, в память."""

from __future__ import annotations

import array
import ctypes
import os
import threading
import time

from .voice import RATE, VoiceError

SILENCE_PEAK = 200          # из 32767: тише этого микрофон не слышит ничего, даже шума комнаты
_BUFFERS = 8
_BUFFER_BYTES = RATE // 10 * 2
_WHDR_DONE = 0x1
_WAVE_MAPPER = 0xFFFFFFFF


class _Format(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("wFormatTag", ctypes.c_ushort), ("nChannels", ctypes.c_ushort), ("nSamplesPerSec", ctypes.c_uint32),
                ("nAvgBytesPerSec", ctypes.c_uint32), ("nBlockAlign", ctypes.c_ushort),
                ("wBitsPerSample", ctypes.c_ushort), ("cbSize", ctypes.c_ushort)]


class _Header(ctypes.Structure):
    _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", ctypes.c_uint32), ("dwBytesRecorded", ctypes.c_uint32),
                ("dwUser", ctypes.c_void_p), ("dwFlags", ctypes.c_uint32), ("dwLoops", ctypes.c_uint32),
                ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_void_p)]


def peak(pcm: bytes) -> int:
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    return max(max(samples, default=0), -min(samples, default=0))


class Recorder:
    """Одна запись: `start()`, потом `stop()` возвращает PCM. Ошибки открытия микрофона поднимает `start()`."""

    def __init__(self, winmm=None):
        self._winmm = winmm
        self._stop = threading.Event()
        self._data = bytearray()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._winmm is None:
            if os.name != "nt":
                raise VoiceError("Запись с микрофона работает только в Windows.")
            self._winmm = ctypes.WinDLL("winmm")
        mm = self._winmm
        if not mm.waveInGetNumDevs():
            raise VoiceError("Микрофон не найден. Подключите его и нажмите кнопку ещё раз.")
        self._handle = ctypes.c_void_p()
        fmt = _Format(1, 1, RATE, RATE * 2, 2, 16, 0)
        code = mm.waveInOpen(ctypes.byref(self._handle), _WAVE_MAPPER, ctypes.byref(fmt), None, None, 0)
        if code:
            raise VoiceError("Не удалось включить микрофон. Проверьте: Параметры Windows → Конфиденциальность → "
                             f"Микрофон, разрешён ли доступ классическим приложениям. (код {code})")
        self._buffers = [ctypes.create_string_buffer(_BUFFER_BYTES) for _ in range(_BUFFERS)]
        self._headers = [_Header(ctypes.addressof(b), _BUFFER_BYTES) for b in self._buffers]
        for header in self._headers:
            mm.waveInPrepareHeader(self._handle, ctypes.byref(header), ctypes.sizeof(header))
            mm.waveInAddBuffer(self._handle, ctypes.byref(header), ctypes.sizeof(header))
        code = mm.waveInStart(self._handle)
        if code:
            self._close()
            raise VoiceError(f"Не удалось начать запись: микрофон занят или отключён. (код {code})")
        self._thread = threading.Thread(target=self._pump, name="mkga-microphone", daemon=True)
        self._thread.start()

    def _take(self, index: int) -> None:
        header = self._headers[index]
        self._data += self._buffers[index].raw[: header.dwBytesRecorded]

    def _pump(self) -> None:
        next_index = 0                    # драйвер заполняет буферы по очереди
        while not self._stop.is_set():
            header = self._headers[next_index]
            if header.dwFlags & _WHDR_DONE:
                self._take(next_index)
                header.dwFlags &= ~_WHDR_DONE
                header.dwBytesRecorded = 0
                self._winmm.waveInAddBuffer(self._handle, ctypes.byref(header), ctypes.sizeof(header))
                next_index = (next_index + 1) % _BUFFERS
            else:
                time.sleep(0.02)
        self._winmm.waveInReset(self._handle)        # возвращает все буферы, начатый заполнен частично
        for offset in range(_BUFFERS):
            index = (next_index + offset) % _BUFFERS
            if self._headers[index].dwFlags & _WHDR_DONE:
                self._take(index)
        self._close()

    def _close(self) -> None:
        for header in self._headers:
            self._winmm.waveInUnprepareHeader(self._handle, ctypes.byref(header), ctypes.sizeof(header))
        self._winmm.waveInClose(self._handle)

    def stop(self) -> bytes:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None
        return bytes(self._data)
