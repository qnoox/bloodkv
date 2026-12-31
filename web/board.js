"use strict";
// Boards: answers and charts side by side, asked again as often as you like. A board is a tab like the others.
// What is chosen in one chart, and one range of time, narrow down all of them.

const EVERY = [[0, "only when I say so"], [2, "every 2 seconds"], [10, "every 10 seconds"], [60, "every minute"], [600, "every 10 minutes"]];
const AMONG = 2000;
let board_wait, board_turn = 0;
// For each tile what was asked last with its answer, the chart that was picked for one that names none, and whether its bars lie. None of it is part of the board.
const lately = new WeakMap(), guessed = new WeakMap(), lain = new WeakSet();

/** What is shown right now goes to a board, a new one if there is none. */
function pin(where) {
  const g = tab().got, from = tab(), title = from.name;
  const t = { title, query: g.query, look: g.look === "plot" ? "plot" : "rows", ...(g.look === "plot" ? { plot: { ...g.plot } } : {}), ...(g.then ? { then: g.then } : {}) };
  let i = where === "new" ? -1 : Number(where);
  if (i < 0) { let n = 1; while (bench.tabs.some((x) => x.name === "Board " + n)) n++; bench.tabs.push({ name: "Board " + n, text: "", board: { every: 0, tiles: [] } }); i = bench.tabs.length - 1; }
  bench.tabs[i].board.tiles.push(t); bench.at = i; save_tabs(); show_tab();
}
/** The list behind "Pin": all boards, and a new one. */
function pin_list() { const s = $("b-pin"); fill(s, el("option", { value: "" }, "Pin"), bench.tabs.map((t, i) => t.board && el("option", { value: String(i) }, "to " + t.name)), el("option", { value: "new" }, "to a new board")); }

function show_board() {
  const b = tab().board, box = $("b-board");
  clearTimeout(board_wait); board_turn++; known.clear();
  const tile = (t, i) => {
    const change = (f) => () => { f(); save_tabs(); show_board(); }, move = (d) => change(() => { b.tiles.splice(i, 1); b.tiles.splice(i + d, 0, t); follow_tiles(b, (n) => (n === i ? i + d : n === i + d ? i : n)); });
    const small = (mark, title, f, off) => el("button", { class: "quiet", title, "aria-label": `${title}: ${t.title}`, onclick: f, disabled: !!off }, mark);
    return el("article", { class: t.wide ? "wide" : null }, el("header", {},
      el("input", { value: t.title, "aria-label": "Title", onchange: (e) => { t.title = e.target.value; save_tabs(); } }), el("small", { class: "left" }),
      small("←", "Further to the front", move(-1), i === 0), small("→", "Further to the back", move(1), i === b.tiles.length - 1), small(t.wide ? "⇥⇤" : "⇤⇥", t.wide ? "Narrow" : "Wide", change(() => { t.wide = !t.wide; })),
      small("✎", "Open the question", () => { add_tab(t.query + ";", t.title); $("b-then").value = t.then || ""; }), small("×", "Remove", change(() => { b.tiles.splice(i, 1); follow_tiles(b, (n) => (n === i ? undefined : n > i ? n - 1 : n)); }))), el("div", { class: "tile", onkeydown: walk }));
  };
  fill(box, el("div", { class: "board-bar" }, el("button", { class: "go", onclick: () => { known.clear(); run_board(); } }, "Refresh"),
    el("label", {}, "Asks again ", el("select", { onchange: (e) => { b.every = Number(e.target.value); save_tabs(); run_board(); } }, EVERY.map(([v, t]) => el("option", { value: String(v), selected: v === b.every }, t)))),
    el("span", { id: "board-time" }),
    el("button", { onclick: () => save_as(tab().name.replace(/[^\w -]+/g, " ").trim() + ".board.json", new Blob([board_text(tab())])) }, "Save as a file"),
    el("button", { title: "One file that shows this as it is now, without a server", onclick: () => save_as(file_name("html"), new Blob([board_page(tab(), box)], { type: "text/html" })) }, "Save as a page"),
    document.fullscreenEnabled && el("button", { onclick: () => box.requestFullscreen() }, "Full screen"), el("span", { id: "board-note", role: "status" })),
  b.tiles.length ? [el("div", { id: "board-only", role: "group", "aria-label": "Filters" }), el("div", { class: "tiles" }, b.tiles.map(tile))] : el("p", { class: "empty" }, "Nothing is pinned here yet. Ask something, then press Pin next to the answer."));
  if (b.tiles.length) { show_time(); show_only(); }
  run_board();
}

