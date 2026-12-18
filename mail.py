"""Read message headers from a mailbox to build the contact network.

Three sources are supported:
  imap    - any IMAP server (Gmail, Outlook.com, Fastmail, university mail...).
            The password is read from the STELLAR_IMAP_PASSWORD environment
            variable and is never stored. Use an app password where offered.
  outlook - the Outlook desktop app on the same Windows PC (needs pywin32).
  eml     - a folder of saved .eml files and/or .mbox archives (Google Takeout,
            Thunderbird); works everywhere.

Only headers (sender, recipients, date, subject) are kept, plus meeting
invitations found in messages. Message bodies are not stored.
"""
from __future__ import annotations

import datetime as dt
import email
import email.policy
import email.utils
import glob
import imaplib
import mailbox
import os
import re

import calendar_feed as cf
import filemap as fm

MAX_MESSAGES = 5000


def _addr_list(value):
    out = []
    for name, addr in email.utils.getaddresses([value or ""]):
        addr = (addr or "").strip().lower()
        if "@" in addr:
            out.append({"name": (name or "").strip().strip('"'), "email": addr})
    return out


def _date(value):
    try:
        d = email.utils.parsedate_to_datetime(value)
        return d.astimezone().replace(tzinfo=None, microsecond=0).isoformat(sep=" ")
    except (TypeError, ValueError, IndexError):
        return ""


INLINE_IMAGE = re.compile(r"^(image\d+|outlook|logo)[^.]*\.(png|jpe?g|gif|bmp)$", re.I)


def _attachment_names(msg):
    """File names of a message's attachments (names only; contents are never read or kept)."""
    names = []
    try:
        for part in msg.iter_attachments() if hasattr(msg, "iter_attachments") else []:
            fn = part.get_filename()
            if fn and not INLINE_IMAGE.match(fn) and fn not in names:
                names.append(str(fn)[:200])
    except Exception:
        pass
    return names[:30]


def _from_message(msg, mid, attachments=None):
    frm = _addr_list(msg.get("From"))
    return {"id": mid, "date": _date(msg.get("Date")), "subject": str(msg.get("Subject") or "")[:300],
            "from": frm[0] if frm else None, "to": _addr_list(msg.get("To")), "cc": _addr_list(msg.get("Cc")),
            "attachments": _attachment_names(msg) if attachments is None else attachments}


def _invites(msg, owner_email=""):
    events = []
    if not msg.is_multipart() and msg.get_content_type() != "text/calendar":
        return events
    for part in msg.walk():
        if part.get_content_type() == "text/calendar":
            try:
                text = part.get_content() if hasattr(part, "get_content") else part.get_payload(decode=True).decode("utf-8", "replace")
            except Exception:
                continue
            if isinstance(text, bytes):
                text = text.decode("utf-8", "replace")
            for ev in cf.parse_ics(text):
                ev["source"] = "invitation"
                events.append(ev)
    return events


