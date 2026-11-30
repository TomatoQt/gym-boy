"""图表与统计所需的数据计算（与界面无关，便于测试）。"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from .db import Database, PlanItem, Record, describe_weight, format_weight

# 指标名 -> (Record 属性, 同一天多条记录的合并方式, 单位)
METRICS: dict[str, tuple[str, callable, str]] = {
    "最大重量": ("max_weight", max, "kg"),
    "估算1RM": ("best_1rm", max, "kg"),
    "训练容量": ("volume", sum, "kg"),
    "总次数": ("total_reps", sum, "次"),
    "组数": ("set_count", sum, "组"),
}


def exercise_series(records: list[Record], metric: str) -> tuple[list[date], list[float]]:
    """单个动作按日期聚合的指标序列（按日期升序）。"""
    attr, combine, _ = METRICS[metric]
    by_date: dict[str, list[float]] = defaultdict(list)
    for r in records:
        by_date[r.train_date].append(getattr(r, attr))
    days = sorted(by_date)
    return [date.fromisoformat(d) for d in days], [float(combine(by_date[d])) for d in days]


def linear_trend(dates: list[date], values: list[float]) -> tuple[list[float], float] | None:
    """最小二乘拟合直线，返回 (拟合值, 每周变化量)；数据不足时返回 None。"""
    if len(dates) < 3:
        return None
    xs = [d.toordinal() for d in dates]
    n = len(xs)
    mean_x, mean_y = sum(xs) / n, sum(values) / n
    denom = sum((x - mean_x) ** 2 for x in xs)
    if denom == 0:
        return None
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, values)) / denom
    intercept = mean_y - slope * mean_x
    return [slope * x + intercept for x in xs], slope * 7


def bmi(weight_kg: float, height_cm: float) -> float:
    return weight_kg / (height_cm / 100) ** 2


# 中国成人标准（WS/T 428-2013）：(下限, 分类)
BMI_LEVELS = [(28.0, "肥胖"), (24.0, "超重"), (18.5, "正常"), (0.0, "偏瘦")]


def bmi_category(value: float) -> str:
    return next(label for low, label in BMI_LEVELS if value >= low)


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def weekly_volume(records: list[Record]) -> tuple[list[date], dict[str, list[float]]]:
    """按周（周一为起点）、按部位汇总训练容量；中间没有训练的周补 0。"""
    if not records:
        return [], {}
    totals: dict[tuple[date, str], float] = defaultdict(float)
    for r in records:
        totals[(week_start(date.fromisoformat(r.train_date)), r.category)] += r.volume
    first = min(w for w, _ in totals)
    last = max(w for w, _ in totals)
    weeks = [first + timedelta(weeks=i) for i in range((last - first).days // 7 + 1)]
    categories = sorted({c for _, c in totals})
    return weeks, {c: [totals.get((w, c), 0.0) for w in weeks] for c in categories}


def sets_by_category(records: list[Record]) -> dict[str, int]:
    result: dict[str, int] = defaultdict(int)
    for r in records:
        result[r.category] += r.set_count
    return dict(sorted(result.items(), key=lambda x: -x[1]))


def sets_by_exercise(records: list[Record]) -> dict[str, int]:
    result: dict[str, int] = defaultdict(int)
    for r in records:
        result[r.exercise] += r.set_count
    return dict(sorted(result.items(), key=lambda x: -x[1]))


def personal_bests(records: list[Record]) -> list[dict]:
    """每个动作的个人最佳与训练概况，按最近训练日期倒序。"""
    groups: dict[str, list[Record]] = defaultdict(list)
    for r in records:
        groups[r.exercise].append(r)
    result = []
    for name, recs in groups.items():
        dates = [r.train_date for r in recs]
        result.append({
            "exercise": name,
            "category": recs[0].category,
            "sessions": len({r.train_date for r in recs}),
            "first_date": min(dates),
            "last_date": max(dates),
            "max_weight": max(r.max_weight for r in recs),
            "best_1rm": max(r.best_1rm for r in recs),
            "max_volume": max(r.volume for r in recs),
            "total_volume": sum(r.volume for r in recs),
        })
    result.sort(key=lambda b: (b["last_date"], b["exercise"]), reverse=True)
    return result


# 破纪录比较的指标：(Record 属性, 名称, 单位)
PR_METRICS = [("max_weight", "最大重量", "kg"), ("best_1rm", "估算1RM", "kg"), ("volume", "单次训练容量", "kg")]

OVERLOAD_STEP = 2.5


def suggest_overload(
    record: Record,
    *,
    target_reps: int | None = None,
    target_sets: int | None = None,
    target_weight: float | None = None,
    step: float = OVERLOAD_STEP,
) -> float | None:
    """上次训练已达标时，建议下次使用的重量（自重动作为附加重量）；未达标返回 None。

    - 有计划目标：完成不少于目标组数，且这些组次数 ≥ 目标次数、重量 ≥ 目标重量（目标重量为空时各组重量须一致）。
    - 无计划目标：至少 2 组、各组重量相同，且每组次数都不低于第一组（没有掉次数）。
    """
    sets = record.sets
    if not sets:
        return None
    if target_reps is not None or target_sets is not None or target_weight is not None:
        need_sets = target_sets or len(sets)
        need_reps = target_reps if target_reps is not None else 1
        if target_weight is None:
            if len({s.weight for s in sets}) != 1:
                return None
            base = sets[0].weight
            qualifying = [s for s in sets if s.reps >= need_reps]
        else:
            base = target_weight
            qualifying = [s for s in sets if s.weight + 1e-9 >= target_weight and s.reps >= need_reps]
        if len(qualifying) < need_sets:
            return None
        return base + step
    if len(sets) < 2:
        return None
    if len({s.weight for s in sets}) != 1:
        return None
    if any(s.reps < sets[0].reps for s in sets):
        return None
    return sets[0].weight + step


def overload_message(record: Record, suggested: float) -> str:
    """渐进超负荷建议的展示文字。"""
    current = describe_weight(record.sets[0].weight, record.is_bodyweight)
    nxt = describe_weight(suggested, record.is_bodyweight)
    return f"建议渐进超负荷：上次已达标（{current}），本次可试 {nxt}（+{format_weight(OVERLOAD_STEP)} kg）。"


def new_records(record: Record, history: list[Record]) -> list[tuple[str, float, float, str]]:
    """record 刷新了哪些个人纪录：[(指标名, 新值, 原纪录, 单位)]。

    只和同一动作在它之前（日期更早，或同一天更早录入）的记录比较；之前没有记录时不算破纪录。
    """
    key = (record.train_date, record.id)
    earlier = [r for r in history if r.exercise == record.exercise and (r.train_date, r.id) < key]
    if not earlier:
        return []
    result = []
    for attr, label, unit in PR_METRICS:
        value, best = getattr(record, attr), max(getattr(r, attr) for r in earlier)
        if value > best + 1e-9:
            result.append((label, value, best, unit))
    return result


def plan_adherence(week_plan: dict[int, list[PlanItem]], trained: dict[str, list[str]],
                   start: date, end: date) -> list[dict]:
    """按周（周一为起点）统计 start ~ end（闭区间）内计划的执行情况。

    每周包含：planned_days 计划训练天数、done_days 其中有训练记录的天数、
    planned_items 计划动作数、done_items 其中当天练了同名动作的个数、extra_days 休息日仍训练的天数。
    """
    weeks: dict[date, dict] = {}
    day = start
    while day <= end:
        monday = week_start(day)
        w = weeks.setdefault(monday, {"week": monday, "planned_days": 0, "done_days": 0,
                                      "planned_items": 0, "done_items": 0, "extra_days": 0})
        names = set(trained.get(day.isoformat(), []))
        planned = {i.exercise for i in week_plan[day.weekday()]}
        if planned:
            w["planned_days"] += 1
            w["done_days"] += bool(names)
            w["planned_items"] += len(planned)
            w["done_items"] += len(planned & names)
        elif names:
            w["extra_days"] += 1
        day += timedelta(days=1)
    return list(weeks.values())


def adherence_totals(weeks: list[dict]) -> dict[str, int]:
    keys = ("planned_days", "done_days", "planned_items", "done_items", "extra_days")
    return {k: sum(w[k] for w in weeks) for k in keys}


def active_plan_adherence(db: Database, since: date | None = None,
                          today: date | None = None) -> tuple[str, list[dict]] | None:
    """当前计划从 since（不早于第一次训练）到今天的逐周执行情况，返回 (计划名, 每周统计)。

    统一按当前计划的安排回看历史；今天若还没训练则不计入，避免把“还没去练”算作缺勤。
    没有当前计划或没有任何训练记录时返回 None。
    """
    planned, first = db.active_plan_week(), db.first_train_date()
    if planned is None or first is None:
        return None
    today = today or date.today()
    begin = date.fromisoformat(first)
    if since and since > begin:
        begin = since
    trained = db.exercises_by_date(begin.isoformat(), today.isoformat())
    end = today if today.isoformat() in trained else today - timedelta(days=1)
    return planned[0], plan_adherence(planned[1], trained, begin, end)
