"""Merge a setup file (e.g. one Claude wrote for you) into the project.

The file is JSON with any of these lists; everything is optional and items are
matched by name/title, so importing the same file twice changes nothing:

{
  "project_name": "...",
  "topics":     [{"name": "Budget", "keywords": ["invoice", "cost"], "color": "#ffb547"}],
  "contact_fields": [{"label": "Organisation", "type": "text"}],
  "contacts":   [{"name": "Ana Silva", "email": "ana@x.org", "organisation": "X", "topics": ["Budget"]}],
  "milestones": [{"title": "Inception report", "due": "2027-01-31", "status": "not started"}],
  "activities": [{"title": "Baseline survey", "start": "2027-01-05", "end": "2027-03-01",
                  "milestone": "Inception report", "contacts": ["Ana Silva"], "topics": ["Planning"],
                  "keywords": ["survey", "questionnaire"], "depends_on": ["Ethics approval"]}],
  "tasks":      [{"title": "Send survey draft", "column": "today", "priority": "high"}],
  "reminders":  [{"title": "Timesheet", "time": "16:30", "repeat": "weekly", "days": [4]}],
  "work_types": [{"name": "Shipments", "keywords": ["courier", "customs"], "checklist": "Permits first\nTracking number saved"}],
  "ref_patterns": [{"label": "Contract", "pattern": "\\bC-\\d{4}\\b"}],
  "lists":      [{"name": "Purchase orders", "path": "Finance/orders.xlsx", "what": "PO number, supplier, amount"}]
}
People, milestones and dependencies are referred to by name; unknown names are
reported back rather than guessed.
"""
from __future__ import annotations

import store as st


def _norm(s):
    return " ".join(str(s or "").lower().split())


