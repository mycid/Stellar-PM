/* Stellar PM constellation: a rotating 3D map of the project.
   Centre: the project, with its topics around it. Outer ring: the milestones, in date order, each with a progress
   ring. Activities sit between their milestone and their topic; the people who work on them float above, open tasks
   below. The working folder's folders float near their topic, with every file as a small star around its folder.
   No libraries: a small canvas renderer with a perspective camera. */
(() => {
'use strict';
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const TODAY = new Date();
const tday = `${TODAY.getFullYear()}-${String(TODAY.getMonth() + 1).padStart(2, '0')}-${String(TODAY.getDate()).padStart(2, '0')}`;

/* ================================================================ server */
async function api(path, opt = {}) {
  const o = { headers: { 'X-Stellar': '1' }, credentials: 'same-origin' };
  if (opt.body !== undefined) { o.method = 'POST'; o.body = JSON.stringify(opt.body); o.headers['Content-Type'] = 'application/json'; }
  const r = await fetch(path, o);
  let d = {}; try { d = await r.json(); } catch (e) { /* not json */ }
  if (r.status === 401) { location.href = '/login?next=/constellation.html'; throw new Error('Please sign in again.'); }
  if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status));
  return d;
}

/* ================================================================ state */
let RAW = { state: null, files: null, net: null };
let NODES = [], EDGES = [], FILES = [], BYID = {}, BYPATH = {};
let HUBS = [], PROFS = [], ACT = [], TASKS = [], PEOPLE = [];
const LS = (k, d) => { try { const v = localStorage.getItem('stellar-cons-' + k); return v ? JSON.parse(v) : d; } catch (e) { return d; } };
const SS = (k, v) => { try { localStorage.setItem('stellar-cons-' + k, JSON.stringify(v)); } catch (e) { /* private mode */ } };
const L = Object.assign({ hubs: true, profiles: true, folders: true, files: true, people: true, acts: true, actlinks: true, tasks: true, plinks: true, labels: true, flinks: false }, LS('layers', {}));
let HIDDEN = new Set(LS('hidden', []));
let MAXDEPTH = LS('depth', 4);
let AUTO = LS('auto', true);
const CAM = { yaw: 0.35, pitch: 0.42, dist: 2900, tx: 0, ty: 0, tz: 0 };
let SEL = null, HOV = null, FOCUS = null, FLY = null, lastInteract = 0;

const PALETTE = ['#ffb547', '#4fd1ff', '#ff7a59', '#e879f9', '#5cf2a5', '#a5b4fc', '#ffd166', '#6aa9ff', '#9be3c4', '#f472b6'];
const ACT_PCT = { done: 100, ongoing: 50, planned: 0, 'on hold': 0 };
const MS_PCT = { done: 100, 'in progress': 50, 'at risk': 40, delayed: 30, 'not started': 0 };
const STATUS_COL = { done: '#5cf2a5', 'at risk': '#ff6b6b', delayed: '#ff6b6b', 'in progress': '#4fd1ff', 'not started': '#a5b4fc' };
const settings = () => RAW.state.doc.settings;
const local = () => !!(RAW.state.features || {}).local;
const hub = id => HUBS.find(h => h.id === id) || HUBS[HUBS.length - 1];
const prof = id => PROFS.find(p => p.id === id);
const fmtSize = b => b >= 1e9 ? (b / 1e9).toFixed(1) + ' GB' : b >= 1e6 ? (b / 1e6).toFixed(1) + ' MB' : b >= 1e3 ? Math.round(b / 1e3) + ' kB' : b + ' B';
const fmtD = s => s ? new Date(s.slice(0, 10) + 'T00:00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: '2-digit' }) : '';
let toastT;
function toast(msg, code) { const t = $('#toast'); t.innerHTML = esc(msg) + (code ? '<code>' + esc(code) + '</code>' : ''); t.classList.add('on'); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove('on'), code ? 4200 : 2400); }
async function openPath(rel, reveal) {
  if (!local()) { toast('Files open on the computer that runs Stellar PM in local mode.', rel); return; }
  try { await api('/api/open', { body: { path: rel, reveal: !!reveal } }); toast(reveal ? 'Showing it in its folder' : 'Opening…', rel); }
  catch (e) { toast(e.message, rel); }
}
const hash = s => { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return (h >>> 0) / 4294967296; };

/* ================================================================ data → model */
function buildModel() {
  const doc = RAW.state.doc, s = doc.settings;
  // topics are the hubs around the centre; "Other" collects what has none
  HUBS = s.topics.map((t, i) => ({ id: 't' + i, name: t.name, short: t.name, color: t.color || PALETTE[i % PALETTE.length], keywords: t.keywords || [] }));
  HUBS.push({ id: 'other', name: 'No topic', short: 'No topic', color: '#7f8fb3', keywords: [], other: true });
  const hubOf = names => { for (const n of names || []) { const h = HUBS.find(x => x.name === n); if (h) return h.id; } return 'other'; };
  // milestones are the outer ring, in date order; "_none" collects work without a milestone
  const ms = doc.milestones.slice().sort((a, b) => (a.due || '9999').localeCompare(b.due || '9999'));
  PROFS = ms.map((m, i) => ({ id: m.id, ref: m, name: m.title, short: m.title.length > 26 ? m.title.slice(0, 25) + '…' : m.title,
    color: STATUS_COL[m.status] || PALETTE[i % PALETTE.length], due: m.due }));
  const actById = Object.fromEntries(doc.activities.map(a => [a.id, a]));
  ACT = doc.activities.map(a => ({ ...a, hub: hubOf(a.topics), c: a.milestone && actById && doc.milestones.some(m => m.id === a.milestone) ? a.milestone : '_none' }));
  TASKS = doc.tasks.filter(t => t.column !== 'done').map(t => {
    const a = t.activity ? actById[t.activity] : null;
    const c = t.milestone || (a && a.milestone) || '_none';
    return { ...t, c: doc.milestones.some(m => m.id === c) ? c : '_none', hub: hubOf(t.topics.length ? t.topics : (a ? a.topics : [])) };
  });
  // people: anchored at the milestone they work on most, else "_none"
  PEOPLE = doc.contacts.map(c => {
    const acts = ACT.filter(a => a.contacts.includes(c.id)), tasks = TASKS.filter(t => t.contacts.includes(c.id));
    const cnt = {}; [...acts, ...tasks].forEach(x => { cnt[x.c] = (cnt[x.c] || 0) + 1; });
    const ps = Object.keys(cnt).sort((a, b) => cnt[b] - cnt[a]);
    return { ...c, acts, tasks, ps: ps.length ? ps : ['_none'], hub: hubOf(c.topics) };
  });
  if (ACT.some(a => a.c === '_none') || TASKS.some(t => t.c === '_none') || PEOPLE.some(p => p.ps[0] === '_none') || !PROFS.length)
    PROFS.push({ id: '_none', name: PROFS.length ? 'Not on a milestone' : 'All work', short: PROFS.length ? 'No milestone' : 'All work', color: '#8aa0bd', none: true });
  HUBS = HUBS.filter(h => !h.other || ACT.some(a => a.hub === 'other') || TASKS.some(t => t.hub === 'other') || (RAW.files.files || []).some(f => !f.topics.length));
  if (!HUBS.length) HUBS.push({ id: 'other', name: 'No topic', short: 'No topic', color: '#7f8fb3', keywords: [], other: true });
}
function actPct(a) { return a.status === 'cancelled' ? null : (ACT_PCT[a.status] ?? 0); }
function mean(xs) { const v = xs.filter(x => x !== null); return v.length ? v.reduce((s, x) => s + x, 0) / v.length : 0; }
function prog(pid) {
  const p = prof(pid); const acts = ACT.filter(a => a.c === pid);
  if (acts.length) return mean(acts.map(actPct));
  return p && p.ref ? (MS_PCT[p.ref.status] ?? 0) : 0;
}
function hubProg(hid) { return mean(ACT.filter(a => a.hub === hid).map(actPct)); }
function overall() { const ps = PROFS.filter(p => !p.none); return ps.length ? mean(ps.map(p => prog(p.id))) : mean(ACT.map(actPct)); }

/* ================================================================ graph (3D layout) */
const R_HUB = 430, R_PROF = 1080;
function fib(i, n, phase = 0) {
  const y = 1 - 2 * (i + 0.5) / n, r = Math.sqrt(Math.max(0, 1 - y * y)), th = i * 2.399963 + phase;
  return [Math.cos(th) * r, y, Math.sin(th) * r];
}
function addNode(n) { NODES.push(n); BYID[n.id] = n; return n; }
function addEdge(a, b, o) { if (!a || !b || a === b) return; EDGES.push(Object.assign({ a, b, col: '#4fd1ff', al: .3, w: 1, dash: null }, o)); }
function hubPos(hid) { const i = HUBS.findIndex(h => h.id === hid), n = HUBS.length; const a = (i / n * 360 - 90) * Math.PI / 180; return [R_HUB * Math.cos(a), 0, R_HUB * Math.sin(a)]; }
function profPos(pid) { const i = PROFS.findIndex(p => p.id === pid), n = PROFS.length; const a = (i / n * 360 - 90) * Math.PI / 180; return [R_PROF * Math.cos(a), i % 2 ? 80 : -80, R_PROF * Math.sin(a)]; }

