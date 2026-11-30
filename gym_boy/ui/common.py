"""界面通用的常量与小工具。"""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from ..analysis import OVERLOAD_STEP
from ..db import format_weight

CATEGORY_COLORS = {
    "胸": "#e4572e", "背": "#2f6fde", "腿": "#29a35a", "肩": "#f0a202",
    "手臂": "#8e44ad", "核心": "#17a2b8", "有氧": "#e83e8c", "其他": "#7f8c8d",
}
RANGES = {"最近30天": 30, "最近90天": 90, "最近半年": 182, "最近一年": 365, "全部": None}
EXPORT_TYPES = [("Excel 工作簿", "*.xlsx"), ("CSV 文件", "*.csv"), ("JSON 文件", "*.json")]
ALL = "全部动作"

# Tk 的列宽、窗口尺寸等以物理像素计，高 DPI 屏幕下需按此系数放大（由 App 初始化时设置）
UI_SCALE = 1.0


def px(value: float) -> int:
    return int(value * UI_SCALE)


def parse_number(text: str, label: str, low: float, high: float) -> float:
    try:
        value = float(text.strip())
    except ValueError:
        raise ValueError(f"请输入有效的{label}") from None
    if not low <= value <= high:
        raise ValueError(f"{label}应在 {low:g} ~ {high:g} 之间")
    return value


def parse_int(text: str, label: str, low: int, high: int) -> int:
    value = parse_number(text, label, low, high)
    if value != int(value):
        raise ValueError(f"{label}必须是整数")
    return int(value)


def nudge_weight(var: tk.StringVar, delta: float = OVERLOAD_STEP) -> None:
    """把重量输入框当前值增减 delta kg；空或非数字按 0 起算。"""
    text = var.get().strip()
    try:
        current = float(text) if text else 0.0
    except ValueError:
        current = 0.0
    var.set(format_weight(current + delta))


def weight_nudge_button(parent, var: tk.StringVar, delta: float = OVERLOAD_STEP) -> ttk.Button:
    """重量输入旁的 +2.5kg 微调按钮。"""
    sign = "+" if delta >= 0 else ""
    return ttk.Button(parent, text=f"{sign}{format_weight(delta)}kg", width=7,
                      command=lambda: nudge_weight(var, delta))


def make_tree(parent, columns, height=10, selectmode="extended") -> ttk.Treeview:
    """创建带纵向滚动条的表格；columns 为 (key, 标题, 宽度, 对齐) 列表。"""
    frame = ttk.Frame(parent)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings",
                        height=height, selectmode=selectmode)
    for key, title, width, anchor in columns:
        tree.heading(key, text=title, anchor=anchor)
        tree.column(key, width=px(width), minwidth=px(40), anchor=anchor, stretch=anchor == "w")
    scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    tree.grid(row=0, column=0, sticky="nsew")
    scroll.grid(row=0, column=1, sticky="ns")
    tree.container = frame
    tree.tag_configure("odd", background="#f5f7fb")
    return tree


def show_toast(master: tk.Misc, title: str, text: str, duration_ms: int = 6000) -> tk.Toplevel:
    """在主窗口顶部居中弹出一个不阻塞操作、会自动消失的提示（点击可立即关闭），同时只保留一个。"""
    root = master.winfo_toplevel()
    previous = getattr(root, "_toast", None)
    if previous is not None and previous.winfo_exists():
        previous.destroy()
    toast = root._toast = tk.Toplevel(root)
    toast.overrideredirect(True)
    toast.attributes("-topmost", True)
    bg = "#fff6dc"
    frame = tk.Frame(toast, bg=bg, padx=px(18), pady=px(10),
                     highlightthickness=2, highlightbackground="#f0a202")
    frame.pack()
    bold = tkfont.nametofont("TkDefaultFont").copy()
    bold.configure(size=12, weight="bold")
    tk.Label(frame, text=title, bg=bg, fg="#b35c00", font=bold).pack(anchor="w")
    tk.Label(frame, text=text, bg=bg, fg="#1f2633", justify="left").pack(anchor="w", pady=(4, 0))
    for widget in (toast, frame, *frame.winfo_children()):
        widget.bind("<Button-1>", lambda e: toast.destroy())
    toast.update_idletasks()
    x = root.winfo_rootx() + (root.winfo_width() - toast.winfo_reqwidth()) // 2
    toast.geometry(f"+{max(0, x)}+{root.winfo_rooty() + px(70)}")
    root.after(duration_ms, lambda: toast.winfo_exists() and toast.destroy())
    return toast
