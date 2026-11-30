"""SQLite 数据存储层。

数据模型：
    exercises     动作（名称、部位、体重系数）
    records       一次动作训练记录（日期、动作、备注）
    sets          记录下的每一组（组号、次数、重量）
    body_weights  体重记录（每天至多一条）
    settings      个人设置（如身高、当前训练计划）
    plans         一周训练计划
    plan_items    计划中某个星期几安排的动作及目标组数/次数/重量（没有动作的日子即休息日）

自重动作（体重系数 > 0）的组重量表示“附加重量”：0 为纯自重，正数为负重，负数为助力。
统计时的有效负荷 = 体重 × 系数 + 附加重量。
"""
from __future__ import annotations

import sqlite3
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS exercises (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT '其他',
    bw_ratio REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS records (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    train_date  TEXT NOT NULL,
    exercise_id INTEGER NOT NULL REFERENCES exercises(id),
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS sets (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id INTEGER NOT NULL REFERENCES records(id) ON DELETE CASCADE,
    set_no    INTEGER NOT NULL,
    reps      INTEGER NOT NULL,
    weight    REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS body_weights (
    measure_date TEXT PRIMARY KEY,
    weight       REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plans (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS plan_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id     INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    weekday     INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    position    INTEGER NOT NULL,
    exercise_id INTEGER NOT NULL REFERENCES exercises(id),
    sets        INTEGER NOT NULL,
    reps        INTEGER NOT NULL,
    weight      REAL
);
CREATE INDEX IF NOT EXISTS idx_records_date ON records(train_date);
CREATE INDEX IF NOT EXISTS idx_plan_items_plan ON plan_items(plan_id, weekday, position);
CREATE INDEX IF NOT EXISTS idx_records_exercise ON records(exercise_id);
CREATE INDEX IF NOT EXISTS idx_sets_record ON sets(record_id);
"""

CATEGORIES = ["胸", "背", "腿", "肩", "手臂", "核心", "有氧", "其他"]

# (名称, 部位, 体重系数)；系数为每次动作实际移动的体重比例，取生物力学文献中的近似值
DEFAULT_EXERCISES = [
    ("杠铃卧推", "胸", 0), ("上斜哑铃卧推", "胸", 0), ("哑铃飞鸟", "胸", 0),
    ("双杠臂屈伸", "胸", 0.95), ("俯卧撑", "胸", 0.65),
    ("硬拉", "背", 0), ("引体向上", "背", 0.95), ("杠铃划船", "背", 0), ("高位下拉", "背", 0),
    ("杠铃深蹲", "腿", 0), ("腿举", "腿", 0), ("罗马尼亚硬拉", "腿", 0), ("保加利亚分腿蹲", "腿", 0),
    ("站姿杠铃推举", "肩", 0), ("哑铃侧平举", "肩", 0), ("面拉", "肩", 0),
    ("杠铃弯举", "手臂", 0), ("锤式弯举", "手臂", 0), ("绳索下压", "手臂", 0),
    ("卷腹", "核心", 0.3), ("悬垂举腿", "核心", 0.35), ("平板支撑", "核心", 0),
]

MAX_BW_RATIO = 1.5
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

# PRAGMA user_version：0 为引入版本管理之前的库；1 起为当前结构（含 bw_ratio）
SCHEMA_VERSION = 1

BACKUP_FORMAT = "gym-boy-backup"
BACKUP_VERSION = 1


def format_weight(value: float) -> str:
    """60.0 -> '60'，62.5 -> '62.5'。"""
    return f"{value:g}"


def describe_weight(weight: float, bodyweight: bool) -> str:
    """组重量的展示文字：普通动作 '60kg'，自重动作 '自重' / '自重+10kg' / '自重-20kg'。"""
    if not bodyweight:
        return f"{format_weight(weight)}kg"
    if weight == 0:
        return "自重"
    return f"自重{'+' if weight > 0 else ''}{format_weight(weight)}kg"


def estimate_1rm(weight: float, reps: int) -> float:
    """Epley 公式估算最大单次重量（1RM）。"""
    if weight <= 0 or reps <= 0:
        return 0.0
    if reps == 1:
        return weight
    return weight * (1 + reps / 30)


@dataclass(frozen=True)
class SetEntry:
    reps: int
    weight: float


@dataclass
class Record:
    id: int
    train_date: str
    exercise: str
    category: str
    note: str = ""
    sets: list[SetEntry] = field(default_factory=list)
    bw_ratio: float = 0.0
    body_weight: float | None = None

    @property
    def is_bodyweight(self) -> bool:
        return self.bw_ratio > 0

    def load(self, s: SetEntry) -> float:
        """一组的有效负荷（kg）。"""
        if not self.is_bodyweight:
            return s.weight
        return max(0.0, (self.body_weight or 0) * self.bw_ratio + s.weight)

    @property
    def set_count(self) -> int:
        return len(self.sets)

    @property
    def total_reps(self) -> int:
        return sum(s.reps for s in self.sets)

    @property
    def max_weight(self) -> float:
        value = max((self.load(s) for s in self.sets), default=0.0)
        # 体重 × 系数会产生多位小数，自重动作保留 1 位即可
        return round(value, 1) if self.is_bodyweight else value

    @property
    def volume(self) -> float:
        return sum(s.reps * self.load(s) for s in self.sets)

    @property
    def best_1rm(self) -> float:
        return max((estimate_1rm(self.load(s), s.reps) for s in self.sets), default=0.0)

    def summary(self) -> str:
        """把连续相同的组合并显示，例如 '60kg×10×3组，65kg×8'。"""
        parts: list[str] = []
        i = 0
        while i < len(self.sets):
            current = self.sets[i]
            j = i
            while j + 1 < len(self.sets) and self.sets[j + 1] == current:
                j += 1
            text = f"{describe_weight(current.weight, self.is_bodyweight)}×{current.reps}"
            if j > i:
                text += f"×{j - i + 1}组"
            parts.append(text)
            i = j + 1
        return "，".join(parts)


@dataclass(frozen=True)
class PlanItem:
    """计划中的一个动作；weight 为空表示不设目标重量，自重动作的 weight 为附加重量。"""
    exercise: str
    sets: int
    reps: int
    weight: float | None = None
    category: str = ""
    bw_ratio: float = 0.0

    def describe(self) -> str:
        """例如 '4组×8次 60kg'。"""
        text = f"{self.sets}组×{self.reps}次"
        if self.weight is not None:
            text += f" {describe_weight(self.weight, self.bw_ratio > 0)}"
        return text


def _validate_date(value: str) -> str:
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError:
        raise ValueError(f"日期“{value}”格式不正确，应为 YYYY-MM-DD") from None


def _validate_sets(sets: Iterable[SetEntry], bodyweight: bool) -> list[SetEntry]:
    result = []
    for i, s in enumerate(sets, 1):
        reps, weight = int(s.reps), float(s.weight)
        if reps <= 0:
            raise ValueError(f"第 {i} 组的次数必须大于 0")
        if weight < 0 and not bodyweight:
            raise ValueError(f"第 {i} 组的重量不能为负数（只有自重动作可以用负数表示助力）")
        result.append(SetEntry(reps, weight))
    if not result:
        raise ValueError("至少需要一组数据")
    return result


def _validate_plan_item(item: PlanItem, bodyweight: bool) -> PlanItem:
    sets, reps = int(item.sets), int(item.reps)
    if not 1 <= sets <= 50:
        raise ValueError(f"“{item.exercise}”的组数应在 1 ~ 50 之间")
    if not 1 <= reps <= 1000:
        raise ValueError(f"“{item.exercise}”的次数应在 1 ~ 1000 之间")
    weight = None if item.weight is None else float(item.weight)
    if weight is not None and not (-300 if bodyweight else 0) <= weight <= 1000:
        raise ValueError(f"“{item.exercise}”的目标重量超出范围" + ("" if bodyweight else "（不能为负数）"))
    return PlanItem(item.exercise, sets, reps, weight)


def _weight_on(history: list[tuple[str, float]], day: str) -> float | None:
    """当天或之前最近一次的体重；若训练早于第一次称重，则用第一次的体重。"""
    if not history:
        return None
    index = bisect_right([d for d, _ in history], day) - 1
    return history[max(index, 0)][1]


class Database:
    def __init__(self, path: str | Path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(str(path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._migrate()
        self.conn.executescript(SCHEMA)
        if not self.conn.execute("SELECT 1 FROM exercises LIMIT 1").fetchone():
            self.conn.executemany(
                "INSERT INTO exercises(name, category, bw_ratio) VALUES (?, ?, ?)", DEFAULT_EXERCISES
            )
        self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self.conn.commit()

    def schema_version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def _migrate(self) -> None:
        """按 PRAGMA user_version 依次升级；尚未编号的旧库视为 version 0。"""
        version = self.schema_version()
        if version >= SCHEMA_VERSION:
            return
        with self.conn:
            if version < 1:
                self._migrate_to_v1()
            self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _migrate_to_v1(self) -> None:
        """1.0 → 当前：exercises 增加 bw_ratio，并为常见自重动作写入默认系数。"""
        columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(exercises)")}
        if not columns or "bw_ratio" in columns:
            return
        self.conn.execute("ALTER TABLE exercises ADD COLUMN bw_ratio REAL NOT NULL DEFAULT 0")
        for name, category, ratio in DEFAULT_EXERCISES:
            if ratio:
                self.conn.execute(
                    "INSERT OR IGNORE INTO exercises(name, category) VALUES (?, ?)", (name, category)
                )
                self.conn.execute("UPDATE exercises SET bw_ratio = ? WHERE name = ?", (ratio, name))

    def close(self) -> None:
        self.conn.close()

    def backup_to(self, path: str | Path) -> None:
        """把整个数据库复制到 path（已存在则覆盖），程序运行中也可安全执行。"""
        dest = sqlite3.connect(str(path))
        try:
            self.conn.backup(dest)
        finally:
            dest.close()

    # ---------- 完整备份 / 恢复 ----------
    def dump(self) -> dict:
        """全部数据（动作、训练记录、身体数据、训练计划），可交给 restore() 原样恢复。"""
        active = self.active_plan_id()
        return {
            "format": BACKUP_FORMAT,
            "version": BACKUP_VERSION,
            "profile": {"height_cm": self.get_height()},
            "exercises": [{"name": n, "category": c, "bw_ratio": r} for n, c, r in self.exercise_details()],
            "body_weights": [{"date": d, "weight": w} for d, w in self.list_body_weights()],
            "records": [
                {"date": r.train_date, "exercise": r.exercise, "note": r.note,
                 "sets": [{"reps": s.reps, "weight": s.weight} for s in r.sets]}
                for r in reversed(self.get_records())
            ],
            "plans": [
                {"name": name, "active": plan_id == active,
                 "week": [[{"exercise": i.exercise, "sets": i.sets, "reps": i.reps, "weight": i.weight}
                           for i in items] for _, items in sorted(self.get_plan_week(plan_id).items())]}
                for plan_id, name in self.list_plans()
            ],
        }

    def restore(self, data: dict) -> int:
        """用 dump() 的结果整体替换现有全部数据，返回恢复的训练记录条数；数据有误时不做任何修改。"""
        if not isinstance(data, dict) or data.get("format") != BACKUP_FORMAT:
            raise ValueError("这不是 Gym Boy 的完整备份文件")
        if data.get("version", 0) > BACKUP_VERSION:
            raise ValueError("该备份来自更新版本的 Gym Boy，请先升级程序")
        try:
            with self.conn:
                for table in ("plan_items", "plans", "sets", "records", "body_weights", "settings", "exercises"):
                    self.conn.execute(f"DELETE FROM {table}")
                for e in data.get("exercises", []):
                    name, ratio = str(e["name"]).strip(), float(e.get("bw_ratio") or 0)
                    if not name or not 0 <= ratio <= MAX_BW_RATIO:
                        raise ValueError(f"动作“{name}”的名称或体重系数无效")
                    self.conn.execute("INSERT INTO exercises(name, category, bw_ratio) VALUES (?, ?, ?)",
                                      (name, e.get("category") or "其他", ratio))
                height = (data.get("profile") or {}).get("height_cm")
                if height is not None:
                    self._put_height(float(height))
                for b in data.get("body_weights", []):
                    self._put_body_weight(b["date"], float(b["weight"]))
                records = data.get("records", [])
                for r in records:
                    self._insert_record(r["date"], r["exercise"],
                                        [SetEntry(s["reps"], s["weight"]) for s in r["sets"]], r.get("note", ""))
                for p in data.get("plans", []):
                    plan_id = self.conn.execute("INSERT INTO plans(name) VALUES (?)",
                                                (self._plan_name(p["name"]),)).lastrowid
                    for weekday, items in enumerate(p["week"]):
                        self._put_plan_day(plan_id, weekday, [
                            PlanItem(i["exercise"], i["sets"], i["reps"], i.get("weight")) for i in items])
                    if p.get("active"):
                        self._put_setting("active_plan_id", str(plan_id))
        except (KeyError, TypeError, IndexError, sqlite3.IntegrityError) as e:
            raise ValueError(f"备份文件内容不完整或已损坏（{type(e).__name__}: {e}）") from None
        return len(records)

    # ---------- 动作 ----------
    def exercise_details(self) -> list[tuple[str, str, float]]:
        """全部动作 (名称, 部位, 体重系数)，按部位、名称排序。"""
        rows = self.conn.execute("SELECT name, category, bw_ratio FROM exercises").fetchall()
        order = {c: i for i, c in enumerate(CATEGORIES)}
        return sorted(
            ((r["name"], r["category"], r["bw_ratio"]) for r in rows),
            key=lambda x: (order.get(x[1], len(order)), x[0]),
        )

    def list_exercises(self) -> list[tuple[str, str]]:
        return [(name, category) for name, category, _ in self.exercise_details()]

    def exercises_with_records(self) -> list[str]:
        """有训练记录的动作：负重或自重动作在前，其次按训练次数从多到少。"""
        rows = self.conn.execute(
            """SELECT e.name FROM exercises e
               JOIN records r ON r.exercise_id = e.id
               JOIN sets s ON s.record_id = r.id
               GROUP BY e.id
               ORDER BY (MAX(s.weight) > 0 OR e.bw_ratio > 0) DESC, COUNT(DISTINCT r.id) DESC, e.name"""
        ).fetchall()
        return [r["name"] for r in rows]

    def exercise_category(self, name: str) -> str | None:
        row = self.conn.execute(
            "SELECT category FROM exercises WHERE name = ?", (name.strip(),)
        ).fetchone()
        return row["category"] if row else None

    def exercise_ratio(self, name: str) -> float:
        """动作的体重系数；不存在的动作视为 0（非自重动作）。"""
        row = self.conn.execute(
            "SELECT bw_ratio FROM exercises WHERE name = ?", (name.strip(),)
        ).fetchone()
        return row["bw_ratio"] if row else 0.0

    def add_exercise(self, name: str, category: str = "其他", bw_ratio: float = 0.0) -> None:
        """新增动作；若已存在则更新其部位和体重系数。"""
        name = name.strip()
        if not name:
            raise ValueError("动作名称不能为空")
        if not 0 <= bw_ratio <= MAX_BW_RATIO:
            raise ValueError(f"体重系数应在 0 ~ {MAX_BW_RATIO:g} 之间")
        with self.conn:
            self.conn.execute(
                """INSERT INTO exercises(name, category, bw_ratio) VALUES (?, ?, ?)
                   ON CONFLICT(name) DO UPDATE SET category = excluded.category,
                                                   bw_ratio = excluded.bw_ratio""",
                (name, category or "其他", bw_ratio),
            )

    def exercise_record_counts(self) -> dict[str, int]:
        """每个动作的训练记录条数（没有记录的动作不出现）。"""
        return {r["name"]: r["n"] for r in self.conn.execute(
            """SELECT e.name, COUNT(*) AS n FROM records r
               JOIN exercises e ON e.id = r.exercise_id GROUP BY e.id""")}

    def update_exercise(self, name: str, new_name: str, category: str, bw_ratio: float,
                        merge: bool = False) -> None:
        """修改动作的名称、部位和体重系数，历史记录与训练计划随之更新。

        若新名称已被另一个动作占用：merge=False 时报错；merge=True 时把原动作的记录和计划
        并入该动作并删除原动作，保留目标动作的部位和体重系数。
        """
        name, new_name = name.strip(), new_name.strip()
        if not new_name:
            raise ValueError("动作名称不能为空")
        if not 0 <= bw_ratio <= MAX_BW_RATIO:
            raise ValueError(f"体重系数应在 0 ~ {MAX_BW_RATIO:g} 之间")
        source = self.conn.execute("SELECT id FROM exercises WHERE name = ?", (name,)).fetchone()
        if not source:
            raise ValueError(f"动作“{name}”不存在")
        target = self.conn.execute("SELECT id FROM exercises WHERE name = ?", (new_name,)).fetchone()
        with self.conn:
            if target and target["id"] != source["id"]:
                if not merge:
                    raise ValueError(f"已存在名为“{new_name}”的动作")
                for table in ("records", "plan_items"):
                    self.conn.execute(f"UPDATE {table} SET exercise_id = ? WHERE exercise_id = ?",
                                      (target["id"], source["id"]))
                self.conn.execute("DELETE FROM exercises WHERE id = ?", (source["id"],))
            else:
                self.conn.execute(
                    "UPDATE exercises SET name = ?, category = ?, bw_ratio = ? WHERE id = ?",
                    (new_name, category or "其他", bw_ratio, source["id"]),
                )

    def delete_exercise(self, name: str) -> None:
        row = self.conn.execute(
            """SELECT COUNT(r.id) AS n FROM exercises e
               LEFT JOIN records r ON r.exercise_id = e.id WHERE e.name = ?""",
            (name,),
        ).fetchone()
        if row["n"]:
            raise ValueError(f"“{name}”已有 {row['n']} 条训练记录，无法删除")
        plans = [r["name"] for r in self.conn.execute(
            """SELECT DISTINCT p.name FROM plan_items i JOIN plans p ON p.id = i.plan_id
               JOIN exercises e ON e.id = i.exercise_id WHERE e.name = ? ORDER BY p.id""", (name,))]
        if plans:
            raise ValueError(f"“{name}”已安排在训练计划“{'、'.join(plans)}”中，请先从计划中移除")
        with self.conn:
            self.conn.execute("DELETE FROM exercises WHERE name = ?", (name,))

    def _exercise_id(self, name: str, category: str | None) -> tuple[int, float]:
        """返回 (动作 ID, 体重系数)，动作不存在时自动创建。"""
        row = self.conn.execute(
            "SELECT id, category, bw_ratio FROM exercises WHERE name = ?", (name,)
        ).fetchone()
        if row:
            if category and category != row["category"]:
                self.conn.execute(
                    "UPDATE exercises SET category = ? WHERE id = ?", (category, row["id"])
                )
            return row["id"], row["bw_ratio"]
        cur = self.conn.execute(
            "INSERT INTO exercises(name, category) VALUES (?, ?)", (name, category or "其他")
        )
        return cur.lastrowid, 0.0

    # ---------- 训练记录 ----------
    def save_record(
        self,
        train_date: str,
        exercise: str,
        sets: Iterable[SetEntry],
        note: str = "",
        category: str | None = None,
        record_id: int | None = None,
    ) -> int:
        """新增（record_id 为空）或覆盖更新一条训练记录，返回记录 ID。"""
        train_date = _validate_date(train_date)
        exercise = exercise.strip()
        if not exercise:
            raise ValueError("动作名称不能为空")
        with self.conn:
            ex_id, ratio = self._exercise_id(exercise, category)
            sets = _validate_sets(sets, bodyweight=ratio > 0)
            if record_id is None:
                cur = self.conn.execute(
                    "INSERT INTO records(train_date, exercise_id, note) VALUES (?, ?, ?)",
                    (train_date, ex_id, note),
                )
                record_id = cur.lastrowid
            else:
                cur = self.conn.execute(
                    "UPDATE records SET train_date = ?, exercise_id = ?, note = ? WHERE id = ?",
                    (train_date, ex_id, note, record_id),
                )
                if cur.rowcount == 0:
                    raise ValueError(f"记录 #{record_id} 不存在")
                self.conn.execute("DELETE FROM sets WHERE record_id = ?", (record_id,))
            self.conn.executemany(
                "INSERT INTO sets(record_id, set_no, reps, weight) VALUES (?, ?, ?, ?)",
                [(record_id, i, s.reps, s.weight) for i, s in enumerate(sets, 1)],
            )
        return record_id

    def _insert_record(self, train_date: str, exercise: str, sets: Iterable[SetEntry],
                       note: str = "", category: str | None = None) -> int:
        """插入一条记录（动作不存在时自动创建），由调用方负责提交事务。"""
        train_date = _validate_date(train_date)
        exercise = str(exercise).strip()
        if not exercise:
            raise ValueError("动作名称不能为空")
        ex_id, ratio = self._exercise_id(exercise, category)
        sets = _validate_sets(sets, bodyweight=ratio > 0)
        record_id = self.conn.execute(
            "INSERT INTO records(train_date, exercise_id, note) VALUES (?, ?, ?)", (train_date, ex_id, note)
        ).lastrowid
        self.conn.executemany(
            "INSERT INTO sets(record_id, set_no, reps, weight) VALUES (?, ?, ?, ?)",
            [(record_id, i, s.reps, s.weight) for i, s in enumerate(sets, 1)],
        )
        return record_id

    @staticmethod
    def _record_fingerprint(train_date: str, exercise: str, sets: Iterable[SetEntry]) -> tuple:
        """用于去重的指纹：日期 + 动作 + 各组次数/重量（忽略备注与记录 ID）。"""
        return (
            _validate_date(train_date),
            str(exercise).strip(),
            tuple((int(s.reps), float(s.weight)) for s in sets),
        )

    def import_records(self, items: Iterable[dict], *, skip_duplicates: bool = False) -> tuple[int, int]:
        """批量导入，items 中每项包含 train_date / exercise / category / note / sets。

        返回 (新导入条数, 因重复跳过的条数)。skip_duplicates=True 时，与库中或本批
        已导入记录在“日期 + 动作 + 各组数据”上完全相同的条目会被跳过。
        """
        items = list(items)
        seen: set[tuple] = set()
        if skip_duplicates and items:
            dates = {_validate_date(i["train_date"]) for i in items}
            for r in self.get_records(start=min(dates), end=max(dates)):
                seen.add(self._record_fingerprint(r.train_date, r.exercise, r.sets))
        imported = skipped = 0
        with self.conn:
            for item in items:
                sets = item["sets"]
                if skip_duplicates:
                    key = self._record_fingerprint(item["train_date"], item["exercise"], sets)
                    if key in seen:
                        skipped += 1
                        continue
                    seen.add(key)
                self._insert_record(item["train_date"], item["exercise"], sets,
                                    item.get("note", ""), item.get("category") or None)
                imported += 1
        return imported, skipped

    def delete_record(self, record_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM records WHERE id = ?", (record_id,))

    def get_record(self, record_id: int) -> Record | None:
        records = self.get_records(record_id=record_id)
        return records[0] if records else None

    def get_records(
        self,
        exercise: str | None = None,
        start: str | None = None,
        end: str | None = None,
        record_id: int | None = None,
    ) -> list[Record]:
        """按条件查询记录（日期区间为闭区间），按日期倒序返回。"""
        where, params = [], []
        if exercise:
            where.append("e.name = ?")
            params.append(exercise)
        if start:
            where.append("r.train_date >= ?")
            params.append(start)
        if end:
            where.append("r.train_date <= ?")
            params.append(end)
        if record_id is not None:
            where.append("r.id = ?")
            params.append(record_id)
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        base = "FROM records r JOIN exercises e ON e.id = r.exercise_id " + clause

        records: dict[int, Record] = {}
        for row in self.conn.execute(
            f"SELECT r.id, r.train_date, r.note, e.name, e.category, e.bw_ratio {base} "
            "ORDER BY r.train_date DESC, r.id DESC",
            params,
        ):
            records[row["id"]] = Record(
                row["id"], row["train_date"], row["name"], row["category"], row["note"],
                bw_ratio=row["bw_ratio"],
            )
        for row in self.conn.execute(
            f"SELECT s.record_id, s.reps, s.weight FROM sets s "
            f"JOIN records r ON r.id = s.record_id JOIN exercises e ON e.id = r.exercise_id "
            f"{clause} ORDER BY s.record_id, s.set_no",
            params,
        ):
            records[row["record_id"]].sets.append(SetEntry(row["reps"], row["weight"]))

        if any(r.is_bodyweight for r in records.values()):
            history = self.list_body_weights()
            for r in records.values():
                if r.is_bodyweight:
                    r.body_weight = _weight_on(history, r.train_date)
        return list(records.values())

    def last_record(
        self, exercise: str, before: str | None = None, exclude_id: int | None = None
    ) -> Record | None:
        """某动作在指定日期之前（不含当天）的最近一次记录。"""
        sql = """SELECT r.id FROM records r JOIN exercises e ON e.id = r.exercise_id
                 WHERE e.name = ?"""
        params: list = [exercise]
        if before:
            sql += " AND r.train_date < ?"
            params.append(before)
        if exclude_id is not None:
            sql += " AND r.id <> ?"
            params.append(exclude_id)
        row = self.conn.execute(
            sql + " ORDER BY r.train_date DESC, r.id DESC LIMIT 1", params
        ).fetchone()
        return self.get_record(row["id"]) if row else None

    # ---------- 身体数据 ----------
    def set_body_weight(self, measure_date: str, weight: float) -> None:
        """记录某天的体重，同一天重复记录会覆盖。"""
        with self.conn:
            self._put_body_weight(measure_date, weight)

    def _put_body_weight(self, measure_date: str, weight: float) -> None:
        measure_date = _validate_date(measure_date)
        if not 20 <= weight <= 400:
            raise ValueError("体重应在 20 ~ 400 kg 之间")
        self.conn.execute(
            """INSERT INTO body_weights(measure_date, weight) VALUES (?, ?)
               ON CONFLICT(measure_date) DO UPDATE SET weight = excluded.weight""",
            (measure_date, weight),
        )

    def delete_body_weight(self, measure_date: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM body_weights WHERE measure_date = ?", (measure_date,))

    def list_body_weights(self) -> list[tuple[str, float]]:
        """全部体重记录 (日期, 体重)，按日期升序。"""
        return [
            (r["measure_date"], r["weight"])
            for r in self.conn.execute(
                "SELECT measure_date, weight FROM body_weights ORDER BY measure_date"
            )
        ]

    def body_weight_on(self, day: str) -> float | None:
        return _weight_on(self.list_body_weights(), day)

    def get_height(self) -> float | None:
        row = self.conn.execute("SELECT value FROM settings WHERE key = 'height_cm'").fetchone()
        return float(row["value"]) if row else None

    def set_height(self, height_cm: float) -> None:
        with self.conn:
            self._put_height(height_cm)

    def _put_height(self, height_cm: float) -> None:
        if not 100 <= height_cm <= 250:
            raise ValueError("身高应在 100 ~ 250 cm 之间")
        self._put_setting("height_cm", str(height_cm))

    def _put_setting(self, key: str, value: str | None) -> None:
        """写入设置项（value 为 None 时删除），由调用方负责提交事务。"""
        if value is None:
            self.conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        else:
            self.conn.execute(
                """INSERT INTO settings(key, value) VALUES (?, ?)
                   ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
                (key, value),
            )

    # ---------- 训练计划 ----------
    def list_plans(self) -> list[tuple[int, str]]:
        return [(r["id"], r["name"]) for r in self.conn.execute("SELECT id, name FROM plans ORDER BY id")]

    def _plan_name(self, name: str, exclude_id: int | None = None) -> str:
        name = name.strip()
        if not name:
            raise ValueError("计划名称不能为空")
        row = self.conn.execute("SELECT id FROM plans WHERE name = ?", (name,)).fetchone()
        if row and row["id"] != exclude_id:
            raise ValueError(f"已存在名为“{name}”的计划")
        return name

    def create_plan(self, name: str, copy_from: int | None = None) -> int:
        """新建计划（可复制已有计划的全部安排）；若还没有当前计划，新计划自动成为当前计划。"""
        name = self._plan_name(name)
        with self.conn:
            plan_id = self.conn.execute("INSERT INTO plans(name) VALUES (?)", (name,)).lastrowid
            if copy_from is not None:
                self.conn.execute(
                    """INSERT INTO plan_items(plan_id, weekday, position, exercise_id, sets, reps, weight)
                       SELECT ?, weekday, position, exercise_id, sets, reps, weight
                       FROM plan_items WHERE plan_id = ?""",
                    (plan_id, copy_from),
                )
            if self.active_plan_id() is None:
                self._put_setting("active_plan_id", str(plan_id))
        return plan_id

    def rename_plan(self, plan_id: int, name: str) -> None:
        name = self._plan_name(name, exclude_id=plan_id)
        with self.conn:
            self.conn.execute("UPDATE plans SET name = ? WHERE id = ?", (name, plan_id))

    def delete_plan(self, plan_id: int) -> None:
        with self.conn:
            if self.active_plan_id() == plan_id:
                self._put_setting("active_plan_id", None)
            self.conn.execute("DELETE FROM plans WHERE id = ?", (plan_id,))

    def active_plan_id(self) -> int | None:
        row = self.conn.execute(
            """SELECT p.id FROM settings s JOIN plans p ON CAST(s.value AS INTEGER) = p.id
               WHERE s.key = 'active_plan_id'"""
        ).fetchone()
        return row["id"] if row else None

    def set_active_plan(self, plan_id: int | None) -> None:
        with self.conn:
            self._put_setting("active_plan_id", None if plan_id is None else str(plan_id))

    def plan_name(self, plan_id: int) -> str | None:
        row = self.conn.execute("SELECT name FROM plans WHERE id = ?", (plan_id,)).fetchone()
        return row["name"] if row else None

    def get_plan_week(self, plan_id: int) -> dict[int, list[PlanItem]]:
        """计划的一周安排：星期几（0 = 周一）-> 按顺序排列的动作，休息日为空列表。"""
        week: dict[int, list[PlanItem]] = {d: [] for d in range(7)}
        for row in self.conn.execute(
            """SELECT i.weekday, e.name, e.category, e.bw_ratio, i.sets, i.reps, i.weight
               FROM plan_items i JOIN exercises e ON e.id = i.exercise_id
               WHERE i.plan_id = ? ORDER BY i.weekday, i.position""",
            (plan_id,),
        ):
            week[row["weekday"]].append(PlanItem(row["name"], row["sets"], row["reps"], row["weight"],
                                                 row["category"], row["bw_ratio"]))
        return week

    def set_plan_day(self, plan_id: int, weekday: int, items: Iterable[PlanItem]) -> None:
        """整体替换计划中某个星期几的动作安排；传入空列表即设为休息日。"""
        with self.conn:
            self._put_plan_day(plan_id, weekday, items)

    def _put_plan_day(self, plan_id: int, weekday: int, items: Iterable[PlanItem]) -> None:
        if not 0 <= weekday <= 6:
            raise ValueError("星期应在 0（周一）~ 6（周日）之间")
        if self.plan_name(plan_id) is None:
            raise ValueError("训练计划不存在")
        rows = []
        for position, item in enumerate(items, 1):
            row = self.conn.execute(
                "SELECT id, bw_ratio FROM exercises WHERE name = ?", (item.exercise.strip(),)
            ).fetchone()
            if not row:
                raise ValueError(f"动作“{item.exercise}”不存在，请先通过“工具 → 管理动作…”添加")
            item = _validate_plan_item(item, bodyweight=row["bw_ratio"] > 0)
            rows.append((plan_id, weekday, position, row["id"], item.sets, item.reps, item.weight))
        self.conn.execute("DELETE FROM plan_items WHERE plan_id = ? AND weekday = ?", (plan_id, weekday))
        self.conn.executemany(
            """INSERT INTO plan_items(plan_id, weekday, position, exercise_id, sets, reps, weight)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            rows,
        )

    def active_plan_week(self) -> tuple[str, dict[int, list[PlanItem]]] | None:
        """当前计划的 (名称, 一周安排)；未设置当前计划时返回 None。"""
        plan_id = self.active_plan_id()
        if plan_id is None:
            return None
        return self.plan_name(plan_id), self.get_plan_week(plan_id)

    def first_train_date(self) -> str | None:
        return self.conn.execute("SELECT MIN(train_date) FROM records").fetchone()[0]

    def exercises_by_date(self, start: str, end: str) -> dict[str, list[str]]:
        """日期区间（闭区间）内每天训练过的动作名称，按录入顺序去重。"""
        result: dict[str, list[str]] = {}
        for row in self.conn.execute(
            """SELECT r.train_date, e.name FROM records r JOIN exercises e ON e.id = r.exercise_id
               WHERE r.train_date BETWEEN ? AND ? ORDER BY r.train_date, r.id""",
            (start, end),
        ):
            names = result.setdefault(row["train_date"], [])
            if row["name"] not in names:
                names.append(row["name"])
        return result
