"""Tests for automation.py and the parts of the store, scan, mail and API that use it."""
import datetime as dt
import email
import email.policy
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import automation as au  # noqa: E402
import filemap as fm  # noqa: E402
import mail as ml  # noqa: E402
import store as st  # noqa: E402
import xlsx_export as xe  # noqa: E402


def make_docx(path, text, saved_by=""):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="w"><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
        if saved_by:
            z.writestr("docProps/core.xml", '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                       f'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>Someone</dc:creator><cp:lastModifiedBy>{saved_by}</cp:lastModifiedBy></cp:coreProperties>')


class Basics(unittest.TestCase):
    def test_classify_refs_family(self):
        types = au.DEFAULT_AUTOMATION["work_types"]
        self.assertEqual(au.classify(types, "Send the invoice for payment"), "Payments")
        self.assertEqual(au.classify(types, "Sign the subcontract and terms of reference"), "Contracts")
        self.assertEqual(au.classify(types, "Water the plants"), "")
        self.assertEqual(au.refs(au.DEFAULT_AUTOMATION["ref_patterns"], "Invoice INV-2041 for PO123456 and PO123456"),
                         ["PO123456", "INV-2041"])
        self.assertEqual(au.family("Budget_v3_2026-01-12_ab.xlsx"), au.family("Budget_final.xlsx"))

    def test_clean_rejects_bad_pattern(self):
        with self.assertRaises(ValueError):
            au.clean({"ref_patterns": [{"label": "Bad", "pattern": "PO(\\d"}]}, {})
        a = au.clean({"work_types": [{"name": "Shipping", "keywords": "courier, customs"}], "roll_limit": 99}, {})
        self.assertEqual(a["work_types"][0]["keywords"], ["courier", "customs"])
        self.assertEqual(a["roll_limit"], 20)

    def test_read_lists(self):
        d = tempfile.mkdtemp()
        try:
            with open(os.path.join(d, "po.csv"), "w", encoding="utf-8") as f:
                f.write("PO,Supplier\nPO100200,Acme Lab\n")
            doc = st.default_project()
            doc["contacts"] = [{"id": "c1", "name": "Ana Silva", "fields": {"email": "ana@x.org"}, "topics": [], "notes": ""}]
            doc["tasks"] = [st.clean_item("tasks", {"title": "Order plates from Acme"}, doc["settings"])]
            with open(os.path.join(d, "book.xlsx"), "wb") as f:
                f.write(xe.project_workbook(doc, {"files": []}, []))
            s = {"automation": {"lists": [{"name": "Orders", "path": "po.csv"}, {"name": "Book", "path": os.path.join(d, "book.xlsx")},
                                          {"name": "Missing", "path": "nope.csv"}]}}
            idx = au.index_lists(s, d)
            by = {l["name"]: l for l in idx["lists"]}
            self.assertEqual(by["Orders"]["rows"], [{"PO": "PO100200", "Supplier": "Acme Lab"}])
            self.assertTrue(by["Book"]["rows"])
            self.assertTrue(by["Missing"]["error"])
            hits = au.search(st.default_project(), {}, {}, idx, [], "acme")
            self.assertEqual(hits[0]["kind"], "list")
        finally:
            shutil.rmtree(d)


class StoreAndScan(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.s = st.Store(os.path.join(self.dir, "data"))

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_task_tagging_and_postponing(self):
        _, t = self.s.upsert("tasks", {"title": "Pay invoice INV-2041", "column": "today"})
        self.assertEqual(t["work_type"], "Payments")
        self.assertEqual(t["refs"], ["INV-2041"])
        _, t = self.s.upsert("tasks", dict(t, column="tomorrow"))
        _, t = self.s.upsert("tasks", dict(t, column="later"))
        _, t = self.s.upsert("tasks", dict(t, column="today"))
        self.assertEqual(t["postponed"], 2)
        _, t = self.s.upsert("tasks", dict(t, date="2026-01-10"))
        _, t = self.s.upsert("tasks", dict(t, date="2026-01-20"))
        self.assertEqual(t["postponed"], 3)
        self.assertEqual(au.stalled(self.s.snapshot())[0]["times"], 3)
        _, t = self.s.upsert("tasks", dict(t, postponed=0))
        self.assertEqual(t["postponed"], 0)
        _, t = self.s.upsert("tasks", dict(t, work_type=""))
        self.assertEqual(t["work_type"], "")  # cleared on purpose stays cleared

    def test_arrivals_and_followups(self):
        root = os.path.join(self.dir, "work")
        os.makedirs(os.path.join(root, "raw data"))
        make_docx(os.path.join(root, "old.docx"), "old")
        doc = self.s.snapshot()
        first = fm.scan({"primary": root}, doc["settings"]["topics"])
        self.assertEqual(au.arrivals({}, first, {}, doc), [])  # first scan: nothing counts as arriving
        time.sleep(0.01)
        make_docx(os.path.join(root, "ToR_survey_v2.docx"), "terms", saved_by="Bo Chen")
        make_docx(os.path.join(root, "Mystery note.docx"), "who knows", saved_by="Bo Chen")
        make_docx(os.path.join(root, "My upload.docx"), "mine", saved_by="Me Myself")
        with open(os.path.join(root, "raw data", "run1.csv"), "w") as f:
            f.write("a,b\n")
        os.makedirs(os.path.join(root, "moved"))
        shutil.move(os.path.join(root, "old.docx"), os.path.join(root, "moved", "old.docx"))
        second = fm.scan({"primary": root}, doc["settings"]["topics"])
        mail = {"messages": [{"id": "m1", "date": dt.date.today().isoformat() + " 09:00", "subject": "ToR for the survey",
                              "from": {"name": "Bo", "email": "bo@x.org"}, "to": [], "cc": [], "attachments": ["ToR_survey_v1.docx"]}]}
        self.s.update_settings({"automation": {"arrivals": {"my_names": "Me Myself"}}})
        cards = {c["name"]: c for c in au.arrivals(first, second, mail, self.s.snapshot())}
        self.assertEqual(cards["ToR_survey_v2.docx"]["status"], "linked")
        self.assertEqual(cards["ToR_survey_v2.docx"]["mail"]["how"], "earlier version")
        self.assertEqual(cards["ToR_survey_v2.docx"]["saved_by"], "Bo Chen")
        self.assertEqual(cards["Mystery note.docx"]["status"], "look")
        self.assertTrue(cards["My upload.docx"]["yours"])
        self.assertEqual(cards["run1.csv"]["status"], "routine")
        self.assertEqual(cards["old.docx"]["status"], "moved")
        # follow-ups: due when nothing came back, answered when the person wrote about it
        _, c = self.s.upsert("contacts", {"name": "Bo Chen", "fields": {"email": "bo@x.org"}})
        past = (dt.date.today() - dt.timedelta(days=10)).isoformat()
        self.s.upsert("tasks", {"title": "Book flights for the mission", "column": "later", "waiting_on": c["id"], "waiting_since": past})
        self.s.upsert("tasks", {"title": "Survey ToR comments", "column": "later", "waiting_on": c["id"], "waiting_since": past})
        fu = au.followups(self.s.snapshot(), mail)
        self.assertEqual([x["title"] for x in fu["due"]], ["Book flights for the mission"])
        self.assertEqual([x["title"] for x in fu["answered"]], ["Survey ToR comments"])

    def test_precedents_and_prep(self):
        self.s.upsert("tasks", {"title": "Pay courier invoice", "column": "done", "notes": "Sent to finance"})
        _, t = self.s.upsert("tasks", {"title": "Pay lab invoice", "column": "tomorrow"})
        p = au.precedents(self.s.snapshot(), t)
        self.assertEqual(p[0]["title"], "Pay courier invoice")
        prompt = au.prep_prompt(self.s.snapshot())
        self.assertIn("Pay lab invoice", prompt)
        self.assertIn("Checklist:", prompt)
        self.assertIn("Earlier work like this: Pay courier invoice", prompt)


class MailAttachments(unittest.TestCase):
    def test_eml_attachment_names(self):
        raw = ("From: a@x.org\nTo: b@y.org\nSubject: Files\nDate: Mon, 2 Nov 2026 10:00:00 +0100\n"
               'Content-Type: multipart/mixed; boundary="B"\n\n--B\nContent-Type: text/plain\n\nHi\n'
               '--B\nContent-Type: application/pdf; name="Report_v2.pdf"\nContent-Disposition: attachment; filename="Report_v2.pdf"\n\nJVBER\n'
               '--B\nContent-Type: image/png\nContent-Disposition: inline; filename="image001.png"\n\nx\n--B--\n')
        msg = email.message_from_string(raw, policy=email.policy.default)
        self.assertEqual(ml._from_message(msg, "1")["attachments"], ["Report_v2.pdf"])


if __name__ == "__main__":
    unittest.main()
