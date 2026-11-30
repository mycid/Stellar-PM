"""Integration tests: run the server on a temporary data folder and call the API."""
import datetime as dt
import email.utils
import http.cookiejar
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import auth  # noqa: E402
import calendar_feed as cf  # noqa: E402
import claude_assist as ca  # noqa: E402
import filemap as fm  # noqa: E402
import mail as ml  # noqa: E402
import network as nw  # noqa: E402
import stellar_server as app  # noqa: E402
import store as st  # noqa: E402


def make_docx(path, text):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="w"><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')


EML = """From: Ana Silva <ana@example.org>
To: Me <me@example.com>, Bo Chen <bo@example.net>
Date: Mon, 2 Nov 2026 10:00:00 +0100
Subject: Budget for the workshop
Message-ID: <{n}@example.org>
Content-Type: multipart/mixed; boundary="XX"

--XX
Content-Type: text/plain

Hello
--XX
Content-Type: text/calendar; method=REQUEST

BEGIN:VCALENDAR
BEGIN:VEVENT
UID:abc{n}
SUMMARY:Steering call
DTSTART:{start}
DTEND:{end}
END:VEVENT
END:VCALENDAR
--XX--
"""


class Base(unittest.TestCase):
    password = None

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = dict(os.environ)
        for k in ("STELLAR_PASSWORD_HASH", "RENDER", "STELLAR_DATA_DIR", "ANTHROPIC_API_KEY"):
            os.environ.pop(k, None)
        host = "127.0.0.1"
        if self.password:
            os.environ["STELLAR_PASSWORD_HASH"] = auth.hash_password(self.password, iters=1000)
        app.init_app(host, os.path.join(self.tmp, "data"))
        self.srv = ThreadingHTTPServer((host, 0), app.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        os.environ.clear()
        os.environ.update(self.env)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def call(self, path, body=None, raw=False, header=True):
        data = None
        headers = {"X-Stellar": "1"} if header else {}
        if body is not None:
            data = body if raw else json.dumps(body).encode()
            headers["Content-Type"] = "text/plain" if raw else "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method="POST" if body is not None else "GET")
        try:
            with self.op.open(req) as r:
                raw_out = r.read()
                return r.status, (json.loads(raw_out) if r.headers.get_content_type() == "application/json" and not path.endswith(".json") else raw_out)
        except urllib.error.HTTPError as ex:
            return ex.code, json.loads(ex.read() or b"{}")


class LocalMode(Base):
    def test_state_and_tasks(self):
        code, s = self.call("/api/state")
        self.assertEqual(code, 200)
        self.assertTrue(s["features"]["local"])
        self.assertFalse(s["doc"]["settings"]["setup_done"])
        code, r = self.call("/api/items/tasks", {"item": {"title": "Write report", "column": "today", "priority": "high"}})
        self.assertEqual(code, 200)
        tid = r["item"]["id"]
        code, r = self.call("/api/items/tasks", {"item": {**r["item"], "column": "tomorrow", "order": 3.5}})
        self.assertEqual(r["doc"]["tasks"][0]["column"], "tomorrow")
        code, r = self.call("/api/items/tasks", {"item": {"title": "x", "column": "nowhere"}})
        self.assertEqual(code, 409)
        code, r = self.call("/api/items/tasks", {"item": {"title": "x", "date": "2026-13-01"}})
        self.assertEqual(code, 409)
        code, r = self.call("/api/items/tasks/delete", {"id": tid})
        self.assertEqual(r["doc"]["tasks"], [])

    def test_csrf_header_required(self):
        code, _ = self.call("/api/items/tasks", {"item": {"title": "x"}}, header=False)
        self.assertEqual(code, 403)

    def test_settings_contacts_csv_and_export(self):
        code, r = self.call("/api/settings", {"project_name": "Ocean", "contact_fields": [
            {"label": "Email", "type": "email"}, {"label": "Organisation", "type": "text"},
            {"label": "Stage", "type": "select", "options": "Lead, Active"}],
            "topics": [{"name": "Budget", "keywords": "invoice, cost", "color": "#ff0000"}]})
        self.assertEqual(code, 200)
        self.assertEqual([f["key"] for f in r["doc"]["settings"]["contact_fields"]], ["email", "organisation", "stage"])
        self.assertEqual(r["doc"]["settings"]["topics"][0]["keywords"], ["invoice", "cost"])
        code, r = self.call("/api/settings", {"email": {"password": "x"}})
        self.assertEqual(code, 409)
        csv_text = "Name,Email,Organisation,Topics\nAna Silva,ana@example.org,Partner Org,Budget\nBo Chen,bo@example.net,,\n"
        code, r = self.call("/api/contacts/import-csv", csv_text.encode(), raw=True)
        self.assertEqual((code, r["added"]), (200, 2))
        code, r = self.call("/api/contacts/import-csv", csv_text.encode(), raw=True)
        self.assertEqual((r["added"], r["skipped"]), (0, 2))
        ana = next(c for c in r["doc"]["contacts"] if c["name"] == "Ana Silva")
        self.assertEqual(ana["fields"]["organisation"], "Partner Org")
        self.assertEqual(ana["topics"], ["Budget"])
        code, raw = self.call("/api/export.xlsx")
        self.assertEqual(code, 200)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIn("xl/worksheets/sheet1.xml", z.namelist())
            book = z.read("xl/workbook.xml").decode()
            self.assertIn('name="Contacts"', book)
            self.assertIn("Ana Silva", "".join(z.read(n).decode() for n in z.namelist() if "worksheets" in n))
        code, raw = self.call("/api/backup.json")
        backup = json.loads(raw)
        self.assertEqual(backup["settings"]["project_name"], "Ocean")
        self.call("/api/settings", {"project_name": "Changed"})
        code, r = self.call("/api/backup", json.dumps(backup).encode(), raw=True)
        self.assertEqual(r["doc"]["settings"]["project_name"], "Ocean")
        code, h = self.call("/api/history")
        self.assertGreaterEqual(len(h["history"]), 4)
        first = h["history"][-1]["rev"]
        code, r = self.call("/api/restore", {"rev": first})
        self.assertEqual(r["doc"]["settings"]["project_name"], "Ocean")
        self.assertEqual(r["doc"]["contacts"], [])

    def test_activities_links_milestones(self):
        _, m = self.call("/api/items/milestones", {"item": {"title": "Kick-off", "due": "2027-01-15"}})
        _, a = self.call("/api/items/activities", {"item": {"title": "Survey", "start": "2027-01-01", "end": "2027-02-01", "milestone": m["item"]["id"]}})
        _, b = self.call("/api/items/activities", {"item": {"title": "Report", "start": "2027-02-02", "end": "2027-03-01"}})
        code, l = self.call("/api/items/links", {"item": {"from": a["item"]["id"], "to": b["item"]["id"], "kind": "depends"}})
        self.assertEqual(code, 200)
        code, _ = self.call("/api/items/links", {"item": {"from": a["item"]["id"], "to": b["item"]["id"]}})
        self.assertEqual(code, 409)
        code, r = self.call("/api/items/activities", {"item": {"title": "Bad", "start": "2027-02-02", "end": "2027-01-01"}})
        self.assertEqual(code, 409)
        code, r = self.call("/api/items/activities/delete", {"id": a["item"]["id"]})
        self.assertEqual(r["doc"]["links"], [])
        code, r = self.call("/api/items/milestones/delete", {"id": m["item"]["id"]})
        self.assertEqual(r["doc"]["milestones"], [])

    def test_filemap_mail_network_events(self):
        work = Path(self.tmp) / "work"
        (work / "Admin").mkdir(parents=True)
        (work / "Admin" / "budget_2027.xlsx").write_bytes(b"not really excel")
        make_docx(work / "Admin" / "minutes.docx", "Meeting with Ana Silva about the invoice")
        (work / "notes.txt").write_text("nothing here")
        (work / ".git").mkdir()
        (work / ".git" / "x.txt").write_text("budget")
        mails = Path(self.tmp) / "mail"
        mails.mkdir()
        start = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=2)).strftime("%Y%m%dT%H%M00Z")
        end = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=3)).strftime("%Y%m%dT%H%M00Z")
        for n in range(3):
            (mails / f"{n}.eml").write_text(EML.format(n=n, start=start, end=end))
        self.call("/api/settings", {"topics": [{"name": "Budget", "keywords": "invoice"}, {"name": "Workshop", "keywords": ""}],
                                    "workdir": {"primary": str(work / "missing"), "mirror": str(work)},
                                    "email": {"mode": "eml", "eml_dir": str(mails)}, "owner_email": "me@example.com"})
        self.call("/api/items/contacts", {"item": {"name": "Ana Silva", "fields": {"email": "ana@example.org"}}})
        code, r = self.call("/api/scan", {})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["filemap"]["which"], "mirror")
        _, files = self.call("/api/files")
        by = {f["path"]: f for f in files["files"]}
        self.assertNotIn(".git/x.txt", by)
        self.assertEqual(by["Admin/budget_2027.xlsx"]["topics"], ["Budget"])
        self.assertEqual(by["Admin/minutes.docx"]["topics"], ["Budget"])
        self.assertEqual(len(by["Admin/minutes.docx"]["contacts"]), 1)
        code, r = self.call("/api/mail/fetch", {})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["mail"]["count"], 3)
        _, people = self.call("/api/mail/people")
        emails = {p["email"]: p for p in people["people"]}
        self.assertNotIn("me@example.com", emails)
        self.assertTrue(emails["ana@example.org"]["known"])
        self.assertEqual(emails["ana@example.org"]["topics"], ["Budget", "Workshop"])
        _, raw = self.call("/api/export.xlsx")
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIn('name="People in mail"', z.read("xl/workbook.xml").decode())
        code, r = self.call("/api/contacts/from-mail", {"emails": ["bo@example.net", "ana@example.org"]})
        self.assertEqual(r["added"], 1)
        _, ev = self.call("/api/events")
        self.assertEqual([e["title"] for e in ev["events"]], ["Steering call"])
        _, net = self.call("/api/network")
        kinds = {n["kind"] for n in net["nodes"]}
        self.assertTrue({"contact", "topic", "folder"} <= kinds)
        self.assertTrue(any(e["why"] == ["mail"] for e in net["edges"]))
        self.assertEqual(net["summary"]["counts"]["contact"], 2)

    def test_claude_prompt_and_parse(self):
        _, c = self.call("/api/items/contacts", {"item": {"name": "Ana Silva", "fields": {"email": "ana@partner.org"}}})
        code, r = self.call("/api/claude/prompt", {"ids": [c["item"]["id"]]})
        self.assertIn("ana@partner.org", r["prompt"])
        reply = 'Sure!\n```json\n[{"id": "%s", "fields": {"organisation": "Partner Org"}, "topics": ["Budget"], "note": "domain"}]\n```' % c["item"]["id"]
        code, r = self.call("/api/claude/parse", {"reply": reply})
        self.assertEqual(r["suggestions"][0]["fields"], {"organisation": "Partner Org"})
        code, r = self.call("/api/claude/ask", {"ids": []})
        self.assertEqual(code, 409)

    def test_static_and_health(self):
        code, r = self.call("/health")
        self.assertTrue(r["ok"])
        code, raw = self.call("/")
        self.assertIn(b"Stellar PM", raw)
        code, r = self.call("/../stellar_server.py")
        self.assertEqual(code, 404)


