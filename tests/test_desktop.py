"""Tests for the desktop reminder program's logic (no windows are opened)."""
import datetime as dt
import importlib.machinery
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = tempfile.mkdtemp()
os.environ["STELLAR_DATA_DIR"] = TMP
_loader = importlib.machinery.SourceFileLoader("stellar_reminders", str(ROOT / "stellar_reminders.pyw"))
_spec = importlib.util.spec_from_loader("stellar_reminders", _loader)
sr = importlib.util.module_from_spec(_spec)
_loader.exec_module(sr)
import reminders as rm  # noqa: E402

D = dt.datetime


class Schedules(unittest.TestCase):
    def test_until_and_monthly(self):
        r = {"repeat": "daily", "time": "09:00", "date": "2026-12-01", "until": "2026-12-03"}
        self.assertTrue(rm.matches(r, dt.date(2026, 12, 3)))
        self.assertFalse(rm.matches(r, dt.date(2026, 12, 4)))
        self.assertFalse(rm.matches(r, dt.date(2026, 11, 30)))
        m = {"repeat": "monthly", "time": "08:00", "date": "2027-01-31"}
        self.assertTrue(rm.matches(m, dt.date(2027, 2, 28)))
        self.assertEqual(rm.next_occurrence(m, D(2027, 2, 1)), D(2027, 2, 28, 8, 0))
        w = {"repeat": "weekly", "time": "16:30", "days": [4]}           # no start date: from always
        self.assertEqual(rm.next_occurrence(w, D(2026, 11, 30, 12)), D(2026, 12, 4, 16, 30))
        once = {"repeat": "none", "time": "10:00", "date": "2026-12-01"}
        self.assertIsNone(rm.next_occurrence(once, D(2026, 12, 2)))
        self.assertIn("until 3 Dec 2026", rm.describe(r))

    def test_heartbeat_and_queue(self):
        d = tempfile.mkdtemp()
        try:
            self.assertFalse(rm.desktop_status(d)["running"])
            rm.heartbeat(d, {"outlook": True})
            st = rm.desktop_status(d)
            self.assertTrue(st["running"] and st["outlook"])
            self.assertFalse(rm.desktop_status(d, dt.datetime.now() + dt.timedelta(minutes=5))["running"])
            self.assertEqual(rm.queue_test(d, "x"), 1)
            self.assertEqual(rm.queue_test(d), 2)
            self.assertEqual(rm.read_queue(d)["seq"], 2)
        finally:
            shutil.rmtree(d)


class UserPlanner(unittest.TestCase):
    def setUp(self):
        self.s = dict(sr.DEFAULTS, lead_minutes=5)
        self.p = sr.UserPlanner(self.s, {})
        self.rem = {"id": "r1", "title": "Timesheet", "time": "09:00", "repeat": "daily", "active": True,
                    "updated": "2026-11-29 10:00:00"}

    def test_due_once_then_done(self):
        now = D(2026, 12, 1, 9, 1)
        got = self.p.due([self.rem], now, set())
        self.assertEqual([(r["id"], o, k) for r, o, k in got], [("r1", D(2026, 12, 1, 9, 0), "due")])
        self.p.done(self.rem, D(2026, 12, 1, 9, 0))
        self.assertEqual(self.p.due([self.rem], now, set()), [])

    def test_missed_grace_and_floor(self):
        self.assertEqual(self.p.due([self.rem], D(2026, 12, 1, 15, 0), set())[0][2], "missed")
        self.assertEqual(self.p.due([self.rem], D(2026, 12, 1, 23, 0), set()), [])   # 14 h late: past grace
        fresh = dict(self.rem, updated="2026-12-01 09:30:00")                         # made after it was due
        self.assertEqual(self.p.due([fresh], D(2026, 12, 1, 9, 45), set()), [])

    def test_board_already_fired_and_inactive(self):
        fired = dict(self.rem, last_fired="2026-12-01 09:00")
        self.assertEqual(self.p.due([fired], D(2026, 12, 1, 9, 1), set()), [])
        self.assertEqual(self.p.due([dict(self.rem, active=False)], D(2026, 12, 1, 9, 1), set()), [])

    def test_snooze(self):
        occ = D(2026, 12, 1, 9, 0)
        self.p.due([self.rem], D(2026, 12, 1, 9, 1), set())
        self.p.snooze(self.rem, occ, D(2026, 12, 1, 9, 1), 10)
        self.assertEqual(self.p.due([self.rem], D(2026, 12, 1, 9, 5), set()), [])
        self.assertEqual(self.p.due([self.rem], D(2026, 12, 1, 9, 12), set())[0][2], "snoozed")


class Meetings(unittest.TestCase):
    def test_planner_soon_then_start(self):
        s = dict(sr.DEFAULTS, lead_minutes=5)
        p = sr.Planner(s, {})
        it = {"id": "m1", "start": "2026-12-01T10:00", "end": "2026-12-01T10:30", "subject": "Steering call"}
        self.assertEqual(p.due([it], D(2026, 12, 1, 9, 54)), [])
        self.assertEqual(p.due([it], D(2026, 12, 1, 9, 56))[0][1], "soon")
        self.assertEqual(p.due([it], D(2026, 12, 1, 9, 58)), [])
        self.assertEqual(p.due([it], D(2026, 12, 1, 10, 0))[0][1], "now")
        p2 = sr.Planner(s, {})
        p2.due([it], D(2026, 12, 1, 9, 56)); p2.dismiss(it)
        self.assertEqual(p2.due([it], D(2026, 12, 1, 10, 0)), [])
        self.assertEqual(p.due([dict(it, id="m2", subject="Lunch")], D(2026, 12, 1, 9, 56)), [])

    def test_feeds_merge_and_board(self):
        events = [{"uid": "g1", "title": "Partner call", "start": "2026-12-01 09:00:00+00:00",
                   "end": "2026-12-01 09:30:00+00:00", "link": "https://meet.google.com/abc-defg-hij"}]
        cal = sr.from_feed(events, "calendar")
        self.assertEqual(cal[0]["link"], "https://meet.google.com/abc-defg-hij")
        local = dt.datetime(2026, 12, 1, 9, tzinfo=dt.timezone.utc).astimezone().replace(tzinfo=None)
        self.assertEqual(cal[0]["start"], local.strftime("%Y-%m-%dT%H:%M"))
        outlook = [{"id": "o1", "start": cal[0]["start"], "end": cal[0]["end"], "subject": "Partner Call", "entry_id": "E"}]
        merged = sr.merge([outlook, cal])
        self.assertEqual([m["id"] for m in merged], ["o1"])
        doc = {"tasks": [{"id": "t1", "kind": "meeting", "title": "Team call", "date": "2026-12-01", "time": "15:00",
                          "column": "today", "notes": "https://teams.microsoft.com/l/meetup-join/xyz"}]}
        board = sr.read_board(doc)
        self.assertEqual((board[0]["start"], board[0]["task"]), ("2026-12-01T15:00", "t1"))
        self.assertTrue(board[0]["link"].startswith("https://teams.microsoft.com/"))

    def test_lead_from_board_settings(self):
        self.assertEqual(sr.settings({"settings": {"reminder_minutes": 10}})["lead_minutes"], 10)
        self.assertEqual(sr.settings({})["lead_minutes"], 5)


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
