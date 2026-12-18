"""Automation: work types, reference numbers, custom lists, search, folder arrivals, follow-ups and stalled cards.

Everything here is driven by settings["automation"], which the board's Setup → Automation section edits:

  work_types      kinds of work, each with keywords that recognise it and a checklist of steps people forget
  ref_patterns    reference numbers worth tracking (purchase orders, invoices, contracts...), as regular expressions
  lists           your own lists and trackers (CSV, Excel, JSON) to include in search, by path
  arrivals        how new files in the working folder are sorted: which folders and file types are routine,
                  which names are yours, and whether a task is created for files nobody explained
  follow_up_days  working days to wait before chasing someone
  roll_limit      how many times a card may be postponed before the board asks you to decide

Only Python's standard library is used. Nothing here sends mail or changes files in the working folder.
"""
from __future__ import annotations

import copy
import csv
import datetime as dt
import io
import json
import os
import re
import unicodedata
import zipfile
from xml.etree import ElementTree as ET

DEFAULT_AUTOMATION = {
    "work_types": [
        {"name": "Payments", "keywords": ["invoice", "payment", "receipt", "purchase order", "PO"],
         "checklist": "Invoice shows the order number and the right billing address\nSent to finance\nFollow up until paid"},
        {"name": "Contracts", "keywords": ["contract", "agreement", "subcontract", "terms of reference", "ToR", "MoU"],
         "checklist": "Legal or procurement has seen it\nSigned copy saved in the working folder\nOrder raised before work starts"},
        {"name": "Travel", "keywords": ["mission", "travel", "flight", "visa", "trip"],
         "checklist": "Travel approved before booking\nInvitation letter and insurance\nReceipts in within a week of return"},
        {"name": "Meetings", "keywords": ["meeting", "agenda", "minutes", "workshop"],
         "checklist": "Agenda out the day before\nDecisions written down the same day"},
        {"name": "Reporting", "keywords": ["report", "deliverable", "progress", "indicator"],
         "checklist": "Draft a week before the deadline\nOne reviewer with a clear question\nFinal saved before it is sent"},
        {"name": "Data and results", "keywords": ["results", "data", "analysis", "samples", "lab"],
         "checklist": "Raw files kept\nNo data shared outside the team without agreement"},
        {"name": "Literature", "keywords": ["article", "paper", "journal", "doi", "review"],
         "checklist": "PDF saved with author, year and short title in the name"},
    ],
    "ref_patterns": [
        {"label": "Purchase order", "pattern": r"\bPO[- ]?\d{5,}\b"},
        {"label": "Invoice", "pattern": r"\b(?:INV|invoice)[- #:]?\s?[A-Z]?\d{3,}\b"},
    ],
    "lists": [],
    "arrivals": {
        "routine_folders": ["raw data", "results", "data", "backup", "archive"],
        "routine_types": ["png", "jpg", "jpeg", "gif", "csv", "txt", "log", "zip", "tmp"],
        "my_names": [],
        "auto_tasks": False,
    },
    "follow_up_days": 3,
    "roll_limit": 3,
}

STOP = set("""the and for with from that this have will about what when your their into over under than then they
them been were also only more most very just like such each other some time this that these those page file draft
final version copy new report project team please thanks dear hello regards""".split())
DOC_TYPES = {"docx", "doc", "pdf", "pptx", "ppt", "xlsx", "xls", "xlsm", "odt", "rtf", "msg", "eml"}
DATE_TOK = re.compile(r"(?<!\d)(\d{8}|\d{6}|\d{2}[_.-]\d{2}[_.-]\d{4}|\d{4}[_.-]\d{2}[_.-]\d{2})(?!\d)")
VER_TOK = re.compile(r"(?i)(?:^|[_ .-])(v\d+(?:\.\d+)?|draft\s*\d*|final|rev\d*|\(\d\)|copy|kopi|updated?)(?=$|[_ .-])")
MAX_LIST_ROWS = 5000


# ------------------------------------------------------------------ small helpers
def fold(text):
    return unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()


def words(text, min_len=4):
    return {w for w in re.findall(r"[a-z]{%d,}|\d{4,}" % min_len, fold(text)) if w not in STOP}


