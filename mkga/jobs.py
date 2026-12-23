"""Фоновые задания ИИ-агента (A36): очередь, журнал, отмена с откатом.

Задание это список шагов `{tool, arguments}` (инструменты MCP, в том числе `automation_run`). Человек один раз
подтверждает всё задание целиком (окно подтверждения при постановке); шаги идут по одному в процессе-исполнителе
(`python -m mkga jobs worker`), который переживает закрытие окна агента, но не перезапуск ПК. КОМПАС один, поэтому
задания идут строго по очереди; пока задание идёт, остальные записывающие инструменты отказывают (читать можно).

Хранилище на диске (`<MKGA>/jobs/<id>/`): `job.json` (состояние), `log.txt` (журнал), файл `cancel` (просьба
отменить: его видят все процессы). Модуль не зависит от интерфейса и от КОМПАСа: шаги выполняет переданная функция.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

QUEUED, RUNNING, DONE, FAILED, CANCELLED = "queued", "running", "done", "failed", "cancelled"
FINAL = (DONE, FAILED, CANCELLED)
STATUS_TITLES = {QUEUED: "ждёт", RUNNING: "идёт", DONE: "готово", FAILED: "ошибка", CANCELLED: "отменено"}

HEARTBEAT_SECONDS = 2.0       # как часто исполнитель отмечается живым
STALE_SECONDS = 15.0          # старше этого исполнитель считается мёртвым
MAX_STEPS = 200
JOB_TOOLS = ("job_submit", "job_list", "job_status", "job_cancel", "job_rollback")


class JobError(RuntimeError):
    pass


def jobs_dir() -> Path:
    """`<MKGA>/jobs`; MKGA_HOME переопределяет корень (как для журнала MCP)."""
    override = os.environ.get("MKGA_HOME")
    if override:
        return Path(override) / "jobs"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "MKGA" / "jobs"


@dataclass
class StepResult:
    tool: str
    ok: bool
    summary: str = ""
    files: list[str] = field(default_factory=list)
    sessions: list[str] = field(default_factory=list)


@dataclass
class Job:
    id: str
    title: str
    steps: list[dict]
    status: str = QUEUED
    created: float = 0.0
    started: float = 0.0
    finished: float = 0.0
    step: int = 0                              # сколько шагов уже закончено
    results: list[dict] = field(default_factory=list)
    sessions: list[str] = field(default_factory=list)   # сессии отката всего задания
    files: list[str] = field(default_factory=list)
    error: str = ""
    rolled_back: bool = False
    notified: bool = False
    source: str = ""

    @property
    def is_final(self) -> bool:
        return self.status in FINAL

    def status_title(self) -> str:
        return STATUS_TITLES.get(self.status, self.status)


def _atomic_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    # В Windows замена файла, который в этот момент читает другой процесс (окно, `job_status`, тест), даёт
    # PermissionError; без повтора исполнитель падал бы после шага и задание оставалось «идёт» (живая проверка A34).
    for attempt in range(40):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 39:
                raise
            time.sleep(0.05)


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return code.value == 259     # STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class JobStore:
    """Задания на диске. Все процессы читают и пишут одни и те же файлы."""

    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root is not None else jobs_dir()

    # --- чтение и запись -------------------------------------------------------------------------
    def folder(self, job_id: str) -> Path:
        if not job_id or "/" in job_id or "\\" in job_id or job_id.startswith("."):
            raise JobError(f"неверный номер задания: {job_id!r}")
        return self.root / job_id

    def submit(self, title: str, steps: list[dict], source: str = "") -> Job:
        if not steps:
            raise JobError("в задании нет шагов")
        if len(steps) > MAX_STEPS:
            raise JobError(f"в задании больше {MAX_STEPS} шагов")
        job = Job(id=time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:5], title=title.strip() or "Задание",
                  steps=[{"tool": s["tool"], "arguments": s.get("arguments") or {}} for s in steps],
                  created=time.time(), source=source)
        self.save(job)
        self.log(job.id, f"Задание поставлено в очередь: {job.title} ({len(job.steps)} шаг.)")
        return job

    def save(self, job: Job) -> None:
        _atomic_json(self.folder(job.id) / "job.json", asdict(job))

    def load(self, job_id: str) -> Job:
        f = self.folder(job_id) / "job.json"
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            return Job(**{k: v for k, v in data.items() if k in Job.__dataclass_fields__})
        except (OSError, ValueError, TypeError) as e:
            raise JobError(f"задание {job_id} не прочитано: {e}") from e

    def list(self, limit: int = 100) -> list[Job]:
        """Новые первыми."""
        jobs: list[Job] = []
        if self.root.is_dir():
            for d in self.root.iterdir():
                if (d / "job.json").is_file():
                    try:
                        jobs.append(self.load(d.name))
                    except JobError:
                        continue
        jobs.sort(key=lambda j: j.created, reverse=True)
        return jobs[:limit]

    def log(self, job_id: str, text: str) -> None:
        try:
            folder = self.folder(job_id)
            folder.mkdir(parents=True, exist_ok=True)
            with open(folder / "log.txt", "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')} {text}\n")
        except OSError:
            pass

    def read_log(self, job_id: str, tail: int = 60) -> list[str]:
        try:
            lines = (self.folder(job_id) / "log.txt").read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return lines[-tail:]

    # --- отмена -----------------------------------------------------------------------------------
    def request_cancel(self, job_id: str) -> Job:
        """Отменить: ждущее задание отменяется сразу, идущее после текущего шага (с откатом сделанного)."""
        job = self.load(job_id)
        if job.is_final:
            raise JobError(f"задание уже закончено ({job.status_title()})")
        (self.folder(job_id) / "cancel").write_text("1", encoding="utf-8")
        if job.status == QUEUED:
            job.status, job.finished = CANCELLED, time.time()
            self.save(job)
            self.log(job_id, "Отменено до начала")
        else:
            self.log(job_id, "Просьба отменить: остановлюсь после текущего шага и откачу сделанное")
        return job

    def cancel_requested(self, job_id: str) -> bool:
        return (self.folder(job_id) / "cancel").exists()

    def mark_notified(self, job_id: str) -> None:
        job = self.load(job_id)
        if not job.notified:
            job.notified = True
            self.save(job)

    # --- исполнитель --------------------------------------------------------------------------------
    def _worker_file(self) -> Path:
        return self.root / "worker.json"

    def worker_info(self) -> dict | None:
        """{pid, beat} живого исполнителя или None."""
        try:
            data = json.loads(self._worker_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or not pid_alive(int(data.get("pid") or 0)):
            return None
        if time.time() - float(data.get("beat") or 0) > STALE_SECONDS:
            return None
        return data

    def beat(self, stopping: bool = False) -> None:
        if stopping:
            try:
                self._worker_file().unlink()
            except OSError:
                pass
            return
        _atomic_json(self._worker_file(), {"pid": os.getpid(), "beat": time.time()})

    def running(self) -> Job | None:
        """Идущее задание, если его исполнитель жив (иначе оно считается прерванным)."""
        for job in self.list():
            if job.status == RUNNING and self.worker_info() is not None:
                return job
        return None

    def fail_interrupted(self) -> list[Job]:
        """Задания в состоянии «идёт» без живого исполнителя: ПК перезапускали или процесс убит."""
        out = []
        if self.worker_info() is not None:
            return out
        for job in self.list():
            if job.status == RUNNING:
                job.status, job.finished = FAILED, time.time()
                job.error = "Исполнитель остановился (перезапуск ПК или закрытие процесса). Сделанное можно откатить."
                self.save(job)
                self.log(job.id, job.error)
                out.append(job)
        return out

    def next_queued(self) -> Job | None:
        queued = [j for j in self.list(10_000) if j.status == QUEUED]
        return min(queued, key=lambda j: j.created) if queued else None

    def ensure_worker(self, fake_kompas: bool = False) -> bool:
        """Запустить исполнителя отдельным процессом, если живого нет. True: запущен сейчас."""
        if self.worker_info() is not None:
            return False
        if getattr(sys, "frozen", False):
            command = [sys.executable, "jobs", "worker"]
        else:
            command = [sys.executable, "-m", "mkga", "jobs", "worker"]
        if fake_kompas or os.environ.get("MKGA_JOBS_FAKE") == "1":
            command.append("--fake-kompas")
        flags = 0
        if os.name == "nt":
            flags = 0x00000008 | 0x08000000 | 0x00000200   # DETACHED_PROCESS | CREATE_NO_WINDOW | NEW_PROCESS_GROUP
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags, close_fds=True, start_new_session=(os.name != "nt"))
        return True


# --- выполнение ----------------------------------------------------------------------------------------

# runner(tool, arguments, cancelled) -> StepResult. Процесс-исполнитель передаёт функцию, которая вызывает
# инструмент MCP в COM-потоке; в тестах подставляется простая.
StepRunner = Callable[[str, dict, Callable[[], bool]], StepResult]


def run_job(store: JobStore, job_id: str, runner: StepRunner, undo: Callable[[str], Any]) -> Job:
    """Выполнить задание по шагам. Между шагами смотрит «Отмена»: отменённое откатывается целиком."""
    job = store.load(job_id)
    if job.status != QUEUED:
        return job
    job.status, job.started = RUNNING, time.time()
    store.save(job)
    store.log(job.id, "Начато")
    cancelled = lambda: store.cancel_requested(job.id)      # noqa: E731
    for index in range(job.step, len(job.steps)):
        if cancelled():
            break
        step = job.steps[index]
        store.log(job.id, f"Шаг {index + 1}/{len(job.steps)}: {step['tool']}")
        try:
            result = runner(step["tool"], step["arguments"], cancelled)
        except Exception as e:  # noqa: BLE001 - любая ошибка шага останавливает задание
            result = StepResult(step["tool"], False, f"{type(e).__name__}: {e}")
        job.results.append(asdict(result))
        job.sessions += [s for s in result.sessions if s not in job.sessions]
        job.files += [f for f in result.files if f not in job.files]
        job.step = index + 1
        store.save(job)
        first = (result.summary or "").strip().splitlines()[:1]
        store.log(job.id, ("Готово: " if result.ok else "Ошибка: ") + (first[0] if first else ""))
        if not result.ok:
            if cancelled():                     # шаг оборвался из-за отмены (пакетный шаг сам смотрит «Отмена»)
                job.status = CANCELLED
            else:
                job.status, job.error = FAILED, result.summary
            break
    else:
        job.status = DONE
    if job.status == RUNNING:                   # цикл прерван просьбой об отмене
        job.status = CANCELLED
    if job.status in (CANCELLED, FAILED) and job.sessions:
        rollback_job(store, job, undo)
    job.finished = time.time()
    store.save(job)
    store.log(job.id, f"Конец: {job.status_title()}")
    return job


def rollback_job(store: JobStore, job: Job, undo: Callable[[str], Any]) -> list[str]:
    """Откатить сессии задания, последние первыми. Возвращает сессии, которые откатить не удалось."""
    failed: list[str] = []
    for sid in reversed(job.sessions):
        try:
            report = undo(sid)
            if getattr(report, "ok", True) is False:
                failed.append(sid)
        except Exception as e:  # noqa: BLE001 - сессия могла быть уже откачена вручную
            store.log(job.id, f"Откат {sid}: {e}")
            failed.append(sid)
    job.rolled_back = not failed
    store.log(job.id, "Сделанное откачено" if not failed else f"Не откачено: {', '.join(failed)}")
    store.save(job)
    return failed


def rollback_finished(store: JobStore, job_id: str, undo: Callable[[str], Any]) -> list[str]:
    """Откатить уже закончившееся задание (кнопка «Откатить»)."""
    job = store.load(job_id)
    if not job.is_final:
        raise JobError("задание ещё не закончено: сначала отмените его")
    if job.rolled_back:
        raise JobError("задание уже откачено")
    if not job.sessions:
        raise JobError("в задании нет записанных изменений")
    return rollback_job(store, job, undo)


def serve_worker(store: JobStore, runner: StepRunner, undo: Callable[[str], Any], *, idle_seconds: float = 20.0,
                 poll: float = 0.5, stop: threading.Event | None = None) -> int:
    """Цикл исполнителя: брать ждущие задания по порядку; выйти после `idle_seconds` без дел."""
    stop = stop or threading.Event()
    store.root.mkdir(parents=True, exist_ok=True)
    existing = store.worker_info()
    if existing is not None and existing.get("pid") != os.getpid():
        return 0                               # исполнитель уже есть
    store.fail_interrupted()
    done = 0
    idle_since = time.time()
    last_beat = 0.0
    try:
        while not stop.is_set():
            now = time.time()
            if now - last_beat >= HEARTBEAT_SECONDS:
                store.beat()
                last_beat = now
            job = store.next_queued()
            if job is None:
                if now - idle_since > idle_seconds:
                    break
                stop.wait(poll)
                continue
            run_job(store, job.id, runner, undo)
            done += 1
            idle_since = time.time()
    finally:
        store.beat(stopping=True)
    return done


def busy_message(store: JobStore | None = None) -> str | None:
    """Текст отказа, если идёт фоновое задание (запись в обход него опасна: КОМПАС один)."""
    try:
        job = (store or JobStore()).running()
    except OSError:
        return None
    if job is None:
        return None
    return (f"Идёт фоновое задание «{job.title}» ({job.step}/{len(job.steps)}). Пока оно не закончено, записывать "
            f"нельзя: читайте или поставьте работу в очередь инструментом job_submit.")


def unnotified_final(store: JobStore) -> list[Job]:
    """Закончившиеся задания, о которых окно ещё не сообщало (для уведомления A21)."""
    try:
        return [j for j in store.list(20) if j.is_final and not j.notified]
    except OSError:
        return []


def summary_line(job: Job) -> str:
    """Короткая фраза для уведомления и списка: «Чертежи: готово» или «… ошибка»."""
    return f"«{job.title}»: {job.status_title()}" + (" (откачено)" if job.rolled_back else "")
