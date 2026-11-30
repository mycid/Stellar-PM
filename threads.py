"""Build the 'thread' of an activity: the mail, files and tasks that belong to it.

A message or file belongs to an activity when its subject or path contains one
of the activity's keywords (or its title), or when it involves the activity's
people and shares one of its topics. Mail is grouped into conversations by
subject (Re:/Fwd: removed).
"""
from __future__ import annotations

import re

_PREFIX = re.compile(r"^\s*((re|fw|fwd|sv|vs|aw|wg|tr|rv)\s*(\[\d+\])?\s*:\s*)+", re.I)


def conversation_key(subject):
    return " ".join(_PREFIX.sub("", subject or "").lower().split())


def _patterns(activity):
    words = [w for w in (activity.get("keywords") or []) if w.strip()]
    if len(activity.get("title", "")) >= 6:
        words.append(activity["title"])
    if not words:
        return None
    return re.compile(r"(?<![\w])(" + "|".join(re.escape(w.strip()) for w in words) + r")", re.I)


def build(doc, activity_id, mail=None, filemap=None):
    a = next((x for x in doc["activities"] if x["id"] == activity_id), None)
    if not a:
        raise KeyError(activity_id)
    rx = _patterns(a)
    topics = set(a.get("topics") or [])
    emails = {((c.get("fields") or {}).get("email") or "").lower()
              for c in doc["contacts"] if c["id"] in set(a.get("contacts") or [])} - {""}

    def why(text, people=(), item_topics=()):
        if rx and rx.search(text or ""):
            return "keyword"
        if emails & set(people) and topics & set(item_topics):
            return "people + topic"
        return None

    convs = {}
    for m in (mail or {}).get("messages", []):
        people = [p["email"] for p in ([m["from"]] if m.get("from") else []) + m.get("to", []) + m.get("cc", [])]
        reason = why(m.get("subject"), people, m.get("topics", []))
        if not reason:
            continue
        key = conversation_key(m.get("subject"))
        c = convs.setdefault(key, {"subject": _PREFIX.sub("", m.get("subject") or "").strip() or "(no subject)",
                                   "count": 0, "first": m.get("date") or "", "last": m.get("date") or "",
                                   "people": set(), "why": reason})
        c["count"] += 1
        c["first"] = min(c["first"], m.get("date") or c["first"])
        c["last"] = max(c["last"], m.get("date") or "")
        c["people"].update(p for p in people if p in emails or len(c["people"]) < 6)
    conversations = sorted(({**c, "people": sorted(c["people"])} for c in convs.values()),
                           key=lambda c: c["last"], reverse=True)[:100]

    files = []
    contact_ids = set(a.get("contacts") or [])
    for f in (filemap or {}).get("files", []):
        reason = None
        if rx and rx.search(f["path"].replace("_", " ")):
            reason = "keyword"
        elif contact_ids & set(f.get("contacts") or []) and topics & set(f.get("topics") or []):
            reason = "people + topic"
        if reason:
            files.append({"path": f["path"], "modified": f["modified"], "why": reason})
    files.sort(key=lambda f: f["modified"], reverse=True)

    tasks = [t for t in doc["tasks"] if t.get("activity") == a["id"]]
    timeline = ([{"date": c["last"], "type": "mail", "title": c["subject"], "detail": f"{c['count']} messages"} for c in conversations]
                + [{"date": f["modified"], "type": "file", "title": f["path"], "detail": f["why"]} for f in files[:200]]
                + [{"date": t.get("done_at") or t.get("date") or t.get("updated", ""), "type": "task", "title": t["title"],
                    "detail": "done" if t["column"] == "done" else t["column"]} for t in tasks])
    timeline.sort(key=lambda e: e["date"] or "", reverse=True)
    return {"activity": a["id"], "conversations": conversations, "files": files[:200], "tasks": tasks,
            "timeline": timeline[:300], "keywords": a.get("keywords") or []}
