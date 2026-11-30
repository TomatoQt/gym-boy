"""数据导出（Excel / CSV / JSON）与 CSV 导入。"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

from . import analysis
from .db import Record, SetEntry

# 自重动作的“重量(kg)”为附加重量，“有效负荷(kg)”已计入体重 × 系数
FLAT_HEADERS = ["记录ID", "日期", "动作", "部位", "组号", "次数", "重量(kg)", "有效负荷(kg)", "备注"]
BODY_HEADERS = ["日期", "体重(kg)", "BMI", "BMI分类"]
SUMMARY_HEADERS = ["记录ID", "日期", "动作", "部位", "组数", "总次数", "最大重量(kg)",
                   "训练容量(kg)", "估算1RM(kg)", "详情", "备注"]
BEST_HEADERS = ["动作", "部位", "训练次数", "首次训练", "最近训练", "最大重量(kg)",
                "估算1RM(kg)", "单次最大容量(kg)", "累计容量(kg)"]

SUPPORTED_SUFFIXES = (".xlsx", ".csv", ".json")


def _chronological(records: list[Record]) -> list[Record]:
    return sorted(records, key=lambda r: (r.train_date, r.id))


def flat_rows(records: list[Record]) -> list[list]:
    """每组一行的明细数据。"""
    rows = []
    for r in _chronological(records):
        for i, s in enumerate(r.sets, 1):
            rows.append([r.id, r.train_date, r.exercise, r.category, i, s.reps, s.weight,
                         round(r.load(s), 1), r.note])
    return rows


def body_rows(body_weights: list[tuple[str, float]], height: float | None) -> list[list]:
    rows = []
    for day, weight in body_weights:
        value = analysis.bmi(weight, height) if height else None
        rows.append([day, weight, round(value, 1) if value else "",
                     analysis.bmi_category(value) if value else ""])
    return rows


def summary_rows(records: list[Record]) -> list[list]:
    return [
        [r.id, r.train_date, r.exercise, r.category, r.set_count, r.total_reps,
         r.max_weight, round(r.volume, 1), round(r.best_1rm, 1), r.summary(), r.note]
        for r in _chronological(records)
    ]


def best_rows(records: list[Record]) -> list[list]:
    return [
        [b["exercise"], b["category"], b["sessions"], b["first_date"], b["last_date"],
         b["max_weight"], round(b["best_1rm"], 1), round(b["max_volume"], 1),
         round(b["total_volume"], 1)]
        for b in analysis.personal_bests(records)
    ]


def export_csv(records: list[Record], path: str | Path) -> None:
    # utf-8-sig 让 Excel 直接打开 CSV 时中文不乱码
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(FLAT_HEADERS)
        writer.writerows(flat_rows(records))


def export_json(records: list[Record], path: str | Path,
                body_weights: list[tuple[str, float]] | None = None, height: float | None = None) -> None:
    data = [
        {
            "id": r.id,
            "date": r.train_date,
            "exercise": r.exercise,
            "category": r.category,
            "note": r.note,
            "bodyweight_ratio": r.bw_ratio,
            "body_weight": r.body_weight,
            "sets": [{"set_no": i, "reps": s.reps, "weight": s.weight, "load": round(r.load(s), 1)}
                     for i, s in enumerate(r.sets, 1)],
            "stats": {
                "set_count": r.set_count,
                "total_reps": r.total_reps,
                "max_weight": r.max_weight,
                "volume": round(r.volume, 1),
                "estimated_1rm": round(r.best_1rm, 1),
            },
        }
        for r in _chronological(records)
    ]
    body = [dict(zip(("date", "weight", "bmi", "bmi_category"), row))
            for row in body_rows(body_weights or [], height)]
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"profile": {"height_cm": height}, "body_weights": body, "records": data},
                  f, ensure_ascii=False, indent=2)


def export_excel(records: list[Record], path: str | Path,
                 body_weights: list[tuple[str, float]] | None = None, height: float | None = None) -> None:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        raise RuntimeError("导出 Excel 需要 openpyxl，请先执行：pip install openpyxl") from None

    wb = Workbook()
    sheets = [
        ("训练明细", FLAT_HEADERS, flat_rows(records), [8, 12, 16, 8, 6, 6, 10, 13, 30]),
        ("记录汇总", SUMMARY_HEADERS, summary_rows(records), [8, 12, 16, 8, 6, 8, 13, 13, 12, 40, 30]),
        ("个人最佳", BEST_HEADERS, best_rows(records), [16, 8, 10, 12, 12, 13, 12, 16, 14]),
    ]
    if body_weights:
        sheets.append(("身体数据", BODY_HEADERS, body_rows(body_weights, height), [12, 10, 8, 10]))
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="2F6FDE")
    for index, (title, headers, rows, widths) in enumerate(sheets):
        ws = wb.active if index == 0 else wb.create_sheet()
        ws.title = title
        ws.append(headers)
        for row in rows:
            ws.append(row)
        for col, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(col)].width = width
        for cell in ws[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center")
        ws.freeze_panes = "A2"
        if rows:
            ws.auto_filter.ref = ws.dimensions
    wb.save(path)


def export(records: list[Record], path: str | Path,
           body_weights: list[tuple[str, float]] | None = None, height: float | None = None) -> None:
    """根据扩展名选择导出格式；CSV 只包含训练明细，Excel / JSON 额外包含身体数据。"""
    suffix = Path(path).suffix.lower()
    if suffix == ".xlsx":
        export_excel(records, path, body_weights, height)
    elif suffix == ".csv":
        export_csv(records, path)
    elif suffix == ".json":
        export_json(records, path, body_weights, height)
    else:
        raise ValueError(f"不支持的导出格式：{suffix or '（无扩展名）'}，可选 .xlsx / .csv / .json")


def read_csv(path: str | Path) -> list[dict]:
    """读取本程序导出的 CSV（训练明细格式），按记录分组返回。"""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = {"日期", "动作", "次数", "重量(kg)"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError("CSV 缺少必要的列：" + "、".join(sorted(missing)))
        groups: dict[tuple, dict] = {}
        set_rows: dict[tuple, list] = defaultdict(list)
        for line_no, row in enumerate(reader, 2):
            try:
                reps = int(float(row["次数"]))
                weight = float(row["重量(kg)"] or 0)
                set_no = int(float(row.get("组号") or 0))
            except (TypeError, ValueError):
                raise ValueError(f"第 {line_no} 行的次数/重量不是有效数字") from None
            exercise = (row["动作"] or "").strip()
            if not exercise:
                raise ValueError(f"第 {line_no} 行缺少动作名称")
            key = (row.get("记录ID") or "", row["日期"].strip(), exercise)
            if key not in groups:
                groups[key] = {
                    "train_date": row["日期"].strip(),
                    "exercise": exercise,
                    "category": (row.get("部位") or "").strip(),
                    "note": (row.get("备注") or "").strip(),
                }
            set_rows[key].append((set_no, SetEntry(reps, weight)))
    items = []
    for key, item in groups.items():
        item["sets"] = [s for _, s in sorted(set_rows[key], key=lambda x: x[0])]
        items.append(item)
    return items
