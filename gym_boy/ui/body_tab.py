"""“身体数据”页。"""
from __future__ import annotations

import tkinter as tk
from datetime import date
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from .. import analysis
from ..db import format_weight
from .calendar import DateEntry
from .common import make_tree, parse_number, px

if TYPE_CHECKING:
    from .app import App


class BodyTab(ttk.Frame):
    def __init__(self, master, app: "App"):
        super().__init__(master, padding=10)
        self.app = app
        self.db = app.db
        self._build()
        self.refresh()

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        profile = ttk.LabelFrame(self, text="个人信息", padding=12)
        profile.grid(row=0, column=0, sticky="ew")
        ttk.Label(profile, text="身高 (cm)").pack(side="left")
        self.height_var = tk.StringVar()
        height_entry = ttk.Entry(profile, textvariable=self.height_var, width=8)
        height_entry.pack(side="left", padx=(6, 10))
        height_entry.bind("<Return>", lambda e: self.save_height())
        ttk.Button(profile, text="保存身高", command=self.save_height).pack(side="left")
        self.status_label = ttk.Label(profile, style="Status.TLabel")
        self.status_label.pack(side="left", padx=(30, 0))

        entry = ttk.LabelFrame(self, text="记录体重", padding=12)
        entry.grid(row=1, column=0, sticky="ew", pady=10)
        ttk.Label(entry, text="日期").pack(side="left")
        self.date_entry = DateEntry(entry, date.today().isoformat(), marks=self.app.calendar_marks)
        self.date_entry.pack(side="left", padx=(6, 16))
        ttk.Label(entry, text="体重 (kg)").pack(side="left")
        self.weight_var = tk.StringVar()
        weight_entry = ttk.Entry(entry, textvariable=self.weight_var, width=8)
        weight_entry.pack(side="left", padx=(6, 16))
        weight_entry.bind("<Return>", lambda e: self.save_weight())
        ttk.Button(entry, text="保存（同一天会覆盖）", style="Accent.TButton",
                   command=self.save_weight).pack(side="left")
        ttk.Button(entry, text="删除选中", command=self.delete_selected).pack(side="left", padx=6)

        self.tree = make_tree(self, [
            ("date", "日期", 120, "center"), ("weight", "体重 (kg)", 100, "center"),
            ("change", "较上次 (kg)", 100, "center"), ("bmi", "BMI", 80, "center"),
            ("level", "BMI 分类", 100, "center"),
        ], height=14)
        self.tree.container.grid(row=2, column=0, sticky="nsew")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Delete>", lambda e: self.delete_selected())

        ttk.Label(self, foreground="#5a6270", justify="left", wraplength=px(1150), text=(
            "BMI = 体重(kg) ÷ 身高(m)²，分类采用中国成人标准：<18.5 偏瘦，18.5~24 正常，24~28 超重，≥28 肥胖。"
            "肌肉量较大的人 BMI 往往偏高，仅供参考。\n"
            "自重动作的有效负荷 = 体重 × 体重系数 + 附加重量，体重取训练当天或之前最近一次的记录；"
            "早于第一次称重的训练按第一次的体重计算。")).grid(row=3, column=0, sticky="w", pady=(8, 0))

    def refresh(self) -> None:
        height = self.db.get_height()
        self.height_var.set(format_weight(height) if height else "")
        history = self.db.list_body_weights()
        rows, previous = [], None
        for day, weight in history:
            rows.append((day, weight, None if previous is None else weight - previous))
            previous = weight
        tree = self.tree
        tree.delete(*tree.get_children())
        for i, (day, weight, change) in enumerate(reversed(rows)):
            value = analysis.bmi(weight, height) if height else None
            tree.insert("", "end", iid=day, tags=("odd",) if i % 2 else (), values=(
                day, format_weight(weight), "" if change is None else f"{change:+.1f}",
                f"{value:.1f}" if value else "—", analysis.bmi_category(value) if value else "—"))

        if not history:
            text = "尚未记录体重"
        else:
            day, weight = history[-1]
            text = f"当前体重 {format_weight(weight)} kg（{day}）"
            if height:
                value = analysis.bmi(weight, height)
                text += f"　·　BMI {value:.1f}（{analysis.bmi_category(value)}）"
            else:
                text += "　·　填写身高后可计算 BMI"
        self.status_label.config(text=text)

    def on_select(self, _event=None) -> None:
        selection = self.tree.selection()
        if len(selection) == 1:
            day, weight = self.tree.item(selection[0], "values")[:2]
            self.date_entry.set(day)
            self.weight_var.set(weight)

    def save_height(self) -> None:
        try:
            self.db.set_height(parse_number(self.height_var.get(), "身高", 100, 250))
        except ValueError as e:
            messagebox.showwarning("输入有误", str(e), parent=self)
            return
        self.app.on_data_changed("已保存身高")

    def save_weight(self) -> None:
        try:
            day = self.date_entry.get()
            self.db.set_body_weight(day, parse_number(self.weight_var.get(), "体重", 20, 400))
        except ValueError as e:
            messagebox.showwarning("输入有误", str(e), parent=self)
            return
        self.weight_var.set("")
        self.app.on_data_changed(f"已记录体重：{day}")

    def delete_selected(self) -> None:
        days = list(self.tree.selection())
        if not days:
            messagebox.showinfo("提示", "请先选中要删除的体重记录。", parent=self)
            return
        if not messagebox.askyesno("确认删除", f"确定删除选中的 {len(days)} 条体重记录吗？", parent=self):
            return
        for day in days:
            self.db.delete_body_weight(day)
        self.app.on_data_changed(f"已删除 {len(days)} 条体重记录")
