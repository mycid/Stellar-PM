"""Minimal iCalendar (.ics) reader for meeting reminders.

Reads a published calendar link (Outlook, Google and most calendars can
publish one) or invitations found in mail. Daily and weekly repeats are
expanded for the coming weeks; other repeat rules show the first occurrence.
Times are returned as ISO strings: with an offset when the zone is known, or
without one ("floating"), which the browser treats as local time.
"""
from __future__ import annotations

import datetime as dt
import re
import urllib.request

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    ZoneInfo = None
    ZoneInfoNotFoundError = Exception

# Common Windows zone names that Outlook writes into TZID.
WINDOWS_ZONES = {
    "Romance Standard Time": "Europe/Paris", "W. Europe Standard Time": "Europe/Berlin",
    "Central Europe Standard Time": "Europe/Budapest", "Central European Standard Time": "Europe/Warsaw",
    "GMT Standard Time": "Europe/London", "Greenwich Standard Time": "Atlantic/Reykjavik",
    "E. Europe Standard Time": "Europe/Chisinau", "FLE Standard Time": "Europe/Kiev", "GTB Standard Time": "Europe/Bucharest",
    "Eastern Standard Time": "America/New_York", "Central Standard Time": "America/Chicago",
    "Mountain Standard Time": "America/Denver", "Pacific Standard Time": "America/Los_Angeles",
    "E. Africa Standard Time": "Africa/Nairobi", "South Africa Standard Time": "Africa/Johannesburg",
    "W. Central Africa Standard Time": "Africa/Lagos", "India Standard Time": "Asia/Kolkata",
    "China Standard Time": "Asia/Shanghai", "Tokyo Standard Time": "Asia/Tokyo", "AUS Eastern Standard Time": "Australia/Sydney",
    "SE Asia Standard Time": "Asia/Bangkok", "Arabian Standard Time": "Asia/Dubai", "UTC": "UTC",
}
DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
LINK_RX = re.compile(r"https://(?:teams\.microsoft\.com/l/meetup-join/|teams\.live\.com/meet/|[a-z0-9.-]*zoom\.us/[jw]/"
                     r"|meet\.google\.com/|[a-z0-9.-]*webex\.com/)[^\s\"<>\\]+", re.I)


def meeting_link(*texts):
    """First Teams / Zoom / Google Meet / Webex link in the given texts ('' if none)."""
    for t in texts:
        m = LINK_RX.search(t or "")
        if m:
            return m.group(0).rstrip(">).,;")
    return ""
HORIZON_DAYS = 35


def _zone(tzid):
    if not tzid or ZoneInfo is None:
        return None
    tzid = tzid.strip('"')
    for name in (tzid, WINDOWS_ZONES.get(tzid)):
        if not name:
            continue
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError, KeyError):
            continue
    return None


def _parse_dt(value, params):
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        return dt.datetime.strptime(value[:8], "%Y%m%d"), True
    utc = value.endswith("Z")
    d = dt.datetime.strptime(value.rstrip("Z")[:15], "%Y%m%dT%H%M%S")
    if utc:
        return d.replace(tzinfo=dt.timezone.utc), False
    z = _zone(params.get("TZID"))
    return (d.replace(tzinfo=z) if z else d), False


def _iso(d):
    return d.replace(microsecond=0).isoformat(sep=" ")


def _lines(text):
    out = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and out:
            out[-1] += raw[1:]
        elif raw:
            out.append(raw)
    return out


def _prop(line):
    head, _, value = line.partition(":")
    parts = head.split(";")
    params = {}
    for p in parts[1:]:
        k, _, v = p.partition("=")
        params[k.upper()] = v
    return parts[0].upper(), params, value


def _unescape(v):
    return v.replace("\\n", " ").replace("\\N", " ").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\").strip()


