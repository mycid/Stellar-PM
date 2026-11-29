"""Build the project network: people, topics, activities, milestones and folders.

Edges come from what the board already knows - who is on which activity,
who writes to whom (mail headers), which topics people and files carry and
which files mention whom. Centrality shows who connects the project.
"""
from __future__ import annotations

from collections import defaultdict, deque


def _folder_key(path, depth=2):
    parts = [p for p in (path or "").split("/") if p][:-1]
    return "/".join(parts[:depth]) or "(top level)"


def build(doc, mail=None, filemap=None, unknown_limit=25):
    nodes, edges = {}, defaultdict(float)

    def node(nid, kind, label, **extra):
        if nid not in nodes:
            nodes[nid] = {"id": nid, "kind": kind, "label": label, **extra}
        return nid

    def edge(a, b, w=1.0, why=""):
        if a == b:
            return
        key = (a, b) if a < b else (b, a)
        edges[key] += w
        if why:
            reasons[key].add(why)

    reasons = defaultdict(set)
    topics = {t["name"]: t for t in doc["settings"].get("topics", [])}
    for t in topics.values():
        node("t:" + t["name"], "topic", t["name"], color=t.get("color"))
    by_email = {}
    for c in doc.get("contacts", []):
        nid = node("c:" + c["id"], "contact", c["name"], org=(c.get("fields") or {}).get("organisation", ""))
        email = ((c.get("fields") or {}).get("email") or "").lower()
        if email:
            by_email[email] = nid
        for t in c.get("topics", []):
            if t in topics:
                edge(nid, "t:" + t, 2, "tagged")
    for m in doc.get("milestones", []):
        mid = node("m:" + m["id"], "milestone", m["title"], status=m.get("status"))
        for t in m.get("topics", []):
            if t in topics:
                edge(mid, "t:" + t, 1, "tagged")
    for a in doc.get("activities", []):
        aid = node("a:" + a["id"], "activity", a["title"], status=a.get("status"))
        if a.get("milestone"):
            edge(aid, "m:" + a["milestone"], 2, "milestone")
        for t in a.get("topics", []):
            if t in topics:
                edge(aid, "t:" + t, 1, "tagged")
        for c in a.get("contacts", []):
            edge(aid, "c:" + c, 3, "works on")
    for l in doc.get("links", []):
        edge("a:" + l["from"], "a:" + l["to"], 2, l.get("kind", "related"))

    # mail: people who appear together on a message are connected
    unknown = defaultdict(int)
    for msg in (mail or {}).get("messages", []):
        people = ([msg["from"]] if msg.get("from") else []) + msg.get("to", []) + msg.get("cc", [])
        ids = []
        for p in people:
            e = p["email"]
            if e in by_email:
                ids.append(by_email[e])
            else:
                unknown[e] += 1
        ids = sorted(set(ids))
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                edge(a, b, 1, "mail")
            for t in msg.get("topics", []):
                if t in topics:
                    edge(a, "t:" + t, 0.5, "mail topic")
    # frequent correspondents not yet in the contact list
    s = doc["settings"]
    owner = {x.lower() for x in (s.get("owner_email"), s.get("email", {}).get("username")) if x and "@" in x}
    if not owner and unknown:  # the mailbox owner is on nearly every message
        owner = {max(unknown, key=unknown.get)}
    top_unknown = [e for e, n in sorted(unknown.items(), key=lambda x: -x[1]) if e not in owner][:unknown_limit]
    if top_unknown:
        names = {}
        for msg in (mail or {}).get("messages", []):
            for p in ([msg["from"]] if msg.get("from") else []) + msg.get("to", []) + msg.get("cc", []):
                if p["email"] in top_unknown and p.get("name"):
                    names.setdefault(p["email"], p["name"])
        for e in top_unknown:
            node("p:" + e, "person", names.get(e) or e, email=e, count=unknown[e])
        known_or_new = {**by_email, **{e: "p:" + e for e in top_unknown}}
        for msg in (mail or {}).get("messages", []):
            people = ([msg["from"]] if msg.get("from") else []) + msg.get("to", []) + msg.get("cc", [])
            ids = sorted({known_or_new[p["email"]] for p in people if p["email"] in known_or_new})
            if not any(i.startswith("p:") for i in ids):
                continue
            for i, a in enumerate(ids):
                for b in ids[i + 1:]:
                    if a.startswith("p:") or b.startswith("p:"):
                        edge(a, b, 1, "mail")

    # files: aggregate by folder so the map stays readable
    folder_files = defaultdict(int)
    for f in (filemap or {}).get("files", []):
        fk = _folder_key(f["path"])
        if not f.get("topics") and not f.get("contacts"):
            continue
        fid = node("f:" + fk, "folder", fk)
        folder_files[fid] += 1
        for t in f.get("topics", []):
            if t in topics:
                edge(fid, "t:" + t, 0.25, "files")
        for c in f.get("contacts", []):
            edge(fid, "c:" + c, 0.5, "mentioned")
    for fid, n in folder_files.items():
        nodes[fid]["files"] = n

    # drop edges to nodes that no longer exist (e.g. a deleted contact)
    edge_list = [{"a": a, "b": b, "w": round(w, 2), "why": sorted(reasons[(a, b)])}
                 for (a, b), w in edges.items() if a in nodes and b in nodes]
    metrics(nodes, edge_list)
    return {"nodes": list(nodes.values()), "edges": edge_list, "summary": summary(nodes, edge_list)}


