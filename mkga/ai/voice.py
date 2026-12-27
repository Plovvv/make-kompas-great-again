r"""Голосовой ввод: скачать модель, распознать запись на этом компьютере, удалить модель. Без окна и без сети,
кроме самого скачивания.

Распознаёт внешняя программа sherpa-onnx с моделью GigaAM v3. Обе скачиваются только по согласию человека
из выпусков GitHub, проверяются по SHA-256 из `voice_pin.json` и лежат в `%LOCALAPPDATA%\MKGA\voice`
(`MKGA_HOME\voice`, если задан). Запись с микрофона временная: после распознавания удаляется.
"""

from __future__ import annotations

import array
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import urllib.error
import urllib.request
import uuid
import wave
from pathlib import Path
from typing import Callable

PIN_FILE = Path(__file__).with_name("voice_pin.json")
MARKER = "installed.json"
EXE = "sherpa-onnx-offline.exe"
RATE = 16000                 # частота записи, Гц (моно, 16 бит)
CHUNK_SECONDS = 25           # длинную запись режем на куски по паузам: модель рассчитана на короткие фразы
TIMEOUT_SECONDS = 180


class VoiceError(RuntimeError):
    """Голосовой ввод не сработал; текст понятен человеку и говорит, что делать."""


class Cancelled(VoiceError):
    pass


def load_pin() -> dict:
    return json.loads(PIN_FILE.read_text(encoding="utf-8"))


