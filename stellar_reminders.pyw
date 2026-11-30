"""Stellar PM reminders - meeting reminders and your own reminders, hard to miss.

A small program that runs quietly in the background on your computer (the installer starts it at sign-in, and the
Stellar PM window starts it too). It shows:

  * Your own reminders, set on the board's Reminders tab (once, daily, weekdays, weekly on chosen days, monthly,
    optionally until a date and linked to a task). When one is due a shooting star crosses the whole screen and the
    reminder card opens where it lands: Done, Snooze, Snooze 1 h, and Open task when it is linked to a card.
    A reminder that fell due while the computer was asleep or off opens when it wakes (marked as missed).
  * Meeting reminders, a few minutes before every meeting (the board's Setup sets how many), on top of every window,
    with a sound and a Join button for Teams, Zoom, Google Meet and Webex links. If you snooze or ignore it, a second
    window opens when the meeting starts. Meetings come from:
      - Outlook (classic) on Windows, including invitations you have not answered yet (outlook_upcoming.ps1),
      - your calendar link from Setup (Google Calendar, Outlook.com, iCloud ... the secret iCal address),
      - invitations found in the mail the board has read, and the board's own cards marked Meeting.

It only reads: it never sends, accepts, declines or changes anything. While it runs, the board in the browser leaves
the reminders to it, so nothing pops up twice.

Settings (optional): data/desktop_settings.json, keys as in DEFAULTS below. Log: data/reminders.log.
Stop it: delete "Stellar PM reminders" from the Startup folder (Win+R, shell:startup) and end "pythonw" in Task
Manager, or set "enabled": false in desktop_settings.json. Works on Windows; on macOS/Linux the star and windows work
but Outlook is not read (use the calendar link).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.chdir(HERE)
import calendar_feed as cf  # noqa: E402
import reminders as rm  # noqa: E402

DATA = os.path.abspath(os.environ.get("STELLAR_DATA_DIR") or os.path.join(HERE, "data"))
os.makedirs(DATA, exist_ok=True)
STATE_FILE = os.path.join(DATA, "reminders_state.json")
if sys.executable.lower().endswith("pythonw.exe") or not sys.stdout:
    _log = open(os.path.join(DATA, "reminders.log"), "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _log

DEFAULTS = {
    "enabled": True,
    "lead_minutes": None,          # None = the board's Setup value (reminder_minutes), else 5
    "alert_at_start": True,        # second window at the start time if the first was snoozed or ignored
    "snooze_minutes": 2,
    "poll_seconds": 120,           # how often Outlook and the calendar link are read
    "hours_ahead": 6,
    "sound": True,
    "include_all_day": False,
    "include_free": True,
    "include_declined": False,
    "skip_subject_regex": r"^(Private|Focus.*|Lunch)$",
    "outlook": True,               # read Outlook (classic) on Windows
    "user_reminders": True,
    "user_snooze_minutes": 10,
    "missed_grace_hours": 12,      # a reminder missed while the PC was off still opens if it is at most this late
    "shooting_star": True,
    "star_for_meetings": True,     # the star also comes before meeting reminders
    "star_seconds": 1.8,
}


def log(msg: str):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def project() -> dict:
    return _read_json(os.path.join(DATA, "project.json"), {}) or {}


def settings(doc: dict | None = None) -> dict:
    s = dict(DEFAULTS)
    s.update(_read_json(os.path.join(DATA, "desktop_settings.json"), {}) or {})
    if s.get("lead_minutes") is None:
        rmins = ((doc or {}).get("settings") or {}).get("reminder_minutes")
        s["lead_minutes"] = rmins if isinstance(rmins, int) and rmins > 0 else 5
    return s


# ----------------------------------------------------------------------------- reading meetings
def _no_window():
    return 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW


def read_outlook(hours_ahead: float) -> list[dict] | None:
    """Meetings from Outlook (classic), or None if this is not Windows or Outlook is closed."""
    if os.name != "nt":
        return None
    ps = os.path.join(HERE, "outlook_upcoming.ps1")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps,
                            "-HoursAhead", str(hours_ahead)],
                           capture_output=True, timeout=90, creationflags=_no_window())
        txt = r.stdout.decode("utf-8", "replace").strip()
        d = json.loads(txt[txt.find("{"):]) if "{" in txt else None
    except Exception as ex:  # timeout, no PowerShell, bad JSON
        log(f"outlook read failed: {ex}")
        return None
    if not d or not d.get("outlook"):
        return None
    items = d.get("items") or []
    return [items] if isinstance(items, dict) else items


def _local(ts: str) -> str:
    """'2026-12-01 09:00:00+01:00' (or naive) -> local '2026-12-01T09:00'."""
    t = dt.datetime.fromisoformat(ts.replace("T", " ").strip())
    if t.tzinfo:
        t = t.astimezone().replace(tzinfo=None)
    return t.strftime("%Y-%m-%dT%H:%M")


def from_feed(events: list[dict], source: str) -> list[dict]:
    out = []
    for e in events:
        try:
            start, end = _local(e["start"]), _local(e.get("end") or e["start"])
        except (KeyError, ValueError):
            continue
        out.append({"id": f"{source}|{e.get('uid') or e.get('title')}|{start.replace('-', '').replace('T', '').replace(':', '')}",
                    "start": start, "end": end, "subject": e.get("title") or "", "location": e.get("location") or "",
                    "organizer": e.get("organizer") or "", "link": e.get("link") or "", "all_day": bool(e.get("all_day")),
                    "cancelled": e.get("status") == "cancelled",
                    "response": "none" if source == "invitation" or e.get("source") == "invitation" else "",
                    "busy": "tentative" if e.get("status") == "tentative" else "", "source": source})
    return out


def read_calendar_link(doc: dict) -> list[dict]:
    url = ((doc.get("settings") or {}).get("calendar") or {}).get("ics_url") or os.environ.get("STELLAR_CALENDAR_URL", "")
    if not url:
        return []
    try:
        return from_feed(cf.upcoming(cf.fetch_url(url), 1, 2), "calendar")
    except Exception as ex:
        log(f"calendar link not read: {ex.__class__.__name__}")
        return []


def read_board(doc: dict) -> list[dict]:
    """Invitations in the mail the board has read, and the board's own Meeting cards."""
    mail = _read_json(os.path.join(DATA, "mail.json"), {}) or {}
    out = from_feed(cf.upcoming(mail.get("events") or [], 1, 2), "invitation")
    for t in doc.get("tasks") or []:
        if t.get("kind") == "meeting" and t.get("date") and t.get("time") and t.get("column") != "done":
            out.append({"id": f"board|{t['id']}|{t['date'].replace('-', '')}{t['time'].replace(':', '')}",
                        "start": f"{t['date']}T{t['time']}", "end": f"{t['date']}T{t.get('end_time') or t['time']}",
                        "subject": t.get("title") or "", "location": "", "link": cf.meeting_link(t.get("notes")),
                        "response": "", "source": "board", "task": t["id"]})
    return out