def metrics(nodes, edges):
    adj = defaultdict(set)
    strength = defaultdict(float)
    for e in edges:
        adj[e["a"]].add(e["b"])
        adj[e["b"]].add(e["a"])
        strength[e["a"]] += e["w"]
        strength[e["b"]] += e["w"]
    bet = betweenness(list(nodes), adj)
    n = max(1, len(nodes) - 1)
    for nid, nd in nodes.items():
        nd["degree"] = len(adj[nid])
        nd["strength"] = round(strength[nid], 2)
        nd["betweenness"] = round(bet.get(nid, 0.0) / (n * (n - 1) / 2 if n > 1 else 1), 4)
    comm = communities(list(nodes), adj)
    for nid, c in comm.items():
        nodes[nid]["group"] = c


def betweenness(ids, adj):
    """Brandes' algorithm on the unweighted graph."""
    bc = dict.fromkeys(ids, 0.0)
    if len(ids) > 3000:
        return bc
    for s in ids:
        stack, pred = [], defaultdict(list)
        sigma = dict.fromkeys(ids, 0)
        dist = dict.fromkeys(ids, -1)
        sigma[s], dist[s] = 1, 0
        q = deque([s])
        while q:
            v = q.popleft()
            stack.append(v)
            for w in adj[v]:
                if dist[w] < 0:
                    dist[w] = dist[v] + 1
                    q.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]
                    pred[w].append(v)
        delta = dict.fromkeys(ids, 0.0)
        while stack:
            w = stack.pop()
            for v in pred[w]:
                delta[v] += sigma[v] / sigma[w] * (1 + delta[w])
            if w != s:
                bc[w] += delta[w]
    return {k: v / 2 for k, v in bc.items()}


def communities(ids, adj, rounds=20):
    """Label propagation; deterministic order so results are stable."""
    label = {n: i for i, n in enumerate(sorted(ids))}
    for _ in range(rounds):
        changed = False
        for n in sorted(ids):
            if not adj[n]:
                continue
            counts = defaultdict(int)
            for m in adj[n]:
                counts[label[m]] += 1
            best = min(counts, key=lambda l: (-counts[l], l))
            if best != label[n]:
                label[n], changed = best, True
        if not changed:
            break
    remap = {}
    return {n: remap.setdefault(l, len(remap)) for n, l in label.items()}


def summary(nodes, edges):
    people = [n for n in nodes.values() if n["kind"] in ("contact", "person")]
    connectors = sorted(people, key=lambda n: (-n["betweenness"], -n["strength"]))[:8]
    isolated = [n["label"] for n in nodes.values() if n["kind"] == "contact" and n["degree"] == 0]
    topic_load = sorted((n for n in nodes.values() if n["kind"] == "topic"), key=lambda n: -n["strength"])
    return {
        "counts": {k: sum(1 for n in nodes.values() if n["kind"] == k)
                   for k in ("contact", "person", "topic", "activity", "milestone", "folder")},
        "edges": len(edges),
        "connectors": [{"id": n["id"], "label": n["label"], "betweenness": n["betweenness"], "degree": n["degree"]}
                       for n in connectors if n["degree"]],
        "isolated_contacts": isolated[:50],
        "topics": [{"label": n["label"], "strength": n["strength"], "degree": n["degree"]} for n in topic_load],
        "groups": len({n.get("group") for n in nodes.values() if n["degree"]}),
    }
