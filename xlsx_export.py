"""Write a plain multi-sheet .xlsx with the standard library (no openpyxl)."""
from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape

_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(ref, value, style=0):
    st = f' s="{style}"' if style else ""
    if isinstance(value, bool):
        value = "yes" if value else ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<c r="{ref}"{st}><v>{value}</v></c>'
    text = _BAD.sub("", "" if value is None else str(value))
    if text[:1] in ("=", "+", "-", "@"):
        text = "'" + text  # never let exported text run as a formula
    return f'<c r="{ref}" t="inlineStr"{st}><is><t xml:space="preserve">{escape(text)}</t></is></c>'


def _sheet(headers, rows):
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
           '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>',
           '<cols>' + "".join(f'<col min="{i}" max="{i}" width="{min(60, max(10, len(h) + 4))}" customWidth="1"/>'
                              for i, h in enumerate(headers, 1)) + '</cols><sheetData>']
    out.append('<row r="1">' + "".join(_cell(f"{_col(i)}1", h, 1) for i, h in enumerate(headers, 1)) + "</row>")
    for r, row in enumerate(rows, 2):
        out.append(f'<row r="{r}">' + "".join(_cell(f"{_col(i)}{r}", v) for i, v in enumerate(row, 1)) + "</row>")
    out.append("</sheetData>")
    if rows:
        out.append(f'<autoFilter ref="A1:{_col(len(headers))}{len(rows) + 1}"/>')
    out.append("</worksheet>")
    return "".join(out)


def workbook(sheets):
    """sheets: list of (name, headers, rows)."""
    buf = io.BytesIO()
    names = [re.sub(r"[\[\]:*?/\\]", "", n)[:31] or f"Sheet{i}" for i, (n, _, _) in enumerate(sheets, 1)]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                             for i in range(1, len(sheets) + 1)) + "</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + "".join(f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(names, 1))
                   + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
                             for i in range(1, len(sheets) + 1))
                   + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        z.writestr("xl/styles.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts>'
                   '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
                   '<fill><patternFill patternType="solid"><fgColor rgb="FF1D3A5F"/></patternFill></fill></fills>'
                   '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
                   '<cellXfs count="2"><xf/><xf fontId="1" fillId="2" applyFont="1" applyFill="1"/></cellXfs></styleSheet>')
        for i, (_, headers, rows) in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _sheet(headers, rows))
    return buf.getvalue()


def project_workbook(doc, filemap=None, people=None):
    s = doc["settings"]
    contacts = {c["id"]: c["name"] for c in doc["contacts"]}
    acts = {a["id"]: a["title"] for a in doc["activities"]}
    mss = {m["id"]: m["title"] for m in doc["milestones"]}
    names = lambda ids, table: "; ".join(table.get(i, i) for i in ids)  # noqa: E731
    sheets = []
    m = s["modules"]
    if m.get("tasks"):
        sheets.append(("Tasks", ["Title", "Column", "Priority", "Kind", "Date", "Time", "Topics", "Contacts", "Activity", "Milestone", "Notes", "Done at",
                                 "Type of work", "References", "Waiting on", "Waiting since", "Times put off"],
                       [[t["title"], t["column"], t["priority"], t["kind"], t["date"], t["time"], "; ".join(t["topics"]),
                         names(t["contacts"], contacts), acts.get(t.get("activity"), ""), mss.get(t.get("milestone"), ""),
                         t["notes"], t.get("done_at", ""), t.get("work_type", ""), "; ".join(t.get("refs") or []),
                         contacts.get(t.get("waiting_on"), ""), t.get("waiting_since", ""), t.get("postponed", 0)]
                        for t in sorted(doc["tasks"], key=lambda t: ("today tomorrow later done".split().index(t["column"]), t["order"]))]))
    if m.get("contacts"):
        fields = s["contact_fields"]
        sheets.append(("Contacts", ["Name"] + [f["label"] for f in fields] + ["Topics", "Notes"],
                       [[c["name"]] + [c["fields"].get(f["key"], "") for f in fields] + ["; ".join(c["topics"]), c["notes"]]
                        for c in sorted(doc["contacts"], key=lambda c: c["name"].lower())]))
    if m.get("milestones"):
        sheets.append(("Milestones", ["Title", "Due", "Status", "Owner", "Topics", "Notes"],
                       [[x["title"], x["due"], x["status"], x["owner"], "; ".join(x["topics"]), x["notes"]]
                        for x in sorted(doc["milestones"], key=lambda x: x["due"] or "9999")]))
    if m.get("activities"):
        sheets.append(("Activities", ["Title", "Start", "End", "Status", "Owner", "Milestone", "Topics", "Keywords", "Contacts", "Notes"],
                       [[a["title"], a["start"], a["end"], a["status"], a["owner"], mss.get(a.get("milestone"), ""),
                         "; ".join(a["topics"]), ", ".join(a.get("keywords") or []), names(a["contacts"], contacts), a["notes"]]
                        for a in sorted(doc["activities"], key=lambda a: a["start"] or "9999")]))
        sheets.append(("Links", ["From", "To", "Kind", "Note"],
                       [[acts.get(l["from"], l["from"]), acts.get(l["to"], l["to"]), l["kind"], l["note"]] for l in doc["links"]]))
    if m.get("files") and filemap and filemap.get("files"):
        sheets.append(("File map", ["Path", "Type", "Size (KB)", "Modified", "Topics", "Mentions"],
                       [[f["path"], f["ext"], round(f["size"] / 1024, 1), f["modified"], "; ".join(f["topics"]),
                         names(f.get("contacts", []), contacts)] for f in filemap["files"]]))
    if m.get("tasks") and doc.get("reminders"):
        days = "Mon Tue Wed Thu Fri Sat Sun".split()
        sheets.append(("Reminders", ["Reminder", "Time", "Repeat", "Date", "Days", "Active", "Note"],
                       [[r["title"], r["time"], r["repeat"], r["date"], ", ".join(days[d] for d in r["days"]),
                         "yes" if r["active"] else "no", r["note"]] for r in doc["reminders"]]))
    if people:
        sheets.append(("People in mail", ["Name", "Email", "Messages", "Last message", "Topics", "In contacts"],
                       [[p["name"], p["email"], p["count"], p["last"], "; ".join(p["topics"]), "yes" if p.get("known") else ""]
                        for p in people[:2000]]))
    sheets.append(("Topics", ["Topic", "Keywords"], [[t["name"], ", ".join(t["keywords"])] for t in s["topics"]]))
    return workbook(sheets)