def merge(lists: list[list[dict]]) -> list[dict]:
    """One window per meeting, even when Outlook, the calendar link and an invitation all have it."""
    seen, out = set(), []
    for lst in lists:
        for it in lst:
            key = ((it.get("subject") or "").strip().lower(), (it.get("start") or "")[:16])
            if key in seen:
                continue
            seen.add(key)
            out.append(it)
    return out


def parse(t: str) -> dt.datetime:
    return dt.datetime.strptime(t[:16], "%Y-%m-%dT%H:%M")


def wanted(it: dict, s: dict) -> bool:
    subj = (it.get("subject") or "").strip()
    if it.get("all_day") and not s["include_all_day"]:
        return False
    if it.get("cancelled") or subj.lower().startswith(("canceled:", "cancelled:", "aflyst:", "abgesagt:", "annulé:")):
        return False
    if it.get("response") == "declined" and not s["include_declined"]:
        return False
    if it.get("busy") == "free" and not s["include_free"]:
        return False
    if s["skip_subject_regex"] and re.search(s["skip_subject_regex"], subj, re.I):
        return False
    return True


# ----------------------------------------------------------------------------- what to show when
class Planner:
    """Decides which meeting windows are due. Pure logic, no GUI (so it can be tested)."""

    def __init__(self, s: dict, state: dict | None = None):
        self.s = s
        self.state = state if state is not None else {}

    def due(self, items: list[dict], now: dt.datetime) -> list[tuple[dict, str]]:
        lead = dt.timedelta(minutes=self.s["lead_minutes"])
        res = []
        for it in items:
            try:
                start = parse(it["start"]); end = parse(it.get("end") or it["start"])
            except (KeyError, ValueError):
                continue
            if end <= start:
                end = start + dt.timedelta(minutes=30)
            if not wanted(it, self.s) or now >= end or now > start + dt.timedelta(minutes=10):
                continue
            st = self.state.setdefault(it["id"], {})
            if st.get("done"):
                continue
            if st.get("snooze_until"):
                if now >= parse(st["snooze_until"]):
                    st.pop("snooze_until")
                    res.append((it, "snoozed"))
                continue
            if not st.get("first") and now >= start - lead:
                st["first"] = True
                if now >= start:
                    st["start_alert"] = True
                res.append((it, "soon" if now < start else "now"))
            elif st.get("first") and self.s["alert_at_start"] and not st.get("start_alert") and now >= start:
                st["start_alert"] = True
                res.append((it, "now"))
        return res

    def dismiss(self, it: dict):
        self.state.setdefault(it["id"], {})["done"] = True

    def snooze(self, it: dict, now: dt.datetime):
        until = now + dt.timedelta(minutes=self.s["snooze_minutes"])
        self.state.setdefault(it["id"], {})["snooze_until"] = until.strftime("%Y-%m-%dT%H:%M:%S")

    def prune(self, now: dt.datetime):
        cut = (now - dt.timedelta(days=2)).strftime("%Y%m%d")
        for k in list(self.state):
            m = re.search(r"\|(\d{8})\d{4}$", k)
            if m and m.group(1) < cut:
                self.state.pop(k)


