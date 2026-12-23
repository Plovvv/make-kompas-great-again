"""`mkga jobs ...`: исполнитель фоновых заданий и управление ими из командной строки (A36)."""

from __future__ import annotations

import sys

from . import jobs
from .jobs import JobError, JobStore


def register(sub) -> None:
    p = sub.add_parser("jobs", help="фоновые задания ИИ-агента (A36)")
    actions = p.add_subparsers(dest="jobs_cmd", required=True)
    w = actions.add_parser("worker", help="исполнитель: берёт ждущие задания по порядку (запускается сам)")
    w.add_argument("--fake-kompas", action="store_true", help="фейковый КОМПАС (проверка без КОМПАСа)")
    w.add_argument("--idle", type=float, default=20.0, help="сколько секунд ждать новых заданий до выхода")
    actions.add_parser("list", help="список заданий")
    for name, text in (("cancel", "отменить задание и откатить сделанное"), ("rollback", "откатить законченное"),
                       ("show", "состояние и журнал")):
        a = actions.add_parser(name, help=text)
        a.add_argument("id")
    p.set_defaults(func=run)


def run(args) -> int:
    store = JobStore()
    try:
        if args.jobs_cmd == "worker":
            return _worker(store, args)
        if args.jobs_cmd == "list":
            for job in store.list():
                print(f"{job.id}  {job.status_title():8} {job.step}/{len(job.steps)}  {job.title}")
            return 0
        if args.jobs_cmd == "cancel":
            store.request_cancel(args.id)
            print("Отмена принята.")
        elif args.jobs_cmd == "rollback":
            from .core.safe_io import BackupStore
            bs = BackupStore()
            failed = jobs.rollback_finished(store, args.id, bs.undo)
            print("Откачено." if not failed else f"Не откачено: {', '.join(failed)}")
            return 1 if failed else 0
        elif args.jobs_cmd == "show":
            job = store.load(args.id)
            print(f"{job.id} [{job.status_title()}] {job.title} {job.step}/{len(job.steps)}")
            print("\n".join(store.read_log(args.id)))
        return 0
    except JobError as e:
        print(f"Ошибка: {e}", file=sys.stderr)
        return 1


def _worker(store: JobStore, args) -> int:
    from .mcp.job_tools import make_step_runner
    from .mcp.server import make_env
    from .mcp.tools import all_tools
    from .mcp.worker import ComWorker
    env = make_env(bool(getattr(args, "fake_kompas", False)))
    env.confirm = None
    worker = ComWorker()
    try:
        runner = make_step_runner(env, all_tools(), worker)
        jobs.serve_worker(store, runner, env.backups().undo, idle_seconds=float(args.idle))
    finally:
        worker.shutdown()
    return 0
