"use strict";
// Boards: answers and charts side by side, asked again as often as you like. A board is a tab like the others.

const EVERY = [[0, "only when I say so"], [2, "every 2 seconds"], [10, "every 10 seconds"], [60, "every minute"], [600, "every 10 minutes"]];
const AMONG = 2000;
let board_wait, board_turn = 0;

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
  clearTimeout(board_wait); board_turn++;
  const tile = (t, i) => {
    const change = (f) => () => { f(); save_tabs(); show_board(); }, move = (d) => change(() => { b.tiles.splice(i, 1); b.tiles.splice(i + d, 0, t); });
    const small = (mark, title, f, off) => el("button", { class: "quiet", title, "aria-label": `${title}: ${t.title}`, onclick: f, disabled: !!off }, mark);
    return el("article", { class: t.wide ? "wide" : null }, el("header", {},
      el("input", { value: t.title, "aria-label": "Title", onchange: (e) => { t.title = e.target.value; save_tabs(); } }),
      small("←", "Further to the front", move(-1), i === 0), small("→", "Further to the back", move(1), i === b.tiles.length - 1), small(t.wide ? "⇥⇤" : "⇤⇥", t.wide ? "Narrow" : "Wide", change(() => { t.wide = !t.wide; })),
      small("✎", "Open the question", () => { add_tab(t.query + ";", t.title); $("b-then").value = t.then || ""; }), small("×", "Remove", change(() => b.tiles.splice(i, 1)))), el("div", { class: "tile" }));
  };
  fill(box, el("div", { class: "board-bar" }, el("button", { class: "go", onclick: () => run_board() }, "Refresh"),
    el("label", {}, "Asks again ", el("select", { onchange: (e) => { b.every = Number(e.target.value); save_tabs(); run_board(); } }, EVERY.map(([v, t]) => el("option", { value: String(v), selected: v === b.every }, t)))),
    el("button", { onclick: () => save_as(tab().name.replace(/[^\w -]+/g, " ").trim() + ".board.json", new Blob([JSON.stringify({ bloodkv: "board", name: tab().name, ...b }, null, 2)])) }, "Save as a file"),
    el("button", { title: "One file that shows this as it is now, without a server", onclick: () => save_as(file_name("html"), new Blob([whole_page(tab().name, [...box.querySelectorAll(".tile")].map((x, i) => `<article class="box"><h2 class="t">${safe_text(b.tiles[i].title)}</h2>${still(x)}</article>`).join("\n"))], { type: "text/html" })) }, "Save as a page"),
    document.fullscreenEnabled && el("button", { onclick: () => box.requestFullscreen() }, "Full screen"), el("span", { id: "board-note", role: "status" })),
  b.tiles.length ? el("div", { class: "tiles" }, b.tiles.map(tile)) : el("p", { class: "empty" }, "Nothing is pinned here yet. Ask something, then press Pin next to the answer."));
  run_board();
}

/** Asks everything once more, one after the other, and then waits. */
async function run_board() {
  const mine = tab(), turn = ++board_turn, b = mine.board, gone = () => turn !== board_turn || tab() !== mine;
  clearTimeout(board_wait);
  if (!b.tiles.length) return;
  if (!document.hidden && !$("sql").hidden) {
    for (const [i, t] of b.tiles.entries()) {
      const box = document.querySelectorAll("#b-board .tile")[i];
      let r, bad;
      // Whoever made it, a board only looks.
      try { if (!READS.test(t.query)) throw new Error("A board only shows what reads."); r = await sql(t.query, { rows: AMONG, readonly: true, ...(t.then ? { as_of: t.then } : {}) }); } catch (e) { bad = e.message; }
      if (gone()) return;
      try { if (bad) throw new Error(bad); draw_tile(t, r, box); } catch (e) { fill(box, el("pre", { class: "bad", role: "alert" }, e.message)); }
    }
    $("board-note").textContent = "As of " + new Date().toLocaleTimeString("en-GB");
  }
  if (b.every) board_wait = setTimeout(() => { if (!gone()) run_board(); }, b.every * 1000);
}

function draw_tile(t, r, box) {
  if (!r.columns) return fill(box, el("p", { class: "empty" }, "Done."));
  if (t.look === "plot") {
    const g = { ...r, only: {} }, p = (t.plot ||= first_plot(g, r.rows)), d = DRAW[p.kind](g, r.rows, p, Math.max(260, box.clientWidth - 2), 250);
    return fill(box, d.keys && legend(d.keys), d.svg, r.count > r.rows.length && el("p", { class: "note" }, `The first ${AMONG.toLocaleString("en-US")} of ${r.count.toLocaleString("en-US")} rows.`));
  }
  // One value alone is worth a large figure.
  if (r.columns.length === 1 && r.count === 1) { const x = r.rows[0][0], n = is_number(r.types[0]) && num(x); return fill(box, el("p", { class: "figure" }, n !== false && n !== null ? figure(n) : shown(x)), el("p", { class: "note" }, r.columns[0])); }
  const nums = r.types.map(is_number);
  fill(box, el("div", { class: "few" }, el("table", {}, el("thead", {}, el("tr", {}, r.columns.map((c, i) => el("th", { class: nums[i] ? "num" : null }, c)))), el("tbody", {}, r.rows.slice(0, 100).map((x) => el("tr", {}, x.map((v, i) => (/^(double|float)$/i.test(r.types[i]) && num(v) !== null ? el("td", { class: "num", title: shown(v) }, figure(num(v))) : el("td", { class: nums[i] ? "num" : null }, shown(v))))))))),
    r.count > 100 && el("p", { class: "note" }, `The first 100 of ${r.count.toLocaleString("en-US")} rows.`));
}

/** A board that somebody saved. It holds questions, which are only asked once it is open. */
function open_board(text) {
  let x; try { x = JSON.parse(text); } catch { throw new Error("This is not a board."); }
  if (x?.bloodkv !== "board" || !Array.isArray(x.tiles)) throw new Error("This is not a board.");
  const tiles = x.tiles.filter((t) => typeof t?.query === "string").map((t) => ({ title: String(t.title ?? ""), query: t.query, look: t.look === "plot" ? "plot" : "rows", ...(t.wide ? { wide: true } : {}), ...(typeof t.then === "string" ? { then: t.then } : {}),
    ...(t.plot && Object.hasOwn(PLOTS, t.plot.kind) ? { plot: { kind: t.plot.kind, x: Number(t.plot.x) || 0, y: (Array.isArray(t.plot.y) ? t.plot.y : []).map(Number), by: Number(t.plot.by ?? -1), z: Number(t.plot.z ?? -1) } } : {}) }));
  bench.tabs.push({ name: String(x.name || "Board").slice(0, 60), text: "", board: { every: EVERY.some(([v]) => v === x.every) ? x.every : 0, tiles } });
  bench.at = bench.tabs.length - 1; save_tabs(); show_tab();
}
