"use strict";
/* Stellar PM board. Plain JavaScript, no build step. */

// ------------------------------------------------------------------ basics
const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const S = {doc: null, features: {}, filemap: {}, mail: {}, user: "", today: "", view: "today", events: [], eventsError: null,
           todayMode: "board", calMonth: null, contactSearch: "", contactTopic: "", fileSearch: "", fileTopic: "",
           files: null, network: null, netKinds: {contact: true, person: true, topic: true, activity: true, milestone: true, folder: false},
           actMode: "timeline", sort: {}};
const COLS = [["today", "Today"], ["tomorrow", "Tomorrow"], ["later", "Later"]];
const PRI = [["high", "H"], ["medium", "M"], ["low", "L"]];
const MS_STATUS = ["not started", "in progress", "done", "at risk", "delayed"];
const ACT_STATUS = ["planned", "ongoing", "done", "on hold", "cancelled"];
const KIND_COLOR = {contact: "#4fd1ff", person: "#7f8fb3", activity: "#5cf2a5", milestone: "#ffb547", folder: "#ff7a59"};

async function api(path, {method = "GET", body, raw} = {}) {
  const opt = {method, headers: {"X-Stellar": "1"}};
  if (body !== undefined) {
    if (raw) { opt.body = body; } else { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  }
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (r.status === 401 && j.login) { location.href = "/login?next=" + encodeURIComponent(location.pathname); throw new Error("Signed out"); }
  if (j.doc) absorb(j);
  if (!r.ok) { const e = new Error(j.error || `Request failed (${r.status})`); e.data = j; throw e; }
  return j;
}
function absorb(j) {
  for (const k of ["doc", "features", "filemap", "mail", "user", "today", "auto"]) if (k in j) S[k] = j[k];
}
function toast(msg, err) {
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.textContent = msg;
  document.body.append(t);
  setTimeout(() => t.remove(), err ? 6000 : 2800);
}
async function act(fn, okMsg) {
  try { const r = await fn(); if (okMsg) toast(typeof okMsg === "function" ? okMsg(r) : okMsg); render(); return r; }
  catch (e) { toast(e.message, true); if (e.data && e.data.conflict) render(); return null; }
}
async function busy(label, fn) {
  const b = document.createElement("div");
  b.className = "busy"; b.textContent = label;
  document.body.append(b);
  try { return await fn(); } finally { b.remove(); }
}
const settings = () => S.doc.settings;
const mod = k => settings().modules[k];
const topicColor = name => (settings().topics.find(t => t.name === name) || {}).color || "#a5b4fc";
const tags = list => (list || []).map(t => `<span class="tag" style="color:${esc(topicColor(t))}">${esc(t)}</span>`).join("");
const byId = (kind, id) => S.doc[kind].find(x => x.id === id);
const fmtDate = d => d ? new Date(d + "T00:00:00").toLocaleDateString(undefined, {day: "numeric", month: "short"}) : "";
const isoDay = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const parseWhen = s => s ? new Date(s.replace(" ", "T")) : null;

// ------------------------------------------------------------------ dialogs
function dialog(html, {wide = false, cls = ""} = {}) {
  const d = document.createElement("dialog");
  d.className = (wide ? "wide " : "") + cls;
  d.innerHTML = `<form method="dialog">${html}</form>`;
  $("#dialogs").append(d);
  d.addEventListener("close", () => d.remove());
  d.showModal();
  return d;
}
function multiPick(name, options, chosen) {
  if (!options.length) return `<div class="muted small">Nothing to choose yet.</div>`;
  const set = new Set(chosen || []);
  return `<div class="multi">${options.map(([v, label, color]) =>
    `<label${color ? ` style="color:${esc(color)}"` : ""}><input type="checkbox" name="${name}" value="${esc(v)}"${set.has(v) ? " checked" : ""}> ${esc(label)}</label>`).join("")}</div>`;
}
const picked = (form, name) => $$(`input[name="${name}"]:checked`, form).map(i => i.value);
const opts = (list, cur, blank) => (blank !== undefined ? `<option value="">${esc(blank)}</option>` : "") +
  list.map(([v, l]) => `<option value="${esc(v)}"${v === cur ? " selected" : ""}>${esc(l)}</option>`).join("");
const topicOpts = () => settings().topics.map(t => [t.name, t.name, t.color]);
const contactOpts = () => S.doc.contacts.slice().sort((a, b) => a.name.localeCompare(b.name)).map(c => [c.id, c.name]);

// ------------------------------------------------------------------ shell
const VIEWS = [
  ["today", "To-do", "tasks"], ["search", "Search", null], ["reminders", "Reminders", "tasks"], ["contacts", "Contacts", "contacts"], ["network", "Network", "network"],
  ["files", "Files", "files"], ["milestones", "Milestones", "milestones"], ["activities", "Activities", "activities"],
  ["setup", "Setup", null],
];
function render() {
  if (!S.doc) return;
  const visible = VIEWS.filter(([, , m]) => !m || mod(m));
  if (!visible.some(([v]) => v === S.view)) S.view = visible[0][0];
  $("#projectName").textContent = settings().project_name;
  document.title = `${settings().project_name} · Stellar PM`;
  $("#tabs").innerHTML = visible.map(([v, label]) =>
    `<button class="tab" role="tab" data-view="${v}" aria-selected="${v === S.view}">${label}</button>`).join("");
  $("#who").textContent = S.features.local ? "Local mode" : (S.user ? `Signed in as ${S.user}` : "");
  $("#logout").hidden = !!S.features.local;
  const main = $("#main");
  const fn = {today: viewToday, search: viewSearch, reminders: viewReminders, contacts: viewContacts, network: viewNetwork, files: viewFiles,
              milestones: viewMilestones, activities: viewActivities, setup: viewSetup}[S.view];
  main.innerHTML = "";
  fn(main);
}
document.addEventListener("click", e => {
  const tab = e.target.closest(".tab[data-view]");
  if (tab) { S.view = tab.dataset.view; history.replaceState(null, "", "#" + S.view); render(); window.scrollTo(0, 0); }
});
$("#logout").addEventListener("click", async () => { await api("/api/logout", {method: "POST", body: {}}).catch(() => {}); location.href = "/login"; });

// ------------------------------------------------------------------ TO-DO
function viewToday(main) {
  const tasks = S.doc.tasks;
  let lastStart = ""; try { lastStart = localStorage.getItem("stellar_daystart") || ""; } catch (e) {}
  const tomorrowCount = tasks.filter(t => t.column === "tomorrow").length;
  const meetingsToday = upcomingToday();
  main.innerHTML = `
    <div class="viewhead"><div><h1>To-do</h1><p>Drag cards to plan the day. The order in a column is the order you work in.</p></div>
      <div class="spacer"></div>
      <div class="chips"><button class="chip" data-mode="board" aria-pressed="${S.todayMode === "board"}">Board</button>
      <button class="chip" data-mode="calendar" aria-pressed="${S.todayMode === "calendar"}">Calendar</button></div>
      <button class="btn" id="newTask">+ Task</button><button class="btn" id="newMeeting">+ Meeting</button><button class="btn" id="newRem">+ Reminder</button>
      <button class="btn ghost" id="prepTomorrow" title="Ask Claude to prepare the first step of each card in Tomorrow">Prepare tomorrow</button></div>
    ${lastStart !== S.today && tomorrowCount ? `<div class="banner"><span>New day. Move the ${tomorrowCount} card${tomorrowCount > 1 ? "s" : ""} in <b>Tomorrow</b> to <b>Today</b>?</span>
      <button class="btn small primary" id="startDay">Move to Today</button><button class="btn small ghost" id="skipDay">Not now</button></div>` : ""}
    ${S.eventsError ? `<div class="banner err">${esc(S.eventsError)}</div>` : ""}
    ${autoBanners()}
    ${meetingsToday.length ? `<div class="banner ok"><b>Today:</b> ${meetingsToday.map(e => `${esc(e.start.slice(11, 16))} ${esc(e.title)}`).join(" · ")}</div>` : ""}
    <div id="todayBody"></div>`;
  $$(".chip[data-mode]", main).forEach(b => b.onclick = () => { S.todayMode = b.dataset.mode; render(); });
  $("#newTask").onclick = () => taskDialog({column: "today"});
  $("#newMeeting").onclick = () => taskDialog({column: "today", kind: "meeting", date: S.today});
  $("#newRem").onclick = () => reminderDialog({});
  $("#prepTomorrow").onclick = prepDialog;
  wireAutoBanners(main);
  const sd = $("#startDay");
  if (sd) sd.onclick = () => act(async () => {
    const moved = tasks.filter(t => t.column === "tomorrow").sort((a, b) => a.order - b.order);
    const base = Math.max(0, ...tasks.filter(t => t.column === "today").map(t => t.order));
    await api("/api/items/tasks/bulk", {method: "POST", body: {items: moved.map((t, i) => ({...t, column: "today", order: base + i + 1})), what: "Started a new day"}});
    try { localStorage.setItem("stellar_daystart", S.today); } catch (e) {}
  }, "Tomorrow's cards are now in Today");
  const sk = $("#skipDay");
  if (sk) sk.onclick = () => { try { localStorage.setItem("stellar_daystart", S.today); } catch (e) {} render(); };
  if (S.todayMode === "calendar") return viewCalendar($("#todayBody"));
  const body = $("#todayBody");
  body.innerHTML = `<div class="kanban">${COLS.map(([c, label]) => {
    const list = tasks.filter(t => t.column === c).sort((a, b) => a.order - b.order);
    return `<section class="col" data-col="${c}"><h3>${label} <span class="n">${list.length}</span></h3>
      <div class="cards">${list.map(card).join("")}</div>
      <div class="quickadd"><input placeholder="+ Add a task and press Enter" data-quick="${c}" aria-label="Add a task to ${label}"></div></section>`;
  }).join("")}</div>
  <details class="done-list"><summary>Done (${tasks.filter(t => t.column === "done").length})</summary>
    <div class="cards" style="margin-top:8px">${tasks.filter(t => t.column === "done").sort((a, b) => (b.done_at || "").localeCompare(a.done_at || "")).slice(0, 60).map(card).join("")}</div></details>`;
  $$("input[data-quick]", body).forEach(inp => inp.addEventListener("keydown", e => {
    if (e.key !== "Enter" || !inp.value.trim()) return;
    const col = inp.dataset.quick;
    const top = Math.min(1, ...tasks.filter(t => t.column === col).map(t => t.order));
    const title = inp.value.trim();
    act(() => api("/api/items/tasks", {method: "POST", body: {item: {title, column: col, priority: "medium", order: col === "today" ? Math.max(0, ...tasks.filter(t => t.column === col).map(t => t.order)) + 1 : top - 1}}}))
      .then(() => { const again = $(`input[data-quick="${col}"]`); if (again) again.focus(); });
  }));
  wireCards(body);
}
function card(t) {
  const sub = [t.kind === "meeting" ? "Meeting" : "", t.date ? fmtDate(t.date) : "", t.time || "", t.work_type || "",
               t.waiting_on ? "waiting on " + ((byId("contacts", t.waiting_on) || {}).name || "someone") : "",
               ...(t.topics || []).slice(0, 2)].filter(Boolean).join(" · ");
  return `<div class="card p-${t.priority}${t.kind === "meeting" ? " meeting" : ""}" data-id="${t.id}">
    <span class="grip" title="Drag to move">⋮⋮</span>
    <button class="done" title="${t.column === "done" ? "Back to Today" : "Mark done"}" aria-label="Done"></button>
    <div class="t"><b>${esc(t.title)}</b>${sub ? `<span>${esc(sub)}</span>` : ""}</div>
    <div class="pr">${PRI.map(([p, l]) => `<button class="${p}${t.priority === p ? " on" : ""}" data-pri="${p}" title="${p} priority">${l}</button>`).join("")}</div>
  </div>`;
}
function saveTask(t, patch, msg) {
  return act(() => api("/api/items/tasks", {method: "POST", body: {item: {...t, ...patch}}}), msg);
}
function wireCards(root) {
  $$(".card", root).forEach(el => {
    const t = byId("tasks", el.dataset.id);
    $$("[data-pri]", el).forEach(b => b.onclick = e => { e.stopPropagation(); if (t.priority !== b.dataset.pri) saveTask(t, {priority: b.dataset.pri}); });
    $(".done", el).onclick = e => { e.stopPropagation(); saveTask(t, t.column === "done" ? {column: "today", done_at: ""} : {column: "done"}, t.column === "done" ? null : "Done ✓"); };
    $(".t", el).onclick = () => taskDialog(t);
    if (t.column !== "done") $(".grip", el).addEventListener("pointerdown", e => startDrag(e, el, t));
  });
}
function startDrag(e, el, t) {
  e.preventDefault();
  const rect = el.getBoundingClientRect();
  const ghost = el.cloneNode(true);
  ghost.classList.add("dragging");
  ghost.style.width = rect.width + "px";
  document.body.append(ghost);
  const ph = document.createElement("div");
  ph.className = "placeholder";
  el.after(ph);
  el.classList.add("ghost");
  el.style.display = "none";
  const dx = e.clientX - rect.left, dy = e.clientY - rect.top;
  const move = ev => {
    ghost.style.left = (ev.clientX - dx) + "px"; ghost.style.top = (ev.clientY - dy) + "px";
    const col = document.elementsFromPoint(ev.clientX, ev.clientY).map(n => n.closest && n.closest(".col")).find(Boolean);
    $$(".col").forEach(c => c.classList.toggle("drop", c === col));
    if (!col) return;
    const cards = $$(".card:not(.ghost)", $(".cards", col));
    const before = cards.find(c => { const r = c.getBoundingClientRect(); return ev.clientY < r.top + r.height / 2; });
    if (before) before.before(ph); else $(".cards", col).append(ph);
    if (ev.clientY < 60) window.scrollBy(0, -12); else if (ev.clientY > innerHeight - 60) window.scrollBy(0, 12);
  };
  const up = () => {
    removeEventListener("pointermove", move); removeEventListener("pointerup", up); removeEventListener("pointercancel", up);
    ghost.remove();
    $$(".col").forEach(c => c.classList.remove("drop"));
    const col = ph.closest(".col");
    if (!col) { ph.remove(); el.style.display = ""; el.classList.remove("ghost"); return; }
    const prev = ph.previousElementSibling && ph.previousElementSibling.classList.contains("card") ? byId("tasks", ph.previousElementSibling.dataset.id) : null;
    let nextEl = ph.nextElementSibling;
    while (nextEl && nextEl.classList.contains("ghost")) nextEl = nextEl.nextElementSibling;
    const next = nextEl && nextEl.classList.contains("card") ? byId("tasks", nextEl.dataset.id) : null;
    const order = prev && next ? (prev.order + next.order) / 2 : prev ? prev.order + 1 : next ? next.order - 1 : 1;
    ph.remove(); el.style.display = ""; el.classList.remove("ghost");
    const column = col.dataset.col;
    if (column === t.column && order === t.order) return;
    // keep the move visible at once, then save
    Object.assign(t, {column, order});
    render();
    saveTask(t, {column, order});
  };
  addEventListener("pointermove", move); addEventListener("pointerup", up); addEventListener("pointercancel", up);
  move(e);
}
function taskDialog(t) {
  const isNew = !t.id;
  const d = dialog(`
    <h2>${isNew ? (t.kind === "meeting" ? "New meeting" : "New task") : "Edit"}</h2>
    <label class="f">Title</label><input name="title" value="${esc(t.title || "")}" required>
    <div class="grid3">
      <div><label class="f">Kind</label><select name="kind">${opts([["task", "Task"], ["meeting", "Meeting"]], t.kind || "task")}</select></div>
      <div><label class="f">Column</label><select name="column">${opts([...COLS, ["done", "Done"]], t.column || "later")}</select></div>
      <div><label class="f">Priority</label><select name="priority">${opts(PRI.map(([p]) => [p, p[0].toUpperCase() + p.slice(1)]), t.priority || "medium")}</select></div>
    </div>
    <div class="grid3">
      <div><label class="f">Date</label><input type="date" name="date" value="${esc(t.date || "")}"></div>
      <div><label class="f">Time <small>(reminder)</small></label><input type="time" name="time" value="${esc(t.time || "")}"></div>
      <div><label class="f">Until</label><input type="time" name="end_time" value="${esc(t.end_time || "")}"></div>
    </div>
    ${settings().topics.length ? `<label class="f">Topics</label>${multiPick("topics", topicOpts(), t.topics)}` : ""}
    ${mod("contacts") && S.doc.contacts.length ? `<label class="f">People</label>${multiPick("contacts", contactOpts(), t.contacts)}` : ""}
    <div class="grid2">
      ${mod("activities") ? `<div><label class="f">Activity</label><select name="activity">${opts(S.doc.activities.map(a => [a.id, a.title]), t.activity, "—")}</select></div>` : ""}
      ${mod("milestones") ? `<div><label class="f">Milestone</label><select name="milestone">${opts(S.doc.milestones.map(m => [m.id, m.title]), t.milestone, "—")}</select></div>` : ""}
    </div>
    <div class="grid2">
      <div><label class="f">Type of work</label><select name="work_type">${opts(auto().work_types.map(w => [w.name, w.name]), t.work_type || "", "—")}</select></div>
      <div><label class="f">Reference numbers <small>(order, invoice, contract…)</small></label><input name="refs" value="${esc((t.refs || []).join(", "))}"></div>
    </div>
    ${mod("contacts") && S.doc.contacts.length ? `<div class="grid3">
      <div><label class="f">Waiting on</label><select name="waiting_on">${opts(contactOpts(), t.waiting_on || "", "nobody")}</select></div>
      <div><label class="f">Since</label><input type="date" name="waiting_since" value="${esc(t.waiting_since || "")}"></div>
      <div><label class="f">Chase after <small>(working days)</small></label><input type="number" min="1" max="30" name="follow_days" placeholder="${auto().follow_up_days}" value="${t.follow_days || ""}"></div></div>` : ""}
    <label class="f">Notes</label><textarea name="notes">${esc(t.notes || "")}</textarea>
    <div id="taskHelp"></div>
    <div class="actions">${isNew ? "" : `<button class="btn danger left" value="delete" formnovalidate>Delete</button>`}
      <button class="btn ghost" value="cancel" formnovalidate>Cancel</button><button class="btn primary" value="save">Save</button></div>`);
  const f = $("form", d);
  if (!isNew) loadTaskHelp(t, $("#taskHelp", d));
  f.addEventListener("submit", e => {
    const v = e.submitter && e.submitter.value;
    if (v === "delete") { if (confirm("Delete this card?")) act(() => api("/api/items/tasks/delete", {method: "POST", body: {id: t.id}}), "Deleted"); else e.preventDefault(); return; }
    if (v !== "save") return;
    const fd = new FormData(f);
    const item = {...t, title: fd.get("title"), kind: fd.get("kind"), column: fd.get("column"), priority: fd.get("priority"),
                  date: fd.get("date"), time: fd.get("time"), end_time: fd.get("end_time"), notes: fd.get("notes"),
                  topics: picked(f, "topics"), contacts: picked(f, "contacts"),
                  activity: fd.get("activity") || "", milestone: fd.get("milestone") || "",
                  work_type: fd.get("work_type") || "", refs: (fd.get("refs") || "").split(",").map(x => x.trim()).filter(Boolean),
                  waiting_on: fd.get("waiting_on") || "", waiting_since: fd.get("waiting_since") || "", follow_days: fd.get("follow_days") || ""};
    if (isNew && !item.work_type) delete item.work_type;
    if (isNew && !item.refs.length) delete item.refs;
    if (isNew) {
      const col = S.doc.tasks.filter(x => x.column === item.column);
      item.order = col.length ? Math.max(...col.map(x => x.order)) + 1 : 1;
    }
    if (item.column !== "done") item.done_at = "";
    act(() => api("/api/items/tasks", {method: "POST", body: {item}}), "Saved");
  });
}

// ------------------------------------------------------------------ calendar
function viewCalendar(root) {
  const now = new Date(S.today + "T00:00:00");
  const m = S.calMonth || new Date(now.getFullYear(), now.getMonth(), 1);
  S.calMonth = m;
  const start = new Date(m); start.setDate(1 - ((m.getDay() + 6) % 7));
  const items = {};
  const add = (day, html) => (items[day] = items[day] || []).push(html);
  S.doc.tasks.filter(t => t.date && t.column !== "done").forEach(t =>
    add(t.date, `<button class="ev ${t.kind === "meeting" ? "meeting" : "task " + t.priority}" data-task="${t.id}">${esc((t.time ? t.time + " " : "") + t.title)}</button>`));
  S.events.filter(e => !String(e.uid).startsWith("task:")).forEach(e =>
    add(e.start.slice(0, 10), `<div class="ev meeting" title="${esc(e.location || "")}">${esc((e.all_day ? "" : e.start.slice(11, 16) + " ") + e.title)}</div>`));
  if (mod("milestones")) S.doc.milestones.filter(x => x.due).forEach(x => add(x.due, `<div class="ev" style="background:rgba(255,181,71,.2)">◆ ${esc(x.title)}</div>`));
  let cells = "";
  for (let i = 0; i < 42; i++) {
    const d = new Date(start); d.setDate(start.getDate() + i);
    const k = isoDay(d);
    cells += `<div class="day${d.getMonth() !== m.getMonth() ? " other" : ""}${k === S.today ? " today" : ""}"><div class="d">${d.getDate()}</div>${(items[k] || []).join("")}</div>`;
  }
  root.innerHTML = `<div class="row" style="margin-bottom:10px"><button class="btn small" id="calPrev">‹</button>
    <b style="font:600 18px var(--head);letter-spacing:.08em;min-width:180px;text-align:center">${m.toLocaleDateString(undefined, {month: "long", year: "numeric"})}</b>
    <button class="btn small" id="calNext">›</button><button class="btn small ghost" id="calToday">This month</button>
    <span class="muted small">Calendar items come from scheduled cards${settings().calendar.ics_url || S.mail.count ? ", your calendar link and mail invitations" : ""}.</span></div>
    <div class="cal">${["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map(d => `<div class="dow">${d}</div>`).join("")}${cells}</div>`;
  $("#calPrev").onclick = () => { S.calMonth = new Date(m.getFullYear(), m.getMonth() - 1, 1); render(); };
  $("#calNext").onclick = () => { S.calMonth = new Date(m.getFullYear(), m.getMonth() + 1, 1); render(); };
  $("#calToday").onclick = () => { S.calMonth = null; render(); };
  $$("[data-task]", root).forEach(b => b.onclick = () => taskDialog(byId("tasks", b.dataset.task)));
}

// ------------------------------------------------------------------ reminders
function upcomingToday() {
  return S.events.filter(e => !e.all_day && e.start.slice(0, 10) === S.today && parseWhen(e.start) > new Date()).slice(0, 6);
}
async function loadEvents() {
  try { const r = await api("/api/events"); S.events = r.events || []; S.eventsError = r.error; S.reminderMinutes = r.reminder_minutes; S.desktop = r.desktop || {}; }
  catch (e) { /* offline: keep the last list */ }
}
function remindKey(e) { return "stellar_rem_" + e.uid + "_" + e.start; }
function checkReminders() {
  const mins = S.reminderMinutes ?? 5;
  if (!mins || S.alerting || $("dialog.reminder") || desktopOn()) return;
  const now = Date.now();
  for (const e of S.events) {
    if (e.all_day) continue;
    const at = parseWhen(e.start);
    if (!at || isNaN(at)) continue;
    const left = at.getTime() - now;
    if (left <= mins * 60000 && left > -60000) {
      let seen = false; try { seen = !!localStorage.getItem(remindKey(e)); } catch (x) {}
      if (seen) continue;
      showReminder(e, Math.max(0, Math.round(left / 60000)));
      return;
    }
  }
}
// while the desktop reminder program runs on this computer it shows every reminder (with the star across the whole
// screen), so the board stays quiet and nothing pops up twice
const desktopOn = () => !!(S.desktop && S.desktop.running);
function afterStar(fn) {
  // the star flies first; the window opens as it leaves the screen (dialogs sit above everything else)
  S.alerting = true;
  shootingStar();
  setTimeout(() => { S.alerting = false; fn(); }, 1700);
}
function showReminder(e, minutes) {
  try { localStorage.setItem(remindKey(e), "1"); } catch (x) {}
  beep();
  afterStar(() => meetingWindow(e, minutes));
}
function meetingWindow(e, minutes) {
  if ("Notification" in window && Notification.permission === "granted") {
    try { new Notification(`${e.title}`, {body: minutes ? `Starts in ${minutes} min` : "Starting now", icon: "/stellar-192.png", tag: e.uid}); } catch (x) {}
  }
  const d = dialog(`<h2>Meeting ${minutes ? `in ${minutes} min` : "now"}</h2>
    <p style="font-size:20px;margin:10px 0 4px"><b>${esc(e.title)}</b></p>
    <p class="muted">${esc(e.start.slice(11, 16))}${e.end ? "–" + esc(e.end.slice(11, 16)) : ""}${e.location ? " · " + esc(e.location) : ""}${e.status === "tentative" ? " · not yet accepted" : ""}</p>
    <div class="actions">${e.link ? `<a class="btn primary" href="${esc(e.link)}" target="_blank" rel="noopener">Join</a>` : ""}<button class="btn" value="snooze">Remind me in 2 min</button><button class="btn${e.link ? "" : " primary"}" value="ok">OK</button></div>`, {cls: "reminder"});
  $("form", d).addEventListener("submit", ev => {
    if (ev.submitter && ev.submitter.value === "snooze") {
      try { localStorage.removeItem(remindKey(e)); } catch (x) {}
      S.snoozeUntil = Date.now() + 120000;
    }
  });
}
function beep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    [0, .25, .5].forEach(t => { const o = ctx.createOscillator(), g = ctx.createGain(); o.frequency.value = 880; g.gain.value = .08;
      o.connect(g); g.connect(ctx.destination); o.start(ctx.currentTime + t); o.stop(ctx.currentTime + t + .15); });
  } catch (x) {}
}