class UserPlanner:
    """Decides when your own reminders are due. Pure logic, no GUI. Keys look like user|<id>|YYYYMMDDHHMM."""

    def __init__(self, s: dict, state: dict):
        self.s = s
        self.state = state

    @staticmethod
    def key(rem: dict, occ: dt.datetime) -> str:
        return f"user|{rem['id']}|{occ:%Y%m%d%H%M}"

    def due(self, rems: list[dict], now: dt.datetime, showing: set) -> list[tuple[dict, dt.datetime, str]]:
        grace = dt.timedelta(hours=float(self.s.get("missed_grace_hours", 12)))
        res = []
        for rem in rems:
            if not rem.get("active", True):
                continue
            try:
                occ = rm.last_occurrence(rem, now)
                floor = dt.datetime.fromisoformat(rem["updated"]) if rem.get("updated") else None
            except (KeyError, ValueError):
                continue
            if occ is None or now - occ > grace:
                continue
            if floor is not None and occ < floor.replace(second=0, microsecond=0):
                continue  # due before the reminder was made or last changed: not missed
            if (rem.get("last_fired") or "") >= rm.occ_key(occ):
                continue  # the board already showed it (while this program was not running)
            k = self.key(rem, occ)
            if k in showing:
                continue
            st = self.state.setdefault(k, {})
            if st.get("done"):
                continue
            if st.get("snooze_until"):
                if now >= parse(st["snooze_until"]):
                    st.pop("snooze_until")
                    res.append((rem, occ, "snoozed"))
                continue
            st["shown"] = True
            res.append((rem, occ, "missed" if now - occ > dt.timedelta(minutes=3) else "due"))
        return res

    def done(self, rem: dict, occ: dt.datetime):
        self.state.setdefault(self.key(rem, occ), {})["done"] = True

    def snooze(self, rem: dict, occ: dt.datetime, now: dt.datetime, minutes: float):
        until = now + dt.timedelta(minutes=minutes)
        self.state.setdefault(self.key(rem, occ), {})["snooze_until"] = until.strftime("%Y-%m-%dT%H:%M:%S")


def load_state() -> dict:
    return _read_json(STATE_FILE, {}) or {}


def save_state(state: dict):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, STATE_FILE)


# ----------------------------------------------------------------------------- shooting star
def star_points(x: float, y: float, r: float, rot: float, n: int = 5, inner: float = 0.45) -> list[float]:
    """Corner points of an n-pointed star centred on (x, y), for a canvas polygon."""
    import math
    pts = []
    for i in range(2 * n):
        rr = r if i % 2 == 0 else r * inner
        a = rot + i * math.pi / n - math.pi / 2
        pts += [x + rr * math.cos(a), y + rr * math.sin(a)]
    return pts


