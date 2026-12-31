"use strict";
// Notebooks: SQL, words and charts, one below the other. A notebook is a plain .sql file with `-- %%` between its cells, so it
// can be compared and committed like code, and runs anywhere else, too. It is a tab like the others.

const MARK = /^-- ?%%(.*)$/m, SHOWN = 200;
const is_note = (t) => !t.board && !t.flat && MARK.test(t.text);

/** The cells of a text. What stands before the first mark is one as well. */
function cells_of(text) {
  const v = [];
  for (const l of text.replace(/\r/g, "").split("\n")) {
    const m = l.match(MARK);
    if (m) {
      const words = /^\s*\[?(markdown|md)\b/i.test(m[1]), j = words ? null : m[1].match(/\{.*\}\s*$/); let more = {};
      if (j) try { more = JSON.parse(j[0]); } catch { }
      v.push({ words, title: words ? "" : m[1].slice(0, j && Object.keys(more).length ? j.index : undefined).trim(), chart: chart_of(more), fold: more.fold === true, body: [] });
    } else if (v.length || l.trim()) { if (!v.length) v.push({ words: false, title: "", chart: null, fold: false, body: [] }); v.at(-1).body.push(v.at(-1).words ? l.replace(/^-- ?/, "") : l); }
  }
  return v.map(({ body, ...c }) => ({ ...c, text: body.join("\n").replace(/^\s*\n|\s+$/g, "") }));
}
/** A chart as it stands in the text: by the names of columns. */
function chart_of(x) {
  if (!Object.hasOwn(PLOTS, x?.chart)) return null;
  const t = (y) => (typeof y === "string" ? y : undefined);
  return { chart: x.chart, x: t(x.x), y: (Array.isArray(x.y) ? x.y : [x.y]).filter(t), by: t(x.by), shade: t(x.shade) };
}
function text_of(cells) {
  return cells.map((c) => {
    if (c.words) return "-- %% [markdown]\n" + c.text.split("\n").map((l) => ("-- " + l).trimEnd()).join("\n");
    const more = { ...(c.chart || {}), ...(c.fold ? { fold: true } : {}) };
    return ["-- %%", c.title, Object.keys(more).length && JSON.stringify(more)].filter(Boolean).join(" ") + "\n" + c.text;
  }).join("\n\n") + "\n";
}
const chart_from = (g, p) => { const n = (i) => (i >= 0 ? g.columns[i] : undefined); return { chart: p.kind, x: n(p.x), y: p.y.map(n), by: n(p.by), ...(p.kind === "heat" ? { shade: n(p.z) } : {}) }; };
/** The same for an answer whose columns may have changed since. */
function plot_from(g, c) {
  const at = (n) => g.columns.indexOf(n), x = at(c.x), y = c.y.map(at).filter((i) => i >= 0);
  if (x < 0 || (!y.length && !["histogram", "heat"].includes(c.chart))) return { ...first_plot(g, g.rows), kind: c.chart };
  return { kind: c.chart, x, y, by: at(c.by), z: at(c.shade) };
}

// ---- words ----

const LINK = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\*[^*\s][^*]*\*)|\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g;
function inline(t) {
  const v = []; let at = 0;
  for (const m of t.matchAll(LINK)) {
    v.push(t.slice(at, m.index)); at = m.index + m[0].length;
    v.push(m[1] ? el("code", {}, m[1].slice(1, -1)) : m[2] ? el("strong", {}, inline(m[2].slice(2, -2))) : m[3] ? el("em", {}, inline(m[3].slice(1, -1))) : el("a", { href: m[5], target: "_blank", rel: "noopener noreferrer" }, m[4]));
  }
  return [...v, t.slice(at)];
}
/** The part of Markdown that notes are made of. */
function marked(text) {
  const l = text.split("\n"), v = []; let i = 0;
  const while_is = (r, f) => { const some = []; while (i < l.length && r.test(l[i])) some.push(f(l[i++])); return some; };
  while (i < l.length) {
    const h = l[i].match(/^(#{1,4}) +(.*)$/), row = (x) => x.trim().replace(/^\||\|$/g, "").split("|").map((y) => y.trim());
    if (!l[i].trim()) i++;
    else if (h) { v.push(el("h" + h[1].length, {}, inline(h[2]))); i++; }
    else if (/^```/.test(l[i])) { i++; const some = while_is(/^(?!```)/, (x) => x); i++; v.push(el("pre", {}, some.join("\n"))); }
    else if (/^\s*[-*] /.test(l[i])) v.push(el("ul", {}, while_is(/^\s*[-*] /, (x) => el("li", {}, inline(x.replace(/^\s*[-*] /, ""))))));
    else if (/^\s*\d+[.)] /.test(l[i])) v.push(el("ol", {}, while_is(/^\s*\d+[.)] /, (x) => el("li", {}, inline(x.replace(/^\s*\d+[.)] /, ""))))));
    else if (/^> ?/.test(l[i])) v.push(el("blockquote", {}, inline(while_is(/^> ?/, (x) => x.replace(/^> ?/, "")).join(" "))));
    else if (/^\|/.test(l[i]) && /^\|[\s:|-]+$/.test(l[i + 1] || "")) { const heads = row(l[i]); i += 2; v.push(el("table", {}, el("thead", {}, el("tr", {}, heads.map((x) => el("th", {}, inline(x))))), el("tbody", {}, while_is(/^\|/, (x) => el("tr", {}, row(x).map((y) => el("td", {}, inline(y)))))))); }
    else if (/^(---+|\*\*\*+)$/.test(l[i])) { v.push(el("hr")); i++; }
    else { const some = [l[i++]]; while (i < l.length && l[i].trim() && !/^(#{1,4} |```|\s*[-*] |\s*\d+[.)] |> ?|\|)/.test(l[i])) some.push(l[i++]); v.push(el("p", {}, inline(some.join(" ")))); }
  }
  return v;
}

// ---- the page ----

function show_note() {
  const t = tab(), box = $("b-note");
  t.cells ||= cells_of(t.text);
  const keep = () => { t.text = text_of(t.cells); save_tabs(); }, again = () => { keep(); show_note(); };
  const add = (i, words) => { t.cells.splice(i, 0, { words, title: "", chart: null, fold: false, text: "", fresh: true }); again(); };
  const cell = (c, i) => {
    const small = (mark, title, f, off) => el("button", { class: "quiet", title, "aria-label": `${title}: cell ${i + 1}`, onclick: f, disabled: !!off }, mark), move = (d) => () => { t.cells.splice(i, 1); t.cells.splice(i + d, 0, c); again(); };
    const tools = [small("↑", "Up", move(-1), i === 0), small("↓", "Down", move(1), i === t.cells.length - 1), small("×", "Remove", () => { t.cells.splice(i, 1); again(); })];
    const dye = el("pre", { "aria-hidden": "true" }), ink = el("textarea", { value: c.text, spellcheck: c.words ? "true" : "false", autocomplete: "off", autocapitalize: "off", rows: "1", "aria-label": `${c.words ? "Text" : "SQL"} of cell ${i + 1}`, placeholder: c.words ? "Some words. # Heading, **bold**, - list" : "SELECT …" }), pen = el("div", { class: "pen" }, dye, ink);
    const paint_it = () => fill(dye, c.words ? c.text + "\n" : dyed(c.text));
    ink.addEventListener("input", () => { c.text = ink.value; if (MARK.test(c.text)) { t.text = text_of(t.cells); t.cells = null; return show_note(); } paint_it(); keep(); });
    paint_it();
    if (c.words) {
      const read_it = el("div", { class: "words", tabindex: "0", title: "Click to change", onclick: (e) => { if (!e.target.closest("a")) turn(true); }, onkeydown: (e) => { if (e.key === "Enter" && e.target === read_it) { e.preventDefault(); turn(true); } } });
      const turn = (write) => { fill(read_it, marked(c.text)); read_it.hidden = write; pen.hidden = !write; if (write) ink.focus(); };
      ink.addEventListener("blur", () => c.text.trim() && turn(false)); ink.addEventListener("keydown", (e) => { if (e.key === "Escape" || (e.key === "Enter" && (e.ctrlKey || e.metaKey))) { e.preventDefault(); ink.blur(); } });
      turn(!c.text.trim()); return el("article", { class: "wordy" }, el("header", {}, el("span", { class: "gap" }), tools), read_it, pen);
    }
    const got = el("div", { class: "got", "data-cell": String(i) });
    ink.addEventListener("keydown", (e) => { if (e.key !== "Enter" || !(e.ctrlKey || e.metaKey || e.shiftKey)) { if (e.key === "Tab" && !e.shiftKey && !e.ctrlKey) { e.preventDefault(); ink.setRangeText("  ", ink.selectionStart, ink.selectionEnd, "end"); ink.dispatchEvent(new Event("input")); } return; }
      e.preventDefault(); safe(run_cells)([c]); if (e.shiftKey) document.querySelectorAll("#b-note .pen textarea")[i + 1]?.focus(); });
    // What is chosen for a chart stays with the cell.
    got.addEventListener("change", () => { if (c.chart && c.got?.plot) { c.chart = chart_from(c.got, c.got.plot); keep(); } });
    pen.hidden = c.fold;
    const art = el("article", {}, el("header", {}, el("input", { value: c.title, placeholder: `Cell ${i + 1}`, "aria-label": `Title of cell ${i + 1}`, onchange: (e) => { c.title = e.target.value.replace(/[{}]/g, ""); keep(); } }),
      el("button", { class: "run", "aria-label": `Run cell ${i + 1}`, title: "Ctrl or ⌘ and Enter; with Shift, on to the next", onclick: () => safe(run_cells)([c]) }, "Run"),
      el("button", { class: "quiet", "aria-pressed": String(!!c.chart), "aria-label": `Chart: cell ${i + 1}`, onclick: () => { if (c.chart) c.chart = null; else { const g = c.got?.columns?.length ? c.got : null; c.chart = g ? chart_from(g, first_plot(g, g.rows)) : { chart: "bar", x: undefined, y: [], by: undefined }; if (g) g.plot = null; } again(); } }, "Chart"),
      small(c.fold ? "Show SQL" : "Hide SQL", c.fold ? "Shows the question" : "Hides the question", () => { c.fold = !c.fold; again(); }), tools), pen, got);
    safe(draw_cell)(c, got); return art;
  };
  const adder = (i) => el("div", { class: "adder" }, el("button", { class: "quiet", onclick: () => add(i, false) }, "+ SQL"), el("button", { class: "quiet", onclick: () => add(i, true) }, "+ Text"));
  fill(box, el("div", { class: "board-bar" }, el("button", { class: "go", id: "note-all", onclick: () => safe(run_cells)(t.cells.filter((c) => !c.words)) }, "Run all"), el("button", { id: "note-stop", hidden: true, onclick: stop_it }, "Stop"),
    el("button", { onclick: () => { t.flat = true; t.cells = null; save_tabs(); show_tab(); } }, "As plain SQL"),
    el("select", { "aria-label": "Save the notebook", onchange: (e) => { const v = e.target.value; e.target.value = ""; if (v === "link") safe(copy_link)(); else if (v) safe(save_note)(v); } }, el("option", { value: "" }, "Save"), [["sql", "as .sql, to go on later"], ["html", "as a page to show around"], ["md", "as Markdown"], ["ipynb", "for Jupyter"], ["link", "as a link, copied"]].map(([v, n]) => el("option", { value: v }, n))), el("span", { id: "note-state", role: "status" })),
    el("div", { class: "cells" }, t.cells.flatMap((c, i) => [cell(c, i), adder(i + 1)]), !t.cells.length && adder(0)));
  const n = t.cells.findIndex((c) => c.fresh); if (n >= 0) { delete t.cells[n].fresh; box.querySelectorAll(".pen textarea")[n].focus(); }
}

async function draw_cell(c, box) {
  const g = c.got;
  if (!g) return fill(box);
  if (g.error) return fill(box, el("pre", { class: "bad", role: "alert" }, g.error));
  if (!g.columns.length) return fill(box, el("p", { class: "note" }, `Done in ${took(g.ms)}.`));
  if (c.chart) {
    // One that was only switched on gets what suits the answer best.
    if (!c.chart.x && !c.chart.y.length) { g.plot = first_plot(g, g.rows); c.chart = chart_from(g, g.plot); const t = tab(); if (t.cells?.includes(c)) { t.text = text_of(t.cells); save_tabs(); } }
    g.plot ||= plot_from(g, c.chart); return plot_view(g, box);
  }
  draw_tile({ look: "rows" }, g, box); box.append(el("p", { class: "note" }, `${g.count.toLocaleString("en-US")} row${g.count === 1 ? "" : "s"} · ${took(g.ms)}`));
}

/** Runs cells one after the other, and stops at the first that fails. */
async function run_cells(list) {
  if (bench.busy) return;
  const mine = tab(), all = mine.cells, box = (c) => (tab() === mine ? document.querySelector(`#b-note .got[data-cell="${all.indexOf(c)}"]`) : null), say = (x) => { if (tab() === mine) $("note-state").textContent = x; };
  const busy = (on) => { bench.busy = on; if (tab() === mine && $("note-all")) { $("note-all").hidden = on; $("note-stop").hidden = !on; } };
  busy(true); let bad = false; const from = performance.now();
  try {
    if (bench.flag) Atomics.store(new Int32Array(bench.flag), 0, 0);
    for (const [i, c] of list.entries()) {
      say(`Running ${i + 1} of ${list.length}…`); c.got = null; const start = performance.now();
      try {
        c.got = { columns: [], types: [], rows: [], count: 0, ms: 0, only: {} };
        for (const query of await cut_up(c.text)) { const r = await sql(query, { rows: AMONG }), ms = performance.now() - start; if (r.columns) c.got = { ...r, query, ms, only: {}, plot: null }; else c.got.ms = ms; remember({ query, ms: Math.round(ms), rows: r.count ?? 0, when: Date.now() }); }
      } catch (e) { c.got = { error: e.message, columns: [] }; bad = true; }
      const b = box(c); if (b) await draw_cell(c, b);
      if (bad) break;
    }
  } finally { busy(false); }
  say(bad ? "Stopped at a mistake." : `Done in ${took(performance.now() - from)}.`);
  await take_made(); refresh_tables();
}

// ---- to take away ----

/** What a part of the page shows, without what can be pressed, and with its colours in it. */
function still(box) {
  const c = box.cloneNode(true), from = [...box.querySelectorAll("svg")], to = [...c.querySelectorAll("svg")];
  from.forEach((s, i) => to[i].replaceWith(picture(s)));
  for (const x of c.querySelectorAll("button, input, select, textarea, .plot-by, [hidden]")) x.remove();
  for (const x of [c, ...c.querySelectorAll("*")]) for (const a of ["tabindex", "title", "role", "data-cell", "data-part", "aria-pressed"]) x.removeAttribute(a);
  // Colours of a legend are names of the style sheet's.
  const now = [...box.querySelectorAll(".keys i")]; [...c.querySelectorAll(".keys i")].forEach((x, i) => { x.style.background = getComputedStyle(now[i]).backgroundColor; });
  return c.innerHTML;
}
const safe_text = (t) => String(t).replace(/[&<>"]/g, (x) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[x]);
/** One file that shows this anywhere, without a server and without a script. */
function whole_page(title, body) {
  const s = getComputedStyle(document.documentElement), v = (n) => s.getPropertyValue(n).trim();
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:"><title>${safe_text(title)}</title>
<style>body { margin: 0; background: ${v("--bg")}; color: ${v("--ink")}; font: 15px/1.55 system-ui, sans-serif; } main { max-width: 900px; margin: 0 auto; padding: 32px 20px 60px; } article { margin: 0 0 22px; } article.box { background: ${v("--card")}; border: 1px solid ${v("--edge")}; border-radius: 10px; padding: 12px 16px; }
a { color: inherit; } h2.t { font-size: 15px; margin: 0 0 8px; } pre { overflow: auto; font: 13px/1.5 ui-monospace, monospace; margin: 0 0 10px; } details { margin: 0 0 10px; color: ${v("--soft")}; } summary { cursor: pointer; font-size: 13px; } .note, footer { color: ${v("--soft")}; font-size: 12px; margin: 8px 0 0; } .figure { font-size: 40px; font-weight: 600; margin: 6px 0 0; } .bad { color: ${v("--blood-ink")}; }
table { border-collapse: collapse; font-size: 13px; } .few { overflow: auto; } th, td { text-align: left; padding: 4px 14px 4px 0; border-bottom: 1px solid ${v("--edge")}; } .num { text-align: right; font-variant-numeric: tabular-nums; } svg { max-width: 100%; height: auto; } .keys { list-style: none; display: flex; flex-wrap: wrap; gap: 4px 16px; padding: 0; font-size: 12px; } .keys i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 6px; } code { font-family: ui-monospace, monospace; } blockquote { margin: 0; padding-left: 14px; border-left: 3px solid ${v("--edge")}; }</style></head>
<body><main>
${body}
<footer>${safe_text(title)} · ${new Date().toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}</footer>
</main></body></html>
`;
}
const file_name = (end) => (tab().name.replace(/[^\w -]+/g, " ").trim() || "notebook") + "." + end;

function save_note(how) {
  const t = tab(), boxes = [...$("b-note").querySelectorAll("article")], out_of = (c) => (c.got?.columns?.length ? { heads: c.got.columns, types: c.got.types, rows: c.got.rows.slice(0, SHOWN) } : null);
  const made = {
    sql: () => text_of(t.cells),
    html: () => whole_page(t.name, t.cells.map((c, i) => (c.words ? `<article>${still(boxes[i].querySelector(".words"))}</article>` : `<article class="box">${c.title ? `<h2 class="t">${safe_text(c.title)}</h2>` : ""}${c.fold ? `<details><summary>SQL</summary><pre>${safe_text(c.text)}</pre></details>` : `<pre>${safe_text(c.text)}</pre>`}${still(boxes[i].querySelector(".got"))}</article>`)).join("\n")),
    md: () => t.cells.map((c) => { if (c.words) return c.text; const g = out_of(c); return `${c.title ? `### ${c.title}\n\n` : ""}\`\`\`sql\n${c.text}\n\`\`\`${g ? "\n\n" + AS.markdown(g).trimEnd() + (c.got.count > SHOWN ? `\n\nThe first ${SHOWN} of ${c.got.count} rows.` : "") : ""}`; }).join("\n\n") + "\n",
    ipynb: () => JSON.stringify({ nbformat: 4, nbformat_minor: 5, metadata: { language_info: { name: "sql" } }, cells: t.cells.map((c, i) => {
      const lines = (x) => x.split(/(?<=\n)/), id = "cell-" + (i + 1);
      if (c.words) return { id, cell_type: "markdown", metadata: {}, source: lines(c.text) };
      const g = out_of(c), pic = c.chart && boxes[i].querySelector(".got svg.chart");
      const data = g && { ...(pic ? { "image/svg+xml": new XMLSerializer().serializeToString(picture(pic)) } : { "text/html": `<table><thead><tr>${g.heads.map((h) => `<th>${safe_text(h)}</th>`).join("")}</tr></thead><tbody>${g.rows.map((r) => `<tr>${r.map((x) => `<td>${safe_text(shown(x))}</td>`).join("")}</tr>`).join("")}</tbody></table>` }), "text/plain": AS.markdown(g) };
      return { id, cell_type: "code", metadata: {}, execution_count: null, source: lines("%%sql\n" + (c.title ? `-- ${c.title}\n` : "") + c.text), outputs: data ? [{ output_type: "display_data", metadata: {}, data }] : [] };
    }) }, null, 1),
  };
  save_as(file_name(how), new Blob([made[how]()], { type: { html: "text/html", md: "text/markdown", ipynb: "application/x-ipynb+json", sql: "application/sql" }[how] }));
}

