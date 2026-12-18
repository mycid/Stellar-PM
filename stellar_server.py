#!/usr/bin/env python3
"""Stellar PM - a small project-management board for one project team.

Run locally (no sign-in, only reachable from this computer):
    python stellar_server.py

Run shared / hosted (sign-in required):
    python stellar_server.py --set-password      # prints a hash
    STELLAR_PASSWORD_HASH='<hash>' python stellar_server.py --host 0.0.0.0

Environment variables
    STELLAR_PASSWORD_HASH  sign-in password hash (required unless bound to localhost)
    STELLAR_USERNAME       sign-in user name (default "stellar")
    STELLAR_DATA_DIR       where project data is kept (default ./data)
    STELLAR_SECURE_COOKIE  1 when served over HTTPS (set automatically on Render)
    STELLAR_IMAP_PASSWORD  mailbox password / app password for IMAP mode
    ANTHROPIC_API_KEY      optional: lets the board ask Claude to fill in contacts
    PORT                   port to listen on (default 8765)

Only Python's standard library is used. Run exactly one process per data folder.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import getpass
import io
import ipaddress
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlparse

import auth as au
import automation as ato
import calendar_feed as cf
import claude_assist as ca
import filemap as fm
import importer as im
import mail as ml
import network as nw
import reminders as rm
import store as st
import threads as th
import xlsx_export as xe

HERE = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(HERE, "web")
MAX_BODY = 10 * 1024 * 1024
APP = {"store": None, "auth": None, "local": False, "cal": {"at": 0, "events": [], "error": None}}
JOBS_LOCK = threading.Lock()   # one scan / mail fetch at a time
VERSION = "1.1.0"


# ------------------------------------------------------------------ config
def env_bool(name, default="0"):
    v = os.environ.get(name, default).strip().lower()
    if v not in ("0", "1", "true", "false", "yes", "no", "on", "off", ""):
        raise ValueError(f"{name} must be true or false.")
    return v in ("1", "true", "yes", "on")


def is_loopback(host):
    if host in ("localhost",):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def init_app(host, data_dir=None, secure_cookie=None):
    pw_hash = os.environ.get("STELLAR_PASSWORD_HASH", "").strip()
    if pw_hash and not au.valid_password_hash(pw_hash):
        raise ValueError("STELLAR_PASSWORD_HASH is not a valid hash; make one with --set-password.")
    if not pw_hash and not is_loopback(host):
        raise ValueError("Set STELLAR_PASSWORD_HASH before serving on a network address (or use --host 127.0.0.1).")
    dd = data_dir or os.environ.get("STELLAR_DATA_DIR") or os.path.join(HERE, "data")
    APP["store"] = st.Store(dd if os.path.isabs(dd) else os.path.join(HERE, dd))
    APP["local"] = not pw_hash
    secure = env_bool("STELLAR_SECURE_COOKIE", "1" if os.environ.get("RENDER") else "0") if secure_cookie is None else secure_cookie
    APP["auth"] = au.Auth(os.environ.get("STELLAR_USERNAME") or "stellar", pw_hash, hours=12, secure_cookie=secure) if pw_hash else None
    APP["cal"] = {"at": 0, "events": [], "error": None}


# ------------------------------------------------------------------ payloads
def features():
    s = APP["store"].doc["settings"]
    return {"local": APP["local"], "claude_api": ca.available(),
            "imap_password_set": bool(os.environ.get("STELLAR_IMAP_PASSWORD")),
            "windows": os.name == "nt", "version": VERSION,
            "workdir": fm.choose_root(s["workdir"])[1] if (s["workdir"].get("primary") or s["workdir"].get("mirror")) else None}


def state(user=None):
    s = APP["store"]
    fmap, mail = s.filemap(), s.mail()
    return {"doc": s.snapshot(), "user": (user or {}).get("name") or "", "features": features(),
            "filemap": {"scanned_at": fmap.get("scanned_at"), "root": fmap.get("root"), "which": fmap.get("which"),
                        "count": len(fmap.get("files", [])), "truncated": fmap.get("truncated", False)},
            "mail": {"fetched_at": mail.get("fetched_at"), "source": mail.get("source"),
                     "count": len(mail.get("messages", []))},
            "today": dt.date.today().isoformat(), "auto": auto_summary(s.snapshot(), mail)}


def auto_summary(doc, mail):
    cards = APP["store"].arrivals().get("cards", [])
    return {"followups": ato.followups(doc, mail), "stalled": ato.stalled(doc),
            "look": sum(1 for c in cards if c.get("status") == "look")}


def run_automation(s, by, old_map=None, new_map=None):
    """After a scan (or on demand): sort new files, index the custom lists, tag tasks that have no work type yet."""
    doc = s.snapshot()
    if new_map is not None:
        cards = ato.arrivals(old_map, new_map, s.mail(), doc, s.arrivals().get("cards", []))
        a = ato.settings_of(doc["settings"])["arrivals"]
        fresh = []
        if a.get("auto_tasks"):
            for c in cards:
                if c["status"] == "look" and not c.get("task_created"):
                    t = {"title": f"Look at {c['name']}", "column": "later", "priority": "medium",
                         "notes": f"New in the working folder: {c['path']}" + (f" (saved by {c['saved_by']})" if c.get("saved_by") else "")
                                  + ". Created by Stellar PM; delete it if not needed.",
                         "contacts": [c["contact"]] if c.get("contact") else [], "date": dt.date.today().isoformat()}
                    fresh.append(t)
                    c["task_created"] = dt.date.today().isoformat()
        s.save_arrivals({"updated": st.now_iso(), "cards": cards})
        if fresh:
            s.bulk("tasks", fresh, by, f"Created {len(fresh)} tasks for new files")
    root = fm.choose_root(doc["settings"]["workdir"])[0]
    s.save_lists(ato.index_lists(doc["settings"], root))
    doc = s.snapshot()
    auto = ato.settings_of(doc["settings"])
    untagged = []
    for t in doc["tasks"]:
        if t["column"] != "done" and (not t.get("work_type") or not t.get("refs")):
            text = t["title"] + " " + t.get("notes", "")
            wt = t.get("work_type") or ato.classify(auto["work_types"], text)
            rf = t.get("refs") or ato.refs(auto["ref_patterns"], text)
            if wt != t.get("work_type") or rf != t.get("refs"):
                untagged.append(dict(t, work_type=wt, refs=rf))
    if untagged:
        s.bulk("tasks", untagged, by, f"Tagged {len(untagged)} tasks with work type and references")


def automation_view(s):
    doc, mail = s.snapshot(), s.mail()
    li = s.lists()
    return {"arrivals": s.arrivals().get("cards", [])[:300], "followups": ato.followups(doc, mail),
            "stalled": ato.stalled(doc), "indexed_at": li.get("indexed_at"),
            "lists": [{"name": l["name"], "path": l["path"], "what": l.get("what", ""), "rows": len(l.get("rows", [])),
                       "error": l.get("error", "")} for l in li.get("lists", [])]}


def events(force=False):
    s = APP["store"]
    url = s.doc["settings"].get("calendar", {}).get("ics_url") or os.environ.get("STELLAR_CALENDAR_URL", "")
    c = APP["cal"]
    if url and (force or time.time() - c["at"] > 600):
        try:
            c.update(events=cf.fetch_url(url), error=None)
        except Exception as ex:  # keep the last good copy
            c["error"] = f"Calendar link could not be read ({ex.__class__.__name__})."
        c["at"] = time.time()
    found = list(c["events"]) + list(s.mail().get("events", []))
    board = []
    for t in s.doc["tasks"]:
        if t["kind"] == "meeting" and t["date"] and t["time"] and t["column"] != "done":
            board.append({"uid": "task:" + t["id"], "title": t["title"], "start": f"{t['date']} {t['time']}:00",
                          "end": f"{t['date']} {t.get('end_time') or t['time']}:00", "location": "", "source": "board"})
    return {"events": cf.upcoming(cf.dedupe(found + board), 1, 31), "error": c["error"],
            "reminder_minutes": s.doc["settings"].get("reminder_minutes", 5),
            "desktop": rm.desktop_status(s.dir)}


def open_in_os(rel, reveal=False):
    """Open a file or folder of the working folder with the computer's own program (local mode only)."""
    if not APP["local"]:
        raise PermissionError("Files open only when Stellar PM runs on your own computer (local mode).")
    root = APP["store"].filemap().get("root") or fm.choose_root(APP["store"].doc["settings"]["workdir"])[0]
    if not root or not os.path.isdir(root):
        raise FileNotFoundError("The working folder cannot be reached right now.")
    base = os.path.realpath(root)
    full = os.path.realpath(os.path.join(base, *[x for x in str(rel or "").replace("\\", "/").split("/") if x not in ("", ".", "..")]))
    if full != base and not full.startswith(base + os.sep):
        raise PermissionError("That path is outside the working folder.")
    if not os.path.exists(full):
        raise FileNotFoundError("Not found (moved or renamed?). Rescan the folder on the board.")
    if os.environ.get("STELLAR_NO_OPEN"):
        return full
    if sys.platform.startswith("win"):
        if reveal and os.path.isfile(full):
            subprocess.Popen(["explorer", "/select,", full])
        else:
            os.startfile(full)  # noqa: S606 - File Explorer / the file's own program
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", full] if reveal else ["open", full])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(full) if reveal else full])
    return full


