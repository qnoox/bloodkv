"use strict";
const $ = (id) => document.getElementById(id);

/** Builds an element: el("button", { class: "go", onclick: f }, "Save"). Text is always text, never markup. */
function el(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "value") e.value = v;
    else if (k === "style") Object.assign(e.style, v);      // the page may not use the attribute
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const x of kids.flat(Infinity)) if (x !== null && x !== undefined && x !== false) e.append(x);
  return e;
}
const fill = (box, ...kids) => { box.replaceChildren(...kids.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false)); return box; };

// ---- talking to the server ----

/** What survives a reload, where the browser lets us keep something. */
const kept = (k) => { try { return sessionStorage.getItem(k); } catch { return null; } };
const keep = (k, v) => { try { sessionStorage.setItem(k, v); } catch { } };

const state = { auth: kept("auth") || "", db: Number(kept("db") || 0), key: null, at: null, cursor: "0", names: 0, words: new Map() };

const strict = new TextDecoder("utf-8", { fatal: true });
/** Bytes that are no text show like redis-cli shows them. `raw` marks values that must not be edited as text. */
function text(b64) {
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  try { return strict.decode(bytes); } catch { }
  let s = "";
  for (const b of bytes) s += b >= 32 && b < 127 && b !== 92 ? String.fromCharCode(b) : "\\x" + b.toString(16).padStart(2, "0");
  return Object.assign(new String(s), { raw: true });
}
const open_up = (x) => (typeof x === "string" ? text(x) : Array.isArray(x) ? x.map((y) => (y && y.error ? new Error(y.error) : open_up(y))) : x && typeof x === "object" ? named(x) : x);
/** Only answers to SQL have these: values with names, which are packed like all text. */
const named = (x) => new Map(Object.entries(x).map(([k, v]) => [String(text(k)), open_up(v)]));
/** Whole numbers that a page would round keep all their digits, where the browser tells them. */
const exact = (_, v, was) => (typeof v === "number" && !Number.isSafeInteger(v) && /^-?\d+$/.test(was?.source) ? BigInt(was.source) : v);

class Locked extends Error { }

async function post(path, body, revive) {
  const headers = { "Content-Type": "application/json", "Upstash-Encoding": "base64", "X-DB": String(state.db) };
  if (state.auth) headers.Authorization = state.auth;
  let r;
  try { r = await fetch(path, { method: "POST", headers, body: JSON.stringify(body) }); } catch { throw new Error("The server does not answer."); }
  const x = revive ? JSON.parse(await r.text(), revive) : await r.json();
  if (r.status === 401) throw new Locked(x.error);
  return x;
}

/** Runs one command. Throws what the server objects to. */
async function run(...cmd) {
  const x = await post("/", cmd);
  if (x.error !== undefined) throw new Error(x.error);
  return x.result === "OK" ? "OK" : open_up(x.result);
}

/** Runs several commands at once; errors come back in their place. */
async function all(cmds) {
  const x = await post("/pipeline", cmds);
  if (x.error !== undefined) throw new Error(x.error);
  return x.map((r) => (r.error !== undefined ? new Error(r.error) : r.result === "OK" ? "OK" : open_up(r.result)));
}

/** What the server says is wrong with itself: a full disk, mostly. It stays at the top until it is over, and all that still works goes on below. */
let woe = "";
function trouble(e) {
  if (e instanceof Locked) { ask_in(state.auth ? e.message : ""); return; }
  const t = e ? String(e.message || e) : woe;
  $("trouble").textContent = t;
  $("trouble").hidden = !t;
}
/** Takes in the answer to PING, which refuses while something is wrong. */
function hear(ping) {
  const old = woe, shown = $("trouble").textContent;
  woe = ping instanceof Error && !barred(ping) ? ping.message : "";
  if (woe !== shown && (!shown || shown === old)) trouble(null);
  if (old && !woe && !$("keys").hidden && !$("list-note").textContent) return load_keys();
}
/** When this user lacks a right, which one, in plain words. Nothing for whatever else went wrong. */
function barred(e) {
  if (!(e instanceof Error) || !e.message.startsWith("NOPERM")) return "";
  const c = /the '(.+)' command/.exec(e.message);
  return c ? `This user may not run ${c[1].replace("|", " ").toUpperCase()}.` : "This user may not read this key.";
}
/** Wraps a handler so that whatever goes wrong shows at the top. */
const safe = (f) => async (...a) => { try { trouble(null); await f(...a); } catch (e) { trouble(e); } };

// ---- numbers and times ----

const short = (n) => (n < 10000 ? Math.round(n).toLocaleString("en-US") : n < 1e6 ? (n / 1e3).toFixed(n < 1e5 ? 1 : 0) + "K" : n < 1e9 ? (n / 1e6).toFixed(1) + "M" : (n / 1e9).toFixed(1) + "B");
const size = (n) => { for (const u of ["B", "KB", "MB", "GB"]) { if (n < 1024) return (u === "B" || n >= 100 ? Math.round(n) : n.toFixed(1)) + " " + u; n /= 1024; } return n.toFixed(1) + " TB"; };
const span = (s) => (s < 120 ? Math.ceil(s) + " s" : s < 3600 ? Math.round(s / 60) + " min" : s < 86400 ? (s / 3600).toFixed(1) + " h" : (s / 86400).toFixed(1) + " days");
const clock = (ms) => { const d = new Date(ms), t = d.toLocaleTimeString([], { hour12: false }) + "." + String(ms % 1000).padStart(3, "0"); return d.toDateString() === new Date().toDateString() ? t : d.toLocaleDateString() + " " + t; };

// ---- keys ----

