"""“图表分析”页。"""
from __future__ import annotations

import tkinter as tk
from datetime import date, timedelta
from tkinter import ttk
from typing import TYPE_CHECKING

import matplotlib
from matplotlib import font_manager

matplotlib.use("TkAgg")
import matplotlib.dates as mdates  # noqa: E402
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from .. import analysis  # noqa: E402
from ..db import Record, format_weight  # noqa: E402
from .common import CATEGORY_COLORS, RANGES, make_tree  # noqa: E402

if TYPE_CHECKING:
    from .app import App


def _configure_chinese_font() -> None:
    """按本机已安装字体设置 matplotlib 中文回退，避免 macOS 落到 DejaVu Sans。"""
    candidates = [
        "PingFang SC", "Heiti SC", "Songti SC", "Hiragino Sans GB",
        "Microsoft YaHei", "Microsoft YaHei UI", "SimHei",
        "Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC",
        "WenQuanYi Micro Hei", "Arial Unicode MS", "DejaVu Sans",
    ]
    available = {f.name for f in font_manager.fontManager.ttflist}
    chosen = [name for name in candidates if name in available] or ["DejaVu Sans"]
    matplotlib.rcParams["font.sans-serif"] = chosen
    matplotlib.rcParams["axes.unicode_minus"] = False


_configure_chinese_font()


