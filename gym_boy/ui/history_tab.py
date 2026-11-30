"""“历史记录”页。"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from ..db import Record, format_weight
from .calendar import DateEntry
from .common import ALL, make_tree

if TYPE_CHECKING:
    from .app import App


class HistoryTab(ttk.Frame):
    COLUMNS = [
        ("date", "日期", 100, "center"), ("exercise", "动作", 120, "w"),
        ("category", "部位", 60, "center"), ("sets", "组数", 55, "center"),
        ("reps", "总次数", 65, "center"), ("max", "最大重量", 80, "center"),
        ("volume", "训练容量", 85, "center"), ("rm", "估算1RM", 80, "center"),
        ("detail", "详情", 300, "w"), ("note", "备注", 160, "w"),
    ]

    def __init__(self, master, app: "App"):
        super().__init__(master, padding=10)
        self.app = app
        self.db = app.db
        self.records: list[Record] = []
        self._build()
        self.refresh_exercises()
        self.refresh()

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(bar, text="动作").pack(side="left")
        self.exercise_var = tk.StringVar(value=ALL)
        self.exercise_cb = ttk.Combobox(bar, textvariable=self.exercise_var, state="readonly", width=16)
        self.exercise_cb.pack(side="left", padx=(6, 16))
        self.exercise_cb.bind("<<ComboboxSelected>>", lambda e: self.refresh(True))
        ttk.Label(bar, text="从").pack(side="left")
        self.start_entry = DateEntry(bar, allow_empty=True, marks=self.app.calendar_marks)
        self.start_entry.pack(side="left", padx=(6, 12))
        ttk.Label(bar, text="至").pack(side="left")
        self.end_entry = DateEntry(bar, allow_empty=True, marks=self.app.calendar_marks)
        self.end_entry.pack(side="left", padx=(6, 12))
        ttk.Button(bar, text="查询", style="Accent.TButton", command=lambda: self.refresh(True)).pack(side="left")
        ttk.Button(bar, text="重置", command=self.reset_filters).pack(side="left", padx=6)

        self.tree = make_tree(self, self.COLUMNS, height=18)
        self.tree.container.grid(row=1, column=0, sticky="nsew")
        self.tree.bind("<Double-1>", lambda e: self.edit_selected())
        self.tree.bind("<Delete>", lambda e: self.delete_selected())

        bottom = ttk.Frame(self)
        bottom.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.summary = ttk.Label(bottom, foreground="#5a6270")
        self.summary.pack(side="left")
        ttk.Button(bottom, text="导出筛选结果…", command=self.export_filtered).pack(side="right")
        ttk.Button(bottom, text="删除选中", command=self.delete_selected).pack(side="right", padx=6)
        ttk.Button(bottom, text="编辑选中", command=self.edit_selected).pack(side="right")

    def refresh_exercises(self) -> None:
        names = [name for name, _ in self.db.list_exercises()]
        self.exercise_cb["values"] = [ALL] + names
        if self.exercise_var.get() not in names:
            self.exercise_var.set(ALL)

    def reset_filters(self) -> None:
        self.exercise_var.set(ALL)
        self.start_entry.set("")
        self.end_entry.set("")
        self.refresh()

    def refresh(self, show_errors: bool = False) -> None:
        try:
            start, end = self.start_entry.get(), self.end_entry.get()
        except ValueError as e:
            if show_errors:
                messagebox.showwarning("筛选条件有误", str(e), parent=self)
            return
        exercise = self.exercise_var.get()
        self.records = self.db.get_records(
            exercise=None if exercise == ALL else exercise, start=start, end=end)
        tree = self.tree
        tree.delete(*tree.get_children())
        for i, r in enumerate(self.records):
            tree.insert("", "end", iid=str(r.id), tags=("odd",) if i % 2 else (), values=(
                r.train_date, r.exercise, r.category, r.set_count, r.total_reps,
                format_weight(r.max_weight), f"{r.volume:,.0f}", f"{r.best_1rm:.1f}",
                r.summary(), r.note))
        days = len({r.train_date for r in self.records})
        volume = sum(r.volume for r in self.records)
        sets = sum(r.set_count for r in self.records)
        self.summary.config(text=f"共 {len(self.records)} 条记录 · {days} 个训练日 · "
                                 f"{sets} 组 · 总容量 {volume:,.0f} kg　（双击可编辑）")

    def edit_selected(self) -> None:
        selection = self.tree.selection()
        if selection:
            record = self.db.get_record(int(selection[0]))
            if record:
                self.app.record_tab.load_record(record)

    def delete_selected(self) -> None:
        self.app.delete_records([int(i) for i in self.tree.selection()], parent=self)

    def export_filtered(self) -> None:
        self.app.export_records(self.records, "导出筛选结果")