def mail_hints(mail):
    hints = {}
    for m in mail.get("messages", []):
        for p in ([m["from"]] if m.get("from") else []) + m.get("to", []) + m.get("cc", []):
            h = hints.setdefault(p["email"], {"subjects": []})
            if m.get("subject") and len(h["subjects"]) < 8 and m["subject"] not in h["subjects"]:
                h["subjects"].append(m["subject"])
    return hints


def contacts_from_csv(text, fields):
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if len(rows) < 2:
        raise st.StoreError("The CSV needs a header row and at least one contact.")
    head = [h.strip().lower() for h in rows[0]]
    lookup = {}
    for f in fields:
        lookup[f["key"].lower()] = f["key"]
        lookup[f["label"].lower()] = f["key"]
    name_cols = [i for i, h in enumerate(head) if h in ("name", "full name", "contact")]
    first = next((i for i, h in enumerate(head) if h in ("first name", "given name")), None)
    last = next((i for i, h in enumerate(head) if h in ("last name", "surname", "family name")), None)
    topic_col = next((i for i, h in enumerate(head) if h in ("topics", "tags")), None)
    notes_col = next((i for i, h in enumerate(head) if h == "notes"), None)
    if not name_cols and first is None:
        raise st.StoreError("The CSV needs a 'Name' column (or 'First name' and 'Last name').")
    out = []
    for r in rows[1:]:
        r = r + [""] * (len(head) - len(r))
        name = r[name_cols[0]].strip() if name_cols else f"{r[first].strip()} {r[last].strip() if last is not None else ''}".strip()
        if not name:
            continue
        flds = {lookup[h]: r[i].strip() for i, h in enumerate(head) if h in lookup and r[i].strip()}
        out.append({"name": name, "fields": flds, "source": "csv",
                    "topics": r[topic_col] if topic_col is not None else [],
                    "notes": r[notes_col] if notes_col is not None else ""})
    return out