def star_path(w: int, h: int, seed: float):
    """Start, control and end point of the star's arc: in from the upper left (or right), landing near the middle
    of the screen, where the reminder card then opens."""
    import random
    rnd = random.Random(seed)
    left = rnd.random() < 0.7
    sx = -0.06 * w if left else 1.06 * w
    sy = h * rnd.uniform(0.04, 0.22)
    ex = w * (0.5 + (0.06 if left else -0.06))
    ey = h * 0.36
    cx = (sx + ex) / 2 + (0.04 * w if left else -0.04 * w)
    cy = min(sy, ey) - h * 0.08
    return (sx, sy), (cx, cy), (ex, ey)


def bezier(p0, p1, p2, u: float):
    a, b, c = (1 - u) ** 2, 2 * (1 - u) * u, u ** 2
    return a * p0[0] + b * p1[0] + c * p2[0], a * p0[1] + b * p1[1] + c * p2[1]


def ease(u: float) -> float:
    """Quick start, gentle landing."""
    return 1 - (1 - u) ** 2.4


class ShootingStar:
    """A star with a golden tail that crosses the primary screen on a transparent layer that mouse clicks pass
    through, ends in a small burst of sparkles, then calls on_land(x, y). Any error: on_land is called at once."""

    KEY = "#010203"            # this colour is made transparent
    TAIL = ["#ffffff", "#fffbe8", "#fff3c4", "#ffe7a0", "#ffd977", "#ffcb52", "#f6b93b", "#eaa632", "#dd932c"]
    SPARK = ["#ffffff", "#ffe7a0", "#ffd166", "#9fd8ff", "#c7b8ff"]

    def __init__(self, root, on_land, seconds: float = 1.6):
        import random
        self.tk_root = root
        self.on_land = on_land
        self.seconds = max(0.6, float(seconds))
        self.rnd = random.Random()
        self.landed = False
        try:
            self._build()
        except Exception:
            log("star failed: " + traceback.format_exc().splitlines()[-1])
            self._land()

    def _build(self):
        import tkinter as tk
        r = self.tk_root
        self.w, self.h = r.winfo_screenwidth(), r.winfo_screenheight()
        win = tk.Toplevel(r)
        self.win = win
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=self.KEY)
        try:
            win.attributes("-transparentcolor", self.KEY)   # Windows
        except Exception:
            try:
                win.attributes("-transparent", True)          # macOS
                win.configure(bg="systemTransparent")
            except Exception:
                win.attributes("-alpha", 0.85)               # elsewhere: a see-through layer
        win.geometry(f"{self.w}x{self.h}+0+0")
        self.c = tk.Canvas(win, width=self.w, height=self.h, bg=win.cget("bg"), highlightthickness=0, bd=0)
        self.c.pack()
        win.update_idletasks()
        self._click_through()
        self.p0, self.p1, self.p2 = star_path(self.w, self.h, time.time())
        self.trail = []
        self.sparks = []
        self.t0 = time.perf_counter()
        self.frame()

    def _click_through(self):
        try:
            import ctypes
            u = ctypes.windll.user32
            hwnd = u.GetParent(self.win.winfo_id()) or self.win.winfo_id()
            GWL_EXSTYLE, WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = -20, 0x80000, 0x20, 0x80, 0x8000000
            ex = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
            u.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        except Exception:
            pass  # not Windows: the layer is still transparent, only clicks are caught for 2 seconds

    def _spark(self, x, y, burst=False):
        import math
        a = self.rnd.uniform(0, 2 * math.pi)
        v = self.rnd.uniform(2.5, 7.5) if burst else self.rnd.uniform(0.3, 1.6)
        self.sparks.append({"x": x, "y": y, "vx": math.cos(a) * v, "vy": math.sin(a) * v + (0 if burst else 0.8),
                            "life": self.rnd.uniform(0.5, 1.0), "age": 0.0, "r": self.rnd.uniform(3.5, 7.5),
                            "col": self.rnd.choice(self.SPARK), "rot": self.rnd.uniform(0, 1.5)})

    def frame(self):
        try:
            el = time.perf_counter() - self.t0
            u = min(1.0, el / self.seconds)
            c = self.c
            c.delete("all")
            if u < 1.0:
                x, y = bezier(self.p0, self.p1, self.p2, ease(u))
                self.trail.append((x, y))
                self.trail = self.trail[-46:]
                if self.rnd.random() < 0.55:
                    self._spark(x, y)
            elif not self.landed:
                x, y = self.p2
                for _ in range(34):
                    self._spark(x, y, burst=True)
                self.landed = True
                self.land_at = el
                self.tk_root.after(120, self._land)
            n = len(self.trail)
            fade = 1.0 if not self.landed else max(0.0, 1 - (el - self.land_at) / 0.35)
            segs = []
            for i in range(1, n):
                f = i / n
                w_out = max(1.0, (3 + 24 * f ** 1.4) * fade)
                if w_out <= 1.0 and fade < 0.2:
                    continue
                col = self.TAIL[min(len(self.TAIL) - 1, int((1 - f) * len(self.TAIL)))]
                segs.append((self.trail[i - 1], self.trail[i], f, w_out, col))
            # three passes (glow, golden edge, bright core) so the tail is one smooth ribbon
            for (ax, ay), (bx, by), f, w_out, col in segs:
                if f > 0.35:
                    c.create_line(ax, ay, bx, by, fill="#ffe3a1", width=w_out * 1.7, capstyle="round")
            for (ax, ay), (bx, by), f, w_out, col in segs:
                c.create_line(ax, ay, bx, by, fill="#eaa233", width=w_out, capstyle="round")
            for (ax, ay), (bx, by), f, w_out, col in segs:
                c.create_line(ax, ay, bx, by, fill=col, width=max(1.0, w_out * 0.5), capstyle="round")
            if not self.landed or el - self.land_at < 0.25:
                hx, hy = self.trail[-1] if self.trail else self.p2
                grow = 1.0 if not self.landed else 1 + 3 * (el - self.land_at)
                pulse = 0.88 + 0.12 * abs(((el * 7) % 2) - 1)
                for rr, col in ((34, "#ffe9a8"), (24, "#fff4cf"), (14, "#ffffff")):
                    rr *= grow * pulse
                    c.create_oval(hx - rr, hy - rr, hx + rr, hy + rr, fill=col, outline="#f2b134" if rr > 30 else col)
                c.create_polygon(star_points(hx, hy, 40 * grow, el * 5.5), fill="#ffd166", outline="#c98a1a", width=2)
                c.create_polygon(star_points(hx, hy, 18 * grow, el * 5.5), fill="#ffffff", outline="")
            dtf = 1 / 60
            alive = []
            for s in self.sparks:
                s["age"] += dtf
                if s["age"] >= s["life"]:
                    continue
                s["x"] += s["vx"]; s["y"] += s["vy"]; s["vy"] += 0.12; s["vx"] *= 0.97
                r = s["r"] * (1 - s["age"] / s["life"])
                if r > 0.8:
                    c.create_polygon(star_points(s["x"], s["y"], r * 1.6, s["rot"] + s["age"] * 4, 4, 0.35),
                                     fill=s["col"], outline="")
                alive.append(s)
            self.sparks = alive
            if (self.landed and not self.sparks and fade <= 0) or el > self.seconds + 3:
                self.win.destroy()
                return
            self.win.after(16, self.frame)
        except Exception:
            log("star frame failed: " + traceback.format_exc().splitlines()[-1])
            try:
                self.win.destroy()
            except Exception:
                pass
            self._land()

    def _land(self):
        if getattr(self, "_landed_cb", False):
            return
        self._landed_cb = True
        x, y = getattr(self, "p2", (None, None))
        try:
            self.on_land(x, y)
        except Exception:
            log(traceback.format_exc())