function buildTree() {
  // the file map, turned into folders with their files: {p, n, d, nf, b, f: [[name, size, mtime]], topics}
  const dirs = {}, root = { p: 'w', n: 'Working folder', d: 0, nf: 0, b: 0, f: [] };
  dirs.w = root;
  for (const f of (RAW.files.files || [])) {
    const parts = f.folder ? f.folder.split('/') : [];
    let path = 'w';
    parts.forEach((part, i) => { const np = path + '/' + part; if (!dirs[np]) dirs[np] = { p: np, n: part, d: i + 1, nf: 0, b: 0, f: [] }; path = np; });
    const d = dirs[path]; d.nf++; d.b += f.size;
    d.f.push({ name: f.name, size: f.size, mt: f.modified, topics: f.topics, contacts: f.contacts || [], rel: f.path });
  }
  return Object.values(dirs);
}

function buildGraph() {
  NODES = []; EDGES = []; FILES = []; BYID = {}; BYPATH = {};
  const core = addNode({ id: 'core', kind: 'core', x: 0, y: 0, z: 0, r: 52, label: settings().project_name, col: '#4fd1ff' });
  HUBS.forEach(h => { const [x, y, z] = hubPos(h.id);
    addNode({ id: 'h:' + h.id, kind: 'hub', hid: h.id, x, y, z, r: 36, label: h.name, col: h.color });
    addEdge(core, BYID['h:' + h.id], { col: h.color, al: .5, w: 1.6 }); });
  PROFS.forEach(p => { const [x, y, z] = profPos(p.id);
    addNode({ id: 'p:' + p.id, kind: 'profile', pid: p.id, x, y, z, r: p.none ? 38 : 46, label: p.short, col: p.color }); });
  // milestone ↔ milestone in date order: the project's path
  PROFS.filter(p => !p.none).forEach((p, i, arr) => { if (i) addEdge(BYID['p:' + arr[i - 1].id], BYID['p:' + p.id], { col: '#ffb547', al: .25, w: 1.2, dash: [8, 8], kind: 'path' }); });
  // topic ↔ milestone: strength = activities still to come
  PROFS.forEach(p => HUBS.forEach(h => { const n = ACT.filter(a => a.c === p.id && a.hub === h.id && (!a.end || a.end >= tday)).length; if (!n) return;
    addEdge(BYID['h:' + h.id], BYID['p:' + p.id], { col: h.color, al: .1 + Math.min(n, 10) * .035, w: .6 + Math.min(n, 12) * .3, kind: 'hp' }); }));
  // working folder
  const dirs = buildTree().sort((a, b) => a.d - b.d || a.p.localeCompare(b.p));
  const clusters = {};
  const topicCount = {};
  // topic of a folder = the most common topic among its files, sub-folders included
  dirs.slice().sort((a, b) => b.d - a.d).forEach(dr => {
    const c = topicCount[dr.p] = topicCount[dr.p] || {};
    dr.f.forEach(f => f.topics.forEach(t => { c[t] = (c[t] || 0) + 1; }));
    if (dr.d > 0) { const up = dr.p.slice(0, dr.p.lastIndexOf('/')); const pc = topicCount[up] = topicCount[up] || {}; Object.entries(c).forEach(([t, n]) => { pc[t] = (pc[t] || 0) + n; }); }
  });
  const folderHub = p => { const c = topicCount[p] || {}; const best = Object.keys(c).sort((a, b) => c[b] - c[a])[0]; const h = best && HUBS.find(x => x.name === best); return h ? h.id : (HUBS.find(x => x.other) ? 'other' : HUBS[0].id); };
  if ((RAW.files.files || []).length) dirs.forEach(dr => {
    let n;
    if (dr.p === 'w') { n = addNode({ id: 'd:w', kind: 'root', x: 0, y: 300, z: 0, r: 26, label: 'Working folder', col: '#a5b4fc', path: '', dir: dr }); addEdge(core, n, { col: '#a5b4fc', al: .45, w: 1.2 }); }
    else {
      const parent = BYPATH[dr.p.slice(0, dr.p.lastIndexOf('/'))];
      const hid = folderHub(dr.p), ck = hid;
      n = addNode({ id: 'd:' + dr.p, kind: 'folder', x: 0, y: 0, z: 0, r: 0, label: dr.n, name: dr.n, path: dr.p.slice(2), dir: dr, hid, ck, depth: dr.d, parent, kids: [] });
      n.col = hub(hid).color;
      n.r = clamp(4 + Math.log10(1 + dr.nf + dr.b / 2e5) * 2.4, 4, 13);
      if (parent && parent.ck === ck) parent.kids.push(n); else (clusters[ck] = clusters[ck] || []).push(n);
      if (parent) addEdge(parent, n, { col: n.col, al: parent.ck === ck ? .4 : .16, w: parent.ck === ck ? 1 : .7, kind: 'tree' });
    }
    BYPATH[dr.p] = n;
  });
  // folder clusters float above their topic, a little outside it
  Object.entries(clusters).forEach(([hid, tops]) => {
    const H = hubPos(hid); const anchor = [H[0] * 1.45, 230 + hash(hid) * 80, H[2] * 1.45];
    const n = tops.length, ph = hash(hid) * 6.28;
    tops.forEach((t, k) => { const d = fib(k, Math.max(n, 5), ph); const rad = 70 + 16 * Math.sqrt(n) * (0.75 + 0.5 * ((k * 7) % 5) / 5);
      t.x = anchor[0] + d[0] * rad; t.y = anchor[1] + d[1] * rad * .8; t.z = anchor[2] + d[2] * rad; placeKids(t, 52); });
  });
  function placeKids(p, R) {
    const n = p.kids.length, ph = hash(p.path) * 6.28;
    p.kids.forEach((c, k) => { const d = fib(k, Math.max(n, 4), ph), rr = R * (0.8 + 0.4 * ((k * 3) % 5) / 5);
      c.x = p.x + d[0] * rr; c.y = p.y + d[1] * rr; c.z = p.z + d[2] * rr; placeKids(c, Math.max(16, R * 0.62)); });
  }
  NODES.filter(n => n.kind === 'folder' && (!n.parent || n.parent.kind !== 'folder' || n.parent.ck !== n.ck))
    .forEach(n => addEdge(BYID['h:' + n.hid], n, { col: n.col, al: .18, w: .7, dash: [2, 5], kind: 'hfold' }));
  NODES.forEach(n => { if (n.dir) n.tot = n.dir.nf || 0; });
  NODES.filter(n => n.dir && n.parent && n.parent.dir).sort((a, b) => b.dir.d - a.dir.d).forEach(n => { n.parent.tot += n.tot; });
  // files: tiny stars around their folder, coloured by their own topic
  NODES.forEach(n => {
    if (!n.dir || !n.dir.f.length) return;
    const fs = n.dir.f.slice().sort((a, b) => (b.mt || '').localeCompare(a.mt || '')).slice(0, 400), m = fs.length, ph = hash(n.id) * 6.28, base = n.kind === 'folder' ? 13 : 40;
    fs.forEach((f, j) => { const d = fib(j, Math.max(m, 3), ph), rad = base + 2.6 * Math.sqrt(j + 1);
      const fh = f.topics.length ? (HUBS.find(h => h.name === f.topics[0]) || {}).id || n.hid : n.hid;
      FILES.push({ i: FILES.length, ...f, dirNode: n, x: n.x + d[0] * rad, y: n.y + d[1] * rad, z: n.z + d[2] * rad,
        b: clamp(Math.log10(1 + f.size) / 7.5, .05, 1), hid: fh, col: hub(fh || 'other').color }); });
  });
  // activities between their milestone and their topic; people above the milestone, tasks below
  PROFS.forEach(p => {
    const P = profPos(p.id);
    HUBS.forEach(h => {
      const acts = ACT.filter(a => a.c === p.id && a.hub === h.id), H = hubPos(h.id);
      const A = [P[0] * .42 + H[0] * .58, P[1] * .42 + 60, P[2] * .42 + H[2] * .58];
      acts.forEach((a, k) => { const d = fib(k, Math.max(acts.length, 4), hash(p.id + h.id)); const r = 24 + 5 * Math.sqrt(acts.length);
        const n = addNode({ id: 'a:' + a.id, kind: 'act', ref: a, pid: p.id, hid: h.id, x: A[0] + d[0] * r, y: A[1] + d[1] * r, z: A[2] + d[2] * r, r: 6,
          label: a.title, col: h.color, past: a.status === 'done' || (a.end && a.end < tday) });
        addEdge(BYID['p:' + p.id], n, { col: h.color, al: .12, w: .6, kind: 'act' }); });
    });
    const ppl = PEOPLE.filter(x => x.ps[0] === p.id);
    ppl.forEach((x, k) => { const d = fib(k, Math.max(ppl.length * 2, 6), hash(p.id)); const r = 170;
      const deg = x.acts.length + x.tasks.length;
      const n = addNode({ id: 'u:' + x.id, kind: 'person', ref: x, pid: p.id, hid: x.hub, x: P[0] + d[0] * r, y: P[1] - 90 - Math.abs(d[1]) * 120, z: P[2] + d[2] * r,
        r: clamp(5 + deg * .8, 5, 12), label: x.name, col: hub(x.hub).color === '#7f8fb3' ? '#9be3c4' : hub(x.hub).color });
      addEdge(BYID['p:' + p.id], n, { col: n.col, al: .18, w: .7, kind: 'person' });
      x.ps.slice(1).forEach(c2 => addEdge(BYID['p:' + c2], n, { col: n.col, al: .1, w: .6, kind: 'person' })); });
    const tks = TASKS.filter(t => t.c === p.id);
    tks.forEach((t, k) => { const d = fib(k, Math.max(tks.length * 2, 6), hash(p.id) + 1); const r = 120;
      const n = addNode({ id: 't:' + t.id, kind: 'task', ref: t, pid: p.id, hid: t.hub, x: P[0] + d[0] * r, y: P[1] + 70 + Math.abs(d[1]) * 90, z: P[2] + d[2] * r, r: 6,
        label: t.title, col: t.priority === 'high' ? '#ff4d4d' : t.column === 'today' ? '#ffb547' : t.kind === 'meeting' ? '#e879f9' : '#ff8a5c' });
      addEdge(BYID['p:' + p.id], n, { col: n.col, al: .2, w: .7, kind: 'task' });
      if (t.activity) addEdge(n, BYID['a:' + t.activity], { col: n.col, al: .3, w: .7, dash: [3, 4], kind: 'pwork' }); });
  });
  RAW.state.doc.links.forEach(l => addEdge(BYID['a:' + l.from], BYID['a:' + l.to], { col: '#dbe7f7', al: .3, w: .8, dash: l.kind === 'related' ? [2, 3] : null, kind: 'actlink' }));
  // people ↔ their work, and ↔ the people they mail with
  PEOPLE.forEach(p => { const pn = BYID['u:' + p.id]; if (!pn) return;
    p.acts.forEach(a => addEdge(pn, BYID['a:' + a.id], { col: pn.col, al: .12, w: .7, dash: [2, 4], kind: 'pwork' }));
    p.tasks.forEach(t => addEdge(pn, BYID['t:' + t.id], { col: pn.col, al: .12, w: .7, dash: [2, 4], kind: 'pwork' })); });
  ((RAW.net || {}).edges || []).forEach(e => { if (!e.why.includes('mail') || !e.a.startsWith('c:') || !e.b.startsWith('c:')) return;
    addEdge(BYID['u:' + e.a.slice(2)], BYID['u:' + e.b.slice(2)], { col: '#9be3c4', al: .06 + Math.min(e.w, 10) * .015, w: .6, kind: 'pcircle' }); });
  NODES.forEach(n => { n.nb = []; });
  EDGES.forEach(e => { e.a.nb.push(e.b); e.b.nb.push(e.a); });
  buildSearch(); computeVisible();
}