def voice_dir(env=None) -> Path:
    env = os.environ if env is None else env
    if env.get("MKGA_HOME"):
        return Path(env["MKGA_HOME"]) / "voice"
    if os.name == "nt":
        return Path(env.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "MKGA" / "voice"
    return Path(env.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "MKGA" / "voice"


def supported() -> str | None:
    """None, если голосовой ввод здесь возможен, иначе причина."""
    if os.name != "nt":
        return "Голосовой ввод работает только в Windows."
    if sys.maxsize <= 2 ** 32:
        return "Голосовому вводу нужна 64-разрядная Windows."
    return None


def download_bytes(pin: dict | None = None) -> int:
    return sum(part["size"] for part in (pin or load_pin())["parts"])


def megabytes(size: int) -> int:
    """Мегабайты, как их показывает Проводник (1 МБ = 1024 * 1024 байт), с округлением вверх."""
    return -(-int(size) // (1024 * 1024))


def _files(pin: dict) -> list[str]:
    return [target for part in pin["parts"] for target in part["files"].values()]


def is_installed(folder: Path | None = None, pin: dict | None = None) -> bool:
    folder, pin = folder or voice_dir(), pin or load_pin()
    try:
        marker = json.loads((folder / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return marker.get("version") == pin["version"] and all((folder / name).is_file() for name in _files(pin))


def installed_bytes(folder: Path | None = None) -> int:
    folder = folder or voice_dir()
    total = 0
    for path in folder.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            pass
    return total


def _fetch(part: dict, target: Path, *, progress, done_before: int, total: int,
           cancel: threading.Event, opener) -> None:
    digest, received = hashlib.sha256(), 0
    request = urllib.request.Request(part["url"], headers={"User-Agent": "MKGA"})
    try:
        with opener(request, timeout=60) as response, open(target, "wb") as out:
            while True:
                if cancel.is_set():
                    raise Cancelled("Скачивание отменено.")
                block = response.read(256 * 1024)
                if not block:
                    break
                received += len(block)
                if received > part["size"]:
                    break
                digest.update(block)
                out.write(block)
                progress(done_before + received, total)
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise VoiceError("Не удалось скачать: нет связи с github.com. Проверьте интернет и повторите. "
                         f"({getattr(exc, 'reason', exc)})") from exc
    if received != part["size"] or digest.hexdigest() != part["sha256"]:
        raise VoiceError("Скачанный файл повреждён или не тот (не совпала контрольная сумма). Он удалён, "
                         "повторите скачивание.")


def _unpack(archive: Path, files: dict[str, str], folder: Path, cancel: threading.Event) -> None:
    """Достать из архива только перечисленные файлы; имена на диске берутся из списка, а не из архива."""
    left = dict(files)
    with tarfile.open(archive, "r:bz2") as tar:
        for member in tar:
            if cancel.is_set():
                raise Cancelled("Установка отменена.")
            name = member.name[2:] if member.name.startswith("./") else member.name
            if name in left and member.isfile():
                source = tar.extractfile(member)
                with source, open(folder / left.pop(name), "wb") as out:
                    shutil.copyfileobj(source, out, 1024 * 1024)
            if not left:
                break
    if left:
        raise VoiceError("В скачанном архиве нет нужных файлов: " + ", ".join(sorted(left.values())))


def install(*, progress: Callable[[int, int], None] = lambda done, total: None,
            stage: Callable[[str], None] = lambda text: None, cancel: threading.Event | None = None,
            folder: Path | None = None, pin: dict | None = None, opener=urllib.request.urlopen) -> Path:
    """Скачать и установить. Вызывать только после согласия человека. При ошибке и отмене следов не остаётся."""
    folder, pin, cancel = folder or voice_dir(), pin or load_pin(), cancel or threading.Event()
    total = download_bytes(pin)
    staging = folder.with_name(folder.name + ".new")
    try:
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        need = total * 3     # архивы и распакованная модель одновременно
        if shutil.disk_usage(staging).free < need:
            raise VoiceError(f"Мало места на диске: нужно свободных {megabytes(need)} МБ.")
        done = 0
        for index, part in enumerate(pin["parts"]):
            stage("Скачиваю")
            archive = staging / f"part{index}.tar.bz2"
            _fetch(part, archive, progress=progress, done_before=done, total=total, cancel=cancel, opener=opener)
            done += part["size"]
            stage("Распаковываю")
            _unpack(archive, part["files"], staging, cancel)
            archive.unlink()
        (staging / MARKER).write_text(json.dumps({"version": pin["version"]}), encoding="utf-8")
        shutil.rmtree(folder, ignore_errors=True)
        staging.rename(folder)
    except VoiceError:
        raise
    except (OSError, tarfile.TarError, EOFError) as exc:
        raise VoiceError(f"Не удалось установить модель: {exc}") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return folder


def remove(folder: Path | None = None) -> None:
    """Удалить скачанную модель и программу (папку `voice` целиком, в ней только то, что скачал MKGA)."""
    folder = folder or voice_dir()
    if not folder.exists():
        return
    try:
        (folder / MARKER).unlink(missing_ok=True)      # даже если удалится не всё, модель считается удалённой
        shutil.rmtree(folder)
    except OSError as exc:
        raise VoiceError("Не все файлы модели удалились: возможно, их держит другое окно MKGA или антивирус. "
                         f"Закройте его и удалите ещё раз. ({exc})") from exc


# --- распознавание ------------------------------------------------------------------------------------

def split_pcm(pcm: bytes, seconds: int = CHUNK_SECONDS) -> list[bytes]:
    """Разрезать запись на куски не длиннее `seconds`, по самому тихому месту в последней трети куска."""
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    limit, window = seconds * RATE, RATE // 10
    chunks, start = [], 0
    while len(samples) - start > limit:
        first = start + limit * 2 // 3
        cut = min(range(first, start + limit - window + 1, window),
                  key=lambda i: sum(map(abs, samples[i:i + window]))) + window // 2
        chunks.append(samples[start:cut].tobytes())
        start = cut
    chunks.append(samples[start:].tobytes())
    return chunks


def parse_output(output: str) -> list[str]:
    """Тексты из вывода sherpa-onnx: по строке JSON на каждый файл, в порядке файлов."""
    texts = []
    for line in output.splitlines():
        line = line.strip()
        if line.startswith("{") and '"text"' in line:
            try:
                texts.append(str(json.loads(line)["text"]).strip())
            except (ValueError, KeyError):
                pass
    return texts


def transcribe(pcm: bytes, *, folder: Path | None = None, run=subprocess.run, threads: int | None = None) -> str:
    """Распознать запись (PCM 16 кГц, моно, 16 бит). Пустая строка: речи не слышно."""
    folder = folder or voice_dir()
    if not is_installed(folder):
        raise VoiceError("Модель распознавания не установлена: меню «+» → «Голосовой ввод…».")
    threads = threads or max(1, min(4, (os.cpu_count() or 2) // 2))
    stem = "rec-" + uuid.uuid4().hex[:8]
    names: list[str] = []
    try:
        for index, chunk in enumerate(split_pcm(pcm)):
            names.append(f"{stem}-{index}.wav")
            with wave.open(str(folder / names[-1]), "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(RATE)
                out.writeframes(chunk)
        # пути относительные от папки модели: программа не открывает пути с русскими буквами (имя пользователя)
        argv = [str(folder / EXE), "--encoder=encoder.int8.onnx", "--decoder=decoder.onnx", "--joiner=joiner.onnx",
                "--tokens=tokens.txt", "--model-type=nemo_transducer", f"--num-threads={threads}", *names]
        try:
            result = run(argv, cwd=str(folder), capture_output=True, timeout=TIMEOUT_SECONDS,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as exc:
            raise VoiceError("Распознавание идёт слишком долго и остановлено. Скажите фразу покороче.") from exc
        except OSError as exc:
            raise VoiceError("Программа распознавания не запустилась: возможно, её заблокировал антивирус. "
                             f"Удалите модель и скачайте заново. ({exc})") from exc
        output = (result.stdout + b"\n" + result.stderr).decode("utf-8", errors="replace")
        texts = parse_output(output)
        if result.returncode != 0 or len(texts) != len(names):
            raise VoiceError(f"Распознавание не сработало (код {result.returncode}). Удалите модель и скачайте "
                             "заново: меню «+» → «Голосовой ввод…».")
        return " ".join(text for text in texts if text)
    finally:
        for name in names:
            (folder / name).unlink(missing_ok=True)