def merge(doc, data):
    if not isinstance(data, dict):
        raise st.StoreError("The setup file must be a JSON object.")
    report = {"added": {}, "updated": {}, "unknown": []}
    bump = lambda key, kind: report[key].__setitem__(kind, report[key].get(kind, 0) + 1)  # noqa: E731
    s = doc["settings"]

    new_settings = {}
    if data.get("project_name"):
        new_settings["project_name"] = data["project_name"]
    if isinstance(data.get("topics"), list):
        topics = {t["name"].lower(): dict(t) for t in s["topics"]}
        order = [t["name"].lower() for t in s["topics"]]
        for t in data["topics"]:
            name = str((t or {}).get("name") or "").strip()
            if not name:
                continue
            kw = t.get("keywords") or []
            kw = [k.strip() for k in (kw.split(",") if isinstance(kw, str) else kw) if str(k).strip()]
            cur = topics.get(name.lower())
            if cur:
                cur["keywords"] = list(dict.fromkeys(cur["keywords"] + kw))
                bump("updated", "topics")
            else:
                topics[name.lower()] = {"name": name, "keywords": kw, "color": t.get("color") or "#a5b4fc"}
                order.append(name.lower())
                bump("added", "topics")
        new_settings["topics"] = [topics[k] for k in order]
    if isinstance(data.get("contact_fields"), list):
        fields = list(s["contact_fields"])
        have = {f["label"].lower() for f in fields} | {f["key"] for f in fields}
        for f in data["contact_fields"]:
            label = str((f or {}).get("label") or "").strip()
            if label and label.lower() not in have and st.slug(label) not in have:
                fields.append(f)
                bump("added", "contact_fields")
        new_settings["contact_fields"] = fields
    # automation: types of work, reference patterns and lists are matched by name; nothing is removed
    auto = dict(s.get("automation") or {})
    changed = False
    for key, name_key in (("work_types", "name"), ("ref_patterns", "label"), ("lists", "name")):
        if isinstance(data.get(key), list):
            cur = list(auto.get(key) or [])
            have = {str(x.get(name_key, "")).lower() for x in cur}
            for x in data[key]:
                n = str((x or {}).get(name_key) or "").strip()
                if n and n.lower() not in have:
                    cur.append(x)
                    have.add(n.lower())
                    bump("added", key)
                    changed = True
            auto[key] = cur
    if changed:
        new_settings["automation"] = auto
    if new_settings:
        doc["settings"] = st.clean_settings(new_settings, s)
        s = doc["settings"]

    # contacts: match by email, then by name; top-level keys that are field names go into fields
    field_of = {}
    for f in s["contact_fields"]:
        field_of[f["key"]] = f["key"]
        field_of[f["label"].lower()] = f["key"]
    by_name = {_norm(c["name"]): c for c in doc["contacts"]}
    by_email = {(c["fields"].get("email") or "").lower(): c for c in doc["contacts"] if c["fields"].get("email")}
    for raw in data.get("contacts") or []:
        if not isinstance(raw, dict) or not raw.get("name"):
            continue
        fields = dict(raw.get("fields") or {})
        for k, v in raw.items():
            if k.lower() in field_of and v:
                fields[field_of[k.lower()]] = v
        fields = {field_of.get(k.lower(), k): str(v) for k, v in fields.items() if v}
        cur = by_email.get((fields.get("email") or "").lower()) or by_name.get(_norm(raw["name"]))
        if cur:
            for k, v in fields.items():
                cur["fields"].setdefault(k, v)
                if not cur["fields"][k]:
                    cur["fields"][k] = v
            cur["topics"] = list(dict.fromkeys(cur["topics"] + list(raw.get("topics") or [])))
            if raw.get("notes") and not cur.get("notes"):
                cur["notes"] = raw["notes"]
            bump("updated", "contacts")
        else:
            c = st.clean_item("contacts", {"name": raw["name"], "fields": fields, "topics": raw.get("topics") or [],
                                           "notes": raw.get("notes") or "", "source": "import"}, s)
            doc["contacts"].append(c)
            by_name[_norm(c["name"])] = c
            if fields.get("email"):
                by_email[fields["email"].lower()] = c
            bump("added", "contacts")

    def contact_ids(names, where):
        ids = []
        for n in names or []:
            c = by_name.get(_norm(n)) or by_email.get(_norm(n))
            if c:
                ids.append(c["id"])
            else:
                report["unknown"].append(f"{where}: person '{n}'")
        return ids

    ms = {_norm(m["title"]): m for m in doc["milestones"]}
    for raw in data.get("milestones") or []:
        if not isinstance(raw, dict) or not raw.get("title"):
            continue
        cur = ms.get(_norm(raw["title"]))
        item = {**(cur or {}), **{k: v for k, v in raw.items() if v not in (None, "")}}
        clean = st.clean_item("milestones", item, s)
        if cur:
            doc["milestones"][doc["milestones"].index(cur)] = clean
            bump("updated", "milestones")
        else:
            doc["milestones"].append(clean)
            bump("added", "milestones")
        ms[_norm(clean["title"])] = clean

    acts = {_norm(a["title"]): a for a in doc["activities"]}
    deps = []
    for raw in data.get("activities") or []:
        if not isinstance(raw, dict) or not raw.get("title"):
            continue
        cur = acts.get(_norm(raw["title"]))
        item = dict(cur or {})
        for k in ("title", "start", "end", "status", "owner", "notes"):
            if raw.get(k):
                item[k] = raw[k]
        if raw.get("milestone"):
            m = ms.get(_norm(raw["milestone"]))
            if m:
                item["milestone"] = m["id"]
            else:
                report["unknown"].append(f"{raw['title']}: milestone '{raw['milestone']}'")
        if raw.get("contacts"):
            item["contacts"] = list(dict.fromkeys((item.get("contacts") or []) + contact_ids(raw["contacts"], raw["title"])))
        for k in ("topics", "keywords"):
            if raw.get(k):
                extra = raw[k].split(",") if isinstance(raw[k], str) else raw[k]
                item[k] = list(dict.fromkeys((item.get(k) or []) + [x.strip() for x in extra if x.strip()]))
        clean = st.clean_item("activities", item, s)
        if cur:
            doc["activities"][doc["activities"].index(cur)] = clean
            bump("updated", "activities")
        else:
            doc["activities"].append(clean)
            bump("added", "activities")
        acts[_norm(clean["title"])] = clean
        for d in raw.get("depends_on") or []:
            deps.append((d, clean))
    have_links = {(l["from"], l["to"]) for l in doc["links"]}
    for name, act in deps:
        src = acts.get(_norm(name))
        if not src:
            report["unknown"].append(f"{act['title']}: depends on '{name}'")
        elif (src["id"], act["id"]) not in have_links and src["id"] != act["id"]:
            doc["links"].append(st.clean_item("links", {"from": src["id"], "to": act["id"], "kind": "depends"}, s))
            have_links.add((src["id"], act["id"]))
            bump("added", "links")

    for kind in ("tasks", "reminders"):
        titles = {_norm(x["title"]) for x in doc[kind]}
        top = max([x.get("order", 0) for x in doc[kind]] + [0])
        for raw in data.get(kind) or []:
            if not isinstance(raw, dict) or not raw.get("title") or _norm(raw["title"]) in titles:
                continue
            item = dict(raw)
            if kind == "tasks":
                top += 1
                item.setdefault("order", top)
                if item.get("contacts"):
                    item["contacts"] = contact_ids(item["contacts"], raw["title"])
                if item.get("activity"):
                    a = acts.get(_norm(item["activity"]))
                    item["activity"] = a["id"] if a else ""
                if item.get("milestone"):
                    m = ms.get(_norm(item["milestone"]))
                    item["milestone"] = m["id"] if m else ""
            doc[kind].append(st.clean_item(kind, item, s))
            titles.add(_norm(raw["title"]))
            bump("added", kind)
    return report
