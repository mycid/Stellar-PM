"""JSON storage for one Stellar PM project.

Everything the board edits lives in data/project.json. The file map and mail
index are kept in their own files because they can be large and are rebuilt
from the working folder or mailbox. Every write is atomic, bumps a revision
number and keeps a rolling set of snapshots so a bad edit can be undone.
All access goes through LOCK; run one server process per data folder.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import os
import re
import tempfile
import threading
import uuid

import automation as au

LOCK = threading.RLock()
KEEP_SNAPSHOTS = 60

KINDS = ("tasks", "contacts", "milestones", "activities", "links", "reminders")
REPEATS = ("none", "daily", "weekdays", "weekly", "monthly")
TASK_COLUMNS = ("today", "tomorrow", "later", "done")
PRIORITIES = ("high", "medium", "low")
FIELD_TYPES = ("text", "email", "phone", "url", "date", "number", "select", "longtext")

DEFAULT_TOPICS = [
    {"name": "Planning", "keywords": ["plan", "workplan", "schedule", "timeline"], "color": "#4fd1ff"},
    {"name": "Budget", "keywords": ["budget", "invoice", "cost", "payment"], "color": "#ffb547"},
    {"name": "Reporting", "keywords": ["report", "minutes", "summary", "brief"], "color": "#5cf2a5"},
    {"name": "Meetings", "keywords": ["meeting", "agenda", "workshop", "call"], "color": "#e879f9"},
]
DEFAULT_CONTACT_FIELDS = [
    {"key": "organisation", "label": "Organisation", "type": "text"},
    {"key": "role", "label": "Role", "type": "text"},
    {"key": "email", "label": "Email", "type": "email"},
    {"key": "phone", "label": "Phone", "type": "phone"},
    {"key": "country", "label": "Country", "type": "text"},
    {"key": "relationship", "label": "Relationship", "type": "select",
     "options": ["Team", "Partner", "Funder", "Stakeholder", "Supplier", "Other"]},
]


class StoreError(Exception):
    pass


def now_iso():
    return dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")


def new_id(prefix):
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def slug(text):
    s = re.sub(r"[^a-z0-9]+", "_", (text or "").strip().lower()).strip("_")
    return s[:40] or "field"


def default_project():
    return {
        "schema": 1,
        "rev": 0,
        "settings": {
            "project_name": "My project",
            "owner": "",
            "owner_email": "",
            "setup_done": False,
            "modules": {"tasks": True, "contacts": True, "network": True, "files": True,
                        "email": True, "milestones": True, "activities": True},
            "workdir": {"primary": "", "mirror": ""},
            "email": {"mode": "off", "host": "", "port": 993, "username": "", "folder": "INBOX",
                      "days": 60, "eml_dir": "", "outlook_folder": "Inbox"},
            "topics": copy.deepcopy(DEFAULT_TOPICS),
            "contact_fields": copy.deepcopy(DEFAULT_CONTACT_FIELDS),
            "calendar": {"ics_url": ""},
            "reminder_minutes": 5,
            "ignore_dirs": [".git", "node_modules", "__pycache__", "$RECYCLE.BIN", "System Volume Information"],
            "automation": copy.deepcopy(au.DEFAULT_AUTOMATION),
        },
        "tasks": [], "contacts": [], "milestones": [], "activities": [], "links": [], "reminders": [],
    }


def _atomic_write(path, data):
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as ex:
        raise StoreError(f"{os.path.basename(path)} cannot be read: {ex}") from None


# ------------------------------------------------------------------ cleaning
def _s(v, n=500):
    return ("" if v is None else str(v)).strip()[:n]


def _date(v):
    v = _s(v, 10)
    if not v:
        return ""
    try:
        return dt.date.fromisoformat(v).isoformat()
    except ValueError:
        raise StoreError(f"'{v}' is not a date (use YYYY-MM-DD).") from None


def _time(v):
    v = _s(v, 5)
    if v and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
        raise StoreError(f"'{v}' is not a time (use HH:MM).")
    return v


def _list(v, n=100):
    if isinstance(v, str):
        v = [x for x in re.split(r"[,;]", v)]
    return [_s(x, 200) for x in (v or []) if _s(x, 200)][:n]


def clean_item(kind, item, settings):
    if not isinstance(item, dict):
        raise StoreError("Expected an object.")
    out = {"id": _s(item.get("id"), 40) or new_id(kind[:-1] if kind != "activities" else "act")}
    if kind == "tasks":
        title = _s(item.get("title"), 300)
        if not title:
            raise StoreError("A task needs a title.")
        col = item.get("column") or "later"
        if col not in TASK_COLUMNS:
            raise StoreError(f"Unknown column '{col}'.")
        pr = item.get("priority") or "medium"
        if pr not in PRIORITIES:
            raise StoreError(f"Unknown priority '{pr}'.")
        out.update(title=title, notes=_s(item.get("notes"), 5000), column=col, priority=pr,
                   order=float(item.get("order") or 0), date=_date(item.get("date")), time=_time(item.get("time")),
                   end_time=_time(item.get("end_time")),
                   kind="meeting" if item.get("kind") == "meeting" else "task",
                   topics=_list(item.get("topics")), contacts=_list(item.get("contacts")),
                   activity=_s(item.get("activity"), 40), milestone=_s(item.get("milestone"), 40),
                   done_at=_s(item.get("done_at"), 20) if col == "done" else "")
        if col == "done" and not out["done_at"]:
            out["done_at"] = now_iso()
        # automation fields: a new task without a work type or references gets them from its words
        auto = au.settings_of(settings)
        text = title + " " + out["notes"]
        out["work_type"] = _s(item.get("work_type"), 60) if "work_type" in item else au.classify(auto["work_types"], text)
        out["refs"] = _list(item.get("refs"), 10) if "refs" in item else au.refs(auto["ref_patterns"], text)
        out["waiting_on"] = _s(item.get("waiting_on"), 40)
        out["waiting_since"] = _date(item.get("waiting_since")) if out["waiting_on"] else ""
        if out["waiting_on"] and not out["waiting_since"]:
            out["waiting_since"] = dt.date.today().isoformat()
        fd = item.get("follow_days")
        out["follow_days"] = max(1, min(30, int(fd))) if str(fd or "").strip().isdigit() else 0
        out["postponed"] = max(0, int(item.get("postponed") or 0))
    elif kind == "contacts":
        name = _s(item.get("name"), 200)
        if not name:
            raise StoreError("A contact needs a name.")
        allowed = {f["key"] for f in settings["contact_fields"]}
        fields = {k: _s(v, 2000) for k, v in (item.get("fields") or {}).items() if k in allowed and _s(v, 2000)}
        out.update(name=name, fields=fields, topics=_list(item.get("topics")), notes=_s(item.get("notes"), 10000),
                   source=_s(item.get("source"), 40) or "manual")
    elif kind == "milestones":
        title = _s(item.get("title"), 300)
        if not title:
            raise StoreError("A milestone needs a title.")
        status = item.get("status") or "not started"
        if status not in ("not started", "in progress", "done", "at risk", "delayed"):
            raise StoreError(f"Unknown status '{status}'.")
        out.update(title=title, due=_date(item.get("due")), status=status, owner=_s(item.get("owner"), 200),
                   notes=_s(item.get("notes"), 5000), topics=_list(item.get("topics")))
    elif kind == "activities":
        title = _s(item.get("title"), 300)
        if not title:
            raise StoreError("An activity needs a title.")
        status = item.get("status") or "planned"
        if status not in ("planned", "ongoing", "done", "on hold", "cancelled"):
            raise StoreError(f"Unknown status '{status}'.")
        start, end = _date(item.get("start")), _date(item.get("end"))
        if start and end and end < start:
            raise StoreError("An activity cannot end before it starts.")
        out.update(title=title, start=start, end=end, status=status, owner=_s(item.get("owner"), 200),
                   milestone=_s(item.get("milestone"), 40), topics=_list(item.get("topics")),
                   contacts=_list(item.get("contacts")), notes=_s(item.get("notes"), 5000),
                   keywords=_list(item.get("keywords"), 30))
    elif kind == "reminders":
        title = _s(item.get("title"), 200)
        if not title:
            raise StoreError("A reminder needs a text.")
        time_ = _time(item.get("time"))
        if not time_:
            raise StoreError("A reminder needs a time (HH:MM).")
        repeat = item.get("repeat") or "none"
        if repeat not in REPEATS:
            raise StoreError(f"Unknown repeat '{repeat}'.")
        date = _date(item.get("date"))
        if repeat in ("none", "monthly") and not date:
            raise StoreError("Choose the date for this reminder.")
        days = sorted({int(d) for d in (item.get("days") or []) if str(d).isdigit() and 0 <= int(d) <= 6})
        if repeat == "weekly" and not days:
            raise StoreError("Choose at least one weekday.")
        until = _date(item.get("until"))
        if until and repeat != "none" and date and until < date:
            raise StoreError("'Until' is before the first day.")
        out.update(title=title, note=_s(item.get("note"), 1000), time=time_, date=date, repeat=repeat, days=days,
                   until=until if repeat != "none" else "", task=_s(item.get("task"), 40),
                   active=item.get("active", True) is not False, last_fired=_s(item.get("last_fired"), 20))
    elif kind == "links":
        a, b = _s(item.get("from"), 40), _s(item.get("to"), 40)
        if not a or not b or a == b:
            raise StoreError("A link needs two different activities.")
        out.update({"from": a, "to": b, "kind": item.get("kind") if item.get("kind") in ("depends", "related") else "related",
                    "note": _s(item.get("note"), 500)})
    else:
        raise StoreError(f"Unknown item type '{kind}'.")
    out["updated"] = now_iso()
    return out


def clean_settings(new, old):
    s = copy.deepcopy(old)
    if "project_name" in new:
        s["project_name"] = _s(new["project_name"], 120) or "My project"
    for k in ("owner", "owner_email"):
        if k in new:
            s[k] = _s(new[k], 120).lower() if k == "owner_email" else _s(new[k], 120)
    if "setup_done" in new:
        s["setup_done"] = bool(new["setup_done"])
    if "reminder_minutes" in new:
        s["reminder_minutes"] = max(0, min(120, int(new["reminder_minutes"] or 0)))
    if isinstance(new.get("modules"), dict):
        for k in s["modules"]:
            if k in new["modules"]:
                s["modules"][k] = bool(new["modules"][k])
    if isinstance(new.get("workdir"), dict):
        for k in ("primary", "mirror"):
            if k in new["workdir"]:
                s["workdir"][k] = _s(new["workdir"][k], 1000)
    if isinstance(new.get("email"), dict):
        e = new["email"]
        if "mode" in e:
            if e["mode"] not in ("off", "imap", "outlook", "eml"):
                raise StoreError("Email mode must be off, imap, outlook or eml.")
            s["email"]["mode"] = e["mode"]
        for k in ("host", "username", "folder", "eml_dir", "outlook_folder"):
            if k in e:
                s["email"][k] = _s(e[k], 500)
        for k, lo, hi in (("port", 1, 65535), ("days", 1, 3650)):
            if k in e:
                s["email"][k] = max(lo, min(hi, int(e[k] or lo)))
        if "password" in e:
            raise StoreError("Mail passwords are never stored; set STELLAR_IMAP_PASSWORD on the server instead.")
    if isinstance(new.get("topics"), list):
        topics, seen = [], set()
        for t in new["topics"]:
            name = _s((t or {}).get("name"), 60)
            if not name or name.lower() in seen:
                continue
            seen.add(name.lower())
            color = _s(t.get("color"), 9)
            topics.append({"name": name, "keywords": _list(t.get("keywords"), 50),
                           "color": color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else "#a5b4fc"})
        s["topics"] = topics[:60]
    if isinstance(new.get("contact_fields"), list):
        fields, seen = [], set()
        for f in new["contact_fields"]:
            label = _s((f or {}).get("label"), 60)
            if not label:
                continue
            key = _s(f.get("key"), 40) or slug(label)
            key = slug(key)
            if key in seen or key in ("name", "notes", "topics"):
                continue
            seen.add(key)
            ftype = f.get("type") if f.get("type") in FIELD_TYPES else "text"
            entry = {"key": key, "label": label, "type": ftype}
            if ftype == "select":
                entry["options"] = _list(f.get("options"), 40)
            fields.append(entry)
        s["contact_fields"] = fields[:40]
    if isinstance(new.get("calendar"), dict) and "ics_url" in new["calendar"]:
        url = _s(new["calendar"]["ics_url"], 2000)
        if url and not re.match(r"^(https?|webcal)://", url, re.I):
            raise StoreError("The calendar link must start with https:// or webcal://")
        s["calendar"]["ics_url"] = url
    if isinstance(new.get("ignore_dirs"), list):
        s["ignore_dirs"] = _list(new["ignore_dirs"], 50)
    if isinstance(new.get("automation"), dict):
        try:
            s["automation"] = au.clean(new["automation"], s.get("automation"))
        except ValueError as ex:
            raise StoreError(str(ex)) from None
    return s


# ------------------------------------------------------------------ store
class Store:
    def __init__(self, data_dir: str):
        self.dir = os.path.abspath(data_dir)
        self.path = os.path.join(self.dir, "project.json")
        self.snap_dir = os.path.join(self.dir, "snapshots")
        self.files_path = os.path.join(self.dir, "filemap.json")
        self.mail_path = os.path.join(self.dir, "mail.json")
        self.arrivals_path = os.path.join(self.dir, "arrivals.json")
        self.lists_path = os.path.join(self.dir, "lists.json")
        with LOCK:
            os.makedirs(self.snap_dir, exist_ok=True)
            if not os.path.exists(self.path):
                _atomic_write(self.path, default_project())
            self.doc = self._load()

    def _load(self):
        doc = _read(self.path, None)
        if not isinstance(doc, dict) or doc.get("schema") != 1:
            raise StoreError("project.json is not a Stellar PM project file.")
        base = default_project()
        for k, v in base.items():
            doc.setdefault(k, v)
        for k, v in base["settings"].items():
            doc["settings"].setdefault(k, v)
        for k, v in base["settings"]["modules"].items():
            doc["settings"]["modules"].setdefault(k, v)
        doc["settings"].setdefault("calendar", {"ics_url": ""})
        for k, v in base["settings"]["email"].items():
            doc["settings"]["email"].setdefault(k, v)
        doc["settings"]["automation"] = au.settings_of(doc["settings"])
        return doc

    # -- reading
    def snapshot(self):
        with LOCK:
            return copy.deepcopy(self.doc)

    def filemap(self):
        with LOCK:
            return _read(self.files_path, {"scanned_at": None, "root": None, "files": []})

    def mail(self):
        with LOCK:
            return _read(self.mail_path, {"fetched_at": None, "source": None, "messages": []})

    def history(self):
        with LOCK:
            out = []
            for name in sorted(os.listdir(self.snap_dir), reverse=True):
                m = re.fullmatch(r"r(\d{6})\.json", name)
                if m:
                    meta = _read(os.path.join(self.snap_dir, name), {}).get("_meta", {})
                    out.append({"rev": int(m.group(1)), **meta})
            return out

    # -- writing
    def _commit(self, doc, by, what):
        doc["rev"] = int(doc.get("rev", 0)) + 1
        _atomic_write(self.path, doc)
        snap = dict(doc, _meta={"at": now_iso(), "by": by or "", "what": what[:200]})
        _atomic_write(os.path.join(self.snap_dir, f"r{doc['rev']:06d}.json"), snap)
        snaps = sorted(n for n in os.listdir(self.snap_dir) if n.endswith(".json"))
        for old in snaps[:-KEEP_SNAPSHOTS]:
            os.remove(os.path.join(self.snap_dir, old))
        self.doc = doc
        return doc["rev"]

    def _check_rev(self, rev):
        if rev is not None and int(rev) != self.doc["rev"]:
            raise Conflict(self.doc["rev"])

    def upsert(self, kind, item, by="", rev=None):
        if kind not in KINDS:
            raise StoreError(f"Unknown item type '{kind}'.")
        with LOCK:
            self._check_rev(rev)
            doc = copy.deepcopy(self.doc)
            clean = clean_item(kind, item, doc["settings"])
            items = doc[kind]
            idx = next((i for i, x in enumerate(items) if x["id"] == clean["id"]), None)
            if kind == "tasks" and idx is not None:
                clean["postponed"] = au.postponed(items[idx], clean) if "postponed" not in item or \
                    int(item.get("postponed") or 0) == int(items[idx].get("postponed") or 0) else clean["postponed"]
            if idx is None:
                items.append(clean)
                what = f"Added {kind[:-1]} '{clean.get('title') or clean.get('name') or clean['id']}'"
            else:
                items[idx] = clean
                what = f"Edited {kind[:-1]} '{clean.get('title') or clean.get('name') or clean['id']}'"
            if kind == "links":
                pair = {(l["from"], l["to"]) for l in items if l["id"] != clean["id"]}
                if (clean["from"], clean["to"]) in pair:
                    raise StoreError("Those activities are already linked.")
            return self._commit(doc, by, what), clean

    def bulk(self, kind, items, by="", what=None):
        """Upsert several items at once (used for kanban re-ordering and imports)."""
        if kind not in KINDS:
            raise StoreError(f"Unknown item type '{kind}'.")
        with LOCK:
            doc = copy.deepcopy(self.doc)
            existing = {x["id"]: i for i, x in enumerate(doc[kind])}
            cleaned = [clean_item(kind, it, doc["settings"]) for it in items]
            if kind == "tasks":
                for c, raw in zip(cleaned, items):
                    if c["id"] in existing:
                        old = doc[kind][existing[c["id"]]]
                        if "postponed" not in raw or int(raw.get("postponed") or 0) == int(old.get("postponed") or 0):
                            c["postponed"] = au.postponed(old, c)
            for c in cleaned:
                if c["id"] in existing:
                    doc[kind][existing[c["id"]]] = c
                else:
                    existing[c["id"]] = len(doc[kind])
                    doc[kind].append(c)
            return self._commit(doc, by, what or f"Updated {len(cleaned)} {kind}"), cleaned

    def delete(self, kind, item_id, by=""):
        if kind not in KINDS:
            raise StoreError(f"Unknown item type '{kind}'.")
        with LOCK:
            doc = copy.deepcopy(self.doc)
            before = len(doc[kind])
            doc[kind] = [x for x in doc[kind] if x["id"] != item_id]
            if len(doc[kind]) == before:
                raise StoreError("That item no longer exists.")
            if kind == "activities":
                doc["links"] = [l for l in doc["links"] if item_id not in (l["from"], l["to"])]
                for t in doc["tasks"]:
                    if t.get("activity") == item_id:
                        t["activity"] = ""
            if kind == "milestones":
                for coll in ("activities", "tasks"):
                    for a in doc[coll]:
                        if a.get("milestone") == item_id:
                            a["milestone"] = ""
            if kind == "contacts":
                for coll in ("tasks", "activities"):
                    for a in doc[coll]:
                        a["contacts"] = [c for c in a.get("contacts", []) if c != item_id]
            return self._commit(doc, by, f"Deleted {kind[:-1]} {item_id}")

    def apply(self, fn, by="", what=""):
        """Run fn(doc) on a copy of the project and save it as one change."""
        with LOCK:
            doc = copy.deepcopy(self.doc)
            result = fn(doc)
            return self._commit(doc, by, what), result

    def update_settings(self, new, by=""):
        with LOCK:
            doc = copy.deepcopy(self.doc)
            doc["settings"] = clean_settings(new or {}, doc["settings"])
            return self._commit(doc, by, "Changed settings")

    def restore(self, rev, by=""):
        with LOCK:
            path = os.path.join(self.snap_dir, f"r{int(rev):06d}.json")
            snap = _read(path, None)
            if not snap:
                raise StoreError(f"Revision {rev} is not kept any more.")
            snap.pop("_meta", None)
            snap["rev"] = self.doc["rev"]
            return self._commit(snap, by, f"Restored revision {rev}")

    def replace_all(self, doc, by=""):
        """Load a full backup (project.json) uploaded by the user."""
        if not isinstance(doc, dict) or doc.get("schema") != 1:
            raise StoreError("That is not a Stellar PM backup file.")
        with LOCK:
            base = default_project()
            fresh = copy.deepcopy(base)
            fresh["settings"] = clean_settings(doc.get("settings") or {}, base["settings"])
            for kind in KINDS:
                fresh[kind] = [clean_item(kind, x, fresh["settings"]) for x in doc.get(kind) or []]
            fresh["rev"] = self.doc["rev"]
            return self._commit(fresh, by, "Loaded a backup")

    def save_filemap(self, data):
        with LOCK:
            _atomic_write(self.files_path, data)

    def save_mail(self, data):
        with LOCK:
            _atomic_write(self.mail_path, data)

    def arrivals(self):
        with LOCK:
            return _read(self.arrivals_path, {"cards": []})

    def save_arrivals(self, data):
        with LOCK:
            _atomic_write(self.arrivals_path, data)

    def lists(self):
        with LOCK:
            return _read(self.lists_path, {"indexed_at": None, "lists": []})

    def save_lists(self, data):
        with LOCK:
            _atomic_write(self.lists_path, data)


class Conflict(StoreError):
    def __init__(self, rev):
        super().__init__("Someone else saved in the meantime; reload to see their changes.")
        self.rev = rev