/** Asks everything once more, one after the other, and then waits. Without `again`, only what is not asked in the same way as before. */
async function run_board(again = true) {
  const mine = tab(), turn = ++board_turn, b = mine.board, gone = () => turn !== board_turn || tab() !== mine;
  clearTimeout(board_wait);
  if (!b.tiles.length) return;
  if (!document.hidden && !$("sql").hidden) {
    const times = new Set(); let since = Infinity;
    for (const [i, t] of b.tiles.entries()) {
      const box = document.querySelectorAll("#b-board .tile")[i], then = t.then ? { as_of: t.then } : {};
      let r, bad, a;
      try {
        // Whoever made it, a board only looks.
        if (!READS.test(t.query)) throw new Error("A board only shows what reads.");
        a = await narrowed(b, t, i);
        const as = JSON.stringify([a.query, a.params]), last = lately.get(t);
        if (gone()) return;
        if (!again && last?.as === as) { r = last.r; since = Math.min(since, last.when); }
        else {
          const ask = (x) => sql(x.query, { rows: AMONG, readonly: true, ...(x.params.length ? { params: x.params } : {}), ...then });
          if (!again) box.classList.add("waits");
          // What cannot be asked with a filter is shown without one, and says so.
          try { r = await ask(a); } catch (e) { if (a.query === t.query) throw e; r = await ask({ query: t.query, params: [] }); a.left = a.all; a.why = e.message; }
          since = Math.min(since, Date.now()); lately.set(t, { as: a.left === a.all ? null : as, r, when: Date.now() });
        }
      } catch (e) { bad = e.message; }
      if (gone()) return;
      const some = !!a?.all.length, had = box.contains(document.activeElement) && document.activeElement.dataset.part;
      // With less in it a tile stays as high as it was, so that nothing moves away from under the pointer.
      if (!some) box.style.minHeight = ""; else if (!box.style.minHeight && box.childElementCount) box.style.minHeight = box.offsetHeight + "px";
      box.classList.remove("waits");
      const left = bad ? [] : a.left; a?.times.forEach((x) => times.add(x));
      box.parentElement.classList.toggle("apart", left.length > 0); fill(box.previousElementSibling.querySelector(".left"), left.length ? "not filtered by " + left.join(", ") : "").title = left.length ? a.why || "There is no such column in it" : "";
      try { if (bad) throw new Error(bad); draw_tile(t, r, box, { ...choosing(b, t, i), some, none: left.length < a.all.length && r.count === 0 }); } catch (e) { fill(box, el("pre", { class: "bad", role: "alert" }, e.message)); }
      const parts = [...box.querySelectorAll("[data-part]")]; (parts.find((x) => x.classList.contains("on")) || parts[0])?.setAttribute("tabindex", "0");
      if (had) parts.find((x) => x.dataset.part === had)?.focus({ preventScroll: true });
    }
    show_by(b, times);
    $("board-note").textContent = "As of " + new Date(Math.min(since, Date.now())).toLocaleTimeString("en-GB");
  }
  if (b.every) board_wait = setTimeout(() => { if (!gone()) run_board(); }, b.every * 1000);
}

function draw_tile(t, r, box, { none, some, ...with_parts } = {}) {
  if (!r.columns) return fill(box, el("p", { class: "empty" }, "Done."));
  if (none) return fill(box, el("p", { class: "empty" }, "Nothing here with these filters."));
  if (t.look === "plot") {
    const g = { ...r, only: {}, ...with_parts, lying: some && lain.has(t) }, p = t.plot || guessed.get(t) || first_plot(g, r.rows), d = DRAW[p.kind](g, r.rows, p, Math.max(260, box.clientWidth - 2), 250);
    // With filters on, bars go on to lie when there are only a few.
    if (!t.plot) guessed.set(t, p); if (!some) lain[d.lying ? "add" : "delete"](t);
    if (g.choose) d.svg.setAttribute("role", "group");
    return fill(box, legend(d, g), d.svg, r.count > r.rows.length && el("p", { class: "note" }, `The first ${AMONG.toLocaleString("en-US")} of ${r.count.toLocaleString("en-US")} rows.`));
  }
  // One value alone is worth a large figure.
  if (r.columns.length === 1 && r.count === 1) { const x = r.rows[0][0], n = is_number(r.types[0]) && num(x); return fill(box, el("p", { class: "figure" }, n !== false && n !== null ? figure(n) : shown(x)), el("p", { class: "note" }, r.columns[0])); }
  const nums = r.types.map(is_number);
  fill(box, el("div", { class: "few" }, el("table", {}, el("thead", {}, el("tr", {}, r.columns.map((c, i) => el("th", { class: nums[i] ? "num" : null }, c)))), el("tbody", {}, r.rows.slice(0, 100).map((x) => el("tr", {}, x.map((v, i) => (/^(double|float)$/i.test(r.types[i]) && num(v) !== null ? el("td", { class: "num", title: shown(v) }, figure(num(v))) : el("td", { class: nums[i] ? "num" : null }, shown(v))))))))),
    r.count > 100 && el("p", { class: "note" }, `The first 100 of ${r.count.toLocaleString("en-US")} rows.`));
}

