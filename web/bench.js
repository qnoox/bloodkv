"use strict";
// The workbench: questions in SQL about dropped files, tables and the keys of this server, or of this page where there is none.

const bench = { alone: self.BLOODKV_ALONE, tabs: [], at: 0, wait: new Map(), no: 0, files: new Map(), tables: [], keys: [], cols: new Map(), past: [], busy: false, open: new Set(["files", "there", "tables", "keys"]) };
/** What should still be there tomorrow. */
const stored = (k, or) => { try { return JSON.parse(localStorage.getItem("bloodkv." + k)) ?? or; } catch { return or; } };
const store = (k, v) => { try { localStorage.setItem("bloodkv." + k, JSON.stringify(v)); } catch { } };

// ---- the engine, in a worker ----

function engine() {
  if (bench.ready) return bench.ready;
  bench.flag = self.crossOriginIsolated ? new SharedArrayBuffer(4) : null;
  const w = bench.worker = new Worker("engine.js");
  w.onmessage = ({ data: { id, v, e, dead } }) => {
    const p = bench.wait.get(id); bench.wait.delete(id);
    if (dead) restart();
    if (e !== undefined) p?.no(new Error(e)); else p?.yes(v);
  };
  w.onerror = () => restart();
  bench.ready = send("start", { module: "sql.lz", flag: bench.flag, port: bench.alone && self.BLOODKV_KEYS() }).then(() => Promise.all([send("server", where()), bench.files.size && send("files", { add: [...bench.files] })]));
  bench.ready.catch(() => { bench.ready = null; });
  return bench.ready;
}
function send(what, x) { return new Promise((yes, no) => { const id = ++bench.no; bench.wait.set(id, { yes, no }); bench.worker.postMessage({ id, what, x }, x?.port ? [x.port] : []); }); }
const call = async (what, x) => { await engine(); return send(what, x); };
/** After a crash, or when nothing else stops it. Tables that were made in here are lost. */
function restart(why = "The engine was started again. Tables that were made in this page are gone.") {
  bench.worker?.terminate(); bench.ready = null;
  for (const p of bench.wait.values()) p.no(new Error(why));
  bench.wait.clear();
}
const where = () => (bench.alone ? null : { url: "/sql", headers: { "X-DB": String(state.db), ...(state.auth ? { Authorization: state.auth } : {}) } });
const sql = (query, more = {}) => { const no = not_known(more.as_of, ...[...query.matchAll(AS_OF)].map((m) => m[1])); return no ? Promise.reject(new Error(no)) : call("ask", { query, rows: 10000, ...more }); };
const name_of = (x) => (/^[a-z_][a-z0-9_]*$/.test(x) && !WORDS_SQL.has(x) ? x : '"' + x.replaceAll('"', '""') + '"');
const quote = (x) => "'" + String(x).replaceAll("'", "''") + "'";

// ---- words ----

const WORDS_SQL = new Set("all alter analyze and anti any as asc asof at attach begin between by call cascade case cast checkpoint column columns commit copy create cross cube current database databases default delete desc describe detach distinct drop else end escape except exclude exists explain extract false filter first following for from full glob group grouping having if ignore ilike in index inner insert install intersect interval into is join json last lateral left like limit macro map materialized natural not null nulls offset on only or order outer over partition pivot positional preceding primary qualify range recursive rename replace respect right rollback rollup row rows sample schema select semi set sets show similar struct summarize table tables tablesample temp temporary then ties to transaction true try_cast truncate unbounded union unique unnest unpivot update use using values view when where window with within".split(" "));
const CALLS = "abs any_value approx_count_distinct arg_max arg_min avg bool_and bool_or ceil coalesce concat concat_ws contains corr count count_if cume_dist current_date date_add date_diff date_part date_trunc day dayname dense_rank ends_with epoch epoch_ms first_value flatten floor format generate_series greatest hour if ifnull lag last_value lead least len length list list_contains list_filter list_sort list_transform lower lpad ltrim max md5 median min minute mode month monthname ntile now nullif position quantile_cont range rank regexp_extract regexp_matches regexp_replace repeat replace reverse round row_number rtrim split split_part sqrt starts_with stddev strftime string_agg strptime substring sum trim trunc unnest upper variance week weekday year read_csv read_json read_parquet read_xlsx keys hashes strings json zset stream series set fields sheets glob".split(" ");
const KEY_CALLS = { hash: "hashes", string: "strings", list: "list", set: "set", zset: "zset", stream: "stream", "ReJSON-RL": "json", "TSDB-TYPE": "series" };
const TOKEN = /(--[^\n]*|\/\*[\s\S]*?(?:\*\/|$))|('(?:[^']|'')*'?)|("(?:[^"]|"")*"?)|(\b\d[\d_]*(?:\.\d+)?(?:e[+-]?\d+)?\b)|([A-Za-z_][\w]*)(\s*\()?/gi;

/** Text with its parts in colour. */
function dyed(t) {
  if (t.length > 60000) return [t];
  const v = []; let at = 0;
  for (const x of t.matchAll(TOKEN)) {
    if (x.index > at) v.push(t.slice(at, x.index));
    const kind = x[1] ? "c" : x[2] ? "s" : x[3] ? "q" : x[4] ? "n" : WORDS_SQL.has(x[5].toLowerCase()) ? "w" : x[6] ? "f" : null;
    const word = x[5] ?? x[0];
    v.push(kind ? el("i", { class: "t-" + kind }, word) : word);
    if (x[5]) v.push(x[0].slice(word.length));
    at = x.index + x[0].length;
  }
  v.push(t.slice(at) + "\n");
  return v;
}

// ---- the editor ----

const tab = () => bench.tabs[bench.at];
const save_tabs = () => store("tabs", { at: bench.at, v: bench.tabs.map(({ name, text, board, flat, kinds }) => ({ name, text, ...(board ? { board } : {}), ...(flat ? { flat } : {}), ...(kinds ? { kinds } : {}) })) });
function add_tab(text = "", name) {
  const now = tab();
  // An empty one is used up first.
  if (now && !now.text.trim() && !now.got && !now.board && !now.kinds) { now.text = text; if (name) now.name = name; } else { bench.tabs.push({ name: name || next_name(), text }); bench.at = bench.tabs.length - 1; }
  save_tabs(); show_tab();
}
const next_name = () => { let n = 1; while (bench.tabs.some((t) => t.name === "Query " + n)) n++; return "Query " + n; };
function show_tab() {
  fill($("b-tabs"), bench.tabs.map((t, i) => el("span", { class: "tab", "aria-current": i === bench.at ? "true" : null },
    el("button", { class: "pick", title: "Double click to rename", onclick: () => { bench.at = i; save_tabs(); show_tab(); }, ondblclick: () => { const n = prompt("Name", t.name); if (n) { t.name = n; save_tabs(); show_tab(); } } }, t.name),
    el("button", { class: "shut", "aria-label": "Close " + t.name, onclick: () => shut_tab(i) }, "×"))),
    el("button", { class: "quiet", "aria-label": "New query", onclick: () => { bench.tabs.push({ name: next_name(), text: "" }); bench.at = bench.tabs.length - 1; save_tabs(); show_tab(); $("b-text").focus(); } }, "+"),
    el("button", { class: "quiet", title: "SQL, words and charts, one below the other", onclick: () => new_note() }, "+ Notebook"));
  const b = !!tab().board, n = is_note(tab()), k = !!tab().kinds;
  for (const x of ["b-code", "b-grip", "b-bar", "b-got"]) $(x).hidden = b || n || k;
  $("b-board").hidden = !b; $("b-note").hidden = !n; $("b-kinds").hidden = !k; clearTimeout(kinds_wait); board_turn++; clearTimeout(board_wait);
  if (b) return show_board();
  if (n) return show_note();
  if (k) return show_kinds();
  $("b-cells").hidden = !MARK.test(tab().text);
  $("b-text").value = tab().text; paint(); show_got(); pin_list();
}
function shut_tab(i) {
  bench.tabs.splice(i, 1);
  if (!bench.tabs.length) bench.tabs.push({ name: "Query 1", text: "" });
  bench.at = Math.min(bench.at > i ? bench.at - 1 : bench.at, bench.tabs.length - 1); save_tabs(); show_tab();
}
function paint() {
  const t = $("b-text").value;
  fill($("b-dye"), dyed(t));
  const n = t.split("\n").length; if ($("b-lines").childElementCount !== n) fill($("b-lines"), Array.from({ length: n }, (_, i) => el("li", {}, String(i + 1))));
  follow();
}
const follow = () => { const a = $("b-text"); $("b-dye").style.transform = `translate(${-a.scrollLeft}px, ${-a.scrollTop}px)`; $("b-lines").style.transform = `translateY(${-a.scrollTop}px)`; };
function type_in(text, from, to) {
  const a = $("b-text"); a.focus(); if (from !== undefined) a.setSelectionRange(from, to);
  // The browser's own way keeps its undo.
  if (!document.execCommand("insertText", false, text)) { a.setRangeText(text, a.selectionStart, a.selectionEnd, "end"); a.dispatchEvent(new Event("input")); }
}