class NewFeatures(Base):
    def test_reminders_validation(self):
        ok = [{"title": "Timesheet", "time": "16:30", "repeat": "weekly", "days": [4]},
              {"title": "Stand-up", "time": "09:00", "repeat": "weekdays"},
              {"title": "Call bank", "time": "10:15", "repeat": "none", "date": "2026-12-03"},
              {"title": "Rent", "time": "08:00", "repeat": "monthly", "date": "2026-12-31"}]
        for item in ok:
            code, r = self.call("/api/items/reminders", {"item": item})
            self.assertEqual(code, 200, r)
        bad = [{"title": "x", "time": "", "repeat": "daily"}, {"title": "x", "time": "25:00"},
               {"title": "x", "time": "10:00", "repeat": "weekly", "days": []},
               {"title": "x", "time": "10:00", "repeat": "none"}, {"title": "x", "time": "10:00", "repeat": "yearly"}]
        for item in bad:
            code, _ = self.call("/api/items/reminders", {"item": item})
            self.assertEqual(code, 409, item)
        _, raw = self.call("/api/export.xlsx")
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIn('name="Reminders"', z.read("xl/workbook.xml").decode())

    def test_import_template_twice(self):
        data = json.loads((ROOT / "web" / "setup-template.json").read_bytes())
        data["activities"][1]["contacts"].append("Nobody Known")
        code, r = self.call("/api/import", json.dumps(data).encode(), raw=True)
        self.assertEqual(code, 200, r)
        rep, doc = r["report"], r["doc"]
        self.assertEqual(rep["added"]["activities"], 2)
        self.assertEqual(rep["added"]["links"], 1)
        self.assertEqual(rep["added"]["reminders"], 2)
        self.assertIn("Baseline survey: person 'Nobody Known'", rep["unknown"])
        ana = doc["contacts"][0]
        self.assertEqual((ana["fields"]["organisation"], ana["fields"]["relationship"]), ("Example Institute", "Partner"))
        survey = next(a for a in doc["activities"] if a["title"] == "Baseline survey")
        self.assertEqual(survey["contacts"], [ana["id"]])
        self.assertEqual(survey["keywords"], ["baseline", "questionnaire"])
        self.assertEqual(doc["tasks"][0]["activity"], survey["id"])
        self.assertTrue(survey["milestone"])
        code, r = self.call("/api/import", json.dumps(data).encode(), raw=True)
        self.assertEqual((len(r["doc"]["contacts"]), len(r["doc"]["activities"]), len(r["doc"]["links"]), len(r["doc"]["tasks"])), (1, 2, 1, 1))
        self.assertNotIn("activities", r["report"]["added"])
        code, r = self.call("/api/import", b"[1,2]", raw=True)
        self.assertEqual(code, 409)

    def test_thread(self):
        work = Path(self.tmp) / "work"
        work.mkdir()
        (work / "baseline questionnaire v2.docx").write_text("x")
        (work / "unrelated.txt").write_text("x")
        mails = Path(self.tmp) / "mail"
        mails.mkdir()
        for n, subj in enumerate(["Baseline questionnaire", "RE: Baseline questionnaire", "Lunch?"]):
            (mails / f"{n}.eml").write_text(f"From: Ana <ana@example.org>\nTo: me@x.com\nDate: Mon, {n + 1} Nov 2026 10:00:00 +0100\n"
                                            f"Subject: {subj}\nMessage-ID: <{n}@x>\n\nhi\n")
        self.call("/api/settings", {"workdir": {"primary": str(work)}, "email": {"mode": "eml", "eml_dir": str(mails)}})
        self.call("/api/scan", {})
        self.call("/api/mail/fetch", {})
        _, a = self.call("/api/items/activities", {"item": {"title": "Survey", "keywords": "baseline, questionnaire"}})
        _, t = self.call("/api/items/tasks", {"item": {"title": "Pilot test", "activity": a["item"]["id"]}})
        code, th = self.call("/api/thread/" + a["item"]["id"])
        self.assertEqual(code, 200)
        self.assertEqual([(c["subject"], c["count"]) for c in th["conversations"]], [("Baseline questionnaire", 2)])
        self.assertEqual([f["path"] for f in th["files"]], ["baseline questionnaire v2.docx"])
        self.assertEqual([x["title"] for x in th["tasks"]], ["Pilot test"])
        code, _ = self.call("/api/thread/nope")
        self.assertEqual(code, 404)


