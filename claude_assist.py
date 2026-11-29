"""Help filling in the contact list with Claude.

Two ways:
  * Copy/paste - the board builds a prompt you paste into Claude (or any
    assistant) and you paste the JSON answer back. Nothing leaves the server.
  * Direct - if ANTHROPIC_API_KEY is set on the server, the board sends the
    same prompt to the Anthropic API. Contact data then goes to Anthropic, so
    only switch this on if your organisation allows it.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-sonnet-5-5"


def available():
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def build_prompt(contacts, fields, topics, mail_hints=None, project=""):
    rows = []
    for c in contacts:
        hint = (mail_hints or {}).get(((c.get("fields") or {}).get("email") or "").lower(), {})
        rows.append({"id": c["id"], "name": c["name"], "known": c.get("fields") or {},
                     "mail_subjects": hint.get("subjects", [])[:8]})
    spec = [{"key": f["key"], "label": f["label"], "type": f["type"], **({"options": f["options"]} if f.get("options") else {})}
            for f in fields]
    return (
        f"You are helping maintain the contact list for the project \"{project}\".\n"
        "For each contact below, fill in the empty fields you can infer with reasonable confidence from the "
        "name, email domain, known fields and recent email subjects. Leave a field out if you are not confident - "
        "never guess personal details. For select fields use one of the listed options. Also suggest which of the "
        "project topics each person relates to.\n\n"
        f"Fields: {json.dumps(spec, ensure_ascii=False)}\n"
        f"Topics: {json.dumps([t['name'] for t in topics], ensure_ascii=False)}\n"
        f"Contacts: {json.dumps(rows, ensure_ascii=False)}\n\n"
        "Answer with only a JSON array, one object per contact: "
        '[{"id": "...", "fields": {"key": "value"}, "topics": ["..."], "note": "one short line on what you based this on"}]'
    )


def parse_reply(text):
    """Pull the JSON array out of an assistant reply (tolerates ``` fences and prose)."""
    m = re.search(r"\[[\s\S]*\]", text or "")
    if not m:
        raise ValueError("No JSON list found in the reply.")
    data = json.loads(m.group(0))
    if not isinstance(data, list):
        raise ValueError("The reply is not a list.")
    out = []
    for row in data:
        if isinstance(row, dict) and row.get("id"):
            out.append({"id": str(row["id"]), "fields": {str(k): str(v) for k, v in (row.get("fields") or {}).items() if v},
                        "topics": [str(t) for t in row.get("topics") or []], "note": str(row.get("note") or "")[:300]})
    return out


def ask(prompt, timeout=120):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise ValueError("ANTHROPIC_API_KEY is not set on the server; use copy and paste instead.")
    body = json.dumps({"model": os.environ.get("STELLAR_CLAUDE_MODEL") or DEFAULT_MODEL, "max_tokens": 4000,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(API_URL, data=body, method="POST", headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            res = json.loads(r.read())
    except urllib.error.HTTPError as ex:
        raise ValueError(f"The Anthropic API refused the request ({ex.code}).") from None
    except urllib.error.URLError:
        raise ValueError("The Anthropic API cannot be reached from the server.") from None
    return "".join(b.get("text", "") for b in res.get("content", []) if b.get("type") == "text")