// ---- what could come next ----

let picks = [], pick = 0, pick_from = 0;
function suggest(force) {
  const a = $("b-text"), at = a.selectionStart, before = a.value.slice(0, at);
  if (at !== a.selectionEnd) return hide_picks();
  // In quotes: files.
  const q = before.match(/(?:from|join|\()\s*'([^'\n]*)$/i), w = before.match(/[\w.]*$/)[0];
  if (q) { pick_from = at - q[1].length; picks = [...bench.files.keys()].filter((f) => f.toLowerCase().includes(q[1].toLowerCase())).map((f) => ({ t: f + "'", what: "file" })); }
  else if (w || force) {
    const l = w.toLowerCase(), last = l.split(".").at(-1), v = [];
    pick_from = at - last.length;
    const add = (list, what, end = "") => { for (const x of list) if (x.toLowerCase().startsWith(last) && x.toLowerCase() !== last && !v.some((y) => y.t === x + end)) v.push({ t: x + end, what }); };
    const used = a.value.toLowerCase();
    add([...bench.cols].filter(([k]) => used.includes(k.toLowerCase())).flatMap(([, c]) => c.map((x) => name_of(x.name))), "column");
    if (!l.includes(".")) {
      add(bench.tables.map((t) => name_of(t.name)), "table");
      if (/\b(from|join)\s+\w*$/i.test(before)) { add(["hashes('", "strings('", "json('", "keys()", "zset('", "list('", "set('", "stream('", "series('"], "keys"); }
      add([...WORDS_SQL], "word"); add(CALLS, "function", "(");
    }
    picks = v;
  } else picks = [];
  picks = picks.slice(0, 9); pick = 0;
  if (!picks.length) return hide_picks();
  const line = before.split("\n"), row = line.length - 1, col = line[row].replaceAll("\t", "  ").length - (at - pick_from), box = $("b-picks"), step = $("b-ch").getBoundingClientRect().width / 10;
  fill(box, picks.map((p, i) => el("li", { role: "option", id: "pick-" + i, "aria-selected": String(i === pick), onpointerdown: (e) => { e.preventDefault(); pick = i; accept(); } }, el("b", {}, p.t), el("span", {}, p.what))));
  box.style.left = 52 + col * step - a.scrollLeft + "px"; box.style.top = 12 + (row + 1) * 20 - a.scrollTop + "px"; box.hidden = false;
}
const hide_picks = () => { $("b-picks").hidden = true; picks = []; };
function accept() { const p = picks[pick]; hide_picks(); type_in(p.t, pick_from, $("b-text").selectionStart); }

// ---- asking ----

/** The statements to run: what is selected, everything, or the one the cursor stands in. */
async function chosen(all) {
  const a = $("b-text"), t = a.value;
  if (!t.trim()) return [];
  if (a.selectionStart !== a.selectionEnd) return (await cut_up(t.slice(a.selectionStart, a.selectionEnd)));
  const v = await call("split", { text: t });
  if (all) return v.map(([x, y]) => t.slice(x, y).trim());
  const at = a.selectionStart, hit = v.find(([, y]) => at <= y + 1) || v.at(-1);
  return hit ? [t.slice(...hit).trim()] : [];
}
/** Runs them. Where there are none, a line says what to do. */
const NONE = "Write a question first";
async function run_chosen(all) {
  const v = await chosen(all);
  if (v.length || bench.busy) return ask_all(v);
  $("b-state").textContent = NONE + ($("b-got").querySelector(".hello") ? ", or pick an example below." : ".");
}
const cut_up = async (t) => (await call("split", { text: t })).map(([x, y]) => t.slice(x, y).trim());

/** The text laid out nicely: what is selected, or all of it. */
async function tidy_up() {
  const a = $("b-text"), some = a.selectionStart !== a.selectionEnd, from = some ? a.selectionStart : 0, to = some ? a.selectionEnd : a.value.length;
  const old = a.value.slice(from, to), v = (await call("pretty", { text: old })).replace(/\n$/, "");
  if (v !== old && a.value.slice(from, to) === old) { type_in(v, from, to); hide_picks(); }
}

let peek_wait, peeks = 0;
const READS = /^(?:\s|--[^\n]*\n|\/\*[\s\S]*?\*\/)*\(*(?:select|from|with|values|describe|summarize|show|pivot|unpivot)\b/i;
/** The first rows of the statement at the cursor, while it is typed. Only what reads, only what is in this page, and only for half a second. */
function peek() {
  clearTimeout(peek_wait);
  if (!$("b-live").checked) return;
  peek_wait = setTimeout(async () => {
    if (bench.busy) return;
    const mine = tab(), no = ++peeks, out = () => no !== peeks || tab() !== mine || bench.busy;
    try {
      const [q] = await chosen(false);
      if (!q || !READS.test(q) || out()) return;
      const from = performance.now(), r = await sql(`FROM (\n${q}\n) LIMIT 200`, { rows: 200, ms: 500, here: true });
      if (out() || !r.columns) return;
      mine.got = { ...r, query: q, ms: performance.now() - from, look: mine.got?.look || "rows", plot: null, sort: null, only: {}, peek: true };
      show_got();
    } catch (e) { if (!out()) $("b-state").textContent = $("b-state").title = e.message.split("\n")[0]; }
  }, 400);
}

async function ask_all(list) {
  clearTimeout(peek_wait);
  if (bench.busy || !list.length) return;
  const mine = tab(); bench.busy = true; $("b-run").hidden = true; $("b-stop").hidden = false; $("b-state").textContent = "Running…";
  const from = performance.now();
  try {
    if (bench.flag) Atomics.store(new Int32Array(bench.flag), 0, 0);
    for (const query of list) {
      const start = performance.now(), then = $("b-then").value, r = await sql(query, then ? { as_of: then } : {});
      const ms = performance.now() - start;
      if (r.columns) mine.got = { ...r, query, ms, then, look: is_plan(r) ? "plan" : mine.got?.look === "plot" ? "plot" : "rows", plot: null, sort: null, only: {} };
      else mine.got = { columns: [], types: [], rows: [], count: 0, query, ms, done: true, look: "rows", only: {} };
      remember({ query, ms: Math.round(ms), rows: r.count ?? 0, when: Date.now() });
    }
  } catch (e) { mine.got = { error: e.message, query: list.at(-1), ms: performance.now() - from }; }
  bench.busy = false; $("b-run").hidden = false; $("b-stop").hidden = true;
  if (tab() === mine) show_got();
  await take_made(); refresh_tables();
}
function stop_it() { if (bench.flag) { Atomics.store(new Int32Array(bench.flag), 0, 1); setTimeout(() => { if (bench.busy && Atomics.load(new Int32Array(bench.flag), 0)) restart(); }, 3000); } else restart("Stopped. Tables that were made in this page are gone."); }
function remember(x) { bench.past = [x, ...bench.past.filter((y) => y.query !== x.query)].slice(0, 200); store("past", bench.past); show_tree(); }

/** Files that COPY has written go to the downloads. */
async function take_made() {
  for (const { name } of await call("made")) {
    const d = await call("file", { name, drop: true });
    save_as(name, new Blob([d]));
  }
}
function save_as(name, blob) { const a = el("a", { href: URL.createObjectURL(blob), download: name.split("/").at(-1) }); document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 60000); }

