"""生成演示用的训练数据（写入独立的 demo 数据库，不影响真实数据）。"""
from __future__ import annotations

import random
from datetime import date, timedelta

from .db import Database, PlanItem, SetEntry

# 训练日 -> [(动作, 部位, 起始重量, 每周增重, 次数, 组数)]
# 自重动作的重量为附加重量：引体向上从弹力带助力 15kg 逐步过渡到负重
PROGRAM = {
    0: [("杠铃卧推", "胸", 50, 1.25, 8, 4), ("站姿杠铃推举", "肩", 30, 0.6, 8, 3),
        ("哑铃侧平举", "肩", 7, 0.15, 12, 3), ("绳索下压", "手臂", 20, 0.5, 12, 3)],
    2: [("硬拉", "背", 80, 2.5, 5, 3), ("引体向上", "背", -15, 1.25, 8, 4),
        ("杠铃划船", "背", 45, 1.0, 10, 3), ("杠铃弯举", "手臂", 20, 0.5, 10, 3)],
    4: [("杠铃深蹲", "腿", 60, 2.0, 6, 4), ("腿举", "腿", 120, 3.0, 12, 3),
        ("罗马尼亚硬拉", "腿", 50, 1.25, 10, 3), ("悬垂举腿", "核心", 0, 0, 12, 3)],
}


def populate(db: Database, weeks: int = 16, seed: int = 7) -> int:
    rng = random.Random(seed)
    start = date.today() - timedelta(weeks=weeks)
    start -= timedelta(days=start.weekday())
    db.set_height(176)
    items = []
    for week in range(weeks):
        weigh_day = start + timedelta(weeks=week)
        if weigh_day <= date.today():
            db.set_body_weight(weigh_day.isoformat(), round(76 - 0.2 * week + rng.uniform(-0.4, 0.4), 1))
        for weekday, plan in PROGRAM.items():
            if rng.random() < 0.1:  # 偶尔缺勤
                continue
            day = start + timedelta(weeks=week, days=weekday)
            if day > date.today():
                continue
            for name, category, base, step, reps, count in plan:
                noise = rng.choice([-2.5, 0, 0, 2.5]) if step else 0
                weight = round((base + step * week + noise) / 2.5) * 2.5
                sets = [SetEntry(max(1, reps - (i == count - 1) * rng.randint(0, 2)), weight)
                        for i in range(count)]
                items.append({"train_date": day.isoformat(), "exercise": name,
                              "category": category, "note": "", "sets": sets})
    count, _ = db.import_records(items)

    plan_id = db.create_plan("推拉腿三分化")
    for weekday, plan in PROGRAM.items():
        db.set_plan_day(plan_id, weekday, [
            PlanItem(name, sets, reps, round((base + step * weeks) / 2.5) * 2.5 if step else None)
            for name, _, base, step, reps, sets in plan])
    return count