// ---- as a file ----

const board_text = ({ name, board: { every, only, time, tiles } }) => JSON.stringify({ bloodkv: "board", name, every, only, time, tiles }, null, 2);
const said_all = (b) => [...(b.only || []).map((f) => `${f.column}: ${said(f)}`), ...(b.time ? [said_time(b.time)] : [])].join(" · ");
const board_page = ({ name, board: b }, box) => whole_page(name, (said_all(b) && `<p class="note">Only ${safe_text(said_all(b))}</p>\n`) + [...box.querySelectorAll(".tile")].map((x, i) => { const left = box.querySelectorAll(".left")[i].textContent; return `<article class="box"><h2 class="t">${safe_text(b.tiles[i].title)}</h2>${still(x)}${left && `<p class="note">${safe_text(left)}</p>`}</article>`; }).join("\n"));

/** A board that somebody saved. It holds questions, which are only asked once it is open. */
function open_board(text) {
  let x; try { x = JSON.parse(text); } catch { throw new Error("This is not a board."); }
  if (x?.bloodkv !== "board" || !Array.isArray(x.tiles)) throw new Error("This is not a board.");
  // What is in it stays in its order, so that a board that is saved again is the same text.
  const chart = (p) => ({ kind: p.kind, x: Number(p.x) || 0, y: (Array.isArray(p.y) ? p.y : []).map(Number), by: Number(p.by ?? -1), ...("z" in p ? { z: Number(p.z ?? -1) } : {}) });
  const keep = { title: (v) => String(v ?? ""), query: (v) => v, look: (v) => (v === "plot" ? "plot" : "rows"), wide: (v) => !!v, then: (v) => (typeof v === "string" ? v : undefined), plot: (v) => (v && Object.hasOwn(PLOTS, v.kind) ? chart(v) : undefined) };
  const tiles = x.tiles.filter((t) => typeof t?.query === "string").map((t) => ({ title: "", query: "", look: "rows", ...Object.fromEntries(Object.entries(t).filter(([k]) => Object.hasOwn(keep, k)).map(([k, v]) => [k, keep[k](v)]).filter(([, v]) => v !== undefined)) }));
  const only = (Array.isArray(x.only) ? x.only : []).map((f) => read_filter(f, tiles.length)).filter((f, i, all) => f && all.findIndex((y) => y && alike(y.column, f.column)) === i), time = read_time(x.time);
  bench.tabs.push({ name: String(x.name || "Board").slice(0, 60), text: "", board: { every: EVERY.some(([v]) => v === x.every) ? x.every : 0, ...(only.length ? { only } : {}), ...(time ? { time } : {}), tiles } });
  bench.at = bench.tabs.length - 1; save_tabs(); show_tab();
}
const alike = (a, b) => a.toLowerCase() === b.toLowerCase();
const AT = /^\d{4}-\d\d-\d\d( \d\d:\d\d(:\d\d(\.\d{1,6})?)?)?$/, is_moment = (x) => typeof x === "string" && AT.test(x) && !Number.isNaN(time_of(x));
/**
 * A filter: `column` is the name that a chart shows, and `is` a value of it, or `from` and `until` a range without its end.
 * `of` is the column of a file, table or key that it comes from, when that has another name; null when it was worked out. `tile` is
 * the chart that it was chosen in, which goes on to show all of its parts.
 */