// ------------------------------------------------------------------ own reminders
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const REPEAT_LABEL = {none: "Once", daily: "Every day", weekdays: "Every weekday (Mon–Fri)", weekly: "Every week on…", monthly: "Every month on this date"};
const at = (day, time) => new Date(`${isoDay(day)}T${time}:00`);
function occursOn(r, day) {
  const dayStr = isoDay(day);
  if (r.repeat === "none") return dayStr === r.date;
  if (r.date && dayStr < r.date && r.repeat !== "monthly") return false;   // repeats start on their date, if set
  if (r.until && dayStr > r.until) return false;
  const wd = (day.getDay() + 6) % 7;
  if (r.repeat === "daily") return true;
  if (r.repeat === "weekdays") return wd < 5;
  if (r.repeat === "weekly") return r.days.includes(wd);
  if (r.repeat === "monthly") {
    if (!r.date || dayStr < r.date) return false;
    const want = +r.date.slice(8, 10), last = new Date(day.getFullYear(), day.getMonth() + 1, 0).getDate();
    return day.getDate() === Math.min(want, last);
  }
  return false;
}
function nextOccurrence(r, from = new Date()) {
  if (!r.active) return null;
  const d = new Date(from); d.setHours(0, 0, 0, 0);
  for (let i = 0; i < 400; i++, d.setDate(d.getDate() + 1)) {
    if (occursOn(r, d) && at(d, r.time) > from) return at(d, r.time);
  }
  return null;
}
function lastOccurrence(r, now = new Date()) {
  const d = new Date(now); d.setHours(0, 0, 0, 0);
  for (let i = 0; i < 2; i++, d.setDate(d.getDate() - 1)) {
    if (occursOn(r, d) && at(d, r.time) <= now) return at(d, r.time);
  }
  return null;
}
const occKey = t => `${isoDay(t)} ${String(t.getHours()).padStart(2, "0")}:${String(t.getMinutes()).padStart(2, "0")}`;
function describeRepeat(r) {
  if (r.repeat === "none") return `Once, ${fmtDate(r.date)}`;
  if (r.repeat === "weekly") return "Every " + r.days.map(d => WEEKDAYS[d]).join(", ");
  if (r.repeat === "monthly") return `Monthly on the ${+r.date.slice(8, 10)}${["th", "st", "nd", "rd"][(+r.date.slice(8, 10) % 10 < 4 && Math.floor(+r.date.slice(8, 10) / 10) !== 1) ? +r.date.slice(8, 10) % 10 : 0]}`;
  return REPEAT_LABEL[r.repeat] + (r.until ? `, until ${fmtDate(r.until)}` : "");
}
function checkOwnReminders() {
  if (S.alerting || $("dialog.reminder") || desktopOn()) return;
  const now = new Date();
  for (const r of S.doc.reminders || []) {
    if (!r.active) continue;
    const occ = lastOccurrence(r, now);
    if (!occ) continue;
    // one-off reminders are still shown if the board was closed when they were due (up to 12 h late)
    const grace = r.repeat === "none" ? 12 * 3600e3 : 10 * 60e3;
    if (now - occ > grace) continue;
    const key = occKey(occ);
    if ((r.last_fired || "") >= key) continue;
    let seen = false; try { seen = localStorage.getItem("stellar_own_" + r.id) === key; } catch (x) {}
    if (seen) continue;
    try { localStorage.setItem("stellar_own_" + r.id, key); } catch (x) {}
    fireOwnReminder(r, occ, key);
    return;
  }
}
function fireOwnReminder(r, occ, key) {
  beep();
  if ("Notification" in window && Notification.permission === "granted") {
    try { new Notification(r.title, {body: r.note || `Reminder for ${r.time}`, icon: "/stellar-192.png", tag: "own" + r.id}); } catch (x) {}
  }
  // record it on the server so other open boards don't fire it again; one-off reminders switch off
  api("/api/items/reminders", {method: "POST", body: {item: {...r, last_fired: key, active: r.repeat !== "none"}}}).then(() => { if (S.view === "reminders") render(); }).catch(() => {});
  afterStar(() => ownReminderWindow(r, occ));
}
function ownReminderWindow(r, occ) {
  const late = Math.round((Date.now() - occ) / 60000);
  const d = dialog(`<h2>Reminder</h2>
    <p style="font-size:22px;margin:10px 0 4px"><b>${esc(r.title)}</b></p>
    ${r.note ? `<p>${esc(r.note)}</p>` : ""}
    <p class="muted small">${esc(r.time)} · ${esc(describeRepeat(r))}${late > 2 ? ` · due ${late} min ago` : ""}</p>
    ${r.task && byId("tasks", r.task) ? `<p class="small">Card: <a href="#" id="remCard">${esc(byId("tasks", r.task).title)}</a></p>` : ""}
    <div class="actions"><button class="btn" value="snooze10">Snooze 10 min</button><button class="btn primary" value="ok">OK</button></div>`, {cls: "reminder"});
  const rc = $("#remCard", d); if (rc) rc.onclick = ev => { ev.preventDefault(); d.close(); taskDialog(byId("tasks", r.task)); };
  $("form", d).addEventListener("submit", ev => {
    if (ev.submitter && ev.submitter.value === "snooze10") {
      const t = new Date(Date.now() + 10 * 60000);
      const hhmm = `${String(t.getHours()).padStart(2, "0")}:${String(t.getMinutes()).padStart(2, "0")}`;
      act(() => api("/api/items/reminders", {method: "POST", body: {item: {title: r.title, note: r.note, time: hhmm, date: isoDay(t), repeat: "none"}}}), `Snoozed until ${hhmm}`);
    }
  });
}
function shootingStar() {
  const c = document.createElement("canvas");
  c.className = "star-overlay";
  c.setAttribute("aria-hidden", "true");
  document.body.append(c);
  const dpr = devicePixelRatio || 1, W = innerWidth, H = innerHeight;
  c.width = W * dpr; c.height = H * dpr;
  const g = c.getContext("2d"); g.scale(dpr, dpr);
  const x0 = -80, y0 = H * (0.08 + Math.random() * 0.2), x1 = W + 80, y1 = H * (0.55 + Math.random() * 0.3);
  const dur = 2200, t0 = performance.now(), trail = [], sparks = [];
  const frame = now => {
    const t = Math.min(1, (now - t0) / dur), e = t < .5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
    const x = x0 + (x1 - x0) * e, y = y0 + (y1 - y0) * e + Math.sin(e * Math.PI) * -H * 0.08;
    trail.push({x, y});
    if (trail.length > 38) trail.shift();
    if (Math.random() < .7) sparks.push({x, y, vx: (Math.random() - .5) * 1.6, vy: Math.random() * 1.4, life: 1});
    g.clearRect(0, 0, W, H);
    for (let i = 1; i < trail.length; i++) {
      const a = i / trail.length;
      g.strokeStyle = `rgba(${180 + 75 * a},${220 + 35 * a},255,${a * .9})`;
      g.lineWidth = 1 + a * 6; g.lineCap = "round";
      g.beginPath(); g.moveTo(trail[i - 1].x, trail[i - 1].y); g.lineTo(trail[i].x, trail[i].y); g.stroke();
    }
    for (const s of sparks) { s.x += s.vx; s.y += s.vy; s.life -= .025;
      if (s.life > 0) { g.fillStyle = `rgba(255,${200 + 55 * s.life},${150 + 105 * s.life},${s.life})`; g.fillRect(s.x, s.y, 2, 2); } }
    const glow = g.createRadialGradient(x, y, 0, x, y, 26);
    glow.addColorStop(0, "rgba(255,255,255,1)"); glow.addColorStop(.25, "rgba(160,230,255,.85)"); glow.addColorStop(1, "rgba(79,209,255,0)");
    g.fillStyle = glow; g.beginPath(); g.arc(x, y, 26, 0, 7); g.fill();
    if (t < 1 || sparks.some(s => s.life > 0)) requestAnimationFrame(frame);
    else { c.style.opacity = "0"; setTimeout(() => c.remove(), 600); }
  };
  requestAnimationFrame(frame);
}
function viewReminders(main) {
  const list = (S.doc.reminders || []).map(r => ({r, next: nextOccurrence(r)}))
    .sort((a, b) => (a.next ? a.next.getTime() : Infinity) - (b.next ? b.next.getTime() : Infinity) || a.r.title.localeCompare(b.r.title));
  const fmtNext = d => d ? d.toLocaleString(undefined, {weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}) : "—";
  main.innerHTML = `<div class="viewhead"><div><h1>Reminders</h1><p>Your own reminders, once or on a schedule. When one is due, a shooting star crosses the board and a reminder window opens.</p></div>
    <div class="spacer"></div><button class="btn" id="tryStar">${desktopOn() ? "Test on the desktop" : "Show the shooting star"}</button><button class="btn primary" id="addR">+ Reminder</button></div>
    ${desktopOn() ? `<div class="banner ok"><span><b>Desktop reminders are running</b> on this computer${S.desktop.outlook ? ", reading Outlook" : ""}. They show every reminder and meeting, with the star across the whole screen, even when this window is closed.</span></div>`
      : `<div class="banner"><span>Reminders show while this board is open in a browser tab. For reminders on top of every window, even with the board closed, and for Outlook meetings, run the desktop reminder program (Windows: <b>Install Stellar PM.bat</b>; see the README).</span></div>`}
    ${!desktopOn() && "Notification" in window && Notification.permission !== "granted" ? `<div class="banner"><span>Allow desktop notifications to get reminders even when this tab is behind other windows.</span><button class="btn small" id="allowN">Allow</button></div>` : ""}
    ${list.length ? `<div class="tablewrap"><table class="t"><thead><tr><th>Reminder</th><th>Time</th><th>Repeats</th><th>Next</th><th>On</th></tr></thead><tbody>
      ${list.map(({r, next}) => `<tr class="click" data-id="${r.id}"${r.active ? "" : ' style="opacity:.5"'}><td><b>${esc(r.title)}</b>${r.note ? `<div class="small muted">${esc(r.note)}</div>` : ""}</td>
        <td>${esc(r.time)}</td><td>${esc(describeRepeat(r))}${r.task && byId("tasks", r.task) ? `<div class="small muted">Card: ${esc(byId("tasks", r.task).title)}</div>` : ""}</td><td>${esc(fmtNext(next))}</td>
        <td><input type="checkbox" data-toggle="${r.id}"${r.active ? " checked" : ""} aria-label="Reminder on"></td></tr>`).join("")}</tbody></table></div>`
    : `<div class="panel empty">No reminders yet. Add one for anything you mustn't forget, like a weekly timesheet, a daily stand-up or a one-off call.</div>`}
    <p class="small muted" style="margin-top:10px">Reminders pop up while the board is open in a browser tab. A one-off reminder that came due while the board was closed shows when you next open it (up to 12 hours late).</p>`;
  $("#addR").onclick = () => reminderDialog({});
  $("#tryStar").onclick = () => desktopOn()
    ? api("/api/reminders/test", {method: "POST", body: {}}).then(() => toast("Watch your screen: a test reminder comes within 5 seconds"), e => toast(e.message, true))
    : shootingStar();
  if ($("#allowN")) $("#allowN").onclick = () => Notification.requestPermission().then(() => render());
  $$("tr[data-id]", main).forEach(tr => tr.onclick = e => { if (!e.target.matches("[data-toggle]")) reminderDialog(byId("reminders", tr.dataset.id)); });
  $$("[data-toggle]", main).forEach(cb => cb.onchange = () => { const r = byId("reminders", cb.dataset.toggle); act(() => api("/api/items/reminders", {method: "POST", body: {item: {...r, active: cb.checked}}})); });
}
function reminderDialog(r) {
  const isNew = !r.id;
  const now = new Date(Date.now() + 3600e3);
  const d = dialog(`<h2>${isNew ? "New reminder" : "Edit reminder"}</h2>
    <label class="f">Remind me to</label><input name="title" value="${esc(r.title || "")}" required placeholder="e.g. Fill in timesheet">
    <div class="grid3"><div><label class="f">Time</label><input type="time" name="time" required value="${esc(r.time || `${String(now.getHours()).padStart(2, "0")}:00`)}"></div>
      <div><label class="f">Repeat</label><select name="repeat">${opts(Object.entries(REPEAT_LABEL), r.repeat || "none")}</select></div>
      <div id="rdate"><label class="f" id="rdateLabel">Date</label><input type="date" name="date" value="${esc(r.date || S.today)}"></div></div>
    <div id="runtil"><label class="f">Until <small>(optional last day)</small></label><input type="date" name="until" value="${esc(r.until || "")}"></div>
    <div id="rdays"><label class="f">On these days</label><div class="toggles">${WEEKDAYS.map((w, i) => `<label><input type="checkbox" name="days" value="${i}"${(r.days || []).includes(i) ? " checked" : ""}> ${w}</label>`).join("")}</div></div>
    <label class="f">Note <small>(optional)</small></label><input name="note" value="${esc(r.note || "")}">
    ${mod("tasks") ? `<label class="f">Link to a card <small>(the reminder gets an Open card button)</small></label><select name="task">${opts(S.doc.tasks.filter(t => t.column !== "done" || t.id === r.task).map(t => [t.id, t.title]), r.task, "—")}</select>` : ""}
    <label class="toggles" style="margin-top:12px"><label><input type="checkbox" name="active"${r.active === false ? "" : " checked"}> Reminder on</label></label>
    <div class="actions">${isNew ? "" : `<button class="btn danger left" value="delete" formnovalidate>Delete</button>`}
      <button class="btn ghost" value="cancel" formnovalidate>Cancel</button><button class="btn primary" value="save">Save</button></div>`);
  const f = $("form", d);
  const sync = () => { const rep = f.repeat.value;
    $("#rdays", d).hidden = rep !== "weekly";
    $("#runtil", d).hidden = rep === "none";
    $("#rdateLabel", d).textContent = rep === "none" ? "Date" : rep === "monthly" ? "First date (repeats on this day each month)" : "Starting";
  };
  f.repeat.onchange = sync; sync();
  f.addEventListener("submit", e => {
    const v = e.submitter && e.submitter.value;
    if (v === "delete") { if (confirm("Delete this reminder?")) act(() => api("/api/items/reminders/delete", {method: "POST", body: {id: r.id}}), "Deleted"); else e.preventDefault(); return; }
    if (v !== "save") return;
    const fd = new FormData(f);
    const item = {...r, title: fd.get("title"), time: fd.get("time"), repeat: fd.get("repeat"), date: fd.get("date") || "",
                  days: picked(f, "days").map(Number), note: fd.get("note"), active: !!fd.get("active"),
                  until: fd.get("repeat") === "none" ? "" : (fd.get("until") || ""), task: fd.get("task") || ""};
    // a changed schedule should fire again even if an older time already fired
    if (!isNew && (item.time !== r.time || item.date !== r.date || item.repeat !== r.repeat || item.until !== (r.until || ""))) item.last_fired = "";
    act(() => api("/api/items/reminders", {method: "POST", body: {item}}), "Saved");
  });
}

// ------------------------------------------------------------------ CONTACTS
function viewContacts(main) {
  const fields = settings().contact_fields;
  const shown = fields.slice(0, 5);
  const q = S.contactSearch.toLowerCase();
  const sort = S.sort.contacts || "name";
  let list = S.doc.contacts.filter(c => (!S.contactTopic || c.topics.includes(S.contactTopic)) &&
    (!q || [c.name, c.notes, ...Object.values(c.fields), ...c.topics].join(" ").toLowerCase().includes(q)));
  list.sort((a, b) => (sort === "name" ? a.name : (a.fields[sort] || "~")).localeCompare(sort === "name" ? b.name : (b.fields[sort] || "~")));
  const empties = S.doc.contacts.filter(c => fields.some(f => !c.fields[f.key])).length;
  main.innerHTML = `
    <div class="viewhead"><div><h1>Contacts</h1><p>${S.doc.contacts.length} people · ${empties} with empty fields. Choose the fields under Setup.</p></div>
      <div class="spacer"></div>
      <button class="btn primary" id="addC">+ Contact</button>
      <label class="btn" style="cursor:pointer">Import CSV<input type="file" accept=".csv,text/csv" id="csv" hidden></label>
      ${mod("email") ? `<button class="btn" id="fromMail">From mail</button>` : ""}
      <button class="btn" id="claude">Fill in with Claude</button></div>
    <div class="row" style="margin-bottom:10px"><input type="search" id="cq" placeholder="Search contacts" value="${esc(S.contactSearch)}" style="max-width:320px">
      <div class="chips"><button class="chip" data-topic="" aria-pressed="${!S.contactTopic}">All</button>${settings().topics.map(t =>
        `<button class="chip" data-topic="${esc(t.name)}" aria-pressed="${S.contactTopic === t.name}"><i style="background:${esc(t.color)}"></i>${esc(t.name)}</button>`).join("")}</div></div>
    ${list.length ? `<div class="tablewrap"><table class="t"><thead><tr><th data-sort="name">Name</th>${shown.map(f => `<th data-sort="${esc(f.key)}">${esc(f.label)}</th>`).join("")}<th>Topics</th></tr></thead>
    <tbody>${list.map(c => `<tr class="click" data-id="${c.id}"><td><b>${esc(c.name)}</b></td>${shown.map(f => `<td>${esc(c.fields[f.key] || "")}</td>`).join("")}<td>${tags(c.topics)}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="panel empty">${S.doc.contacts.length ? "No contacts match." : "No contacts yet. Add them one by one, import a CSV (a column called Name plus any of your field names), or pick people from your mail."}</div>`}`;
  const cq = $("#cq");
  cq.oninput = () => { S.contactSearch = cq.value; const pos = cq.selectionStart; render(); const n = $("#cq"); n.focus(); n.setSelectionRange(pos, pos); };
  $$(".chip[data-topic]", main).forEach(b => b.onclick = () => { S.contactTopic = b.dataset.topic; render(); });
  $$("th[data-sort]", main).forEach(th => th.onclick = () => { S.sort.contacts = th.dataset.sort; render(); });
  $$("tr[data-id]", main).forEach(tr => tr.onclick = () => contactDialog(byId("contacts", tr.dataset.id)));
  $("#addC").onclick = () => contactDialog({});
  $("#csv").onchange = async e => {
    const file = e.target.files[0]; if (!file) return;
    const text = await file.text();
    act(() => api("/api/contacts/import-csv", {method: "POST", body: text, raw: true}), r => `Added ${r.added}${r.skipped ? `, skipped ${r.skipped} already in the list` : ""}`);
  };
  if ($("#fromMail")) $("#fromMail").onclick = fromMailDialog;
  $("#claude").onclick = claudeDialog;
}
function fieldInput(f, v) {
  const val = esc(v || "");
  if (f.type === "select") return `<select name="f_${esc(f.key)}">${opts((f.options || []).map(o => [o, o]), v, "—")}${v && !(f.options || []).includes(v) ? `<option selected>${val}</option>` : ""}</select>`;
  if (f.type === "longtext") return `<textarea name="f_${esc(f.key)}">${val}</textarea>`;
  const type = {email: "email", url: "url", date: "date", number: "number", phone: "tel"}[f.type] || "text";
  return `<input type="${type}" name="f_${esc(f.key)}" value="${val}">`;
}
function contactDialog(c) {
  const isNew = !c.id;
  const linked = isNew ? [] : [...S.doc.activities.filter(a => a.contacts.includes(c.id)).map(a => "Activity: " + a.title),
    ...S.doc.tasks.filter(t => t.contacts.includes(c.id) && t.column !== "done").map(t => "Task: " + t.title)];
  const d = dialog(`<h2>${isNew ? "New contact" : esc(c.name)}</h2>
    <label class="f">Name</label><input name="name" value="${esc(c.name || "")}" required>
    <div class="grid2">${settings().contact_fields.map(f => `<div><label class="f">${esc(f.label)}</label>${fieldInput(f, (c.fields || {})[f.key])}</div>`).join("")}</div>
    ${settings().topics.length ? `<label class="f">Topics</label>${multiPick("topics", topicOpts(), c.topics)}` : ""}
    <label class="f">Notes</label><textarea name="notes">${esc(c.notes || "")}</textarea>
    ${linked.length ? `<label class="f">Linked</label><div class="small muted">${linked.map(esc).join("<br>")}</div>` : ""}
    <div class="actions">${isNew ? "" : `<button class="btn danger left" value="delete" formnovalidate>Delete</button>`}
      <button class="btn ghost" value="cancel" formnovalidate>Cancel</button><button class="btn primary" value="save">Save</button></div>`);
  const f = $("form", d);
  f.addEventListener("submit", e => {
    const v = e.submitter && e.submitter.value;
    if (v === "delete") { if (confirm(`Delete ${c.name}?`)) act(() => api("/api/items/contacts/delete", {method: "POST", body: {id: c.id}}), "Deleted"); else e.preventDefault(); return; }
    if (v !== "save") return;
    const fd = new FormData(f);
    const fields = {};
    settings().contact_fields.forEach(x => { const val = fd.get("f_" + x.key); if (val) fields[x.key] = val; });
    act(() => api("/api/items/contacts", {method: "POST", body: {item: {...c, name: fd.get("name"), fields, notes: fd.get("notes"), topics: picked(f, "topics")}}}), "Saved");
  });
}
async function fromMailDialog() {
  if (!S.mail.count) { toast("No mail read yet. Set up email under Setup, then press Read mail.", true); return; }
  const r = await api("/api/mail/people").catch(e => { toast(e.message, true); return null; });
  if (!r) return;
  const people = r.people.filter(p => !p.known);
  const d = dialog(`<h2>People in your mail</h2><p class="muted small">Most frequent first. Tick the ones to add to the contact list.</p>
    <div class="tablewrap" style="max-height:55vh"><table class="t"><thead><tr><th></th><th>Name</th><th>Email</th><th>Messages</th><th>Topics</th></tr></thead><tbody>
    ${people.map(p => `<tr><td><input type="checkbox" name="pick" value="${esc(p.email)}"></td><td>${esc(p.name)}</td><td class="mono">${esc(p.email)}</td><td>${p.count}</td><td>${tags(p.topics.slice(0, 3))}</td></tr>`).join("")
      || `<tr><td colspan="5" class="empty">Everyone in your mail is already a contact.</td></tr>`}</tbody></table></div>
    <div class="actions"><button class="btn ghost" value="cancel">Cancel</button><button class="btn primary" value="add">Add selected</button></div>`, {wide: true});
  $("form", d).addEventListener("submit", e => {
    if (!e.submitter || e.submitter.value !== "add") return;
    const emails = picked($("form", d), "pick");
    if (emails.length) act(() => api("/api/contacts/from-mail", {method: "POST", body: {emails}}), x => `Added ${x.added} contacts`);
  });
}
function claudeDialog() {
  const fields = settings().contact_fields;
  const contacts = S.doc.contacts.slice().sort((a, b) => a.name.localeCompare(b.name));
  if (!contacts.length) { toast("Add some contacts first.", true); return; }
  const gaps = c => fields.filter(f => !c.fields[f.key]).length;
  const d = dialog(`<h2>Fill in contacts with Claude</h2>
    <p class="muted small">Claude suggests values for empty fields from names, email domains and mail subjects. You review every suggestion before anything is saved.
    ${S.features.claude_api ? "" : "Copy the prompt into Claude, then paste the answer back here."}</p>
    <label class="f">Contacts <small>(up to 60 at a time)</small></label>
    ${multiPick("ids", contacts.map(c => [c.id, `${c.name}${gaps(c) ? ` (${gaps(c)} empty)` : ""}`]), contacts.filter(gaps).slice(0, 60).map(c => c.id))}
    <div class="row" style="margin-top:12px"><button class="btn" value="copy" type="button" id="cpy">Copy prompt</button>
      ${S.features.claude_api ? `<button class="btn primary" type="button" id="ask">Ask Claude now</button>` : ""}</div>
    <label class="f">Claude's answer</label><textarea id="reply" placeholder="Paste the JSON answer here" style="min-height:110px"></textarea>
    <div id="sugg"></div>
    <div class="actions"><button class="btn ghost" value="cancel">Close</button><button class="btn" type="button" id="read">Read answer</button>
      <button class="btn primary" value="apply" id="apply" disabled>Save ticked suggestions</button></div>`, {wide: true});
  const f = $("form", d);
  let suggestions = [];
  const ids = () => picked(f, "ids");
  const showSugg = list => {
    suggestions = list.filter(s => byId("contacts", s.id));
    $("#sugg", d).innerHTML = suggestions.length ? `<label class="f">Suggestions</label><div class="tablewrap" style="max-height:40vh"><table class="t"><thead><tr><th></th><th>Contact</th><th>Suggested</th><th>Why</th></tr></thead><tbody>
      ${suggestions.map((s, i) => { const c = byId("contacts", s.id);
        const changes = Object.entries(s.fields).filter(([k]) => fields.some(f => f.key === k)).map(([k, v]) => `${esc((fields.find(f => f.key === k) || {}).label)}: <b>${esc(v)}</b>${c.fields[k] && c.fields[k] !== v ? ` <span class="muted">(now ${esc(c.fields[k])})</span>` : ""}`);
        return `<tr><td><input type="checkbox" name="s" value="${i}" checked></td><td>${esc(c.name)}</td><td>${changes.join("<br>") || "—"}${s.topics.length ? "<br>" + tags(s.topics) : ""}</td><td class="small muted">${esc(s.note)}</td></tr>`; }).join("")}
      </tbody></table></div><label class="small muted" style="display:flex;gap:6px;align-items:center;margin-top:6px"><input type="checkbox" id="overwrite"> Also replace values that are already filled in</label>` : `<p class="muted">No usable suggestions in that answer.</p>`;
    $("#apply", d).disabled = !suggestions.length;
  };
  $("#cpy", d).onclick = async () => {
    try { const r = await api("/api/claude/prompt", {method: "POST", body: {ids: ids()}});
      await navigator.clipboard.writeText(r.prompt).then(() => toast("Prompt copied. Paste it into Claude."), () => { $("#reply", d).value = r.prompt; toast("Copy the prompt from the box below."); });
    } catch (e) { toast(e.message, true); }
  };
  if ($("#ask", d)) $("#ask", d).onclick = async () => {
    try { const r = await busy("Asking Claude…", () => api("/api/claude/ask", {method: "POST", body: {ids: ids()}})); showSugg(r.suggestions); }
    catch (e) { toast(e.message, true); }
  };
  $("#read", d).onclick = async () => {
    try { const r = await api("/api/claude/parse", {method: "POST", body: {reply: $("#reply", d).value}}); showSugg(r.suggestions); }
    catch (e) { toast(e.message, true); }
  };
  f.addEventListener("submit", e => {
    if (!e.submitter || e.submitter.value !== "apply") return;
    const over = $("#overwrite", d) && $("#overwrite", d).checked;
    const items = picked(f, "s").map(i => suggestions[+i]).map(s => {
      const c = byId("contacts", s.id);
      const flds = {...c.fields};
      for (const [k, v] of Object.entries(s.fields)) if (over || !flds[k]) flds[k] = v;
      const known = settings().topics.map(t => t.name);
      return {...c, fields: flds, topics: [...new Set([...c.topics, ...s.topics.filter(t => known.includes(t))])]};
    });
    if (items.length) act(() => api("/api/items/contacts/bulk", {method: "POST", body: {items, what: `Claude suggestions for ${items.length} contacts`}}), `Updated ${items.length} contacts`);
  });
}

// ------------------------------------------------------------------ NETWORK
async function viewNetwork(main) {
  main.innerHTML = `<div class="viewhead"><div><h1>Network</h1><p>People, topics, activities and folders, linked by who works on what and who writes to whom.</p></div>
    <div class="spacer"></div><button class="btn" id="netRe">Rebuild</button></div><div class="empty">Building the network…</div>`;
  try { S.network = await api("/api/network"); } catch (e) { main.lastChild.textContent = e.message; return; }
  const N = S.network;
  const sum = N.summary;
  main.innerHTML = `<div class="viewhead"><div><h1>Network</h1><p>People, topics, activities and folders, linked by who works on what and who writes to whom. Drag to move, scroll to zoom, click a node for details.</p></div>
    <div class="spacer"></div><button class="btn" id="netRe">Rebuild</button></div>
    <div class="kpis">${[["contact", "contacts"], ["person", "others in mail"], ["topic", "topics"], ["activity", "activities"]].map(([k, l]) =>
      `<div class="kpi"><b>${sum.counts[k] || 0}</b><span>${l}</span></div>`).join("")}<div class="kpi"><b>${sum.edges}</b><span>links</span></div><div class="kpi"><b>${sum.groups}</b><span>clusters</span></div></div>
    <div class="chips" style="margin-bottom:8px">${Object.keys(S.netKinds).map(k => `<button class="chip" data-kind="${k}" aria-pressed="${S.netKinds[k]}"><i style="background:${k === "topic" ? "#e879f9" : KIND_COLOR[k]}"></i>${{contact: "Contacts", person: "Others in mail", topic: "Topics", activity: "Activities", milestone: "Milestones", folder: "Folders"}[k]}</button>`).join("")}</div>
    <div class="netwrap"><canvas id="net"></canvas>
      <div class="stack"><div class="panel" id="netInfo"><h2>Details</h2><p class="hint">Click a node.</p></div>
        <div class="panel"><h2>Key connectors</h2><p class="hint">People who link otherwise separate parts of the project.</p>
          ${sum.connectors.map(c => `<div class="row small" style="justify-content:space-between"><a href="#" data-node="${esc(c.id)}">${esc(c.label)}</a><span class="muted">${c.degree} links</span></div>`).join("") || `<p class="muted small">Not enough links yet.</p>`}</div>
        ${sum.isolated_contacts.length ? `<div class="panel"><h2>Not connected</h2><p class="hint">Contacts with no activity, topic or mail link.</p><div class="small">${sum.isolated_contacts.map(esc).join(", ")}</div></div>` : ""}
        <div class="panel"><h2>Topics</h2>${sum.topics.map(t => `<div class="row small" style="justify-content:space-between"><span style="color:${esc(topicColor(t.label))}">${esc(t.label)}</span><span class="muted">${t.degree} links</span></div>`).join("") || `<p class="muted small">No topics yet.</p>`}</div>
      </div></div>`;
  $("#netRe").onclick = () => render();
  $$(".chip[data-kind]", main).forEach(b => b.onclick = () => { S.netKinds[b.dataset.kind] = !S.netKinds[b.dataset.kind]; drawNet(); $$(".chip[data-kind]").forEach(x => x.setAttribute("aria-pressed", S.netKinds[x.dataset.kind])); });
  $$("[data-node]", main).forEach(a => a.onclick = e => { e.preventDefault(); selectNode(a.dataset.node); });
  drawNet();
}
let NET = null;
function drawNet() {
  const canvas = $("#net");
  if (!canvas) return;
  if (NET && NET.raf) cancelAnimationFrame(NET.raf);
  const all = S.network.nodes.filter(n => S.netKinds[n.kind]);
  const ids = new Set(all.map(n => n.id));
  const edges = S.network.edges.filter(e => ids.has(e.a) && ids.has(e.b));
  const W = canvas.clientWidth, H = canvas.clientHeight, dpr = devicePixelRatio || 1;
  canvas.width = W * dpr; canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  const prev = NET ? Object.fromEntries(NET.nodes.map(n => [n.id, n])) : {};
  const nodes = all.map((n, i) => {
    const p = prev[n.id];
    const a = i * 2.399963;
    return {...n, x: p ? p.x : Math.cos(a) * 30 * Math.sqrt(i + 1), y: p ? p.y : Math.sin(a) * 30 * Math.sqrt(i + 1), vx: 0, vy: 0,
            r: 5 + Math.min(16, Math.sqrt(n.degree || 0) * 2.2) + (n.kind === "topic" ? 3 : 0)};
  });
  const idx = Object.fromEntries(nodes.map((n, i) => [n.id, i]));
  const E = edges.map(e => ({s: idx[e.a], t: idx[e.b], w: e.w}));
  NET = {nodes, E, view: NET && NET.view || {x: W / 2, y: H / 2, k: 1}, sel: NET && NET.sel, alpha: 1, raf: 0, ctx, W, H, dpr, drag: null};
  const color = n => n.kind === "topic" ? (n.color || "#e879f9") : KIND_COLOR[n.kind];
  const step = () => {
    const a = NET.alpha;
    for (let i = 0; i < nodes.length; i++) {
      const p = nodes[i];
      for (let j = i + 1; j < nodes.length; j++) {
        const q = nodes[j]; let dx = p.x - q.x, dy = p.y - q.y; let d2 = dx * dx + dy * dy || .01;
        if (d2 > 160000) continue;
        const f = 900 / d2 * a; dx *= f; dy *= f; p.vx += dx; p.vy += dy; q.vx -= dx; q.vy -= dy;
      }
      p.vx -= p.x * .004 * a; p.vy -= p.y * .004 * a;
    }
    for (const e of E) {
      const p = nodes[e.s], q = nodes[e.t]; const dx = q.x - p.x, dy = q.y - p.y; const d = Math.sqrt(dx * dx + dy * dy) || 1;
      const f = (d - 70) * .02 * Math.min(2, .5 + e.w / 4) * a; p.vx += dx / d * f; p.vy += dy / d * f; q.vx -= dx / d * f; q.vy -= dy / d * f;
    }
    for (const p of nodes) { if (NET.drag && NET.drag.n === p) continue; p.vx *= .6; p.vy *= .6; p.x += Math.max(-20, Math.min(20, p.vx)); p.y += Math.max(-20, Math.min(20, p.vy)); }
    NET.alpha = Math.max(0.02, a * .985);
  };
  const draw = () => {
    const {view: v} = NET;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
    ctx.translate(v.x, v.y); ctx.scale(v.k, v.k);
    const sel = NET.sel, nb = new Set();
    if (sel) E.forEach(e => { if (nodes[e.s].id === sel) nb.add(nodes[e.t].id); if (nodes[e.t].id === sel) nb.add(nodes[e.s].id); });
    for (const e of E) {
      const p = nodes[e.s], q = nodes[e.t]; const hot = sel && (p.id === sel || q.id === sel);
      ctx.strokeStyle = hot ? "rgba(79,209,255,.8)" : `rgba(120,180,255,${sel ? .05 : .16})`;
      ctx.lineWidth = Math.min(4, .6 + e.w / 3) / Math.sqrt(v.k);
      ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); ctx.stroke();
    }
    for (const n of nodes) {
      const dim = sel && n.id !== sel && !nb.has(n.id);
      ctx.globalAlpha = dim ? .2 : 1;
      ctx.fillStyle = color(n); ctx.shadowColor = color(n); ctx.shadowBlur = n.id === sel ? 20 : 8;
      ctx.beginPath();
      if (n.kind === "milestone") { ctx.moveTo(n.x, n.y - n.r); ctx.lineTo(n.x + n.r, n.y); ctx.lineTo(n.x, n.y + n.r); ctx.lineTo(n.x - n.r, n.y); }
      else if (n.kind === "folder" || n.kind === "activity") ctx.rect(n.x - n.r * .8, n.y - n.r * .8, n.r * 1.6, n.r * 1.6);
      else ctx.arc(n.x, n.y, n.r, 0, 7);
      ctx.fill(); ctx.shadowBlur = 0;
      if (n.r > 9 || n.id === sel || nb.has(n.id) || v.k > 1.6) {
        ctx.fillStyle = "#dbe7f7"; ctx.font = `${n.kind === "topic" ? 600 : 400} ${12 / Math.sqrt(v.k)}px Segoe UI, system-ui, sans-serif`;
        ctx.fillText(n.label.length > 28 ? n.label.slice(0, 27) + "…" : n.label, n.x + n.r + 3, n.y + 4);
      }
    }
    ctx.globalAlpha = 1;
  };
  const loop = () => { if (!document.body.contains(canvas)) return; if (NET.alpha > .021 || NET.drag) step(); draw(); NET.raf = requestAnimationFrame(loop); };
  const toWorld = (cx, cy) => { const r = canvas.getBoundingClientRect(), v = NET.view; return [(cx - r.left - v.x) / v.k, (cy - r.top - v.y) / v.k]; };
  const hit = (cx, cy) => { const [x, y] = toWorld(cx, cy); return nodes.find(n => (n.x - x) ** 2 + (n.y - y) ** 2 < (n.r + 4) ** 2); };
  canvas.onpointerdown = e => {
    canvas.setPointerCapture(e.pointerId);
    const n = hit(e.clientX, e.clientY);
    NET.drag = {n, sx: e.clientX, sy: e.clientY, vx: NET.view.x, vy: NET.view.y, moved: false};
  };
  canvas.onpointermove = e => {
    const dr = NET.drag; if (!dr) return;
    if (Math.abs(e.clientX - dr.sx) + Math.abs(e.clientY - dr.sy) > 4) dr.moved = true;
    if (dr.n) { const [x, y] = toWorld(e.clientX, e.clientY); dr.n.x = x; dr.n.y = y; NET.alpha = Math.max(NET.alpha, .3); }
    else { NET.view.x = dr.vx + e.clientX - dr.sx; NET.view.y = dr.vy + e.clientY - dr.sy; }
  };
  canvas.onpointerup = () => { const dr = NET.drag; NET.drag = null; if (dr && !dr.moved) selectNode(dr.n ? dr.n.id : null); };
  canvas.onwheel = e => {
    e.preventDefault();
    const r = canvas.getBoundingClientRect(), v = NET.view, k = Math.max(.2, Math.min(5, v.k * (e.deltaY < 0 ? 1.12 : 1 / 1.12)));
    const mx = e.clientX - r.left, my = e.clientY - r.top;
    v.x = mx - (mx - v.x) * k / v.k; v.y = my - (my - v.y) * k / v.k; v.k = k;
  };
  if (!Object.keys(prev).length) for (let i = 0; i < 200; i++) step();
  loop();
}
function selectNode(id) {
  if (!NET) return;
  NET.sel = id;
  const box = $("#netInfo");
  if (!box) return;
  const n = S.network.nodes.find(x => x.id === id);
  if (!n) { box.innerHTML = `<h2>Details</h2><p class="hint">Click a node.</p>`; return; }
  const links = S.network.edges.filter(e => e.a === id || e.b === id).map(e => {
    const o = S.network.nodes.find(x => x.id === (e.a === id ? e.b : e.a)); return {o, e};
  }).filter(x => x.o).sort((a, b) => b.e.w - a.e.w);
  const kindName = {contact: "Contact", person: "In mail, not a contact", topic: "Topic", activity: "Activity", milestone: "Milestone", folder: "Folder"}[n.kind];
  box.innerHTML = `<h2>${esc(n.label)}</h2><p class="hint">${kindName}${n.org ? " · " + esc(n.org) : ""}${n.email ? " · " + esc(n.email) : ""}${n.files ? ` · ${n.files} tagged files` : ""}</p>
    <div class="small muted">${n.degree} links · bridging score ${(n.betweenness * 100).toFixed(1)}</div>
    <div style="margin-top:8px;max-height:280px;overflow:auto">${links.slice(0, 40).map(({o, e}) => `<div class="row small" style="justify-content:space-between"><a href="#" data-node="${esc(o.id)}">${esc(o.label)}</a><span class="muted">${esc(e.why.join(", "))}</span></div>`).join("")}</div>
    <div class="row" style="margin-top:10px">${n.kind === "contact" ? `<button class="btn small" id="openN">Open contact</button>` : ""}
      ${n.kind === "person" ? `<button class="btn small" id="addN">Add as contact</button>` : ""}
      ${n.kind === "activity" ? `<button class="btn small" id="openN">Open activity</button>` : ""}</div>`;
  $$("[data-node]", box).forEach(a => a.onclick = e => { e.preventDefault(); selectNode(a.dataset.node); });
  const raw = id.slice(2);
  if ($("#openN", box)) $("#openN", box).onclick = () => n.kind === "contact" ? contactDialog(byId("contacts", raw)) : activityDialog(byId("activities", raw));
  if ($("#addN", box)) $("#addN", box).onclick = () => act(() => api("/api/contacts/from-mail", {method: "POST", body: {emails: [n.email]}}), "Added to contacts");
}

// ------------------------------------------------------------------ FILES
async function viewFiles(main) {
  const fmap = S.filemap, wd = settings().workdir;
  const status = S.features.workdir;
  main.innerHTML = `<div class="viewhead"><div><h1>Files</h1><p>A map of the working folder, tagged with your topics and the people files mention.</p></div>
    <div class="spacer"></div><button class="btn primary" id="scan">${fmap.scanned_at ? "Rescan" : "Scan folder"}</button></div>
    <div class="row small muted" style="margin-bottom:10px">
      <span class="statusline"><span class="dot ${status === "primary" ? "ok" : status === "mirror" ? "warn" : "bad"}"></span>
      ${!wd.primary && !wd.mirror ? "No working folder set (Setup)." : status === "primary" ? "Working folder reachable" : status === "mirror" ? "Working folder not reachable, using the mirror" : esc(status || "")}</span>
      ${fmap.scanned_at ? `· last scan ${esc(fmap.scanned_at)} of ${esc(fmap.root || "")} · ${fmap.count} files${fmap.truncated ? " (stopped early: very large folder)" : ""}` : ""}</div>
    <div id="arrBody"></div><div id="fileBody"><div class="empty">Loading…</div></div>`;
  $("#scan").onclick = () => busy("Scanning the folder…", () => act(() => api("/api/scan", {method: "POST", body: {}}), r => `Scanned ${r.filemap.count} files`)).then(() => { S.files = null; });
  if (!fmap.scanned_at) { $("#fileBody").innerHTML = `<div class="panel empty">No scan yet. Set the working folder under Setup, then press Scan folder. Files on a hosted server can only be scanned if the folder exists on that server.</div>`; return; }
  if (!S.files || S.files.scanned_at !== fmap.scanned_at) S.files = await api("/api/files");
  drawFiles();
  drawArrivals();
}
function drawFiles() {
  const body = $("#fileBody"); if (!body) return;
  const q = S.fileSearch.toLowerCase();
  const files = S.files.files.filter(f => (!S.fileTopic || (S.fileTopic === "_none" ? !f.topics.length : f.topics.includes(S.fileTopic))) && (!q || f.path.toLowerCase().includes(q)));
  const counts = {}; S.files.files.forEach(f => f.topics.forEach(t => counts[t] = (counts[t] || 0) + 1));
  const untagged = S.files.files.filter(f => !f.topics.length).length;
  const groups = {}; files.slice(0, 3000).forEach(f => (groups[f.folder || "(top level)"] = groups[f.folder || "(top level)"] || []).push(f));
  const cname = id => (byId("contacts", id) || {}).name;
  body.innerHTML = `<div class="row" style="margin-bottom:10px"><input type="search" id="fq" placeholder="Search file names" value="${esc(S.fileSearch)}" style="max-width:320px">
    <div class="chips"><button class="chip" data-ft="" aria-pressed="${!S.fileTopic}">All ${S.files.files.length}</button>
    ${settings().topics.map(t => `<button class="chip" data-ft="${esc(t.name)}" aria-pressed="${S.fileTopic === t.name}"><i style="background:${esc(t.color)}"></i>${esc(t.name)} ${counts[t.name] || 0}</button>`).join("")}
    <button class="chip" data-ft="_none" aria-pressed="${S.fileTopic === "_none"}">No topic ${untagged}</button></div></div>
    <div class="panel">${Object.keys(groups).sort().map(g => `<div class="folder">${esc(g)}</div>${groups[g].map(f => `<div class="file"><span class="ext">${esc(f.ext)}</span>
      <span class="nm" title="${esc(f.path)}">${esc(f.name)}</span><span>${tags(f.topics)}</span>
      <span class="small muted">${(f.contacts || []).map(cname).filter(Boolean).map(esc).join(", ")}</span>
      <span class="small muted" style="white-space:nowrap">${esc(f.modified.slice(0, 10))}</span></div>`).join("")}`).join("") || `<div class="empty">No files match.</div>`}
    ${files.length > 3000 ? `<p class="muted small">Showing the first 3000 of ${files.length}. Narrow the search to see more.</p>` : ""}</div>`;
  const fq = $("#fq");
  fq.oninput = () => { S.fileSearch = fq.value; const pos = fq.selectionStart; drawFiles(); const n = $("#fq"); n.focus(); n.setSelectionRange(pos, pos); };
  $$(".chip[data-ft]", body).forEach(b => b.onclick = () => { S.fileTopic = b.dataset.ft; drawFiles(); });
}

// ------------------------------------------------------------------ MILESTONES
function viewMilestones(main) {
  const list = S.doc.milestones.slice().sort((a, b) => (a.due || "9999").localeCompare(b.due || "9999"));
  const acts = id => S.doc.activities.filter(a => a.milestone === id);
  main.innerHTML = `<div class="viewhead"><div><h1>Milestones</h1><p>Optional checkpoints. Link activities to them to track progress.</p></div>
    <div class="spacer"></div><button class="btn primary" id="addM">+ Milestone</button></div>
    ${list.length ? `<div class="tablewrap"><table class="t"><thead><tr><th>Milestone</th><th>Due</th><th>Status</th><th>Owner</th><th>Activities</th><th>Topics</th></tr></thead><tbody>
    ${list.map(m => { const a = acts(m.id), done = a.filter(x => x.status === "done").length;
      const late = m.due && m.due < S.today && m.status !== "done";
      return `<tr class="click" data-id="${m.id}"><td><b>${esc(m.title)}</b></td><td${late ? ` style="color:var(--red)"` : ""}>${esc(m.due)}</td>
      <td><span class="status s-${m.status.replace(/ /g, "-")}">${esc(m.status)}</span></td><td>${esc(m.owner)}</td><td>${a.length ? `${done}/${a.length} done` : "—"}</td><td>${tags(m.topics)}</td></tr>`; }).join("")}
    </tbody></table></div>` : `<div class="panel empty">No milestones yet.</div>`}`;
  $("#addM").onclick = () => milestoneDialog({});
  $$("tr[data-id]", main).forEach(tr => tr.onclick = () => milestoneDialog(byId("milestones", tr.dataset.id)));
}
function milestoneDialog(m) {
  const isNew = !m.id;
  const d = dialog(`<h2>${isNew ? "New milestone" : "Edit milestone"}</h2>
    <label class="f">Title</label><input name="title" value="${esc(m.title || "")}" required>
    <div class="grid3"><div><label class="f">Due</label><input type="date" name="due" value="${esc(m.due || "")}"></div>
      <div><label class="f">Status</label><select name="status">${opts(MS_STATUS.map(s => [s, s]), m.status || "not started")}</select></div>
      <div><label class="f">Owner</label><input name="owner" value="${esc(m.owner || "")}"></div></div>
    ${settings().topics.length ? `<label class="f">Topics</label>${multiPick("topics", topicOpts(), m.topics)}` : ""}
    <label class="f">Notes</label><textarea name="notes">${esc(m.notes || "")}</textarea>
    <div class="actions">${isNew ? "" : `<button class="btn danger left" value="delete" formnovalidate>Delete</button>`}
      <button class="btn ghost" value="cancel" formnovalidate>Cancel</button><button class="btn primary" value="save">Save</button></div>`);
  const f = $("form", d);
  f.addEventListener("submit", e => {
    const v = e.submitter && e.submitter.value;
    if (v === "delete") { if (confirm("Delete this milestone?")) act(() => api("/api/items/milestones/delete", {method: "POST", body: {id: m.id}}), "Deleted"); else e.preventDefault(); return; }
    if (v !== "save") return;
    const fd = new FormData(f);
    act(() => api("/api/items/milestones", {method: "POST", body: {item: {...m, title: fd.get("title"), due: fd.get("due"), status: fd.get("status"),
      owner: fd.get("owner"), notes: fd.get("notes"), topics: picked(f, "topics")}}}), "Saved");
  });
}

// ------------------------------------------------------------------ ACTIVITIES
function viewActivities(main) {
  main.innerHTML = `<div class="viewhead"><div><h1>Activities</h1><p>The project's work packages, with dates, people and dependencies.</p></div>
    <div class="spacer"></div><div class="chips"><button class="chip" data-am="timeline" aria-pressed="${S.actMode === "timeline"}">Timeline</button>
    <button class="chip" data-am="table" aria-pressed="${S.actMode === "table"}">Table</button></div>
    <button class="btn primary" id="addA">+ Activity</button></div><div id="actBody"></div>`;
  $$(".chip[data-am]", main).forEach(b => b.onclick = () => { S.actMode = b.dataset.am; render(); });
  $("#addA").onclick = () => activityDialog({});
  const body = $("#actBody");
  const list = S.doc.activities.slice().sort((a, b) => (a.start || "9999").localeCompare(b.start || "9999") || a.title.localeCompare(b.title));
  if (!list.length) { body.innerHTML = `<div class="panel empty">No activities yet.</div>`; return; }
  const ms = id => (byId("milestones", id) || {}).title || "";
  const cn = ids => ids.map(i => (byId("contacts", i) || {}).name).filter(Boolean).join(", ");
  if (S.actMode === "table") {
    body.innerHTML = `<div class="tablewrap"><table class="t"><thead><tr><th>Activity</th><th>Start</th><th>End</th><th>Status</th><th>Owner</th><th>Milestone</th><th>People</th><th>Topics</th></tr></thead><tbody>
    ${list.map(a => `<tr class="click" data-id="${a.id}"><td><b>${esc(a.title)}</b></td><td>${esc(a.start)}</td><td>${esc(a.end)}</td><td><span class="status s-${a.status.replace(/ /g, "-")}">${esc(a.status)}</span></td>
      <td>${esc(a.owner)}</td><td>${esc(ms(a.milestone))}</td><td class="small">${esc(cn(a.contacts))}</td><td>${tags(a.topics)}</td></tr>`).join("")}</tbody></table></div>`;
    $$("tr[data-id]", body).forEach(tr => tr.onclick = () => activityDialog(byId("activities", tr.dataset.id)));
    return;
  }
  // timeline
  const dates = [...list.flatMap(a => [a.start, a.end]), ...S.doc.milestones.map(m => m.due), S.today].filter(Boolean).sort();
  const d0 = new Date(dates[0] + "T00:00:00"); d0.setDate(1);
  const d1 = new Date(dates[dates.length - 1] + "T00:00:00"); d1.setMonth(d1.getMonth() + 1, 1);
  const days = Math.max(31, (d1 - d0) / 864e5), PX = Math.max(3, Math.min(14, 1100 / days)), LW = 260;
  const x = s => LW + ((new Date(s + "T00:00:00") - d0) / 864e5) * PX;
  let months = "";
  for (let m = new Date(d0); m < d1; m.setMonth(m.getMonth() + 1)) months += `<div class="g-month" style="left:${x(isoDay(m))}px">${m.toLocaleDateString(undefined, {month: "short", year: "2-digit"})}</div>`;
  const rowY = {};
  const rows = list.map((a, i) => {
    rowY[a.id] = 28 + i * 30 + 15;
    const s = a.start || a.end, e = a.end || a.start;
    const bar = s ? `<div class="g-bar${a.status === "done" ? " done" : ""}" data-id="${a.id}" style="left:${x(s)}px;width:${Math.max(PX, x(e) - x(s) + PX)}px" title="${esc(a.title)}">${esc(cn(a.contacts) || a.owner)}</div>` : "";
    return `<div class="g-row"><div style="position:absolute;left:8px;top:6px;width:${LW - 16}px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:13px;cursor:pointer" data-id="${a.id}">${esc(a.title)}</div>${bar}</div>`;
  }).join("");
  const msMarks = S.doc.milestones.filter(m => m.due).map(m => `<div class="g-ms" style="left:${x(m.due) - 7}px;top:7px" title="${esc(m.title)} (${m.due})"></div>`).join("");
  const W = x(isoDay(d1)) + 40, H = 28 + list.length * 30;
  const arrows = S.doc.links.filter(l => rowY[l.from] && rowY[l.to]).map(l => {
    const a = byId("activities", l.from), b = byId("activities", l.to);
    const x1 = x(a.end || a.start || S.today) + PX, y1 = rowY[l.from], x2 = x(b.start || b.end || S.today), y2 = rowY[l.to];
    return `<path d="M${x1} ${y1} C ${x1 + 30} ${y1}, ${x2 - 30} ${y2}, ${x2} ${y2}" fill="none" stroke="${l.kind === "depends" ? "#ffb547" : "#4fd1ff"}" stroke-width="1.4" opacity=".7" marker-end="url(#ah)"/>`;
  }).join("");
  body.innerHTML = `<div class="gantt" style="height:${Math.min(H + 20, 700)}px"><div style="position:relative;width:${W}px;height:${H}px">
    <div class="g-head">${months}<div style="position:absolute;top:0;left:0;height:28px;line-height:28px;padding-left:8px;width:${LW}px" class="small muted">Activity</div>${msMarks}</div>
    <div class="g-today" style="left:${x(S.today)}px"></div>${rows}
    <svg width="${W}" height="${H}"><defs><marker id="ah" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#ffb547"/></marker></defs>${arrows}</svg></div></div>
    <p class="small muted">Amber diamonds are milestones; arrows are dependencies. Click an activity to edit it.</p>`;
  $$("[data-id]", body).forEach(el => el.onclick = () => activityDialog(byId("activities", el.dataset.id)));
}
function activityDialog(a) {
  const isNew = !a.id;
  const others = S.doc.activities.filter(x => x.id !== a.id).map(x => [x.id, x.title]);
  const dependsOn = S.doc.links.filter(l => l.to === a.id && l.kind === "depends").map(l => l.from);
  const d = dialog(`<h2>${isNew ? "New activity" : "Edit activity"}</h2>
    <label class="f">Title</label><input name="title" value="${esc(a.title || "")}" required>
    <div class="grid3"><div><label class="f">Start</label><input type="date" name="start" value="${esc(a.start || "")}"></div>
      <div><label class="f">End</label><input type="date" name="end" value="${esc(a.end || "")}"></div>
      <div><label class="f">Status</label><select name="status">${opts(ACT_STATUS.map(s => [s, s]), a.status || "planned")}</select></div></div>
    <div class="grid2"><div><label class="f">Owner</label><input name="owner" value="${esc(a.owner || "")}"></div>
      ${mod("milestones") ? `<div><label class="f">Milestone</label><select name="milestone">${opts(S.doc.milestones.map(m => [m.id, m.title]), a.milestone, "—")}</select></div>` : ""}</div>
    ${mod("contacts") ? `<label class="f">People</label>${multiPick("contacts", contactOpts(), a.contacts)}` : ""}
    ${settings().topics.length ? `<label class="f">Topics</label>${multiPick("topics", topicOpts(), a.topics)}` : ""}
    ${others.length ? `<label class="f">Depends on <small>(must finish first)</small></label>${multiPick("deps", others, dependsOn)}` : ""}
    <label class="f">Thread keywords <small>(words in mail subjects and file names that belong to this activity, separated by commas)</small></label>
    <input name="keywords" value="${esc((a.keywords || []).join(", "))}" placeholder="e.g. survey, questionnaire, sampling">
    <label class="f">Notes</label><textarea name="notes">${esc(a.notes || "")}</textarea>
    <div class="actions">${isNew ? "" : `<button class="btn danger left" value="delete" formnovalidate>Delete</button><button class="btn" type="button" id="openThread">Thread</button>`}
      <button class="btn ghost" value="cancel" formnovalidate>Cancel</button><button class="btn primary" value="save">Save</button></div>`, {wide: true});
  if (!isNew) $("#openThread", d).onclick = () => { d.close(); threadDialog(a); };
  const f = $("form", d);
  f.addEventListener("submit", e => {
    const v = e.submitter && e.submitter.value;
    if (v === "delete") { if (confirm("Delete this activity and its dependency links?")) act(() => api("/api/items/activities/delete", {method: "POST", body: {id: a.id}}), "Deleted"); else e.preventDefault(); return; }
    if (v !== "save") return;
    const fd = new FormData(f);
    const deps = picked(f, "deps");
    act(async () => {
      const r = await api("/api/items/activities", {method: "POST", body: {item: {...a, title: fd.get("title"), start: fd.get("start"), end: fd.get("end"),
        status: fd.get("status"), owner: fd.get("owner"), milestone: fd.get("milestone") || "", notes: fd.get("notes"),
        contacts: picked(f, "contacts"), topics: picked(f, "topics"), keywords: fd.get("keywords")}}});
      const id = r.item.id;
      const cur = S.doc.links.filter(l => l.to === id && l.kind === "depends");
      for (const l of cur) if (!deps.includes(l.from)) await api("/api/items/links/delete", {method: "POST", body: {id: l.id}});
      for (const from of deps) if (!cur.some(l => l.from === from)) await api("/api/items/links", {method: "POST", body: {item: {from, to: id, kind: "depends"}}});
    }, "Saved");
  });
}