function computeVisible() {
  const forced = new Set();
  if (SEL && SEL.node) { let p = SEL.node; while (p) { forced.add(p); p = p.parent; } (SEL.node.kids || []).forEach(k => forced.add(k)); }
  NODES.forEach(n => {
    let v = true;
    if (n.pid && HIDDEN.has(n.pid)) v = false;
    switch (n.kind) {
      case 'hub': v = L.hubs; break;
      case 'profile': v = L.profiles && !HIDDEN.has(n.pid); break;
      case 'root': v = L.folders; break;
      case 'folder': v = L.folders && n.depth <= MAXDEPTH && !(n.parent && n.parent.kind === 'folder' && !n.parent.show); break;
      case 'person': v = v && L.people; break;
      case 'act': v = v && L.acts; break;
      case 'task': v = v && L.tasks; break;
    }
    n.show = v || forced.has(n);
  });
  EDGES.forEach(e => { e.show = e.a.show && e.b.show && (e.kind !== 'actlink' || L.actlinks) && ((e.kind !== 'pwork' && e.kind !== 'pcircle') || L.plinks); });
  countLayers();
}

/* ================================================================ canvas renderer */
const cv = $('#sky'), ctx = cv.getContext('2d');
let W = 0, H = 0, DPR = 1, F = 800, OX = 0;
function resize() { DPR = Math.min(2, window.devicePixelRatio || 1); W = innerWidth; H = innerHeight; cv.width = W * DPR; cv.height = H * DPR; F = Math.min(W, H) * 1.05; }
addEventListener('resize', resize);
let cyaw, syaw, cp, sp;
function proj(x, y, z, o) {
  const dx = x - CAM.tx, dy = y - CAM.ty, dz = z - CAM.tz;
  const x1 = dx * cyaw - dz * syaw, z1 = dx * syaw + dz * cyaw;
  const y2 = dy * cp - z1 * sp, z2 = dy * sp + z1 * cp;
  const zc = z2 + CAM.dist;
  if (zc < 30) { o.ok = false; return o; }
  const s = F / zc; o.ok = true; o.X = OX + x1 * s; o.Y = H / 2 + y2 * s; o.Z = zc; o.s = s; return o;
}
const STARS = Array.from({ length: 420 }, (_, i) => { const d = fib(i, 420, 1.3); return [d[0] * 5200, d[1] * 5200, d[2] * 5200, .2 + hash('s' + i) * .8]; });
let PICK = [], last = performance.now();
function frame(now) {
  requestAnimationFrame(frame);
  const dt = Math.min(64, now - last); last = now;
  if (FLY) { const k = Math.min(1, (now - FLY.t0) / FLY.dur), e = k < .5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
    ['tx', 'ty', 'tz', 'dist'].forEach(p => { CAM[p] = FLY.from[p] + (FLY.to[p] - FLY.from[p]) * e; }); if (k >= 1) FLY = null; }
  if (AUTO && now - lastInteract > 6000 && !document.hidden) CAM.yaw += dt * 0.00004;
  draw();
}
function fog(Z) { return clamp(1.45 - Z / (CAM.dist * 1.75), .16, 1); }
function draw() {
  cyaw = Math.cos(CAM.yaw); syaw = Math.sin(CAM.yaw); cp = Math.cos(CAM.pitch); sp = Math.sin(CAM.pitch);
  const pw = $('#panel').classList.contains('on') && W > 760 ? $('#panel').offsetWidth : 0; OX += ((W - pw) / 2 - OX) * .12; if (!OX) OX = W / 2;
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0); ctx.clearRect(0, 0, W, H);
  const o = {};
  ctx.fillStyle = '#9cc6ff';
  for (const s of STARS) { proj(s[0] + CAM.tx, s[1] + CAM.ty, s[2] + CAM.tz, o); if (!o.ok) continue; ctx.globalAlpha = s[3] * .5; ctx.fillRect(o.X, o.Y, 1.2, 1.2); }
  for (const n of NODES) { if (!n.show) { n.P = null; continue; } n.P = proj(n.x, n.y, n.z, n.P || {}); if (!n.P.ok) n.P = null; }
  const hasF = !!FOCUS;
  ctx.lineCap = 'round';
  for (const e of EDGES) {
    if (!e.show || !e.a.P || !e.b.P) continue;
    let al = e.al * Math.min(fog(e.a.P.Z), fog(e.b.P.Z));
    if (hasF) al *= (FOCUS.has(e.a) && FOCUS.has(e.b)) ? 1.8 : .12;
    if (al < .015) continue;
    ctx.globalAlpha = Math.min(1, al); ctx.strokeStyle = e.col; ctx.lineWidth = e.w * clamp(e.a.P.s * 1.4, .5, 2.2);
    ctx.setLineDash(e.dash || []);
    if (e.kind === 'path') ctx.lineDashOffset = -performance.now() / 80;
    ctx.beginPath(); ctx.moveTo(e.a.P.X, e.a.P.Y); ctx.lineTo(e.b.P.X, e.b.P.Y); ctx.stroke();
  }
  ctx.setLineDash([]); ctx.lineDashOffset = 0;
  PICK = [];
  if (L.files || (SEL && (SEL.node || SEL.file))) {
    const selDir = SEL ? (SEL.file ? SEL.file.dirNode : SEL.node) : null;
    const tl = {};
    for (const f of FILES) {
      const dn = f.dirNode;
      if (!dn.P) continue;
      const mine = dn === selDir;
      if (!L.files && !mine) continue;
      proj(f.x, f.y, f.z, o); if (!o.ok) continue;
      let al = (.22 + f.b * .78) * fog(o.Z);
      const inF = hasF && (FOCUS.has(dn) || (FOCUS.fh && f.hid === FOCUS.fh) || (FOCUS.fc && f.contacts.includes(FOCUS.fc)));
      if (hasF && !mine && !inF) al *= .15;
      const sz = (.5 + f.b * 1.9) * clamp(o.s * 1.3, .45, 2.6);
      ctx.globalAlpha = al; ctx.fillStyle = mine ? '#ffffff' : f.col;
      if (sz > 1.5) { ctx.beginPath(); ctx.arc(o.X, o.Y, sz, 0, 6.283); ctx.fill(); if (f.b > .7 && sz > 2) { ctx.globalAlpha = al * .25; ctx.beginPath(); ctx.arc(o.X, o.Y, sz * 2.6, 0, 6.283); ctx.fill(); } }
      else ctx.fillRect(o.X - sz / 2, o.Y - sz / 2, sz, sz);
      if (L.flinks || (hasF && FOCUS.fh === f.hid) || (hasF && FOCUS.fc && f.contacts.includes(FOCUS.fc))) {
        const tgt = hasF && FOCUS.fc ? BYID['u:' + FOCUS.fc] : BYID['h:' + f.hid];
        if (tgt && tgt.P && tgt.show) (tl[tgt.id] = tl[tgt.id] || { c: tgt.col || f.col, n: tgt, pts: [] }).pts.push(o.X, o.Y);
      }
      if (mine || inF || o.s > .9) PICK.push({ file: f, X: o.X, Y: o.Y, R: Math.max(sz, 3), Z: o.Z });
      if (SEL && SEL.file === f) { ctx.globalAlpha = 1; ctx.strokeStyle = '#fff'; ctx.lineWidth = 1.4; ctx.beginPath(); ctx.arc(o.X, o.Y, sz + 6, 0, 6.283); ctx.stroke(); }
    }
    ctx.lineWidth = .6;
    Object.values(tl).forEach(t => { ctx.globalAlpha = hasF ? .16 : .05; ctx.strokeStyle = t.c; ctx.beginPath();
      for (let k = 0; k < t.pts.length; k += 2) { ctx.moveTo(t.n.P.X, t.n.P.Y); ctx.lineTo(t.pts[k], t.pts[k + 1]); } ctx.stroke(); });
  }
  const vis = NODES.filter(n => n.P).sort((a, b) => b.P.Z - a.P.Z);
  for (const n of vis) drawNode(n, hasF && !FOCUS.has(n));
  ctx.globalAlpha = 1;
  if (L.labels) drawLabels(vis);
  for (const n of vis) PICK.push({ node: n, X: n.P.X, Y: n.P.Y, R: clamp(n.r * n.P.s, 6, 60), Z: n.P.Z });
}
function ring(X, Y, R, pct, col, w) {
  ctx.lineWidth = w; ctx.strokeStyle = 'rgba(255,255,255,.1)'; ctx.beginPath(); ctx.arc(X, Y, R, 0, 6.283); ctx.stroke();
  ctx.strokeStyle = col; ctx.beginPath(); ctx.arc(X, Y, R, -Math.PI / 2, -Math.PI / 2 + 6.283 * clamp(pct, 0, 100) / 100); ctx.stroke();
}
function hexPath(X, Y, R) { ctx.beginPath(); for (let i = 0; i < 6; i++) { const a = Math.PI / 6 + i * Math.PI / 3; ctx[i ? 'lineTo' : 'moveTo'](X + R * Math.cos(a), Y + R * Math.sin(a)); } ctx.closePath(); }
let _hf, _bf, _mf;
const headFont = () => _hf || (_hf = getComputedStyle(document.documentElement).getPropertyValue('--h-head').trim());
const bodyFont = () => _bf || (_bf = getComputedStyle(document.documentElement).getPropertyValue('--h-body').trim());
const monoFont = () => _mf || (_mf = getComputedStyle(document.documentElement).getPropertyValue('--h-mono').trim());
const initials = s => s.split(/\s+/).filter(Boolean).map(w => w[0]).slice(0, 2).join('').toUpperCase();
function drawNode(n, dim) {
  const P = n.P, cap = { folder: 22, person: 16, act: 13, task: 13, root: 40 }[n.kind] || 400, R = clamp(n.r * P.s, 1.6, cap), fg = fog(P.Z);
  const A = (dim ? .16 : 1) * fg;
  const sel = SEL && SEL.node === n, hov = HOV && HOV.node === n;
  ctx.globalAlpha = A;
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  switch (n.kind) {
    case 'core': {
      const g = ctx.createRadialGradient(P.X, P.Y, 0, P.X, P.Y, R * 2.2); g.addColorStop(0, 'rgba(127,227,255,.55)'); g.addColorStop(.5, 'rgba(27,111,168,.25)'); g.addColorStop(1, 'rgba(10,26,51,0)');
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(P.X, P.Y, R * 2.2, 0, 6.283); ctx.fill();
      ctx.fillStyle = '#071426'; ctx.strokeStyle = '#4fd1ff'; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(P.X, P.Y, R, 0, 6.283); ctx.fill(); ctx.stroke();
      ring(P.X, P.Y, R * 1.14, overall(), '#5cf2a5', Math.max(2, R * .08));
      ctx.setLineDash([3, 9]); ctx.strokeStyle = '#4fd1ff'; ctx.lineWidth = 1; ctx.beginPath(); ctx.arc(P.X, P.Y, R * 1.45, performance.now() / 4000, performance.now() / 4000 + 6.283); ctx.stroke(); ctx.setLineDash([]);
      const name = n.label.length > 14 ? initials(n.label) : n.label;
      ctx.fillStyle = '#fff'; ctx.font = `600 ${Math.max(9, R * (name.length > 8 ? .26 : .36))}px ${headFont()}`;
      ctx.fillText(name, P.X, P.Y); break;
    }
    case 'hub': {
      const h = hub(n.hid);
      ctx.fillStyle = h.color; ctx.globalAlpha = A * .1; ctx.beginPath(); ctx.arc(P.X, P.Y, R * 1.6, 0, 6.283); ctx.fill(); ctx.globalAlpha = A;
      ctx.fillStyle = '#0a1424'; ctx.strokeStyle = h.color; ctx.lineWidth = 1.6; ctx.beginPath(); ctx.arc(P.X, P.Y, R, 0, 6.283); ctx.fill(); ctx.stroke();
      ring(P.X, P.Y, R * 1.18, hubProg(n.hid), h.color, Math.max(2, R * .09));
      ctx.fillStyle = h.color; ctx.font = `600 ${Math.max(8, R * .62)}px ${headFont()}`; ctx.fillText(h.other ? '?' : initials(h.name), P.X, P.Y + 1); break;
    }
    case 'profile': {
      const p = prof(n.pid);
      ctx.fillStyle = p.color; ctx.globalAlpha = A * .08; ctx.beginPath(); ctx.arc(P.X, P.Y, R * 1.55, 0, 6.283); ctx.fill(); ctx.globalAlpha = A;
      ctx.fillStyle = '#0a1424'; ctx.strokeStyle = p.color; ctx.lineWidth = 1.6; ctx.beginPath(); ctx.arc(P.X, P.Y, R, 0, 6.283); ctx.fill(); ctx.stroke();
      ring(P.X, P.Y, R * 1.16, prog(n.pid), '#5cf2a5', Math.max(2.5, R * .1));
      if (R > 12) {
        if (p.due) { const d = new Date(p.due + 'T00:00:00');
          ctx.fillStyle = p.color; ctx.font = `600 ${Math.round(R * .3)}px ${monoFont()}`; ctx.fillText(d.toLocaleDateString('en-GB', { month: 'short' }).toUpperCase(), P.X, P.Y - R * .32);
          ctx.fillStyle = '#fff'; ctx.font = `600 ${Math.round(R * .62)}px ${headFont()}`; ctx.fillText(String(d.getDate()), P.X, P.Y + R * .18);
          ctx.fillStyle = '#8aa0bd'; ctx.font = `${Math.round(R * .22)}px ${monoFont()}`; ctx.fillText(String(d.getFullYear()), P.X, P.Y + R * .62); }
        else { ctx.fillStyle = p.color; ctx.font = `600 ${Math.round(R * .5)}px ${headFont()}`; ctx.fillText(p.none ? '∗' : '◆', P.X, P.Y); }
      }
      const nt = TASKS.filter(t => t.c === n.pid).length;
      if (nt && R > 14) { const bx = P.X + R * .78, by = P.Y - R * .78, br = Math.max(8, R * .22); ctx.fillStyle = '#2a1800'; ctx.strokeStyle = '#ffb547'; ctx.lineWidth = 1.3;
        ctx.beginPath(); ctx.arc(bx, by, br, 0, 6.283); ctx.fill(); ctx.stroke(); ctx.fillStyle = '#ffb547'; ctx.font = `${Math.round(br * 1.05)}px ${monoFont()}`; ctx.fillText(nt, bx, by + .5); }
      break;
    }
    case 'root': {
      hexPath(P.X, P.Y, R); ctx.fillStyle = '#0d1530'; ctx.fill(); ctx.strokeStyle = '#a5b4fc'; ctx.lineWidth = 1.5; ctx.stroke();
      ctx.fillStyle = '#a5b4fc'; ctx.font = `600 ${Math.max(8, R * .55)}px ${headFont()}`; ctx.fillText('▤', P.X, P.Y + 1); break;
    }
    case 'folder': {
      ctx.fillStyle = n.col; ctx.globalAlpha = A * .22; ctx.beginPath(); ctx.arc(P.X, P.Y, R * 1.9, 0, 6.283); ctx.fill();
      ctx.globalAlpha = A * .95; ctx.beginPath(); ctx.arc(P.X, P.Y, R, 0, 6.283); ctx.fill();
      if (R > 5) { ctx.globalAlpha = A; ctx.strokeStyle = 'rgba(255,255,255,.55)'; ctx.lineWidth = 1; ctx.stroke(); }
      break;
    }
    case 'person': {
      ctx.fillStyle = '#0a1424'; ctx.strokeStyle = n.col; ctx.lineWidth = Math.max(1.2, R * .25); ctx.beginPath(); ctx.arc(P.X, P.Y, R, 0, 6.283); ctx.fill(); ctx.stroke();
      if (R > 9) { ctx.fillStyle = n.col; ctx.font = `600 ${Math.round(R * .8)}px ${bodyFont()}`; ctx.fillText(initials(n.ref.name), P.X, P.Y + .5); }
      break;
    }
    case 'act': {
      ctx.fillStyle = n.col; ctx.globalAlpha = A * (n.past ? .45 : .95); ctx.beginPath(); ctx.moveTo(P.X, P.Y - R); ctx.lineTo(P.X + R, P.Y); ctx.lineTo(P.X, P.Y + R); ctx.lineTo(P.X - R, P.Y); ctx.closePath(); ctx.fill(); break;
    }
    case 'task': {
      ctx.fillStyle = n.col; const s = R * 1.6; ctx.fillRect(P.X - s / 2, P.Y - s / 2, s, s); break;
    }
  }
  if (sel || hov) { ctx.globalAlpha = 1; ctx.strokeStyle = sel ? '#ffffff' : 'rgba(255,255,255,.6)'; ctx.lineWidth = sel ? 2 : 1.2; ctx.setLineDash(sel ? [] : [3, 3]);
    ctx.beginPath(); ctx.arc(P.X, P.Y, R * (n.kind === 'profile' || n.kind === 'hub' ? 1.35 : 1.6) + 4, 0, 6.283); ctx.stroke(); ctx.setLineDash([]); }
}
function drawLabels(vis) {
  const cand = [];
  for (const n of vis) {
    const R = Math.min(n.r * n.P.s, 40); let pr = -1, size = 11;
    const inF = FOCUS && FOCUS.has(n);
    if (SEL && SEL.node === n) { pr = 300; size = 14; }
    else if (HOV && HOV.node === n) { pr = 250; size = 13; }
    else if (n.kind === 'profile') { pr = 200; size = 15; }
    else if (n.kind === 'hub') { pr = 190; size = 13.5; }
    else if (n.kind === 'core') continue;
    else if (n.kind === 'root') { pr = 180; size = 13; }
    else if (n.kind === 'folder') { const top = !n.parent || n.parent.ck !== n.ck; if ((top && R > 4.2) || R > 8 || inF) { pr = 100 - n.depth * 10 + R + (inF ? 60 : 0) + (top ? 20 : 0); size = 11 + (inF ? 1 : 0); } }
    else if (n.kind === 'person' && (R > 10 || inF)) { pr = 50 + R + (inF ? 70 : 0); }
    else if ((n.kind === 'act' || n.kind === 'task') && (R > 11 || inF)) { pr = 40 + R + (inF ? 60 : 0); size = 10.5; }
    if (pr < 0) continue;
    if (FOCUS && !inF && pr < 180) continue;
    cand.push([pr, n, size, R]);
  }
  cand.sort((a, b) => b[0] - a[0]);
  const boxes = []; let drawn = 0;
  ctx.textAlign = 'center'; ctx.textBaseline = 'top';
  for (const [pr, n, size, R] of cand) {
    if (drawn > 160) break;
    const lab = n.label.length > 46 ? n.label.slice(0, 44) + '…' : n.label;
    const big = n.kind === 'profile' || n.kind === 'hub';
    ctx.font = `${big ? 600 : 500} ${size}px ${big ? headFont() : bodyFont()}`;
    const w = ctx.measureText(lab).width, x = n.P.X, y = n.P.Y + R * (big ? 1.32 : 1.1) + 4;
    const box = [x - w / 2 - 3, y - 1, x + w / 2 + 3, y + size + 2];
    if (pr < 180 && boxes.some(b => !(box[2] < b[0] || box[0] > b[2] || box[3] < b[1] || box[1] > b[3]))) continue;
    boxes.push(box); drawn++;
    ctx.globalAlpha = clamp(fog(n.P.Z) * 1.2, .35, 1);
    ctx.lineWidth = 3.5; ctx.strokeStyle = 'rgba(5,10,19,.9)'; ctx.strokeText(lab, x, y);
    ctx.fillStyle = n.kind === 'folder' ? '#cfe0f5' : '#ffffff'; ctx.fillText(lab, x, y);
    if (n.kind === 'profile' && size >= 14) { ctx.font = `10.5px ${monoFont()}`; const sub = Math.round(prog(n.pid)) + '% · ' + ACT.filter(a => a.c === n.pid).length + ' activities';
      ctx.strokeText(sub, x, y + size + 3); ctx.fillStyle = '#8aa0bd'; ctx.fillText(sub, x, y + size + 3); }
  }
  ctx.globalAlpha = 1;
}