const WORDS = { string: "text", hash: "hash", list: "list", set: "set", zset: "sorted set", stream: "stream", "ReJSON-RL": "JSON", vectorset: "vectors", jobs: "job queue", lock: "lock", "MBbloom--": "Bloom filter", MBbloomCF: "cuckoo filter", "CMSk-TYPE": "counts", "TopK-TYPE": "top list", "TDIS-TYPE": "t-digest", "TSDB-TYPE": "time series" };

async function load_keys(more) {
  if (!more) { state.cursor = "0"; state.names = 0; }
  const pattern = $("pattern").value.trim() || "*";
  const match = /[*?[]/.test(pattern) ? pattern : `*${pattern}*`;
  const names = [];
  for (let i = 0; i < 200 && names.length < 200; i++) {
    const [cur, list] = await run("SCAN", String(state.cursor), "MATCH", match, "COUNT", 500).catch((e) => { if (barred(e)) return [0, null]; throw e; });
    if (!list) return no_list();
    names.push(...list);
    state.cursor = String(cur);
    if (state.cursor === "0") break;
  }
  names.sort((a, b) => String(a).localeCompare(String(b), "en", { numeric: true }));
  const facts = names.length ? await all(names.flatMap((n) => [["TYPE", String(n)], ["PTTL", String(n)]])) : [];
  const rows = names.map((n, i) => el("li", {}, el("button", { onclick: safe(() => show(n)), "data-key": String(n), "aria-current": String(n) === state.key ? "true" : null },
    el("span", { class: "name", title: String(n) }, String(n)), el("span", { class: "ttl" }, facts[i * 2 + 1] > 0 ? span(facts[i * 2 + 1] / 1000) : ""), el("span", { class: "kind", title: barred(facts[i * 2]) || null }, barred(facts[i * 2]) ? "?" : WORDS[facts[i * 2]] || String(facts[i * 2])))));
  if (more) $("list").append(...rows); else fill($("list"), rows);
  state.names += names.length;
  const done = state.cursor === "0";
  fill($("list-note"), el("span", {}, state.names ? `${state.names.toLocaleString("en-US")} ${state.names === 1 ? "key" : "keys"}${done ? "" : " so far"}` : pattern === "*" ? "Nothing here yet" : "No key matches"),
    done ? null : el("button", { onclick: safe(() => load_keys(true)) }, "Load more"));
  if (!state.key && !names.length && pattern === "*") welcome();
}

function welcome() {
  fill($("view"), el("div", { class: "empty" }, el("p", {}, "This database is empty. Store something from any language, or from a shell:"), el("p", {}, el("code", {}, `curl ${location.host}/set/hello/world`)), el("button", { class: "go", onclick: () => editor(null, "") }, "Add a key here")));
}
function no_list() {
  fill($("list")); fill($("list-note"), el("span", {}, "The keys cannot be listed"));
  if (!state.key) fill($("view"), el("p", { class: "empty" }, "This user may not run SCAN, which lists the keys. The console still reads those whose names you know."));
}
const nothing = () => fill($("view"), el("p", { class: "empty" }, "Pick a key to see its value, and everything it used to be."));

const twos = (l) => { const v = []; for (let i = 0; i < l.length; i += 2) v.push([l[i], l[i + 1]]); return v; };
const facts = (l) => Object.fromEntries(twos(l));

/** How each type is read. Those with many entries come a page at a time: `ask` makes the command for the page that starts at `from`,
 *  `take` turns its reply into entries and says where the next page starts (null: there is none), and `count` counts all of them. */
const PAGE = 500;
const scan = (cmd, count, cut) => ({ count, ask: (k, from = "0") => [cmd, k, from, "COUNT", String(PAGE)], take: ([next, l]) => [cut(l), String(next) === "0" ? null : String(next)] });
const range = (cmd, count, cut, ...more) => ({ count, ask: (k, from = "0") => [cmd, k, from, String(Number(from) + PAGE - 1), ...more], take: (l, from = "0") => { const x = cut(l); return [x, x.length < PAGE ? null : String(Number(from) + PAGE)]; } });
const READ = {
  string: { ask: (k) => ["GET", k], count: "STRLEN" },
  "ReJSON-RL": { ask: (k) => ["JSON.GET", k] },
  hash: scan("HSCAN", "HLEN", twos),
  set: scan("SSCAN", "SCARD", (l) => l.map((m) => [m])),
  list: range("LRANGE", "LLEN", (l) => l.map((x) => [x])),
  zset: range("ZRANGE", "ZCARD", twos, "WITHSCORES"),
  stream: { count: "XLEN", ask: (k, from = "+") => ["XREVRANGE", k, from, "-", "COUNT", String(PAGE)], take: (l) => [l, l.length < PAGE ? null : `(${l.at(-1)[0]}`] },
  vectorset: { ask: (k) => ["VINFO", k], count: "VCARD" },
  jobs: { ask: (k) => ["QINFO", k] },
  lock: { ask: (k) => ["LOCKINFO", k] },
  "MBbloom--": { ask: (k) => ["BF.INFO", k] },
  MBbloomCF: { ask: (k) => ["CF.INFO", k] },
  "CMSk-TYPE": { ask: (k) => ["CMS.INFO", k] },
  "TopK-TYPE": { ask: (k) => ["TOPK.LIST", k, "WITHCOUNT"] },
  "TDIS-TYPE": { ask: (k) => ["TDIGEST.INFO", k] },
  "TSDB-TYPE": { count: "TS.INFO", ask: (k, from = "+") => ["TS.REVRANGE", k, "-", from, "COUNT", String(PAGE)], take: (l) => [l, l.length < PAGE || l.at(-1)[0] === 0 ? null : String(l.at(-1)[0] - 1)] },
};

/** Reads one page more of what `got` holds so far. */
async function next_page(got) {
  const how = READ[got.type], [rows, next] = how.take(await got.run(...how.ask(got.key, got.next)), got.next);
  got.next = next; got.pages++;
  // A hash or set that grows between two pages may give an entry twice.
  const fresh = how.ask(got.key)[0].endsWith("SCAN") ? rows.filter(([x]) => !got.seen.has(String(x)) && got.seen.add(String(x))) : rows;
  got.shown += fresh.length;
  return fresh;
}

const STATES = ["ready", "delayed", "active", "dead"];

/** Reads a key of a known type, as it is or as `at` left it: a value, or the first `pages` pages of its entries. */
async function read(key, type, at, pages) {
  const how = READ[type], got = { key, type, pages: 0, shown: 0, seen: new Set(), rows: [], run: (...c) => (at ? run("ASOF", at, ...c) : run(...c)) };
  if (!how) return got;
  if (how.count) { const n = await got.run(how.count, key); got.total = Array.isArray(n) ? facts(n).totalSamples : n; }
  if (how.take) { do got.rows.push(...await next_page(got)); while (got.next !== null && got.pages < pages); return got; }
  got.value = await got.run(...how.ask(key));
  if (type === "jobs") {
    got.value = facts(got.value); got.pages = pages;
    got.total = STATES.reduce((n, s) => n + got.value[s], 0);
    for (const s of STATES) if (got.value[s]) got.rows.push(...(await got.run("QLIST", key, s, "COUNT", String(PAGE * pages))).map(facts));
    got.shown = got.rows.length;
  }
  return got;
}

/** Shows a key as it is, or as it was right after a change: `at` is what ASOF takes for that. */
async function show(name, at, pages = 1) {
  const key = String(name);
  state.key = key; state.at = at || null;
  for (const b of $("list").querySelectorAll("button")) if (b.dataset.key === key) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
  const [kind, ttl, bytes, past] = await all([["TYPE", key], ["PTTL", key], ["MEMORY", "USAGE", key], ["HISTORY", key, "COUNT", "50", "WITHIDS"]]);
  const history = Array.isArray(past) ? past : [];
  let type = "", got = {}, no = barred(kind);
  // What it was then may have been another type.
  if (!no) try { type = String(at ? await run("ASOF", at, "TYPE", key) : kind); got = await read(key, type, at, pages); } catch (e) { no = barred(e); if (!no) throw e; }
  if (state.key !== key || state.at !== (at || null)) return;
  if (type === "none" && !at && !history.length) { state.key = null; nothing(); return; }
  const now = !at, value = got.value, many = got.total ?? null;
  fill($("view"),
    el("div", { class: "top" }, el("h1", {}, key),
      now && !no && type === "string" && !(value && value.raw) ? el("button", { onclick: () => editor(key, String(value), "SET") }, "Edit") : null,
      now && !no && type === "ReJSON-RL" ? el("button", { onclick: () => editor(key, pretty(String(value)), "JSON.SET") }, "Edit") : null,
      now && type && type !== "none" ? el("button", { onclick: safe(async () => { await run("DEL", key); await load_keys(); await show(key); }) }, "Delete") : null),
    el("p", { class: "facts" }, type && el("span", {}, type === "none" ? (at ? "did not exist then" : "deleted") : WORDS[type] || type),
      many !== null ? el("span", {}, type === "string" ? size(many) : `${many.toLocaleString("en-US")} ${type === "jobs" ? "job" : "item"}${many === 1 ? "" : "s"}`) : null,
      now && bytes > 0 ? el("span", {}, `${size(bytes)} in memory`) : null, now && type !== "none" && !(ttl instanceof Error) ? expiry(key, ttl) : null),
    el("div", { class: "split" }, el("div", {}, at ? then_bar(key, at, type) : null, no ? el("p", { class: "none" }, no) : type === "none" ? el("p", { class: "none" }, at ? "There was no such key at this time." : "This key is gone, but its past is still here.") : body(got, now)), past_list(key, history, at, barred(past))));
}

function expiry(key, ttl) {
  const change = (e) => {
    const s = el("input", { type: "number", min: "1", step: "1", "aria-label": "Seconds until it expires", placeholder: "seconds", value: ttl > 0 ? Math.ceil(ttl / 1000) : "" });
    const set = safe(async (forever) => { await (forever ? run("PERSIST", key) : run("EXPIRE", key, s.value)); await show(key); });
    const f = el("form", { class: "expiry", onsubmit: (x) => { x.preventDefault(); if (s.value) set(false); } }, "expires in", s, "s", el("button", {}, "Set"),
      ttl > 0 ? el("button", { type: "button", onclick: () => set(true) }, "Never") : null, el("button", { type: "button", class: "quiet", onclick: () => safe(show)(key) }, "Cancel"));
    f.addEventListener("keydown", (x) => { if (x.key === "Escape") safe(show)(key); });
    e.currentTarget.replaceWith(f); s.focus(); s.select();
  };
  return el(bench.copy ? "span" : "button", bench.copy ? {} : { onclick: change, title: "Change when it expires" }, ttl > 0 ? `expires in ${span(ttl / 1000)}` : "never expires");
}

function pretty(s) { try { return JSON.stringify(JSON.parse(s), null, 2); } catch { return s; } }

function body(got, now) {
  const { key, type, value } = got;
  const again = () => show(key, null, got.pages);
  const act = (...cmd) => safe(async () => { await run(...cmd); await again(); await load_keys(); });
  const gone = (label, ...cmd) => (now ? el("td", { class: "act" }, el("button", { class: "quiet", onclick: act(...cmd), "aria-label": `Remove ${label}` }, "Remove")) : null);
  const form = (names, f) => now && add(names, f, again);
  if (type === "hash") return [form(["field", "value"], (f, v) => run("HSET", key, f, v)), pages(got, ["Field", "Value"], ([f, v]) => [String(f), String(v), gone(f, "HDEL", key, String(f))])];
  if (type === "set") return [form(["member"], (m) => run("SADD", key, m)), pages(got, ["Member"], ([m]) => [String(m), gone(m, "SREM", key, String(m))])];
  if (type === "zset") return [form(["score", "member"], (s, m) => run("ZADD", key, s, m)), pages(got, ["Score", "Member"], ([m, s]) => [String(s), String(m), gone(m, "ZREM", key, String(m))], [0])];
  if (type === "list") return [form(["item"], (x) => run("RPUSH", key, x)), pages(got, ["", "Item"], ([x], i) => [String(i), String(x)], [0])];
  if (type === "stream") return pages(got, ["ID", "Fields"], ([id, f]) => [String(id), twos(f).map((p) => p.join("=")).join("  ")]);
  if (type === "TSDB-TYPE") return pages(got, ["Time", "Value"], ([t, v]) => [clock(t), String(v)], [1]);
  if (type === "jobs") return [
    form(["job"], (x) => run("QPUSH", key, x)),
    el("p", { class: "facts" }, [...STATES, "done"].map((s) => el("span", {}, `${value[s].toLocaleString("en-US")} ${s}`)), now && value.dead ? el("button", { onclick: act("QRETRY", key, "ALL") }, "Retry the dead") : null),
    grid(["State", "Job", "ID", "Tries", "Due in"], got.rows.map((j) => [el("td", { class: "whole" }, String(j.state)), el("td", { class: "wide" }, String(j.body)), el("td", { class: "wide" }, String(j.id)), String(j.tries),
      now && String(j.state) === "dead" ? el("td", { class: "act" }, el("button", { class: "quiet", onclick: act("QRETRY", key, String(j.id)), "aria-label": `Retry ${j.id}` }, "Retry")) : j["due-in"] ? span(j["due-in"] / 1000) : ""]), [3, 4]),
    rest(got, safe(() => show(key, state.at, got.pages + 1)))];
  if (type === "lock") {
    if (!value) return el("p", { class: "none" }, "Nobody holds this lock any more.");
    const l = facts(value);
    return grid(["", ""], [["Held by", String(l.owner)], ["Token", String(l.token)], ["Ends", l.ttl < 0 ? "never" : `in ${span(l.ttl / 1000)}`]]);
  }
  if (Array.isArray(value)) return grid(["", ""], twos(value).map(([a, b]) => [String(a), String(b)]));
  const s = String(value ?? "");
  return el("pre", {}, /^\s*[[{]/.test(s) ? pretty(s) : s);
}

/** Under a table that does not show everything: how much it shows, and a button for more. */
function rest(got, more) {
  if (got.shown >= got.total || got.next === null) return null;
  return el("div", { class: "row rest" }, el("span", { class: "none" }, `${got.shown.toLocaleString("en-US")} of ${got.total.toLocaleString("en-US")}`), el("button", { onclick: more }, "Show more"));
}

/** A table that grows by a page at a time. */
function pages(got, heads, row, nums) {
  const table = grid(heads, got.rows.map(row), nums), box = el("div", {}, table);
  const note = () => rest(got, safe(async () => {
    const from = got.shown, rows = await next_page(got);
    table.querySelector("tbody")?.append(...lines(rows.map((r, i) => row(r, from + i)), nums));
    box.lastChild.remove(); box.append(note() || "");
  }));
  box.append(note() || "");
  return box;
}

function grid(heads, rows, nums = []) {
  if (!rows.length) return el("p", { class: "none" }, "Nothing in here.");
  const cls = (i) => (nums.includes(i) ? "num" : null);
  return el("div", { class: "scroll" }, el("table", {}, heads.some(Boolean) ? el("thead", {}, el("tr", {}, heads.map((x, i) => el("th", { class: cls(i), scope: "col" }, x)), rows[0].length > heads.length && rows[0][heads.length] ? el("th", {}) : null)) : null,
    el("tbody", {}, lines(rows, nums))));
}
const lines = (rows, nums = []) => rows.map((r) => el("tr", {}, r.map((x, i) => (x instanceof Node ? x : x === null ? null : el("td", { class: nums.includes(i) ? "num" : null }, x)))));

function add(names, f, then) {
  const inputs = names.map((n) => el("input", { placeholder: n, "aria-label": `New ${n}`, spellcheck: "false", autocomplete: "off" }));
  return el("form", { class: "add", onsubmit: (e) => { e.preventDefault(); safe(async () => { await f(...inputs.map((i) => i.value)); await then(); })(); } }, inputs, el("button", {}, "Add"));
}

/** Changes have names like `1798666830978-0`. One without a number is the time alone: what it left was there a millisecond later. */
const ms_of = (id) => Number(id.split("-")[0]);
const right_after = (id) => (id.includes("-") ? id : String(ms_of(id) + 1));

function past_list(key, history, at, no) {
  const row = (label, sub, when) => el("li", {}, el("button", { "aria-current": (at || null) === when ? "true" : null, onclick: safe(() => show(key, when)) }, el("time", {}, label), el("span", { class: "did", title: sub }, sub)));
  return el("div", { class: "past" }, el("h2", {}, "Timeline"), el("p", {}, no || (history.length ? "Pick a moment to see what the key was." : bench.copy?.since ? `No changes since ${clock_of(bench.copy.since)}.` : "No changes on record.") + (bench.copy?.since ? ` What was before ${clock_of(bench.copy.since)} is not known.` : "")),
    el("ol", {}, history.length ? row("Now", "as it is", null) : null, history.map(([id, cmd]) => row(clock(ms_of(id)), cmd.map(String).filter((_, i) => i !== 1).join(" ").slice(0, 200), right_after(id)))));
}

function then_bar(key, at, type) {
  return el("div", { class: "then" }, el("span", {}, `As it was at ${clock(ms_of(at) - (at.includes("-") ? 0 : 1))}`),
    el("button", { class: "go", onclick: safe(async () => { await run("REVERT", key, at); await load_keys(); await show(key); }) }, type === "none" ? "Delete it again" : "Bring this back"), el("button", { onclick: safe(() => show(key)) }, "Back to now"));
}

function editor(key, value, verb = "SET") {
  const name = key === null ? el("input", { placeholder: "name", "aria-label": "Name of the key", spellcheck: "false", autocomplete: "off" }) : null;
  const area = el("textarea", { "aria-label": "Value", spellcheck: "false" }); area.value = value;
  const save = safe(async () => {
    const k = key === null ? name.value : key;
    if (!k) throw new Error("Give the key a name.");
    if (verb === "JSON.SET") await run("JSON.SET", k, "$", area.value); else await run("SET", k, area.value, ...(key === null ? [] : ["KEEPTTL"]));
    await load_keys(); await show(k);
  });
  fill($("view"), el("div", { class: "top" }, el("h1", {}, key === null ? "New key" : key)), name ? el("div", { class: "add" }, name) : null, area,
    el("div", { class: "row" }, el("button", { class: "go", onclick: save }, "Save"), el("button", { onclick: safe(async () => { if (key === null) { state.key = null; nothing(); } else await show(key); }) }, "Cancel")));
  (name || area).focus();
}

// ---- console ----

/** Splits a line the way redis-cli does. */
function split(line) {
  const out = []; let cur = "", on = false, q = "";
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (q) {
      if (c === "\\" && q === '"' && i + 1 < line.length) { const n = line[++i]; cur += n === "n" ? "\n" : n === "t" ? "\t" : n === "r" ? "\r" : n; }
      else if (c === q) q = ""; else cur += c;
    } else if (c === '"' || c === "'") { q = c; on = true; } else if (/\s/.test(c)) { if (on) out.push(cur); cur = ""; on = false; } else { cur += c; on = true; }
  }
  if (q) throw new Error("A quote is not closed.");
  if (on) out.push(cur);
  return out;
}

function lay(x, pad = "") {
  if (x === null) return "(nil)";
  if (x instanceof Error) return `(error) ${x.message}`;
  if (typeof x === "number" || typeof x === "bigint") return `(integer) ${x}`;
  if (Array.isArray(x)) return x.length ? x.map((y, i) => { const n = `${i + 1}) `; return (i ? pad : "") + n + lay(y, pad + " ".repeat(n.length)); }).join("\n") : "(empty)";
  const s = String(x);
  return pad || /^\s|\s$|^$/.test(s) ? JSON.stringify(s) : s;
}

/** A value from an answer to SQL, written like `bloodkv sql` writes it. Inside of another one, a text that could be taken for something else has quotes. */
function as_text(x, inside) {
  if (x === null) return "NULL";
  if (Array.isArray(x)) return `[${x.map((y) => as_text(y, true)).join(", ")}]`;
  if (x instanceof Map) return `{${[...x].map(([k, v]) => `${quoted(k)}: ${as_text(v, true)}`).join(", ")}}`;
  const s = String(x);
  return inside && (/^$|^\s|\s$|["'(),:=[\\\]{}]/.test(s) || /^null$/i.test(s)) ? quoted(s) : s;
}
const quoted = (s) => `'${s.replace(/['\\]/g, "\\$&")}'`;

const ROWS = 40;
/** The answer to a question in SQL as a table. Rows are only unpacked once they are shown. */
function sheet({ heads, types, rows }) {
  if (!heads.length) return el("div", {}, "OK");
  const value = (x) => as_text(open_up(x));
  // A plan has lines of its own.
  if (heads.join() === "explain_key,explain_value") return el("div", {}, rows.map((r) => value(r[1]).trimEnd()).join("\n"));
  const side = types.map((t) => (is_number(t) ? "num" : null)), body = el("tbody"), note = el("div", { class: "row rest" });
  let n = 0;
  const more = (k) => {
    body.append(...rows.slice(n, n + k).map((r) => el("tr", {}, r.map((x, i) => el("td", { class: side[i] }, el("div", { class: x === null ? "null" : null }, cut(value(x), 1000)))))));
    n = Math.min(n + k, rows.length);
    const all = rows.length.toLocaleString("en-US"), left = rows.length - n;
    fill(note, el("span", { class: "none" }, left ? `${n.toLocaleString("en-US")} of ${all} rows, ${left.toLocaleString("en-US")} more` : `${all} rows`), left ? el("button", { onclick: () => more(PAGE) }, "Show more") : null);
  };
  more(ROWS);
  return [el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, heads.map((h, i) => el("th", { class: side[i], scope: "col", title: types[i] }, el("div", {}, h), el("small", {}, cut(types[i].toLowerCase(), 40)))))), body)), rows.length === 1 ? null : note];
}