async function threadDialog(a) {
  let t;
  try { t = await api("/api/thread/" + encodeURIComponent(a.id)); } catch (e) { toast(e.message, true); return; }
  const icon = {mail: "✉", file: "▤", task: "✓"};
  const d = dialog(`<h2>${esc(a.title)}: thread</h2>
    <p class="muted small">Everything that belongs to this activity: mail conversations and files matching its keywords${t.keywords.length ? ` (${t.keywords.map(esc).join(", ")})` : ""} or its people and topics, and its tasks.
    ${!S.mail.count ? "Read mail under Setup to see conversations. " : ""}${!S.filemap.count ? "Scan the working folder to see files." : ""}</p>
    <div class="kpis"><div class="kpi"><b>${t.conversations.length}</b><span>conversations</span></div><div class="kpi"><b>${t.files.length}</b><span>files</span></div><div class="kpi"><b>${t.tasks.length}</b><span>tasks</span></div></div>
    ${t.timeline.length ? `<div class="tablewrap" style="max-height:52vh"><table class="t"><thead><tr><th></th><th>When</th><th>What</th><th></th></tr></thead><tbody>
      ${t.timeline.map(e => `<tr><td>${icon[e.type]}</td><td class="small" style="white-space:nowrap">${esc((e.date || "").slice(0, 10))}</td><td>${esc(e.title)}</td><td class="small muted">${esc(e.detail)}</td></tr>`).join("")}</tbody></table></div>`
      : `<div class="empty">Nothing linked yet. Add thread keywords to the activity, or link people and topics.</div>`}
    <div class="actions"><button class="btn" type="button" id="addTaskT">+ Task for this activity</button><button class="btn" type="button" id="editA">Edit activity</button><button class="btn primary" value="ok">Close</button></div>`, {wide: true});
  $("#addTaskT", d).onclick = () => { d.close(); taskDialog({column: "today", activity: a.id, topics: a.topics, contacts: a.contacts}); };
  $("#editA", d).onclick = () => { d.close(); activityDialog(byId("activities", a.id)); };
}

