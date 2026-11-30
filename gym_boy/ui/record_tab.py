"""“记录训练”页。"""
from __future__ import annotations

import tkinter as tk
from datetime import date
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from .. import analysis
from ..db import CATEGORIES, WEEKDAYS, PlanItem, Record, SetEntry, describe_weight, format_weight
from .calendar import DateEntry
from .common import make_tree, parse_int, parse_number, px, show_toast, weight_nudge_button

if TYPE_CHECKING:
    from .app import App


class RecordTab(ttk.Frame):
    def __init__(self, master, app: "App"):
        super().__init__(master, padding=10)
        self.app = app
        self.db = app.db
        self.editing_id: int | None = None
        self.sets: list[SetEntry] = []
        self._build()
        self.refresh_exercises()
        self.refresh_day()
        self.refresh_plan()

    def _build(self) -> None:
        self.columnconfigure(0, weight=3)
        self.columnconfigure(1, weight=2)
        self.rowconfigure(0, weight=1)

        form = self.form = ttk.LabelFrame(self, text="录入训练", padding=12)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        form.columnconfigure(1, weight=1)
        form.rowconfigure(5, weight=1)

        ttk.Label(form, text="日期").grid(row=0, column=0, sticky="w", pady=4, padx=(0, 8))
        self.date_entry = DateEntry(form, date.today().isoformat(), command=self.on_date_changed,
                                    marks=self.app.calendar_marks)
        self.date_entry.grid(row=0, column=1, sticky="w")

        ttk.Label(form, text="计划").grid(row=1, column=0, sticky="nw", pady=4)
        self.plan_box = ttk.Frame(form)
        self.plan_box.grid(row=1, column=1, sticky="ew", pady=(4, 6))

        ttk.Label(form, text="动作").grid(row=2, column=0, sticky="w", pady=4)
        row = ttk.Frame(form)
        row.grid(row=2, column=1, sticky="ew")
        self.exercise_var = tk.StringVar()
        self.exercise_cb = ttk.Combobox(row, textvariable=self.exercise_var, width=22, state="readonly")
        self.exercise_cb.pack(side="left")
        self.exercise_cb.bind("<<ComboboxSelected>>", lambda e: self.on_exercise_changed())
        ttk.Label(row, text="部位").pack(side="left", padx=(14, 6))
        self.category_var = tk.StringVar(value="其他")
        ttk.Combobox(row, textvariable=self.category_var, values=CATEGORIES,
                     width=7, state="readonly").pack(side="left")

        ttk.Label(form, text="备注").grid(row=3, column=0, sticky="w", pady=4)
        self.note_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.note_var).grid(row=3, column=1, sticky="ew")

        tip = ttk.Frame(form)
        tip.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(6, 8))
        self.last_label = ttk.Label(tip, foreground="#5a6270", wraplength=px(620), justify="left")
        self.last_label.pack(anchor="w")
        self.overload_label = tk.Label(
            tip, text="", fg="#b35c00", bg="#fff6dc", justify="left",
            wraplength=px(620), padx=8, pady=4, anchor="w")
        # 有建议时再 pack，避免占空位

        box = ttk.LabelFrame(form, text="每组数据", padding=10)
        box.grid(row=5, column=0, columnspan=2, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(1, weight=1)

        inputs = ttk.Frame(box)
        inputs.grid(row=0, column=0, sticky="w", pady=(0, 8))
        self.weight_var, self.reps_var, self.count_var = tk.StringVar(), tk.StringVar(), tk.StringVar(value="1")
        self.weight_label = ttk.Label(inputs, text="重量 (kg)")
        self.weight_label.pack(side="left")
        self.weight_entry = ttk.Entry(inputs, textvariable=self.weight_var, width=8)
        self.weight_entry.pack(side="left", padx=(6, 4))
        weight_nudge_button(inputs, self.weight_var).pack(side="left", padx=(0, 14))
        ttk.Label(inputs, text="次数").pack(side="left")
        self.reps_entry = ttk.Spinbox(inputs, from_=1, to=100, textvariable=self.reps_var, width=4)
        self.reps_entry.pack(side="left", padx=(6, 14))
        ttk.Label(inputs, text="组数").pack(side="left")
        ttk.Spinbox(inputs, from_=1, to=20, textvariable=self.count_var, width=4).pack(side="left", padx=(6, 14))
        ttk.Button(inputs, text="添加组（回车）", command=self.add_sets).pack(side="left")
        for widget in (self.weight_entry, self.reps_entry):
            widget.bind("<Return>", lambda e: self.add_sets())

        self.sets_tree = make_tree(box, [
            ("no", "组号", 60, "center"), ("weight", "重量", 110, "center"),
            ("reps", "次数", 70, "center"), ("load", "有效负荷 (kg)", 110, "center"),
            ("volume", "容量 (kg)", 100, "center"),
        ], height=8)
        self.sets_tree.container.grid(row=1, column=0, sticky="nsew")
        self.sets_tree.bind("<<TreeviewSelect>>", self.on_set_selected)
        self.sets_tree.bind("<Delete>", lambda e: self.delete_sets())

        ops = ttk.Frame(box)
        ops.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        ttk.Button(ops, text="用输入值更新选中组", command=self.update_sets).pack(side="left")
        ttk.Button(ops, text="删除选中组", command=self.delete_sets).pack(side="left", padx=6)
        ttk.Button(ops, text="清空", command=self.clear_sets).pack(side="left")
        self.sets_summary = ttk.Label(ops, foreground="#5a6270")
        self.sets_summary.pack(side="right")

        actions = ttk.Frame(form)
        actions.grid(row=6, column=0, columnspan=2, sticky="e", pady=(12, 0))
        self.save_btn = ttk.Button(actions, text="保存记录", style="Accent.TButton", command=self.save)
        self.save_btn.pack(side="right")
        self.cancel_btn = ttk.Button(actions, text="取消编辑", command=self.reset_form)

        day = self.day_frame = ttk.LabelFrame(self, text="当日训练", padding=12)
        day.grid(row=0, column=1, sticky="nsew")
        day.columnconfigure(0, weight=1)
        day.rowconfigure(0, weight=1)
        self.day_tree = make_tree(day, [
            ("exercise", "动作", 110, "w"), ("sets", "组数", 50, "center"),
            ("detail", "详情", 220, "w"),
        ], height=14)
        self.day_tree.container.grid(row=0, column=0, sticky="nsew")
        self.day_tree.bind("<Double-1>", lambda e: self.edit_day_selected())
        self.day_tree.bind("<Delete>", lambda e: self.delete_day_selected())
        bottom = ttk.Frame(day)
        bottom.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        ttk.Button(bottom, text="编辑", command=self.edit_day_selected).pack(side="left")
        ttk.Button(bottom, text="删除", command=self.delete_day_selected).pack(side="left", padx=6)
        self.day_summary = ttk.Label(day, foreground="#5a6270", wraplength=px(380), justify="left")
        self.day_summary.grid(row=2, column=0, sticky="w", pady=(8, 0))

    # ---------- 数据刷新 ----------
    def refresh_exercises(self) -> None:
        self.exercise_cb["values"] = [name for name, _ in self.db.list_exercises()]

    def on_date_changed(self) -> None:
        self.refresh_day()
        self.refresh_plan()
        self.update_last_record()
        self.render_sets()

    def refresh_plan(self) -> None:
        """列出所选日期在当前计划中的动作，点击即可填入目标组数据。"""
        for widget in self.plan_box.winfo_children():
            widget.destroy()
        try:
            day = date.fromisoformat(self.date_entry.get())
        except ValueError:
            return
        planned = self.db.active_plan_week()
        hint = {"foreground": "#5a6270"}
        if planned is None:
            ttk.Label(self.plan_box, text="尚未设置当前训练计划，可在“训练计划”页安排一周的训练。",
                      **hint).grid(row=0, column=0, sticky="w")
            return
        name, week = planned
        items = week[day.weekday()]
        if not items:
            ttk.Label(self.plan_box, text=f"{WEEKDAYS[day.weekday()]}是休息日（计划：{name}）",
                      **hint).grid(row=0, column=0, sticky="w")
            return
        ttk.Label(self.plan_box, text=f"{WEEKDAYS[day.weekday()]}（{name}）：点击动作填入目标组数据",
                  **hint).grid(row=0, column=0, columnspan=3, sticky="w")
        for i, item in enumerate(items):
            ttk.Button(self.plan_box, text=f"{item.exercise}  {item.describe()}",
                       command=lambda it=item: self.fill_from_plan(it)).grid(
                row=1 + i // 3, column=i % 3, sticky="ew", padx=(0, 6), pady=(4, 0))

    def fill_from_plan(self, item: PlanItem) -> None:
        current = self.exercise_var.get().strip()
        if self.sets and current != item.exercise:
            if not messagebox.askyesno(
                    "切换动作", f"已添加的 {len(self.sets)} 组“{current}”数据尚未保存，切换后会清空，是否继续？",
                    parent=self):
                return
            self.sets = []
        self.exercise_var.set(item.exercise)
        self.on_exercise_changed()
        # 始终填入计划中规划的重量；若上次已达标，由高亮提示建议加重量，不改计划值
        self.weight_var.set("" if item.weight is None else format_weight(item.weight))
        self.reps_var.set(str(item.reps))
        self.count_var.set(str(item.sets))
        target = self.weight_entry if item.weight is None else self.reps_entry
        target.focus_set()
        target.select_range(0, "end")

    def _plan_item_for(self, exercise: str) -> PlanItem | None:
        """所选日期的当前计划中，与该动作同名的安排（用于对照目标判断超负荷）。"""
        try:
            day = date.fromisoformat(self.date_entry.get())
        except ValueError:
            return None
        planned = self.db.active_plan_week()
        if planned is None:
            return None
        for item in planned[1][day.weekday()]:
            if item.exercise == exercise:
                return item
        return None

    def on_exercise_changed(self) -> None:
        name = self.exercise_var.get().strip()
        category = self.db.exercise_category(name) if name else None
        if category:
            self.category_var.set(category)
        self.update_last_record()
        self.render_sets()

    def draft_record(self) -> Record:
        """用当前表单内容构造一条未保存的记录，用于计算有效负荷和容量。"""
        name = self.exercise_var.get().strip()
        ratio = self.db.exercise_ratio(name) if name else 0.0
        try:
            day = self.date_entry.get()
        except ValueError:
            day = date.today().isoformat()
        return Record(0, day, name, self.category_var.get(), sets=list(self.sets), bw_ratio=ratio,
                      body_weight=self.db.body_weight_on(day) if ratio else None)

    def update_last_record(self) -> None:
        name = self.exercise_var.get().strip()
        draft = self.draft_record()
        self.weight_label.config(text="附加重量 (kg)" if draft.is_bodyweight else "重量 (kg)")
        self.overload_label.pack_forget()
        self.overload_label.config(text="")
        if not name:
            self.last_label.config(text="提示：选择动作后，这里会显示该动作上一次的训练情况，方便安排渐进超负荷。")
            return
        try:
            before = self.date_entry.get()
        except ValueError:
            before = None
        last = self.db.last_record(name, before=before, exclude_id=self.editing_id)
        tip = ""
        if last:
            lines = [f"上次训练（{last.train_date}）：{last.summary()}",
                     f"最大重量 {format_weight(last.max_weight)} kg · 训练容量 {last.volume:,.0f} kg · "
                     f"估算1RM {last.best_1rm:.1f} kg"]
            plan = self._plan_item_for(name)
            if plan is not None:
                suggested = analysis.suggest_overload(
                    last, target_reps=plan.reps, target_sets=plan.sets, target_weight=plan.weight)
            else:
                suggested = analysis.suggest_overload(last)
            if suggested is not None:
                tip = analysis.overload_message(last, suggested)
        else:
            lines = [f"“{name}”在此日期之前暂无训练记录。"]
        if draft.is_bodyweight:
            if draft.body_weight:
                lines.append(
                    f"自重动作（体重系数 {draft.bw_ratio:g}）：按体重 {format_weight(draft.body_weight)} kg 计，"
                    f"自重部分约 {draft.body_weight * draft.bw_ratio:.1f} kg。"
                    "附加重量填 0 为纯自重，负重填正数，弹力带/助力器填负数。")
            else:
                lines.append("自重动作：尚未记录体重，自重部分暂按 0 计算，请到“身体数据”页记录体重。")
        self.last_label.config(text="\n".join(lines))
        if tip:
            self.overload_label.config(text=tip)
            self.overload_label.pack(anchor="w", fill="x", pady=(6, 0))

    def refresh_day(self) -> None:
        try:
            day = self.date_entry.get()
        except ValueError:
            return
        records = self.db.get_records(start=day, end=day)
        records.reverse()
        self.day_frame.config(text=f"当日训练（{day}）")
        tree = self.day_tree
        tree.delete(*tree.get_children())
        for i, r in enumerate(records):
            tree.insert("", "end", iid=str(r.id), values=(r.exercise, r.set_count, r.summary()),
                        tags=("odd",) if i % 2 else ())
        if records:
            total_sets = sum(r.set_count for r in records)
            volume = sum(r.volume for r in records)
            parts = sorted({r.category for r in records})
            self.day_summary.config(text=(
                f"共 {len(records)} 个动作、{total_sets} 组，总容量 {volume:,.0f} kg\n"
                f"训练部位：{'、'.join(parts)}　（双击记录可编辑）"))
        else:
            self.day_summary.config(text="当天还没有训练记录。")

    # ---------- 组操作 ----------
    def _read_set_inputs(self) -> tuple[float, int] | None:
        bodyweight = self.draft_record().is_bodyweight
        try:
            weight = parse_number(self.weight_var.get() or "0", "附加重量" if bodyweight else "重量",
                                  -300 if bodyweight else 0, 1000)
            reps = parse_int(self.reps_var.get(), "次数", 1, 1000)
        except ValueError as e:
            messagebox.showwarning("输入有误", str(e), parent=self)
            return None
        return weight, reps

    def add_sets(self) -> None:
        values = self._read_set_inputs()
        if values is None:
            return
        try:
            count = parse_int(self.count_var.get() or "1", "组数", 1, 50)
        except ValueError as e:
            messagebox.showwarning("输入有误", str(e), parent=self)
            return
        weight, reps = values
        self.sets.extend(SetEntry(reps, weight) for _ in range(count))
        self.count_var.set("1")
        self.render_sets()
        self.reps_entry.focus_set()
        self.reps_entry.select_range(0, "end")

    def selected_set_indices(self) -> list[int]:
        return sorted(int(iid) for iid in self.sets_tree.selection())

    def on_set_selected(self, _event=None) -> None:
        indices = self.selected_set_indices()
        if len(indices) == 1:
            s = self.sets[indices[0]]
            self.weight_var.set(format_weight(s.weight))
            self.reps_var.set(str(s.reps))

    def update_sets(self) -> None:
        indices = self.selected_set_indices()
        if not indices:
            messagebox.showinfo("提示", "请先在表格中选中要修改的组。", parent=self)
            return
        values = self._read_set_inputs()
        if values is None:
            return
        weight, reps = values
        for i in indices:
            self.sets[i] = SetEntry(reps, weight)
        self.render_sets(select=indices)

    def delete_sets(self) -> None:
        for i in reversed(self.selected_set_indices()):
            del self.sets[i]
        self.render_sets()

    def clear_sets(self) -> None:
        self.sets.clear()
        self.render_sets()

    def render_sets(self, select: list[int] | None = None) -> None:
        tree = self.sets_tree
        tree.delete(*tree.get_children())
        draft = self.draft_record()
        for i, s in enumerate(self.sets):
            load = draft.load(s)
            tree.insert("", "end", iid=str(i), tags=("odd",) if i % 2 else (), values=(
                i + 1, describe_weight(s.weight, draft.is_bodyweight), s.reps,
                f"{load:.1f}".rstrip("0").rstrip("."), f"{s.reps * load:,.0f}"))
        if select:
            tree.selection_set([str(i) for i in select if i < len(self.sets)])
        if self.sets:
            self.sets_summary.config(
                text=f"共 {draft.set_count} 组 · {draft.total_reps} 次 · 容量 {draft.volume:,.0f} kg")
        else:
            self.sets_summary.config(text="尚未添加组")

    # ---------- 保存 / 编辑 ----------
    def save(self) -> None:
        try:
            day = self.date_entry.get()
            name = self.exercise_var.get().strip()
            if not name:
                raise ValueError("请选择动作")
            if self.db.exercise_category(name) is None:
                raise ValueError(f"动作“{name}”不存在，请先通过“工具 → 管理动作…”添加")
            if not self.sets:
                raise ValueError("请至少添加一组数据（填写重量和次数后点击“添加组”）")
            record_id = self.db.save_record(day, name, self.sets, self.note_var.get().strip(),
                                            category=self.category_var.get(), record_id=self.editing_id)
        except ValueError as e:
            messagebox.showwarning("无法保存", str(e), parent=self)
            return
        action = "更新" if self.editing_id is not None else "保存"
        self.reset_form()
        self.app.on_exercises_changed()
        prs = analysis.new_records(self.db.get_record(record_id), self.db.get_records(exercise=name, end=day))
        message = f"已{action}：{day} {name}"
        if prs:
            message += f" · 新纪录：{'、'.join(label for label, *_ in prs)}"
        self.app.on_data_changed(message)
        if prs:
            show_toast(self, f"破纪录！{name}", "\n".join(
                f"{label} {format_weight(round(value, 1))} {unit}（此前最佳 {format_weight(round(best, 1))} {unit}）"
                for label, value, best, unit in prs))
        self.exercise_cb.focus_set()

    def reset_form(self) -> None:
        self.editing_id = None
        self.sets = []
        for var in (self.exercise_var, self.note_var, self.weight_var, self.reps_var):
            var.set("")
        self.count_var.set("1")
        self.form.config(text="录入训练")
        self.save_btn.config(text="保存记录")
        self.cancel_btn.pack_forget()
        self.render_sets()
        self.update_last_record()

    def load_record(self, record: Record) -> None:
        self.editing_id = record.id
        self.date_entry.set(record.train_date)
        self.exercise_var.set(record.exercise)
        self.category_var.set(record.category)
        self.note_var.set(record.note)
        self.sets = list(record.sets)
        self.weight_var.set("")
        self.reps_var.set("")
        self.form.config(text=f"编辑记录 #{record.id}")
        self.save_btn.config(text="保存修改")
        self.cancel_btn.pack(side="right", padx=(0, 8))
        self.render_sets()
        self.refresh_day()
        self.update_last_record()
        self.app.notebook.select(self)

    def edit_day_selected(self) -> None:
        selection = self.day_tree.selection()
        if selection:
            record = self.db.get_record(int(selection[0]))
            if record:
                self.load_record(record)

    def delete_day_selected(self) -> None:
        self.app.delete_records([int(i) for i in self.day_tree.selection()], parent=self)