/** What there is to know about the commands, once somebody wants to. */
async function learn() {
  if (state.words.size) return;
  const docs = read_docs(await run("COMMAND", "DOCS"));
  state.topics = [...new Set(docs.map(([, d]) => d.group))];
  state.words = new Map(docs.sort((a, b) => (a[0] < b[0] ? -1 : 1)));
}
const read_docs = (l) => twos(l).map(([name, d]) => [String(name).toUpperCase(), Object.fromEntries(twos(d.map(String)))]);

/** HELP as `bloodkv cli` has it: all commands by topic, or what one of them takes and does. */
async function help(name, sub) {
  try { await learn(); } catch (e) { throw new Error(barred(e) ? `No help here: ${barred(e)}` : e.message); }
  if (!name) return state.topics.map((t) => el("div", {}, el("b", {}, t), el("div", { class: "names" }, [...state.words].filter(([, d]) => d.group === t).map(([w]) => w).join("  "))));
  if (!state.words.has(name)) return el("div", {}, `There is no command called ${name}.`);
  // The page without a server knows of no parts.
  const parts = await run("COMMAND", "LIST", "FILTERBY", "PATTERN", `${name}|*`).then((l) => (l.length ? run("COMMAND", "DOCS", ...l.map(String).sort()) : l)).then(read_docs).catch(() => []);
  const all = [[name, state.words.get(name)], ...parts.map(([w, d]) => [w.replace("|", " "), d])], one = all.filter(([w]) => w === `${name} ${sub}`);
  return (one.length ? one : all).map(([w, d]) => el("div", {}, el("b", {}, w), ` ${d.syntax}`, el("div", { class: "names hint" }, d.summary)));
}