function read_filter(f, n) {
  if (typeof f?.column !== "string" || !f.column) return null;
  const range = ["from", "until"].filter((k) => is_moment(f[k]) || Number.isFinite(f[k])), is = f.is === null || typeof f.is === "string" || typeof f.is === "boolean" || Number.isFinite(f.is);
  if ((!is && !range.length) || (range.length === 2 && typeof f.from !== typeof f.until)) return null;
  return { column: f.column, ...(typeof f.of === "string" || f.of === null ? { of: f.of } : {}), ...(is ? { is: f.is } : {}), ...Object.fromEntries(range.map((k) => [k, f[k]])), ...(Number.isInteger(f.tile) && f.tile >= 0 && f.tile < n ? { tile: f.tile } : {}) };
}
/** The range of time: the `last` so many days, or `from` one day `to` another, both of them included. */
function read_time(t) {
  const day_of = (x) => is_moment(x) && x.length === 10, column = typeof t?.column === "string" && t.column ? { column: t.column } : {};
  if (typeof t?.last === "string" && LAST.test(t.last)) return { last: t.last, ...column };
  return day_of(t?.from) || day_of(t?.to) ? { ...(day_of(t.from) ? { from: t.from } : {}), ...(day_of(t.to) ? { to: t.to } : {}), ...column } : null;
}
/** Filters keep to their chart when it moves. */
function follow_tiles(b, to) { for (const f of b.only || []) if (f.tile !== undefined) { f.tile = to(f.tile); if (f.tile === undefined) delete f.tile; } }

// ---- choosing ----

const same_part = (f, p) => alike(f.column, p.column) && ("is" in p ? "is" in f && f.is === p.is : !("is" in f) && f.from === p.from && f.until === p.until);
/** What a chart on a board does with its parts. Those that were not chosen in it are pale. */
function choosing(b, t, i) {
  const now = () => b.only || [], own = () => now().filter((f) => f.tile === i);
  // A single place on a line does not tell whether it is a day or a month. The filter that left it there does.
  const exact = (what) => what.map(({ lone, ...p }) => { const f = lone && now().find((x) => alike(x.column, p.column) && !("is" in x) && x.from <= p.from && p.from < x.until); return f ? { ...p, from: f.from, until: f.until } : p; });
  const look = (e, what) => { const mine = own().filter((f) => what.some((p) => alike(p.column, f.column))); if (mine.length) e.classList.add(mine.every((f) => what.some((p) => same_part(f, p))) ? "on" : "off"); return e; };
  const choose = (e, raw, name, value, show) => {
    const what = exact(raw), on = what.every((p) => now().some((f) => same_part(f, p)));
    look(e, what); e.dataset.part = JSON.stringify(what);
    for (const [k, v] of Object.entries({ role: "button", tabindex: "-1", "aria-pressed": String(on), "aria-label": value === undefined ? name : `${name}: ${value}` })) e.setAttribute(k, v);
    e.addEventListener("click", safe(async () => {
      $("tip").hidden = true;
      const rest = () => now().filter((f) => !what.some((p) => alike(p.column, f.column)));
      if (what.every((p) => now().some((f) => same_part(f, p)))) return set_only(b, rest());
      const v = []; for (const p of what) v.push({ ...await rooted(t, p), tile: i });
      if (tab().board === b) set_only(b, [...rest(), ...v]);
    }));
    if (show) { e.addEventListener("focus", () => { if (e.matches(":focus-visible")) show(e.getBoundingClientRect()); }); e.addEventListener("blur", () => { $("tip").hidden = true; }); }
    return e;
  };
  return { choose, look };
}
function set_only(b, only) { if (only.length) b.only = only; else delete b.only; save_tabs(); show_only(); run_board(false); }
/** From one part of a chart to the next with the arrow keys. Enter or space chooses. */
function walk(e) {
  const all = [...e.currentTarget.querySelectorAll("[data-part]")], i = all.indexOf(e.target), to = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: all.length - 1 }[e.key];
  if (i < 0 || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.target.dispatchEvent(new MouseEvent("click", { bubbles: true })); }
  else if (to !== undefined) { e.preventDefault(); const next = all[Math.max(0, Math.min(all.length - 1, to))]; e.target.setAttribute("tabindex", "-1"); next.setAttribute("tabindex", "0"); next.focus(); }
}

