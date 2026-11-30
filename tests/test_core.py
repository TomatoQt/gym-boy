import json
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

from gym_boy import analysis, backup, config, exporter
from gym_boy.db import SCHEMA_VERSION, Database, PlanItem, SetEntry, estimate_1rm
from gym_boy.demo import populate


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")

    def tearDown(self):
        self.db.close()

    def test_save_and_query_record(self):
        rid = self.db.save_record("2026-11-01", "杠铃卧推",
                                  [SetEntry(10, 60), SetEntry(10, 60), SetEntry(8, 65)], "状态不错")
        record = self.db.get_record(rid)
        self.assertEqual(record.set_count, 3)
        self.assertEqual(record.total_reps, 28)
        self.assertEqual(record.max_weight, 65)
        self.assertEqual(record.volume, 60 * 20 + 65 * 8)
        self.assertEqual(record.category, "胸")
        self.assertEqual(record.summary(), "60kg×10×2组，65kg×8")

    def test_update_replaces_sets(self):
        rid = self.db.save_record("2026-11-01", "硬拉", [SetEntry(5, 100)] * 3)
        self.db.save_record("2026-11-02", "硬拉", [SetEntry(3, 120)], record_id=rid)
        record = self.db.get_record(rid)
        self.assertEqual(record.train_date, "2026-11-02")
        self.assertEqual(record.sets, [SetEntry(3, 120)])

    def test_new_exercise_created_with_category(self):
        self.db.save_record("2026-11-01", "壶铃摇摆", [SetEntry(15, 16)], category="核心")
        self.assertEqual(self.db.exercise_category("壶铃摇摆"), "核心")

    def test_validation(self):
        with self.assertRaises(ValueError):
            self.db.save_record("2026/11/01", "硬拉", [SetEntry(5, 100)])
        with self.assertRaises(ValueError):
            self.db.save_record("2026-11-01", "硬拉", [])
        with self.assertRaises(ValueError):
            self.db.save_record("2026-11-01", "硬拉", [SetEntry(0, 100)])

    def test_filters_and_last_record(self):
        self.db.save_record("2026-11-01", "杠铃深蹲", [SetEntry(5, 100)])
        self.db.save_record("2026-11-05", "杠铃深蹲", [SetEntry(5, 105)])
        self.db.save_record("2026-11-05", "硬拉", [SetEntry(5, 140)])
        self.assertEqual(len(self.db.get_records(start="2026-11-05", end="2026-11-05")), 2)
        self.assertEqual(len(self.db.get_records(exercise="杠铃深蹲")), 2)
        self.assertEqual(self.db.last_record("杠铃深蹲", before="2026-11-05").max_weight, 100)

    def test_delete_exercise_with_records_is_blocked(self):
        self.db.save_record("2026-11-01", "硬拉", [SetEntry(5, 100)])
        with self.assertRaises(ValueError):
            self.db.delete_exercise("硬拉")
        self.db.delete_exercise("面拉")
        self.assertIsNone(self.db.exercise_category("面拉"))

    def test_rename_exercise_updates_history_and_plan(self):
        self.db.add_exercise("水平后拉", "背")
        self.db.save_record("2026-09-07", "水平后拉", [SetEntry(12, 40)])
        plan = self.db.create_plan("计划")
        self.db.set_plan_day(plan, 0, [PlanItem("水平后拉", 3, 12)])
        self.db.update_exercise("水平后拉", "坐姿水平后拉", "背", 0)
        self.assertEqual(self.db.get_records()[0].exercise, "坐姿水平后拉")
        self.assertEqual(self.db.get_plan_week(plan)[0][0].exercise, "坐姿水平后拉")
        self.assertIsNone(self.db.exercise_category("水平后拉"))
        self.assertEqual(self.db.last_record("坐姿水平后拉").max_weight, 40)

    def test_rename_to_existing_requires_merge(self):
        self.db.add_exercise("水平后拉", "背")
        self.db.add_exercise("坐姿水平后拉", "背")
        self.db.save_record("2026-09-07", "水平后拉", [SetEntry(12, 40)])
        self.db.save_record("2026-09-10", "坐姿水平后拉", [SetEntry(10, 45)])
        with self.assertRaises(ValueError):
            self.db.update_exercise("水平后拉", "坐姿水平后拉", "背", 0)
        self.db.update_exercise("水平后拉", "坐姿水平后拉", "背", 0, merge=True)
        self.assertEqual(len(self.db.get_records(exercise="坐姿水平后拉")), 2)
        self.assertIsNone(self.db.exercise_category("水平后拉"))
        self.assertEqual(self.db.exercise_record_counts(), {"坐姿水平后拉": 2})

    def test_delete_record_cascades_sets(self):
        rid = self.db.save_record("2026-11-01", "硬拉", [SetEntry(5, 100)])
        self.db.delete_record(rid)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM sets").fetchone()[0], 0)

    def test_fresh_database_sets_schema_version(self):
        self.assertEqual(self.db.schema_version(), SCHEMA_VERSION)

    def test_import_skips_duplicates(self):
        sets = [SetEntry(10, 60), SetEntry(8, 65)]
        item = {"train_date": "2026-11-01", "exercise": "杠铃卧推", "category": "胸", "note": "a", "sets": sets}
        self.assertEqual(self.db.import_records([item]), (1, 0))
        # 备注不同仍视为重复；同批内部重复也跳过
        again = [{**item, "note": "b"}, {**item, "note": "c"}]
        self.assertEqual(self.db.import_records(again, skip_duplicates=True), (0, 2))
        self.assertEqual(len(self.db.get_records(exercise="杠铃卧推")), 1)
        different = {"train_date": "2026-11-01", "exercise": "杠铃卧推", "sets": [SetEntry(10, 62.5)]}
        self.assertEqual(self.db.import_records([different], skip_duplicates=True), (1, 0))


class BodyweightTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.db.set_body_weight("2026-11-01", 70)
        self.db.set_body_weight("2026-11-15", 72)

    def tearDown(self):
        self.db.close()

    def test_effective_load_uses_weight_on_training_date(self):
        early = self.db.save_record("2026-10-20", "引体向上", [SetEntry(8, 0)])
        mid = self.db.save_record("2026-11-10", "引体向上", [SetEntry(5, 10)])
        late = self.db.save_record("2026-11-20", "引体向上", [SetEntry(8, -20)])
        # 早于第一次称重 -> 用第一次的体重
        self.assertAlmostEqual(self.db.get_record(early).max_weight, 70 * 0.95)
        self.assertAlmostEqual(self.db.get_record(mid).max_weight, 70 * 0.95 + 10)
        self.assertAlmostEqual(self.db.get_record(late).volume, (72 * 0.95 - 20) * 8)

    def test_summary_and_negative_weight_rules(self):
        rid = self.db.save_record("2026-11-20", "悬垂举腿", [SetEntry(12, 0)] * 2 + [SetEntry(10, 5)])
        self.assertEqual(self.db.get_record(rid).summary(), "自重×12×2组，自重+5kg×10")
        with self.assertRaises(ValueError):
            self.db.save_record("2026-11-20", "杠铃卧推", [SetEntry(8, -10)])

    def test_no_body_weight_counts_added_weight_only(self):
        db = Database(":memory:")
        rid = db.save_record("2026-11-20", "引体向上", [SetEntry(5, 10)])
        self.assertEqual(db.get_record(rid).max_weight, 10)
        db.close()

    def test_custom_ratio_and_body_weight_overwrite(self):
        self.db.add_exercise("自重深蹲", "腿", 0.8)
        self.db.set_body_weight("2026-11-15", 75)
        rid = self.db.save_record("2026-11-16", "自重深蹲", [SetEntry(20, 0)])
        self.assertAlmostEqual(self.db.get_record(rid).max_weight, 60)
        self.assertEqual(len(self.db.list_body_weights()), 2)
        with self.assertRaises(ValueError):
            self.db.add_exercise("自重深蹲", "腿", 2)

    def test_bmi(self):
        self.db.set_height(175)
        self.assertAlmostEqual(analysis.bmi(70, self.db.get_height()), 22.857, places=3)
        self.assertEqual(analysis.bmi_category(18.4), "偏瘦")
        self.assertEqual(analysis.bmi_category(24), "超重")
        self.assertEqual(analysis.bmi_category(28.5), "肥胖")
        with self.assertRaises(ValueError):
            self.db.set_height(30)

    def test_migrates_v1_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            conn = sqlite3.connect(path)
            conn.executescript("""
                CREATE TABLE exercises (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
                                        category TEXT NOT NULL DEFAULT '其他');
                CREATE TABLE records (id INTEGER PRIMARY KEY AUTOINCREMENT, train_date TEXT NOT NULL,
                    exercise_id INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')));
                CREATE TABLE sets (id INTEGER PRIMARY KEY AUTOINCREMENT, record_id INTEGER NOT NULL,
                    set_no INTEGER NOT NULL, reps INTEGER NOT NULL, weight REAL NOT NULL);
                INSERT INTO exercises(name, category) VALUES ('引体向上', '背'), ('杠铃卧推', '胸');
                INSERT INTO records(train_date, exercise_id) VALUES ('2026-11-01', 1);
                INSERT INTO sets(record_id, set_no, reps, weight) VALUES (1, 1, 8, 0);
            """)
            conn.commit()
            conn.close()

            db = Database(path)
            db.set_body_weight("2026-11-01", 80)
            self.assertEqual(db.schema_version(), SCHEMA_VERSION)
            self.assertEqual(db.exercise_ratio("引体向上"), 0.95)
            self.assertEqual(db.exercise_ratio("杠铃卧推"), 0)
            self.assertEqual(db.exercise_ratio("悬垂举腿"), 0.35)
            self.assertAlmostEqual(db.get_records()[0].max_weight, 76)
            db.close()


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.plan = self.db.create_plan("三分化")

    def tearDown(self):
        self.db.close()

    def test_first_plan_becomes_active(self):
        self.assertEqual(self.db.active_plan_id(), self.plan)
        other = self.db.create_plan("减脂期")
        self.assertEqual(self.db.active_plan_id(), self.plan)
        self.db.set_active_plan(other)
        self.assertEqual(self.db.active_plan_week()[0], "减脂期")

    def test_week_layout_and_rest_days(self):
        self.db.set_plan_day(self.plan, 0, [PlanItem("杠铃卧推", 4, 8, 60), PlanItem("哑铃侧平举", 3, 12)])
        self.db.set_plan_day(self.plan, 2, [PlanItem("引体向上", 4, 8, -10)])
        week = self.db.get_plan_week(self.plan)
        self.assertEqual([d for d in range(7) if week[d]], [0, 2])
        self.assertEqual(week[0][0].category, "胸")
        self.assertIsNone(week[0][1].weight)
        self.assertEqual(week[0][0].describe(), "4组×8次 60kg")
        self.assertEqual(week[2][0].describe(), "4组×8次 自重-10kg")
        self.db.set_plan_day(self.plan, 0, [])
        self.assertEqual(self.db.get_plan_week(self.plan)[0], [])

    def test_plan_validation(self):
        with self.assertRaises(ValueError):
            self.db.set_plan_day(self.plan, 0, [PlanItem("不存在的动作", 3, 10)])
        with self.assertRaises(ValueError):
            self.db.set_plan_day(self.plan, 0, [PlanItem("杠铃卧推", 3, 10, -5)])
        with self.assertRaises(ValueError):
            self.db.set_plan_day(self.plan, 7, [])
        with self.assertRaises(ValueError):
            self.db.create_plan(" 三分化 ")
        with self.assertRaises(ValueError):
            self.db.create_plan("  ")

    def test_copy_rename_delete(self):
        self.db.set_plan_day(self.plan, 4, [PlanItem("杠铃深蹲", 5, 5, 100)])
        copy = self.db.create_plan("三分化 副本", copy_from=self.plan)
        self.assertEqual(self.db.get_plan_week(copy)[4], self.db.get_plan_week(self.plan)[4])
        self.db.rename_plan(copy, "力量期")
        self.assertEqual(self.db.plan_name(copy), "力量期")
        self.db.delete_plan(self.plan)
        self.assertIsNone(self.db.active_plan_id())
        self.assertEqual(self.db.conn.execute(
            "SELECT COUNT(*) FROM plan_items WHERE plan_id = ?", (self.plan,)).fetchone()[0], 0)

    def test_exercise_in_plan_cannot_be_deleted(self):
        self.db.set_plan_day(self.plan, 1, [PlanItem("面拉", 3, 15)])
        with self.assertRaises(ValueError):
            self.db.delete_exercise("面拉")

    def test_exercises_by_date(self):
        self.db.save_record("2026-11-02", "杠铃卧推", [SetEntry(8, 60)])
        self.db.save_record("2026-11-02", "杠铃卧推", [SetEntry(8, 60)])
        self.db.save_record("2026-11-02", "面拉", [SetEntry(15, 20)])
        self.db.save_record("2026-12-01", "硬拉", [SetEntry(5, 100)])
        self.assertEqual(self.db.exercises_by_date("2026-11-01", "2026-11-30"),
                         {"2026-11-02": ["杠铃卧推", "面拉"]})


class AnalysisTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.db.save_record("2026-11-02", "杠铃卧推", [SetEntry(8, 60)] * 3)
        self.db.save_record("2026-11-09", "杠铃卧推", [SetEntry(8, 62.5)] * 3)
        self.db.save_record("2026-11-16", "杠铃卧推", [SetEntry(8, 65)] * 3)
        self.db.save_record("2026-11-16", "杠铃深蹲", [SetEntry(5, 100)] * 4)
        self.records = self.db.get_records()

    def tearDown(self):
        self.db.close()

    def test_exercise_series_and_trend(self):
        bench = [r for r in self.records if r.exercise == "杠铃卧推"]
        dates, values = analysis.exercise_series(bench, "最大重量")
        self.assertEqual(dates[0], date(2026, 11, 2))
        self.assertEqual(values, [60, 62.5, 65])
        _, per_week = analysis.linear_trend(dates, values)
        self.assertAlmostEqual(per_week, 2.5)

    def test_weekly_volume_fills_gaps(self):
        weeks, series = analysis.weekly_volume(self.records)
        self.assertEqual(len(weeks), 3)
        self.assertEqual(series["腿"], [0, 0, 2000])

    def test_personal_bests(self):
        bests = {b["exercise"]: b for b in analysis.personal_bests(self.records)}
        self.assertEqual(bests["杠铃卧推"]["max_weight"], 65)
        self.assertAlmostEqual(bests["杠铃卧推"]["best_1rm"], estimate_1rm(65, 8))
        self.assertEqual(bests["杠铃卧推"]["sessions"], 3)

    def test_new_records(self):
        latest = self.db.get_records(exercise="杠铃卧推")[0]
        prs = {label: (value, best) for label, value, best, _ in analysis.new_records(latest, self.records)}
        self.assertEqual(prs["最大重量"], (65, 62.5))
        self.assertEqual(set(prs), {"最大重量", "估算1RM"})
        # 第一次练的动作不算破纪录；比更早记录差的也不算
        squat = self.db.get_records(exercise="杠铃深蹲")[0]
        self.assertEqual(analysis.new_records(squat, self.records), [])
        rid = self.db.save_record("2026-11-23", "杠铃卧推", [SetEntry(5, 60)])
        self.assertEqual(analysis.new_records(self.db.get_record(rid), self.db.get_records()), [])
        # 仅组数/容量提升、重量与次数未突破 → 不算破纪录
        rid = self.db.save_record("2026-11-24", "杠铃卧推", [SetEntry(8, 65)] * 8)
        self.assertEqual(analysis.new_records(self.db.get_record(rid), self.db.get_records()), [])

    def test_new_records_ignores_later_sessions(self):
        rid = self.db.save_record("2026-11-05", "杠铃卧推", [SetEntry(8, 61)] * 3)
        prs = analysis.new_records(self.db.get_record(rid), self.db.get_records())
        self.assertEqual([p[0] for p in prs], ["最大重量", "估算1RM"])
        self.assertEqual(prs[0][2], 60)

    def test_suggest_overload(self):
        hit = self.db.get_records(exercise="杠铃卧推")[0]  # 65×8×3
        self.assertEqual(analysis.suggest_overload(hit), 67.5)
        self.assertIn("67.5kg", analysis.overload_message(hit, 67.5))
        # 最后一组掉次数 → 不建议加重量
        rid = self.db.save_record("2026-11-23", "硬拉", [SetEntry(5, 100), SetEntry(5, 100), SetEntry(3, 100)])
        self.assertIsNone(analysis.suggest_overload(self.db.get_record(rid)))
        # 对照计划目标：组数/次数/重量都达标才建议
        planned = self.db.save_record("2026-11-24", "硬拉", [SetEntry(5, 100)] * 3)
        record = self.db.get_record(planned)
        self.assertEqual(analysis.suggest_overload(record, target_reps=5, target_sets=3, target_weight=100), 102.5)
        self.assertIsNone(analysis.suggest_overload(record, target_reps=5, target_sets=4, target_weight=100))
        # 自重动作：减少助力也算超负荷
        self.db.set_body_weight("2026-11-01", 70)
        pull = self.db.save_record("2026-11-25", "引体向上", [SetEntry(8, -10)] * 3)
        self.assertEqual(analysis.suggest_overload(self.db.get_record(pull)), -7.5)


class AdherenceTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        plan = self.db.create_plan("计划")
        # 周一：卧推 + 侧平举；周三：硬拉；其余休息
        self.db.set_plan_day(plan, 0, [PlanItem("杠铃卧推", 3, 8), PlanItem("哑铃侧平举", 3, 12)])
        self.db.set_plan_day(plan, 2, [PlanItem("硬拉", 3, 5)])

    def tearDown(self):
        self.db.close()

    def test_weekly_adherence(self):
        self.db.save_record("2026-11-02", "杠铃卧推", [SetEntry(8, 60)])   # 周一，完成 1/2
        self.db.save_record("2026-11-07", "面拉", [SetEntry(15, 20)])      # 周六，计划外
        self.db.save_record("2026-11-09", "杠铃卧推", [SetEntry(8, 60)])   # 下周一
        self.db.save_record("2026-11-09", "哑铃侧平举", [SetEntry(12, 8)])
        self.db.save_record("2026-11-11", "硬拉", [SetEntry(5, 100)])
        name, weeks = analysis.active_plan_adherence(self.db, today=date(2026, 11, 15))
        self.assertEqual(name, "计划")
        self.assertEqual([w["week"] for w in weeks], [date(2026, 11, 2), date(2026, 11, 9)])
        self.assertEqual(
            {k: weeks[0][k] for k in ("planned_days", "done_days", "planned_items", "done_items", "extra_days")},
            {"planned_days": 2, "done_days": 1, "planned_items": 3, "done_items": 1, "extra_days": 1})
        self.assertEqual(analysis.adherence_totals(weeks)["done_items"], 4)

    def test_untrained_today_is_not_counted(self):
        self.db.save_record("2026-11-02", "杠铃卧推", [SetEntry(8, 60)])
        _, weeks = analysis.active_plan_adherence(self.db, today=date(2026, 11, 4))  # 周三还没练
        self.assertEqual(weeks[0]["planned_days"], 1)
        _, weeks = analysis.active_plan_adherence(self.db, since=date(2026, 11, 3), today=date(2026, 11, 4))
        self.assertEqual(weeks[0]["planned_days"], 0)

    def test_no_plan_or_no_records(self):
        self.assertIsNone(analysis.active_plan_adherence(self.db))
        self.db.save_record("2026-11-02", "杠铃卧推", [SetEntry(8, 60)])
        self.db.set_active_plan(None)
        self.assertIsNone(analysis.active_plan_adherence(self.db))