/** What the console shows for a command. */
async function answer(cmd) {
  if (/^(help|\?)$/i.test(cmd[0])) return help(...cmd.slice(1).map((w) => w.toUpperCase()));
  // What stands behind a # is sent nowhere. The page without a server tells by it what was typed from what the page itself asks.
  const { error, result: r } = await post("/#console", cmd, exact);
  if (error !== undefined) throw new Error(/^select$/i.test(cmd[0]) && /needs a connection that lasts/.test(error) ? `SELECT does nothing here: the console uses the database chosen at the top of the page, now ${state.db}` : error);
  if (!r || typeof r !== "object" || Array.isArray(r)) return el("div", {}, lay(r === "OK" ? r : open_up(r)));
  const { columns, types, rows } = Object.fromEntries(Object.entries(r).map(([k, v]) => [text(k), v]));
  return sheet({ heads: columns.map((x) => String(text(x))), types: types.map((x) => String(text(x))), rows });
}

const past = JSON.parse(kept("lines") || "[]"); let place = past.length;

async function submit(line) {
  const out = $("out");
  out.append(el("div", { class: "q" }, line));
  past.push(line); if (past.length > 200) past.shift(); place = past.length;
  keep("lines", JSON.stringify(past));
  try { out.append(...[await answer(split(line))].flat().filter(Boolean)); } catch (e) { if (e instanceof Locked) return trouble(e); out.append(el("div", { class: "bad" }, `(error) ${e.message}`)); }
  out.scrollTop = out.scrollHeight;
}

