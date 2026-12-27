"use strict";
// Everything from calls is added as text, never as HTML.
const app = document.getElementById("app"), errorBox = document.getElementById("error");
let state = null, view = { name: "home" }, shown = "", errorTimer;

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key in node && key !== "list") node[key] = value; else node.setAttribute(key, value);
  }
  node.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}
const field = (label, input) => [el("label", { htmlFor: input.id }, label), input];
const list = (items) => el("ul", {}, items.map((i) => el("li", {}, i)));
const kr = (n) => n.toLocaleString("sv-SE", { maximumFractionDigits: 2 }) + " kr";
const when = (t) => new Date(t * 1000).toLocaleString("sv-SE", { dateStyle: "short", timeStyle: "short" });

function fail(message) {
  errorBox.textContent = message; errorBox.hidden = false;
  clearTimeout(errorTimer); errorTimer = setTimeout(() => { errorBox.hidden = true; }, 7000);
}
async function api(method, path, body) {
  const response = await fetch(path, { method, headers: { "x-carlbot": "1", "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== "/api/login") { state = null; login(); }
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check what you entered.");
  return data;
}
function button(text, action, kind = "") {
  const b = el("button", { type: "button", className: kind }, text);
  b.onclick = async () => {
    b.disabled = true;
    try { await action(); } catch (e) { fail(e.message); } finally { b.disabled = false; }
  };
  return b;
}
function show(...nodes) { app.replaceChildren(...nodes.flat(Infinity).filter(Boolean)); }
async function go(next) { view = next; shown = ""; await refresh(true); window.scrollTo(0, 0); }
const back = () => button("Back", () => go({ name: "home" }), "link");

function login() {
  const input = el("input", { id: "pw", type: "password", autocomplete: "current-password", required: true });
  const form = el("form", {}, field("Password", input), el("div", { className: "row" },
    el("button", { className: "main" }, "Log in")));
  form.onsubmit = async (e) => {
    e.preventDefault();
    try { await api("POST", "/api/login", { password: input.value }); await go({ name: "home" }); }
    catch (err) { fail(err.message); }
  };
  show(el("h1", {}, "Carlbot"), form); input.focus();
}

function home() {
  const task = el("textarea", { id: "task", placeholder: "Call the dealer about the car and ask if the price can come down." });
  const contact = el("select", { id: "contact" }, el("option", { value: "" }, "Enter a number"),
    state.contacts.map((c) => el("option", { value: c.id }, `${c.name} (${c.number})`)));
  const name = el("input", { id: "name", autocomplete: "off" });
  const number = el("input", { id: "number", type: "tel", autocomplete: "off" });
  const type = el("select", { id: "type" }, el("option", { value: "other" }, "Business"),
    el("option", { value: "friend" }, "Friend"));
  const language = el("select", { id: "language" }, el("option", { value: "sv" }, "Swedish"),
    el("option", { value: "en" }, "English"));
  contact.onchange = () => {
    const c = state.contacts.find((x) => String(x.id) === contact.value);
    if (c) { name.value = c.name; number.value = c.number; type.value = c.type; language.value = c.language; }
  };
  const values = () => ({ name: name.value, number: number.value, type: type.value, language: language.value });
  const write = async (b) => {
    const made = await api("POST", "/api/briefs", { task: task.value, ...values() });
    await go({ name: "brief", ...made, form: { task: task.value, ...values() }, answers: "" });
  };
  show(el("header", {}, el("h1", {}, "New call"), button("Log out", async () => { await api("POST", "/api/logout"); login(); }, "link")),
    field("What should Carlbot do?", task),
    state.contacts.length ? field("Contact", contact) : null,
    field("Name", name), field("Phone number", number),
    el("div", { className: "row" }, el("div", {}, field("Type", type)), el("div", {}, field("Language", language))),
    el("div", { className: "row" }, button("Write the brief", write, "main"),
      button("Save contact", async () => { await api("POST", "/api/contacts", values()); await go({ name: "home" }); })),
    el("p", { className: "muted" }, `Spent in the last 24 hours: ${kr(state.spent)} of ${kr(state.cap)}`),
    el("h2", {}, "Calls"),
    state.calls.length ? state.calls.map((c) => {
      const row = el("button", { className: "item" }, el("strong", {}, c.contact || c.number), ` ${when(c.started)}`,
        el("br"), el("span", { className: "muted" }, c.summary ? c.summary.summary.outcome : c.outcome || "In progress"));
      row.onclick = () => go({ name: "call", id: c.id }).catch((e) => fail(e.message));
      return row;
    }) : el("p", { className: "muted" }, "No calls yet."),
    state.contacts.length ? el("h2", {}, "Contacts") : null,
    state.contacts.map((c) => el("div", { className: "row" }, el("span", {}, `${c.name}, ${c.number}`),
      button("Delete", async () => { await api("DELETE", `/api/contacts/${c.id}`); await go({ name: "home" }); }, "bad"))));
}

function brief() {
  const b = view.brief, p = b.price, money = (n) => (n === null ? "not given" : `${n.toLocaleString("sv-SE")} ${p.currency}`);
  const answer = el("textarea", { id: "answers", placeholder: "Answer the questions or say what to change" });
  const section = (title, items) => items.length ? [el("h2", {}, title), list(items)] : [];
  const rewrite = async () => {
    const answers = `${view.answers}\n${answer.value}`.trim();
    const made = await api("POST", "/api/briefs", { ...view.form, answers });
    await go({ name: "brief", ...made, form: view.form, answers });
  };
  const start = async () => {
    await api("POST", `/api/briefs/${b.id}/approve`, b);
    await api("POST", "/api/calls", { brief_id: b.id });
    await go({ name: "live" });
  };
  show(back(), el("h1", {}, "Check the brief"),
    el("p", {}, b.goal),
    b.open_questions.length ? el("div", { className: "box ask" }, el("h2", {}, "Missing or unclear"), list(b.open_questions)) : null,
    view.problems.map((x) => el("p", { className: "bad-text" }, x)),
    section("May share", b.shareable_facts),
    section("Keeps private", b.private_facts.map((f) => `${f.topic}: ${f.value}`)),
    p ? [el("h2", {}, "Price"), list([`Target: ${money(p.target)}`, `Limit: ${money(p.limit)}`,
      p.may_say.length ? `May offer: ${p.may_say.map(money).join(", ")}` : "May not suggest an amount",
      p.may_reveal_limits ? "May reveal these prices" : "Target and limit stay secret"])] : [],
    section("Limits", b.limits),
    b.done_when ? [el("h2", {}, "Done when"), el("p", {}, b.done_when)] : [],
    el("p", { className: "muted" }, `${b.contact_name || "Unknown contact"}, ${b.contact_type === "friend" ? "friend" : "business"}, `
      + (b.language === "sv" ? "Swedish" : "English")),
    field("Changes", answer),
    el("div", { className: "row" }, button("Update the brief", rewrite),
      button("Approve and practise", start, "main")),
    el("p", { className: "muted" }, "Real calls are not connected yet. In a practice call you play the other person."));
}

function decision(o, live) {
  const amount = el("input", { id: "counter", type: "number", inputMode: "numeric", placeholder: "Your amount" });
  const send = (decision) => async () => {
    await api("POST", `/api/offers/${o.id}`, { decision, counter: decision === "countered" ? Number(amount.value) : null });
    await refresh(true);
  };
  return el("div", { className: "box ask" }, el("h2", {}, "Approve this offer?"), el("p", {}, o.text),
    el("div", { className: "row" }, button("Approve", send("approved"), "main"), button("Reject", send("rejected"), "bad")),
    live && o.amount !== null ? el("div", { className: "row" }, amount, button("Counter", send("countered"))) : null);
}
const transcript = (lines) => lines.map(([who, text]) => el("div", { className: `line ${who}` }, text));

function live() {
  const l = state.live, key = JSON.stringify([l.transcript, l.offers, l.busy]);
  if (key === shown) return;
  const kept = document.getElementById("say")?.value || "", focused = document.activeElement?.id === "say";
  const counter = document.getElementById("counter")?.value || "";
  shown = key;
  const say = el("input", { id: "say", autocomplete: "off", value: kept });
  const speak = async () => {
    const text = say.value; if (!text.trim()) return;
    say.value = "";
    try { await api("POST", "/api/live/hear", { text }); } catch (e) { fail(e.message); }
    await refresh(true);
  };
  const form = el("form", {}, field("You play the other person. What do they say?", say),
    el("div", { className: "row" }, el("button", { className: "main", disabled: l.busy }, l.busy ? "Carlbot is thinking" : "Say it"),
      button("Stay silent", async () => { await api("POST", "/api/live/silence"); await refresh(true); })));
  form.onsubmit = (e) => { e.preventDefault(); speak(); };
  show(el("header", {}, el("h1", {}, "Practice call"),
      button("Hang up", async () => { const id = l.id; await api("POST", "/api/live/hangup"); await go({ name: "call", id }); }, "bad")),
    transcript(l.transcript), l.offers.filter((o) => o.status === "pending").slice(-1).map((o) => decision(o, true)), form);
  if (counter && document.getElementById("counter")) document.getElementById("counter").value = counter;
  if (focused) say.focus();
  window.scrollTo(0, document.body.scrollHeight);
}

async function call() {
  const c = await api("GET", `/api/calls/${view.id}`), key = JSON.stringify(c);
  if (key === shown || view.name !== "call") return;
  shown = key;
  const s = c.summary && c.summary.summary;
  const again = (o) => el("div", { className: "box" }, el("p", {}, `Approved: ${o.text}`),
    button("Call back and accept exactly this", async () => {
      await api("POST", "/api/calls", { brief_id: c.brief_id, offer_id: o.id }); await go({ name: "live" });
    }, "main"));
  show(back(), el("h1", {}, c.contact || "Call"),
    el("p", { className: "muted" }, `${when(c.started)}, ended: ${(c.outcome || "").replaceAll("_", " ")}, ${kr(c.cost)}`),
    s ? [el("p", {}, s.outcome),
      c.summary.accepted ? el("div", { className: "box" }, `Accepted with your approval: ${c.summary.accepted}`) : null,
      c.summary.warnings.map((w) => el("p", { className: "bad-text" }, w)),
      s.promises.length ? [el("h2", {}, "They promised"), list(s.promises)] : [],
      s.open_questions.length ? [el("h2", {}, "Open questions"), list(s.open_questions)] : [],
      s.next_step ? [el("h2", {}, "Next step"), el("p", {}, s.next_step)] : []]
      : el("p", { className: "muted" }, "Writing the summary..."),
    c.offers.length ? [el("h2", {}, "Offers"), list(c.offers.map((o) => `${o.text} (${o.status})`))] : [],
    c.offers.filter((o) => o.status === "pending" || o.status === "noted").slice(-1).map((o) => decision(o, false)),
    c.offers.filter((o) => o.status === "approved").map(again),
    el("h2", {}, "Transcript"), transcript(c.transcript),
    el("div", { className: "row" }, button("Delete this call", async () => {
      if (confirm("Delete the transcript, summary and brief for good?")) {
        await api("DELETE", `/api/calls/${c.id}`); await go({ name: "home" });
      }
    }, "bad")));
}

async function refresh(force = false) {
  const before = state && state.live;
  state = await api("GET", "/api/state");
  if (state.live) { view = { name: "live" }; return live(); }
  if (view.name === "live") { view = before ? { name: "call", id: before.id } : { name: "home" }; shown = ""; force = true; }
  if (view.name === "call") return call();
  if (force) return view.name === "brief" ? brief() : home();
}
setInterval(() => { if (state && (view.name === "live" || view.name === "call")) refresh().catch(() => {}); }, 1000);
refresh(true).catch(() => { if (!state) login(); });
