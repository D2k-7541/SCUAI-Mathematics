import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import campus as c
import review as r

DAY = date(2030, 1, 2)
MEMORY = """完全休息日期：无
开放长假起点：无
正式复习完成日期（自2026-12-27起）：无
在练强化点数：2
教务考试日期：2030-01-04
教务预算：{"date":"2030-01-02","issued":10,"light":false,"cap":null,"estimate":45,"minimum":15}
| 章节 | 听课 | 首次复习 | 间隔复测 | 整章验收 | 证据与下一步 |
|---|---|---|---|---|---|
| 2.4 参数 | 12/24已听完 | X | X | X | PRIVATE |
| 2.5 | 未听 | X | X | X | PRIVATE |
## test
| 考点及来源 | 原到期日 | 优先级 | 连续顺延次数 | 最近 | 预留 |
|---|---|---|---|---|---|
| F | 2030-01-01 | P1 | 2 | X | PRIVATE |
"""
FORMULAS = """| 编号 | 公式与条件 | 阶段 | 连对 | 上次 | 下次 | 错因 |
|---|---|---|---:|---|---|---|
| F | PRIVATE | 每日 | 1 | X | 2030-01-01 | PRIVATE |
| G | PRIVATE | 免单考 | 1 | X | 2030-01-01 | PRIVATE |
| H | PRIVATE | 每日 | 1 | X | 2030-01-03 | PRIVATE |
## test
| 章节与考点 | 最近证据 | 下次检查 | 下次日期 | 排期起点 |
|---|---|---|---|---|
| K | PRIVATE | X | 2030-01-02 | X |
"""


class Exchange(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        replace = patch.multiple(r, ROOT=self.root, QUEUE=self.root / "pending")
        replace.start()
        self.addCleanup(replace.stop)
        (self.root/"data").mkdir()
        self.m = self.root / "data/MEMORY.md"
        self.m.write_text(MEMORY, encoding="utf8")
        (self.root / "data/FORMULAS.md").write_text(FORMULAS, encoding="utf8")
        self.s = self.root / "STATUS.json"
        self.t = self.root / "TODAY.json"

    def office(self, *pairs, **kw):
        obj = dict(version=1, college=c.SCHOOL, date=DAY.isoformat(),
                   tasks=[dict(course=c.COURSE, kind=k, minutes=m) for k, m in pairs])
        obj.update(kw)
        self.t.write_text(json.dumps(obj), encoding="utf8")

    def test_counts(self):
        s = c.summary(DAY)
        self.assertEqual((s["due_count"], s["focus_count"], s["backlog"]["count"]), (2, 2, 1))
        self.assertEqual(s["backlog"]["level"], "yellow")
        self.assertEqual(s["courses"][0]["progress"], "2.4 参数")
        self.assertEqual(s["courses"][0]["days_to_exam"], 2)
        self.assertNotIn("PRIVATE", str(s))
        self.assertEqual(s["estimated_minutes"], 45)
        self.assertIsNone(c.summary(DAY + timedelta(days=3))["estimated_minutes"])
        self.assertFalse(self.s.exists())

    def test_standalone_and_zero(self):
        self.assertEqual(c.context(DAY)["remaining"], 110)
        self.office(date=None)
        self.assertIsNone(c.context(DAY)["tasks"])
        self.office()
        self.assertEqual(c.context(DAY)["remaining"], 0)
        self.office(("lesson", 30))
        self.assertEqual(c.context(DAY)["remaining"], 0)
        self.assertEqual(c.context(DAY + timedelta(days=1))["remaining"], 120)

    def test_actual_planning(self):
        self.office(("review", 20), ("review", 5), ("practice", 40))
        ctx = c.context(DAY)
        result = r.plan([("a", 0, 15, 0, DAY, 0), ("b", 1, 5, 0, DAY, 0)],
                        issued=ctx["issued"], policy=ctx["policy"])
        self.assertEqual(result, (["a"], ["b"], 0))
        self.assertEqual(c.context(DAY), ctx)
        self.assertEqual(self.m.read_text(encoding="utf8"), MEMORY)
        self.assertFalse(self.s.exists())

    def test_invalid(self):
        for bad in [dict(version=True),dict(version=2),dict(college="other"),dict(date="2029-01-01"),
                    dict(tasks=[{}]),dict(extra="run"),dict(tasks="x")]:
            self.office(**bad)
            self.assertTrue(c.context(DAY)["warning"])
            self.assertIsNone(c.today(DAY)[0])
        for value in [True, -1, 0, 1.5, 1441]:
            self.office(("review", value))
            self.assertIsNone(c.today(DAY)[0])
        for raw in [b'{', b'{"date":null,"date":null}', b'\xff', b' ' * 65537]:
            self.t.write_bytes(raw)
            self.assertTrue(c.today(DAY)[1])

    def test_limits(self):
        self.office(("review", 180))
        for field, replacement, expected in [
            ("false", "true", 20), ('"cap":null', '"cap":18', 8),
            ("完全休息日期：无", "完全休息日期：2030-01-02", 0),
            ("开放长假起点：无", "开放长假起点：2030-01-01", 0),
            ("完全休息日期：无", "完全休息日期：2029-12-31..2030-01-01", 80),
        ]:
            self.m.write_text(MEMORY.replace(field, replacement), encoding="utf8")
            self.assertEqual(c.context(DAY)["remaining"], expected)

    def test_sync_after_commit(self):
        self.office(("review", 10))
        raw = self.t.read_bytes()
        before = self.m.read_bytes()
        data = {"MEMORY.md": (before, MEMORY.replace("：2\n", "：3\n").encode())}
        self.assertEqual(r.commit("change", data), {})
        self.assertEqual(json.loads(self.s.read_bytes())["focus_count"], 3)
        self.assertNotIn(b"PRIVATE", self.s.read_bytes())
        with patch.object(r, "atomic", side_effect=AssertionError):
            self.assertEqual(r.commit("change", data), {})
        self.assertEqual(raw, self.t.read_bytes())
        self.s.write_text('{"date":"2000-01-01"}')
        self.assertIsNone(c._current(c.summary()))
        self.assertEqual(c.sync()["date"], date.today().isoformat())

    def test_conflict_retry_and_repair(self):
        before = self.m.read_bytes()
        self.assertTrue(r.commit("a", {"MEMORY.md": (b"old", before + b"\n")}))
        self.assertFalse(self.s.exists())
        with self.assertRaises(ValueError):
            c.sync()
        with patch.object(c, "sync", side_effect=PermissionError):
            self.assertIn("STATUS.json", r.retry({"MEMORY.md": (before, before)}))
        self.assertFalse(r.QUEUE.exists())
        self.assertEqual(list(r.events()), ["a"])
        c.sync()
        self.assertTrue(self.s.exists())


if __name__ == "__main__":
    unittest.main()
