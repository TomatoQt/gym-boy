"""界面冒烟测试：用演示数据启动窗口，走一遍录入/保存/图表流程并截图到 tests/screenshots。

用法：python tests/gui_smoke.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import ImageGrab  # noqa: E402

from gym_boy.ui.app import App, _enable_dpi_awareness  # noqa: E402
from gym_boy.ui.exercise_manager import ExerciseManager  # noqa: E402
from datetime import date, timedelta  # noqa: E402

from gym_boy.db import Database  # noqa: E402
from gym_boy.demo import populate  # noqa: E402

out = ROOT / "tests" / "screenshots"
out.mkdir(exist_ok=True)
_enable_dpi_awareness()
db = Database(":memory:")
populate(db)
app = App(db, out, "（冒烟测试）")
app.geometry("+20+20")
app.attributes("-topmost", True)


def settle():
    for _ in range(3):
        app.update()
        app.after(150)
    app.update()


def shot(name, window=None):
    settle()
    window = window or app
    x, y = window.winfo_rootx(), window.winfo_rooty()
    ImageGrab.grab((x, y, x + window.winfo_width(), y + window.winfo_height())).save(out / f"{name}.png")


rt = app.record_tab
monday = date.today() - timedelta(days=date.today().weekday())
rt.date_entry.set(monday.isoformat())
rt.on_date_changed()
buttons = rt.plan_box.winfo_children()[1:]
assert len(buttons) == 4, buttons
buttons[0].invoke()
assert rt.exercise_var.get() == "杠铃卧推" and rt.count_var.get() == "4" and rt.reps_var.get() == "8"
shot("0_record_plan")
rt.date_entry.set((monday + timedelta(days=1)).isoformat())
rt.on_date_changed()
assert "休息日" in rt.plan_box.winfo_children()[0].cget("text")
rt.date_entry.set(date.today().isoformat())
rt.reset_form()
rt.on_date_changed()

popup = rt.date_entry.open_calendar()
shot("0_calendar", popup)
popup.shift(-1)
assert len({c.cget("bg") for c in popup.cells}) >= 3
popup.pick(monday - timedelta(days=7))
assert rt.date_entry.get() == (monday - timedelta(days=7)).isoformat()
rt.date_entry.today()

pt = app.plan_tab
app.notebook.select(pt)
pt.weekday = 5
pt.render_week()
pt.exercise_var.set("杠铃深蹲"); pt.sets_var.set("5"); pt.reps_var.set("5"); pt.weight_var.set("100")
pt.add_item()
pt.exercise_var.set("引体向上"); pt.sets_var.set("3"); pt.reps_var.set("10"); pt.weight_var.set("")
pt.add_item()
assert [i.exercise for i in pt.week[5]] == ["杠铃深蹲", "引体向上"]
pt.items_tree.selection_set("1")
pt.move_item(-1)
assert [i.exercise for i in pt.week[5]] == ["引体向上", "杠铃深蹲"]
assert "最近 4 周完成" in pt.week_summary.cget("text"), pt.week_summary.cget("text")
shot("5_plan")
pt._save_day([], weekday=5)

rt = app.record_tab
app.notebook.select(rt)
rt.exercise_var.set("杠铃卧推")
rt.on_exercise_changed()
rt.weight_var.set("80"); rt.reps_var.set("8"); rt.count_var.set("3"); rt.add_sets()
rt.weight_var.set("82.5"); rt.reps_var.set("6"); rt.add_sets()
shot("1_record")
rt.save()
assert rt.sets == [] and db.get_records(exercise="杠铃卧推")[0].max_weight == 82.5
assert app._toast.winfo_exists() and "新纪录" in app.status_var.get(), app.status_var.get()
shot("1_record_pr")

rt.exercise_var.set("引体向上")
rt.on_exercise_changed()
assert rt.weight_label.cget("text") == "附加重量 (kg)"
rt.weight_var.set("-10"); rt.reps_var.set("8"); rt.count_var.set("2"); rt.add_sets()
rt.weight_var.set("5"); rt.reps_var.set("5"); rt.add_sets()
shot("1_record_bodyweight")
rt.save()
saved = db.get_records(exercise="引体向上")[0]
assert saved.summary() == "自重-10kg×8×2组，自重+5kg×5", saved.summary()

app.notebook.select(app.history_tab)
shot("2_history")

bt = app.body_tab
bt.weight_var.set("72.8")
bt.save_weight()
app.notebook.select(bt)
shot("4_body")

ct = app.chart_tab
app.notebook.select(ct)
cases = [(ct.TREND, "最大重量", "杠铃划船"), (ct.TREND, "最大重量", "引体向上"), (ct.WEEKLY, None, None),
         (ct.DISTRIBUTION, None, None), (ct.BODY, None, None), (ct.ADHERENCE, None, None)]
for i, (chart_type, metric, exercise) in enumerate(cases):
    ct.type_var.set(chart_type)
    if metric:
        ct.metric_var.set(metric)
    if exercise:
        ct.exercise_var.set(exercise)
    ct.draw()
    shot(f"3_chart_{i}")
    widget = ct.canvas.get_tk_widget()
    fig_w, fig_h = ct.figure.get_size_inches() * ct.figure.dpi
    assert abs(fig_w - widget.winfo_width()) <= 2 and abs(fig_h - widget.winfo_height()) <= 2, \
        f"图表尺寸 {fig_w:.0f}x{fig_h:.0f} 与控件 {widget.winfo_width()}x{widget.winfo_height()} 不一致"

manager = ExerciseManager(app)
manager.tree.selection_set("杠铃划船")
manager.on_select()
manager.name_var.set("俯身杠铃划船")
manager.save_changes()
settle()
assert manager.tree.selection() == ("俯身杠铃划船",)
assert db.get_records(exercise="杠铃划船") == [] and db.get_records(exercise="俯身杠铃划船")
history = app.history_tab.tree
assert any(history.item(i, "values")[1] == "俯身杠铃划船" for i in history.get_children())
shot("6_exercise_manager", manager)
manager.destroy()

app.on_close()
print("OK", sorted(p.name for p in out.glob("*.png")))