/* ================================================================ interaction */
function pick(x, y) {
  let best = null, bd = 1e9;
  for (const p of PICK) { const d = Math.hypot(p.X - x, p.Y - y); const lim = p.R + (p.file ? 4 : 5); if (d <= lim) { const score = d / lim + p.Z / 1e5 + (p.file ? .4 : 0); if (score < bd) { bd = score; best = p; } } }
  return best;
}
const ptrs = new Map(); let drag = null, lastTap = { t: 0, key: null };
cv.addEventListener('contextmenu', e => e.preventDefault());
cv.addEventListener('pointerdown', e => {
  cv.setPointerCapture(e.pointerId); ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY }); lastInteract = performance.now();
  $('#qres').classList.remove('on');
  if (ptrs.size === 2) { const [a, b] = [...ptrs.values()]; drag = { mode: 'pinch', d: Math.hypot(a.x - b.x, a.y - b.y), dist: CAM.dist, cx: (a.x + b.x) / 2, cy: (a.y + b.y) / 2, tx: CAM.tx, ty: CAM.ty, tz: CAM.tz }; return; }
  drag = { mode: (e.button === 2 || e.shiftKey) ? 'pan' : 'rot', sx: e.clientX, sy: e.clientY, x: e.clientX, y: e.clientY, moved: false, tx: CAM.tx, ty: CAM.ty, tz: CAM.tz };
});
cv.addEventListener('pointermove', e => {
  if (ptrs.has(e.pointerId)) ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (drag) {
    lastInteract = performance.now(); FLY = null;
    if (drag.mode === 'pinch' && ptrs.size === 2) { const [a, b] = [...ptrs.values()]; const d = Math.hypot(a.x - b.x, a.y - b.y);
      CAM.dist = clamp(drag.dist * drag.d / Math.max(20, d), 120, 7000); panBy((a.x + b.x) / 2 - drag.cx, (a.y + b.y) / 2 - drag.cy, drag); return; }
    if (Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) > 5) drag.moved = true;
    if (!drag.moved) return;
    cv.classList.add('drag');
    if (drag.mode === 'pan') panBy(e.clientX - drag.sx, e.clientY - drag.sy, drag);
    else { CAM.yaw -= (e.clientX - drag.x) * .005; CAM.pitch = clamp(CAM.pitch + (e.clientY - drag.y) * .005, -1.45, 1.45); }
    drag.x = e.clientX; drag.y = e.clientY; return;
  }
  const p = pick(e.clientX, e.clientY);
  HOV = p; cv.classList.toggle('hover', !!p);
  const tip = $('#tip');
  if (p) { tip.innerHTML = tipHtml(p); tip.style.display = 'block'; tip.style.left = Math.min(e.clientX + 14, innerWidth - 430) + 'px'; tip.style.top = (e.clientY + 16) + 'px'; }
  else tip.style.display = 'none';
});
function panBy(dx, dy, st) {
  const s0 = F / CAM.dist, cyw = Math.cos(CAM.yaw), syw = Math.sin(CAM.yaw), cpp = Math.cos(CAM.pitch), spp = Math.sin(CAM.pitch);
  const right = [cyw, 0, -syw], down = [-syw * spp, cpp, -cyw * spp];
  CAM.tx = st.tx - (right[0] * dx + down[0] * dy) / s0; CAM.ty = st.ty - (right[1] * dx + down[1] * dy) / s0; CAM.tz = st.tz - (right[2] * dx + down[2] * dy) / s0;
}
function endPtr(e) {
  ptrs.delete(e.pointerId); cv.classList.remove('drag');
  if (!drag) return;
  if (drag.mode !== 'pinch' && !drag.moved) {
    const p = pick(e.clientX, e.clientY), now = performance.now();
    const key = p ? (p.file ? 'f:' + p.file.rel : p.node.id) : null;
    if (p && key === lastTap.key && now - lastTap.t < 420) { activate(p); lastTap = { t: 0, key: null }; }
    else { lastTap = { t: now, key }; if (p) select(p.file ? { file: p.file } : { node: p.node }); else if (SEL) deselect(); }
  }
  if (ptrs.size === 0) drag = null;
}
cv.addEventListener('pointerup', endPtr); cv.addEventListener('pointercancel', endPtr);
cv.addEventListener('wheel', e => { e.preventDefault(); lastInteract = performance.now(); FLY = null; CAM.dist = clamp(CAM.dist * Math.exp(e.deltaY * .0012), 120, 7000); }, { passive: false });
function activate(p) {
  if (p.file) return openPath(p.file.rel);
  const n = p.node;
  if (n.kind === 'folder' || n.kind === 'root') return openPath(n.path);
  flyTo(n, .55);
}
function tipHtml(p) {
  if (p.file) return esc(p.file.name) + '<small>' + esc(fmtSize(p.file.size)) + ' · ' + esc((p.file.mt || '').slice(0, 10)) + (p.file.topics.length ? ' · ' + esc(p.file.topics.join(', ')) : '') + '</small>';
  const n = p.node;
  if (n.kind === 'folder' || n.kind === 'root') return esc(n.label) + '<small>' + esc(n.path || '(top)') + ' · ' + (n.tot || 0) + ' files</small>';
  if (n.kind === 'person') return esc(n.ref.name) + '<small>' + esc([n.ref.fields.role, n.ref.fields.organisation].filter(Boolean).join(' · ')) + (n.ref.acts.length ? ' · ' + n.ref.acts.length + ' activities' : '') + (n.ref.tasks.length ? ' · ' + n.ref.tasks.length + ' tasks' : '') + '</small>';
  if (n.kind === 'act') return esc(n.label) + '<small>' + fmtD(n.ref.start) + ' → ' + fmtD(n.ref.end) + ' · ' + esc(n.ref.status) + ' · ' + esc(hub(n.hid).short) + '</small>';
  if (n.kind === 'task') return esc(n.label) + '<small>' + esc(n.ref.column) + ' · ' + esc(n.ref.priority) + (n.ref.date ? ' · ' + fmtD(n.ref.date) : '') + '</small>';
  if (n.kind === 'profile') { const p0 = prof(n.pid); return esc(p0.name) + '<small>' + (p0.due ? 'due ' + fmtD(p0.due) + ' · ' : '') + Math.round(prog(n.pid)) + '%</small>'; }
  if (n.kind === 'hub') return esc(hub(n.hid).name) + '<small>' + Math.round(hubProg(n.hid)) + '% of its activities done</small>';
  return esc(n.label);
}
function flyTo(n, scale) {
  const dists = { core: 2900, hub: 1300, profile: 1250, root: 900, folder: 420, person: 420, act: 420, task: 420 };
  const d = (dists[n.kind] || 600) * (scale || 1);
  FLY = { t0: performance.now(), dur: 750, from: { tx: CAM.tx, ty: CAM.ty, tz: CAM.tz, dist: CAM.dist }, to: { tx: n.x, ty: n.y, tz: n.z, dist: d } };
  lastInteract = performance.now();
}
function select(s, noFly) {
  SEL = s;
  const n = s.node || (s.file && s.file.dirNode);
  FOCUS = new Set([n]);
  (n.nb || []).forEach(x => FOCUS.add(x));
  let p = n.parent; while (p) { FOCUS.add(p); p = p.parent; }
  if (n.kind === 'profile') { NODES.forEach(x => { if (x.pid === n.pid) FOCUS.add(x); }); }
  if (n.kind === 'hub') { NODES.forEach(x => { if (x.hid === n.hid && (x.kind === 'act' || x.kind === 'folder' || x.kind === 'person')) FOCUS.add(x); }); FOCUS.fh = n.hid; }
  if (n.kind === 'person') { FOCUS.fc = n.ref.id; FILES.forEach(f => { if (f.contacts.includes(n.ref.id)) FOCUS.add(f.dirNode); }); }
  if (n.kind === 'core') FOCUS = null;
  computeVisible();
  if (!noFly) flyTo(s.file ? Object.assign({}, n, { kind: 'file', x: s.file.x, y: s.file.y, z: s.file.z }) : n, s.file ? .5 : 1);
  openPanel(s);
}
function deselect() { SEL = null; FOCUS = null; computeVisible(); $('#panel').classList.remove('on'); }