async function open_console() {
  if (!$("out").children.length) $("out").append(el("div", { class: "hint" }, "Any command works here. Try ", el("code", {}, "SET hello world"), ", ", el("code", {}, "HISTORY hello"), " or ", el("code", {}, "ASOF -1m GET hello"), ". ", el("code", {}, "HELP"), " lists them all."));
  $("line").focus();
  if (!state.words.size) {
    try { await learn(); } catch (e) { state.mute = barred(e); }
    hint();
  }
}

/** Under the line: the commands that start like this one, and once one is named, what it takes and does. */
function hint() {
  if (!state.words.size && state.mute) { fill($("hints"), el("li", { class: "usage" }, el("p", {}, `No hints here: ${state.mute}`))); return; }
  const line = $("line").value.trimStart(), w = line.toUpperCase(), first = w.split(/\s/)[0];
  const doc = state.words.get(first);
  if (doc && /\s/.test(w)) {
    fill($("hints"), el("li", { class: "usage" }, el("p", {}, el("b", {}, first), " ", doc.syntax), el("p", {}, doc.summary)));
    return;
  }
  const list = !w || /\s/.test(w) ? [] : [...state.words.keys()].filter((x) => x.startsWith(w)).slice(0, 14);
  fill($("hints"), list.map((x) => el("li", {}, el("button", { type: "button", onclick: () => { $("line").value = x + " "; hint(); $("line").focus(); } }, x))));
}