class DesktopAndOpen(Base):
    def test_events_desktop_status_and_test_queue(self):
        _, ev = self.call("/api/events")
        self.assertFalse(ev["desktop"]["running"])
        import reminders as rm
        rm.heartbeat(os.path.join(self.tmp, "data"), {"outlook": False})
        _, ev = self.call("/api/events")
        self.assertTrue(ev["desktop"]["running"])
        code, r = self.call("/api/reminders/test", {"id": ""})
        self.assertEqual((code, r["desktop"]["running"]), (200, True))
        self.assertEqual(rm.read_queue(os.path.join(self.tmp, "data"))["seq"], 1)

    def test_reminder_until_and_task(self):
        _, t = self.call("/api/items/tasks", {"item": {"title": "Send report"}})
        code, r = self.call("/api/items/reminders", {"item": {"title": "Report", "time": "09:00", "repeat": "daily",
                                                             "date": "2026-12-01", "until": "2026-12-31", "task": t["item"]["id"]}})
        self.assertEqual((code, r["item"]["until"], r["item"]["task"]), (200, "2026-12-31", t["item"]["id"]))
        code, _ = self.call("/api/items/reminders", {"item": {"title": "x", "time": "09:00", "repeat": "daily",
                                                             "date": "2026-12-10", "until": "2026-12-01"}})
        self.assertEqual(code, 409)
        _, r = self.call("/api/items/reminders", {"item": {"title": "Once", "time": "09:00", "repeat": "none",
                                                          "date": "2026-12-10", "until": "2026-12-31"}})
        self.assertEqual(r["item"]["until"], "")

    def test_open_stays_inside_working_folder(self):
        work = Path(self.tmp) / "work"
        (work / "A").mkdir(parents=True)
        (work / "A" / "x.txt").write_text("x")
        (Path(self.tmp) / "secret.txt").write_text("no")
        self.call("/api/settings", {"workdir": {"primary": str(work)}})
        self.call("/api/scan", {})
        os.environ["STELLAR_NO_OPEN"] = "1"
        code, r = self.call("/api/open", {"path": "A/x.txt"})
        self.assertEqual((code, r["path"]), (200, str((work / "A" / "x.txt").resolve())))
        for bad in ("../secret.txt", "A/../../secret.txt"):
            code, _ = self.call("/api/open", {"path": bad})
            self.assertIn(code, (403, 404), bad)
        code, _ = self.call("/api/open", {"path": "A/missing.txt"})
        self.assertEqual(code, 404)

    def test_constellation_page_served(self):
        for path in ("/constellation.html", "/constellation.js", "/constellation.css", "/theme.css"):
            code, raw = self.call(path)
            self.assertEqual(code, 200, path)