/* ================================================================ panel */
function heroHtml(title, kind, tint) {
  return `<div class="hero short" style="background:radial-gradient(ellipse at 30% 30%,${tint}55,#0b1626 70%)"><span class="kind">${esc(kind)}</span><h2>${esc(title)}</h2></div>`;
}
function bigRing(pct, col) { const r = 30, c = 2 * Math.PI * r; return `<svg width="76" height="76" viewBox="-38 -38 76 76"><circle r="${r}" fill="none" stroke="rgba(255,255,255,.08)" stroke-width="6"/><circle r="${r}" fill="none" stroke="${col}" stroke-width="6" stroke-linecap="round" transform="rotate(-90)" stroke-dasharray="${c * pct / 100} ${c}"/></svg>`; }
const sec = (title, body, n) => `<div class="sec"><h3>${title}${n !== undefined ? ` <span class="n">${n}</span>` : ''}</h3>${body}</div>`;
const actRow = a => `<div class="row" data-go="a:${esc(a.id)}"><span class="ic" style="color:${hub(a.hub).color}">◆</span><span class="rt">${esc(a.title)}</span><span class="rr">${esc(a.status)}</span><span class="rs">${fmtD(a.start)} → ${fmtD(a.end)}${a.owner ? ' · ' + esc(a.owner) : ''}</span></div>`;
const taskRow = t => `<div class="row" data-go="t:${esc(t.id)}"><span class="ic" style="color:${t.priority === 'high' ? '#ff6b6b' : '#ff8a5c'}">■</span><span class="rt">${esc(t.title)}</span><span class="rr">${esc(t.column)}</span><span class="rs">${esc(t.priority)} priority${t.date ? ' · ' + fmtD(t.date) : ''}${t.time ? ' ' + esc(t.time) : ''}</span></div>`;
const personRow = p => `<div class="row" data-go="u:${esc(p.id)}"><span class="ic" style="color:#9be3c4">●</span><span class="rt">${esc(p.name)}</span><span class="rr">${esc(p.fields.relationship || '')}</span><span class="rs">${esc([p.fields.role, p.fields.organisation].filter(Boolean).join(' · '))}</span></div>`;
const folderRow = n => `<div class="row" data-go="${esc(n.id)}"><span class="ic" style="color:${n.col}">●</span><span class="rt">${esc(n.label)}</span><span class="rr">${n.tot} files</span><span class="rs">${esc(n.path)}</span></div>`;
const fileRow = f => `<div class="row" data-fid="${f.i}"><span class="ic" style="color:${f.col}">${esc((f.name.split('.').pop() || '').slice(0, 5))}</span><span class="rt">${esc(f.name)}</span><span class="rr">${fmtSize(f.size)}</span><span class="rs">${esc(f.dirNode.path || '(top)')} · ${esc((f.mt || '').slice(0, 10))}</span></div>`;
const bar = (label, pct, col, go) => `<div class="bar" data-go="${esc(go)}"><span>${esc(label)}</span><span class="tr"><i style="width:${clamp(pct, 0, 100)}%;background:${col}"></i></span><span class="v">${Math.round(pct)}%</span></div>`;
const tagsOf = list => (list || []).map(t => { const h = HUBS.find(x => x.name === t); return `<span class="tag" style="border:1px solid ${h ? h.color : '#888'};color:${h ? h.color : '#888'}">${esc(t)}</span>`; }).join('');
const boardBtn = (hashPart, label) => `<a class="hbtn small" href="/#${hashPart}">${label}</a>`;
function filesSec(fs, title) {
  if (!fs.length) return '';
  return sec(title || 'Files', fs.slice(0, 40).map(fileRow).join('') + (fs.length > 40 ? `<div class="meta">… and ${fs.length - 40} more</div>` : ''), fs.length);
}
function openPanel(s) {
  const b = $('#pbody');
  b.innerHTML = s.file ? fileHtml(s.file) : nodeHtml(s.node);
  $('#panel').classList.add('on');
  b.scrollTop = 0;
  b.querySelectorAll('[data-go]').forEach(el => el.onclick = () => { const n = BYID[el.dataset.go]; if (n) select({ node: n }); });
  b.querySelectorAll('[data-fid]').forEach(el => el.onclick = () => select({ file: FILES[+el.dataset.fid] }));
  b.querySelectorAll('[data-open]').forEach(el => el.onclick = () => openPath(el.dataset.open, el.dataset.reveal === '1'));
}
function nodeHtml(n) {
  const doc = RAW.state.doc;
  switch (n.kind) {
    case 'core': {
      const pct = overall();
      return heroHtml(settings().project_name, 'Project', '#4fd1ff') +
        sec('Progress', `<div class="prow">${bigRing(pct, '#5cf2a5')}<div><div class="bigpct">${Math.round(pct)}%</div><div class="counts">${ACT.length} activities · ${TASKS.length} open tasks · ${PEOPLE.length} people · ${(RAW.files.files || []).length} files</div></div></div>`) +
        (PROFS.some(p => !p.none) ? sec('Milestones', PROFS.filter(p => !p.none).map(p => bar(p.short + (p.due ? ' · ' + fmtD(p.due) : ''), prog(p.id), p.color, 'p:' + p.id)).join('')) : '') +
        sec('Topics', HUBS.filter(h => !h.other).map(h => bar(h.name, hubProg(h.id), h.color, 'h:' + h.id)).join('') || '<div class="meta">No topics yet: add them under Setup on the board.</div>');
    }
    case 'hub': {
      const h = hub(n.hid), acts = ACT.filter(a => a.hub === h.id), ppl = PEOPLE.filter(p => p.hub === h.id || p.topics.includes(h.name));
      const folders = NODES.filter(x => x.kind === 'folder' && x.hid === h.id && (!x.parent || x.parent.kind !== 'folder' || x.parent.hid !== h.id));
      const fs = FILES.filter(f => f.hid === h.id);
      return heroHtml(h.name, h.other ? 'Not tagged with a topic' : 'Topic', h.color) +
        (h.keywords.length ? sec('Keywords', h.keywords.map(k => `<span class="kw">${esc(k)}</span>`).join('')) : '') +
        sec('Progress', `<div class="prow">${bigRing(hubProg(h.id), h.color)}<div class="counts">${acts.length} activities · ${ppl.length} people · ${fs.length} files</div></div>`) +
        (acts.length ? sec('Activities', acts.map(actRow).join(''), acts.length) : '') +
        (ppl.length ? sec('People', ppl.map(personRow).join(''), ppl.length) : '') +
        (folders.length ? sec('Folders', folders.map(folderRow).join(''), folders.length) : '') + filesSec(fs);
    }
    case 'profile': {
      const p = prof(n.pid), acts = ACT.filter(a => a.c === p.id), tks = TASKS.filter(t => t.c === p.id), ppl = PEOPLE.filter(x => x.ps.includes(p.id));
      const m = p.ref;
      return heroHtml(p.name, p.none ? 'Work without a milestone' : 'Milestone', p.color) +
        (m ? sec('Milestone', `<div class="prow">${bigRing(prog(p.id), '#5cf2a5')}<div><div class="bigpct">${Math.round(prog(p.id))}%</div><div class="counts">due ${fmtD(m.due) || '—'} · ${esc(m.status)}${m.owner ? ' · ' + esc(m.owner) : ''}</div></div></div>${m.notes ? `<p class="mdp">${esc(m.notes)}</p>` : ''}<div class="btnrow">${boardBtn('milestones', 'Open on the board')}</div>`) : '') +
        (acts.length ? sec('Activities', acts.map(actRow).join(''), acts.length) : '') +
        (tks.length ? sec('Open tasks', tks.map(taskRow).join(''), tks.length) : '') +
        (ppl.length ? sec('People', ppl.map(personRow).join(''), ppl.length) : '');
    }
    case 'act': {
      const a = n.ref, ppl = PEOPLE.filter(p => a.contacts.includes(p.id)), tks = TASKS.filter(t => t.activity === a.id);
      const deps = doc.links.filter(l => l.to === a.id).map(l => ACT.find(x => x.id === l.from)).filter(Boolean);
      const next = doc.links.filter(l => l.from === a.id).map(l => ACT.find(x => x.id === l.to)).filter(Boolean);
      const ms = a.milestone && doc.milestones.find(m => m.id === a.milestone);
      return heroHtml(a.title, 'Activity', hub(n.hid).color) +
        sec('Activity', `<div class="kv"><span>Dates</span><b>${fmtD(a.start) || '—'} → ${fmtD(a.end) || '—'}</b><span>Status</span><b>${esc(a.status)}</b>${a.owner ? `<span>Owner</span><b>${esc(a.owner)}</b>` : ''}${ms ? `<span>Milestone</span><b>${esc(ms.title)}</b>` : ''}${(a.keywords || []).length ? `<span>Thread keywords</span><b>${esc(a.keywords.join(', '))}</b>` : ''}</div>${a.topics.length ? `<div style="margin-top:8px">${tagsOf(a.topics)}</div>` : ''}${a.notes ? `<p class="mdp">${esc(a.notes)}</p>` : ''}
          <div class="btnrow">${boardBtn('thread/' + a.id, 'Open its thread')}${boardBtn('activity/' + a.id, 'Edit on the board')}</div>`) +
        (deps.length ? sec('Depends on', deps.map(actRow).join(''), deps.length) : '') + (next.length ? sec('Leads to', next.map(actRow).join(''), next.length) : '') +
        (ppl.length ? sec('People', ppl.map(personRow).join(''), ppl.length) : '') + (tks.length ? sec('Open tasks', tks.map(taskRow).join(''), tks.length) : '');
    }
    case 'task': {
      const t = n.ref, a = t.activity && ACT.find(x => x.id === t.activity), ppl = PEOPLE.filter(p => t.contacts.includes(p.id));
      return heroHtml(t.title, t.kind === 'meeting' ? 'Meeting' : 'Task', n.col) +
        sec('Card', `<div class="kv"><span>Column</span><b>${esc(t.column)}</b><span>Priority</span><b>${esc(t.priority)}</b>${t.date ? `<span>Date</span><b>${fmtD(t.date)} ${esc(t.time || '')}</b>` : ''}</div>${t.topics.length ? `<div style="margin-top:8px">${tagsOf(t.topics)}</div>` : ''}${t.notes ? `<p class="mdp">${esc(t.notes)}</p>` : ''}<div class="btnrow">${boardBtn('task/' + t.id, 'Open on the board')}</div>`) +
        (a ? sec('Activity', actRow(a)) : '') + (ppl.length ? sec('People', ppl.map(personRow).join(''), ppl.length) : '');
    }
    case 'person': {
      const p = n.ref, flds = settings().contact_fields.filter(f => p.fields[f.key]);
      const circle = ((RAW.net || {}).edges || []).filter(e => e.why.includes('mail') && (e.a === 'c:' + p.id || e.b === 'c:' + p.id))
        .map(e => ({ w: e.w, p: PEOPLE.find(x => 'c:' + x.id === (e.a === 'c:' + p.id ? e.b : e.a)) })).filter(x => x.p).sort((a, b) => b.w - a.w);
      const fs = FILES.filter(f => f.contacts.includes(p.id));
      return heroHtml(p.name, 'Person', n.col) +
        sec('Contact', `<div class="kv">${flds.map(f => `<span>${esc(f.label)}</span><b>${f.type === 'email' ? `<a href="mailto:${esc(p.fields[f.key])}">${esc(p.fields[f.key])}</a>` : esc(p.fields[f.key])}</b>`).join('')}</div>${p.topics.length ? `<div style="margin-top:8px">${tagsOf(p.topics)}</div>` : ''}${p.notes ? `<p class="mdp">${esc(p.notes)}</p>` : ''}`) +
        (p.acts.length ? sec('Activities', p.acts.map(actRow).join(''), p.acts.length) : '') + (p.tasks.length ? sec('Open tasks', p.tasks.map(taskRow).join(''), p.tasks.length) : '') +
        (circle.length ? sec('Mails most with', circle.slice(0, 12).map(x => personRow(x.p)).join(''), circle.length) : '') + filesSec(fs, 'Files that mention them');
    }
    case 'folder': case 'root': {
      const kids = NODES.filter(x => x.parent === n), fs = FILES.filter(f => f.dirNode === n);
      const parts = (n.path || '').split('/').filter(Boolean);
      const crumbs = `<div class="crumbs"><a data-go="d:w">Working folder</a>${parts.map((x, i) => `<i>/</i><a data-go="d:w/${esc(parts.slice(0, i + 1).join('/'))}">${esc(x)}</a>`).join('')}</div>`;
      return heroHtml(n.label, n.kind === 'root' ? 'Working folder' : 'Folder · ' + hub(n.hid).short, n.col) +
        sec('Where', crumbs + `<div class="counts" style="margin-top:6px">${n.tot || 0} files${kids.length ? ' · ' + kids.length + ' sub-folders' : ''}</div>${local() ? `<div class="btnrow"><button class="hbtn small" data-open="${esc(n.path)}">Open folder</button></div>` : ''}`) +
        (kids.length ? sec('Folders', kids.map(folderRow).join(''), kids.length) : '') + filesSec(fs);
    }
  }
  return heroHtml(n.label, n.kind, '#4fd1ff');
}
function fileHtml(f) {
  const ppl = PEOPLE.filter(p => f.contacts.includes(p.id));
  return heroHtml(f.name, 'File', f.col) +
    sec('File', `<div class="kv"><span>Folder</span><b>${esc(f.dirNode.path || '(top)')}</b><span>Size</span><b>${fmtSize(f.size)}</b><span>Modified</span><b>${esc(f.mt || '')}</b></div>${f.topics.length ? `<div style="margin-top:8px">${tagsOf(f.topics)}</div>` : ''}
      ${local() ? `<div class="btnrow"><button class="hbtn small pri" data-open="${esc(f.rel)}">Open</button><button class="hbtn small" data-open="${esc(f.rel)}" data-reveal="1">Show in folder</button></div>` : ''}`) +
    (ppl.length ? sec('Mentions', ppl.map(personRow).join(''), ppl.length) : '') + sec('Folder', folderRow(f.dirNode));
}