// ---- activity ----

const samples = [];
const CHARTS = [["Commands per second", "ops", short], ["Memory", "mem", size], ["Sent per second", "out", size], ["Clients", "clients", short]];

function read_info(t) {
  const o = {};
  for (const l of String(t).split("\r\n")) { const i = l.indexOf(":"); if (i > 0 && l[0] !== "#") o[l.slice(0, i)] = l.slice(i + 1); }
  return o;
}
const parts = (s) => Object.fromEntries(s.split(",").map((x) => x.split("=")));

/** What this user may not run, and what the server said to it. Asked anew when one goes to another part of the page, not every second: each refusal is noted in the ACL LOG. */
const closed = new Map();
async function ask_open(...cmds) {
  const left = cmds.filter(([c]) => !closed.has(c)), got = await all(left);
  left.forEach(([c], i) => { if (barred(got[i])) closed.set(c, got[i]); });
  return cmds.map((c) => closed.get(c[0]) || got[left.indexOf(c)]);
}

let last = null;
function show_info(info, deep) {
  const i = read_info(info), t = Date.now();
  show_origin(i);
  const n = Number(i.total_commands_processed), out = Number(i.total_net_output_bytes);
  let keys = 0; for (const [k, v] of Object.entries(i)) if (/^db\d+$/.test(k)) keys += Number(parts(v).keys);
  const gap = last ? (t - last.t) / 1000 : 0;
  if (gap > 0.2 && n >= last.n) samples.push({ t, ops: (n - last.n) / gap, mem: Number(i.used_memory), out: (out - last.out) / gap, clients: Number(i.connected_clients) });
  if (samples.length > 300) samples.shift();
  last = { t, n, out };
  const s = samples.at(-1);
  if (s) $("p-ops").textContent = short(s.ops);
  $("p-mem").textContent = size(Number(i.used_memory)); $("p-keys").textContent = short(keys); $("p-clients").textContent = short(Number(i.connected_clients));
  if (!deep) return;
  $("server").textContent = `BloodKV ${i.bloodkv_version} on ${location.host}, up ${span(Number(i.uptime_in_seconds))}, ${i.threads} threads over ${i.multiplexing_api}`;
  draw();
  const cmds = Object.entries(i).filter(([k]) => k.startsWith("cmdstat_")).map(([k, v]) => [k.slice(8).replace("|", " ").toUpperCase(), parts(v)]).sort((a, b) => b[1].calls - a[1].calls).slice(0, 12);
  fill($("commands"), grid(["Command", "Calls", "Average", "Failed"], cmds.map(([k, v]) => [k, short(Number(v.calls)), `${Number(v.usec_per_call).toFixed(1)} µs`, short(Number(v.failed_calls))]), [1, 2, 3]));
}

