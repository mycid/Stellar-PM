"""Reminder schedules, shared by the board and the desktop reminder program.

A reminder (as stored in project.json, see store.py):
  {"id": "reminder_ab12", "title": "Fill in timesheet", "note": "", "task": "task_9f..",
   "time": "16:30", "repeat": "none" | "daily" | "weekdays" | "weekly" | "monthly",
   "date": "2026-12-01",   # the only day for "none", the first day otherwise (the day of the month for "monthly")
   "days": [4],            # weekly only: 0 = Monday ... 6 = Sunday
   "until": "2027-03-31",  # optional last day of a repeating reminder
   "active": true, "updated": "...", "last_fired": "2026-12-01 16:30"}

Also the small files through which the board and the desktop program talk:
  data/desktop_heartbeat.json  written by the desktop program every 30 s while it runs
  data/reminder_queue.json     "show me a test reminder now" requests from the board
Standard library only.
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import os

HEARTBEAT = "desktop_heartbeat.json"
QUEUE = "reminder_queue.json"
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
FAR_PAST = dt.date(2000, 1, 1)


def _d(s):
    try:
        return dt.date.fromisoformat(str(s)[:10]) if s else None
    except ValueError:
        return None


def matches(r: dict, day: dt.date) -> bool:
    first = _d(r.get("date"))
    rep = r.get("repeat") or "none"
    if rep in ("none", "monthly") and not first:
        return False
    if first and day < first:
        return False
    until = _d(r.get("until"))
    if until and day > until:
        return False
    if rep == "none":
        return day == first
    if rep == "daily":
        return True
    if rep == "weekdays":
        return day.weekday() < 5
    if rep == "weekly":
        return day.weekday() in (r.get("days") or ([first.weekday()] if first else []))
    if rep == "monthly":
        return day.day == min(first.day, calendar.monthrange(day.year, day.month)[1])
    return False


def at(r: dict, day: dt.date) -> dt.datetime:
    h, m = (int(x) for x in r["time"].split(":"))
    return dt.datetime(day.year, day.month, day.day, h, m)


def next_occurrence(r: dict, now: dt.datetime) -> dt.datetime | None:
    if not r.get("active", True):
        return None
    for i in range(0, 400):
        day = now.date() + dt.timedelta(days=i)
        if matches(r, day) and at(r, day) > now:
            return at(r, day)
        if (r.get("repeat") or "none") == "none" and _d(r.get("date")) and day > _d(r.get("date")):
            return None
    return None


def last_occurrence(r: dict, now: dt.datetime, max_days: int = 62) -> dt.datetime | None:
    for i in range(0, max_days + 1):
        day = now.date() - dt.timedelta(days=i)
        if matches(r, day) and at(r, day) <= now:
            return at(r, day)
    return None


def occ_key(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M")


def describe(r: dict) -> str:
    rep, t = r.get("repeat") or "none", r.get("time", "")
    first = _d(r.get("date"))
    if rep == "none":
        s = f"Once, {DAY_NAMES[first.weekday()]} {first.day} {first:%b %Y} at {t}" if first else f"Once at {t}"
    elif rep == "daily":
        s = f"Every day at {t}"
    elif rep == "weekdays":
        s = f"Every weekday (Mon-Fri) at {t}"
    elif rep == "weekly":
        s = "Every " + ", ".join(DAY_NAMES[d] for d in (r.get("days") or [])) + f" at {t}"
    else:
        s = f"Monthly on day {first.day} at {t}"
    if rep != "none" and first and first > dt.date.today():
        s += f", from {first.day} {first:%b}"
    if rep != "none" and _d(r.get("until")):
        u = _d(r["until"])
        s += f", until {u.day} {u:%b %Y}"
    return s


# ------------------------------------------------------------------ board <-> desktop program
def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def heartbeat(data_dir: str, info: dict):
    _write(os.path.join(data_dir, HEARTBEAT), dict(info, at=dt.datetime.now().isoformat(timespec="seconds")))


def desktop_status(data_dir: str, now: dt.datetime | None = None) -> dict:
    """Is the desktop reminder program running for this data folder? (heartbeat less than 150 s old)"""
    now = now or dt.datetime.now()
    hb = _read(os.path.join(data_dir, HEARTBEAT), {})
    try:
        age = (now - dt.datetime.fromisoformat(hb["at"])).total_seconds()
    except (KeyError, ValueError, TypeError):
        return {"running": False, "seen": ""}
    return {"running": 0 <= age < 150, "seen": hb.get("at", ""), "outlook": hb.get("outlook"),
            "star": hb.get("star", True)}


def queue_test(data_dir: str, rid: str = "") -> int:
    path = os.path.join(data_dir, QUEUE)
    seq = int(_read(path, {}).get("seq", 0)) + 1
    _write(path, {"seq": seq, "id": rid, "at": dt.datetime.now().isoformat(timespec="seconds")})
    return seq


def read_queue(data_dir: str) -> dict:
    return _read(os.path.join(data_dir, QUEUE), {})