/** The result as something that can stand after FROM. One that came from the server is laid down here first. */
async function local(got) {
  if (got.table) return got.table;
  if (!(got.there || got.live) || !whole(got)) return `(${got.query})`;
  const name = `result ${++bench.no}.ndjson`, seen = new Map();
  // Two columns can have the same name in an answer, but not in a table.
  const heads = got.columns.map((c) => { const n = seen.get(c) || 0; seen.set(c, n + 1); return n ? `${c}_${n}` : c; });
  await call("files", { add: [[name, new File([got.rows.map((r) => JSON.stringify(Object.fromEntries(r.map((x, i) => [heads[i], x]))) + "\n").join("")], name)]] });
  return `read_ndjson(${quote(name)}, columns = {${heads.map((h, i) => quote(h) + ": " + quote(got.types[i])).join(", ")}})`;
}
/** Rows of a result that is not here as a whole, sorted and filtered by the engine. */
async function window_of(got, at, n) {
  if (!got.table) { const t = `"~${++bench.no}"`; await sql(`CREATE OR REPLACE TEMP TABLE ${t} AS ${got.query}`, { as_of: got.then || undefined }); got.table = t; }
  const w = Object.entries(got.only).filter(([, f]) => f).map(([i, f]) => rule(got.columns[i], f));
  const tail = (w.length ? ` WHERE ${w.join(" AND ")}` : "");
  if (got.fresh !== false) { got.shown = Number((await sql(`SELECT count(*) FROM ${got.table}${tail}`)).rows[0][0]); got.fresh = false; }
  return (await sql(`SELECT * FROM ${got.table}${tail}${got.sort ? ` ORDER BY ${name_of(got.columns[got.sort.by])} ${got.sort.down ? "DESC" : "ASC"} NULLS LAST` : ""} LIMIT ${n} OFFSET ${at}`, { rows: n })).rows;
}
const FILTER = /^\s*(<=|>=|<>|!=|=|<|>)\s*(.*)$/;
/** What stands in the line above a column, as SQL. */
function rule(col, f) {
  const c = name_of(col), m = f.match(FILTER);
  if (/^\s*null\s*$/i.test(f)) return `${c} IS NULL`;
  if (/^\s*!\s*null\s*$/i.test(f)) return `${c} IS NOT NULL`;
  if (m) return `${c} ${m[1]} ${m[2].trim() !== "" && isFinite(m[2]) ? m[2] : quote(m[2])}`;
  return `contains(lower(CAST(${c} AS VARCHAR)), ${quote(f.toLowerCase())})`;
}
/** The same for rows that are here. */
function fits(x, f) {
  const m = f.match(FILTER);
  if (/^\s*null\s*$/i.test(f)) return x === null;
  if (/^\s*!\s*null\s*$/i.test(f)) return x !== null;
  if (x === null) return false;
  if (m) { const y = m[2].trim(), c = y !== "" && isFinite(y) && x !== "" && isFinite(x) ? Number(x) - Number(y) : String(x) < y ? -1 : String(x) > y ? 1 : 0; return { "<=": c <= 0, ">=": c >= 0, "<>": c !== 0, "!=": c !== 0, "=": c === 0, "<": c < 0, ">": c > 0 }[m[1]]; }
  return shown(x).toLowerCase().includes(f.toLowerCase());
}
const is_number = (t) => /^(U?(TINY|SMALL|BIG|HUGE)?INT(EGER)?|UINTEGER|FLOAT|DOUBLE|REAL|DECIMAL.*)$/.test(t);
const is_time = (t) => /^(DATE|TIMESTAMP.*)$/.test(t);
/** A value as text. */
function shown(x) {
  if (x === null || x === undefined) return "";
  if (typeof x !== "object") return String(x);
  return Array.isArray(x) ? "[" + x.map((y) => (y === null ? "NULL" : shown(y))).join(", ") + "]" : "{" + Object.entries(x).map(([k, v]) => `${k}: ${v === null ? "NULL" : shown(v)}`).join(", ") + "}";
}
const compare = (a, b) => (typeof a === "number" && typeof b === "number" ? a - b : a !== "" && b !== "" && isFinite(a) && isFinite(b) ? Number(a) - Number(b) : String(a) < String(b) ? -1 : String(a) > String(b) ? 1 : 0);
const whole = (got) => got.rows.length >= got.count;

// ---- answers ----

const took = (ms) => (ms < 1000 ? Math.max(1, Math.round(ms)) + " ms" : (ms / 1000).toFixed(ms < 10000 ? 2 : 1) + " s");
function show_got() {
  const g = tab().got, box = $("b-got");
  $("b-tools").hidden = !g || !!g.error || !g.columns.length;
  $("b-state").textContent = "";
  if (!g) return fill(box, welcome_sql());
  if (g.error) return fill(box, /^Not known/.test(g.error) ? el("p", { class: "empty", role: "alert" }, g.error) : el("pre", { class: "bad", role: "alert" }, g.error));
  if (!g.columns.length) { $("b-state").textContent = took(g.ms); return fill(box, el("p", { class: "empty" }, "Done.")); }
  for (const b of $("b-looks").children) b.setAttribute("aria-pressed", String(b.value === g.look));
  if (g.look === "rows") rows_view(g, box); else if (g.look === "plot") safe(plot_view)(g, box); else if (g.look === "plan") safe(plan_view)(g, box); else safe(overview)(g, box);
  tell(g);
}
const tell = (g, more = "") => { if (g.peek) return void ($("b-state").textContent = g.count < 200 ? `Preview · ${took(g.ms)}` : `Preview · the first ${g.count} rows`); const n = g.shown ?? g.count; $("b-state").textContent = `${n.toLocaleString("en-US")}${n !== g.count ? ` of ${g.count.toLocaleString("en-US")}` : ""} row${n === 1 ? "" : "s"} · ${took(g.ms)}${g.there ? " · from the server" : ""}${more}`; };
function welcome_sql() {
  const here = bench.alone, tries = [[`The keys of this ${here ? "page" : "server"}, by kind`, "SELECT type, count(*) AS keys\nFROM keys()\nGROUP BY type\nORDER BY keys DESC;"], ["Hashes as a table", `SELECT *\nFROM hashes('${here ? "cart" : "user"}:*')\nLIMIT 100;`], ["What a day looks like", "SELECT h AS hour, round(50 + 40 * sin(h / 3.8), 1) AS visits\nFROM range(24) t(h);"]];
  const files = [el("p", {}, "Drop files or a folder anywhere on this page: CSV, TSV, JSON, Parquet, Excel, OpenDocument, SQLite or DuckDB. They are read right here, and never leave your computer."),
    el("p", {}, el("button", { class: "go", onclick: () => $("b-file").click() }, "Open files"), " ", el("button", { onclick: () => $("b-folder").click() }, "Open a folder"))];
  const list = el("ul", {}, tries.map(([n, q]) => el("li", {}, el("button", { onclick: () => { add_tab(q, n); ask_all([q.replace(/;$/, "")]); } }, n))));
  // Whoever has no server wants to see first what this is. The rest can be below the edge.
  return el("div", { class: "hello" }, el("h1", {}, "Ask your files and your keys"), here ? [list, files] : [files, el("h2", {}, "Or try one of these"), list]);
}

