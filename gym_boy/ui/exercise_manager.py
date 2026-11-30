"""“管理动作”窗口。"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from ..db import CATEGORIES, MAX_BW_RATIO
from .common import make_tree, parse_number, px

if TYPE_CHECKING:
    from .app import App


class ExerciseManager(tk.Toplevel):
    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        self.db = app.db
        self.title("管理动作")
        self.geometry(f"{px(600)}x{px(620)}")
        self.transient(app)
        self.grab_set()

        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.tree = make_tree(body, [("name", "动作名称", 200, "w"), ("category", "部位", 70, "center"),
                                     ("ratio", "体重系数", 80, "center"), ("count", "训练记录", 80, "center")],
                              height=14, selectmode="extended")
        self.tree.container.grid(row=0, column=0, sticky="nsew")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Delete>", lambda e: self.delete_selected())

        form = ttk.Frame(body)
        form.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        self.name_var, self.category_var = tk.StringVar(), tk.StringVar(value="其他")
        self.ratio_var = tk.StringVar(value="0")
        ttk.Label(form, text="名称").pack(side="left")
        ttk.Entry(form, textvariable=self.name_var, width=16).pack(side="left", padx=(6, 10))
        ttk.Label(form, text="部位").pack(side="left")
        ttk.Combobox(form, textvariable=self.category_var, values=CATEGORIES, width=6,
                     state="readonly").pack(side="left", padx=(6, 10))
        ttk.Label(form, text="体重系数").pack(side="left")
        ttk.Spinbox(form, from_=0, to=MAX_BW_RATIO, increment=0.05, textvariable=self.ratio_var,
                    width=5, format="%.2f").pack(side="left", padx=(6, 0))

        ops = ttk.Frame(body)
        ops.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.update_btn = ttk.Button(ops, text="保存修改（含改名）", style="Accent.TButton", command=self.save_changes)
        self.update_btn.pack(side="left")
        ttk.Button(ops, text="新增动作", command=self.add_new).pack(side="left", padx=(6, 0))
        ttk.Button(ops, text="删除选中", command=self.delete_selected).pack(side="left", padx=(6, 0))
        self.selected_label = ttk.Label(ops, foreground="#5a6270")
        self.selected_label.pack(side="left", padx=(12, 0))

        ttk.Label(body, foreground="#5a6270", justify="left", wraplength=px(560), text=(
            "选中单个动作后可修改名称、部位或体重系数，点“保存修改”即可，历史记录和训练计划中的名称会同步更新；"
            "若改成一个已存在的动作名，可选择把两者的记录合并。\n"
            "可多选动作后点“删除选中”批量删除（有训练记录或仍在计划中的动作会跳过并提示）。\n"
            "体重系数：自重动作每次实际移动的体重比例，0 表示普通负重动作。"
            "参考值：引体向上/双杠臂屈伸 0.95，自重深蹲 0.8，俯卧撑 0.65，悬垂举腿 0.35，卷腹 0.3。"
            "修改系数会重新计算该动作所有历史记录的负荷与容量。")).grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.selected: str | None = None
        self.refresh()

    def refresh(self, select: str | None = None) -> None:
        counts = self.db.exercise_record_counts()
        self.tree.delete(*self.tree.get_children())
        for i, (name, category, ratio) in enumerate(self.db.exercise_details()):
            self.tree.insert("", "end", iid=name, tags=("odd",) if i % 2 else (), values=(
                name, category, f"{ratio:g}" if ratio else "—", counts.get(name, 0) or "—"))
        self.selected = None
        if select and self.tree.exists(select):
            self.tree.selection_set(select)
            self.tree.see(select)
            self.on_select()
        else:
            self._update_state()

    def _update_state(self) -> None:
        n = len(self.tree.selection())
        self.update_btn.state(["!disabled"] if self.selected and n == 1 else ["disabled"])
        if n > 1:
            self.selected_label.config(text=f"已选中 {n} 个动作")
        elif self.selected:
            self.selected_label.config(text=f"正在编辑：{self.selected}")
        else:
            self.selected_label.config(text="未选中动作")

    def on_select(self, _event=None) -> None:
        selection = self.tree.selection()
        if len(selection) == 1:
            name, category, ratio, _ = self.tree.item(selection[0], "values")
            self.selected = name
            self.name_var.set(name)
            self.category_var.set(category)
            self.ratio_var.set("0" if ratio == "—" else ratio)
        else:
            self.selected = None
        self._update_state()

    def _read_ratio(self) -> float | None:
        try:
            return parse_number(self.ratio_var.get() or "0", "体重系数", 0, MAX_BW_RATIO)
        except ValueError as e:
            messagebox.showwarning("提示", str(e), parent=self)
            return None

    def add_new(self) -> None:
        name = self.name_var.get().strip()
        if name and self.db.exercise_category(name) is not None:
            messagebox.showinfo("提示", f"“{name}”已存在。如需修改它，请在列表中选中后点“保存修改”。", parent=self)
            return
        ratio = self._read_ratio()
        if ratio is None:
            return
        try:
            self.db.add_exercise(name, self.category_var.get(), ratio)
        except ValueError as e:
            messagebox.showwarning("提示", str(e), parent=self)
            return
        self._after_change(name, f"已新增动作：{name}")

    def save_changes(self) -> None:
        old, new = self.selected, self.name_var.get().strip()
        if not old:
            return
        ratio = self._read_ratio()
        if ratio is None:
            return
        merge = False
        if new != old and self.db.exercise_category(new) is not None:
            count = self.db.exercise_record_counts().get(old, 0)
            message = (f"“{new}”已存在。\n\n是否把“{old}”的 {count} 条训练记录（以及训练计划中的安排）"
                       f"合并到“{new}”，并删除“{old}”？\n合并后保留“{new}”的部位和体重系数。")
            if self.db.exercise_ratio(old) != self.db.exercise_ratio(new):
                message += "\n\n注意：两个动作的体重系数不同，合并后这些记录的有效负荷会按新系数重新计算。"
            if not messagebox.askyesno("合并动作", message, parent=self):
                return
            merge = True
        try:
            self.db.update_exercise(old, new, self.category_var.get(), ratio, merge=merge)
        except ValueError as e:
            messagebox.showwarning("无法保存", str(e), parent=self)
            return
        record_tab = self.app.record_tab
        if record_tab.exercise_var.get().strip() == old:
            record_tab.exercise_var.set(new)
        if merge:
            text = f"已将“{old}”合并到“{new}”"
        elif new != old:
            text = f"已将动作“{old}”改名为“{new}”，历史记录已同步更新"
        else:
            text = f"已保存动作：{new}"
        self._after_change(new, text)

    def _after_change(self, select: str | None, message: str) -> None:
        self.refresh(select=select)
        self.app.on_exercises_changed()
        self.app.on_data_changed(message)

    def delete_selected(self) -> None:
        names = list(self.tree.selection())
        if not names:
            messagebox.showinfo("提示", "请先选中要删除的动作。", parent=self)
            return
        if len(names) == 1:
            prompt = f"确定删除动作“{names[0]}”吗？"
        else:
            prompt = f"确定删除选中的 {len(names)} 个动作吗？"
        if not messagebox.askyesno("确认删除", prompt, parent=self):
            return
        deleted, blocked = [], []
        for name in names:
            try:
                self.db.delete_exercise(name)
                deleted.append(name)
            except ValueError as e:
                blocked.append(str(e))
        if deleted:
            current = self.app.record_tab.exercise_var.get().strip()
            if current in deleted:
                self.app.record_tab.exercise_var.set("")
            self.name_var.set("")
            message = f"已删除 {len(deleted)} 个动作"
            if blocked:
                message += f"（另有 {len(blocked)} 个未能删除）"
            self._after_change(None, message)
        if blocked:
            messagebox.showwarning(
                "部分无法删除" if deleted else "无法删除",
                "\n".join(blocked[:8]) + ("\n…" if len(blocked) > 8 else ""),
                parent=self)
        elif not deleted:
            self.refresh()