// ------------------------------------------------------------------ SETUP
function viewSetup(main) {
  const s = settings(), F = S.features;
  const first = !s.setup_done;
  main.innerHTML = `<div class="viewhead"><div><h1>${first ? "Welcome" : "Setup"}</h1>
    <p>${first ? "Set up your project in a few steps. Everything can be changed later, and sections you don't need can be switched off." : "Project settings. Changes apply for everyone using this board."}</p></div></div>
    <div class="stack">
    <section class="panel"><h2>1 · Project</h2>
      <div class="grid3"><div><label class="f">Project name</label><input id="pName" value="${esc(s.project_name)}"></div>
      <div><label class="f">Your name</label><input id="pOwner" value="${esc(s.owner)}"></div>
      <div><label class="f">Your email <small>(left out of the network)</small></label><input type="email" id="pOwnerEmail" value="${esc(s.owner_email || "")}"></div></div>
      <label class="f">Sections</label><div class="toggles">${[["tasks", "To-do board & calendar"], ["contacts", "Contacts (CRM)"], ["network", "Network"], ["files", "File map"], ["email", "Email"], ["milestones", "Milestones"], ["activities", "Activities"]]
        .map(([k, l]) => `<label><input type="checkbox" data-mod="${k}"${s.modules[k] ? " checked" : ""}> ${l}</label>`).join("")}</div>
      <div class="row" style="margin-top:14px"><button class="btn primary" id="saveProject">Save</button></div></section>

    <section class="panel"><h2>2 · Working folder</h2>
      <p class="hint">The folder where the project's files live. If it's on a network drive, add a mirror (a synced local copy) to use whenever the drive can't be reached. Paths are on the computer that runs Stellar PM${F.local ? " (this computer)" : " (the server)"}.</p>
      <div class="grid2"><div><label class="f">Working folder</label><input id="wdP" placeholder="${F.windows ? "e.g. O:\\\\Projects\\\\MyProject" : "e.g. /home/me/Projects/MyProject"}" value="${esc(s.workdir.primary)}"></div>
      <div><label class="f">Mirror <small>(optional)</small></label><input id="wdM" placeholder="${F.windows ? "e.g. C:\\\\Users\\\\me\\\\Project mirror" : "e.g. /home/me/project-mirror"}" value="${esc(s.workdir.mirror)}"></div></div>
      <label class="f">Skip folders named</label><input id="wdIgnore" value="${esc((s.ignore_dirs || []).join(", "))}">
      <div class="row" style="margin-top:14px"><button class="btn primary" id="saveWd">Save</button><button class="btn" id="scanWd">Save and scan</button>
      <span class="statusline"><span class="dot ${F.workdir === "primary" ? "ok" : F.workdir === "mirror" ? "warn" : "bad"}"></span>${F.workdir === "primary" ? "Working folder reachable" : F.workdir === "mirror" ? "Using the mirror" : F.workdir ? esc(F.workdir) : "Not set"}</span></div></section>

    <section class="panel"><h2>3 · Topics &amp; keywords</h2>
      <p class="hint">Topics tag files, mail and people. A file or message gets a topic when its name, text or subject contains the topic name or one of its keywords.</p>
      <div id="topics">${s.topics.map(topicRow).join("")}</div>
      <div class="row" style="margin-top:8px"><button class="btn small" id="addTopic">+ Topic</button><div class="spacer"></div><button class="btn primary" id="saveTopics">Save topics</button></div></section>

    <section class="panel"><h2>4 · Contact fields</h2>
      <p class="hint">Choose what you track about each person. Fill fields by hand, import a CSV, or let Claude suggest values for you to review.</p>
      <div id="cfields">${s.contact_fields.map(fieldRow).join("")}</div>
      <div class="row" style="margin-top:8px"><button class="btn small" id="addField">+ Field</button><div class="spacer"></div><button class="btn primary" id="saveFields">Save fields</button></div></section>

    <section class="panel"><h2>5 · Email</h2>
      <p class="hint">Stellar PM reads only who wrote to whom, when and the subject line, to build the network and suggest contacts. Message bodies are not stored.</p>
      <div class="grid3"><div><label class="f">Mail source</label><select id="emMode">${opts([["off", "Off"], ["imap", "IMAP mailbox"], ["outlook", "Outlook desktop app (Windows)"], ["eml", "Folder of .eml / .mbox files"]], s.email.mode)}</select></div>
        <div><label class="f">Look back (days)</label><input type="number" id="emDays" min="1" max="3650" value="${s.email.days}"></div></div>
      <div id="emImap" class="grid3" ${s.email.mode === "imap" ? "" : "hidden"}><div><label class="f">IMAP server</label><input id="emHost" placeholder="e.g. imap.gmail.com" value="${esc(s.email.host)}"></div>
        <div><label class="f">Port</label><input type="number" id="emPort" value="${s.email.port}"></div><div><label class="f">User name</label><input id="emUser" value="${esc(s.email.username)}"></div>
        <div style="grid-column:1/-1" class="small ${F.imap_password_set ? "muted" : ""}" ${F.imap_password_set ? "" : 'style="color:var(--amber)"'}>${F.imap_password_set ? "Mail password is set on the server." : "Set the STELLAR_IMAP_PASSWORD environment variable on the server (use an app password). Passwords are never stored in the project."}</div></div>
      <div id="emEml" ${s.email.mode === "eml" ? "" : "hidden"}><label class="f">Folder with .eml files or .mbox archives <small>(e.g. Google Takeout)</small></label><input id="emDir" value="${esc(s.email.eml_dir)}"></div>
      <div id="emOutlook" class="small muted" ${s.email.mode === "outlook" ? "" : "hidden"} style="margin-top:8px">Reads the Inbox, Sent Items and Calendar of the Outlook app on this PC. Needs <span class="mono">pip install pywin32</span>, and Outlook must be installed. Only works when Stellar PM runs on your own Windows computer.</div>
      <div class="row" style="margin-top:14px"><button class="btn primary" id="saveMail">Save</button><button class="btn" id="readMail">Save and read mail</button>
        <span class="small muted">${S.mail.fetched_at ? `Last read ${esc(S.mail.fetched_at)} · ${S.mail.count} messages` : "Not read yet"}</span></div></section>

    <section class="panel"><h2>6 · Meetings &amp; reminders</h2>
      <p class="hint">A reminder window pops up before each meeting, including invitations you haven't answered yet. Meetings come from cards marked Meeting, invitations in your mail, and an optional calendar link (Outlook: Settings → Calendar → Shared calendars → Publish a calendar → ICS link; Google: Settings → Integrate calendar → secret address in iCal format).
      Keep the board open in a browser tab for reminders to appear.</p>
      <div class="grid2"><div><label class="f">Calendar link (ICS) <small>(private, treat like a password)</small></label><input type="url" id="calUrl" value="${esc(s.calendar.ics_url)}" placeholder="https://…/calendar.ics"></div>
        <div><label class="f">Remind me this many minutes before</label><input type="number" id="remMin" min="0" max="120" value="${s.reminder_minutes}"></div></div>
      <div class="row" style="margin-top:14px"><button class="btn primary" id="saveCal">Save</button><button class="btn" id="notif">Allow desktop notifications</button>
        <button class="btn" id="testRem">Test reminder</button><span class="small muted">${S.events.length} upcoming items</span></div></section>

    <section class="panel"><h2>7 · Data</h2>
      <p class="hint">Download everything as Excel, or keep a full backup you can load again. ${F.local ? "Data is kept in the data folder next to the program." : "On a free hosted server, data can be lost when the server restarts. Download a backup regularly."}</p>
      <div class="row"><a class="btn" href="/api/export.xlsx">Download Excel</a><a class="btn" href="/api/backup.json">Download backup</a>
        <label class="btn" style="cursor:pointer">Load backup…<input type="file" accept=".json,application/json" id="restoreFile" hidden></label>
        <button class="btn" id="showHist">Change history</button></div><div id="hist"></div>
      <label class="f" style="margin-top:16px">Import a setup file <small>(adds topics, contacts, milestones, activities, tasks and reminders without removing anything; see SETUP_WITH_CLAUDE.md)</small></label>
      <div class="row"><label class="btn" style="cursor:pointer">Import setup file…<input type="file" accept=".json,application/json" id="importFile" hidden></label>
        <a class="btn ghost" href="/setup-template.json" download>Download template</a></div><div id="importReport"></div></section>
    ${automationSection()}
    ${first ? `<div class="row"><button class="btn primary" id="finish">Finish setup and open the board</button></div>` : ""}
    <p class="small muted">Stellar PM ${esc(F.version || "")} · ${F.local ? "local mode (only this computer)" : "shared mode (sign-in required)"}${F.claude_api ? " · Claude API connected" : ""}</p>
    </div>`;
  const saveSet = (body, msg) => act(() => api("/api/settings", {method: "POST", body}), msg || "Saved");
  wireAutomation(main);
  $("#saveProject").onclick = () => saveSet({project_name: $("#pName").value, owner: $("#pOwner").value, owner_email: $("#pOwnerEmail").value,
    modules: Object.fromEntries($$("[data-mod]").map(c => [c.dataset.mod, c.checked]))});
  const wd = () => ({workdir: {primary: $("#wdP").value, mirror: $("#wdM").value}, ignore_dirs: $("#wdIgnore").value.split(",").map(x => x.trim()).filter(Boolean)});
  $("#saveWd").onclick = () => saveSet(wd());
  $("#scanWd").onclick = async () => { await api("/api/settings", {method: "POST", body: wd()}).catch(e => toast(e.message, true));
    busy("Scanning the folder…", () => act(() => api("/api/scan", {method: "POST", body: {}}), r => `Scanned ${r.filemap.count} files`)); };
  $("#addTopic").onclick = () => $("#topics").insertAdjacentHTML("beforeend", topicRow({name: "", keywords: [], color: "#a5b4fc"}));
  $("#addField").onclick = () => $("#cfields").insertAdjacentHTML("beforeend", fieldRow({label: "", type: "text"}));
  const stack = $(".stack", main);
  stack.addEventListener("click", e => { const x = e.target.closest("[data-remove]"); if (x) x.parentElement.remove(); });
  stack.addEventListener("change", e => { if (e.target.matches(".ftype")) { const o = e.target.parentElement.querySelector(".fopts"); o.disabled = e.target.value !== "select"; } });
  $("#saveTopics").onclick = () => saveSet({topics: $$("#topics .editor-row").map(r => ({name: $(".tname", r).value, keywords: $(".tkw", r).value, color: $(".tcol", r).value})).filter(t => t.name.trim())}, "Topics saved. Rescan files and reread mail to apply them.");
  $("#saveFields").onclick = () => saveSet({contact_fields: $$("#cfields .editor-row").map(r => ({key: r.dataset.key || "", label: $(".flabel", r).value, type: $(".ftype", r).value, options: $(".fopts", r).value})).filter(f => f.label.trim())});
  $("#emMode").onchange = () => { const m = $("#emMode").value; $("#emImap").hidden = m !== "imap"; $("#emEml").hidden = m !== "eml"; $("#emOutlook").hidden = m !== "outlook"; };
  const mailBody = () => ({email: {mode: $("#emMode").value, days: +$("#emDays").value || 60, host: $("#emHost").value, port: +$("#emPort").value || 993,
                                   username: $("#emUser").value, eml_dir: $("#emDir").value}});
  $("#saveMail").onclick = () => saveSet(mailBody());
  $("#readMail").onclick = async () => { await api("/api/settings", {method: "POST", body: mailBody()}).catch(e => toast(e.message, true));
    busy("Reading mail…", () => act(() => api("/api/mail/fetch", {method: "POST", body: {}}), r => `Read ${r.mail.count} messages`)).then(loadEvents); };
  $("#saveCal").onclick = () => saveSet({calendar: {ics_url: $("#calUrl").value}, reminder_minutes: +$("#remMin").value}).then(async () => {
    try { const r = await api("/api/calendar/refresh", {method: "POST", body: {}}); S.events = r.events; S.eventsError = r.error; S.reminderMinutes = r.reminder_minutes;
      if (r.error) toast(r.error, true); render(); } catch (e) { toast(e.message, true); } });
  $("#notif").onclick = () => { if (!("Notification" in window)) return toast("This browser has no desktop notifications.", true);
    Notification.requestPermission().then(p => toast(p === "granted" ? "Notifications on" : "Notifications not allowed", p !== "granted")); };
  $("#testRem").onclick = () => showReminder({uid: "test" + Date.now(), title: "Test meeting", start: occKey(new Date(Date.now() + 5 * 60000)) + ":00", end: ""}, 5);
  $("#importFile").onchange = async e => {
    const file = e.target.files[0]; if (!file) return;
    const r = await act(async () => api("/api/import", {method: "POST", body: await file.text(), raw: true}), "Setup file imported");
    if (!r) return;
    const rp = r.report, fmt = o => Object.entries(o).map(([k, v]) => `${v} ${k.replace("_", " ")}`).join(", ") || "nothing";
    const box = $("#importReport");
    if (box) box.innerHTML = `<div class="banner ok" style="margin-top:10px;display:block">Added: ${esc(fmt(rp.added))}.<br>Updated: ${esc(fmt(rp.updated))}.
      ${rp.unknown.length ? `<br><b>Not found, so not linked:</b> ${rp.unknown.map(esc).join("; ")}` : ""}</div>`;
  };
  $("#restoreFile").onchange = async e => {
    const file = e.target.files[0]; if (!file) return;
    if (!confirm("Replace everything on this board with the backup? The current state stays in the change history.")) return;
    act(async () => api("/api/backup", {method: "POST", body: await file.text(), raw: true}), "Backup loaded");
  };
  $("#showHist").onclick = async () => {
    const r = await api("/api/history").catch(e => (toast(e.message, true), null)); if (!r) return;
    $("#hist").innerHTML = `<div class="tablewrap" style="margin-top:10px;max-height:320px"><table class="t"><thead><tr><th>#</th><th>When</th><th>Who</th><th>What</th><th></th></tr></thead><tbody>
      ${r.history.map(h => `<tr><td>${h.rev}</td><td>${esc(h.at)}</td><td>${esc(h.by)}</td><td>${esc(h.what)}</td><td>${h.rev === S.doc.rev ? "current" : `<button class="btn small" data-rev="${h.rev}">Go back to this</button>`}</td></tr>`).join("")}</tbody></table></div>`;
    $$("[data-rev]").forEach(b => b.onclick = () => confirm(`Go back to how the board was after change #${b.dataset.rev}? Later changes stay in the history.`) &&
      act(() => api("/api/restore", {method: "POST", body: {rev: +b.dataset.rev}}), "Restored"));
  };
  if ($("#finish")) $("#finish").onclick = async () => {
    await saveSet({project_name: $("#pName").value, owner: $("#pOwner").value, owner_email: $("#pOwnerEmail").value, setup_done: true,
      modules: Object.fromEntries($$("[data-mod]").map(c => [c.dataset.mod, c.checked]))}, "All set");
    S.view = "today"; render();
  };
}
function topicRow(t) {
  return `<div class="editor-row"><input class="tname" placeholder="Topic" value="${esc(t.name)}">
    <input class="tkw" placeholder="Keywords, separated by commas" value="${esc((t.keywords || []).join(", "))}">
    <input type="color" class="tcol" value="${esc(t.color || "#a5b4fc")}"><button class="btn small ghost" data-remove title="Remove">✕</button></div>`;
}
function fieldRow(f) {
  return `<div class="editor-row fields" data-key="${esc(f.key || "")}"><input class="flabel" placeholder="Field name" value="${esc(f.label)}">
    <select class="ftype">${opts([["text", "Text"], ["email", "Email"], ["phone", "Phone"], ["url", "Web link"], ["date", "Date"], ["number", "Number"], ["select", "Choice list"], ["longtext", "Long text"]], f.type)}</select>
    <input class="fopts" placeholder="Choices, separated by commas" value="${esc((f.options || []).join(", "))}"${f.type === "select" ? "" : " disabled"}>
    <button class="btn small ghost" data-remove title="Remove">✕</button></div>`;
}

