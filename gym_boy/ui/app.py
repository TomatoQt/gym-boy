"""主窗口与启动入口。"""
from __future__ import annotations

import os
import sqlite3
import sys
import traceback
import tkinter as tk
import tkinter.font as tkfont
from datetime import date, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .. import __version__, backup, config, exporter
from ..db import Database, Record
from . import common
from .body_tab import BodyTab
from .chart_tab import ChartTab
from .common import EXPORT_TYPES, px
from .exercise_manager import ExerciseManager
from .history_tab import HistoryTab
from .plan_tab import PlanTab
from .record_tab import RecordTab


class App(tk.Tk):
    def __init__(self, db: Database, data_dir: Path, title_suffix: str = "", *, demo: bool = False):
        super().__init__()
        self.db = db
        self.data_dir = data_dir
        self.demo = demo
        self.backup_dir = data_dir / "backups"
        self.title(f"Gym Boy 健身记录 {__version__}{title_suffix}")
        common.UI_SCALE = max(1.0, self.winfo_fpixels("1i") / 96)
        width = min(px(1320), int(self.winfo_screenwidth() * 0.92))
        height = min(px(820), int(self.winfo_screenheight() * 0.88))
        self.geometry(f"{width}x{height}")
        self.minsize(min(px(1080), width), min(px(640), height))
        self._setup_style()
        self._build_menu()

        self.status_var = tk.StringVar(value=f"数据文件：{db.path}")
        ttk.Label(self, textvariable=self.status_var, anchor="w", padding=(10, 4),
                  foreground="#5a6270").pack(side="bottom", fill="x")
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=(8, 0))
        self.record_tab = RecordTab(self.notebook, self)
        self.plan_tab = PlanTab(self.notebook, self)
        self.history_tab = HistoryTab(self.notebook, self)
        self.body_tab = BodyTab(self.notebook, self)
        self.chart_tab = ChartTab(self.notebook, self)
        self.notebook.add(self.record_tab, text="  记录训练  ")
        self.notebook.add(self.plan_tab, text="  训练计划  ")
        self.notebook.add(self.history_tab, text="  历史记录  ")
        self.notebook.add(self.body_tab, text="  身体数据  ")
        self.notebook.add(self.chart_tab, text="  图表分析  ")
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self.record_tab.update_last_record()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _setup_style(self) -> None:
        style = ttk.Style(self)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        family = "Microsoft YaHei UI" if "Microsoft YaHei UI" in tkfont.families(self) else None
        for name in ("TkDefaultFont", "TkTextFont", "TkHeadingFont", "TkMenuFont"):
            font = tkfont.nametofont(name)
            if family:
                font.configure(family=family)
            font.configure(size=10)
        default = tkfont.nametofont("TkDefaultFont")
        style.configure("Treeview", rowheight=default.metrics("linespace") + 8)
        style.configure("Treeview.Heading", font=(default.actual("family"), 10, "bold"))
        style.configure("Accent.TButton", font=(default.actual("family"), 10, "bold"))
        style.configure("TNotebook.Tab", font=(default.actual("family"), 11), padding=(10, 5))
        style.configure("Status.TLabel", font=(default.actual("family"), 11, "bold"), foreground="#2f6fde")

    def _build_menu(self) -> None:
        menubar = tk.Menu(self)
        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="导出全部数据…", command=self.export_all)
        file_menu.add_command(label="从 CSV 导入…", command=self.import_csv)
        file_menu.add_separator()
        file_menu.add_command(label="完整备份…", command=self.save_full_backup)
        file_menu.add_command(label="从完整备份恢复…", command=self.restore_full_backup)
        file_menu.add_separator()
        file_menu.add_command(label="打开数据文件夹", command=lambda: os.startfile(self.data_dir))
        file_menu.add_command(label="打开自动备份文件夹", command=self.open_backup_dir)
        if not self.demo:
            file_menu.add_command(label="更换数据目录…", command=self.change_data_dir)
        file_menu.add_separator()
        file_menu.add_command(label="退出", command=self.on_close)
        menubar.add_cascade(label="文件", menu=file_menu)
        tools_menu = tk.Menu(menubar, tearoff=False)
        tools_menu.add_command(label="管理动作…", command=self.open_exercise_manager)
        menubar.add_cascade(label="工具", menu=tools_menu)
        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label="指标说明", command=self.show_help)
        menubar.add_cascade(label="帮助", menu=help_menu)
        self.config(menu=menubar)

    def report_callback_exception(self, exc, val, tb) -> None:
        traceback.print_exception(exc, val, tb)
        messagebox.showerror("程序出错", f"{exc.__name__}: {val}", parent=self)

    # ---------- 联动刷新 ----------
    def _on_tab_changed(self, _event=None) -> None:
        if self.notebook.select() == str(self.chart_tab) and self.chart_tab.dirty:
            self.chart_tab.draw()

    def on_data_changed(self, message: str = "") -> None:
        self.record_tab.refresh_day()
        self.record_tab.update_last_record()
        self.record_tab.render_sets()
        self.history_tab.refresh()
        self.body_tab.refresh()
        self.plan_tab.refresh_summary()
        self.chart_tab.refresh_exercises()
        if self.notebook.select() == str(self.chart_tab):
            self.chart_tab.draw()
        else:
            self.chart_tab.dirty = True
        if message:
            self.status_var.set(message)

    def on_exercises_changed(self) -> None:
        self.record_tab.refresh_exercises()
        self.plan_tab.refresh_exercises()
        self.plan_tab.load_plan()
        self.history_tab.refresh_exercises()
        self.chart_tab.refresh_exercises()

    def on_plan_changed(self, message: str = "") -> None:
        self.record_tab.refresh_plan()
        self.chart_tab.dirty = True
        if message:
            self.status_var.set(message)

    def calendar_marks(self, start: date, end: date) -> dict[str, tuple[str, str]]:
        """日历标记：有训练记录的日子为 trained；否则按当前计划标为 planned 或 rest。"""
        trained = self.db.exercises_by_date(start.isoformat(), end.isoformat())
        planned = self.db.active_plan_week()
        week = planned[1] if planned else None
        today, marks, day = date.today(), {}, start
        while day <= end:
            key = day.isoformat()
            if key in trained:
                names = trained[key]
                text = "、".join(names[:4]) + (f" 等 {len(names)} 个动作" if len(names) > 4 else "")
                marks[key] = ("trained", f"已训练：{text}")
            elif week is not None:
                items = week[day.weekday()]
                if items:
                    parts = "、".join(dict.fromkeys(i.category for i in items))
                    marks[key] = ("planned", f"计划训练：{parts}（{len(items)} 个动作）"
                                             + ("，未记录" if day < today else ""))
                else:
                    marks[key] = ("rest", "计划休息日")
            day += timedelta(days=1)
        return marks

    def open_exercise_manager(self) -> None:
        ExerciseManager(self)

    def delete_records(self, ids: list[int], parent) -> None:
        if not ids:
            messagebox.showinfo("提示", "请先选中要删除的记录。", parent=parent)
            return
        if not messagebox.askyesno("确认删除", f"确定删除选中的 {len(ids)} 条训练记录吗？此操作不可撤销。",
                                   parent=parent):
            return
        for record_id in ids:
            self.db.delete_record(record_id)
        if self.record_tab.editing_id in ids:
            self.record_tab.reset_form()
        self.on_data_changed(f"已删除 {len(ids)} 条记录")

    # ---------- 导入导出 ----------
    def export_all(self) -> None:
        self.export_records(self.db.get_records(), "导出全部数据")

    def export_records(self, records: list[Record], title: str) -> None:
        if not records:
            messagebox.showinfo("提示", "没有可导出的数据。", parent=self)
            return
        type_var = tk.StringVar(value=EXPORT_TYPES[0][0])
        path = filedialog.asksaveasfilename(
            parent=self, title=title, filetypes=EXPORT_TYPES, typevariable=type_var,
            defaultextension=".xlsx", initialfile=f"健身记录_{date.today():%Y%m%d}")
        if not path:
            return
        path = Path(path)
        if path.suffix.lower() not in exporter.SUPPORTED_SUFFIXES:
            suffix = dict(EXPORT_TYPES).get(type_var.get(), "*.xlsx")[1:]
            path = path.with_name(path.name + suffix)
        try:
            exporter.export(records, path, self.db.list_body_weights(), self.db.get_height())
        except PermissionError:
            messagebox.showerror("导出失败", f"无法写入文件，可能正被其他程序（如 Excel）打开：\n{path}", parent=self)
            return
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("导出失败", str(e), parent=self)
            return
        self.status_var.set(f"已导出 {len(records)} 条记录到 {path}")
        if messagebox.askyesno("导出成功", f"已导出 {len(records)} 条记录到：\n{path}\n\n是否打开所在文件夹？",
                               parent=self):
            os.startfile(path.parent)

    def import_csv(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="从 CSV 导入",
                                          filetypes=[("CSV 文件", "*.csv")])
        if not path:
            return
        try:
            items = exporter.read_csv(path)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("导入失败", f"无法解析该文件：\n{e}", parent=self)
            return
        if not items:
            messagebox.showinfo("提示", "文件中没有训练数据。", parent=self)
            return
        total_sets = sum(len(i["sets"]) for i in items)
        if not messagebox.askyesno(
                "确认导入",
                f"解析到 {len(items)} 条训练记录、共 {total_sets} 组，将追加到现有数据中。\n"
                "与已有记录（或文件内部）在“日期 + 动作 + 各组数据”上完全相同的条目会自动跳过。是否继续？",
                parent=self):
            return
        try:
            imported, skipped = self.db.import_records(items, skip_duplicates=True)
        except ValueError as e:
            messagebox.showerror("导入失败", str(e), parent=self)
            return
        self.on_exercises_changed()
        message = f"已从 CSV 导入 {imported} 条记录"
        if skipped:
            message += f"（跳过重复 {skipped} 条）"
        self.on_data_changed(message)
        if imported == 0 and skipped:
            messagebox.showinfo("导入完成", f"全部 {skipped} 条记录均已存在，未写入新数据。", parent=self)

    # ---------- 备份 / 恢复 ----------
    def open_backup_dir(self) -> None:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(self.backup_dir)

    def change_data_dir(self) -> None:
        path = ask_data_dir(self, initial=self.data_dir, changing=True)
        if path is None or path.resolve() == self.data_dir.resolve():
            return
        try:
            config.set_data_dir(path)
        except OSError as e:
            messagebox.showerror("无法更换", f"无法使用该目录：\n{e}", parent=self)
            return
        messagebox.showinfo(
            "请重新启动",
            f"数据目录已改为：\n{path}\n\n请关闭并重新打开程序以加载该目录中的数据。"
            "原目录中的文件不会自动搬家，需要的话请自行复制 gym_boy.db。",
            parent=self)

    def save_full_backup(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self, title="完整备份", filetypes=[("Gym Boy 完整备份", "*.json")],
            defaultextension=".json", initialfile=f"GymBoy完整备份_{date.today():%Y%m%d}")
        if not path:
            return
        try:
            data = backup.save_full(self.db, path)
        except OSError as e:
            messagebox.showerror("备份失败", f"无法写入文件：\n{e}", parent=self)
            return
        self.status_var.set(f"已完整备份 {len(data['records'])} 条训练记录到 {path}")
        messagebox.showinfo("备份完成", (
            f"已备份 {len(data['records'])} 条训练记录、{len(data['body_weights'])} 条体重、"
            f"{len(data['plans'])} 个训练计划和全部动作设置到：\n{path}\n\n"
            "可通过“文件 → 从完整备份恢复…”在本机或其他电脑上恢复。"), parent=self)

    def restore_full_backup(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="从完整备份恢复",
                                          filetypes=[("Gym Boy 完整备份", "*.json")])
        if not path:
            return
        try:
            data = backup.load_full(path)
        except (OSError, ValueError) as e:
            messagebox.showerror("无法恢复", str(e), parent=self)
            return
        saved_at = data.get("exported_at", "未知时间").replace("T", " ")
        if not messagebox.askyesno("确认恢复", (
                f"该备份创建于 {saved_at}，包含 {len(data.get('records', []))} 条训练记录、"
                f"{len(data.get('body_weights', []))} 条体重、{len(data.get('plans', []))} 个训练计划。\n\n"
                "恢复会用备份内容替换当前的全部数据。当前数据会先自动备份到“自动备份文件夹”，"
                "如有需要还能找回。是否继续？"), icon="warning", parent=self):
            return
        try:
            safety = backup.snapshot(self.db, self.backup_dir, "恢复前")
            count = self.db.restore(data)
        except (OSError, ValueError) as e:
            messagebox.showerror("恢复失败", f"{e}\n\n当前数据没有被修改。", parent=self)
            return
        self.record_tab.reset_form()
        self.plan_tab.refresh()
        self.on_exercises_changed()
        self.on_plan_changed()
        self.on_data_changed(f"已从完整备份恢复 {count} 条训练记录（恢复前的数据已备份为 {safety.name}）")

    def show_help(self) -> None:
        messagebox.showinfo("指标说明", (
            "训练容量 = Σ（重量 × 次数），衡量一次训练的总工作量。\n\n"
            "估算1RM 使用 Epley 公式：重量 × (1 + 次数 / 30)，"
            "用于比较不同次数区间下的力量水平。\n\n"
            "趋势线为最小二乘线性拟合，“+x kg/周”表示平均每周的变化量。\n\n"
            "自重动作（在“管理动作”中体重系数 > 0）：有效负荷 = 体重 × 系数 + 附加重量。"
            "附加重量填 0 为纯自重，负重填正数，弹力带/助力器填负数。"
            "最大重量、训练容量和估算1RM 都按有效负荷计算，体重取训练当天或之前最近一次的记录。\n\n"
            "BMI = 体重(kg) ÷ 身高(m)²，按中国成人标准分类，肌肉量大的人会偏高，仅供参考。\n\n"
            "训练计划：以一周为单位安排每天的动作，没有动作的日子即休息日；可保存多套计划，"
            "其中“当前计划”会显示在记录训练页和日历中。\n\n"
            f"数据备份：每天第一次启动时自动备份数据库，保留最近 {backup.AUTO_KEEP} 天（文件 → 打开自动备份文件夹）。"
            "“文件 → 完整备份…”会把动作、训练记录、身体数据和训练计划存成一个文件，可在其他电脑上恢复。\n\n"
            "数据目录：首次启动时选择，之后可在“文件 → 更换数据目录…”中修改（需重启）。"
            "渐进超负荷：上次各组重量相同且没有掉次数时（有计划则对照目标组数/次数/重量），"
            "记录页会高亮提示可增加的重量；从计划填入动作时仍使用计划中的目标重量，"
            "需要加码时可用重量旁的 +2.5kg 按钮。\n\n"
            "破纪录：保存训练后若该动作的最大重量或估算1RM刷新个人最佳，会弹出提示（不含训练容量）。"),
            parent=self)

    def on_close(self) -> None:
        self.db.close()
        self.destroy()