def fetch_imap(cfg, password):
    if not password:
        raise ValueError("Set STELLAR_IMAP_PASSWORD on the server to read mail over IMAP.")
    host, user = cfg.get("host"), cfg.get("username")
    if not host or not user:
        raise ValueError("Enter the IMAP server and user name under Setup.")
    since = (dt.date.today() - dt.timedelta(days=int(cfg.get("days") or 60))).strftime("%d-%b-%Y")
    messages, events = [], []
    conn = imaplib.IMAP4_SSL(host, int(cfg.get("port") or 993), timeout=60)
    try:
        conn.login(user, password)
        folders = [cfg.get("folder") or "INBOX"]
        # Sent mail shows who *you* write to; try the common names quietly.
        for sent in ("Sent", "Sent Items", "[Gmail]/Sent Mail", "INBOX.Sent"):
            folders.append(sent)
        seen_folders = set()
        for folder in folders:
            if folder in seen_folders:
                continue
            typ, _ = conn.select('"%s"' % folder.replace('"', ''), readonly=True)
            if typ != "OK":
                continue
            seen_folders.add(folder)
            typ, data = conn.search(None, "SINCE", since)
            if typ != "OK":
                continue
            ids = data[0].split()[-MAX_MESSAGES:]
            for chunk in range(0, len(ids), 200):
                batch = b",".join(ids[chunk:chunk + 200])
                typ, rows = conn.fetch(batch, "(BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS (FROM TO CC DATE SUBJECT MESSAGE-ID)])")
                if typ != "OK":
                    continue
                calendar_ids = []
                for row in rows:
                    if not isinstance(row, tuple):
                        continue
                    meta, raw = row
                    msg = email.message_from_bytes(raw, policy=email.policy.default)
                    num = meta.split()[0]
                    mid = (msg.get("Message-ID") or "").strip() or f"{folder}:{num.decode()}"
                    names = [n.decode("utf-8", "replace") for n in re.findall(rb'"(?:FILENAME|NAME)" "([^"]+)"', meta, re.I)]
                    names = [n for n in dict.fromkeys(names) if "." in n and not INLINE_IMAGE.match(n)][:30]
                    messages.append(_from_message(msg, mid, names))
                    if b'"calendar"' in meta.lower():
                        calendar_ids.append(num)
                for num in calendar_ids[:100]:
                    typ, full = conn.fetch(num, "(BODY.PEEK[])")
                    if typ == "OK" and full and isinstance(full[0], tuple):
                        events.extend(_invites(email.message_from_bytes(full[0][1], policy=email.policy.default)))
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    return messages, events


def fetch_eml(cfg):
    folder = cfg.get("eml_dir") or ""
    if not folder or not os.path.isdir(folder):
        raise ValueError("The .eml folder cannot be found on the server.")
    messages, events = [], []
    for path in sorted(glob.glob(os.path.join(folder, "**", "*.eml"), recursive=True))[-MAX_MESSAGES:]:
        try:
            with open(path, "rb") as f:
                msg = email.message_from_binary_file(f, policy=email.policy.default)
        except OSError:
            continue
        messages.append(_from_message(msg, (msg.get("Message-ID") or path).strip()))
        events.extend(_invites(msg))
    # .mbox archives, e.g. from Google Takeout or Thunderbird; only recent messages are kept
    since = (dt.datetime.now() - dt.timedelta(days=int(cfg.get("days") or 60))).isoformat(sep=" ")
    for path in sorted(glob.glob(os.path.join(folder, "**", "*.mbox"), recursive=True)):
        box = None
        try:
            box = mailbox.mbox(path, factory=lambda f: email.message_from_binary_file(f, policy=email.policy.default), create=False)
            for i, msg in enumerate(box):
                if msg is None:
                    continue
                m = _from_message(msg, (msg.get("Message-ID") or f"{path}:{i}").strip())
                if m["date"] and m["date"] < since:
                    continue
                messages.append(m)
        except (OSError, mailbox.Error):
            continue
        finally:
            if box is not None:
                box.close()
    if not messages:
        raise ValueError("No .eml or .mbox files with recent mail were found in that folder.")
    return messages[-MAX_MESSAGES * 4:], events