// ------------------------------------------------------------------ AUTOMATION (follow-ups, stalled cards, new files, search)
const auto = () => settings().automation || {work_types: [], ref_patterns: [], lists: [], arrivals: {}, follow_up_days: 3, roll_limit: 3};
function autoBanners() {
  const A = S.auto || {}, fu = A.followups || {due: [], answered: []}, out = [];
  if (fu.answered.length) out.push(`<div class="banner ok" style="display:block"><b>Looks answered:</b>${fu.answered.slice(0, 5).map(x =>
    `<div class="row" style="margin-top:6px"><span>${esc(x.who)} wrote “${esc(x.reply.subject)}” (${esc(x.reply.date.slice(0, 10))}) · <a href="#" data-open="${x.task}">${esc(x.title)}</a></span>
     <button class="btn small" data-stopwait="${x.task}">Stop waiting</button></div>`).join("")}</div>`);
  if (fu.due.length) out.push(`<div class="banner" style="display:block"><b>Time to chase:</b>${fu.due.slice(0, 6).map(x =>
    `<div class="row" style="margin-top:6px"><span>${esc(x.who)} about <a href="#" data-open="${x.task}">${esc(x.title)}</a> · waiting since ${esc(fmtDate(x.since))}</span>
     <button class="btn small ghost" data-chased="${x.task}" title="Restart the wait from today">Chased today</button></div>`).join("")}</div>`);
  if ((A.stalled || []).length) out.push(`<div class="banner err" style="display:block"><b>Put off again and again.</b> Decide once: do it first thing, hand it over, or drop it.${A.stalled.slice(0, 3).map(x =>
    `<div class="row" style="margin-top:6px"><span><a href="#" data-open="${x.task}">${esc(x.title)}</a> · moved ${x.times} times</span>
     <button class="btn small primary" data-first="${x.task}">First thing</button><button class="btn small" data-open="${x.task}">Hand over…</button>
     <button class="btn small ghost" data-drop="${x.task}">Drop</button><button class="btn small ghost" data-keep="${x.task}" title="Reset the count">Keep as is</button></div>`).join("")}</div>`);
  if (A.look && mod("files")) out.push(`<div class="banner"><span>${A.look} new file${A.look > 1 ? "s" : ""} in the working folder ${A.look > 1 ? "need" : "needs"} a look: no mail or task explains ${A.look > 1 ? "them" : "it"}.</span><button class="btn small" data-gofiles>Show</button></div>`);
  return out.join("");
}
function wireAutoBanners(root) {
  const T = id => byId("tasks", id);
  $$("[data-open]", root).forEach(a => a.onclick = e => { e.preventDefault(); const t = T(a.dataset.open); if (t) taskDialog(t); });
  $$("[data-stopwait]", root).forEach(b => b.onclick = () => saveTask(T(b.dataset.stopwait), {waiting_on: "", waiting_since: ""}, "No longer waiting"));
  $$("[data-chased]", root).forEach(b => b.onclick = () => saveTask(T(b.dataset.chased), {waiting_since: S.today}, "The wait starts again today"));
  $$("[data-first]", root).forEach(b => b.onclick = () => {
    const top = Math.min(1, ...S.doc.tasks.filter(t => t.column === "today").map(t => t.order));
    saveTask(T(b.dataset.first), {column: "today", order: top - 1, priority: "high", postponed: 0}, "Top of Today");
  });
  $$("[data-keep]", root).forEach(b => b.onclick = () => saveTask(T(b.dataset.keep), {postponed: 0}, "Count reset"));
  $$("[data-drop]", root).forEach(b => b.onclick = () => {
    const t = T(b.dataset.drop);
    if (confirm(`Drop “${t.title}”? It moves to Done with a note, so it stays searchable.`))
      saveTask(t, {column: "done", notes: (t.notes ? t.notes + "\n" : "") + `Dropped ${S.today}.`, postponed: 0}, "Dropped");
  });
  const g = $("[data-gofiles]", root); if (g) g.onclick = () => { S.view = "files"; render(); };
}
async function loadTaskHelp(t, box) {
  try {
    const r = await api(`/api/precedents/${t.id}`);
    if (!box.isConnected) return;
    box.innerHTML = (r.checklist.length ? `<label class="f">Checklist for ${esc(t.work_type)}</label><ul class="small" style="margin:4px 0 0 18px">${r.checklist.map(c => `<li>${esc(c)}</li>`).join("")}</ul>` : "") +
      (r.precedents.length ? `<label class="f">Earlier work like this</label>${r.precedents.map(p => `<div class="small" style="margin-top:4px"><a href="#" data-prec="${p.id}">${esc(p.title)}</a>
        <span class="muted">· done ${esc((p.done_at || "").slice(0, 10))}${p.work_type ? " · " + esc(p.work_type) : ""}</span>${p.notes ? `<div class="muted">${esc(p.notes)}</div>` : ""}</div>`).join("")}` : "");
    $$("[data-prec]", box).forEach(a => a.onclick = e => { e.preventDefault(); const p = byId("tasks", a.dataset.prec); if (p) { box.closest("dialog").close(); taskDialog(p); } });
  } catch (e) { /* the card still opens without help */ }
}
function prepDialog() {
  if (!S.doc.tasks.some(t => t.column === "tomorrow")) return toast("There are no cards in Tomorrow.", true);
  const d = dialog(`<h2>Prepare tomorrow</h2>
    <p class="muted small">Claude gets tomorrow's cards with their notes, checklists and the closest earlier work, and prepares the first step of each: a draft, or what you need in front of you to decide. Nothing is sent or saved.
    ${S.features.claude_api ? "" : "Copy the prompt into Claude."}</p>
    <div class="row"><button class="btn" type="button" id="pcopy">Copy prompt</button>${S.features.claude_api ? `<button class="btn primary" type="button" id="pask">Ask Claude now</button>` : ""}</div>
    <textarea id="pout" style="min-height:240px;margin-top:10px" placeholder="The prompt or Claude's answer appears here"></textarea>
    <div class="actions"><button class="btn ghost" value="cancel">Close</button></div>`, {wide: true});
  $("#pcopy", d).onclick = async () => { try { const r = await api("/api/claude/prep", {method: "POST", body: {}}); $("#pout", d).value = r.prompt;
    navigator.clipboard.writeText(r.prompt).then(() => toast("Prompt copied. Paste it into Claude."), () => toast("Copy the prompt from the box.")); } catch (e) { toast(e.message, true); } };
  if ($("#pask", d)) $("#pask", d).onclick = async () => { try { const r = await busy("Asking Claude…", () => api("/api/claude/prep", {method: "POST", body: {ask: true}})); $("#pout", d).value = r.answer; }
    catch (e) { toast(e.message, true); } };
}
const ARR_LABEL = {look: "Needs a look", linked: "Explained", reviewed: "Looked at", moved: "Moved", routine: "Routine"};
async function drawArrivals() {
  const box = $("#arrBody"); if (!box) return;
  let r; try { r = await api("/api/automation"); } catch (e) { return; }
  S.autoView = r;
  const cards = r.arrivals || [];
  if (!cards.length) { box.innerHTML = ""; return; }
  const show = S.arrFilter || "look";
  const counts = {}; cards.forEach(c => counts[c.status] = (counts[c.status] || 0) + 1);
  const list = cards.filter(c => show === "all" || c.status === show).slice(0, 200);
  const tname = id => (byId("tasks", id) || {}).title;
  box.innerHTML = `<section class="panel" style="margin-bottom:14px"><h2>New since earlier scans</h2>
    <p class="hint">New and changed files, with who saved them, the mail they came with and the task they belong to. Only files that nothing explains need a look.</p>
    <div class="chips" style="margin-bottom:8px">${["look", "linked", "reviewed", "moved", "routine", "all"].map(k => `<button class="chip" data-af="${k}" aria-pressed="${show === k}">${k === "all" ? "All" : ARR_LABEL[k]} ${k === "all" ? cards.length : counts[k] || 0}</button>`).join("")}</div>
    ${list.map(c => `<div class="file wrap"><span class="ext">${esc(c.name.split(".").pop())}</span>
      <span class="nm"><b>${esc(c.name)}</b><br><span class="small muted">${esc(c.folder || "(top level)")} · ${esc(c.change)} ${esc((c.modified || "").slice(0, 10))}${c.saved_by ? " · saved by " + esc(c.saved_by) : ""}${c.yours ? " · <b>your upload, no mail</b>" : ""}</span>
      ${c.mail ? `<br><span class="small">Came with “${esc(c.mail.subject)}” from ${esc(c.mail.from)} (${esc(c.mail.date)}, ${esc(c.mail.how)})</span>` : ""}
      ${(c.tasks || []).length ? `<br><span class="small">Task: ${c.tasks.map(t => esc(tname(t) || t)).join("; ")}</span>` : ""}
      ${c.moved_from ? `<br><span class="small muted">from ${esc(c.moved_from)}</span>` : ""}</span>
      <span class="arr-act"><input class="small" data-anote="${esc(c.path)}" placeholder="What is it? (one line)" value="${esc(c.note || "")}">
      ${c.task_created ? `<span class="small muted">task made</span>` : `<button class="btn small" data-atask="${esc(c.path)}">Make task</button>`}
      <button class="btn small ghost" data-aopen="${esc(c.path)}">Open</button></span></div>`).join("") || `<div class="empty">Nothing here.</div>`}</section>`;
  $$(".chip[data-af]", box).forEach(b => b.onclick = () => { S.arrFilter = b.dataset.af; drawArrivals(); });
  $$("[data-anote]", box).forEach(i => i.onchange = () => act(() => api("/api/arrivals/note", {method: "POST", body: {path: i.dataset.anote, note: i.value}}), "Saved").then(drawArrivals));
  $$("[data-atask]", box).forEach(b => b.onclick = () => act(() => api("/api/arrivals/task", {method: "POST", body: {path: b.dataset.atask}}), "Task added to Later").then(drawArrivals));
  $$("[data-aopen]", box).forEach(b => b.onclick = () => api("/api/open", {method: "POST", body: {path: b.dataset.aopen}}).catch(e => toast(e.message, true)));
}
const SEARCH_KINDS = [["task", "Tasks"], ["contact", "People"], ["file", "Files"], ["mail", "Mail"], ["list", "Your lists"], ["activity", "Activities"], ["milestone", "Milestones"], ["arrival", "New files"]];
function viewSearch(main) {
  main.innerHTML = `<div class="viewhead"><div><h1>Search</h1><p>One search across tasks (finished ones too), people, files, mail subjects, activities and your own lists. Every word must match.</p></div></div>
    <div class="row" style="margin-bottom:10px"><input type="search" id="sq" placeholder="e.g. invoice PO12345, a name, a file" value="${esc(S.searchQ || "")}" style="max-width:420px">
    <div class="chips">${SEARCH_KINDS.map(([k, l]) => `<button class="chip" data-sk="${k}" aria-pressed="${(S.searchKinds || []).includes(k)}">${l}</button>`).join("")}</div></div>
    <div id="sres" class="panel"><div class="empty">Type to search.</div></div>`;
  const run = async () => {
    const q = $("#sq").value.trim(); S.searchQ = q;
    if (!q) { $("#sres").innerHTML = `<div class="empty">Type to search.</div>`; return; }
    try {
      const r = await api(`/api/search?q=${encodeURIComponent(q)}&in=${(S.searchKinds || []).join(",")}`);
      if (S.searchQ !== q || !$("#sres")) return;
      const label = Object.fromEntries(SEARCH_KINDS);
      $("#sres").innerHTML = r.results.length ? r.results.map((h, i) => `<div class="file wrap hit" data-hit="${i}"><span class="ext kind">${esc(label[h.kind] || h.kind)}</span>
        <span class="nm"><b>${esc(h.title)}</b><br><span class="small muted">${esc(h.sub)}</span></span></div>`).join("") + (r.results.length >= 150 ? `<p class="small muted">First 150 results. Add a word to narrow it down.</p>` : "")
        : `<div class="empty">Nothing found.</div>`;
      $$("[data-hit]", $("#sres")).forEach(el => el.onclick = () => openHit(r.results[+el.dataset.hit]));
    } catch (e) { toast(e.message, true); }
  };
  let timer; $("#sq").oninput = () => { clearTimeout(timer); timer = setTimeout(run, 250); };
  $$(".chip[data-sk]", main).forEach(b => b.onclick = () => { const k = b.dataset.sk, set = new Set(S.searchKinds || []);
    set.has(k) ? set.delete(k) : set.add(k); S.searchKinds = [...set]; b.setAttribute("aria-pressed", set.has(k)); run(); });
  $("#sq").focus(); if (S.searchQ) run();
}
function openHit(h) {
  if (h.kind === "task") { const t = byId("tasks", h.ref); if (t) taskDialog(t); }
  else if (h.kind === "contact") { const c = byId("contacts", h.ref); if (c) contactDialog(c); }
  else if (h.kind === "activity") { const a = byId("activities", h.ref); if (a) activityDialog(a); }
  else if (h.kind === "milestone") { const m = byId("milestones", h.ref); if (m) milestoneDialog(m); }
  else if (h.kind === "file" || h.kind === "arrival") api("/api/open", {method: "POST", body: {path: h.ref}}).then(() => toast("Opened"), e => toast(e.message, true));
  else toast(h.kind === "mail" ? "Mail is searched by subject only; open it in your mail program." : `In your list “${h.sub}”.`);
}
function wtRow(w) {
  return `<div class="editor-row wt"><input class="wname" placeholder="Type of work" value="${esc(w.name)}">
    <input class="wkw" placeholder="Words that recognise it, separated by commas" value="${esc((w.keywords || []).join(", "))}">
    <textarea class="wcl" placeholder="Checklist: one step per line" rows="${Math.max(1, (w.checklist || "").split("\n").length)}">${esc(w.checklist || "")}</textarea>
    <button class="btn small ghost" data-remove title="Remove">✕</button></div>`;
}
function refRow(r) {
  return `<div class="editor-row ref"><input class="rlabel" placeholder="Name, e.g. Purchase order" value="${esc(r.label)}">
    <input class="rpat mono" placeholder="Pattern, e.g. \\bPO\\d{6}\\b" value="${esc(r.pattern)}"><button class="btn small ghost" data-remove title="Remove">✕</button></div>`;
}
function listRow(l) {
  return `<div class="editor-row lst"><input class="lname" placeholder="Name, e.g. Purchase orders" value="${esc(l.name)}">
    <input class="lpath" placeholder="File: .csv, .xlsx, .json (full path, or relative to the working folder)" value="${esc(l.path)}">
    <input class="lwhat" placeholder="What it holds (optional)" value="${esc(l.what || "")}"><button class="btn small ghost" data-remove title="Remove">✕</button></div>`;
}
function automationSection() {
  const A = auto(), ar = A.arrivals || {};
  return `<section class="panel"><h2>8 · Automation</h2>
    <p class="hint">How the board sorts work by itself. Types of work tag new tasks and bring up a checklist and earlier work like it. Reference numbers link files, mail and tasks. Your own lists become searchable. Files that appear in the working folder are matched to the mail they came with and to their tasks after each scan.</p>
    <label class="f">Types of work</label><div id="wtypes">${A.work_types.map(wtRow).join("")}</div>
    <div class="row" style="margin-top:6px"><button class="btn small" id="addWt">+ Type of work</button></div>
    <label class="f" style="margin-top:14px">Reference numbers <small>(regular expressions; matched in titles, notes and file names)</small></label><div id="refpats">${A.ref_patterns.map(refRow).join("")}</div>
    <div class="row" style="margin-top:6px"><button class="btn small" id="addRef">+ Pattern</button><input id="refTest" placeholder="Try a text, e.g. Invoice INV-2041 for PO123456" style="max-width:360px"><button class="btn small" id="refTry">Test</button><span class="small" id="refOut"></span></div>
    <label class="f" style="margin-top:14px">Your lists <small>(trackers, order lists, registers; read again at every scan or Run now)</small></label><div id="ulists">${A.lists.map(listRow).join("")}</div>
    <div class="row" style="margin-top:6px"><button class="btn small" id="addList">+ List</button><span class="small muted" id="listStatus"></span></div>
    <label class="f" style="margin-top:14px">New files in the working folder</label>
    <div class="grid2"><div><label class="f">Routine folders <small>(words in the folder path, e.g. raw data, results)</small></label><input id="arFolders" value="${esc((ar.routine_folders || []).join(", "))}"></div>
      <div><label class="f">Routine file types</label><input id="arTypes" value="${esc((ar.routine_types || []).join(", "))}"></div>
      <div><label class="f">Your names as Office records them <small>(your own uploads count too)</small></label><input id="arMine" value="${esc((ar.my_names || []).join(", "))}"></div>
      <div><label class="f">&nbsp;</label><label class="small"><input type="checkbox" id="arTasks"${ar.auto_tasks ? " checked" : ""}> Make a task in Later for each file nobody explained</label></div></div>
    <div class="grid2"><div><label class="f">Chase people after <small>(working days)</small></label><input type="number" id="fuDays" min="1" max="30" value="${A.follow_up_days}"></div>
      <div><label class="f">Ask me to decide after a card is put off <small>(times)</small></label><input type="number" id="rollLim" min="2" max="20" value="${A.roll_limit}"></div></div>
    <div class="row" style="margin-top:14px"><button class="btn primary" id="saveAuto">Save</button><button class="btn" id="runAuto">Save and run now</button>
      <span class="small muted">Run now reads your lists again and tags tasks that have no type of work yet. New files are sorted at every folder scan.</span></div></section>`;
}
function wireAutomation(main) {
  $("#addWt").onclick = () => $("#wtypes").insertAdjacentHTML("beforeend", wtRow({name: "", keywords: [], checklist: ""}));
  $("#addRef").onclick = () => $("#refpats").insertAdjacentHTML("beforeend", refRow({label: "", pattern: ""}));
  $("#addList").onclick = () => $("#ulists").insertAdjacentHTML("beforeend", listRow({name: "", path: "", what: ""}));
  $("#refTry").onclick = async () => {
    const pats = $$("#refpats .editor-row").map(r => $(".rpat", r).value).filter(Boolean);
    const out = [];
    for (const pattern of pats) { try { const r = await api("/api/automation/test", {method: "POST", body: {pattern, text: $("#refTest").value}}); out.push(...r.matches); } catch (e) { return ($("#refOut").textContent = e.message); } }
    $("#refOut").textContent = out.length ? "Found: " + [...new Set(out)].join(", ") : "No match.";
  };
  const body = () => ({automation: {
    work_types: $$("#wtypes .editor-row").map(r => ({name: $(".wname", r).value, keywords: $(".wkw", r).value, checklist: $(".wcl", r).value})).filter(w => w.name.trim()),
    ref_patterns: $$("#refpats .editor-row").map(r => ({label: $(".rlabel", r).value, pattern: $(".rpat", r).value})).filter(p => p.label.trim() && p.pattern.trim()),
    lists: $$("#ulists .editor-row").map(r => ({name: $(".lname", r).value, path: $(".lpath", r).value, what: $(".lwhat", r).value})).filter(l => l.name.trim() && l.path.trim()),
    arrivals: {routine_folders: $("#arFolders").value, routine_types: $("#arTypes").value, my_names: $("#arMine").value, auto_tasks: $("#arTasks").checked},
    follow_up_days: +$("#fuDays").value || 3, roll_limit: +$("#rollLim").value || 3}});
  $("#saveAuto").onclick = () => act(() => api("/api/settings", {method: "POST", body: body()}), "Automation saved");
  $("#runAuto").onclick = async () => {
    try { await api("/api/settings", {method: "POST", body: body()}); } catch (e) { return toast(e.message, true); }
    const r = await busy("Reading your lists and tagging tasks…", () => act(() => api("/api/automation/run", {method: "POST", body: {}}), "Done"));
    if (r) showListStatus(r.automation);
  };
  api("/api/automation").then(showListStatus).catch(() => {});
}
function showListStatus(a) {
  const el = $("#listStatus"); if (!el || !a) return;
  el.innerHTML = (a.lists || []).map(l => l.error ? `<span style="color:var(--red)">${esc(l.name)}: ${esc(l.error)}</span>` : `${esc(l.name)}: ${l.rows} rows`).join(" · ") +
    (a.indexed_at ? ` <span class="muted">(read ${esc(a.indexed_at)})</span>` : "");
}

