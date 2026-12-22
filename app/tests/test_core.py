"""使用临时数据库和最小可控名单验证核心功能，不改动演示57人名单。"""
import csv
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

from core import attendance, attendance_csv, connect, initialize, load_roster, search_name, sign_in

ROOT = Path(__file__).resolve().parents[1]
FIXED_TIME = datetime(2026, 10, 20, 14, 32, 19)


class CheckInTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.base = Path(self.dir.name)
        self.db = self.base / "tmp.db"
        self.csv = self.base / "sample.csv"
        self.make_csv([("10001", "张同学"), ("10002", "李同学"), ("10003", "张同学")])
        initialize(self.db, self.csv)

    def make_csv(self, records):
        with self.csv.open("w", encoding="utf-8-sig", newline="") as fh:
            wr = csv.writer(fh)
            wr.writerow(["学号", "姓名"])
            wr.writerows(records)

    def test_01_demo_csv_is_complete(self):
        roster = load_roster(ROOT / "demo_roster.csv")
        self.assertEqual(len(roster), 57)
        self.assertEqual(len({x[0] for x in roster}), len(roster))
        self.assertIn(("990000000001", "演示学生01"), roster)

    def test_02_unique_lookup(self):
        self.assertEqual(search_name(self.db, " 李同学 "), [{"student_id": "10002", "name": "李同学"}])

    def test_03_duplicate_name_selection(self):
        self.assertEqual([x["student_id"] for x in search_name(self.db, "张同学")], ["10001", "10003"])

    def test_04_unknown_name(self):
        self.assertEqual(search_name(self.db, "不存在的人"), [])

    def test_05_blank_name(self):
        self.assertEqual(search_name(self.db, "  "), [])

    def test_06_normal_signin_and_timestamp(self):
        result = sign_in(self.db, "10001", now=FIXED_TIME)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["checked_at"], "2026-10-20 14:32:19")
        self.assertEqual(attendance(self.db, "2026-10-20")["已签到"], 1)

    def test_07_duplicate_signin(self):
        sign_in(self.db, "10001", now=FIXED_TIME)
        self.assertEqual(sign_in(self.db, "10001", now=FIXED_TIME)["status"], "duplicate")
        with connect(self.db) as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM checkins").fetchone()[0], 1)

    def test_08_unknown_id_cannot_signin(self):
        self.assertEqual(sign_in(self.db, "99999", now=FIXED_TIME)["status"], "unknown")

    def test_09_date_selection_and_stats(self):
        sign_in(self.db, "10001", now=FIXED_TIME)
        a = attendance(self.db, date(2026, 10, 20))
        b = attendance(self.db, date(2026, 10, 19))
        self.assertEqual((a["总人数"], a["已签到"], a["未签到"]), (3, 1, 2))
        self.assertAlmostEqual(a["签到率"], 100 / 3)
        self.assertEqual((b["已签到"], b["未签到"]), (0, 3))

    def test_10_csv_encoding_and_export(self):
        sign_in(self.db, "10002", now=FIXED_TIME)
        data = attendance_csv(attendance(self.db, "2026-10-20"))
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        rows = list(csv.DictReader(data.decode("utf-8-sig").splitlines()))
        self.assertEqual(len(rows), 3)
        self.assertEqual(list(rows[0]), ["日期", "学号", "姓名", "签到状态", "签到时间"])
        self.assertEqual([x for x in rows if x["学号"] == "10002"][0]["签到状态"], "已签到")

    def test_11_duplicate_id_is_rejected(self):
        self.make_csv([("123", "张一"), ("123", "张二")])
        with self.assertRaisesRegex(ValueError, "学号重复"):
            load_roster(self.csv)

    def test_12_concurrent_duplicate_submissions(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: sign_in(self.db, "10001", now=FIXED_TIME), range(12)))
        self.assertEqual(sum(x["status"] == "success" for x in results), 1)
        self.assertEqual(sum(x["status"] == "duplicate" for x in results), 11)
        with connect(self.db) as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM checkins").fetchone()[0], 1)

    def test_13_sqlite_foreign_key(self):
        with connect(self.db) as con:
            self.assertEqual(con.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            with self.assertRaises(sqlite3.IntegrityError):
                con.execute("INSERT INTO checkins(student_id,class_date,checked_in_at) VALUES(?,?,?)",
                            ("DOES_NOT_EXIST", "2026-10-20", "2026-10-20 14:30:00"))

    def test_14_next_day_can_sign_again(self):
        self.assertEqual(sign_in(self.db, "10001", now=FIXED_TIME)["status"], "success")
        self.assertEqual(sign_in(self.db, "10001", now=datetime(2026,10,21,8,0,0))["status"], "success")
        with connect(self.db) as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM checkins WHERE student_id='10001'").fetchone()[0], 2)

    def test_15_initialization_is_idempotent(self):
        self.assertEqual(initialize(self.db, self.csv), 3)
        with connect(self.db) as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM students").fetchone()[0], 3)

    def test_16_invalid_csv_header(self):
        self.csv.write_text("姓名,学号\n张三,001", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "表头"):
            load_roster(self.csv)

    def test_17_unicode_compatibility_and_whitespace_normalization(self):
        # 全角字符与多余空白经 NFKC 规格化后应能匹配。
        self.assertEqual(search_name(self.db, "　张　同学　"), [
            {"student_id": "10001", "name": "张同学"},
            {"student_id": "10003", "name": "张同学"},
        ])

    def test_18_blank_roster_fields_are_rejected(self):
        self.make_csv([("10001", "张一"), ("", "李二")])
        with self.assertRaisesRegex(ValueError, "为空"):
            load_roster(self.csv)
        self.make_csv([("10001", "张一"), ("10002", "   ")])
        with self.assertRaisesRegex(ValueError, "为空"):
            load_roster(self.csv)

    def test_19_sql_injection_text_is_treated_as_literal(self):
        payload = "张同学' OR 1=1 --"
        self.assertEqual(search_name(self.db, payload), [])

    def test_20_unchecked_roster_export_keeps_all_students(self):
        report = attendance(self.db, "2026-10-20")
        # 当前临时数据库没有签到记录，导出仍应包含标准列名和全体学生状态。
        data = attendance_csv(report).decode("utf-8-sig")
        rows = list(csv.DictReader(data.splitlines()))
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(row["签到状态"] == "未签到" for row in rows))


if __name__ == "__main__":
    unittest.main()