async function beat() {
  if (document.hidden) return;
  const deep = !$("activity").hidden;
  const [info, slow, clients] = await ask_open(...(deep ? [["INFO", "everything"], ["SLOWLOG", "GET", "12"], ["CLIENT", "LIST"]] : [["INFO"]]));
  const no = barred(info);
  if (info instanceof Error && !no) throw info;
  if (woe || no || /_status:err/.test(info)) await hear(...await ask_open(["PING"]));
  $("pulse").title = no;
  if (no) for (const x of $("pulse").querySelectorAll("dd")) x.textContent = "–"; else show_info(info, deep);
  if (!deep) return;
  if (no) { $("server").textContent = location.host; draw(); fill($("commands"), el("p", { class: "none" }, no)); }
  fill($("slow"), Array.isArray(slow) && slow.length ? grid(["When", "Took", "Command"], slow.map((x) => [clock(x[1] * 1000).replace(/\.\d+$/, ""), `${(x[2] / 1000).toFixed(1)} ms`, x[3].map(String).join(" ").slice(0, 120)]), [1]) : el("p", { class: "none" }, barred(slow) || "None so far."));
  if (barred(clients)) return fill($("clients"), el("p", { class: "none" }, barred(clients)));
  const list = clients instanceof Error ? [] : String(clients).trim().split("\n").map((l) => Object.fromEntries(l.split(" ").map((x) => { const j = x.indexOf("="); return [x.slice(0, j), x.slice(j + 1)]; })));
  fill($("clients"), grid(["Address", "Name", "User", "Library", "Last command", "Connected for", "Idle for"], list.slice(0, 50).map((c) => [c.addr, c.name || "–", c.user, c["lib-name"] || "–", c.cmd, span(Number(c.age)), span(Number(c.idle))]), [5, 6]));
}

const svg = (tag, props, ...kids) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(props)) e.setAttribute(k, v); e.append(...kids); return e; };
/** A round number at or above the highest value. */
const ceiling = (x, bytes) => { if (x <= 4) return 4; const b = bytes ? 1024 ** Math.floor(Math.log(x) / Math.log(1024)) : 1, p = 10 ** Math.floor(Math.log10(x / b)); for (const m of [1, 2, 4, 5, 8, 10]) if (m * p * b >= x) return m * p * b; return x; };

function draw() {
  const no = barred(closed.get("INFO")), as_table = $("as-table").checked && !no;
  $("charts").hidden = as_table; $("samples").hidden = !as_table;
  if (as_table) { fill($("samples"), el("h2", {}, "The last 20 seconds"), grid(["Time", ...CHARTS.map((c) => c[0])], samples.slice(-20).reverse().map((s) => [clock(s.t).replace(/\.\d+$/, ""), ...CHARTS.map(([, k, f]) => f(s[k]))]), [1, 2, 3, 4])); return; }
  if (no) { fill($("charts"), el("p", { class: "none" }, no)); return; }
  if (samples.length < 2) { fill($("charts"), el("p", { class: "none" }, "Gathering the first seconds…")); return; }
  const wide = $("charts").clientWidth, cols = Math.min(CHARTS.length, Math.max(1, Math.floor((wide + 14) / 264)));
  const W = Math.max(200, Math.floor((wide + 14) / cols) - 14 - 34), H = 120, L = 46, B = 100, T = 10;
  const t1 = samples.at(-1).t, t0 = Math.min(samples[0].t, t1 - 60000);
  fill($("charts"), CHARTS.map(([title, k, f]) => {
    const top = ceiling(Math.max(...samples.map((s) => s[k])) * 1.05, f === size);
    const x = (t) => L + ((t - t0) / (t1 - t0)) * (W - L - 8), y = (v) => B - (v / top) * (B - T);
    const line = samples.map((s) => `${x(s.t).toFixed(1)} ${y(s[k]).toFixed(1)}`).join("L");
    const hair = svg("line", { class: "hair", y1: T, y2: B, visibility: "hidden" }), dot = svg("circle", { class: "dot", r: 4.5, cx: x(t1), cy: y(samples.at(-1)[k]) });
    const plot = svg("svg", { class: "plot", viewBox: `0 0 ${W} ${H}`, role: "img", tabindex: "0", "aria-label": `${title}, now ${f(samples.at(-1)[k])}` },
      ...[0, 0.5, 1].flatMap((p) => { const t = svg("text", { x: L - 6, y: y(top * p) + 3, "text-anchor": "end" }); t.textContent = f(top * p); return [svg("line", { class: "grid", x1: L, x2: W - 8, y1: y(top * p), y2: y(top * p) }), t]; }),
      ...[[L, "start", span((t1 - t0) / 1000) + " ago"], [W - 8, "end", "now"]].map(([a, b, c]) => { const t = svg("text", { x: a, y: H - 4, "text-anchor": b }); t.textContent = c; return t; }),
      svg("path", { class: "area", d: `M${x(samples[0].t).toFixed(1)} ${B}L${line}L${x(t1).toFixed(1)} ${B}Z` }), svg("path", { class: "line", d: `M${line}` }), hair, dot);
    let at = samples.length - 1;
    const point = (i, cx, cy) => { const s = samples[i]; if (!s) return; at = i; const a = x(s.t); hair.setAttribute("x1", a); hair.setAttribute("x2", a); hair.setAttribute("visibility", "visible"); dot.setAttribute("cx", a); dot.setAttribute("cy", y(s[k])); tip(cx, cy, f(s[k]), clock(s.t).replace(/\.\d+$/, "")); };
    const rest = () => { hair.setAttribute("visibility", "hidden"); dot.setAttribute("cx", x(samples.at(-1).t)); dot.setAttribute("cy", y(samples.at(-1)[k])); $("tip").hidden = true; };
    plot.addEventListener("pointermove", (e) => { const r = plot.getBoundingClientRect(), t = t0 + (((e.clientX - r.left) / r.width) * W - L) / (W - L - 8) * (t1 - t0); let b = 0; samples.forEach((s, i) => { if (Math.abs(s.t - t) < Math.abs(samples[b].t - t)) b = i; }); point(b, e.clientX, r.top); });
    plot.addEventListener("pointerleave", rest); plot.addEventListener("blur", rest);
    plot.addEventListener("keydown", (e) => { const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (!d) return; e.preventDefault(); const i = Math.max(0, Math.min(samples.length - 1, at + d)), r = plot.getBoundingClientRect(); point(i, r.left + (x(samples[i].t) / W) * r.width, r.top); });
    return el("figure", {}, el("figcaption", {}, title), el("strong", {}, f(samples.at(-1)[k])), plot);
  }));
}
function tip(x, y, value, when) { const t = $("tip"); fill(t, el("b", {}, value), el("span", {}, when)); t.hidden = false; const w = t.offsetWidth; t.style.left = Math.max(8, Math.min(innerWidth - w - 8, x - w / 2)) + "px"; t.style.top = y - 30 + "px"; }