// ------------------------------------------------------------------ start
async function boot() {
  try { await api("/api/state"); } catch (e) { $("#main").innerHTML = `<div class="panel empty">${esc(e.message)}</div>`; return; }
  const want = location.hash.slice(1);
  S.view = !S.doc.settings.setup_done ? "setup" : (VIEWS.some(([v]) => v === want) ? want : "today");
  render();
  // #task/<id> opens that card (used by "Open card" on the desktop reminders)
  // #task/<id>, #activity/<id> and #thread/<id> open that item (used by the desktop reminders and the constellation)
  const dm = want.match(/^(task|activity|thread)\/([\w-]+)$/);
  if (dm) {
    const kind = dm[1] === "task" ? "tasks" : "activities", item = byId(kind, dm[2]);
    if (item) {
      S.view = dm[1] === "task" ? "today" : "activities"; history.replaceState(null, "", "#" + S.view); render();
      if (dm[1] === "task") taskDialog(item); else if (dm[1] === "activity") activityDialog(item); else threadDialog(item);
    }
  }
  await loadEvents();
  if (S.view === "today") render();
  setInterval(() => { if (!S.snoozeUntil || Date.now() > S.snoozeUntil) checkReminders(); checkOwnReminders(); }, 15000);
  setInterval(loadEvents, 5 * 60000);
  // pick up other people's changes and a new day
  setInterval(async () => {
    if (document.querySelector("dialog") || document.querySelector(".card.dragging")) return;
    const rev = S.doc.rev, day = S.today;
    try { const r = await fetch("/api/state", {headers: {"X-Stellar": "1"}}); if (r.ok) { const j = await r.json(); if (j.doc.rev !== rev || j.today !== day) { absorb(j); if (!["network", "setup"].includes(S.view)) render(); } } } catch (e) {}
  }, 60000);
  setTimeout(() => { checkReminders(); checkOwnReminders(); }, 2000);
}
boot();