const HIGH = 26, CHUNK = 500;
/** Any number of rows: only those that can be seen are in the page. */
function rows_view(g, box) {
  const full = whole(g);
  let rows = g.rows;
  if (full) {
    for (const [i, f] of Object.entries(g.only)) if (f) rows = rows.filter((r) => fits(r[i], f));
    if (g.sort) { const { by, down } = g.sort; rows = [...rows].sort((a, b) => (a[by] === null ? (b[by] === null ? 0 : 1) : b[by] === null ? -1 : (down ? -1 : 1) * compare(a[by], b[by]))); }
    g.shown = rows.length;
  }
  const plain = !g.sort && !Object.values(g.only).some(Boolean), chunks = new Map(), asked = new Set();
  const row = (i) => { if (full || (plain && i < g.rows.length)) return rows[i]; return chunks.get(Math.floor(i / CHUNK))?.[i % CHUNK]; };
  const nums = g.types.map(is_number);
  const wide = g.columns.map((c, i) => Math.max(c.length + 3, g.types[i].length > 14 ? 9 : 6)), first = Math.max(44, String(g.count).length * 7 + 20);
  // Rows that come later may need more room than the first ones.
  const widen = (some) => {
    for (const r of some.slice(0, 200)) for (let i = 0; i < wide.length; i++) wide[i] = Math.min(44, Math.max(wide[i], shown(r[i]).length));
    const px = wide.map((w) => Math.round(w * 8.2 + 22));
    sheet.style.setProperty("--cols", `${first}px ${px.map((w) => w + "px").join(" ")}`); sheet.style.setProperty("--wide", first + px.reduce((a, b) => a + b, 0) + "px");
  };
  const line = (kids, props) => { const e = el("div", { role: "row", ...props }, kids); return e; };
  const body = el("div", { class: "body", role: "rowgroup" }), sheet = el("div", { class: "sheet", role: "table", tabindex: "0", "aria-label": "Answer", "aria-rowcount": String(g.count) },
    el("div", { class: "head", role: "rowgroup" }, line([el("span", { role: "columnheader" }), g.columns.map((c, i) => el("button", { role: "columnheader", class: nums[i] ? "num" : null, title: `${c}: ${g.types[i]}. Click to sort.`, "aria-sort": g.sort?.by === i ? (g.sort.down ? "descending" : "ascending") : null, onclick: () => { g.sort = g.sort?.by !== i ? { by: i, down: false } : g.sort.down ? null : { by: i, down: true }; again(); } }, el("b", {}, c), el("small", {}, g.types[i].toLowerCase() + (g.sort?.by === i ? (g.sort.down ? " ↓" : " ↑") : ""))))]),
      line([el("span"), g.columns.map((c, i) => el("input", { value: g.only[i] || "", placeholder: "filter", "aria-label": "Only rows where " + c, title: "Text it contains, or =5, >5, <=2026-01-31, null, !null", onchange: (e) => { g.only[i] = e.target.value; again(); } }))], { class: "sieve" })), body);
  widen(g.rows);
  const total = () => g.shown ?? g.count;
  const again = () => { g.fresh = true; g.pick = null; rows_view(g, box); tell(g); };
  const fetch_chunk = async (k) => {
    if (asked.has(k)) return; asked.add(k);
    try { chunks.set(k, await window_of(g, k * CHUNK, CHUNK)); widen(chunks.get(k)); draw_rows(); body.style.height = total() * HIGH + "px"; tell(g); } catch (e) { $("b-state").textContent = e.message; }
  };
  const inside = (r, c) => { const p = g.pick; return p && r >= Math.min(p.r0, p.r1) && r <= Math.max(p.r0, p.r1) && c >= Math.min(p.c0, p.c1) && c <= Math.max(p.c0, p.c1); };
  const draw_rows = () => {
    const from = Math.max(0, Math.floor((sheet.scrollTop) / HIGH) - 10), to = Math.min(total(), from + Math.ceil(sheet.clientHeight / HIGH) + 24), v = [];
    for (let i = from; i < to; i++) {
      const r = row(i);
      if (!r && !full) fetch_chunk(Math.floor(i / CHUNK));
      const e = line([el("span", { class: "no" }, String(i + 1)), g.columns.map((_, c) => { const x = r?.[c], t = r ? (x === null ? "NULL" : shown(x)) : "…"; return el("span", { role: "cell", class: [nums[c] && "num", x === null && "null", inside(i, c) && "on"].filter(Boolean).join(" ") || null, title: t.length > 40 ? t.slice(0, 2000) : null, "data-r": i, "data-c": c }, t.length > 300 ? t.slice(0, 300) + "…" : t); })], { class: "line" });
      e.style.top = i * HIGH + "px"; v.push(e);
    }
    fill(body, v);
  };
  body.style.height = total() * HIGH + "px";
  sheet.addEventListener("scroll", () => requestAnimationFrame(draw_rows));
  const cell = (e) => { const c = e.target.closest?.("[data-r]"); return c && { r: Number(c.dataset.r), c: Number(c.dataset.c) }; };
  let drag = false;
  const chose = () => { draw_rows(); tell(g, sums(picked(g, row))); };
  body.addEventListener("pointerdown", (e) => { const c = cell(e); if (!c || e.button) return; if (e.shiftKey && g.pick) { g.pick.r1 = c.r; g.pick.c1 = c.c; } else g.pick = { r0: c.r, r1: c.r, c0: c.c, c1: c.c }; drag = true; chose(); });
  body.addEventListener("pointermove", (e) => { if (!drag || !e.buttons) { drag = false; return; } const c = cell(e); if (c && (c.r !== g.pick.r1 || c.c !== g.pick.c1)) { g.pick.r1 = c.r; g.pick.c1 = c.c; chose(); } });
  sheet.addEventListener("keydown", (e) => {
    const p = g.pick, d = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }[e.key];
    if (e.target.tagName === "INPUT") return;
    if ((e.ctrlKey || e.metaKey) && e.key === "a") { e.preventDefault(); g.pick = { r0: 0, r1: total() - 1, c0: 0, c1: g.columns.length - 1 }; return chose(); }
    if ((e.ctrlKey || e.metaKey) && e.key === "c" && p) { e.preventDefault(); return copy(g, "tsv"); }
    if (!d) return; e.preventDefault();
    const r = Math.max(0, Math.min(total() - 1, (p ? p.r1 : -1) + d[0])), c = Math.max(0, Math.min(g.columns.length - 1, (p ? p.c1 : 0) + d[1]));
    g.pick = e.shiftKey && p ? { ...p, r1: r, c1: c } : { r0: r, r1: r, c0: c, c1: c };
    const y = r * HIGH; if (y < sheet.scrollTop) sheet.scrollTop = y; else if (y + HIGH * 4 > sheet.scrollTop + sheet.clientHeight) sheet.scrollTop = y + HIGH * 4 - sheet.clientHeight;
    chose();
  });
  g.row = row; fill(box, sheet); draw_rows();
}
/** The cells that are selected, or all that are here. */
function picked(g, row = g.row) {
  const p = g.pick || { r0: 0, r1: (g.shown ?? g.count) - 1, c0: 0, c1: g.columns.length - 1 }, v = [];
  const [c0, c1] = [Math.min(p.c0, p.c1), Math.max(p.c0, p.c1)];
  for (let r = Math.min(p.r0, p.r1); r <= Math.max(p.r0, p.r1) && v.length < 100000; r++) { const x = row(r); if (x) v.push(x.slice(c0, c1 + 1)); }
  return { heads: g.columns.slice(c0, c1 + 1), types: g.types.slice(c0, c1 + 1), rows: v };
}
function sums({ rows, types }) {
  const cells = rows.reduce((n, r) => n + r.length, 0), v = rows.flatMap((r) => r.filter((x, i) => is_number(types[i]) && x !== null).map(Number));
  if (cells < 2) return "";
  const s = v.reduce((a, b) => a + b, 0), f = (x) => x.toLocaleString("en-US", { maximumFractionDigits: 4 });
  return ` · ${cells.toLocaleString("en-US")} cells` + (v.length > 1 ? ` · sum ${f(s)} · average ${f(s / v.length)}` : "");
}
const AS = {
  tsv: ({ rows }) => rows.map((r) => r.map((x) => shown(x).replace(/[\t\n]/g, " ")).join("\t")).join("\n"),
  csv: ({ heads, rows }) => [heads, ...rows].map((r) => r.map((x) => { const t = shown(x); return /[",\n]/.test(t) ? '"' + t.replaceAll('"', '""') + '"' : t; }).join(",")).join("\n") + "\n",
  markdown: ({ heads, types, rows }) => [heads, types.map((t) => (is_number(t) ? "---:" : "---")), ...rows].map((r, i) => "| " + r.map((x) => (i === 1 ? x : shown(x).replaceAll("|", "\\|").replaceAll("\n", " "))).join(" | ") + " |").join("\n") + "\n",
  insert: ({ heads, types, rows }) => `INSERT INTO "table" (${heads.map(name_of).join(", ")}) VALUES\n` + rows.map((r) => "  (" + r.map((x, i) => literal(x, types[i])).join(", ") + ")").join(",\n") + ";\n",
  in: ({ types, rows }) => "(" + [...new Set(rows.flatMap((r) => r.map((x, i) => literal(x, types[i]))))].filter((x) => x !== "NULL").join(", ") + ")",
};
const literal = (x, t) => (x === null ? "NULL" : is_number(t) || typeof x === "boolean" ? String(x) : typeof x === "object" ? quote(JSON.stringify(x)) : quote(x));
async function copy(g, how) { if (how === "link") return copy_link(); await copy_text(AS[how](picked(g))); $("b-state").textContent = "Copied."; }

async function write_out(g, end) {
  const name = tab().name.replace(/[^\w -]+/g, " ").trim().replace(/\s+/g, "-").toLowerCase() || "result";
  $("b-state").textContent = "Writing…";
  const w = Object.entries(g.only).filter(([, f]) => f).map(([i, f]) => rule(g.columns[i], f));
  await sql(`COPY (SELECT * FROM ${await local(g)}${w.length ? " WHERE " + w.join(" AND ") : ""}${g.sort ? ` ORDER BY ${name_of(g.columns[g.sort.by])} ${g.sort.down ? "DESC" : "ASC"}` : ""}) TO ${quote(name + "." + end)}`);
  await take_made(); tell(g);
}

// ---- what there is ----

async function show_tree() {
  const f = $("b-find").value.trim().toLowerCase(), has = (...t) => !f || t.some((x) => x.toLowerCase().includes(f));
  const group = (id, title, kids, none, ...more) => el("details", { open: bench.open.has(id) || !!f, ontoggle: (e) => { if (f) return; if (e.target.open) bench.open.add(id); else bench.open.delete(id); } }, el("summary", {}, title, more), kids.length ? el("ul", {}, kids) : none && el("p", { class: "none" }, none));
  const thing = (name, from, note, columns, k) => {
    // Two kinds may have the same name and not the same type.
    const id = k ? from : name, cols = bench.cols.get(id);
    return el("li", {}, el("div", { class: "thing" },
      columns && el("button", { class: "fold", "aria-expanded": String(bench.open.has("." + id)), "aria-label": "Columns of " + seen_name(name), onclick: safe(async () => { if (!bench.open.delete("." + id)) { bench.open.add("." + id); await columns_of(id, from, k); } show_tree(); }) }, bench.open.has("." + id) ? "▾" : "▸"),
      el("button", { class: "name", title: seen_name(name), onclick: k ? () => safe(ask_kind)(k) : () => { const q = `SELECT *\nFROM ${from}\nLIMIT 1000;`; add_tab(q, name.split("/").at(-1).slice(0, 30)); ask_all([q.slice(0, -1)]); } }, seen_name(name) || "(no name)"), el("small", {}, note)),
      bench.open.has("." + id) && cols && el("ul", { class: "cols" }, cols.map((c) => el("li", {}, el("button", { title: "Put it into the query", onclick: () => type_in(name_of(c.name)) }, c.name), el("small", {}, c.type.toLowerCase())))));
  };
  fill($("b-tree"),
    group("files", "Files", [...bench.files].filter(([n]) => has(n)).map(([n, x]) => thing(n, quote(n), size(x.size), true)), "Drop some anywhere on this page."),
    !!bench.there?.length && group("there", "Files on the server", bench.there.filter((n) => has(n)).map((n) => thing(n, quote(n), "", true))),
    group("tables", "Tables", bench.tables.filter((t) => has(t.name)).map((t) => thing(t.name, t.from, t.kind, true)), bench.alone || bench.copy ? "CREATE TABLE makes one, for as long as this page is open." : "CREATE TABLE makes one, for as long as this page is open. CREATE TABLE server.name makes one that stays, on the server."),
    group("keys", "Keys", [...bench.keys].filter((k) => KEY_CALLS[k.type] && has(k.name)).sort((a, b) => b.n - a.n || (a.name < b.name ? -1 : 1)).slice(0, 200).map((k) => thing(k.name, only_of(k).from, `${type_name(k.type)} · ${k.about ? "≈ " : ""}${short(k.n)}`, true, k)), kinds.at ? "None that SQL can show." : " ",
      el("button", { class: "quiet", title: "All kinds of keys, with how many there are and what they take", onclick: (e) => { e.preventDefault(); open_kinds(); } }, "All kinds")),
    group("past", "Earlier questions", bench.past.filter((x) => has(x.query)).slice(0, f ? 100 : 30).map((x) => el("li", {}, el("button", { class: "past", title: x.query, onclick: () => add_tab(x.query + ";") }, x.query.replace(/\s+/g, " ").slice(0, 80)), el("small", {}, `${took(x.ms)} · ${new Date(x.when).toLocaleString([], { dateStyle: "short", timeStyle: "short" })}`))), "Nothing yet."));
}
async function fields_of(from) {
  const r = await sql(`DESCRIBE SELECT * FROM ${from}`), a = r.columns.indexOf("column_name"), b = r.columns.indexOf("column_type");
  return r.rows.map((x) => ({ name: x[a], type: x[b] }));
}
async function columns_of(id, from, k) {
  const v = await fields_of(from), no = k ? await others_have(k).catch(() => []) : [];
  bench.cols.set(id, v.filter((c) => !no.includes(c.name)));
}
async function refresh_tables() {
  try {
    const r = await sql("SHOW ALL TABLES"), at = (n) => r.columns.indexOf(n), d = at("database"), s = at("schema"), n = at("name"), cn = at("column_names"), ct = at("column_types");
    bench.tables = r.rows.filter((x) => !x[n].startsWith("~")).map((x) => {
      const own = ["memory", "temp"].includes(x[d]) && x[s] === "main", name = own ? x[n] : [x[d], x[s] !== "main" && x[s], x[n]].filter(Boolean).join(".");
      if (cn >= 0 && ct >= 0) bench.cols.set(name, x[cn].map((c, i) => ({ name: c, type: x[ct][i] })));
      return { name, from: own ? name_of(x[n]) : [x[d], x[s] !== "main" && x[s], x[n]].filter(Boolean).map(name_of).join("."), kind: own ? "table" : x[d] === "server" ? "on the server" : "attached" };
    });
  } catch { bench.tables = []; }
  show_tree();
}
// ---- the keys of the server, by kind ----

/** What is asked: this many names are looked at, and then all keys are counted, a few times at most until every key has its kind. */
const NAMES = 10000, KIND_ROUNDS = 4, KIND_PATIENCE = 6000;
const kinds = { v: [], rows: [], left: null, turn: 0 };
/** Which kind a key is of, as a number, in SQL. NULL when it fits none. */
function kind_case(v) {
  const test = (k) => (k.glob !== undefined ? `key GLOB ${quote(k.glob)}` : k.parts.length < 2 ? `key = ${quote(k.parts[0])}` : `${k.parts[0] && !k.odd ? `starts_with(key, ${quote(k.parts[0])}) AND ` : ""}regexp_full_match(key, ${quote(kind_rule(k, true))})`);
  const row = (l) => l.map((k) => ` WHEN ${test(k)} THEN ${v.indexOf(k)}`).join(""), found = v.filter((k) => k.glob === undefined).sort(by_rank), typed = v.filter((k) => k.glob !== undefined);
  const by_type = [...new Set(found.map((k) => k.type))].map((t) => ` WHEN ${quote(t)} THEN CASE${row(found.filter((k) => k.type === t))} END`).join("");
  const rest = by_type ? `CASE type${by_type} END` : "NULL";
  return typed.length ? `CASE${row(typed)} ELSE ${rest} END` : rest;
}
/** Counts every key once: how many, how many of them run out, and what they take. */
async function count_kinds(v) {
  const r = await call("far", { query: `SELECT kind, type, count(*), count(expires), sum(bytes) FROM (SELECT type, expires, bytes, ${kind_case(v)} AS kind FROM keys()) GROUP BY ALL` });
  const all = r.rows.map(([i, type, n, out, bytes]) => ({ kind: i === null ? null : v[i], type, n: Number(n), out: Number(out), bytes: Number(bytes) })), left = all.filter((x) => !x.kind);
  const sum = (k) => left.reduce((s, x) => s + x[k], 0);
  return { rows: all.filter((x) => x.kind).map(({ kind, ...x }) => ({ ...kind, ...x, name: kind_name(kind) })), left: left.length ? { n: sum("n"), out: sum("out"), bytes: sum("bytes") } : null };
}
/** Looks for the kinds. With `again`, only what fits none of the known ones is looked at. */
async function look_for_kinds(again) {
  const turn = ++kinds.turn, db = state.db, gone = () => turn !== kinds.turn || db !== state.db, from = performance.now(), typed = typed_kinds();
  const done = (x) => { if (!gone()) { Object.assign(kinds, x, { db, error: null, ms: performance.now() - from, at: Date.now() }); bench.keys = kinds.rows; kinds_changed(); } };
  if (kinds.db !== db) for (const id of [...bench.cols.keys()]) if (/^\w+\('/.test(id)) { bench.cols.delete(id); bench.open.delete("." + id); }
  let v = again && kinds.db === db ? kinds.v : [], got = null, seen = v.length ? kinds.seen : 0, guess = null, wait;
  try {
    for (let round = 0; round < KIND_ROUNDS; round++) {
      if (v.length) { const c = await count_kinds(v); if (gone()) return; const stuck = got && got.left && c.left && c.left.n >= got.left.n; got = c; if (!c.left || stuck || performance.now() - from > KIND_PATIENCE) break; }
      const few = `SELECT type, left(key, 1000) AS key, bytes, expires IS NOT NULL AS out FROM keys()`;
      const s = await call("kinds", { query: `SELECT * FROM (${v.length ? `SELECT * EXCLUDE (kind) FROM (SELECT type, left(key, 1000) AS key, bytes, expires IS NOT NULL AS out, ${kind_case(v)} AS kind FROM keys()) WHERE kind IS NULL` : few}) USING SAMPLE ${NAMES}`, own: v.length ? [] : typed.map((k) => k.glob) });
      if (gone()) return;
      seen += s.seen; if (!s.seen) { if (!v.length) got = { rows: [], left: null }; break; }
      const first = !v.length; v = more_kinds(first ? s.typed : v, s.found);
      // Counting takes a while when there are very many, or does not work at all: until then, what can be said from the names.
      if (first && !kinds.rows.some((k) => !k.about && kinds.db === db)) {
        guess = async (error = null) => { const all = await run("DBSIZE"), of = (n) => Math.round(n / s.seen * all); if (!gone() && (error || !got)) { done({ v, seen: s.seen, left: null, rows: [...s.own, ...s.found].map((k) => ({ ...k, name: kind_name(k), n: of(k.n), bytes: k.bytes / s.seen * all, out: of(k.out), about: true })) }); if (error) { kinds.error = error; kinds_changed(); } } };
        wait = setTimeout(() => guess().catch(() => {}), 700);
      }
    }
    if (v.length && !got) got = await count_kinds(v);
  } catch (e) {
    clearTimeout(wait); if (guess && !got) return guess(e.message);
    throw e;
  }
  clearTimeout(wait);
  done({ v, seen, ...got });
}
async function refresh_keys(again) {
  try { await look_for_kinds(again === true); } catch (e) { kinds.error = e.message; if (kinds.db !== state.db) kinds.rows = bench.keys = []; kinds_changed(); }
  if (again === true || bench.alone) return;
  // Only there when the server may show a folder (sql-dir).
  try { bench.there = (await call("far", { query: "SELECT file FROM glob('**') LIMIT 2000" })).rows.map((r) => r[0]).filter((n) => KNOWN.test(n)).slice(0, 300); } catch { bench.there = []; }
  show_tree();
}
function kinds_changed() { show_tree(); if (tab()?.kinds) show_kinds(); }

/** Patterns that somebody has typed over what was found, for this database. */
const typed_kinds = () => (stored("kinds", {})[state.db] || []).map(kind_from);
function type_kinds(v) { store("kinds", { ...stored("kinds", {}), [state.db]: v }); }

/** What stands after FROM and in WHERE to see one kind: its own keys, even where the pattern fits others. */
function only_of(k) {
  const call = KEY_CALLS[k.type], name = kind_glob(k), w = only_kind(k, kinds.rows.filter((x) => x.type === k.type), !kinds.left);
  if (!name) w.unshift("key = ''");
  if (!call) w.unshift(`type = ${quote(k.type)}`);
  return { from: `${call || "keys"}(${quote(name || "*")})`, where: w.length ? `\nWHERE ${w.join("\n  AND ")}` : "" };
}
/** Fields that only the other keys of a pattern have: a table takes its columns from all that fit. Here they would be empty. */
async function others_have(k) {
  const { from, where } = only_of(k); if (!where || !["hash", "stream"].includes(k.type)) return [];
  const names = (await fields_of(from)).map((c) => c.name).filter((c) => c !== "key"); if (!names.length) return [];
  const r = await call("far", { query: `SELECT ${names.map((c) => `count(${name_of(c)})`).join(", ")} FROM ${from}${where}` });
  return names.filter((_, i) => !Number(r.rows[0][i]));
}
/** Asks for the first rows of a kind, in the tab that has the question already or in a new one. */
async function ask_kind(k) {
  $("b-kinds").classList.add("waits");
  const no = await others_have(k).catch(() => []).finally(() => $("b-kinds").classList.remove("waits"));
  const { from, where } = only_of(k), q = `SELECT *${no.length ? ` EXCLUDE (${no.map(name_of).join(", ")})` : ""}\nFROM ${from}${where}\nLIMIT 1000;`, at = bench.tabs.findIndex((t) => t.text === q);
  if (at >= 0) { bench.at = at; save_tabs(); show_tab(); } else add_tab(q, seen_name(k.name).slice(0, 30) || "(no name)");
  return ask_all([q.slice(0, -1)]);
}
/** What cannot be seen in a name is written as redis-cli does. */
const seen_name = (t) => t.replace(/[\0-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]/g, (c) => (c < "\x80" ? "\\x" + c.charCodeAt(0).toString(16).padStart(2, "0") : "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0")));
const type_name = (t) => ({ "ReJSON-RL": "json", "TSDB-TYPE": "series" })[t] || (KEY_CALLS[t] ? t : WORDS[t] || t);

/** The first thing one sees of a copy: what is in there. It is a tab of its own, and stays up to date while one looks. */
const KINDS_SHOWN = 12;
let kinds_wait;
function show_kinds() {
  clearTimeout(kinds_wait);
  const box = $("b-kinds"), { rows, left } = kinds, mine = tab();
  if (box.querySelector("input") || box.hidden) return;
  if (!kinds.at && !kinds.error) return fill(box, el("p", { class: "empty" }, "Looking at the names of the keys…"));
  const sum = (x) => rows.reduce((s, k) => s + k[x], left?.[x] || 0), total = sum("n"), about = rows.some((k) => k.about), tilde = about ? "≈ " : "", many = (n, one) => `${n.toLocaleString("en-US")} ${one}${n === 1 ? "" : "s"}`;
  if (kinds.error && !rows.length) return fill(box, el("p", { class: "empty" }, kinds.error.replace(/^(ERR|NOPERM) /, "")));
  if (!total) { fill(box, el("div", { class: "empty" }, el("p", {}, "This database is empty."), others_full())); return again_soon(mine); }
  const by = mine.sort || "bytes", order = { bytes: (a, b) => b.bytes - a.bytes, n: (a, b) => b.n - a.n, type: (a, b) => (type_name(a.type) < type_name(b.type) ? -1 : 1), name: (a, b) => (a.name < b.name ? -1 : 1), out: (a, b) => b.out / b.n - a.out / a.n };
  const all = [...rows].sort((a, b) => order[by](a, b) || b.bytes - a.bytes || b.n - a.n || (a.name < b.name ? -1 : 1)), most = Math.max(1, ...all.map((k) => k.bytes)), shown = mine.all || all.length <= KINDS_SHOWN + 2 ? all : all.slice(0, KINDS_SHOWN);
  const head = (x, text, cls) => el("th", { scope: "col", class: cls, "aria-sort": by === x ? (x === "name" || x === "type" ? "ascending" : "descending") : null }, el("button", { onclick: () => { mine.sort = x; show_kinds(); } }, text));
  const run_out = (k) => (!k.out ? "never" : k.out === k.n ? "all" : k.out * 100 < k.n ? "< 1 %" : `${Math.min(99, Math.round(k.out / k.n * 100))} %`);
  const row = (k) => { const id = k.type + " " + k.name; return el("tr", { onclick: (e) => { if (!e.target.closest("button, input") && !String(getSelection())) safe(ask_kind)(k); } },
    el("td", { class: "k-name" }, el("button", { class: "k-go", "data-id": id, title: k.name.length > 40 ? seen_name(k.name) : null, onclick: () => safe(ask_kind)(k) }, k.name === "" ? "(no name)" : starred(k)), kind_glob(k) === "*" && el("small", {}, "no pattern"),
      k.parts.length < 2 && k.glob === undefined ? null : el("button", { class: "k-edit quiet", "aria-label": `Change the pattern ${seen_name(k.name)}`, title: "Change the pattern", onclick: (e) => edit_kind(k, e.target.closest("td")) }, "✎"),
      k.glob !== undefined && el("button", { class: "k-edit quiet on", title: "Back to what was found", "aria-label": `Forget the pattern ${seen_name(k.name)}`, onclick: () => { type_kinds(typed_kinds().map((x) => x.glob).filter((x) => x !== k.glob)); safe(refresh_keys)(); } }, "×")),
    el("td", { class: "k-type" }, type_name(k.type)), el("td", { class: "num k-n" }, tilde + k.n.toLocaleString("en-US"), el("span", {}, k.n === 1 ? " key" : " keys")),
    el("td", { class: "num k-size" }, tilde + size(k.bytes)), el("td", { class: "k-bar", "aria-hidden": "true" }, el("i", { style: { width: Math.max(0.6, k.bytes / most * 100) + "%" } })),
    el("td", { class: "k-out" + (k.out ? " some" : ""), title: k.out && k.out < k.n ? `${k.out.toLocaleString("en-US")} of ${k.n.toLocaleString("en-US")} have a time when they run out` : null }, run_out(k))); };
  const had = box.contains(document.activeElement) && document.activeElement.dataset.id, top = box.scrollTop;
  fill(box, el("div", { class: "kinds" },
    el("header", {}, el("h1", {}, `${tilde}${many(total, "key")}, ${many(rows.length, "kind")}`), el("p", {}, `${tilde}${size(sum("bytes"))} ${bench.copy ? "in this copy" : "in memory"}. Click on a kind to see it as a table.`)),
    el("table", {}, el("thead", {}, el("tr", {}, head("name", "Kind"), head("type", "Type", "k-type"), head("n", "Keys", "num"), head("bytes", "Memory", "num"), el("th", { class: "k-bar" }), head("out", "Runs out", "k-out"))),
      el("tbody", {}, shown.map(row),
        left && el("tr", { class: "k-left" }, el("td", { class: "k-name" }, "of no kind that was found"), el("td", { class: "k-type" }), el("td", { class: "num k-n" }, left.n.toLocaleString("en-US"), el("span", {}, " keys")), el("td", { class: "num k-size" }, size(left.bytes)), el("td", { class: "k-bar" }), el("td", { class: "k-out" }, run_out(left))))),
    shown.length < all.length && el("p", { class: "k-more" }, el("button", { onclick: () => { mine.all = true; show_kinds(); } }, `${all.length - shown.length} more kinds`), ` ${tilde}${many(all.slice(shown.length).reduce((s, k) => s + k.n, 0), "key")}, ${size(all.slice(shown.length).reduce((s, k) => s + k.bytes, 0))}`),
    el("p", { class: "k-how" }, about ? `Estimated from ${kinds.seen.toLocaleString("en-US")} names${kinds.error ? `, because counting all of them did not work: ${kinds.error}` : ". All of them are being counted…"}` : `Found by looking at ${kinds.seen >= total ? "all names" : `${kinds.seen.toLocaleString("en-US")} names`}. ${kinds.error ? `The numbers are from ${new Date(kinds.at).toLocaleTimeString()}; counting once more did not work: ${kinds.error}` : "The numbers are counted, not estimated."} A pattern that is wrong can be changed: ✎`)));
  if (had) [...box.querySelectorAll("[data-id]")].find((b) => b.dataset.id === had)?.focus();
  box.scrollTop = top;
  again_soon(mine);
}
/** The stars of a pattern in a colour of their own: a name may have some, too. */
const starred = (k) => (k.glob !== undefined ? seen_name(k.glob) : k.parts.flatMap((p, i) => [i ? el("i", {}, "*") : null, seen_name(p)]));
/** Counts once more while the list can be seen, not more often than a twentieth of the time. */
function again_soon(mine) {
  clearTimeout(kinds_wait);
  kinds_wait = setTimeout(async () => {
    if (tab() !== mine || $("sql").hidden) return;
    if (document.hidden || bench.busy || $("b-kinds").querySelector("input")) return again_soon(mine);
    await refresh_keys(true);
  }, Math.max(4000, (kinds.ms || 0) * 20));
}
function edit_kind(k, cell) {
  const i = el("input", { value: kind_glob(k), "aria-label": "Pattern", spellcheck: "false", autocomplete: "off", autocapitalize: "off" }), back = () => { cell.replaceChildren(); show_kinds(); };
  fill(cell, el("form", { onsubmit: safe(async (e) => { e.preventDefault(); const p = i.value.trim(), old = typed_kinds().map((x) => x.glob).filter((x) => x !== k.glob && x !== p); if (!p || p === kind_glob(k)) return back(); type_kinds([p, ...old]); cell.replaceChildren(); await refresh_keys(); }) }, i, el("button", {}, "Set"), el("button", { type: "button", class: "quiet", onclick: back }, "Cancel")));
  i.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); back(); } }); i.focus(); i.select();
}
/** Where the keys are when there are none here. */
function others_full() {
  const v = Object.entries(bench.info || {}).filter(([k]) => /^db\d+$/.test(k) && Number(k.slice(2)) !== state.db).map(([k, x]) => [k.slice(2), Number(parts(x).keys)]).filter(([, n]) => n);
  return v.length ? el("p", {}, "There are keys in ", v.slice(0, 20).map(([d, n]) => el("button", { onclick: () => { $("db").value = d; $("db").dispatchEvent(new Event("change")); } }, `database ${d}: ${n.toLocaleString("en-US")}`))) : null;
}

// ---- a copy of another server ----

/** Notes from INFO whether this is a copy that `bloodkv open` has made, and says so on every part of the page. */
function show_origin(i) {
  bench.info = i;
  if (i.copy_of === undefined) return void ($("origin").hidden = true);
  const was = bench.copy, up = i.master_link_status !== "down", since = Number(i.copy_since) || 0, at = /^\w+:\/\/(.*?)(?::6379)?(?:\/(\d+))?$/.exec(i.copy_of);
  // It says for how many seconds, and what is wanted here is a time that stays the same.
  const gone = up && !i.copy_ended ? 0 : was?.gone || Date.now() - 1000 * (Number(i.master_link_down_since_seconds) || 0);
  bench.copy = { since, gone, file: !at };
  document.body.classList.add("copied");
  const soft = i.master_software || "Redis", bits = [];
  if (!at) bits.push([el("b", {}, i.copy_of), i.master_software ? `, written by ${soft}` : ""], "read only");
  else {
    bits.push(["A copy of ", el("b", {}, soft), " at ", el("b", {}, at[1]), at[2] ? `, database ${at[2]}` : ""], "read only");
    if (i.copy_ended) bits.push(el("span", { class: "gone" }, `it does not follow any more: ${i.copy_ended}`));
    else if (!since) bits.push(up ? "the first copy is on its way" : el("span", { class: "gone" }, "the source does not answer"), up ? null : "trying again");
    else if (!up) bits.push(el("span", { class: "gone" }, `the source is gone since ${clock_of(gone)}, this is what it had`), "trying again");
    else bits.push(i.master_sync_in_progress === "1" ? "a new copy is on its way, this is the old one" : "up to date");
    if (since) bits.push(`open since ${clock_of(since)}`);
  }
  if (i.master_values_left_out) bits.push(`left out, because BloodKV does not know them: ${i.master_values_left_out}`);
  if (Number(i.master_commands_left_out)) bits.push(`${Number(i.master_commands_left_out).toLocaleString("en-US")} changes that could not be made here`);
  const line = el("p", {}, el("i", { class: gone ? "dot off" : "dot", "aria-hidden": "true" }), bits.filter(Boolean).map((x, n) => [n ? " · " : "", el("span", {}, x)]));
  if ($("origin").textContent !== line.textContent) fill($("origin"), ...line.childNodes);
  $("origin").hidden = false;
}
function clock_of(ms) { const d = new Date(ms), t = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false }); return d.toDateString() === new Date().toDateString() ? t : `${d.toLocaleDateString()} ${t}`; }
/** A time as `as_of` takes it, in ms: the same forms as the server knows, for which one without a zone is UTC. What it does not know is NaN. */
function moment_of(t) {
  const back = /^-(\d+)(ms|s|m|h|d|)$/.exec(t); if (back) return Date.now() - Number(back[1]) * { ms: 1, "": 1000, s: 1000, m: 60000, h: 3600000, d: 86400000 }[back[2]];
  if (/^\d+-\d+$/.test(t)) return Number(t.split("-")[0]);
  if (/^\d+(\.\d+)?$/.test(t)) return Number(t) * (Number(t) > 1e11 ? 1 : 1000);
  const day = /^(\d{4}-\d\d-\d\d).(\d\d:\d\d:\d\d(?:\.\d+)?)(z|[+-]\d\d:\d\d)?$/i.exec(t);
  return day ? Date.parse(`${day[1]}T${day[2]}${day[3] || "Z"}`.toUpperCase()) : NaN;
}
/** Redis does not keep what was. An empty answer about the time before the copy would be wrong. */
function not_known(...times) {
  const since = bench.copy?.since;
  return since && times.some((t) => t && moment_of(String(t)) < since) ? `Not known: this copy begins at ${clock_of(since)}, and what was before is not in it.` : "";
}
/** The times in a question. Comments and texts are read as well, so that nothing inside of them counts. */
const AS_OF = /--[^\n]*|\/\*[\s\S]*?\*\/|"[^"]*"|\bas_of\s*(?::=|=>|=)\s*'([^']+)'|'[^']*'/gi;
/** The times that can be chosen, and which of them are known. */
function thens() {
  const s = $("b-then"), since = bench.copy?.since; if (!since) return;
  if (!s.querySelector(`[value="${since}"]`)) { s.querySelector(".start")?.remove(); s.append(el("option", { value: String(since), class: "start" }, "")); }
  for (const o of s.options) { const no = not_known(o.value); o.dataset.name ||= o.textContent; o.disabled = !!no; o.textContent = o.value === String(since) ? `when it was opened, ${clock_of(since)}` : o.dataset.name + (no ? ": not known" : ""); }
}