/** A filter in few words. */
function said(f) {
  if ("is" in f) return f.is === null ? "(empty)" : cut(String(f.is), 40);
  if (typeof (f.from ?? f.until) === "number") return f.until === undefined ? `${figure(f.from)} and more` : f.from === undefined ? `below ${figure(f.until)}` : `${figure(f.from)} to ${figure(f.until)}`;
  if (f.from === undefined) return "before " + f.until;
  if (f.until === undefined) return "since " + f.from;
  const a = new Date(time_of(f.from)), next = (y, m, d) => Date.UTC(a.getUTCFullYear() + y, a.getUTCMonth() + m, a.getUTCDate() + d) === time_of(f.until);
  if (f.from.length > 10) return `${f.from} to ${f.until.slice(0, 10) === f.from.slice(0, 10) ? f.until.slice(11) : f.until}`;
  return next(0, 0, 1) ? f.from : f.from.endsWith("-01-01") && next(1, 0, 0) ? f.from.slice(0, 4) : f.from.endsWith("-01") && next(0, 1, 0) ? f.from.slice(0, 7) : f.until.length > 10 ? `${f.from} to ${f.until}` : `${f.from} to ${moment(time_of(f.until) - 864e5)}`;
}
/** What is left out right now, each with a button that brings it back. The line is always there: tiles must not move when something is chosen. */
function show_only() {
  const b = tab().board, box = $("board-only"), v = b.only || [];
  const chip = (column, text, off) => el("button", { title: "Take this filter away", "aria-label": `Take away the filter ${column}: ${text}`, onclick: (e) => {
    const i = [...box.children].indexOf(e.currentTarget); off();
    // Whoever goes by the keyboard goes on from here.
    (box.querySelectorAll("button")[Math.max(0, i - 1)] || $("board-time").querySelector("select")).focus();
  } }, el("span", {}, column), el("b", {}, text), el("i", {}, "×"));
  const chips = [...v.map((f) => chip(f.column, said(f), () => set_only(b, v.filter((x) => x !== f)))), ...(b.time ? [chip("time", said_time(b.time), () => set_time(b, null))] : [])];
  fill(box, chips.length ? chips : b.tiles.some((t) => t.look === "plot") && el("span", {}, "Click a part of a chart to see only that everywhere."));
}

// ---- one range of time for all ----

const LAST = /^([1-9]\d{0,3}) (minute|hour|day|month|year)s?$/, LASTS = ["1 hour", "24 hours", "7 days", "30 days", "12 months"];
const said_time = (t) => (t.last ? "the last " + t.last.replace(/^1 /, "") : t.from && t.to ? `${t.from} to ${t.to}` : t.from ? "since " + t.from : "until " + t.to);
/** From when until when. Days and months begin at midnight, UTC as everywhere here, and the one that is still going on counts as one of them. */
function stretch(t) {
  if (!t) return null;
  if (!t.last) return { ...(t.from ? { from: t.from } : {}), ...(t.to ? { until: moment(time_of(t.to) + 864e5) } : {}) };
  const [, n, unit] = t.last.match(LAST), now = new Date(), back = Number(n) - 1, y = now.getUTCFullYear(), m = now.getUTCMonth(), d = now.getUTCDate();
  if (unit === "minute" || unit === "hour") return { from: moment(now - n * (unit === "hour" ? 36e5 : 6e4)), until: moment(now) };
  return { from: moment(unit === "day" ? Date.UTC(y, m, d - back) : unit === "month" ? Date.UTC(y, m - back) : Date.UTC(y - back, 0)), until: moment(Date.UTC(y, m, d + 1)) };
}
function set_time(b, x) { if (x) b.time = { ...x, ...(b.time?.column ? { column: b.time.column } : {}) }; else delete b.time; save_tabs(); show_time(); show_only(); run_board(false); }
function show_time() {
  const b = tab().board, t = b.time, own = t && !t.last, all = t?.last && !LASTS.includes(t.last) ? [...LASTS, t.last] : LASTS;
  const day_in = (k, name) => el("input", { type: "date", value: t[k] || "", "aria-label": name, onchange: (e) => { const x = Object.fromEntries(Object.entries({ from: b.time?.from, to: b.time?.to, [k]: e.target.value }).filter(([, v]) => v)); set_time(b, x.from || x.to ? x : null); $("board-time").querySelector(`[aria-label="${name}"]`)?.focus(); } });
  const pick_time = (e) => { const v = e.target.value; set_time(b, v === "own" ? { from: moment(Date.now() - 29 * 864e5).slice(0, 10), to: moment(Date.now()).slice(0, 10) } : v ? { last: v } : null); $("board-time").querySelector("select").focus(); };
  fill($("board-time"), el("label", {}, "Time ", el("select", { onchange: pick_time }, el("option", { value: "" }, "all of it"), all.map((x) => el("option", { value: x, selected: t?.last === x }, said_time({ last: x }))), el("option", { value: "own", selected: !!own }, "from day to day"))),
    own && [day_in("from", "From"), " to ", day_in("to", "To")], el("span", { id: "board-by" }));
}
/** Where a question knows more than one column of time, which one counts can be said. */
function show_by(b, times) {
  const now = b.time?.column, v = [...new Set([...times, ...(now ? [now] : [])])], as = JSON.stringify([!!b.time, now, v]), box = $("board-by");
  // Left alone while nothing is new: somebody may be choosing in it.
  if (box.dataset.now === as) return; box.dataset.now = as;
  fill(box, !!b.time && (v.length > 1 || !!now) && el("label", {}, "by ", el("select", { onchange: (e) => { if (e.target.value) b.time.column = e.target.value; else delete b.time.column; save_tabs(); run_board(false); } }, el("option", { value: "" }, "what each one shows"), v.map((x) => el("option", { value: x, selected: x === now }, x)))));
}