class ConfigTest(unittest.TestCase):
    def test_data_dir_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            data = Path(tmp) / "my-data"
            with patch("gym_boy.config.config_path", return_value=cfg):
                self.assertIsNone(config.get_data_dir())
                saved = config.set_data_dir(data)
                self.assertEqual(saved, data)
                self.assertEqual(config.get_data_dir(), data.resolve())
                self.assertTrue(cfg.exists())
                self.assertEqual(json.loads(cfg.read_text(encoding="utf-8"))["data_dir"], str(data.resolve()))


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        populate(self.db, weeks=4)
        self.db.add_exercise("壶铃摇摆", "核心", 0)
        self.db.update_exercise("俯卧撑", "标准俯卧撑", "胸", 0.7)
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_full_backup_round_trip(self):
        path = self.dir / "full.json"
        backup.save_full(self.db, path)
        other = Database(":memory:")
        other.save_record("2026-01-01", "杠铃卧推", [SetEntry(1, 200)])
        other.create_plan("会被替换的计划")
        count = other.restore(backup.load_full(path))
        self.assertEqual(count, len(self.db.get_records()))
        self.assertEqual(other.dump(), self.db.dump())
        self.assertEqual(other.active_plan_week()[0], "推拉腿三分化")
        self.assertEqual(other.exercise_ratio("标准俯卧撑"), 0.7)
        other.close()

    def test_bad_backup_leaves_data_untouched(self):
        before = self.db.dump()
        broken = self.db.dump()
        broken["records"].append({"date": "2026-13-01", "exercise": "硬拉", "sets": [{"reps": 5, "weight": 100}]})
        with self.assertRaises(ValueError):
            self.db.restore(broken)
        missing = self.db.dump()
        del missing["records"][0]["sets"]
        with self.assertRaises(ValueError):
            self.db.restore(missing)
        self.assertEqual(self.db.dump(), before)

    def test_rejects_non_backup_json(self):
        path = self.dir / "export.json"
        exporter.export(self.db.get_records(), path)
        with self.assertRaises(ValueError):
            backup.load_full(path)

    def test_auto_backup_once_per_day_and_prunes(self):
        backups = self.dir / "backups"
        for day in range(1, 6):
            self.assertIsNotNone(backup.auto_backup(self.db, backups, keep=3, today=date(2026, 11, day)))
        self.assertIsNone(backup.auto_backup(self.db, backups, keep=3, today=date(2026, 11, 5)))
        names = sorted(p.name for p in backups.glob("*.db"))
        self.assertEqual(names, ["gym_boy_20261103.db", "gym_boy_20261104.db", "gym_boy_20261105.db"])
        copy = Database(backups / names[-1])
        self.assertEqual(len(copy.get_records()), len(self.db.get_records()))
        copy.close()


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        populate(self.db, weeks=4)
        self.records = self.db.get_records()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_csv_round_trip(self):
        path = self.dir / "data.csv"
        exporter.export(self.records, path)
        items = exporter.read_csv(path)
        self.assertEqual(len(items), len(self.records))

        other = Database(":memory:")
        imported_count, skipped = other.import_records(items)
        self.assertEqual((imported_count, skipped), (len(self.records), 0))
        imported = other.get_records()
        key = lambda r: (r.train_date, r.exercise, tuple(r.sets))  # noqa: E731
        self.assertEqual(sorted(map(key, imported)), sorted(map(key, self.records)))
        self.assertEqual(other.import_records(items, skip_duplicates=True), (0, len(self.records)))
        other.close()

    def test_excel_and_json(self):
        xlsx = self.dir / "data.xlsx"
        exporter.export(self.records, xlsx, self.db.list_body_weights(), self.db.get_height())
        wb = load_workbook(xlsx)
        self.assertEqual(wb.sheetnames, ["训练明细", "记录汇总", "个人最佳", "身体数据"])
        self.assertEqual(wb["身体数据"].max_row - 1, len(self.db.list_body_weights()))
        self.assertEqual(wb["训练明细"].max_row - 1, sum(r.set_count for r in self.records))
        self.assertEqual(wb["记录汇总"].max_row - 1, len(self.records))

        js = self.dir / "data.json"
        exporter.export(self.records, js, self.db.list_body_weights(), self.db.get_height())
        data = json.loads(js.read_text(encoding="utf-8"))
        self.assertEqual(len(data["records"]), len(self.records))
        self.assertEqual(data["profile"]["height_cm"], 176)
        self.assertTrue(data["body_weights"][0]["bmi"])

    def test_unsupported_format(self):
        with self.assertRaises(ValueError):
            exporter.export(self.records, self.dir / "data.txt")


if __name__ == "__main__":
    unittest.main()
