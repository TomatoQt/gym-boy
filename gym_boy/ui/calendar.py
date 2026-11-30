"""日期输入框与月历弹窗。"""
from __future__ import annotations

import sys
import tkinter as tk
import tkinter.font as tkfont
from datetime import date, timedelta
from tkinter import ttk
from typing import Callable

from ..db import WEEKDAYS
from .common import px

# 日历标记：(起始日, 结束日) -> {ISO 日期: (类别, 提示文字)}，类别为 trained / planned / rest
CalendarMarks = Callable[[date, date], dict[str, tuple[str, str]]]


class CalendarPopup(tk.Toplevel):
    """月历选择窗口：选中日期蓝底，今天红框加粗，已训练/计划训练日以底色区分，休息日为灰字。"""

    COLORS = {"trained": "#c6ecd2", "planned": "#dde8ff"}
    SELECTED, TODAY, HOVER = "#2f6fde", "#e4572e", "#7fa6ee"

    def __init__(self, entry: "DateEntry", selected: date | None):
        super().__init__(entry)
        self.withdraw()
        self.entry = entry
        self.selected = selected
        base = selected or date.today()
        self.year, self.month = base.year, base.month
        self.days: list[date] = []
        self.marks: dict[str, tuple[str, str]] = {}
        self.title("选择日期")
        self.resizable(False, False)
        self.transient(entry.winfo_toplevel())
        if sys.platform == "win32":
            self.attributes("-toolwindow", True)
        self.configure(bg="white")
        self.font = tkfont.nametofont("TkDefaultFont").copy()
        self.bold = self.font.copy()
        self.bold.configure(weight="bold")

        head = tk.Frame(self, bg="white")
        head.pack(fill="x", padx=8, pady=(8, 4))
        for text, delta, side in (("«", -12, "left"), ("‹", -1, "left"), ("»", 12, "right"), ("›", 1, "right")):
            ttk.Button(head, text=text, width=3, command=lambda d=delta: self.shift(d)).pack(side=side)
        self.title_label = tk.Label(head, bg="white", font=self.bold)
        self.title_label.pack(side="left", expand=True)

        grid = tk.Frame(self, bg="white")
        grid.pack(padx=8)
        for i, name in enumerate("一二三四五六日"):
            tk.Label(grid, text=name, bg="white", font=self.font, width=4,
                     fg=self.TODAY if i >= 5 else "#5a6270").grid(row=0, column=i, pady=(0, 2))
        self.cells: list[tk.Label] = []
        for i in range(42):
            cell = tk.Label(grid, width=4, pady=3, font=self.font, cursor="hand2",
                            highlightthickness=2, highlightbackground="white")
            cell.grid(row=1 + i // 7, column=i % 7, padx=1, pady=1)
            cell.bind("<Button-1>", lambda e, i=i: self.pick(self.days[i]))
            cell.bind("<Enter>", lambda e, i=i: self.hover(i, True))
            cell.bind("<Leave>", lambda e, i=i: self.hover(i, False))
            self.cells.append(cell)

        self.tip = tk.Label(self, bg="white", fg="#5a6270", font=self.font, anchor="nw",
                            justify="left", width=1, height=2)
        self.tip.pack(fill="x", padx=10, pady=(6, 0))

        legend = tk.Frame(self, bg="white")
        legend.pack(fill="x", padx=10, pady=(2, 0))
        for color, text in ((self.COLORS["trained"], "已训练"), (self.COLORS["planned"], "计划训练")):
            tk.Label(legend, bg=color, width=2).pack(side="left")
            tk.Label(legend, text=text, bg="white", fg="#5a6270", font=self.font).pack(side="left", padx=(3, 10))
        tk.Label(legend, text="灰字：休息日", bg="white", fg="#9aa3b2", font=self.font).pack(side="left")

        bottom = tk.Frame(self, bg="white")
        bottom.pack(fill="x", padx=8, pady=8)
        ttk.Button(bottom, text="今天", command=lambda: self.pick(date.today())).pack(side="left")
        if entry.allow_empty:
            ttk.Button(bottom, text="清空", command=lambda: self.pick(None)).pack(side="left", padx=(6, 0))
        ttk.Button(bottom, text="取消", command=self.destroy).pack(side="right")

        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<MouseWheel>", lambda e: self.shift(-1 if e.delta > 0 else 1))
        self.render()
        self.update_idletasks()
        self.tip.config(wraplength=grid.winfo_reqwidth())
        self._place()
        self.deiconify()
        self.grab_set()
        self.focus_set()

    def _place(self) -> None:
        """显示在日期框下方，放不下时改为上方。"""
        x, y = self.entry.winfo_rootx(), self.entry.winfo_rooty() + self.entry.winfo_height() + 2
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        x = max(0, min(x, self.winfo_screenwidth() - width - 10))
        if y + height + px(40) > self.winfo_screenheight():
            y = max(0, self.entry.winfo_rooty() - height - px(32))
        self.geometry(f"+{x}+{y}")

    def shift(self, months: int) -> None:
        year, month = divmod(self.year * 12 + self.month - 1 + months, 12)
        self.year, self.month = year, month + 1
        self.render()

    def render(self) -> None:
        self.title_label.config(text=f"{self.year} 年 {self.month} 月")
        first = date(self.year, self.month, 1)
        start = first - timedelta(days=first.weekday())
        self.days = [start + timedelta(days=i) for i in range(42)]
        self.marks = self.entry.marks(start, self.days[-1]) if self.entry.marks else {}
        today = date.today()
        for i, (cell, day) in enumerate(zip(self.cells, self.days)):
            kind = self.marks.get(day.isoformat(), ("", ""))[0]
            bg = self.COLORS.get(kind, "white")
            if day.month != self.month:
                fg = "#c0c6d0"
            elif kind == "rest":
                fg = "#9aa3b2"
            else:
                fg = "#1f2633"
            if day == self.selected:
                bg, fg = self.SELECTED, "white"
            cell.config(text=day.day, bg=bg, fg=fg, font=self.bold if day == today else self.font)
            self.hover(i, False)

    def hover(self, index: int, inside: bool) -> None:
        day, cell = self.days[index], self.cells[index]
        if inside:
            cell.config(highlightbackground=self.HOVER)
            tip = self.marks.get(day.isoformat(), ("", ""))[1]
            self.tip.config(text=f"{day.isoformat()} {WEEKDAYS[day.weekday()]}" + (f" · {tip}" if tip else ""))
        else:
            cell.config(highlightbackground=self.TODAY if day == date.today() else cell.cget("bg"))
            self.tip.config(text="鼠标移到日期上可查看当天的训练或计划；滚轮切换月份")

    def pick(self, day: date | None) -> None:
        self.entry.var.set(day.isoformat() if day else "")
        self.destroy()
        self.entry._changed()


class DateEntry(ttk.Frame):
    """日期输入框，可直接输入，也可点“日历”按钮（或双击输入框）弹出月历选择，带前一天/后一天/今天按钮。"""

    def __init__(self, master, initial: str = "", allow_empty=False, command=None,
                 marks: CalendarMarks | None = None):
        super().__init__(master)
        self.allow_empty = allow_empty
        self.command = command
        self.marks = marks
        self.var = tk.StringVar(value=initial)
        entry = ttk.Entry(self, textvariable=self.var, width=12)
        entry.pack(side="left")
        entry.bind("<Double-1>", lambda e: self.open_calendar())
        ttk.Button(self, text="日历", width=4, command=self.open_calendar).pack(side="left", padx=(4, 0))
        ttk.Button(self, text="◀", width=2, command=lambda: self.shift(-1)).pack(side="left", padx=(4, 0))
        ttk.Button(self, text="▶", width=2, command=lambda: self.shift(1)).pack(side="left")
        ttk.Button(self, text="今天", width=5, command=self.today).pack(side="left", padx=(4, 0))
        entry.bind("<Return>", lambda e: self._changed())
        entry.bind("<FocusOut>", lambda e: self._changed())

    def get(self) -> str | None:
        text = self.var.get().strip()
        if not text:
            if self.allow_empty:
                return None
            raise ValueError("请填写日期")
        try:
            return date.fromisoformat(text).isoformat()
        except ValueError:
            raise ValueError(f"日期“{text}”格式不正确，应为 YYYY-MM-DD") from None

    def set(self, value: str | None) -> None:
        self.var.set(value or "")

    def open_calendar(self) -> CalendarPopup:
        try:
            current = date.fromisoformat(self.var.get().strip())
        except ValueError:
            current = None
        return CalendarPopup(self, current)

    def shift(self, days: int) -> None:
        try:
            current = date.fromisoformat(self.var.get().strip())
        except ValueError:
            current = date.today()
        self.var.set((current + timedelta(days=days)).isoformat())
        self._changed()

    def today(self) -> None:
        self.var.set(date.today().isoformat())
        self._changed()

    def _changed(self) -> None:
        if self.command:
            self.command()