// ---- the same question about less ----

const PIECE = /(--[^\n]*|\/\*[\s\S]*?\*\/)|(e'(?:[^'\\]|\\[\s\S]|'')*'|'(?:[^']|'')*'|\$(\w*)\$[\s\S]*?\$\3\$)|("(?:[^"]|"")*")|([a-z_\u0080-\uffff][\w$\u0080-\uffff]*)|(\d[\w.]*)|::|\S/gi;
/** The pieces of a question: words in small letters as `w`, names as they are as `name`, everything as `t`. */
function pieces(q) {
  const v = [];
  for (const m of q.matchAll(PIECE)) if (!m[1]) v.push({ at: m.index, end: m.index + m[0].length, t: m[0], text: !!m[2], number: !!m[6], w: m[5]?.toLowerCase(), name: m[4] ? m[4].slice(1, -1).replaceAll('""', '"') : m[5] });
  return v;
}
/** Where the bracket that opens at `i` is closed. */
function shut_at(v, i) { let n = 0; for (; i < v.length; i++) { if ("([{".includes(v[i].t)) n++; else if (")]}".includes(v[i].t) && --n === 0) return i; } return v.length; }
const ENDS = new Set("where group having qualify window order limit offset select union except intersect".split(" "));
/** The files, tables and calls that a question reads from, as they stand after FROM and JOIN. Not the names that WITH gives. */
function sources(v) {
  const out = [], named = new Set(), deep = [{}], word = (x) => x?.w || x?.t; let want = false;
  v.forEach((x, i) => { if (!x.name || !["with", "recursive", ","].includes(word(v[i - 1]))) return; let j = i + 1; if (v[j]?.t === "(") j = shut_at(v, j) + 1; if (v[j]?.w === "as" && ["(", "materialized", "not"].includes(word(v[j + 1]))) named.add(x.name.toLowerCase()); });
  for (let i = 0; i < v.length; i++) {
    const x = v[i], l = deep.at(-1); l.first ??= word(x);
    if (want) {
      want = x.w === "lateral"; if (want) continue;
      // In brackets: a question of its own, or tables that are joined.
      if (x.t === "(") { want = !/^(select|from|with|values|describe|show|summarize|pivot|unpivot|table)$/.test(word(v[i + 1])); deep.push(want ? { first: "join", from: true } : {}); continue; }
      if (x.text || (x.name && x.w !== "values")) {
        let j = i; while (x.name && v[j + 1]?.t === "." && v[j + 2]?.name) j += 2;
        const last = v[j].name, call = x.name && v[j + 1]?.t === "("; if (call) j = shut_at(v, j + 1);
        if (j >= v.length) return [];
        const next = v[j + 1], own = next && (next.w === "as" || (next.name && !WORDS_SQL.has(next.w)));
        if (call || j > i || x.text || !named.has(x.name.toLowerCase())) out.push({ at: x.at, end: v[j].end, as: own ? "" : " AS " + name_of(x.text ? x.t.slice(1, -1).split("/").at(-1).split(".")[0] : last) });
        i = j; continue;
      }
    }
    if (x.t === "(") deep.push({}); else if (x.t === ")") { if (deep.length > 1) deep.pop(); }
    else if (x.t === ",") want = !!l.from;
    else if (x.w === "join") want = true;
    else if (x.w === "from") { if ((l.asks || l.first === "from") && !(v[i - 1]?.w === "distinct" && /^(is|not)$/.test(v[i - 2]?.w))) l.from = want = true; }
    else if (ENDS.has(x.w)) l.from = false;
    if (x.w === "select" || x.w === "with") l.asks = true;
  }
  return out;
}