# ----------------------------------------------------------------------------- windows
def describe(it: dict, kind: str, now: dt.datetime) -> tuple[str, str]:
    start = parse(it["start"]); end = parse(it.get("end") or it["start"])
    mins = int(round((start - now).total_seconds() / 60))
    if kind == "now" or mins <= 0:
        head = "Starting now" if mins >= -1 else f"Started {-mins} min ago"
    else:
        head = f"Starts in {mins} min"
    lines = [f"{start:%H:%M}-{end:%H:%M}"]
    if it.get("location"):
        lines.append(it["location"])
    if it.get("organizer"):
        lines.append(f"Organizer: {it['organizer']}")
    note = {"not-responded": "You have not answered this invitation yet",
            "none": "You have not answered this invitation yet" if it.get("source") in ("invitation",) else "",
            "tentative": "You answered Tentative"}.get(it.get("response") or "", "")
    if note:
        lines.append(note)
    src = {"calendar": "from your calendar link", "board": "a meeting card on the board"}.get(it.get("source"))
    if src:
        lines.append(f"({src})")
    return head, "\n".join(lines)


def open_link(url: str):
    try:
        if os.name == "nt":
            os.startfile(url)  # noqa: S606 - opens Teams / Zoom / the browser
        else:
            import webbrowser
            webbrowser.open(url)
    except Exception as ex:
        log(f"open failed: {ex}")