def family(name):
    """A file name without dates, version marks and trailing initials: 'Budget_v3_2026-01-12_ab.xlsx' -> 'budget'."""
    stem = os.path.splitext(os.path.basename(name.replace("\\", "/")))[0]
    stem = VER_TOK.sub(" ", DATE_TOK.sub(" ", stem))
    stem = re.sub(r"[_ .-]+", " ", fold(stem)).strip()
    stem = re.sub(r" [a-z]{2,4}$", "", stem) if len(stem.split()) > 1 else stem
    return stem


def add_workdays(day, n):
    d = day
    while n > 0:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def _day(s):
    try:
        return dt.date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def settings_of(settings):
    a = copy.deepcopy(DEFAULT_AUTOMATION)
    cur = (settings or {}).get("automation") or {}
    for k, v in cur.items():
        if k == "arrivals" and isinstance(v, dict):
            a["arrivals"].update(v)
        else:
            a[k] = v
    return a


# ------------------------------------------------------------------ validation (used by store.clean_settings)
def clean(new, old):
    """Validate the Automation section. Raises ValueError with a message people can act on."""
    a = settings_of({"automation": old or {}})
    new = new or {}
    if isinstance(new.get("work_types"), list):
        out, seen = [], set()
        for t in new["work_types"]:
            name = str((t or {}).get("name") or "").strip()[:60]
            if not name or name.lower() in seen:
                continue
            seen.add(name.lower())
            kw = t.get("keywords") or []
            if isinstance(kw, str):
                kw = re.split(r"[,;]", kw)
            out.append({"name": name, "keywords": [k.strip()[:60] for k in kw if k and k.strip()][:40],
                        "checklist": str(t.get("checklist") or "").strip()[:2000]})
        a["work_types"] = out[:40]
    if isinstance(new.get("ref_patterns"), list):
        out = []
        for p in new["ref_patterns"]:
            label = str((p or {}).get("label") or "").strip()[:60]
            pat = str(p.get("pattern") or "").strip()[:300]
            if not label or not pat:
                continue
            try:
                re.compile(pat)
            except re.error as ex:
                raise ValueError(f"The pattern for '{label}' is not a valid regular expression ({ex}).") from None
            out.append({"label": label, "pattern": pat})
        a["ref_patterns"] = out[:20]
    if isinstance(new.get("lists"), list):
        out, seen = [], set()
        for l in new["lists"]:
            name = str((l or {}).get("name") or "").strip()[:80]
            path = str(l.get("path") or "").strip()[:1000]
            if not name or not path or name.lower() in seen:
                continue
            seen.add(name.lower())
            out.append({"name": name, "path": path, "what": str(l.get("what") or "").strip()[:300]})
        a["lists"] = out[:40]
    if isinstance(new.get("arrivals"), dict):
        n = new["arrivals"]
        for k in ("routine_folders", "routine_types", "my_names"):
            if k in n:
                v = n[k]
                if isinstance(v, str):
                    v = re.split(r"[,;]", v)
                a["arrivals"][k] = [x.strip().lower().lstrip(".")[:80] if k == "routine_types" else x.strip()[:80]
                                    for x in v if x and x.strip()][:40]
        if "auto_tasks" in n:
            a["arrivals"]["auto_tasks"] = bool(n["auto_tasks"])
    for k, lo, hi in (("follow_up_days", 1, 30), ("roll_limit", 2, 20)):
        if k in new:
            a[k] = max(lo, min(hi, int(new[k] or lo)))
    return a


# ------------------------------------------------------------------ classification
def classify(work_types, text):
    """The work type whose keywords appear most often in the text, or ''."""
    t = " " + fold(text) + " "
    best, best_n = "", 0
    for wt in work_types or []:
        n = 0
        for k in [wt["name"]] + list(wt.get("keywords") or []):
            k = fold(k).strip()
            if k and re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", t):
                n += 2 if " " in k else 1
        if n > best_n:
            best, best_n = wt["name"], n
    return best


def refs(patterns, text):
    out = []
    for p in patterns or []:
        try:
            rx = re.compile(p["pattern"], re.I)
        except re.error:
            continue
        for m in rx.finditer(text or ""):
            v = re.sub(r"\s+", " ", m.group(0)).strip()
            if v and v.upper() not in (x.upper() for x in out):
                out.append(v)
    return out[:10]