const known = new Map();
/** The columns of something that can stand after FROM. */
async function columns_in(what, then) {
  const k = what + "\0" + (then || "");
  if (!known.has(k)) known.set(k, sql(`DESCRIBE SELECT * FROM ${what}`, { readonly: true, ...(then ? { as_of: then } : {}) }).then((r) => r.rows.map(([name, type]) => ({ name, type })), (e) => { if (!/ Error: /.test(e.message)) known.delete(k); return []; }));
  return known.get(k);
}
/** A question in its parts, without what ends it. Null when it is more than one. */
async function apart(t) {
  const v = pieces(t.query), end = v.findIndex((x) => x.t === ";"); if (end >= 0 && end < v.length - 1) return null;
  const query = end < 0 ? t.query : t.query.slice(0, v[end].at), from = v.some((x) => x.w === "positional") ? [] : sources(end < 0 ? v : v.slice(0, end));
  for (const s of from) { s.cols = await columns_in(query.slice(s.at, s.end), t.then); s.only = []; }
  return { v, query, from };
}

const CUTS = new Set("date_trunc datetrunc date_part extract time_bucket strftime substr substring left cast try_cast date timestamp timestamptz varchar text year".split(" "));
/** The column that a column of an answer comes from: `of`, and whether it was cut to days or months. Undefined for one that is what it is called, null when it was worked out. */
function root_of(v, column, cols) {
  const mine = (x) => !!x?.name && alike(x.name, column), before = (x, i) => (x?.w === "as" ? !mine(v[i - 2]) : x?.t === ")" || (x?.name && !WORDS_SQL.has(x.w)));
  const at = v.findIndex((x, i) => mine(x) && !["(", "."].includes(v[i + 1]?.t) && before(v[i - 1], i));
  if (at < 0) return /\(/.test(column) || v.some((x, i) => mine(x) && v[i + 1]?.t === ":") ? null : undefined;
  const end = v[at - 1].w === "as" ? at - 1 : at; let from = end, n = 0;
  while (from > 0) { const x = v[from - 1]; if (x.t === ")" || x.t === "]") n++; else if (x.t === "(" || x.t === "[") { if (--n < 0) break; } else if (!n && (x.t === "," || /^(select|distinct|all)$/.test(x.w))) break; from--; }
  const e = v.slice(from, end), of = new Set(); let cut_it = false;
  for (const [i, x] of e.entries()) {
    const next = e[i + 1], last = e[i - 1], kind = last?.t === "::" || last?.w === "as";
    if (x.text || x.number || ["(", ")", ",", ".", "::", "as", "from", "interval"].includes(x.w || x.t) || next?.t === ".") continue;
    if (x.t === "[" || x.t === "]" || x.t === ":") cut_it = true;
    else if (next?.t === "(" || kind) { if (!CUTS.has(x.w)) return null; if (!/^(cast|try_cast|varchar|text)$/.test(x.w)) cut_it = true; }
    else if (last?.number || last?.text || next?.w === "from") continue;                    // 15 minute, and year in extract(year from day)
    else if (cols.some((c) => alike(c.name, x.name || ""))) of.add(x.name.toLowerCase()); else return null;
  }
  return of.size === 1 ? { of: cols.find((c) => alike(c.name, [...of][0])).name, cut: cut_it } : null;
}
const MONTH = /^(19|20|21)\d\d(-\d\d(-\d\d)?)?$/;
/** A part of a chart as a filter, with where it comes from: a bar for `date_trunc('month', day) AS month` is all days of that month. */
async function rooted(t, p) {
  const a = await apart(t), r = a && root_of(a.v, p.column, a.from.flatMap((s) => s.cols)); if (!a || r === undefined) return p;
  const { column, ...rest } = p;
  if (!r) return { column, of: null, ...rest };
  const of = r.of === column ? {} : { of: r.of };
  if (!r.cut || !("is" in p)) return r.cut && typeof p.from === "number" ? { column, of: null, ...rest } : { column, ...of, ...rest };
  if (!MONTH.test(String(p.is))) return { column, of: null, ...rest };
  const [y, m, d] = String(p.is).split("-").map(Number), from = Date.UTC(y, (m || 1) - 1, d || 1), until = d ? from + 864e5 : m ? Date.UTC(y, m) : Date.UTC(y + 1, 0);
  return { column, of: r.of, is: p.is, from: moment(from), until: moment(until) };
}

/** A filter for one column, as SQL. The values travel apart from it: `put` keeps one, and gives its place. */
function holds({ name, type }, f, put) {
  const c = name_of(name), as = (t) => `TRY_CAST(${c} AS ${t})`, number = is_number(type), range = (x, from, until) => [f.from !== undefined && `${x} >= ${from()}`, f.until !== undefined && `${x} < ${until()}`].filter(Boolean).join(" AND ");
  if ("is" in f) {
    if (f.is === null) return type === "VARCHAR" ? `(${c} IS NULL OR ${c} = '')` : `${c} IS NULL`;
    if (typeof f.is === "number") return number ? `${c} = ${type === "FLOAT" ? `CAST(${put(f.is)} AS FLOAT)` : put(f.is)}` : `${as("DOUBLE")} = ${put(f.is)}`;
    return number || is_time(type) ? `${c} = TRY_CAST(${put(String(f.is))} AS ${type})` : `${type === "VARCHAR" ? c : `CAST(${c} AS VARCHAR)`} = ${put(String(f.is))}`;
  }
  if (typeof (f.from ?? f.until) === "number") return range(number ? c : as("DOUBLE"), () => put(f.from), () => put(f.until));
  // A day counts as soon as a part of it does.
  if (type === "DATE") return range(c, () => `CAST(${put(f.from.slice(0, 10))} AS DATE)`, () => `CAST(${put(f.until)} AS TIMESTAMP)`);
  const zone = /ZONE/.test(type), at = (x) => () => `CAST(${put(x() + (zone ? (x().length > 10 ? "" : " 00:00:00") + "+00" : ""))} AS ${zone ? "TIMESTAMPTZ" : "TIMESTAMP"})`;
  return range(is_time(type) ? c : as("TIMESTAMP"), at(() => f.from), at(() => f.until));
}
/**
 * The question of a tile, asked about what the filters leave: as if its files, tables and keys had only those rows. Where they do not know the
 * column, its answer may. `left` are the filters that neither knows, `all` those that there are, and `times` the columns of time to choose from.
 */
async function narrowed(b, t, i) {
  const only = (b.only || []).filter((f) => f.tile !== i), span = stretch(b.time), all = [...only.map((f) => f.column), ...(span ? ["time"] : [])], params = [], left = [], late = [];
  const plain = { query: t.query, params, left, all, times: [] }, a = all.length ? await apart(t) : null; if (!a) return { ...plain, left: all };
  const put = (x) => "$" + params.push(x), { v, from, query } = a, answer = () => columns_in(`(\n${query}\n)`, t.then);
  const inside = (name, f) => { const hit = from.map((s) => [s, s.cols.find((c) => alike(c.name, name))]).filter(([, c]) => c); for (const [s, c] of hit) s.only.push(holds(c, f, put)); return hit.length > 0; };
  const after = (c, f) => { if (c) late.push(holds(c, f, put)); return !!c; }, value = ({ from: x, until: y, ...f }) => ("is" in f ? f : { from: x, until: y }), span_of = ({ is, ...f }) => ("from" in f || "until" in f ? f : { is });
  for (const f of only) {
    if (f.of !== null && inside(f.of ?? f.column, f.of ? span_of(f) : value(f))) continue;
    if (after((await answer()).find((c) => alike(c.name, f.column)), value(f)) || (f.of && inside(f.column, value(f)))) continue;
    left.push(f.column);
  }
  let times = [];
  if (span) {
    // The column of time that the question speaks of, or else the first one. When a key expires says nothing about when it was.
    const said_in = (c) => v.some((x) => x.name && alike(x.name, c)); times = [...new Set(from.flatMap((s) => s.cols.filter((c) => is_time(c.type)).map((c) => c.name)))];
    const name = b.time.column || times.find(said_in) || times.find((c) => c !== "expires");
    if (!(name && inside(name, span)) && !after((await answer()).find((c) => (b.time.column ? alike(c.name, name) : is_time(c.type) && c.name !== "expires")), span)) left.push("time");
  }
  let q = query; for (const s of [...from].reverse()) if (s.only.length) q = `${q.slice(0, s.at)}(SELECT * FROM ${q.slice(s.at, s.end)} WHERE ${s.only.join(" AND ")})${s.as}${q.slice(s.end)}`;
  if (late.length) q = `SELECT * FROM (\n${q}\n) WHERE ${late.join(" AND ")}`;
  if (times.length < 2) times = [];
  return left.length === all.length ? { ...plain, times } : { query: q, params, left, all, times };
}