const FIRST_NOTE = "-- %% [markdown]\n-- # A notebook\n-- Words and questions, one below the other. Click here to change this text.\n\n-- %% How a day looks {\"chart\":\"bar\",\"x\":\"hour\",\"y\":[\"visits\"]}\nSELECT h AS hour, round(50 + 40 * sin(h / 3.8), 1) AS visits\nFROM range(24) t(h)\n";
function new_note(text = FIRST_NOTE, name) { let n = 1; while (bench.tabs.some((x) => x.name === "Notebook " + n)) n++; bench.tabs.push({ name: name || "Notebook " + n, text }); bench.at = bench.tabs.length - 1; save_tabs(); show_tab(); }

// ---- links ----

const packed = async (d, how) => new Uint8Array(await new Response(new Blob([d]).stream().pipeThrough(how)).arrayBuffer());
/** A link that opens this text on the same server. Whoever follows it sees the question, and an answer only if they may ask. */
async function copy_link() {
  const t = tab(), d = await packed(new TextEncoder().encode(JSON.stringify([t.name, t.text])), new CompressionStream("deflate-raw"));
  if (d.length > 20000) throw new Error("This is too long for a link. Save it as a file instead.");
  await copy_text(location.href.split("#")[0] + "#sql=" + btoa(String.fromCharCode(...d)).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", ""));
  $(is_note(t) ? "note-state" : "b-state").textContent = "The link is copied.";
}
/** A page that did not come over HTTPS may not use the clipboard, but it may copy what is selected. */
async function copy_text(t) {
  if (navigator.clipboard) return navigator.clipboard.writeText(t);
  const a = el("textarea", { value: t, readonly: true, class: "aside" }); document.body.append(a); a.select(); const ok = document.execCommand("copy"); a.remove();
  if (!ok) throw new Error("The browser does not let this page copy.");
}
/** What came with a link. A question is shown, not asked: who made the link is not who runs it. */
async function unpack_link(x) {
  let name = x.get("as") || "From a link", text = x.get("ask");
  if (x.get("sql")) try {
    const out = new DecompressionStream("deflate-raw"), d = Uint8Array.from(atob(x.get("sql").replaceAll("-", "+").replaceAll("_", "/")), (c) => c.charCodeAt(0)), r = new Blob([d]).stream().pipeThrough(out).getReader(), v = []; let n = 0;
    for (;;) { const { done, value } = await r.read(); if (done) break; n += value.length; if (n > 1 << 20) throw 0; v.push(value); }
    [name, text] = JSON.parse(await new Blob(v).text());
  } catch { throw new Error("This link is damaged."); }
  if (typeof text === "string" && text) { name = String(name).slice(0, 40); const i = bench.tabs.findIndex((t) => t.text === text && t.name === name); if (i < 0) return MARK.test(text) ? new_note(text, name) : add_tab(text, name); bench.at = i; save_tabs(); return show_tab(); }
  const file = x.get("file"); if (file && !file.includes("://")) await show_file(file);
}