def checklist(settings, work_type):
    for wt in settings_of(settings)["work_types"]:
        if wt["name"] == work_type:
            return [l.strip() for l in wt.get("checklist", "").splitlines() if l.strip()]
    return []


# ------------------------------------------------------------------ custom lists
def _xlsx_rows(path, limit=MAX_LIST_ROWS):
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
        sheets = sorted((n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                        key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
        if not sheets:
            return []
        root = ET.fromstring(z.read(sheets[0]))
    rows = []
    for r in root.iter("{%s}row" % ns["m"]):
        vals = {}
        for c in r.findall("m:c", ns):
            ref = re.match(r"[A-Z]+", c.get("r") or "A")
            col = 0
            for ch in ref.group(0):
                col = col * 26 + ord(ch) - 64
            v = c.find("m:v", ns)
            is_ = c.find("m:is", ns)
            if c.get("t") == "s" and v is not None:
                val = shared[int(v.text)] if v.text and int(v.text) < len(shared) else ""
            elif c.get("t") == "inlineStr" and is_ is not None:
                val = "".join(t.text or "" for t in is_.iter("{%s}t" % ns["m"]))
            else:
                val = v.text if v is not None else ""
            vals[col] = (val or "").strip()
        if vals:
            rows.append([vals.get(i, "") for i in range(1, max(vals) + 1)])
        if len(rows) > limit:
            break
    if not rows:
        return []
    head = [h or f"Column {i + 1}" for i, h in enumerate(rows[0])]
    return [dict(zip(head, r)) for r in rows[1:] if any(r)]


def read_list(path):
    """Rows of a CSV/TSV, Excel (first sheet), JSON (list of objects) or JSON Lines file."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return _xlsx_rows(path)
    if ext in (".csv", ".tsv", ".txt"):
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            text = f.read(20 * 1024 * 1024)
        dialect = "excel-tab" if ext == ".tsv" or text.count("\t") > text.count(",") else "excel"
        return [dict(r) for r in csv.DictReader(io.StringIO(text), dialect=dialect)][:MAX_LIST_ROWS]
    if ext == ".jsonl":
        with open(path, encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()][:MAX_LIST_ROWS]
    if ext == ".json":
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            d = next((v for v in d.values() if isinstance(v, list)), [d])
        return [x for x in d if isinstance(x, dict)][:MAX_LIST_ROWS]
    raise ValueError(f"{os.path.basename(path)}: use a .csv, .tsv, .xlsx, .json or .jsonl file.")


def index_lists(settings, root):
    """Read every custom list. Paths may be absolute or relative to the working folder."""
    out = []
    for l in settings_of(settings)["lists"]:
        path = l["path"] if os.path.isabs(l["path"]) or not root else os.path.join(root, l["path"])
        entry = {"name": l["name"], "path": path, "what": l.get("what", ""), "rows": [], "error": ""}
        try:
            if not os.path.isfile(path):
                raise FileNotFoundError("file not found")
            entry["rows"] = [{k: str(v)[:500] for k, v in r.items() if k is not None and v not in (None, "")}
                             for r in read_list(path)]
        except (OSError, ValueError, zipfile.BadZipFile, ET.ParseError, json.JSONDecodeError) as ex:
            entry["error"] = str(ex)[:200]
        out.append(entry)
    return {"indexed_at": dt.datetime.now().replace(microsecond=0).isoformat(sep=" "), "lists": out}


# ------------------------------------------------------------------ folder arrivals
def _is_routine(f, a):
    folder = fold(f.get("folder", ""))
    if any(fold(x) and fold(x) in folder for x in a["routine_folders"]):
        return f.get("ext") not in ("docx", "doc", "pptx")
    return f.get("ext", "") in set(a["routine_types"]) or f.get("name", "").startswith(("~$", "."))


def arrivals(old_map, new_map, mail, doc, previous=None):
    """New and changed files since the last scan, each with who saved it, the mail it came with and its tasks.

    status: linked   explained by a mail attachment or a task, nothing to read
            look     a document nothing explains (someone else's, or your own upload with no mail)
            routine  data, images, temp files and files in routine folders
            moved    same file name, new folder
    """
    a = settings_of(doc["settings"])["arrivals"]
    if not (old_map or {}).get("scanned_at"):
        return list(previous or [])  # first scan: everything is new, so nothing is "arriving"
    old = {f["path"]: f for f in old_map.get("files", [])}
    new = {f["path"]: f for f in new_map.get("files", [])}
    gone_by_name = {}
    for p, f in old.items():
        if p not in new:
            gone_by_name.setdefault(f["name"].lower(), p)
    mine = {fold(n) for n in a["my_names"] + [doc["settings"].get("owner", "")] if n}
    msgs = (mail or {}).get("messages", [])
    open_tasks = [t for t in doc["tasks"] if t["column"] != "done"]
    patterns = settings_of(doc["settings"])["ref_patterns"]
    by_email = {(c.get("fields") or {}).get("email", "").lower(): c for c in doc["contacts"]}
    by_name = {fold(c["name"]): c for c in doc["contacts"]}
    keep = {c["path"]: c for c in previous or []}
    out = []
    for p, f in new.items():
        o = old.get(p)
        if o and o.get("modified") == f.get("modified"):
            continue
        card = {"path": p, "name": f["name"], "folder": f.get("folder", ""), "change": "changed" if o else "new",
                "modified": f.get("modified", ""), "seen": new_map.get("scanned_at", ""),
                "saved_by": f.get("saved_by", ""), "topics": f.get("topics", []), "mail": None, "tasks": [],
                "refs": refs(patterns, f["name"]), "note": "", "task_created": ""}
        c = by_name.get(fold(card["saved_by"]))
        card["contact"] = c["id"] if c else ""
        fam = family(f["name"])
        md = _day(f.get("modified"))
        # the mail it came with: an attachment of the same name (or an earlier version), or a subject naming it
        best = None
        for m in msgs:
            mday = _day(m.get("date"))
            if md and mday and not (-3 <= (md - mday).days <= 60):
                continue
            for att in m.get("attachments") or []:
                score = 1.0 if att.lower() == f["name"].lower() else (0.9 if fam and family(att) == fam else 0)
                if score and (not best or score > best[0] or (score == best[0] and (m.get("date") or "") > best[1]["date"])):
                    best = (score, {"subject": m.get("subject", ""), "from": (m.get("from") or {}).get("email", ""),
                                    "date": (m.get("date") or "")[:10], "how": "attachment" if score == 1 else "earlier version"})
        if not best and len(fam.split()) >= 2:
            fw = words(fam, 3)
            for m in msgs:
                mday = _day(m.get("date"))
                if md and mday and abs((md - mday).days) > 10:
                    continue
                if len(fw & words(m.get("subject"), 3)) >= max(2, int(0.6 * len(fw))):
                    best = (0.5, {"subject": m.get("subject", ""), "from": (m.get("from") or {}).get("email", ""),
                                  "date": (m.get("date") or "")[:10], "how": "subject"})
                    break
        if best:
            card["mail"] = best[1]
            sender = by_email.get(best[1]["from"])
            if sender and not card["contact"]:
                card["contact"] = sender["id"]
        # its tasks: same reference number, or several shared title words
        fw = words(fam + " " + os.path.basename(card["folder"]))
        hits = []
        for t in open_tasks:
            text = t["title"] + " " + t.get("notes", "")
            score = sum(3 for r in card["refs"] if r.lower() in (text + " " + " ".join(t.get("refs") or [])).lower())
            score += len(fw & words(t["title"])) * 1.0
            if card["contact"] and card["contact"] in (t.get("contacts") or []):
                score += 1
            if score >= 2:
                hits.append((score, t["id"]))
        card["tasks"] = [tid for _, tid in sorted(hits, reverse=True)[:2]]
        is_mine = bool(card["saved_by"]) and fold(card["saved_by"]) in mine
        if card["change"] == "new" and f["name"].lower() in gone_by_name:
            card["status"], card["moved_from"] = "moved", gone_by_name[f["name"].lower()]
        elif _is_routine(f, a):
            card["status"] = "routine"
        elif card["mail"] or card["tasks"]:
            card["status"] = "linked"
        elif f.get("ext") in DOC_TYPES:
            card["status"] = "look"
            card["yours"] = is_mine
        else:
            card["status"] = "routine"
        prev = keep.get(p)
        if prev:
            card["note"] = prev.get("note", "")
            card["task_created"] = prev.get("task_created", "")
            if prev.get("status") == "reviewed" and card["status"] == "look":
                card["status"] = "reviewed"
        keep[p] = card
        out.append(card)
    merged = sorted(keep.values(), key=lambda c: (c.get("seen", ""), c.get("modified", "")), reverse=True)
    return merged[:500]


# ------------------------------------------------------------------ follow-ups and stalled cards
def followups(doc, mail, today=None):
    """Tasks waiting on someone: when to chase them, and whether a reply seems to have arrived."""
    today = today or dt.date.today()
    days_default = settings_of(doc["settings"])["follow_up_days"]
    contacts = {c["id"]: c for c in doc["contacts"]}
    msgs = (mail or {}).get("messages", [])
    due, answered = [], []
    for t in doc["tasks"]:
        if t["column"] == "done" or not t.get("waiting_on"):
            continue
        since = _day(t.get("waiting_since")) or _day(t.get("updated")) or today
        c = contacts.get(t["waiting_on"])
        email = ((c or {}).get("fields") or {}).get("email", "").lower()
        topic = words(t["title"])
        reply = None
        for m in msgs:
            frm = ((m.get("from") or {}).get("email") or "").lower()
            if email and frm == email and (_day(m.get("date")) or since) > since and topic & words(m.get("subject")):
                if not reply or (m.get("date") or "") > reply["date"]:
                    reply = {"date": (m.get("date") or "")[:16], "subject": m.get("subject", "")}
        who = (c or {}).get("name") or t["waiting_on"]
        if reply:
            answered.append({"task": t["id"], "title": t["title"], "who": who, "reply": reply})
            continue
        chase = add_workdays(since, int(t.get("follow_days") or days_default))
        if chase <= today:
            due.append({"task": t["id"], "title": t["title"], "who": who, "since": since.isoformat(),
                        "chase": chase.isoformat()})
    return {"due": sorted(due, key=lambda x: x["chase"]), "answered": answered}


def stalled(doc):
    limit = settings_of(doc["settings"])["roll_limit"]
    out = [{"task": t["id"], "title": t["title"], "times": t.get("postponed", 0)}
           for t in doc["tasks"] if t["column"] != "done" and t.get("postponed", 0) >= limit]
    return sorted(out, key=lambda x: -x["times"])


COL_RANK = {"today": 0, "tomorrow": 1, "later": 2}


def postponed(old, new):
    """New postponement count for a task: +1 when it moves to a later column or its date moves later."""
    n = int((old or {}).get("postponed") or 0)
    if not old or new.get("column") == "done":
        return n
    later_col = COL_RANK.get(new.get("column"), 0) > COL_RANK.get(old.get("column"), 0) and old.get("column") in ("today", "tomorrow")
    later_day = bool(old.get("date") and new.get("date") and new["date"] > old["date"])
    return n + 1 if (later_col or later_day) else n


def precedents(doc, task, limit=5):
    """Finished tasks most like this one: same work type first, then shared title words."""
    tw = words(task.get("title", "") + " " + task.get("notes", ""))
    out = []
    for t in doc["tasks"]:
        if t["column"] != "done" or t["id"] == task.get("id"):
            continue
        score = len(tw & words(t["title"] + " " + t.get("notes", "")))
        if task.get("work_type") and t.get("work_type") == task["work_type"]:
            score += 2
        if score >= 2:
            out.append((score, t.get("done_at", ""), t))
    out.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [{"id": t["id"], "title": t["title"], "done_at": t.get("done_at", ""), "work_type": t.get("work_type", ""),
             "notes": t.get("notes", "")[:300]} for _, _, t in out[:limit]]


# ------------------------------------------------------------------ search
def search(doc, filemap, mail, lists_index, arrival_cards, q, kinds=None, limit=150):
    """One search across tasks (done ones too), contacts, activities, milestones, files, mail, your lists and arrivals.
    Every word must appear; title matches rank first."""
    qw = [w for w in re.findall(r"[\w@.-]+", fold(q)) if w]
    if not qw:
        return []
    kinds = set(kinds or []) or {"task", "contact", "activity", "milestone", "file", "mail", "list", "arrival"}
    names = {c["id"]: c["name"] for c in doc["contacts"]}
    hits = []

    def consider(kind, title, sub, ref, extra=""):
        t, body = fold(title), fold(" ".join([title, sub, extra]))
        if all(w in body for w in qw):
            hits.append({"kind": kind, "title": title[:200], "sub": sub[:240], "ref": ref,
                         "_s": sum(2 for w in qw if w in t) + (1 if kind != "mail" else 0)})

    if "task" in kinds:
        for t in doc["tasks"]:
            sub = " · ".join(x for x in ["done " + t["done_at"][:10] if t["column"] == "done" else t["column"],
                                          t.get("work_type", ""), ", ".join(t.get("refs") or [])] if x)
            consider("task", t["title"], sub, t["id"], t.get("notes", "") + " " + " ".join(names.get(c, "") for c in t.get("contacts", [])))
    if "contact" in kinds:
        for c in doc["contacts"]:
            consider("contact", c["name"], " · ".join(str(v) for v in (c.get("fields") or {}).values()), c["id"], c.get("notes", ""))
    if "activity" in kinds:
        for a in doc["activities"]:
            consider("activity", a["title"], a["status"], a["id"], a.get("notes", "") + " " + " ".join(a.get("keywords") or []))
    if "milestone" in kinds:
        for m in doc["milestones"]:
            consider("milestone", m["title"], m.get("due", ""), m["id"], m.get("notes", ""))
    if "file" in kinds:
        for f in (filemap or {}).get("files", []):
            consider("file", f["name"], f.get("folder", "") + " · " + f.get("modified", "")[:10], f["path"],
                     " ".join(f.get("topics", [])) + " " + f.get("saved_by", ""))
    if "mail" in kinds:
        for m in (mail or {}).get("messages", []):
            frm = (m.get("from") or {})
            consider("mail", m.get("subject", ""), f"{(m.get('date') or '')[:10]} · {frm.get('name') or frm.get('email', '')}",
                     m.get("id", ""), frm.get("email", "") + " " + " ".join(m.get("attachments") or []))
    if "list" in kinds:
        for l in (lists_index or {}).get("lists", []):
            for i, r in enumerate(l.get("rows", [])):
                vals = list(r.values())
                consider("list", " · ".join(vals[:2]) or f"row {i + 2}", l["name"], f"{l['name']}#{i}", " ".join(vals[2:]))
    if "arrival" in kinds:
        for c in arrival_cards or []:
            consider("arrival", c["name"], f"{c['status']} · {c['folder']} · saved by {c.get('saved_by') or '?'}", c["path"],
                     (c.get("mail") or {}).get("subject", "") + " " + c.get("note", ""))
    hits.sort(key=lambda h: -h["_s"])
    for h in hits:
        h.pop("_s")
    return hits[:limit]


# ------------------------------------------------------------------ prepare tomorrow
def prep_prompt(doc):
    """A prompt for Claude: prepare the first real step of each card in Tomorrow."""
    cards = sorted((t for t in doc["tasks"] if t["column"] == "tomorrow"), key=lambda t: t["order"])
    if not cards:
        return ""
    names = {c["id"]: c["name"] for c in doc["contacts"]}
    lines = [f"Project: {doc['settings']['project_name']}. These are tomorrow's cards on my board.",
             "For each card, do the first real step so it is ready when I start: draft the email or document, or list",
             "exactly what I need in front of me to decide (files, numbers, the decision and a suggested answer).",
             "Use the checklist and the earlier work given for each card. Do not commit me to dates, money or decisions.", ""]
    for t in cards:
        lines.append(f"## {t['title']}")
        if t.get("work_type"):
            lines.append(f"Type of work: {t['work_type']}")
        if t.get("refs"):
            lines.append("References: " + ", ".join(t["refs"]))
        people = [names[c] for c in t.get("contacts", []) if c in names]
        if people:
            lines.append("People: " + ", ".join(people))
        if t.get("notes"):
            lines.append("Notes: " + t["notes"][:1500])
        steps = checklist(doc["settings"], t.get("work_type"))
        if steps:
            lines.append("Checklist: " + "; ".join(steps))
        for p in precedents(doc, t, 2):
            lines.append(f"Earlier work like this: {p['title']} (done {p['done_at'][:10]}) {p['notes'][:200]}")
        lines.append("")
    return "\n".join(lines)