class SharedMode(Base):
    password = "correct horse battery"

    def test_login_required(self):
        code, r = self.call("/api/state")
        self.assertEqual(code, 401)
        code, r = self.call("/api/login", {"username": "stellar", "password": "wrong", "name": "T"})
        self.assertEqual(code, 401)
        code, r = self.call("/api/login", {"username": "stellar", "password": self.password, "name": "Trevor"})
        self.assertEqual(code, 200)
        code, r = self.call("/api/items/tasks", {"item": {"title": "Shared"}})
        self.assertEqual(code, 200)
        code, h = self.call("/api/history")
        self.assertEqual(h["history"][0]["by"], "Trevor")

    def test_open_refused_when_shared(self):
        self.call("/api/login", {"username": "stellar", "password": self.password, "name": "T"})
        code, r = self.call("/api/open", {"path": "x"})
        self.assertEqual(code, 403)

    def test_refuses_network_without_password(self):
        os.environ.pop("STELLAR_PASSWORD_HASH", None)
        with self.assertRaises(ValueError):
            app.init_app("0.0.0.0", os.path.join(self.tmp, "d2"))


class Units(unittest.TestCase):
    def test_ics_weekly_recurrence_and_tz(self):
        today = dt.date.today()
        start = (today - dt.timedelta(days=today.weekday())).strftime("%Y%m%d")  # this Monday
        ics = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:w1\r\nSUMMARY:Team sync\r\n"
               f"DTSTART;TZID=Romance Standard Time:{start}T090000\r\nDTEND;TZID=Romance Standard Time:{start}T093000\r\n"
               "RRULE:FREQ=WEEKLY;BYDAY=MO,TH;COUNT=6\r\nEND:VEVENT\r\n"
               "BEGIN:VEVENT\r\nUID:c\r\nSUMMARY:Cancelled\r\nSTATUS:CANCELLED\r\nDTSTART:20300101T100000Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        ev = cf.parse_ics(ics)
        self.assertEqual(len(ev), 6)
        self.assertTrue(all(e["title"] == "Team sync" for e in ev))
        self.assertTrue(ev[0]["start"].endswith(":00+01:00") or ev[0]["start"].endswith(":00+02:00"))

    def test_address_book_filters_noreply(self):
        msgs = [{"from": {"name": "", "email": "no-reply@x.com"}, "to": [{"name": "A", "email": "a@x.com"}], "cc": [], "topics": []}]
        self.assertEqual([p["email"] for p in ml.address_book(msgs)], ["a@x.com"])

    def test_store_conflict(self):
        d = tempfile.mkdtemp()
        try:
            s = st.Store(d)
            s.upsert("tasks", {"title": "a"})
            with self.assertRaises(st.Conflict):
                s.upsert("tasks", {"title": "b"}, rev=0)
        finally:
            shutil.rmtree(d)

    def test_betweenness_bridge(self):
        doc = st.default_project()
        doc["contacts"] = [{"id": i, "name": i, "fields": {}, "topics": []} for i in "abc"]
        doc["activities"] = [{"id": "x", "title": "x", "contacts": ["a", "b"], "topics": []},
                             {"id": "y", "title": "y", "contacts": ["b", "c"], "topics": []}]
        doc["settings"]["topics"] = []
        g = nw.build(doc)
        top = g["summary"]["connectors"][0]
        self.assertEqual(top["label"], "b")

    def test_mbox(self):
        d = tempfile.mkdtemp()
        try:
            recent = email.utils.format_datetime(dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=2))
            with open(os.path.join(d, "All mail.mbox"), "w") as f:
                for n, date in enumerate([recent, "Mon, 1 Jan 2018 10:00:00 +0000"]):
                    f.write(f"From x@y {n}\nFrom: A <a@x.org>\nTo: b@y.org\nDate: {date}\nSubject: S{n}\nMessage-ID: <{n}@x>\n\nbody\n\n")
            msgs, _ = ml.fetch_eml({"eml_dir": d, "days": 30})
            self.assertEqual([m["subject"] for m in msgs], ["S0"])
        finally:
            shutil.rmtree(d)

    def test_parse_reply_rejects_prose(self):
        with self.assertRaises(ValueError):
            ca.parse_reply("I could not help")

    def test_choose_root(self):
        self.assertIsNone(fm.choose_root({"primary": "", "mirror": ""})[0])


if __name__ == "__main__":
    unittest.main()