def fetch_outlook(cfg):
    try:
        import win32com.client  # type: ignore
    except ImportError:
        raise ValueError("Outlook mode needs Windows, the Outlook desktop app and 'pip install pywin32'.") from None
    days = int(cfg.get("days") or 60)
    ol = win32com.client.Dispatch("Outlook.Application")
    ns = ol.GetNamespace("MAPI")
    messages, events = [], []
    since = (dt.datetime.now() - dt.timedelta(days=days)).strftime("%m/%d/%Y %H:%M %p")
    for folder_id in (6, 5):  # Inbox, Sent Items
        items = ns.GetDefaultFolder(folder_id).Items
        items.Sort("[ReceivedTime]", True)
        for it in items.Restrict(f"[ReceivedTime] >= '{since}'"):
            if len(messages) >= MAX_MESSAGES:
                break
            try:
                sender = (it.SenderEmailAddress or "").lower()
                if it.SenderEmailType == "EX":
                    sender = (it.Sender.GetExchangeUser().PrimarySmtpAddress or sender).lower()
                to, cc = [], []
                for r in it.Recipients:
                    addr = r.Address or ""
                    try:
                        if r.AddressEntry.Type == "EX":
                            addr = r.AddressEntry.GetExchangeUser().PrimarySmtpAddress or addr
                    except Exception:
                        pass
                    rec = {"name": r.Name or "", "email": addr.lower()}
                    (cc if r.Type == 2 else to).append(rec)
                atts = []
                try:
                    for i in range(1, min(it.Attachments.Count, 30) + 1):
                        fn = it.Attachments.Item(i).FileName or ""
                        if fn and not INLINE_IMAGE.match(fn):
                            atts.append(fn[:200])
                except Exception:
                    pass
                messages.append({"id": it.EntryID, "date": str(it.ReceivedTime)[:19], "subject": it.Subject or "",
                                 "from": {"name": it.SenderName or "", "email": sender}, "to": to, "cc": cc,
                                 "attachments": atts})
            except Exception:
                continue
    # calendar: includes tentative items and invitations not yet answered
    cal = ns.GetDefaultFolder(9).Items
    cal.IncludeRecurrences = True
    cal.Sort("[Start]")
    start = dt.datetime.now() - dt.timedelta(days=1)
    end = dt.datetime.now() + dt.timedelta(days=30)
    restriction = f"[Start] >= '{start.strftime('%m/%d/%Y %H:%M %p')}' AND [Start] <= '{end.strftime('%m/%d/%Y %H:%M %p')}'"
    for it in cal.Restrict(restriction):
        try:
            events.append({"uid": it.GlobalAppointmentID, "title": it.Subject or "(no title)",
                           "start": str(it.Start)[:19].replace("T", " "), "end": str(it.End)[:19].replace("T", " "),
                           "location": it.Location or "", "all_day": bool(it.AllDayEvent),
                           "status": {0: "free", 1: "tentative", 2: "busy", 3: "out of office"}.get(it.BusyStatus, ""),
                           "source": "outlook"})
        except Exception:
            continue
    return messages, events


def fetch(cfg, topics, password=None):
    mode = cfg.get("mode")
    if mode == "imap":
        messages, events = fetch_imap(cfg, password)
    elif mode == "eml":
        messages, events = fetch_eml(cfg)
    elif mode == "outlook":
        messages, events = fetch_outlook(cfg)
    else:
        raise ValueError("Email is switched off. Choose a mail source under Setup.")
    ct = fm.compile_topics(topics)
    uniq = {}
    for m in messages:
        m["topics"] = fm.tag_text(m.get("subject", ""), ct)
        uniq[m["id"]] = m
    messages = sorted(uniq.values(), key=lambda m: m.get("date") or "", reverse=True)
    return {"fetched_at": dt.datetime.now().replace(microsecond=0).isoformat(sep=" "), "source": mode,
            "messages": messages, "events": cf.dedupe(events)}


def address_book(messages, owner_emails=()):
    """People seen in mail, most frequent first - candidates for the contact list."""
    owner = {e.lower() for e in owner_emails if e}
    people = {}
    for m in messages:
        everyone = ([m["from"]] if m.get("from") else []) + m.get("to", []) + m.get("cc", [])
        for p in everyone:
            e = p["email"]
            if e in owner or re.search(r"no-?reply|mailer-daemon|notifications?@", e):
                continue
            rec = people.setdefault(e, {"email": e, "name": "", "count": 0, "last": "", "topics": {}})
            rec["count"] += 1
            if p.get("name") and not rec["name"]:
                rec["name"] = p["name"]
            if (m.get("date") or "") > rec["last"]:
                rec["last"] = m.get("date") or ""
            for t in m.get("topics", []):
                rec["topics"][t] = rec["topics"].get(t, 0) + 1
    out = sorted(people.values(), key=lambda r: (-r["count"], r["email"]))
    for r in out:
        r["topics"] = sorted(r["topics"], key=lambda t: -r["topics"][t])
    return out