/* ================================================================ search */
let SIDX = [];
function buildSearch() {
  SIDX = [];
  NODES.forEach(n => { const k = { hub: 'topic', profile: 'milestone', act: 'activity', task: 'task', person: 'person', folder: 'folder', root: 'folder' }[n.kind];
    if (!k) return; const extra = n.kind === 'person' ? Object.values(n.ref.fields).join(' ') : n.kind === 'hub' ? hub(n.hid).keywords.join(' ') : n.kind === 'act' ? (n.ref.keywords || []).join(' ') : (n.path || '');
    SIDX.push({ k, label: n.label, sub: n.kind === 'folder' ? n.path : n.kind === 'act' ? fmtD(n.ref.start) + ' → ' + fmtD(n.ref.end) : '', text: (n.label + ' ' + extra).toLowerCase(), node: n, col: n.col }); });
  FILES.forEach(f => SIDX.push({ k: 'file', label: f.name, sub: f.dirNode.path, text: (f.rel + ' ' + f.topics.join(' ')).toLowerCase(), file: f, col: f.col }));
}
const KORDER = { milestone: 0, topic: 1, activity: 2, person: 3, task: 4, folder: 5, file: 6 };
let QRES = [], QK = -1;
function doSearch() {
  const q = $('#q').value.trim().toLowerCase(), box = $('#qres');
  if (q.length < 2) { box.classList.remove('on'); return; }
  const words = q.split(/\s+/);
  QRES = SIDX.filter(x => words.every(w => x.text.includes(w))).sort((a, b) => KORDER[a.k] - KORDER[b.k] || a.label.length - b.label.length).slice(0, 60);
  QK = -1;
  box.innerHTML = QRES.map((r, i) => `<div class="qr" data-i="${i}"><span class="kd"><i style="background:${r.col}"></i>${r.k}</span><span>${esc(r.label)}</span>${r.sub ? `<small>${esc(r.sub)}</small>` : ''}</div>`).join('') || '<div class="qr"><span class="kd"></span><span>Nothing found.</span></div>';
  box.classList.add('on');
  box.querySelectorAll('[data-i]').forEach(el => el.onclick = () => pickResult(+el.dataset.i));
}
function pickResult(i) {
  const r = QRES[i]; if (!r) return;
  $('#qres').classList.remove('on');
  if (r.node) { r.node.show = true; select({ node: r.node }); } else select({ file: r.file });
}
$('#q').addEventListener('input', doSearch);
$('#q').addEventListener('keydown', e => {
  const els = [...$('#qres').querySelectorAll('[data-i]')];
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); QK = clamp(QK + (e.key === 'ArrowDown' ? 1 : -1), 0, els.length - 1); els.forEach((x, k) => x.classList.toggle('k', k === QK)); if (els[QK]) els[QK].scrollIntoView({ block: 'nearest' }); }
  else if (e.key === 'Enter') pickResult(QK < 0 ? 0 : QK);
  else if (e.key === 'Escape') $('#qres').classList.remove('on');
});

