"""“训练计划”页。"""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from datetime import date, timedelta
from tkinter import messagebox, simpledialog, ttk
from typing import TYPE_CHECKING

from .. import analysis
from ..db import CATEGORIES, WEEKDAYS, PlanItem, describe_weight, format_weight
from .common import make_tree, parse_int, parse_number, px, weight_nudge_button

if TYPE_CHECKING:
    from .app import App


class PlanTab(ttk.Frame):
    MAIN_CATEGORIES = ["胸", "背", "腿", "肩", "手臂", "核心"]

    def __init__(self, master, app: "App"):
        super().__init__(master, padding=10)
        self.app = app
        self.db = app.db
        self.plan_ids: list[int] = []
        self.week: dict[int, list[PlanItem]] = {d: [] for d in range(7)}
        self.weekday = date.today().weekday()
        self._build()
        self.refresh_exercises()
        self.refresh()

    @property
    def plan_id(self) -> int | None:
        index = self.plan_cb.current()
        return self.plan_ids[index] if 0 <= index < len(self.plan_ids) else None

    @property
    def items(self) -> list[PlanItem]:
        return self.week[self.weekday]

    def _build(self) -> None:
        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)

        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ttk.Label(bar, text="计划").pack(side="left")
        self.plan_var = tk.StringVar()
        self.plan_cb = ttk.Combobox(bar, textvariable=self.plan_var, state="readonly", width=18)
        self.plan_cb.pack(side="left", padx=(6, 10))
        self.plan_cb.bind("<<ComboboxSelected>>", lambda e: self.load_plan())
        for text, command in (("新建…", self.new_plan), ("复制…", self.copy_plan),
                              ("重命名…", self.rename_plan), ("删除", self.delete_plan)):
            ttk.Button(bar, text=text, command=command).pack(side="left", padx=(0, 6))
        self.activate_btn = ttk.Button(bar, text="设为当前计划", style="Accent.TButton", command=self.activate)
        self.activate_btn.pack(side="left", padx=(10, 0))
        self.active_label = ttk.Label(bar, style="Status.TLabel")
        self.active_label.pack(side="left", padx=(16, 0))

        week = ttk.LabelFrame(self, text="一周安排", padding=10)
        week.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        week.columnconfigure(0, weight=1)
        week.rowconfigure(0, weight=1)
        self.week_tree = make_tree(week, [
            ("day", "星期", 70, "center"), ("parts", "训练部位", 150, "w"), ("count", "动作 / 组数", 90, "center"),
        ], height=7, selectmode="browse")
        self.week_tree.tag_configure("rest", foreground="#8a93a3")
        default = tkfont.nametofont("TkDefaultFont")
        self.week_tree.tag_configure("today", font=(default.actual("family"), 10, "bold"))
        self.week_tree.container.grid(row=0, column=0, sticky="nsew")
        self.week_tree.bind("<<TreeviewSelect>>", self.on_day_selected)
        self.week_summary = ttk.Label(week, foreground="#5a6270", wraplength=px(330), justify="left")
        self.week_summary.grid(row=1, column=0, sticky="w", pady=(8, 0))

        day = self.day_frame = ttk.LabelFrame(self, padding=10)
        day.grid(row=1, column=1, sticky="nsew")
        day.columnconfigure(0, weight=1)
        day.rowconfigure(0, weight=1)
        self.items_tree = make_tree(day, [
            ("no", "顺序", 50, "center"), ("exercise", "动作", 150, "w"), ("category", "部位", 60, "center"),
            ("sets", "组数", 60, "center"), ("reps", "次数", 60, "center"), ("weight", "目标重量", 110, "center"),
        ], height=12)
        self.items_tree.container.grid(row=0, column=0, sticky="nsew")
        self.items_tree.bind("<<TreeviewSelect>>", self.on_item_selected)
        self.items_tree.bind("<Delete>", lambda e: self.delete_items())

        form = ttk.Frame(day)
        form.grid(row=1, column=0, sticky="w", pady=(10, 0))
        self.exercise_var, self.sets_var = tk.StringVar(), tk.StringVar(value="3")
        self.reps_var, self.weight_var = tk.StringVar(), tk.StringVar()
        ttk.Label(form, text="动作").pack(side="left")
        self.exercise_cb = ttk.Combobox(form, textvariable=self.exercise_var, width=16)
        self.exercise_cb.pack(side="left", padx=(6, 14))
        self.exercise_cb.bind("<<ComboboxSelected>>", lambda e: self.update_weight_label())
        self.exercise_cb.bind("<FocusOut>", lambda e: self.update_weight_label())
        ttk.Label(form, text="组数").pack(side="left")
        ttk.Spinbox(form, from_=1, to=20, textvariable=self.sets_var, width=4).pack(side="left", padx=(6, 14))
        ttk.Label(form, text="次数").pack(side="left")
        reps_entry = ttk.Entry(form, textvariable=self.reps_var, width=6)
        reps_entry.pack(side="left", padx=(6, 14))
        self.weight_label = ttk.Label(form, text="目标重量 (kg)")
        self.weight_label.pack(side="left")
        weight_entry = ttk.Entry(form, textvariable=self.weight_var, width=8)
        weight_entry.pack(side="left", padx=(6, 4))
        weight_nudge_button(form, self.weight_var).pack(side="left", padx=(0, 6))
        ttk.Label(form, text="可留空", foreground="#8a93a3").pack(side="left")
        for widget in (reps_entry, weight_entry):
            widget.bind("<Return>", lambda e: self.add_item())

        ops = ttk.Frame(day)
        ops.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        ttk.Button(ops, text="添加动作（回车）", style="Accent.TButton", command=self.add_item).pack(side="left")
        ttk.Button(ops, text="用输入值更新选中", command=self.update_items).pack(side="left", padx=(6, 0))
        ttk.Button(ops, text="删除选中", command=self.delete_items).pack(side="left", padx=(6, 0))
        ttk.Button(ops, text="上移", width=5, command=lambda: self.move_item(-1)).pack(side="left", padx=(6, 0))
        ttk.Button(ops, text="下移", width=5, command=lambda: self.move_item(1)).pack(side="left", padx=(6, 0))

        ops2 = ttk.Frame(day)
        ops2.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        ttk.Button(ops2, text="设为休息日（清空当天）", command=self.clear_day).pack(side="left")
        ttk.Label(ops2, text="把当天安排复制到").pack(side="left", padx=(20, 6))
        self.copy_target = tk.StringVar(value=WEEKDAYS[0])
        ttk.Combobox(ops2, textvariable=self.copy_target, values=WEEKDAYS, state="readonly",
                     width=5).pack(side="left")
        ttk.Button(ops2, text="复制", command=self.copy_day).pack(side="left", padx=(6, 0))

        ttk.Label(self, foreground="#5a6270", justify="left", wraplength=px(1150), text=(
            "以一周为单位安排每天练哪些动作，没有安排动作的日子即为休息日；一天可以安排多个部位的动作。"
            "目标重量可留空，自重动作填写附加重量。\n"
            "“设为当前计划”后，“记录训练”页会列出所选日期的计划动作，点击即可填入目标组数据；"
            "日期框的日历中也会标出计划训练日和休息日。")).grid(row=2, column=0, columnspan=2, sticky="w",
                                                     pady=(8, 0))

    # ---------- 刷新 ----------
    def refresh_exercises(self) -> None:
        self.exercise_cb["values"] = [name for name, _ in self.db.list_exercises()]

    def refresh(self, select_id: int | None = None) -> None:
        previous = select_id if select_id is not None else self.plan_id
        plans = self.db.list_plans()
        self.plan_ids = [plan_id for plan_id, _ in plans]
        self.plan_cb["values"] = [name for _, name in plans]
        active = self.db.active_plan_id()
        for candidate in (previous, active, self.plan_ids[0] if self.plan_ids else None):
            if candidate in self.plan_ids:
                self.plan_cb.current(self.plan_ids.index(candidate))
                break
        else:
            self.plan_var.set("")
        self.load_plan()

    def load_plan(self) -> None:
        plan_id, active = self.plan_id, self.db.active_plan_id()
        self.active_label.config(
            text=f"当前计划：{self.db.plan_name(active)}" if active else "尚未设置当前计划")
        self.activate_btn.state(["disabled"] if plan_id is None or plan_id == active else ["!disabled"])
        self.week = self.db.get_plan_week(plan_id) if plan_id else {d: [] for d in range(7)}
        self.render_week()

    def render_week(self, select: list[int] | None = None) -> None:
        tree, today = self.week_tree, date.today().weekday()
        tree.delete(*tree.get_children())
        for d in range(7):
            items = self.week[d]
            if items:
                parts = "、".join(dict.fromkeys(i.category for i in items))
                count = f"{len(items)} / {sum(i.sets for i in items)}"
            else:
                parts, count = "休息", "—"
            tags = [t for t, on in (("rest", not items), ("today", d == today)) if on]
            tree.insert("", "end", iid=str(d), values=(WEEKDAYS[d], parts, count), tags=tags)
        self.refresh_summary()
        tree.selection_set(str(self.weekday))
        self.render_items(select)

    def refresh_summary(self) -> None:
        if self.plan_id is None:
            self.week_summary.config(text="还没有训练计划，点击上方“新建…”创建一个。")
            return
        days = [d for d in range(7) if self.week[d]]
        items = [i for d in days for i in self.week[d]]
        covered = {i.category for i in items}
        missing = [c for c in self.MAIN_CATEGORIES if c not in covered]
        text = (f"每周训练 {len(days)} 天、休息 {7 - len(days)} 天，"
                f"共 {len(items)} 个动作、{sum(i.sets for i in items)} 组")
        if items:
            text += f"\n覆盖部位：{'、'.join(sorted(covered, key=CATEGORIES.index))}"
            if missing:
                text += f"\n未安排：{'、'.join(missing)}"
        if items and self.plan_id == self.db.active_plan_id():
            result = analysis.active_plan_adherence(self.db, date.today() - timedelta(days=27))
            total = analysis.adherence_totals(result[1]) if result else None
            if total and total["planned_items"]:
                text += (f"\n最近 4 周完成：训练日 {total['done_days']}/{total['planned_days']} 天，"
                         f"动作 {total['done_items']}/{total['planned_items']}"
                         f"（{total['done_items'] / total['planned_items']:.0%}）")
        self.week_summary.config(text=text)

    def on_day_selected(self, _event=None) -> None:
        selection = self.week_tree.selection()
        if selection and int(selection[0]) != self.weekday:
            self.weekday = int(selection[0])
            self.render_items()

    def render_items(self, select: list[int] | None = None) -> None:
        items = self.items
        self.day_frame.config(text=f"{WEEKDAYS[self.weekday]}的安排" + ("（休息日）" if not items else ""))
        tree = self.items_tree
        tree.delete(*tree.get_children())
        for i, item in enumerate(items):
            weight = "—" if item.weight is None else describe_weight(item.weight, item.bw_ratio > 0)
            tree.insert("", "end", iid=str(i), tags=("odd",) if i % 2 else (), values=(
                i + 1, item.exercise, item.category, item.sets, item.reps, weight))
        if select:
            tree.selection_set([str(i) for i in select if i < len(items)])

    def update_weight_label(self) -> None:
        bodyweight = self.db.exercise_ratio(self.exercise_var.get()) > 0
        self.weight_label.config(text="附加重量 (kg)" if bodyweight else "目标重量 (kg)")

    def on_item_selected(self, _event=None) -> None:
        indices = self.selected_indices()
        if len(indices) == 1:
            item = self.items[indices[0]]
            self.exercise_var.set(item.exercise)
            self.sets_var.set(str(item.sets))
            self.reps_var.set(str(item.reps))
            self.weight_var.set("" if item.weight is None else format_weight(item.weight))
            self.update_weight_label()

    def selected_indices(self) -> list[int]:
        return sorted(int(iid) for iid in self.items_tree.selection())

    # ---------- 编辑当天安排 ----------
    def _require_plan(self) -> int | None:
        if self.plan_id is None:
            messagebox.showinfo("提示", "请先点击“新建…”创建一个训练计划。", parent=self)
        return self.plan_id

    def _read_item(self) -> PlanItem | None:
        name = self.exercise_var.get().strip()
        try:
            if not name:
                raise ValueError("请选择动作")
            if self.db.exercise_category(name) is None:
                raise ValueError(f"动作“{name}”不存在，请先通过“工具 → 管理动作…”添加")
            bodyweight = self.db.exercise_ratio(name) > 0
            sets = parse_int(self.sets_var.get(), "组数", 1, 50)
            reps = parse_int(self.reps_var.get(), "次数", 1, 1000)
            text = self.weight_var.get().strip()
            weight = None if not text else parse_number(
                text, "附加重量" if bodyweight else "目标重量", -300 if bodyweight else 0, 1000)
        except ValueError as e:
            messagebox.showwarning("输入有误", str(e), parent=self)
            return None
        return PlanItem(name, sets, reps, weight)

    def _save_day(self, items: list[PlanItem], select: list[int] | None = None,
                  weekday: int | None = None, message: str = "") -> None:
        try:
            self.db.set_plan_day(self.plan_id, self.weekday if weekday is None else weekday, items)
        except ValueError as e:
            messagebox.showwarning("无法保存", str(e), parent=self)
            return
        self.week = self.db.get_plan_week(self.plan_id)
        self.render_week(select)
        self.app.on_plan_changed(message)

    def add_item(self) -> None:
        if self._require_plan() is None:
            return
        item = self._read_item()
        if item:
            self._save_day(self.items + [item], [len(self.items)],
                           message=f"已在{WEEKDAYS[self.weekday]}安排：{item.exercise}")

    def update_items(self) -> None:
        indices = self.selected_indices()
        if not indices:
            messagebox.showinfo("提示", "请先在表格中选中要修改的动作。", parent=self)
            return
        item = self._read_item()
        if item:
            items = list(self.items)
            for i in indices:
                items[i] = item
            self._save_day(items, indices)

    def delete_items(self) -> None:
        indices = set(self.selected_indices())
        if indices:
            self._save_day([item for i, item in enumerate(self.items) if i not in indices])

    def move_item(self, delta: int) -> None:
        indices = self.selected_indices()
        if len(indices) != 1:
            return
        i, j = indices[0], indices[0] + delta
        if 0 <= j < len(self.items):
            items = list(self.items)
            items[i], items[j] = items[j], items[i]
            self._save_day(items, [j])

    def clear_day(self) -> None:
        if self._require_plan() is None or not self.items:
            return
        if messagebox.askyesno("设为休息日", f"确定清空{WEEKDAYS[self.weekday]}的 {len(self.items)} 个动作，"
                                        "把这天设为休息日吗？", parent=self):
            self._save_day([], message=f"{WEEKDAYS[self.weekday]}已设为休息日")

    def copy_day(self) -> None:
        if self._require_plan() is None:
            return
        target = WEEKDAYS.index(self.copy_target.get())
        if target == self.weekday:
            return
        if self.week[target] and not messagebox.askyesno(
                "确认覆盖", f"{WEEKDAYS[target]}已有 {len(self.week[target])} 个动作，复制后将被覆盖，是否继续？",
                parent=self):
            return
        self._save_day(list(self.items), weekday=target,
                       message=f"已把{WEEKDAYS[self.weekday]}的安排复制到{WEEKDAYS[target]}")

    # ---------- 计划管理 ----------
    def _ask_name(self, title: str, initial: str = "") -> str | None:
        name = simpledialog.askstring(title, "计划名称：", initialvalue=initial, parent=self)
        return name.strip() if name and name.strip() else None

    def new_plan(self) -> None:
        name = self._ask_name("新建计划", "我的训练计划" if not self.plan_ids else "")
        if name:
            self._create(name, None, f"已新建计划：{name}")

    def copy_plan(self) -> None:
        if self._require_plan() is None:
            return
        name = self._ask_name("复制计划", f"{self.plan_var.get()} 副本")
        if name:
            self._create(name, self.plan_id, f"已复制为新计划：{name}")

    def _create(self, name: str, copy_from: int | None, message: str) -> None:
        try:
            plan_id = self.db.create_plan(name, copy_from=copy_from)
        except ValueError as e:
            messagebox.showwarning("无法创建", str(e), parent=self)
            return
        self.refresh(select_id=plan_id)
        self.app.on_plan_changed(message)

    def rename_plan(self) -> None:
        plan_id = self._require_plan()
        if plan_id is None:
            return
        name = self._ask_name("重命名计划", self.plan_var.get())
        if not name:
            return
        try:
            self.db.rename_plan(plan_id, name)
        except ValueError as e:
            messagebox.showwarning("无法重命名", str(e), parent=self)
            return
        self.refresh()
        self.app.on_plan_changed(f"计划已重命名为：{name}")

    def delete_plan(self) -> None:
        plan_id = self._require_plan()
        if plan_id is None:
            return
        name = self.plan_var.get()
        extra = "\n它是当前计划，删除后“记录训练”页将不再显示计划动作。" if plan_id == self.db.active_plan_id() else ""
        if not messagebox.askyesno("确认删除", f"确定删除训练计划“{name}”吗？{extra}", parent=self):
            return
        self.db.delete_plan(plan_id)
        self.refresh()
        self.app.on_plan_changed(f"已删除计划：{name}")

    def activate(self) -> None:
        plan_id = self._require_plan()
        if plan_id is not None:
            self.db.set_active_plan(plan_id)
            self.load_plan()
            self.app.on_plan_changed(f"当前计划已切换为：{self.plan_var.get()}")