# ------------------------------------------------------------------ HTTP
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon",
        ".webmanifest": "application/manifest+json"}
SEC_HEADERS = {
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; form-action 'self'",
}
PUBLIC = {"/login", "/login.html", "/favicon.ico", "/manifest.webmanifest", "/stellar-32.png", "/stellar-64.png",
          "/stellar-192.png", "/stellar-512.png", "/style.css", "/app.js", "/setup-template.json"}


class Handler(BaseHTTPRequestHandler):
    server_version = "StellarPM"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass

    # -- helpers
    def _send(self, code, raw, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        if "Cache-Control" not in (extra or {}):
            self.send_header("Cache-Control", "no-store")
        for k, v in {**SEC_HEADERS, **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _json(self, code, obj, extra=None):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"),
                   "application/json; charset=utf-8", extra)

    def _ip(self):
        # Only trust X-Forwarded-For behind a proxy we know (Render sets RENDER).
        if os.environ.get("RENDER") and self.headers.get("X-Forwarded-For"):
            return self.headers["X-Forwarded-For"].split(",")[0].strip()
        return self.client_address[0]

    def _user(self):
        if APP["local"]:
            return {"name": APP["store"].doc["settings"].get("owner") or "me", "token": ""}
        return APP["auth"].session(self.headers.get("Cookie"))

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n < 0 or n > MAX_BODY:
            raise ValueError("too large")
        return self.rfile.read(n) if n else b""

    def _jbody(self):
        body = json.loads(self._body() or b"{}")
        if not isinstance(body, dict):
            raise ValueError("expected a JSON object")
        return body

    def _static(self, rel):
        f = os.path.abspath(os.path.join(WEB_DIR, rel))
        if os.path.commonpath((WEB_DIR, f)) != WEB_DIR or not os.path.isfile(f):
            return self._json(404, {"error": "not found"})
        with open(f, "rb") as fh:
            self._send(200, fh.read(), MIME.get(os.path.splitext(f)[1], "application/octet-stream"))

    def _download(self, raw, name, ctype):
        self._send(200, raw, ctype, {"Content-Disposition": f"attachment; filename=\"{name}\"; filename*=UTF-8''{quote(name)}"})

    def _file_name(self, ext):
        name = re.sub(r"[^\w\- ]+", "", APP["store"].doc["settings"]["project_name"]).strip().replace(" ", "_") or "project"
        return f"{name}_{dt.date.today().isoformat()}.{ext}"

    # -- GET
    def do_GET(self):
        u = urlparse(self.path)
        p = unquote(u.path)
        try:
            if p in ("/health", "/api/health"):
                return self._json(200, {"ok": True, "version": VERSION})
            if p in PUBLIC:
                if p.startswith("/login"):
                    if APP["local"]:
                        return self._redirect("/")
                    return self._static("login.html")
                return self._static(p.lstrip("/"))
            user = self._user()
            if not user:
                if p.startswith("/api/"):
                    return self._json(401, {"error": "Please sign in again.", "login": True})
                return self._redirect("/login" + ("?next=" + quote(p) if p not in ("/", "") else ""))
            s = APP["store"]
            if p == "/api/state":
                return self._json(200, state(user))
            if p == "/api/files":
                return self._json(200, s.filemap())
            if p == "/api/mail/people":
                doc = s.snapshot()
                known = {(c["fields"].get("email") or "").lower() for c in doc["contacts"]}
                own = [doc["settings"]["email"].get("username", ""), doc["settings"].get("owner_email", "")]
                people = [dict(pp, known=pp["email"] in known) for pp in ml.address_book(s.mail().get("messages", []), own)]
                return self._json(200, {"people": people[:500]})
            if p == "/api/events":
                return self._json(200, events())
            if p == "/api/network":
                return self._json(200, nw.build(s.snapshot(), s.mail(), s.filemap()))
            if p.startswith("/api/thread/"):
                try:
                    return self._json(200, th.build(s.snapshot(), p.rsplit("/", 1)[1], s.mail(), s.filemap()))
                except KeyError:
                    return self._json(404, {"error": "That activity no longer exists."})
            if p == "/api/history":
                return self._json(200, {"history": s.history()})
            if p == "/api/automation":
                return self._json(200, automation_view(s))
            if p == "/api/search":
                from urllib.parse import parse_qs
                qs = parse_qs(u.query)
                q = (qs.get("q") or [""])[0][:200]
                kinds = [k for k in (qs.get("in") or [""])[0].split(",") if k]
                return self._json(200, {"results": ato.search(s.snapshot(), s.filemap(), s.mail(), s.lists(),
                                                              s.arrivals().get("cards", []), q, kinds)})
            if p.startswith("/api/precedents/"):
                doc = s.snapshot()
                t = next((x for x in doc["tasks"] if x["id"] == p.rsplit("/", 1)[1]), None)
                if not t:
                    return self._json(404, {"error": "That task no longer exists."})
                return self._json(200, {"precedents": ato.precedents(doc, t),
                                        "checklist": ato.checklist(doc["settings"], t.get("work_type"))})
            if p == "/api/export.xlsx":
                doc = s.snapshot()
                known = {(c["fields"].get("email") or "").lower() for c in doc["contacts"]}
                own = [doc["settings"]["email"].get("username", ""), doc["settings"].get("owner_email", "")]
                people = [dict(pp, known=pp["email"] in known) for pp in ml.address_book(s.mail().get("messages", []), own)]
                raw = xe.project_workbook(doc, s.filemap(), people)
                return self._download(raw, self._file_name("xlsx"),
                                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            if p == "/api/backup.json":
                return self._download(json.dumps(s.snapshot(), ensure_ascii=False, indent=1).encode("utf-8"),
                                      self._file_name("json"), "application/json")
            if p.startswith("/api/"):
                return self._json(404, {"error": "unknown endpoint"})
            return self._static(p.lstrip("/") or "index.html")
        except st.StoreError as ex:
            return self._json(409, {"error": str(ex)})
        except ValueError as ex:
            return self._json(400, {"error": f"Bad request ({ex})."})
        except Exception:
            return self._json(500, {"error": "Internal server error."})

    def _redirect(self, where):
        self.send_response(302)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # -- POST
    def do_POST(self):
        p = unquote(urlparse(self.path).path)
        try:
            if self.headers.get("X-Stellar") != "1":
                return self._json(403, {"error": "Request refused."})
            if p == "/api/login":
                if APP["local"]:
                    return self._json(200, {"ok": True})
                body = self._jbody()
                A = APP["auth"]
                wait = A.locked_out(self._ip())
                if wait:
                    return self._json(429, {"error": f"Too many wrong passwords. Try again in {wait // 60 + 1} min."})
                tok = A.login(self._ip(), body.get("username"), body.get("password"), body.get("name"))
                if not tok:
                    return self._json(401, {"error": "Wrong user name or password."})
                return self._json(200, {"ok": True}, {"Set-Cookie": A.cookie(tok)})
            user = self._user()
            if not user:
                return self._json(401, {"error": "Please sign in again.", "login": True})
            s, by = APP["store"], user.get("name", "")
            if p == "/api/logout":
                if APP["auth"]:
                    APP["auth"].logout(user["token"])
                    return self._json(200, {"ok": True}, {"Set-Cookie": APP["auth"].cookie("", clear=True)})
                return self._json(200, {"ok": True})
            m = re.fullmatch(r"/api/items/(\w+)(/bulk|/delete)?", p)
            if m:
                kind, action = m.group(1), m.group(2)
                body = self._jbody()
                if action == "/bulk":
                    items = body.get("items")
                    if not isinstance(items, list) or len(items) > 2000:
                        raise ValueError("items must be a list")
                    s.bulk(kind, items, by, body.get("what"))
                elif action == "/delete":
                    s.delete(kind, str(body.get("id") or ""), by)
                else:
                    _, item = s.upsert(kind, body.get("item"), by, body.get("rev"))
                    return self._json(200, {"ok": True, "item": item, **state(user)})
                return self._json(200, {"ok": True, **state(user)})
            if p == "/api/settings":
                s.update_settings(self._jbody(), by)
                APP["cal"]["at"] = 0
                return self._json(200, {"ok": True, **state(user)})
            if p == "/api/restore":
                s.restore(int(self._jbody().get("rev")), by)
                return self._json(200, {"ok": True, **state(user)})
            if p == "/api/backup":
                s.replace_all(json.loads(self._body() or b"{}"), by)
                return self._json(200, {"ok": True, **state(user)})
            if p == "/api/import":
                data = json.loads(self._body() or b"{}")
                _, report = s.apply(lambda doc: im.merge(doc, data), by, "Imported a setup file")
                return self._json(200, {"ok": True, "report": report, **state(user)})
            if p == "/api/scan":
                if not JOBS_LOCK.acquire(blocking=False):
                    return self._json(409, {"error": "A scan or mail fetch is already running."})
                try:
                    doc = s.snapshot()
                    try:
                        result = fm.scan(doc["settings"]["workdir"], doc["settings"]["topics"], doc["contacts"],
                                         doc["settings"].get("ignore_dirs"))
                    except FileNotFoundError as ex:
                        return self._json(409, {"error": str(ex)})
                    old_map = s.filemap()
                    s.save_filemap(result)
                    run_automation(s, by, old_map, result)
                finally:
                    JOBS_LOCK.release()
                return self._json(200, {"ok": True, **state(user)})
            if p == "/api/mail/fetch":
                if not JOBS_LOCK.acquire(blocking=False):
                    return self._json(409, {"error": "A scan or mail fetch is already running."})
                try:
                    doc = s.snapshot()
                    try:
                        result = ml.fetch(doc["settings"]["email"], doc["settings"]["topics"],
                                          os.environ.get("STELLAR_IMAP_PASSWORD"))
                    except ValueError as ex:
                        return self._json(409, {"error": str(ex)})
                    except OSError as ex:
                        return self._json(502, {"error": f"The mail server could not be reached ({ex.__class__.__name__})."})
                    except Exception as ex:
                        return self._json(502, {"error": f"Mail could not be read: {str(ex)[:200]}"})
                    s.save_mail(result)
                finally:
                    JOBS_LOCK.release()
                return self._json(200, {"ok": True, **state(user)})
            if p == "/api/open":
                body = self._jbody()
                try:
                    full = open_in_os(body.get("path"), bool(body.get("reveal")))
                except PermissionError as ex:
                    return self._json(403, {"error": str(ex)})
                except FileNotFoundError as ex:
                    return self._json(404, {"error": str(ex)})
                return self._json(200, {"ok": True, "path": full})
            if p == "/api/reminders/test":
                rid = str(self._jbody().get("id") or "")
                rm.queue_test(s.dir, rid)
                return self._json(200, {"ok": True, "desktop": rm.desktop_status(s.dir)})
            if p == "/api/calendar/refresh":
                return self._json(200, events(force=True))
            if p == "/api/automation/run":
                if not JOBS_LOCK.acquire(blocking=False):
                    return self._json(409, {"error": "A scan or mail fetch is already running."})
                try:
                    run_automation(s, by)
                finally:
                    JOBS_LOCK.release()
                return self._json(200, {"ok": True, "automation": automation_view(s), **state(user)})
            if p == "/api/automation/test":
                body = self._jbody()
                try:
                    import re as _re
                    _re.compile(str(body.get("pattern") or ""))
                except _re.error as ex:
                    return self._json(409, {"error": f"Not a valid pattern ({ex})."})
                return self._json(200, {"matches": ato.refs([{"label": "test", "pattern": str(body.get("pattern"))}],
                                                            str(body.get("text") or "")[:5000])})
            if p in ("/api/arrivals/note", "/api/arrivals/task"):
                body = self._jbody()
                data = s.arrivals()
                card = next((c for c in data.get("cards", []) if c["path"] == body.get("path")), None)
                if not card:
                    return self._json(404, {"error": "That file is no longer in the list."})
                if p == "/api/arrivals/note":
                    card["note"] = str(body.get("note") or "")[:500]
                    if card["status"] == "look" and card["note"]:
                        card["status"] = "reviewed"
                else:
                    s.upsert("tasks", {"title": str(body.get("title") or f"Look at {card['name']}")[:300], "column": "later",
                                       "priority": "medium", "date": dt.date.today().isoformat(),
                                       "notes": f"File in the working folder: {card['path']}" + (f" ({card['note']})" if card.get("note") else ""),
                                       "contacts": [card["contact"]] if card.get("contact") else []}, by)
                    card["task_created"] = dt.date.today().isoformat()
                    if card["status"] == "look":
                        card["status"] = "reviewed"
                s.save_arrivals(data)
                return self._json(200, {"ok": True, "automation": automation_view(s), **state(user)})
            if p == "/api/claude/prep":
                prompt = ato.prep_prompt(s.snapshot())
                if not prompt:
                    return self._json(409, {"error": "There are no cards in Tomorrow."})
                if not self._jbody().get("ask"):
                    return self._json(200, {"prompt": prompt})
                try:
                    return self._json(200, {"prompt": prompt, "answer": ca.ask(prompt)})
                except ValueError as ex:
                    return self._json(409, {"error": str(ex)})
            if p == "/api/contacts/import-csv":
                text = self._body().decode("utf-8-sig", "replace")
                rows = contacts_from_csv(text, s.doc["settings"]["contact_fields"])
                existing = {c["name"].lower() for c in s.doc["contacts"]}
                fresh = [r for r in rows if r["name"].lower() not in existing]
                if fresh:
                    s.bulk("contacts", fresh, by, f"Imported {len(fresh)} contacts from CSV")
                return self._json(200, {"ok": True, "added": len(fresh), "skipped": len(rows) - len(fresh), **state(user)})
            if p == "/api/contacts/from-mail":
                body = self._jbody()
                people = {pp["email"]: pp for pp in ml.address_book(s.mail().get("messages", []))}
                known = {(c["fields"].get("email") or "").lower() for c in s.doc["contacts"]}
                new = []
                for e in body.get("emails") or []:
                    e = str(e).lower()
                    if e in people and e not in known:
                        pp = people[e]
                        new.append({"name": pp["name"] or e.split("@")[0].replace(".", " ").title(),
                                    "fields": {"email": e}, "topics": pp["topics"][:5], "source": "mail"})
                if new:
                    s.bulk("contacts", new, by, f"Added {len(new)} contacts from mail")
                return self._json(200, {"ok": True, "added": len(new), **state(user)})
            if p in ("/api/claude/prompt", "/api/claude/ask"):
                body = self._jbody()
                doc = s.snapshot()
                ids = set(body.get("ids") or [])
                chosen = [c for c in doc["contacts"] if not ids or c["id"] in ids][:60]
                if not chosen:
                    return self._json(409, {"error": "Choose at least one contact."})
                prompt = ca.build_prompt(chosen, doc["settings"]["contact_fields"], doc["settings"]["topics"],
                                         mail_hints(s.mail()), doc["settings"]["project_name"])
                if p == "/api/claude/prompt":
                    return self._json(200, {"prompt": prompt})
                try:
                    reply = ca.ask(prompt)
                    return self._json(200, {"suggestions": ca.parse_reply(reply)})
                except ValueError as ex:
                    return self._json(409, {"error": str(ex)})
            if p == "/api/claude/parse":
                try:
                    return self._json(200, {"suggestions": ca.parse_reply(self._jbody().get("reply") or "")})
                except (ValueError, json.JSONDecodeError) as ex:
                    return self._json(409, {"error": f"Could not read that answer: {ex}"})
            return self._json(404, {"error": "unknown endpoint"})
        except st.Conflict as ex:
            return self._json(409, {"error": str(ex), "conflict": True, **state(self._user())})
        except st.StoreError as ex:
            return self._json(409, {"error": str(ex)})
        except (ValueError, TypeError) as ex:
            return self._json(413 if "too large" in str(ex) else 400, {"error": f"Bad request ({ex})."})
        except Exception:
            return self._json(500, {"error": "Internal server error."})


# ------------------------------------------------------------------ main
def start_in_thread(port=8765, host="127.0.0.1", data_dir=None):
    """Used by the desktop launcher (stellar_pm.pyw): serve in a background thread, return the URL."""
    init_app(host, data_dir)
    srv = ThreadingHTTPServer((host, port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://{host}:{srv.server_address[1]}/"


def set_password():
    pw = getpass.getpass("New board password (12+ characters): ")
    if len(pw) < 12 or pw != getpass.getpass("Again: "):
        print("Not changed (passwords differ or shorter than 12 characters).")
        return
    print("Set this as the STELLAR_PASSWORD_HASH environment variable (keep it private, never commit it):")
    print(au.hash_password(pw))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=os.environ.get("STELLAR_HOST") or ("0.0.0.0" if os.environ.get("RENDER") else "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8765")))
    ap.add_argument("--data", help="data folder (default ./data or STELLAR_DATA_DIR)")
    ap.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    ap.add_argument("--set-password", action="store_true", help="make a password hash for STELLAR_PASSWORD_HASH")
    a = ap.parse_args()
    if a.set_password:
        return set_password()
    try:
        init_app(a.host, a.data)
        srv = ThreadingHTTPServer((a.host, a.port), Handler)
    except (ValueError, st.StoreError, OSError) as ex:
        ap.exit(1, f"Startup error: {ex}\n")
    url = f"http://{'127.0.0.1' if a.host in ('0.0.0.0', '::') else a.host}:{srv.server_address[1]}/"
    print(f"Stellar PM {VERSION} on {url} ({'local, no sign-in' if APP['local'] else 'sign-in required'})", flush=True)
    print(f"Data folder: {APP['store'].dir}", flush=True)
    if not a.no_browser and not os.environ.get("RENDER"):
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