// ---- getting around ----

function ask_in(why) {
  // Whoever comes in may be another user.
  state.dbs = 0; woe = ""; trouble(null);
  for (const s of document.querySelectorAll("main > section")) s.hidden = true;
  $("login").hidden = false; $("wrong").textContent = why.replace(/^WRONGPASS /, "").replace(/^./, (c) => c.toUpperCase()); $("pass").value = ""; $("pass").focus();
}

/** What a link brings along: a question (`ask`, or packed as `sql`), a `file` of the server, and the password that `bloodkv open` made up.
 *  All of it stands behind the #, so it is sent nowhere, and it leaves the address at once. */
let brought = null;
function arrive() {
  if (!/^#(ask|sql|file|key)=/.test(location.hash)) return;
  const x = new URLSearchParams(location.hash.slice(1).replaceAll("+", "%2B"));
  history.replaceState(null, "", "#sql");
  if (x.get("db")) { state.db = Number(x.get("db")) || 0; keep("db", state.db); }
  if (x.get("key")) { state.auth = "Basic " + btoa("default:" + x.get("key")); keep("auth", state.auth); }
  brought = x;
}

const go = safe(async () => {
  arrive(); closed.clear();
  const at = ["keys", "sql", "console", "activity"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "keys";
  if (!state.dbs) {
    const first = () => all([["PING"], ["CONFIG", "GET", "databases"]]);
    // There may be fewer databases than at the last visit.
    const [i, d] = await first().catch((e) => { if (!state.db || !/ databases$/.test(e.message)) throw e; state.db = 0; return first(); });
    hear(i);
    state.dbs = d instanceof Error ? 16 : Number(d[1]);
    $("db").title = barred(d) && `${barred(d)} There may be more databases than these, or fewer.`;
    fill($("db"), Array.from({ length: state.dbs }, (_, n) => el("option", { value: String(n) }, String(n)))); $("db").value = String(state.db);
  }
  $("login").hidden = true; $("leave").hidden = !state.auth;
  for (const s of document.querySelectorAll("main > section")) s.hidden = s.id !== at;
  for (const a of document.querySelectorAll("nav a")) if (a.hash === "#" + at) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  if (at === "keys") { if (!state.key) nothing(); await load_keys(); }
  if (at === "sql") { await open_bench(); if (brought) { const x = brought; brought = null; await unpack_link(x); } }
  if (at === "console") await open_console();
  await beat();
});

$("login").addEventListener("submit", (e) => {
  e.preventDefault();
  const bytes = new TextEncoder().encode(`${$("user").value || "default"}:${$("pass").value}`);
  state.auth = "Basic " + btoa(String.fromCharCode(...bytes)); keep("auth", state.auth); go();
});
$("leave").addEventListener("click", () => { try { sessionStorage.clear(); localStorage.removeItem("bloodkv.tabs"); localStorage.removeItem("bloodkv.past"); localStorage.removeItem("bloodkv.kinds"); } catch { } location.reload(); });
$("db").addEventListener("change", () => { state.db = Number($("db").value); keep("db", state.db); state.key = null; nothing(); fill($("list")); fill($("list-note")); go(); });
let soon; $("pattern").addEventListener("input", () => { clearTimeout(soon); soon = setTimeout(safe(() => load_keys()), 200); });
$("find").addEventListener("submit", (e) => { e.preventDefault(); safe(() => load_keys())(); });
$("new").addEventListener("click", () => editor(null, ""));
$("ask").addEventListener("submit", (e) => { e.preventDefault(); const l = $("line").value.trim(); if (l) { $("line").value = ""; hint(); submit(l); } });
$("line").addEventListener("input", hint);
$("line").addEventListener("keydown", (e) => {
  if (e.key === "Tab" && !e.shiftKey && $("hints").querySelector("button")) { e.preventDefault(); $("hints").querySelector("button").click(); }
  const d = { ArrowUp: -1, ArrowDown: 1 }[e.key]; if (!d) return;
  e.preventDefault(); place = Math.max(0, Math.min(past.length, place + d)); $("line").value = past[place] || ""; hint();
});
$("as-table").addEventListener("change", draw);
addEventListener("hashchange", go);
let busy = false;
setInterval(async () => { if (busy || !$("login").hidden || !state.dbs) return; busy = true; try { await beat(); if ($("trouble").textContent === "The server does not answer.") trouble(null); } catch (e) { trouble(e); } busy = false; }, 1000);
addEventListener("DOMContentLoaded", go);
