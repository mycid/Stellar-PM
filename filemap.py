"""Scan the project's working folder and tag files with topics.

The working folder is used directly when it can be reached (e.g. a network
drive); otherwise the mirror copy is used. Text is read from plain-text and
Office Open XML files (docx, xlsx, pptx) with the standard library only, so the
scan needs no extra packages. Only metadata, topic tags and mentioned contacts
are stored - never file contents.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import time
import zipfile
from xml.etree import ElementTree as ET

TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".html", ".htm", ".eml", ".rtf", ".py", ".r", ".tex"}
OOXML_EXT = {".docx", ".xlsx", ".pptx", ".docm", ".xlsm", ".pptm"}
MAX_FILES = 20000
MAX_READ = 2 * 1024 * 1024        # bytes of text read per file
MAX_OOXML = 30 * 1024 * 1024      # skip Office files larger than this
TIME_BUDGET = 120                  # seconds for one scan


def choose_root(workdir: dict) -> tuple[str | None, str]:
    """Return (path, which) - 'primary', 'mirror' or (None, reason)."""
    primary = (workdir or {}).get("primary") or ""
    mirror = (workdir or {}).get("mirror") or ""
    if primary and os.path.isdir(primary):
        return primary, "primary"
    if mirror and os.path.isdir(mirror):
        return mirror, "mirror"
    if not primary and not mirror:
        return None, "No working folder is set. Add one under Setup."
    return None, "Neither the working folder nor its mirror can be reached from the server."


def _ooxml_text(path):
    out = []
    try:
        if os.path.getsize(path) > MAX_OOXML:
            return ""
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.endswith(".xml") and (
                n.startswith("word/document") or n == "xl/sharedStrings.xml"
                or n.startswith("ppt/slides/slide") or n.startswith("docProps/core"))]
            total = 0
            for n in names:
                info = z.getinfo(n)
                if info.file_size > MAX_READ * 4:
                    continue
                try:
                    root = ET.fromstring(z.read(n))
                except ET.ParseError:
                    continue
                for el in root.iter():
                    if el.text and el.text.strip():
                        out.append(el.text)
                        total += len(el.text)
                if total > MAX_READ:
                    break
    except (zipfile.BadZipFile, OSError, KeyError, RuntimeError):
        return ""
    return " ".join(out)[:MAX_READ]


def saved_by(path):
    """Who last saved an Office file (docProps/core.xml lastModifiedBy, else its creator), or ''."""
    if os.path.splitext(path)[1].lower() not in OOXML_EXT:
        return ""
    try:
        with zipfile.ZipFile(path) as z:
            root = ET.fromstring(z.read("docProps/core.xml"))
    except (KeyError, zipfile.BadZipFile, OSError, ET.ParseError, RuntimeError):
        return ""
    found = {el.tag.rsplit("}", 1)[-1]: (el.text or "").strip() for el in root}
    return (found.get("lastModifiedBy") or found.get("creator") or "")[:120]


def _plain_text(path):
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_READ)
    except OSError:
        return ""
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return ""


def file_text(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in OOXML_EXT:
        return _ooxml_text(path)
    if ext in TEXT_EXT:
        return _plain_text(path)
    return ""


def compile_topics(topics):
    """Topic name plus keywords become whole-word, case-insensitive patterns."""
    out = []
    for t in topics or []:
        words = [t["name"]] + list(t.get("keywords") or [])
        words = [re.escape(w.strip()) for w in words if w and w.strip()]
        if words:
            out.append((t["name"], re.compile(r"(?<![\w])(" + "|".join(words) + r")", re.I)))
    return out


def tag_text(text, compiled):
    return [name for name, rx in compiled if rx.search(text or "")]


def compile_contacts(contacts):
    """Match a contact by email address, or by full name (at least two words)."""
    out = []
    for c in contacts or []:
        pats = []
        email = (c.get("fields") or {}).get("email") or ""
        if "@" in email:
            pats.append(re.escape(email.strip()))
        name = (c.get("name") or "").strip()
        if len(name.split()) >= 2:
            pats.append(r"\b" + r"\s+".join(re.escape(p) for p in name.split()) + r"\b")
        if pats:
            out.append((c["id"], re.compile("|".join(pats), re.I)))
    return out


def scan(workdir, topics, contacts=None, ignore_dirs=(), read_contents=True):
    root, which = choose_root(workdir)
    if root is None:
        raise FileNotFoundError(which)
    ct = compile_topics(topics)
    cc = compile_contacts(contacts)
    ignore = {d.lower() for d in ignore_dirs or ()}
    files, truncated, started = [], False, time.time()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d.lower() not in ignore and not d.startswith("."))
        rel_dir = os.path.relpath(dirpath, root)
        rel_dir = "" if rel_dir == "." else rel_dir.replace(os.sep, "/")
        for fn in sorted(filenames):
            if fn.startswith("~$") or fn.startswith("."):
                continue
            if len(files) >= MAX_FILES or time.time() - started > TIME_BUDGET:
                truncated = True
                break
            full = os.path.join(dirpath, fn)
            try:
                st = os.stat(full)
            except OSError:
                continue
            rel = f"{rel_dir}/{fn}" if rel_dir else fn
            searchable = rel.replace("_", " ").replace("-", " ")
            text = file_text(full) if read_contents else ""
            blob = searchable + " " + text
            files.append({
                "path": rel, "folder": rel_dir, "name": fn, "ext": os.path.splitext(fn)[1].lower().lstrip("."),
                "size": st.st_size, "modified": dt.datetime.fromtimestamp(st.st_mtime).replace(microsecond=0).isoformat(sep=" "),
                "topics": tag_text(blob, ct),
                "contacts": [cid for cid, rx in cc if rx.search(blob)],
                "read": bool(text),
                "saved_by": saved_by(full) if read_contents else "",
            })
        if truncated:
            break
    return {"scanned_at": dt.datetime.now().replace(microsecond=0).isoformat(sep=" "), "root": root, "which": which,
            "truncated": truncated, "files": files}