def _expand(start, end, rule, exdates, now):
    """Yield occurrence starts for simple DAILY/WEEKLY rules within the horizon."""
    r = dict(p.split("=", 1) for p in rule.split(";") if "=" in p)
    freq = r.get("FREQ")
    if freq not in ("DAILY", "WEEKLY"):
        yield start
        return
    interval = max(1, int(r.get("INTERVAL", "1") or 1))
    count = int(r["COUNT"]) if r.get("COUNT", "").isdigit() else None
    until = None
    if r.get("UNTIL"):
        until, _ = _parse_dt(r["UNTIL"], {})
    byday = [DAYS.index(d[-2:]) for d in r.get("BYDAY", "").split(",") if d[-2:] in DAYS] or [start.weekday()]
    horizon = now + dt.timedelta(days=HORIZON_DAYS)
    n, day = 0, start
    week0 = start - dt.timedelta(days=start.weekday())
    while day <= horizon:
        ok = True
        if freq == "DAILY":
            ok = (day - start).days % interval == 0
        else:
            weeks = ((day - dt.timedelta(days=day.weekday())) - week0).days // 7
            ok = day.weekday() in byday and weeks % interval == 0
        if ok and day >= start:
            if until is not None:
                cmp_day = day if (day.tzinfo is None) == (until.tzinfo is None) else day.replace(tzinfo=None)
                cmp_until = until if (day.tzinfo is None) == (until.tzinfo is None) else until.replace(tzinfo=None)
                if cmp_day > cmp_until:
                    return
            n += 1
            if count is not None and n > count:
                return
            if _iso(day) not in exdates:
                yield day
        day = day + dt.timedelta(days=1)


def parse_ics(text, now=None):
    now = now or dt.datetime.now()
    events, cur = [], None
    for line in _lines(text):
        name, params, value = _prop(line)
        if name == "BEGIN" and value.upper() == "VEVENT":
            cur = {"exdates": set()}
        elif name == "END" and value.upper() == "VEVENT" and cur is not None:
            if "start" in cur:
                events.extend(_finish(cur, now))
            cur = None
        elif cur is not None:
            if name == "SUMMARY":
                cur["title"] = _unescape(value)
            elif name == "LOCATION":
                cur["location"] = _unescape(value)
            elif name in ("DESCRIPTION", "URL", "X-GOOGLE-CONFERENCE"):
                cur["text"] = cur.get("text", "") + " " + value.replace("\\n", " ")
            elif name == "ORGANIZER":
                cur["organizer"] = params.get("CN", "").strip('"') or value.replace("mailto:", "")
            elif name == "UID":
                cur["uid"] = value.strip()
            elif name == "STATUS":
                cur["status"] = value.strip().lower()
            elif name == "DTSTART":
                cur["start"], cur["all_day"] = _parse_dt(value, params)
            elif name == "DTEND":
                cur["end"], _ = _parse_dt(value, params)
            elif name == "RRULE":
                cur["rrule"] = value
            elif name == "EXDATE":
                for v in value.split(","):
                    try:
                        cur["exdates"].add(_iso(_parse_dt(v, params)[0]))
                    except ValueError:
                        pass
            elif name == "RECURRENCE-ID":
                cur["recurrence_id"] = value
    return events


def _finish(ev, now):
    start = ev["start"]
    end = ev.get("end") or start
    length = end - start
    ref = now.astimezone(start.tzinfo) if start.tzinfo else now
    starts = list(_expand(start, end, ev["rrule"], ev["exdates"], ref)) if ev.get("rrule") else [start]
    out = []
    for s in starts:
        if ev.get("status") == "cancelled":
            continue
        out.append({"uid": ev.get("uid", "") + ("" if not ev.get("rrule") else "@" + _iso(s)),
                    "title": ev.get("title") or "(no title)", "start": _iso(s), "end": _iso(s + length),
                    "location": ev.get("location", ""), "all_day": ev.get("all_day", False),
                    "status": ev.get("status", ""), "organizer": ev.get("organizer", ""),
                    "link": meeting_link(ev.get("location"), ev.get("text"))})
    return out


def fetch_url(url, timeout=30):
    if not re.match(r"^(https?|webcal)://", url or "", re.I):
        raise ValueError("The calendar link must start with https://")
    url = re.sub(r"^webcal://", "https://", url, flags=re.I)
    req = urllib.request.Request(url, headers={"User-Agent": "StellarPM/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(10 * 1024 * 1024)
    return parse_ics(raw.decode("utf-8", "replace"))


def dedupe(events):
    """One entry per meeting: the same invitation can arrive several times."""
    seen, out = set(), []
    for e in sorted(events, key=lambda e: e.get("start") or ""):
        keys = {(e.get("uid"), e.get("start")), ((e.get("title") or "").strip().lower(), (e.get("start") or "")[:16])}
        if keys & seen:
            continue
        seen |= keys
        out.append(e)
    return out


def upcoming(events, days_back=1, days_ahead=30):
    lo = (dt.datetime.now() - dt.timedelta(days=days_back)).isoformat(sep=" ")[:16]
    hi = (dt.datetime.now() + dt.timedelta(days=days_ahead)).isoformat(sep=" ")[:16]
    return [e for e in events if lo <= (e.get("start") or "")[:16] <= hi]