// ---- files ----

const KNOWN = /\.(csv|tsv|txt|json|ndjson|jsonl|parquet|xlsx|xls|ods|duckdb|sqlite3?|db3?)(\.(gz|zst))?$/i, LOG = /-(wal|journal)$/i;
async function take_files(list) {
  const board = list.find(([n]) => n.endsWith(".board.json")); if (board) return open_board(await board[1].text());
  const text = list.filter(([n]) => /\.sql$/i.test(n)); for (const [n, f] of text) new_note(await f.text(), n.split("/").at(-1).slice(0, -4).slice(0, 40)); if (text.length && text.length === list.length) return;
  const add = list.filter(([n]) => KNOWN.test(n.replace(LOG, "")) && !n.split("/").some((p) => p.startsWith(".")));
  if (!add.length) throw new Error(list.length ? "None of these files is one that can be read here: " + list.slice(0, 3).map((x) => x[0]).join(", ") : "Nothing was dropped.");
  await call("files", { add }); for (const [n, f] of add) { bench.files.set(n, f); bench.cols.delete(n); }
  bench.open.add("files"); show_tree();
  const [n, f] = add.find(([n]) => !LOG.test(n)) || add[0], folder = n.includes("/") && add.length > 1;
  // SQLite says here that its newest changes may be in a second file, which a page cannot look for.
  const more = /db3?$|sqlite3?$/i.test(n) && !bench.files.has(n + "-wal") && (await f.slice(19, 20).text()) === "\x02" ? `-- If there is a file ${n}-wal beside this one, drop it here, too: the newest changes are in there.\n` : "";
  if (/\.(duckdb|sqlite3?|db3?)$/i.test(n)) { const as = n.split("/").at(-1).replace(/\.\w+$/, ""); await sql(`ATTACH IF NOT EXISTS ${quote(n)} AS ${name_of(as)} (READ_ONLY)`); await refresh_tables(); const all = `SELECT schema, name, column_names, column_types\nFROM (SHOW ALL TABLES)\nWHERE database = ${quote(as)}`; add_tab(more + all + ";", as); return ask_all([all]); }
  const same = folder && add.every(([m]) => m.split(".").at(-1) === n.split(".").at(-1));
  await show_file(same ? n.split("/")[0] + "/" : n);
}
/** Asks for what is in a file or folder, in a tab of its own. */
async function show_file(n) {
  const as = n.replace(/\/$/, "").split("/").at(-1).slice(0, 30), show = (q) => { add_tab(q, as); return ask_all([q.slice(0, -1)]); };
  const sheets = /\.(xlsx|xls|ods)$/i.test(n) ? (await sql(`SELECT * FROM sheets(${quote(n)})`).catch(() => ({ rows: [] }))).rows : [];
  if (sheets.length > 1) return show(`-- Sheets: ${sheets.map((s) => s[0]).join(", ")}\nSELECT *\nFROM read_${n.split(".").at(-1).toLowerCase()}(${quote(n)}, sheet = ${quote(sheets[0][0])})\nLIMIT 1000;`);
  await show(`SELECT *\nFROM ${quote(n)}\nLIMIT 1000;`);
}
/** Everything in what was dropped, folders too. */
async function dropped(items) {
  const v = [], roots = [...items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
  const walk = async (e, front) => {
    if (e.isFile) v.push([front + e.name, await new Promise((yes, no) => e.file(yes, no))]);
    else { const r = e.createReader(); for (;;) { const some = await new Promise((yes, no) => r.readEntries(yes, no)); if (!some.length) break; for (const x of some) await walk(x, front + e.name + "/"); } }
  };
  for (const e of roots) await walk(e, "");
  return v.sort((a, b) => (a[0] < b[0] ? -1 : 1));
}

// ---- beginning ----

function open_kinds() {
  let at = bench.tabs.findIndex((t) => t.kinds); if (at < 0) at = bench.tabs.push({ name: "Kinds", text: "", kinds: true }) - 1;
  bench.at = at; save_tabs(); show_tab();
}
/** The list of kinds comes first when a copy is opened. One that was open before is another one now. */
function first_kinds() {
  if (bench.copy.since === stored("copy", 0) && bench.tabs.some((t) => t.kinds)) return;
  store("copy", bench.copy.since); bench.tabs = bench.tabs.filter((t) => !t.kinds && (t.text.trim() || t.board)); bench.tabs.unshift({ name: "Kinds", text: "", kinds: true }); bench.at = 0; save_tabs();
}
async function open_bench() {
  if (!bench.begun) {
    bench.begun = true;
    const t = stored("tabs", null); bench.tabs = t?.v?.length ? t.v : [{ name: "Query 1", text: "" }]; bench.at = Math.min(t?.at || 0, bench.tabs.length - 1); bench.past = stored("past", []);
    show_tab(); show_tree(); refresh_tables();
    // One may be typing already while the server is asked what it is.
    if (!bench.alone) show_origin(await run("INFO", "replication").then(read_info, () => ({})));
    if (bench.copy) { first_kinds(); show_tab(); show_tree(); }
  } else if (bench.ready) await send("server", where());
  refresh_keys();
}
function begin_bench() {
  const a = $("b-text"), menu = (id, list, f) => fill($(id), el("option", { value: "" }, $(id).dataset.title), list.map(([v, t]) => el("option", { value: v }, t))).addEventListener("change", (e) => { const v = e.target.value; e.target.value = ""; safe(f)(v); });
  a.addEventListener("input", () => { if ($("b-state").textContent.startsWith(NONE)) $("b-state").textContent = ""; tab().text = a.value; if (MARK.test(a.value)) tab().flat = true; $("b-cells").hidden = !tab().flat || !MARK.test(a.value); save_tabs(); paint(); suggest(); peek(); });
  $("b-cells").addEventListener("click", () => { delete tab().flat; tab().cells = null; save_tabs(); show_tab(); });
  a.addEventListener("scroll", () => { follow(); hide_picks(); });
  a.addEventListener("blur", hide_picks);
  a.addEventListener("keydown", (e) => {
    const cmd = e.ctrlKey || e.metaKey;
    if (cmd && e.key === "Enter") { e.preventDefault(); hide_picks(); return safe(run_chosen)(e.shiftKey); }
    if (e.altKey && e.shiftKey && e.code === "KeyF") { e.preventDefault(); return safe(tidy_up)(); }
    if (cmd && e.key === " ") { e.preventDefault(); return suggest(true); }
    if (cmd && e.key === "/") {
      e.preventDefault(); const from = a.value.lastIndexOf("\n", a.selectionStart - 1) + 1, z = a.value.indexOf("\n", a.selectionEnd), to = z < 0 ? a.value.length : z, l = a.value.slice(from, to).split("\n"), off = l.every((x) => !x.trim() || x.trimStart().startsWith("--"));
      return type_in(l.map((x) => (off ? x.replace(/^(\s*)-- ?/, "$1") : x.trim() ? "-- " + x : x)).join("\n"), from, to);
    }
    if (picks.length) {
      const d = { ArrowUp: -1, ArrowDown: 1 }[e.key];
      if (d) { e.preventDefault(); pick = (pick + d + picks.length) % picks.length; [...$("b-picks").children].forEach((x, i) => x.setAttribute("aria-selected", String(i === pick))); return; }
      if (e.key === "Tab" || e.key === "Enter") { e.preventDefault(); return accept(); }
      if (e.key === "Escape") { e.preventDefault(); return hide_picks(); }
    }
    if (e.key === "Tab" && !e.shiftKey && !cmd) { e.preventDefault(); type_in("  "); }
    if (e.key === "Enter" && !cmd) { const pad = a.value.slice(a.value.lastIndexOf("\n", a.selectionStart - 1) + 1, a.selectionStart).match(/^\s*/)[0]; if (pad) { e.preventDefault(); type_in("\n" + pad); } }
  });
  $("b-run").addEventListener("click", () => safe(run_chosen)(false));
  $("b-stop").addEventListener("click", stop_it);
  $("b-tidy").addEventListener("click", safe(tidy_up));
  for (const e of ["pointerdown", "focus", "keydown"]) $("b-then").addEventListener(e, thens);
  $("b-live").checked = stored("live", true);
  $("b-live").addEventListener("change", (e) => { store("live", e.target.checked); peek(); });
  $("b-find").addEventListener("input", show_tree);
  $("b-again").addEventListener("click", () => { refresh_tables(); refresh_keys(); });
  for (const id of ["b-file", "b-folder"]) $(id).addEventListener("change", safe(async (e) => { const v = [...e.target.files].map((f) => [f.webkitRelativePath || f.name, f]); e.target.value = ""; await take_files(v); }));
  $("b-open").addEventListener("click", () => $("b-file").click());
  $("b-looks").addEventListener("click", (e) => { if (e.target.value) { tab().got.look = e.target.value; show_got(); } });
  $("b-pin").addEventListener("change", (e) => { const v = e.target.value; e.target.value = ""; if (v) pin(v); });
  menu("b-copy", [["tsv", "for a spreadsheet"], ["csv", "as CSV"], ["markdown", "as Markdown"], ["insert", "as INSERT"], ["in", "as a list for IN"], ["link", "a link to the question"]], (v) => copy(tab().got, v));
  menu("b-save", ["csv", "tsv", "json", "ndjson", "parquet", "xlsx", "ods", "xls", "duckdb"].map((x) => [x, "." + x]), (v) => write_out(tab().got, v));
  const over = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
  addEventListener("dragover", (e) => { if (over(e)) { e.preventDefault(); document.body.classList.add("dropping"); } });
  addEventListener("dragleave", (e) => { if (!e.relatedTarget) document.body.classList.remove("dropping"); });
  addEventListener("drop", (e) => { if (!over(e)) return; e.preventDefault(); document.body.classList.remove("dropping"); const v = dropped(e.dataTransfer.items); safe(async () => { if (location.hash !== "#sql") location.hash = "#sql"; await open_bench(); await take_files(await v); })(); });
  let w; new ResizeObserver(() => { clearTimeout(w); w = setTimeout(() => { const g = tab()?.got; if (g && !tab().board && !is_note(tab()) && !g.error && g.look !== "overview" && g.look !== "plan") { const s = $("b-got").querySelector(".sheet"); if (s) return void s.dispatchEvent(new Event("scroll")); const t = $("b-state").textContent; show_got(); $("b-state").textContent = t; } }, 150); }).observe($("b-got"));
  // How much room the editor has.
  $("b-grip").addEventListener("pointerdown", (e) => { const h = $("b-code").offsetHeight, y = e.clientY, move = (x) => { $("b-code").style.height = Math.max(70, Math.min(innerHeight - 260, h + x.clientY - y)) + "px"; }; e.target.setPointerCapture(e.pointerId); e.target.addEventListener("pointermove", move); e.target.addEventListener("pointerup", () => e.target.removeEventListener("pointermove", move), { once: true }); });
}
begin_bench();
