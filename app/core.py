"""课堂签到系统的数据访问和业务规则层（仅使用 Python 标准库）。"""
from __future__ import annotations

import csv
import io
import sqlite3
import unicodedata
from datetime import datetime, date
from pathlib import Path
from typing import Iterable


def normalize_name(value: str) -> str:
    """消除首尾空格、内部多余空白与全角兼容字符。"""
    return "".join(unicodedata.normalize("NFKC", value or "").split())


def load_roster(csv_path: str | Path) -> list[tuple[str, str]]:
    """完整验证CSV后返回学号、姓名元组；绝不静默吞掉不合格行。"""
    csv_path = Path(csv_path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"未找到学生名单：{csv_path}")
    roster: list[tuple[str, str]] = []
    seen_ids: set[str] = set()
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fp:
        reader = csv.DictReader(fp)
        if reader.fieldnames != ["学号", "姓名"]:
            raise ValueError("名单表头必须严格为：学号,姓名")
        for line_no, record in enumerate(reader, start=2):
            if None in record or None in record.values():
                raise ValueError(f"第 {line_no} 行字段数量不正确")
            student_id = record["学号"].strip()
            name = normalize_name(record["姓名"])
            if not student_id or not name:
                raise ValueError(f"第 {line_no} 行学号或姓名为空")
            if not student_id.isdecimal():
                raise ValueError(f"第 {line_no} 行学号应为数字文本")
            if student_id in seen_ids:
                raise ValueError(f"第 {line_no} 行学号重复：{student_id}")
            seen_ids.add(student_id)
            roster.append((student_id, name))
    if not roster:
        raise ValueError("学生名单没有有效学生")
    return roster


class _AutoClosingConnection(sqlite3.Connection):
    """提交或回滚后真正关闭 SQLite 连接，避免并发连接句柄泄漏。"""
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def connect(db_path: str | Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(db_path), timeout=30, check_same_thread=False, factory=_AutoClosingConnection)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 30000")
    return con


def initialize(db_path: str | Path, csv_path: str | Path) -> int:
    """首次导入名单；失败时事务回滚，不污染正式数据库。"""
    roster = load_roster(csv_path)  # 先校验原始文件再处理数据库
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with connect(db_path) as con:
        con.execute("""CREATE TABLE IF NOT EXISTS students (
                        student_id TEXT PRIMARY KEY NOT NULL,
                        name TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS checkins (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        student_id TEXT NOT NULL,
                        class_date TEXT NOT NULL,
                        checked_in_at TEXT NOT NULL,
                        FOREIGN KEY(student_id) REFERENCES students(student_id),
                        UNIQUE(student_id, class_date))""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_checkins_date ON checkins(class_date)")
        existing = con.execute("SELECT COUNT(*) FROM students").fetchone()[0]
        if existing == 0:
            con.executemany("INSERT INTO students(student_id,name) VALUES (?,?)", roster)
            return len(roster)
        return existing


def search_name(db_path: str | Path, name: str) -> list[dict[str, str]]:
    target = normalize_name(name)
    if not target:
        return []
    with connect(db_path) as con:
        return [dict(row) for row in con.execute(
            "SELECT student_id,name FROM students WHERE name=? ORDER BY student_id", (target,)).fetchall()]


def sign_in(db_path: str | Path, student_id: str, *, now: datetime | None = None) -> dict[str, str]:
    """写入由服务器/调用方时钟生成的签到时间；不信任网页时间字段。

    now 参数仅供隔离环境下的测试注入，Web 界面绝不传入。
    """
    timestamp = now or datetime.now()
    day = timestamp.date().isoformat()
    checked_at = timestamp.isoformat(sep=" ", timespec="seconds")
    with connect(db_path) as con:
        try:
            con.execute("INSERT INTO checkins(student_id,class_date,checked_in_at) VALUES(?,?,?)",
                        (student_id, day, checked_at))
        except sqlite3.IntegrityError as exc:
            if con.execute("SELECT 1 FROM checkins WHERE student_id=? AND class_date=?",
                           (student_id, day)).fetchone():
                return {"status": "duplicate", "message": "你今天已经签到，无需重复提交。"}
            if not con.execute("SELECT 1 FROM students WHERE student_id=?", (student_id,)).fetchone():
                return {"status": "unknown", "message": "学号不在名单中，无法签到。"}
            raise RuntimeError("数据库校验失败") from exc
    return {"status": "success", "message": f"签到成功，服务器记录时间：{checked_at}",
            "checked_at": checked_at, "class_date": day}


def attendance(db_path: str | Path, selected_day: date | str) -> dict:
    day = selected_day.isoformat() if isinstance(selected_day, date) else str(selected_day)
    with connect(db_path) as con:
        rows = con.execute("""SELECT s.student_id, s.name, c.checked_in_at
                   FROM students s
                   LEFT JOIN checkins c
                     ON s.student_id = c.student_id AND c.class_date = ?
                   ORDER BY CASE WHEN c.id IS NOT NULL THEN 0 ELSE 1 END,
                            s.student_id""", (day,)).fetchall()
    details = [{"学号": r["student_id"], "姓名": r["name"],
                "签到状态": "已签到" if r["checked_in_at"] else "未签到",
                "签到时间": r["checked_in_at"] or ""} for r in rows]
    checked = sum(x["签到状态"] == "已签到" for x in details)
    total = len(details)
    return {"日期": day, "总人数": total, "已签到": checked,
            "未签到": total - checked, "签到率": (checked / total * 100 if total else 0.0),
            "明细": details}


def attendance_csv(report: dict) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(["日期", "学号", "姓名", "签到状态", "签到时间"])
    for item in report["明细"]:
        writer.writerow([report["日期"], item["学号"], item["姓名"], item["签到状态"], item["签到时间"]])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")