def open_stellar(hash_part: str = ""):
    """Opens Stellar PM (starting it if needed), e.g. at #task/<id>."""
    exe = sys.executable
    if exe.lower().endswith("python.exe") and os.path.isfile(exe[:-10] + "pythonw.exe"):
        exe = exe[:-10] + "pythonw.exe"
    try:
        subprocess.Popen([exe, os.path.join(HERE, "stellar_pm.pyw"), hash_part], cwd=HERE, creationflags=_no_window())
    except OSError as ex:
        log(f"could not open Stellar PM: {ex}")


class App:
    def __init__(self):
        import tkinter as tk
        self.tk = tk
        self.root = tk.Tk()
        self.root.withdraw()
        self.doc = project()
        self.doc_mtime = -1.0
        self.s = settings(self.doc)
        self.state = load_state()
        self.planner = Planner(self.s, self.state)
        self.user = UserPlanner(self.s, self.state)
        self.items: list[dict] = []
        self.outlook_ok = None
        self.last_poll = 0.0
        self.open_windows: dict[str, object] = {}
        self.showing: set[str] = set()
        self.queue_seq = int(rm.read_queue(DATA).get("seq", 0))  # test requests made before this start are old
        self.last_beat = 0.0

    def reload_doc(self):
        try:
            m = os.path.getmtime(os.path.join(DATA, "project.json"))
        except OSError:
            m = 0.0
        if m != self.doc_mtime:
            self.doc_mtime = m
            self.doc = project()
            log(f"{len(self.doc.get('reminders') or [])} reminders of your own loaded")

    def poll(self):
        self.s = settings(self.doc); self.planner.s = self.s; self.user.s = self.s
        lists = []
        if self.s.get("outlook", True):
            got = read_outlook(self.s["hours_ahead"])
            self.outlook_ok = got is not None
            if got:
                lists.append(got)
        lists += [read_calendar_link(self.doc), read_board(self.doc)]
        self.items = merge(lists)
        self.last_poll = time.time()
        log(f"{len(self.items)} meetings in view (outlook: {self.outlook_ok})")

    def tick(self):
        try:
            self.reload_doc()
            if not self.s.get("enabled", True):
                self.s = settings(self.doc)
            else:
                if time.time() - self.last_poll >= self.s["poll_seconds"]:
                    self.poll()
                now = dt.datetime.now()
                for it, kind in self.planner.due(self.items, now):
                    if self.s.get("star_for_meetings") and self.s.get("shooting_star", True):
                        self.star(lambda x, y, it=it, kind=kind: self.show(it, kind, dt.datetime.now()))
                    else:
                        self.show(it, kind, now)
                if self.s.get("user_reminders", True):
                    self.user_tick(now)
                self.planner.prune(now)
                save_state(self.state)
            if time.time() - self.last_beat >= 30:
                self.last_beat = time.time()
                rm.heartbeat(DATA, {"pid": os.getpid(), "outlook": self.outlook_ok,
                                    "star": bool(self.s.get("shooting_star", True)),
                                    "enabled": bool(self.s.get("enabled", True))})
        except Exception:
            log(traceback.format_exc())
        self.root.after(5000, self.tick)

    # ------------------------------------------------------------------------- your own reminders
    def user_tick(self, now: dt.datetime):
        rems = self.doc.get("reminders") or []
        for rem, occ, kind in self.user.due(rems, now, self.showing):
            self.fire_user(rem, occ, kind)
        q = rm.read_queue(DATA)
        if int(q.get("seq", 0)) > self.queue_seq:
            self.queue_seq = int(q.get("seq", 0))
            rem = next((r for r in rems if r.get("id") == q.get("id")), None) if q.get("id") else None
            if rem is None:
                rem = {"id": "test", "title": "This is how your reminders will look",
                       "note": "Set them on the Reminders tab in Stellar PM.", "task": "",
                       "repeat": "none", "date": now.date().isoformat(), "time": now.strftime("%H:%M")}
            self.fire_user(rem, now.replace(second=0, microsecond=0), "test")

    def star(self, then):
        if self.s.get("shooting_star", True):
            ShootingStar(self.root, then, self.s.get("star_seconds", 1.6))
        else:
            then(None, None)

    def fire_user(self, rem: dict, occ: dt.datetime, kind: str):
        k = UserPlanner.key(rem, occ) if kind != "test" else f"test|{time.time()}"
        self.showing.add(k)
        log(f"reminder of your own ({kind}): {occ:%Y-%m-%d %H:%M} {rem.get('title')}")
        self.star(lambda x, y: self.show_user(rem, occ, kind, k, x, y))

    def show_user(self, rem: dict, occ: dt.datetime, kind: str, k: str, x=None, y=None):
        tk = self.tk
        BG, GOLD, INK, SOFT = "#0b1730", "#ffd166", "#ffffff", "#c9d6ea"
        w = tk.Toplevel(self.root)
        self.open_windows[k] = w
        w.title("Reminder: " + (rem.get("title") or ""))
        w.configure(bg=BG, padx=26, pady=20, highlightthickness=2, highlightbackground=GOLD)
        w.attributes("-topmost", True)
        w.resizable(False, False)
        now = dt.datetime.now()
        if kind == "test":
            head = "✦  Test: this is how a reminder looks"
        elif kind == "missed":
            head = f"✦  Reminder (missed at {occ:%H:%M}" + ("" if occ.date() == now.date() else f", {occ:%a %d %b}") + ")"
        elif kind == "snoozed":
            head = f"✦  Reminder (snoozed, was due {occ:%H:%M})"
        else:
            head = f"✦  Reminder  ·  {occ:%H:%M}"
        tk.Label(w, text=head, fg=GOLD, bg=BG, font=("Segoe UI", 13, "bold")).pack(anchor="w")
        tk.Label(w, text=rem.get("title") or "(no text)", fg=INK, bg=BG, wraplength=540, justify="left",
                 font=("Segoe UI", 21, "bold")).pack(anchor="w", pady=(4, 6))
        lines = []
        if rem.get("note"):
            lines.append(rem["note"])
        task = next((t for t in self.doc.get("tasks") or [] if t.get("id") == rem.get("task")), None)
        if task:
            lines.append(f"Card: {task.get('title')}")
        try:
            if (rem.get("repeat") or "none") != "none" and kind != "test":
                lines.append(rm.describe(rem))
        except (KeyError, ValueError):
            pass
        if lines:
            tk.Label(w, text="\n".join(lines), fg=SOFT, bg=BG, justify="left", wraplength=540,
                     font=("Segoe UI", 12)).pack(anchor="w")
        row = tk.Frame(w, bg=BG); row.pack(anchor="w", pady=(16, 0))

        def btn(text, cmd, primary=False):
            b = tk.Button(row, text=text, command=cmd, font=("Segoe UI", 12, "bold" if primary else "normal"),
                          bg=GOLD if primary else "#1d2c4d", fg=BG if primary else INK, activebackground="#ffe29a",
                          relief="flat", padx=14, pady=6, cursor="hand2")
            b.pack(side="left", padx=(0, 10))
            return b

        def close():
            self.open_windows.pop(k, None)
            self.showing.discard(k)
            w.destroy()

        def done():
            if kind != "test":
                self.user.done(rem, occ); save_state(self.state)
            close()

        def snooze(minutes):
            if kind != "test":
                self.user.snooze(rem, occ, dt.datetime.now(), minutes); save_state(self.state)
            close()

        def open_task():
            open_stellar(f"#task/{rem['task']}")
            done()

        sn = float(self.s.get("user_snooze_minutes", 10))
        btn("Done", done, primary=True)
        btn(f"Snooze {int(sn)} min", lambda: snooze(sn))
        btn("Snooze 1 h", lambda: snooze(60))
        if task:
            btn("Open card", open_task)
        w.protocol("WM_DELETE_WINDOW", lambda: snooze(sn))  # closing with X = snooze, so it comes back
        w.bind("<Escape>", lambda e: snooze(sn))
        w.update_idletasks()
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        ww, wh = w.winfo_width(), w.winfo_height()
        if x is None:
            px, py = (sw - ww) // 2, (sh - wh) // 3
        else:  # where the star landed
            px, py = int(x - ww / 2), int(y + 28)
        px = max(10, min(px, sw - ww - 10)); py = max(10, min(py, sh - wh - 60))
        w.geometry(f"+{px}+{py}")
        w.lift(); w.focus_force()
        self.attention(w, alias="SystemAsterisk")

    def show(self, it: dict, kind: str, now: dt.datetime):
        tk = self.tk
        old = self.open_windows.pop(it["id"], None)
        if old is not None:
            try:
                old.destroy()
            except Exception:
                pass
        head, body = describe(it, kind, now)
        log(f"meeting reminder ({kind}): {it.get('start')} {it.get('subject')}")
        w = tk.Toplevel(self.root)
        self.open_windows[it["id"]] = w
        w.title(f"Meeting: {it.get('subject') or ''}")
        w.configure(bg="#0f3b46", padx=26, pady=20)
        w.attributes("-topmost", True)
        w.resizable(False, False)
        tk.Label(w, text=head, fg="#ffd166", bg="#0f3b46", font=("Segoe UI", 15, "bold")).pack(anchor="w")
        tk.Label(w, text=it.get("subject") or "(no subject)", fg="white", bg="#0f3b46", wraplength=520,
                 justify="left", font=("Segoe UI", 20, "bold")).pack(anchor="w", pady=(4, 8))
        tk.Label(w, text=body, fg="#d7eef2", bg="#0f3b46", justify="left", wraplength=520,
                 font=("Segoe UI", 12)).pack(anchor="w")
        row = tk.Frame(w, bg="#0f3b46"); row.pack(anchor="w", pady=(16, 0))

        def btn(text, cmd, primary=False):
            b = tk.Button(row, text=text, command=cmd, font=("Segoe UI", 12, "bold" if primary else "normal"),
                          bg="#ffd166" if primary else "#e8f1f3", fg="#0f3b46", relief="flat", padx=14, pady=6)
            b.pack(side="left", padx=(0, 10))
            return b

        def close():
            self.open_windows.pop(it["id"], None)
            w.destroy()

        def dismiss():
            self.planner.dismiss(it); save_state(self.state); close()

        def snooze():
            self.planner.snooze(it, dt.datetime.now()); save_state(self.state); close()

        def join():
            open_link(it["link"])
            dismiss()

        def open_outlook():
            try:
                subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                  os.path.join(HERE, "outlook_upcoming.ps1"), "-Open", it["entry_id"]],
                                 creationflags=_no_window())
            except Exception as ex:
                log(f"open failed: {ex}")

        if it.get("link"):
            btn("Join", join, primary=True)
        if it.get("entry_id"):
            btn("Open in Outlook", open_outlook)
        if it.get("task"):
            btn("Open card", lambda: (open_stellar(f"#task/{it['task']}"), dismiss()))
        btn(f"Snooze {self.s['snooze_minutes']} min", snooze)
        btn("Dismiss", dismiss, primary=not it.get("link"))
        w.protocol("WM_DELETE_WINDOW", snooze)
        w.bind("<Escape>", lambda e: snooze())
        w.update_idletasks()
        x = (w.winfo_screenwidth() - w.winfo_width()) // 2
        y = (w.winfo_screenheight() - w.winfo_height()) // 3
        w.geometry(f"+{x}+{y}")
        w.lift(); w.focus_force()
        self.attention(w)

    def attention(self, w, alias="SystemExclamation"):
        if self.s.get("sound"):
            try:
                import winsound
                winsound.PlaySound(alias, winsound.SND_ALIAS | winsound.SND_ASYNC)
            except Exception:
                try:
                    w.bell()
                except Exception:
                    pass
        try:  # flash the taskbar button until the window gets focus
            import ctypes
            from ctypes import wintypes

            class FLASHWINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                            ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]
            hwnd = ctypes.windll.user32.GetParent(w.winfo_id())
            fi = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0x3 | 0xC, 0, 0)
            ctypes.windll.user32.FlashWindowEx(ctypes.byref(fi))
        except Exception:
            pass

    def run(self):
        log(f"reminders started (data: {DATA})")
        self.root.after(500, self.tick)
        self.root.mainloop()


def single_instance() -> bool:
    if os.name != "nt":
        return True
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    global _MUTEX
    _MUTEX = k32.CreateMutexW(None, False, "Local\\StellarPM.Reminders")  # kept open for the life of the process
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


if __name__ == "__main__":
    if not single_instance():
        sys.exit(0)
    try:
        App().run()
    except Exception:
        log(traceback.format_exc())