class ChartTab(ttk.Frame):
    TREND, WEEKLY, DISTRIBUTION, BODY = "单动作进步趋势", "每周训练容量", "训练部位分布", "体重 / BMI 变化"
    ADHERENCE = "计划完成情况"

    def __init__(self, master, app: "App"):
        super().__init__(master, padding=10)
        self.app = app
        self.db = app.db
        self.dirty = True
        self._build()
        self.refresh_exercises()

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self.type_var = tk.StringVar(value=self.TREND)
        self.exercise_var = tk.StringVar()
        self.metric_var = tk.StringVar(value="最大重量")
        self.range_var = tk.StringVar(value="最近90天")
        widgets = [
            ("图表", self.type_var, [self.TREND, self.WEEKLY, self.DISTRIBUTION, self.ADHERENCE, self.BODY], 14),
            ("动作", self.exercise_var, [], 16),
            ("指标", self.metric_var, list(analysis.METRICS), 10),
            ("时间范围", self.range_var, list(RANGES), 10),
        ]
        self.combos = {}
        for label, var, values, width in widgets:
            ttk.Label(bar, text=label).pack(side="left")
            cb = ttk.Combobox(bar, textvariable=var, values=values, state="readonly", width=width)
            cb.pack(side="left", padx=(6, 16))
            cb.bind("<<ComboboxSelected>>", lambda e: self.draw())
            self.combos[label] = cb
        ttk.Button(bar, text="刷新", command=self.draw).pack(side="left")

        chart = ttk.Frame(self)
        chart.grid(row=1, column=0, sticky="nsew")
        # 初始尺寸取小值，实际大小随窗口自动伸展
        self.figure = Figure(figsize=(4, 3), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.figure, master=chart)
        toolbar = NavigationToolbar2Tk(self.canvas, chart, pack_toolbar=False)
        toolbar.update()
        toolbar.pack(side="bottom", fill="x")
        widget = self.canvas.get_tk_widget()
        widget.pack(fill="both", expand=True)
        # Windows 高 DPI 下 matplotlib 在 <Map> 时会改 dpi 却不重算尺寸，这里补一次同步
        widget.bind("<Map>", lambda e: self.after_idle(self._fit_figure, True), add="+")

        side = ttk.LabelFrame(self, text="个人最佳（全部时间）", padding=8)
        side.grid(row=1, column=1, sticky="nsew", padx=(10, 0))
        side.rowconfigure(0, weight=1)
        side.columnconfigure(0, weight=1)
        self.best_tree = make_tree(side, [
            ("exercise", "动作", 100, "w"), ("max", "最大重量", 70, "center"),
            ("rm", "估算1RM", 70, "center"), ("last", "最近训练", 90, "center"),
        ], height=20, selectmode="browse")
        self.best_tree.container.grid(row=0, column=0, sticky="nsew")
        self.best_tree.bind("<Double-1>", self.on_best_double_click)
        ttk.Label(side, text="双击动作查看其进步趋势", foreground="#5a6270").grid(row=1, column=0, sticky="w", pady=(6, 0))

    def refresh_exercises(self) -> None:
        names = self.db.exercises_with_records()
        self.combos["动作"]["values"] = names
        if self.exercise_var.get() not in names:
            self.exercise_var.set(names[0] if names else "")

    def on_best_double_click(self, _event=None) -> None:
        selection = self.best_tree.selection()
        if selection:
            self.exercise_var.set(self.best_tree.item(selection[0], "values")[0])
            self.type_var.set(self.TREND)
            self.draw()

    def draw(self) -> None:
        self.dirty = False
        chart_type = self.type_var.get()
        is_trend = chart_type == self.TREND
        for key in ("动作", "指标"):
            self.combos[key].config(state="readonly" if is_trend else "disabled")

        all_records = self.db.get_records()
        self._render_bests(all_records)
        days = RANGES[self.range_var.get()]
        start = (date.today() - timedelta(days=days)).isoformat() if days else None
        records = [r for r in all_records if r.train_date >= start] if start else all_records

        self._fit_figure()
        self.figure.clear()
        if chart_type == self.TREND:
            self._draw_trend(records)
        elif chart_type == self.WEEKLY:
            self._draw_weekly(records)
        elif chart_type == self.DISTRIBUTION:
            self._draw_distribution(records)
        elif chart_type == self.ADHERENCE:
            self._draw_adherence(start)
        else:
            self._draw_body(start)
        self.figure.tight_layout()
        self.canvas.draw_idle()

    def _fit_figure(self, redraw: bool = False) -> None:
        widget = self.canvas.get_tk_widget()
        width, height = widget.winfo_width(), widget.winfo_height()
        if width <= 1 or height <= 1:
            return
        dpi = self.figure.dpi
        self.figure.set_size_inches(width / dpi, height / dpi, forward=False)
        if redraw:
            self.figure.tight_layout()
            self.canvas.draw_idle()

    def _render_bests(self, records: list[Record]) -> None:
        tree = self.best_tree
        tree.delete(*tree.get_children())
        for i, b in enumerate(analysis.personal_bests(records)):
            tree.insert("", "end", tags=("odd",) if i % 2 else (), values=(
                b["exercise"], format_weight(b["max_weight"]), f"{b['best_1rm']:.1f}", b["last_date"]))

    @staticmethod
    def _empty(ax, message: str) -> None:
        ax.text(0.5, 0.5, message, ha="center", va="center", fontsize=13,
                color="#8a93a3", transform=ax.transAxes)
        ax.axis("off")

    def _format_date_axis(self, ax, dates: list[date]) -> None:
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=10))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
        if len(dates) == 1:
            ax.set_xlim(dates[0] - timedelta(days=7), dates[0] + timedelta(days=7))
        self.figure.autofmt_xdate()

    def _draw_trend(self, records: list[Record]) -> None:
        ax = self.figure.add_subplot(111)
        name, metric = self.exercise_var.get(), self.metric_var.get()
        if not name:
            self._empty(ax, "暂无训练数据，先去“记录训练”页添加吧")
            return
        dates, values = analysis.exercise_series([r for r in records if r.exercise == name], metric)
        if not dates:
            self._empty(ax, f"“{name}”在所选时间范围内暂无记录")
            return
        if not any(values) and analysis.METRICS[metric][0] in ("max_weight", "best_1rm", "volume"):
            if self.db.exercise_ratio(name) > 0:
                self._empty(ax, f"“{name}”是自重动作，但还没有体重记录，\n请先在“身体数据”页记录体重")
            else:
                self._empty(ax, f"“{name}”没有记录负重（重量均为 0），\n可在“管理动作”中设置体重系数，"
                                "或将指标切换为“总次数”")
            return
        unit = analysis.METRICS[metric][2]
        color = CATEGORY_COLORS.get(self.db.exercise_category(name) or "", "#2f6fde")
        ax.plot(dates, values, marker="o", linewidth=2, color=color, label=metric)
        ax.fill_between(dates, values, min(values) * 0.95, color=color, alpha=0.08)
        if len(dates) <= 30:
            for d, v in zip(dates, values):
                ax.annotate(f"{v:g}" if v == int(v) else f"{v:.1f}", (d, v), textcoords="offset points",
                            xytext=(0, 8), ha="center", fontsize=8, color="#444")
        best = max(range(len(values)), key=lambda i: (values[i], dates[i]))
        ax.scatter([dates[best]], [values[best]], s=180, marker="*", color="#f0a202", zorder=5,
                   label=f"最佳 {values[best]:.1f} {unit}（{dates[best]:%m-%d}）")
        trend = analysis.linear_trend(dates, values)
        if trend:
            fitted, per_week = trend
            ax.plot(dates, fitted, linestyle="--", color="#555", linewidth=1.2,
                    label=f"趋势 {per_week:+.2f} {unit}/周")
        ax.set_title(f"{name} · {metric}变化（共 {len(dates)} 次训练）", fontsize=13)
        ax.set_ylabel(f"{metric}（{unit}）")
        ax.grid(alpha=0.3)
        ax.legend(loc="best", fontsize=9)
        self._format_date_axis(ax, dates)

    def _draw_body(self, start: str | None) -> None:
        ax = self.figure.add_subplot(111)
        history = [(d, w) for d, w in self.db.list_body_weights() if not start or d >= start]
        if not history:
            self._empty(ax, "所选时间范围内没有体重记录，可在“身体数据”页添加")
            return
        dates = [date.fromisoformat(d) for d, _ in history]
        weights = [w for _, w in history]
        ax.plot(dates, weights, marker="o", linewidth=2, color="#2f6fde", label="体重")
        trend = analysis.linear_trend(dates, weights)
        if trend:
            fitted, per_week = trend
            ax.plot(dates, fitted, linestyle="--", color="#555", linewidth=1.2,
                    label=f"趋势 {per_week:+.2f} kg/周")
        title = f"体重变化（最新 {format_weight(weights[-1])} kg"
        height = self.db.get_height()
        if height:
            h2 = (height / 100) ** 2
            low, high = ax.get_ylim()
            for value, label in ((18.5, "偏瘦 | 正常"), (24, "正常 | 超重"), (28, "超重 | 肥胖")):
                if low <= value * h2 <= high:
                    ax.axhline(value * h2, color="#e4572e", linestyle=":", linewidth=1)
                    ax.text(dates[0], value * h2, f" BMI {value:g}（{label}）", va="bottom",
                            fontsize=8, color="#e4572e")
            ax.set_ylim(low, high)
            bmi_axis = ax.secondary_yaxis("right", functions=(lambda w: w / h2, lambda b: b * h2))
            bmi_axis.set_ylabel("BMI")
            latest = analysis.bmi(weights[-1], height)
            title += f"，BMI {latest:.1f} {analysis.bmi_category(latest)}"
        else:
            title += "；在“身体数据”页填写身高后可显示 BMI"
        ax.set_title(title + "）", fontsize=13)
        ax.set_ylabel("体重（kg）")
        ax.grid(alpha=0.3)
        ax.legend(loc="best", fontsize=9)
        self._format_date_axis(ax, dates)

    def _draw_weekly(self, records: list[Record]) -> None:
        ax = self.figure.add_subplot(111)
        weeks, series = analysis.weekly_volume(records)
        if not weeks:
            self._empty(ax, "所选时间范围内暂无训练记录")
            return
        xs = list(range(len(weeks)))
        bottom = [0.0] * len(weeks)
        for category, values in series.items():
            ax.bar(xs, values, bottom=bottom, label=category, width=0.7,
                   color=CATEGORY_COLORS.get(category, "#7f8c8d"))
            bottom = [b + v for b, v in zip(bottom, values)]
        if len(weeks) <= 20:
            for x, total in zip(xs, bottom):
                if total:
                    ax.text(x, total, f"{total / 1000:.1f}t", ha="center", va="bottom", fontsize=8)
        step = max(1, len(weeks) // 16)
        ax.set_xticks(xs[::step], [w.strftime("%m-%d") for w in weeks[::step]], rotation=45)
        ax.set_title("每周训练容量（按部位堆叠，容量 = 重量 × 次数）", fontsize=13)
        ax.set_xlabel("周（周一日期）")
        ax.set_ylabel("训练容量（kg）")
        ax.grid(axis="y", alpha=0.3)
        ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=9, title="部位")

    def _draw_adherence(self, start: str | None) -> None:
        ax = self.figure.add_subplot(111)
        planned = self.db.active_plan_week()
        if planned is None or not any(planned[1].values()):
            self._empty(ax, "还没有安排训练动作的当前计划，\n可在“训练计划”页安排一周训练并设为当前计划")
            return
        result = analysis.active_plan_adherence(self.db, date.fromisoformat(start) if start else None)
        weeks = result[1] if result else []
        if not weeks:
            self._empty(ax, "所选时间范围内暂无训练记录")
            return
        xs = list(range(len(weeks)))
        rates = [w["done_items"] / w["planned_items"] * 100 if w["planned_items"] else 0 for w in weeks]
        colors = ["#29a35a" if r >= 80 else "#f0a202" if r >= 50 else "#e4572e" for r in rates]
        ax.bar(xs, rates, color=colors, width=0.7)
        if len(weeks) <= 20:
            for x, w, rate in zip(xs, weeks, rates):
                label = f"{rate:.0f}%\n{w['done_days']}/{w['planned_days']}天" if w["planned_items"] else "无计划"
                ax.text(x, rate + 1.5, label, ha="center", va="bottom", fontsize=8)
        ax.axhline(80, color="#29a35a", linestyle=":", linewidth=1)
        step = max(1, len(weeks) // 16)
        ax.set_xticks(xs[::step], [w["week"].strftime("%m-%d") for w in weeks[::step]], rotation=45)
        ax.set_ylim(0, 118)
        total = analysis.adherence_totals(weeks)
        rate = total["done_items"] / total["planned_items"] * 100 if total["planned_items"] else 0
        title = (f"计划完成情况 · {result[0]}（动作完成 {rate:.0f}%，"
                 f"训练日 {total['done_days']}/{total['planned_days']} 天")
        if total["extra_days"]:
            title += f"，计划外训练 {total['extra_days']} 天"
        ax.set_title(title + "）", fontsize=13)
        ax.set_xlabel("周（周一日期）；按当前计划的安排回看，当天练了计划中的同名动作即算完成")
        ax.set_ylabel("动作完成率（%）")
        ax.grid(axis="y", alpha=0.3)

    def _draw_distribution(self, records: list[Record]) -> None:
        if not records:
            self._empty(self.figure.add_subplot(111), "所选时间范围内暂无训练记录")
            return
        pie_ax = self.figure.add_subplot(121)
        by_category = analysis.sets_by_category(records)
        pie_ax.pie(list(by_category.values()), labels=list(by_category), autopct="%1.0f%%",
                   startangle=90, counterclock=False,
                   colors=[CATEGORY_COLORS.get(c, "#7f8c8d") for c in by_category],
                   wedgeprops={"linewidth": 1, "edgecolor": "white"})
        pie_ax.set_title("各部位组数占比", fontsize=13)

        bar_ax = self.figure.add_subplot(122)
        top = list(analysis.sets_by_exercise(records).items())[:12][::-1]
        category_of = {r.exercise: r.category for r in records}
        bar_ax.barh([n for n, _ in top], [v for _, v in top],
                    color=[CATEGORY_COLORS.get(category_of[n], "#7f8c8d") for n, _ in top])
        for i, (_, v) in enumerate(top):
            bar_ax.text(v, i, f" {v}", va="center", fontsize=9)
        bar_ax.set_xlim(0, max(v for _, v in top) * 1.12)
        bar_ax.set_title("动作总组数 Top 12", fontsize=13)
        bar_ax.set_xlabel("组数")
        bar_ax.grid(axis="x", alpha=0.3)
