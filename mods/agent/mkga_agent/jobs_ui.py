"""Окно «Фоновые задания» (A36): список, журнал, «Отменить», «Откатить», «Показать в папке».

Состояние живёт на диске (`mkga.jobs.JobStore`), поэтому окно можно закрыть и открыть снова: исполнитель его не
ждёт. Отмена и откат идут через `mkga.jobs` и сессии отката; здесь только вид и кнопки.
"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import messagebox, ttk

from mkga import jobs
from mkga.ai.result_card import show_in_folder
from mkga.core.safe_io import BackupStore
from mkga.jobs import JobError, JobStore
from mkga.ui.theme import geometry_over

__all__ = ["JobsDialog", "job_row"]

POLL_MS = 1500


def job_row(job: jobs.Job) -> tuple[str, str, str]:
    """(название, состояние, шаги) для строки списка."""
    state = job.status_title() + (", откачено" if job.rolled_back else "")
    return job.title, state, f"{job.step}/{len(job.steps)}"


class JobsDialog(tk.Toplevel):
    def __init__(self, owner: tk.Misc, theme, store: JobStore | None = None, backups: BackupStore | None = None):
        super().__init__(owner)
        self.store = store or JobStore()
        self.backups = backups
        self.title("Фоновые задания")
        px = getattr(theme, "px", lambda v: v)
        self.geometry(geometry_over(owner, px(760), px(520)))
        self.minsize(px(560), px(380))
        self.transient(owner.winfo_toplevel())
        self._after = None
        self._rows: dict[str, jobs.Job] = {}
        pad = getattr(theme, "pad", 10)

        body = ttk.Frame(self, padding=pad)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        body.rowconfigure(2, weight=1)
        self.tree = ttk.Treeview(body, columns=("state", "steps"), height=7)
        self.tree.heading("#0", text="Задание")
        self.tree.heading("state", text="Состояние")
        self.tree.heading("steps", text="Шаги")
        self.tree.column("#0", width=px(360))
        self.tree.column("state", width=px(150))
        self.tree.column("steps", width=px(70), anchor="center")
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show())
        buttons = ttk.Frame(body)
        buttons.grid(row=1, column=0, sticky="ew", pady=(pad // 2, pad // 2))
        self.cancel_btn = ttk.Button(buttons, text="Отменить", command=self.cancel_selected)
        self.rollback_btn = ttk.Button(buttons, text="Откатить", command=self.rollback_selected)
        self.folder_btn = ttk.Button(buttons, text="Показать в папке", command=self.show_folder)
        self.open_btn = ttk.Button(buttons, text="Открыть в КОМПАС", command=self.open_file)
        for i, b in enumerate((self.cancel_btn, self.rollback_btn, self.folder_btn, self.open_btn)):
            b.grid(row=0, column=i, padx=(0, pad // 2))
        p = theme.palette
        self.log_text = tk.Text(body, height=8, wrap="word", state="disabled", relief="flat", borderwidth=0,
                                highlightthickness=1, highlightbackground=p.border, highlightcolor=p.border,
                                background=p.surface, foreground=p.text, font=theme.font_small, padx=pad // 2,
                                pady=pad // 2)
        self.log_text.grid(row=2, column=0, sticky="nsew")
        self.refresh()
        self._schedule()
        self.bind("<Destroy>", self._on_destroy)

    # --- обновление ---------------------------------------------------------------------------------
    def _schedule(self) -> None:
        self._after = self.after(POLL_MS, self._tick)

    def _tick(self) -> None:
        self._after = None
        self.refresh()
        self._schedule()

    def _on_destroy(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass

    def refresh(self) -> None:
        selected = self.selected_id()
        items = self.store.list(50)
        self._rows = {j.id: j for j in items}
        self.tree.delete(*self.tree.get_children())
        for job in items:
            title, state, steps = job_row(job)
            self.tree.insert("", "end", iid=job.id, text=title, values=(state, steps))
        if selected in self._rows:
            self.tree.selection_set(selected)
        elif items:
            self.tree.selection_set(items[0].id)
        self._show()

    def selected_id(self) -> str | None:
        sel = self.tree.selection()
        return sel[0] if sel else None

    def selected(self) -> jobs.Job | None:
        return self._rows.get(self.selected_id() or "")

    def _show(self) -> None:
        job = self.selected()
        lines = self.store.read_log(job.id, 80) if job else ["Фоновых заданий нет."]
        if job and job.error:
            lines.append(f"Ошибка: {job.error}")
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("end", "\n".join(lines))
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        active = job is not None and not job.is_final
        done = job is not None and job.is_final and bool(job.sessions) and not job.rolled_back
        self.cancel_btn.state(["!disabled"] if active else ["disabled"])
        self.rollback_btn.state(["!disabled"] if done else ["disabled"])
        has_file = job is not None and bool(job.files)
        self.folder_btn.state(["!disabled"] if has_file else ["disabled"])
        self.open_btn.state(["!disabled"] if has_file else ["disabled"])

    # --- действия -------------------------------------------------------------------------------------
    def cancel_selected(self) -> None:
        job = self.selected()
        if job is None:
            return
        if not messagebox.askyesno("Отменить задание", f"Отменить «{job.title}»? Исполнитель остановится после "
                                   "текущего шага и откатит всё, что задание уже записало.", parent=self):
            return
        try:
            self.store.request_cancel(job.id)
        except JobError as e:
            messagebox.showerror("Фоновые задания", str(e), parent=self)
        self.refresh()

    def rollback_selected(self) -> None:
        job = self.selected()
        if job is None:
            return
        if jobs.busy_message(self.store):
            messagebox.showinfo("Фоновые задания", "Идёт другое задание: откатить можно, когда оно закончится.",
                                parent=self)
            return
        if not messagebox.askyesno("Откатить задание", f"Вернуть файлы к состоянию до «{job.title}»?", parent=self):
            return
        backups = self.backups or BackupStore()
        try:
            failed = jobs.rollback_finished(self.store, job.id, backups.undo)
        except JobError as e:
            messagebox.showerror("Фоновые задания", str(e), parent=self)
            return
        if failed:
            messagebox.showwarning("Фоновые задания", "Не удалось откатить: " + ", ".join(failed), parent=self)
        self.refresh()

    def show_folder(self) -> None:
        job = self.selected()
        if job and job.files:
            show_in_folder(job.files[0])

    def open_file(self) -> None:
        job = self.selected()
        if job and job.files and hasattr(os, "startfile"):
            try:
                os.startfile(job.files[0])  # mkga: allow-unsafe-io (открыть файл в программе по умолчанию, не меняя его)
            except OSError as e:
                messagebox.showerror("Фоновые задания", str(e), parent=self)