/* ================================================================ layers and controls */
const LAYERS = [['hubs', 'Topics', '#e879f9'], ['profiles', 'Milestones', '#ffb547'], ['acts', 'Activities', '#4fd1ff'], ['actlinks', 'Dependencies', '#dbe7f7'],
  ['tasks', 'Open tasks', '#ff8a5c'], ['people', 'People', '#9be3c4'], ['plinks', 'People ↔ work and mail', '#9be3c4'], ['folders', 'Folders', '#a5b4fc'],
  ['files', 'Files', '#ffffff'], ['flinks', 'Files ↔ topics', '#a5b4fc'], ['labels', 'Labels', '#dbe7f7']];
function countLayers() {
  const c = { hubs: HUBS.length, profiles: PROFS.length, acts: ACT.length, tasks: TASKS.length, people: PEOPLE.length, folders: NODES.filter(n => n.kind === 'folder').length, files: FILES.length,
    actlinks: RAW.state ? RAW.state.doc.links.length : 0 };
  document.querySelectorAll('#layerList em[data-c]').forEach(e => { e.textContent = c[e.dataset.c] ?? ''; });
}
function renderLayers() {
  $('#layerList').innerHTML = LAYERS.map(([k, label, col]) => `<label class="lt"><input type="checkbox" data-l="${k}"${L[k] ? ' checked' : ''}><i style="background:${col}"></i>${label}<em data-c="${k}"></em></label>`).join('');
  document.querySelectorAll('[data-l]').forEach(cb => cb.onchange = () => { L[cb.dataset.l] = cb.checked; SS('layers', L); computeVisible(); });
  $('#pchips').innerHTML = PROFS.map(p => `<span class="pc${HIDDEN.has(p.id) ? ' off' : ''}" data-p="${esc(p.id)}"><i style="background:${p.color}"></i>${esc(p.short)}</span>`).join('') || '<span class="meta">No milestones yet</span>';
  document.querySelectorAll('[data-p]').forEach(el => el.onclick = () => { const id = el.dataset.p; HIDDEN.has(id) ? HIDDEN.delete(id) : HIDDEN.add(id); SS('hidden', [...HIDDEN]); el.classList.toggle('off'); computeVisible(); });
  $('#depth').value = MAXDEPTH; $('#depthV').textContent = MAXDEPTH;
  $('#depth').oninput = () => { MAXDEPTH = +$('#depth').value; $('#depthV').textContent = MAXDEPTH; SS('depth', MAXDEPTH); computeVisible(); };
  $('#autoRot').checked = AUTO; $('#autoRot').onchange = () => { AUTO = $('#autoRot').checked; SS('auto', AUTO); };
  countLayers();
}
$('#lCollapse').onclick = () => $('#layers').classList.add('off');
$('#lOpen').onclick = () => $('#layers').classList.remove('off');
$('#bFit').onclick = () => { FLY = { t0: performance.now(), dur: 750, from: { ...CAM }, to: { tx: 0, ty: 0, tz: 0, dist: 2900 } }; };
$('#bTop').onclick = () => { CAM.pitch = 1.35; lastInteract = performance.now(); };
$('#bReset').onclick = () => { Object.assign(CAM, { yaw: 0.35, pitch: 0.42, dist: 2900, tx: 0, ty: 0, tz: 0 }); deselect(); };
$('#pClose').onclick = deselect;
$('#bOut').onclick = async e => { e.preventDefault(); try { await api('/api/logout', { body: {} }); } catch (x) { /* already out */ } location.href = '/login'; };
addEventListener('keydown', e => { if (e.key === 'Escape' && document.activeElement !== $('#q')) deselect(); });
function updateKpis() { $('#kOverall').textContent = Math.round(overall()) + '%'; $('#kActs').textContent = ACT.length; $('#kTasks').textContent = TASKS.length; }
function srcInfo() {
  const fm = RAW.state.filemap;
  $('#srcInfo').innerHTML = (fm.scanned_at ? `Files: scan of ${esc(fm.root || '')} (${esc(fm.which || '')}), ${esc(fm.scanned_at)}.` : 'No file scan yet: set the working folder under Setup on the board and press Scan.') +
    (RAW.state.mail.fetched_at ? `<br>Mail: ${RAW.state.mail.count} messages, read ${esc(RAW.state.mail.fetched_at)}.` : '');
  if (RAW.state.features.local) $('#bOut').style.display = 'none';
}

/* ================================================================ start */
async function start() {
  resize();
  try {
    const [state, files, net] = await Promise.all([api('/api/state'), api('/api/files'), api('/api/network').catch(() => ({ edges: [] }))]);
    RAW = { state, files, net };
  } catch (e) { $('#loadMsg').textContent = e.message; return; }
  document.title = settings().project_name + ' · Constellation';
  $('#sub').textContent = settings().project_name;
  buildModel(); buildGraph(); renderLayers(); updateKpis(); srcInfo();
  $('#loading').classList.add('off');
  requestAnimationFrame(frame);
  if (!ACT.length && !PEOPLE.length && !FILES.length) toast('The map fills up as you add topics, milestones, activities and people, and scan the working folder.');
}
start();
})();