def _enable_dpi_awareness() -> None:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass


def ask_data_dir(parent: tk.Misc | None = None, initial: Path | None = None,
                 changing: bool = False) -> Path | None:
    """弹出文件夹选择对话框；取消返回 None。"""
    legacy = config.legacy_data_dir()
    if not changing:
        tip = "请选择一个文件夹用来存放训练数据（gym_boy.db 与自动备份）。"
        if legacy:
            tip += f"\n\n检测到旧版数据：\n{legacy}\n若要继续使用，请选中该文件夹。"
        messagebox.showinfo("选择数据目录", tip, parent=parent)
    start = initial or legacy or config.app_base()
    chosen = filedialog.askdirectory(parent=parent, title="选择数据目录", initialdir=str(start))
    return Path(chosen) if chosen else None


def resolve_data_dir(parent: tk.Misc) -> Path:
    """读取已保存的数据目录；尚未配置则强制用户选择并写入配置。"""
    existing = config.get_data_dir()
    if existing is not None:
        return existing
    while True:
        chosen = ask_data_dir(parent)
        if chosen is None:
            if messagebox.askyesno("尚未选择数据目录", "必须指定数据目录才能使用。是否重新选择？\n"
                                   "选“否”将退出程序。", parent=parent):
                continue
            sys.exit(0)
        try:
            return config.set_data_dir(chosen)
        except OSError as e:
            messagebox.showerror("无法使用该目录", str(e), parent=parent)


def run(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    demo = "--demo" in argv
    _enable_dpi_awareness()

    if demo:
        data_dir = config.app_base() / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        db_path = data_dir / "demo.db"
        fresh = not db_path.exists()
        db = Database(db_path)
        if fresh:
            from ..demo import populate
            populate(db)
        App(db, data_dir, "（演示数据）", demo=True).mainloop()
        return

    bootstrap = tk.Tk()
    bootstrap.withdraw()
    try:
        data_dir = resolve_data_dir(bootstrap)
    finally:
        bootstrap.destroy()

    db_path = data_dir / "gym_boy.db"
    fresh = not db_path.exists()
    db = Database(db_path)
    backup_error = None
    if not fresh:
        try:
            backup.auto_backup(db, data_dir / "backups")
        except (OSError, sqlite3.Error) as e:
            backup_error = e

    app = App(db, data_dir)
    if backup_error:
        app.status_var.set(f"自动备份失败：{backup_error}")
    app.mainloop()
