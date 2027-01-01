"use strict";
// Charts for the workbench. One axis each, colours in a fixed order, at most eight of them, and what does not fit is "Other".

const PLOTS = { bar: "Bars", stack: "Stacked bars", line: "Lines", area: "Areas", dots: "Points", pie: "Parts", heat: "Heat map", histogram: "Distribution" };
const MOST = 20000;
const num = (x) => (x === null || x === "" ? null : Number.isFinite(Number(x)) ? Number(x) : null);
const time_of = (x) => { if (x === null) return null; const t = String(x); if (/^\d{4}-\d\d-\d\d$/.test(t)) return Date.parse(t + "T00:00:00Z"); const z = t.match(/[+-]\d\d(:?\d\d)?$/); return Date.parse(t.replace(" ", "T") + (z && t.length > 13 ? (z[1] ? "" : ":00") : "Z")); };
const figure = (x) => (Math.abs(x) >= 1e6 ? short(Math.abs(x)).replace(/^/, x < 0 ? "-" : "") : x.toLocaleString("en-US", { maximumFractionDigits: Math.abs(x) < 1 ? 4 : 2 }));

/** The first look at an answer: which chart shows it best. */
function first_plot(g, rows) {
  const n = g.types.map((t, i) => (is_number(t) ? i : -1)).filter((i) => i >= 0), t = g.types.findIndex(is_time), w = g.types.findIndex((x, i) => !is_number(x) && !is_time(x) && i >= 0);
  // A column of numbers whose name says that it is a place on a line.
  const step = n.find((i) => /^(year|month|week|day|hour|minute|x|id|n|rank|bucket)$/i.test(g.columns[i]) && n.length > 1);
  if (!n.length) return { kind: "bar", x: 0, y: [], by: -1 };
  if (t >= 0) return { kind: "line", x: t, y: w >= 0 ? [n[0]] : n.slice(0, 8), by: w };
  if (w >= 0) { const other = g.types.findIndex((x, i) => i > w && !is_number(x) && !is_time(x)); return { kind: other >= 0 ? "stack" : "bar", x: w, y: other >= 0 ? [n[0]] : n.slice(0, 1), by: other }; }
  if (step !== undefined) return { kind: rows.length > 12 ? "line" : "bar", x: step, y: n.filter((i) => i !== step).slice(0, 8), by: -1 };
  if (n.length >= 2) return { kind: "dots", x: n[0], y: [n[1]], by: -1 };
  return { kind: "histogram", x: n[0], y: [], by: -1 };
}

async function plot_rows(g) {
  if (whole(g)) return g.rows;
  return g.some ||= (await sql(`SELECT * FROM ${await local(g)} LIMIT ${MOST}`, { rows: MOST })).rows;
}

async function plot_view(g, box) {
  const rows = await plot_rows(g), p = (g.plot ||= first_plot(g, rows));
  p.z ??= p.y[0] ?? -1;
  const pick = (label, key, list, none) => el("label", {}, label + " ", el("select", { onchange: (e) => { p[key] = key === "kind" ? e.target.value : Number(e.target.value); plot_view(g, box); } }, none && el("option", { value: "-1" }, none), list.map(([v, t]) => el("option", { value: String(v), selected: String(p[key]) === String(v) }, t))));
  const cols = g.columns.map((c, i) => [i, c]), nums = cols.filter(([i]) => is_number(g.types[i]));
  const ys = !["histogram", "heat"].includes(p.kind);
  const bar = el("div", { class: "plot-by" }, pick("Chart", "kind", Object.entries(PLOTS)), pick(p.kind === "histogram" ? "Of" : p.kind === "pie" ? "Parts" : "Across", "x", p.kind === "histogram" ? nums : cols),
    ys && el("fieldset", {}, el("legend", {}, p.kind === "pie" ? "Size" : "Up"), nums.filter(([i]) => i !== p.x || p.kind === "dots").map(([i, c]) => el("label", {}, el("input", { type: p.by >= 0 || p.kind === "dots" || p.kind === "pie" ? "radio" : "checkbox", name: "up", checked: p.y.includes(i), onchange: (e) => { p.y = e.target.type === "radio" ? [i] : e.target.checked ? [...p.y, i].sort((a, b) => a - b).slice(0, 8) : p.y.filter((y) => y !== i); plot_view(g, box); } }), " " + c))),
    p.kind !== "histogram" && p.kind !== "pie" && pick(p.kind === "heat" ? "Down" : "One colour for each", "by", cols.filter(([i]) => i !== p.x), p.kind === "heat" ? "pick one" : "column"),
    p.kind === "heat" && pick("Shade", "z", nums, "how many"),
    el("button", { onclick: () => save_plot(box) }, "Save as SVG"));
  const room = el("div", { class: "plot-room" });
  fill(box, bar, room);
  const note = rows.length < g.count ? `The first ${rows.length.toLocaleString("en-US")} of ${g.count.toLocaleString("en-US")} rows. GROUP BY shows all of them.` : "";
  try { const d = DRAW[p.kind](g, rows, p, Math.max(320, room.clientWidth - 2), Math.max(260, room.clientHeight - 40)); fill(room, legend(d), d.svg, el("p", { class: "note" }, [d.note, note].filter(Boolean).join(" "))); }
  catch (e) { fill(room, el("p", { class: "empty" }, e.message)); }
}
const colour = (i) => `var(--c${(i % 8) + 1})`;
const legend = ({ keys = [], by, soft }, g) => (keys.length < 2 ? null : el("ul", { class: "keys" }, keys.map((k, i) => { const s = el("i"), one = by?.(i); s.style.background = soft && i === keys.length - 1 ? "var(--soft)" : colour(i); return el("li", {}, one ? choice(g, el("span", {}, s, k), [one], k) : [s, k]); })));

// On a board, a click on a part of a chart asks everywhere for only that. `g.choose` is there on boards alone, see board.js.

/** A part that can be pressed. `what` says for which values of which columns it stands, `show` how it looks when it is reached by keys. */
const choice = (g, e, what, name, value, show) => (g.choose && what.length && what.every(Boolean) ? g.choose(e, what, name, value, show) : e);
/** A part with what it says under the pointer, and what it stands for. */
const part = (g, e, value, name, ...what) => choice(g, hint_on(e, value, name), what, name, value, (r) => tip(r.left + r.width / 2, r.top - 8, value, name));
const moment = (t) => new Date(t).toISOString().replace("T", " ").replace(/(\.000)?Z$/, "").replace(/ 00:00:00$/, "");
/** Where the stretch of time ends that begins at a place: with the month when all of them are first days of a month, with the hour when all are full hours. */
function step_of(all) {
  const t = all.map((x) => new Date(x).toISOString()), each = (r) => t.every((x) => r.test(x)), every = (n) => all.every((x) => x % n === 0), more = all.length > 1, day = 864e5;
  const months = !each(/-01T00:00:00\.000Z$/) ? 0 : more && each(/-01-01T/) ? 12 : more && each(/-(01|04|07|10)-01T/) ? 3 : 1;
  if (months) return (x) => { const d = new Date(x); return d.setUTCMonth(d.getUTCMonth() + months); };
  const minutes = [720, 360, 240, 180, 120, 60, 30, 20, 15, 10, 5, 2, 1].find((m) => every(m * 6e4) && (more || m <= 60));
  const n = every(day) ? (more && all.every((x) => (x - all[0]) % (7 * day) === 0) ? 7 : 1) * day : minutes ? minutes * 6e4 : every(1000) ? 1000 : 0;
  return n ? (x) => x + n : null;
}
/** What the values of a column stand for, given all that are shown: each for itself, or for a stretch of time. */
function stands(g, i, all) {
  const column = g.columns[i], one = (x) => (x !== null && typeof x === "object" ? null : { column, is: x === "" || x === undefined ? null : x });
  const times = is_time(g.types[i]) ? [...new Set(all.map(time_of))].filter((t) => t !== null && !Number.isNaN(t)) : [], end = times.length ? step_of(times) : null;
  return end ? (x) => (x === null ? one(x) : { column, from: moment(time_of(x)), until: moment(end(time_of(x))), ...(times.length === 1 ? { lone: true } : {}) }) : one;
}

/** Rows as series: for each colour the values at each place on the x-axis. */
function series_of(g, rows, p, sorted) {
  if (!p.y.length) throw new Error("Pick a column with numbers.");
  const x_time = is_time(g.types[p.x]), x_num = is_number(g.types[p.x]), at = new Map(), names = new Map(), raw = new Map(), tone = new Map();
  if (p.by >= 0) for (const r of rows) { const k = shown(r[p.by]) || "(empty)"; tone.set(k, r[p.by]); names.set(k, (names.get(k) || 0) + Math.abs(num(r[p.y[0]]) || 0)); }
  // The largest keep their own colour, by name, so that a filter does not repaint them.
  let keys = p.by < 0 ? p.y.map((i) => g.columns[i]) : [...names].sort((a, b) => b[1] - a[1]).slice(0, names.size > 8 ? 7 : 8)
    .map(([k]) => k).sort((a, b) => (a === "(empty)") - (b === "(empty)") || (a < b ? -1 : 1));
  const other = names.size > 8; if (other) keys = [...keys, "Other"];
  const place = new Map(keys.map((k, i) => [k, i]));
  let twice = false;
  const put = (x, i, v) => { let e = at.get(x); if (!e) at.set(x, (e = Array(keys.length).fill(null))); if (v === null) return; if (e[i] !== null && !(other && i === keys.length - 1)) twice = true; e[i] = (e[i] ?? 0) + v; };
  for (const r of rows) {
    const x = x_time ? time_of(r[p.x]) : x_num ? num(r[p.x]) : shown(r[p.x]) || "(empty)";
    if (x === null || Number.isNaN(x)) continue;
    raw.set(x, r[p.x]);
    if (p.by < 0) p.y.forEach((c, i) => put(x, i, num(r[c]))); else put(x, place.get(shown(r[p.by]) || "(empty)") ?? keys.length - 1, num(r[p.y[0]]));
  }
  let xs = [...at.keys()]; if (sorted && (x_time || x_num)) xs.sort((a, b) => a - b);
  const across = g.choose && stands(g, p.x, [...raw.values()]), tones = g.choose && p.by >= 0 && stands(g, p.by, [...tone.values()]);
  return { keys, xs, at, x_time, x_num, of: (x) => (across ? across(raw.get(x)) : null), by: tones ? (j) => (other && j === keys.length - 1 ? null : tones(tone.get(keys[j]))) : null, note: twice ? "Several rows for the same place are added up." : "" };
}
const range_text = (x, f = figure) => (x.from === x.to ? f(x.from) : `${f(x.from)} to ${f(x.to)}`);
const day = (t, wide) => { const d = new Date(t).toISOString(); return !wide ? moment(t) : wide > 3 * 365 * 864e5 ? d.slice(0, 4) : wide > 90 * 864e5 ? d.slice(0, 7) : wide > 3 * 864e5 ? d.slice(5, 10) : wide > 36e5 ? d.slice(11, 16) : d.slice(11, 19); };
/** Round numbers from below the lowest to above the highest. */
function ticks(lo, hi, n = 5) {
  if (lo === hi) { lo = Math.min(0, lo); hi = hi || 1; if (lo === hi) hi = lo + 1; }
  const raw = (hi - lo) / n, p = 10 ** Math.floor(Math.log10(raw)), s = [1, 2, 2.5, 5, 10].find((m) => m * p >= raw) * p, v = [];
  for (let x = Math.floor(lo / s) * s; ; x += s) { v.push(Number(x.toPrecision(12))); if (x >= hi - s * 1e-9) return v; }
}
const label = (x, y, t, props = {}) => { const e = svg("text", { x, y, ...props }); e.textContent = t; return e; };
const cut = (t, n) => (t.length > n ? t.slice(0, n - 1) + "…" : t);

/** The paper: a scale on the left, lines across, names below. */
function paper(W, H, lo, hi, name) {
  const v = ticks(lo, hi), a = v[0], b = v.at(-1), L = Math.max(...v.map((x) => figure(x).length)) * 7 + 16, T = 12, B = H - 30, R = W - 14;
  const y = (x) => B - ((x - a) / (b - a)) * (B - T);
  const s = svg("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": name });
  for (const x of v) s.append(svg("line", { class: x === 0 ? "base" : "grid", x1: L, x2: R, y1: y(x), y2: y(x) }), label(L - 8, y(x) + 4, figure(x), { "text-anchor": "end" }));
  return { s, y, L, R, T, B, a, b };
}
function under(q, places, W) { const step = Math.ceil(places.reduce((m, [, t]) => Math.max(m, cut(t, 18).length * 7 + 14), 0) / Math.max(1, (q.R - q.L) / places.length)); places.forEach(([x, t], i) => { if (i % step === 0) q.s.append(label(Math.max(q.L, Math.min(q.R, x)), q.B + 18, cut(t, 18), { "text-anchor": "middle" })); }); }
const hint_on = (e, value, what) => { e.addEventListener("pointermove", (x) => tip(x.clientX, x.clientY - 24, value, what)); e.addEventListener("pointerleave", () => { $("tip").hidden = true; }); return e; };
/** A bar whose far end is round. */
const bar_path = (x, w, y0, y1, r) => { const up = y1 < y0, k = Math.min(r, w / 2, Math.abs(y1 - y0)), d = up ? 1 : -1; return `M${x} ${y0}V${y1 + d * k}Q${x} ${y1} ${x + k} ${y1}H${x + w - k}Q${x + w} ${y1} ${x + w} ${y1 + d * k}V${y0}Z`; };

function bars(g, rows, p, W, H, stacked) {
  const d = series_of(g, rows, p, true), many = d.xs.length > 200, xs = many ? d.xs.slice(0, 200) : d.xs, k = d.keys.length;
  const label_of = (x) => (d.x_time ? day(x, d.xs.at(-1) - d.xs[0]) : d.x_num ? figure(x) : x);
  const long = !stacked && k === 1 && !d.x_time && !d.x_num && (g.lying || Math.max(...xs.map((x) => x.length)) * 7 + 12 > W / xs.length) && xs.length <= 60;
  if (long) return lying(d, xs, W, g);
  const vals = xs.map((x) => d.at.get(x)), tops = stacked ? vals.map((v) => v.reduce((a, b) => a + Math.max(0, b ?? 0), 0)) : vals.flat(), lows = stacked ? vals.map((v) => v.reduce((a, b) => a + Math.min(0, b ?? 0), 0)) : vals.flat();
  const q = paper(W, H, Math.min(0, ...lows), Math.max(0, ...tops), "Bars"), slot = (q.R - q.L) / Math.max(1, xs.length), w = stacked ? Math.min(48, Math.max(1, slot * 0.7)) : Math.min(48, Math.max(1, (slot * 0.76) / k - 2));
  xs.forEach((x, i) => {
    const mid = q.L + slot * (i + 0.5); let up = 0, down = 0;
    vals[i].forEach((v, j) => {
      if (v === null || v === 0) return;
      let e;
      if (stacked) { const from = v > 0 ? up : down; if (v > 0) up += v; else down += v; const y0 = q.y(from), y1 = q.y(from + v), last = !vals[i].slice(j + 1).some((z) => z && z > 0 === v > 0), gap = Math.abs(y0 - y1) > 4 ? 2 : 0; e = svg("path", { d: last ? bar_path(mid - w / 2, w, y0, y1 , 4) : `M${mid - w / 2} ${y0}V${y1 + (y1 < y0 ? gap : -gap)}H${mid + w / 2}V${y0}Z` }); }
      else e = svg("path", { d: bar_path(mid - (k * (w + 2) - 2) / 2 + j * (w + 2), w, q.y(0), q.y(v), 4) });
      e.style.fill = k === 1 ? "var(--blood)" : colour(j);
      // One that stands alone can be hit above it, too.
      if (g.choose && k === 1) e = svg("g", {}, svg("rect", { x: mid - slot / 2, y: q.T, width: slot, height: q.B - q.T, fill: "transparent" }), e);
      q.s.append(part(g, e, figure(v), [label_of(x), k > 1 && d.keys[j]].filter(Boolean).join(" · "), d.of(x), ...(d.by ? [d.by(j)] : [])));
    });
  });
  under(q, xs.map((x, i) => [q.L + slot * (i + 0.5), label_of(x)]), W);
  return { svg: q.s, keys: d.keys, by: d.by, note: [d.note, many && `The first 200 of ${d.xs.length} bars.`].filter(Boolean).join(" ") };
}
/** Bars that lie, for long names. */
function lying(d, xs, W, g) {
  const v = xs.map((x) => d.at.get(x)[0] ?? 0), L = Math.min(260, Math.max(...xs.map((x) => cut(x, 34).length)) * 7 + 16), H = xs.length * 26 + 10, hi = Math.max(0, ...v), lo = Math.min(0, ...v), room = W - L - 80, at = (x) => L + (lo < 0 ? 60 : 0) + ((x - lo) / (hi - lo || 1)) * (room - (lo < 0 ? 60 : 0));
  const s = svg("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": "Bars" });
  xs.forEach((x, i) => {
    const y = i * 26 + 5, a = at(0), b = at(v[i]), r = Math.min(4, Math.abs(b - a)), d1 = b >= a ? 1 : -1, e = svg("path", { d: `M${a} ${y}H${b - d1 * r}Q${b} ${y} ${b} ${y + 4}V${y + 14}Q${b} ${y + 18} ${b - d1 * r} ${y + 18}H${a}Z` });
    const line = [label(L - 8, y + 13, cut(x, 34), { "text-anchor": "end" }), e, label(b + d1 * 6, y + 13, figure(v[i]), { class: "value", "text-anchor": d1 > 0 ? "start" : "end" })];
    e.style.fill = "var(--blood)";
    if (g.choose) s.append(part(g, svg("g", {}, svg("rect", { x: 0, y: y - 4, width: W, height: 26, fill: "transparent" }), ...line), figure(v[i]), x, d.of(x))); else { hint_on(e, figure(v[i]), x); s.append(...line); }
  });
  return { svg: s, keys: d.keys, note: d.note, lying: true };
}
function line_plot(g, rows, p, W, H, area) {
  const d = series_of(g, rows, p, true), k = d.keys.length, cat = !d.x_time && !d.x_num, stacked = area && k > 1;
  const xs = d.xs, vals = xs.map((x) => (stacked ? d.at.get(x).reduce((v, y) => [...v, (v.at(-1) ?? 0) + (y ?? 0)], []) : d.at.get(x))), flat = vals.flat().filter((x) => x !== null);
  if (!flat.length) throw new Error("There are no numbers to show.");
  let lo = Math.min(...flat.slice(0, 1e5)), hi = Math.max(...flat.slice(0, 1e5)); if (area || lo > 0 && lo < hi * 0.6) lo = Math.min(0, lo);
  const q = paper(W, H, lo, hi, "Lines"), x0 = cat ? 0 : xs[0], x1 = cat ? xs.length - 1 : xs.at(-1), X = (i) => q.L + 6 + ((cat ? i : xs[i]) - x0) / ((x1 - x0) || 1) * (q.R - q.L - 12);
  for (let j = k - 1; j >= 0; j--) {
    let path = "", on = false; const pts = [], line = svg("g", {}), one = d.by?.(j); if (one) g.look(line, [one]); q.s.append(line);
    xs.forEach((_, i) => { const v = vals[i][j]; if (v === null) { on = false; return; } path += (on ? "L" : "M") + X(i).toFixed(1) + " " + q.y(v).toFixed(1); on = true; pts.push(i); });
    if (area && pts.length) { const e = svg("path", { d: "M" + pts.map((i) => X(i).toFixed(1) + " " + q.y(vals[i][j]).toFixed(1)).join("L") + (stacked && j ? "L" + [...pts].reverse().map((i) => X(i).toFixed(1) + " " + q.y(vals[i][j - 1]).toFixed(1)).join("L") : `L${X(pts.at(-1)).toFixed(1)} ${q.y(Math.max(q.a, 0))}L${X(pts[0]).toFixed(1)} ${q.y(Math.max(q.a, 0))}`) + "Z", "fill-opacity": stacked ? 0.75 : 0.18 }); e.style.fill = k === 1 ? "var(--blood)" : colour(j); line.append(e); }
    const e = svg("path", { d: path, class: "stroke" }); e.style.stroke = stacked ? "var(--card)" : k === 1 ? "var(--blood)" : colour(j); line.append(e);
    if (pts.length === 1) { const c = svg("circle", { cx: X(pts[0]), cy: q.y(vals[pts[0]][j]), r: 4 }); c.style.fill = k === 1 ? "var(--blood)" : colour(j); line.append(c); }
  }
  const wide = x1 - x0, name = (i) => (cat ? xs[i] : d.x_time ? day(xs[i], wide) : figure(xs[i]));
  // Every one, every second, every third: as many as there is room for.
  const room = Math.max(...[0, xs.length >> 1, xs.length - 1].map((i) => cut(name(i), 18).length)) * 7 + 12, step = Math.ceil(xs.length / Math.max(1, Math.floor((q.R - q.L) / room + 1)));
  for (let i = 0, end = -1e9, last; i < xs.length; i += step) { const t = cut(name(i), 18), w = t.length * 7 + 8, at = Math.min(q.R - w / 2 + 6, Math.max(q.L + w / 2 - 6, X(i))); if (at - w / 2 < end || t === last) continue; end = at + w / 2; last = t; q.s.append(label(at, q.B + 18, t, { "text-anchor": "middle" })); }
  const all = (n) => xs.every((x) => new Date(x).toISOString().endsWith(n)), brief = !d.x_time ? 0 : all("-01T00:00:00.000Z") && xs.length > 1 ? 7 : all("T00:00:00.000Z") ? 10 : 0;
  const when = (i) => { if (!d.x_time) return name(i); const t = new Date(xs[i]).toISOString(); return brief ? t.slice(0, brief) : t.replace("T", " ").replace(/(:00)?\.000Z$/, ""); };
  // One line down through all of them, with every value.
  const hair = svg("line", { class: "hair", y1: q.T, y2: q.B, visibility: "hidden" }), over = svg("g", {}, svg("rect", { x: q.L, y: q.T, width: q.R - q.L, height: q.B - q.T, fill: "transparent" }));
  // What can be pressed is a place on the line: from halfway to the one before to halfway to the next.
  if (g.choose) xs.forEach((x, i) => {
    const a = i ? (X(i - 1) + X(i)) / 2 : q.L, b = i < xs.length - 1 ? (X(i) + X(i + 1)) / 2 : q.R, v = d.at.get(x).map((y, j) => (k > 1 ? d.keys[j] + " " : "") + (y === null ? "–" : figure(y)));
    over.append(choice(g, svg("rect", { class: "place", x: a, y: q.T, width: Math.max(0.5, b - a), height: q.B - q.T }), [d.of(x)], when(i), v.join(", "), (r) => say(i, r.left + r.width / 2, r.top)));
  });
  const say = (i, x, y) => {
    const v = d.at.get(xs[i]); hair.setAttribute("x1", X(i)); hair.setAttribute("x2", X(i)); hair.setAttribute("visibility", "visible");
    tip(x, y - 24 - (k > 1 ? k * 18 : 0), k === 1 ? figure(v[0] ?? 0) : when(i), k === 1 ? when(i) : el("span", { class: "tip-list" }, d.keys.map((t, j) => { const s = el("i"); s.style.background = colour(j); return el("span", {}, s, `${t}: ${v[j] === null ? "–" : figure(v[j])}`); })));
  };
  over.addEventListener("pointermove", (e) => {
    const r = q.s.getBoundingClientRect(), at = ((e.clientX - r.left) / r.width) * W; let a = 0, b = xs.length - 1; while (b - a > 1) { const m = (a + b) >> 1; if (X(m) < at) a = m; else b = m; } say(Math.abs(X(a) - at) < Math.abs(X(b) - at) ? a : b, e.clientX, e.clientY);
  });
  for (const x of ["pointerleave", "focusout"]) over.addEventListener(x, () => { hair.setAttribute("visibility", "hidden"); $("tip").hidden = true; });
  q.s.append(hair, over);
  return { svg: q.s, keys: d.keys, by: d.by, note: d.note };
}
function dots(g, rows, p, W, H) {
  const c = p.y[0]; if (c === undefined || !is_number(g.types[p.x]) && !is_time(g.types[p.x])) throw new Error("Points need two columns with numbers.");
  const time = is_time(g.types[p.x]), pts = rows.map((r) => [time ? time_of(r[p.x]) : num(r[p.x]), num(r[c]), p.by >= 0 ? shown(r[p.by]) || "(empty)" : "", r]).filter((v) => v[0] !== null && v[1] !== null);
  if (!pts.length) throw new Error("There are no numbers to show.");
  // Only three colours can be told apart wherever they meet.
  const count = new Map(); for (const v of pts) count.set(v[2], (count.get(v[2]) || 0) + 1);
  const names = [...count].sort((a, b) => b[1] - a[1]).slice(0, count.size > 3 ? 2 : 3).map((x) => x[0]).sort(), keys = count.size > 3 ? [...names, "Other"] : names;
  const span_of = (i) => pts.reduce(([a, b], v) => [Math.min(a, v[i]), Math.max(b, v[i])], [Infinity, -Infinity]), [lo, hi] = span_of(1), [x0, x1] = span_of(0), q = paper(W, H, lo, hi, "Points");
  const xt = time ? null : ticks(x0, x1, 6), a = time ? x0 : xt[0], b = time ? x1 : xt.at(-1), X = (x) => q.L + 8 + ((x - a) / (b - a || 1)) * (q.R - q.L - 16);
  if (time) for (const i of [0, 0.25, 0.5, 0.75, 1]) q.s.append(label(X(a + (b - a) * i), q.B + 18, day(a + (b - a) * i, b - a), { "text-anchor": i === 0 ? "start" : i === 1 ? "end" : "middle" })); else for (const x of xt) q.s.append(label(X(x), q.B + 18, figure(x), { "text-anchor": "middle" }));
  const by = p.by >= 0 ? p.by : p.x, one = g.choose && stands(g, by, pts.map((v) => v[3][by])), tone = new Map(pts.map((v) => [v[2], v[3][by]]));
  for (const v of pts.slice(0, 5000)) { const i = names.indexOf(v[2]), e = svg("circle", { cx: X(v[0]).toFixed(1), cy: q.y(v[1]).toFixed(1), r: pts.length > 1000 ? 2.5 : 4, class: "mark" }); e.style.fill = keys.length < 2 ? "var(--blood)" : i < 0 ? "var(--soft)" : colour(i); q.s.append(part(g, e, `${time ? shown(v[3][p.x]) : figure(v[0])}, ${figure(v[1])}`, v[2] || `${g.columns[p.x]}, ${g.columns[c]}`, one && one(v[3][by]))); }
  return { svg: q.s, keys, soft: keys.length > names.length, by: one && p.by >= 0 ? (j) => (j < names.length ? one(tone.get(names[j])) : null) : null, note: pts.length > 5000 ? "Only the first 5,000 points." : "" };
}
function parts_plot(g, rows, p, W, H) {
  const d = series_of(g, rows, { ...p, by: -1, y: p.y.slice(0, 1) }), v = d.xs.map((x) => [d.x_time ? day(x, 1e13) : String(x), d.at.get(x)[0] ?? 0, d.of(x)]).filter((x) => x[1] > 0).sort((a, b) => b[1] - a[1]), all = v.reduce((a, x) => a + x[1], 0);
  if (!v.length) throw new Error("Parts need numbers above zero.");
  const top = v.length > 6 ? [...v.slice(0, 5), ["Other", v.slice(5).reduce((a, x) => a + x[1], 0), null]] : v, low = W < 420, r = Math.min(H / 2 - 8, W / 4, 170), cx = low ? W / 2 : r + 20, cy = low ? r + 8 : H / 2, high = low ? 2 * r + 24 + top.length * 26 : H, s = svg("svg", { class: "chart", viewBox: `0 0 ${W} ${high}`, width: W, height: high, role: "img", "aria-label": "Parts" });
  let a = -Math.PI / 2;
  top.forEach(([name, x, of], i) => {
    const b = a + (x / all) * Math.PI * 2, in_r = r * 0.58, pt = (t, z) => `${(cx + z * Math.cos(t)).toFixed(2)} ${(cy + z * Math.sin(t)).toFixed(2)}`, big = b - a > Math.PI ? 1 : 0;
    const e = top.length === 1 ? svg("circle", { cx, cy, r: (r + in_r) / 2, fill: "none", "stroke-width": r - in_r }) : svg("path", { class: "slice", d: `M${pt(a, r)}A${r} ${r} 0 ${big} 1 ${pt(b, r)}L${pt(b, in_r)}A${in_r} ${in_r} 0 ${big} 0 ${pt(a, in_r)}Z` });
    e.style[top.length === 1 ? "stroke" : "fill"] = colour(i); const share = ((x / all) * 100).toFixed(1) + " %"; s.append(part(g, e, `${figure(x)} · ${share}`, name, of));
    // The names stand next to it, or below where there is no room.
    const x0 = low ? 10 : cx + r + 34, y = (low ? 2 * r + 20 : cy - (top.length * 26) / 2) + i * 26 + 14, k = svg("rect", { x: x0, y: y - 10, width: 11, height: 11, rx: 3 }); k.style.fill = colour(i); s.append(k, label(x0 + 20, y, cut(name, 36), { class: "name" }), label(W - 20 > cx + r + 420 ? cx + r + 400 : W - 20, y, `${figure(x)} · ${share}`, { "text-anchor": "end", class: "value" })); a = b;
  });
  return { svg: s, note: d.note };
}
function heat(g, rows, p, W, H) {
  if (p.by < 0) throw new Error("A heat map needs a second column: pick one under Down.");
  const xs = new Map(), ys = new Map(), at = new Map(), z = p.z ?? p.y[0] ?? -1, name = (r, c) => shown(r[c]) || "(empty)";
  for (const r of rows) { const x = name(r, p.x), y = name(r, p.by); xs.set(x, r[p.x]); ys.set(y, r[p.by]); const k = x + "\0" + y; at.set(k, (at.get(k) || 0) + (z < 0 ? 1 : num(r[z]) || 0)); }
  const order = (m) => [...m].sort((a, b) => (a[1] === null ? 1 : b[1] === null ? -1 : compare(a[1], b[1]))).map((x) => x[0]), X = order(xs).slice(0, 60), Y = order(ys).slice(0, 40), v = [...at.values()], hi = Math.max(...v), lo = Math.min(0, ...v);
  const L = Math.min(200, Math.max(...Y.map((y) => cut(y, 24).length)) * 7 + 16), w = Math.min(70, (W - L - 10) / X.length), h = Math.max(18, Math.min(34, (H - 40) / Y.length)), s = svg("svg", { class: "chart", viewBox: `0 0 ${W} ${Y.length * h + 30}`, width: W, height: Y.length * h + 30, role: "img", "aria-label": "Heat map" });
  const across = g.choose && stands(g, p.x, [...xs.values()]), down = g.choose && stands(g, p.by, [...ys.values()]);
  Y.forEach((y, j) => { s.append(label(L - 8, j * h + h / 2 + 4, cut(y, 24), { "text-anchor": "end" })); X.forEach((x, i) => { const n = at.get(x + "\0" + y); if (n === undefined) return; const e = svg("rect", { x: L + i * w + 1, y: j * h + 1, width: Math.max(1, w - 2), height: h - 2, rx: 3, "fill-opacity": (0.08 + 0.92 * ((n - lo) / (hi - lo || 1))).toFixed(3) }); e.style.fill = "var(--c1)"; s.append(part(g, e, figure(n), `${x} · ${y}`, across && across(xs.get(x)), down && down(ys.get(y)))); }); });
  const step = Math.ceil((Math.max(...X.map((x) => cut(x, 14).length)) * 7 + 8) / w); X.forEach((x, i) => { if (i % step === 0) s.append(label(L + (i + 0.5) * w, Y.length * h + 18, cut(x, 14), { "text-anchor": "middle" })); });
  return { svg: s, note: `Pale is ${figure(lo)}, full is ${figure(hi)}.` + (xs.size > 60 || ys.size > 40 ? " The first 60 across and 40 down." : "") };
}
/** How often which numbers occur. */
/** How many there are in each range. With `many`, each value stands for that many. */
function spread(v, most = 30, many) {
  const of = (i) => (many ? many[i] : 1), all = many ? many.reduce((a, b) => a + b, 0) : v.length;
  let lo = Infinity, hi = -Infinity, int = true; for (const x of v) { if (x < lo) lo = x; if (x > hi) hi = x; if (int && x % 1) int = false; }
  // Few whole numbers: one bar for each.
  if (int && hi - lo < most) { const b = Array(hi - lo + 1).fill(0); v.forEach((x, i) => (b[x - lo] += of(i))); return b.map((n, i) => ({ from: lo + i, to: lo + i, n })); }
  const t = ticks(lo, hi, Math.min(most, Math.max(5, Math.ceil(Math.sqrt(all))))), s = t[1] - t[0], b = Array(t.length - 1).fill(0);
  v.forEach((x, i) => (b[Math.min(b.length - 1, Math.floor((x - t[0]) / s + 1e-9))] += of(i)));
  return b.map((n, i) => ({ from: t[i], to: t[i + 1], n }));
}
function histogram(g, rows, p, W, H) {
  const v = rows.map((r) => num(r[p.x])).filter((x) => x !== null).slice(0, 100000); if (!v.length || !is_number(g.types[p.x])) throw new Error("A distribution needs a column with numbers.");
  const b = spread(v), q = paper(W, H, 0, Math.max(...b.map((x) => x.n)), "Distribution of " + g.columns[p.x]), w = (q.R - q.L) / b.length;
  b.forEach((x, i) => { if (!x.n) return; const e = svg("path", { d: bar_path(q.L + i * w + 1, Math.max(1, w - 2), q.y(0), q.y(x.n), 3) }); e.style.fill = "var(--blood)"; const column = g.columns[p.x];
    // The last one has no end, because the largest number is in it.
    q.s.append(part(g, e, x.n.toLocaleString("en-US"), range_text(x), x.from === x.to ? { column, is: x.from } : { column, from: x.from, ...(i < b.length - 1 ? { until: x.to } : {}) })); });
  const step = Math.ceil((Math.max(...b.map((x) => figure(x.from).length)) * 7 + 14) / w); const one = b[0].from === b[0].to; (one ? b.map((x) => x.from) : [...b.map((x) => x.from), b.at(-1).to]).forEach((x, i) => { if (i % step === 0) q.s.append(label(q.L + (i + (one ? 0.5 : 0)) * w, q.B + 18, figure(x), { "text-anchor": "middle" })); });
  return { svg: q.s, note: "How many rows there are for each range." };
}
const DRAW = { bar: (g, r, p, W, H) => bars(g, r, p, W, H, false), stack: (g, r, p, W, H) => bars(g, r, p, W, H, true), line: (g, r, p, W, H) => line_plot(g, r, p, W, H, false), area: (g, r, p, W, H) => line_plot(g, r, p, W, H, true), dots, pie: parts_plot, heat, histogram };

/** The picture on its own: what the style sheet says goes into it. */
function picture(s) {
  const c = s.cloneNode(true), from = [s, ...s.querySelectorAll("*")], to = [c, ...c.querySelectorAll("*")];
  from.forEach((e, i) => { const y = getComputedStyle(e); for (const k of ["fill", "stroke", "stroke-width", "font-size", "font-family", "fill-opacity"]) to[i].setAttribute(k, y.getPropertyValue(k)); if (y.opacity !== "1") to[i].setAttribute("opacity", y.opacity); to[i].removeAttribute("style"); to[i].removeAttribute("class"); });
  c.setAttribute("xmlns", "http://www.w3.org/2000/svg"); return c;
}
function save_plot(box) {
  const s = box.querySelector("svg.chart"); if (!s) return;
  const c = picture(s), back = svg("rect", { width: "100%", height: "100%", fill: getComputedStyle(document.documentElement).getPropertyValue("--card").trim() }); c.prepend(back);
  save_as(tab().name.replace(/[^\w-]+/g, "-") + ".svg", new Blob([new XMLSerializer().serializeToString(c)], { type: "image/svg+xml" }));
}

/** A small distribution. */
function tiny(b, name, text) {
  const hi = Math.max(...b.map((x) => x.n)), w = 240 / b.length;
  return svg("svg", { class: "tiny", viewBox: "0 0 240 52", preserveAspectRatio: "none", role: "img", "aria-label": "Distribution of " + name }, ...b.map((x, j) => { const h = Math.max(x.n ? 2 : 0, (x.n / hi) * 50); return hint_on(svg("rect", { x: j * w + 0.75, width: Math.max(0.5, w - 1.5), y: 52 - h, height: h }), x.n.toLocaleString("en-US"), text(x)); }));
}
/** What is in a column, as far as these values tell: `n` of them, and `v` those that are not empty. */
function look_at(v, n, type) {
  const count = new Map(); for (const x of v) { const k = shown(x); count.set(k, (count.get(k) || 0) + 1); }
  const k = { empty: (n - v.length) / n, different: count.size, bars: null, top: [...count].sort((a, b) => b[1] - a[1]).slice(0, 5).map(([x, m]) => [x, m / n]) };
  if (is_number(type)) {
    const f = v.map(Number).filter(Number.isFinite).sort((a, b) => a - b); if (!f.length) return k;
    return { ...k, from: f[0], to: f.at(-1), median: f[Math.min(f.length - 1, Math.floor(f.length / 2))], average: f.reduce((a, b) => a + b, 0) / f.length, bars: spread(f, 24) };
  }
  if (is_time(type) && v.length) { const s = v.map(String).sort(), f = v.map(time_of).filter((x) => !Number.isNaN(x)); return { ...k, from: s[0], to: s.at(-1), bars: count.size > 8 && f.length ? spread(f, 24) : null }; }
  return k;
}
/** The same for an answer of which only the beginning is in the page. The engine goes over all of it, twice. */
async function look_at_all(g, first) {
  const from = `FROM ${await local(g)} AS t(${g.columns.map((_, i) => "c" + i).join(", ")})`, then = g.then ? { as_of: g.then } : {}, FEW = 1000;
  const all = (await sql(`SUMMARIZE SELECT * ${from}`, then)).rows.map(([, , lo, hi, different, average, , , median, , n, empty], i) => {
    const t = g.types[i], k = { ...first[i], n, empty: empty / 100, different, about: different > FEW }, v = is_number(t) ? Number : is_time(t) ? time_of : null, x = `c${i}`;
    if (n && v && lo !== null) { Object.assign(k, is_number(t) ? { from: Number(lo), to: Number(hi), median: Number(median), average: Number(average) } : { from: lo, to: hi }); k.ends = [v(lo), v(hi)]; }
    if (/[[(]|^(MAP|STRUCT|UNION|JSON|BLOB)/.test(t.replace(/^DECIMAL.*/, ""))) return k;
    if (different <= FEW) k.ask = `histogram(${x}::VARCHAR)`;
    else if (k.ends?.every(Number.isFinite)) { k.marks = ticks(...k.ends, 24); k.ask = `histogram(${is_time(t) ? `epoch_ms(${x})` : x}, [${k.marks.slice(1).join(", ")}])`; }
    return k;
  });
  const asked = all.filter((k) => k.ask); if (!asked.length) return all;
  const got = (await sql(`SELECT ${asked.map((k) => `map_entries(${k.ask})`).join(", ")} ${from}`, then)).rows[0];
  asked.forEach((k, j) => {
    const h = new Map((got[j] || []).map((x) => [String(x.key), Number(x.value)]));
    if (k.marks) { k.bars = k.marks.slice(1).map((to, i) => ({ from: k.marks[i], to, n: h.get(String(to)) ?? [...h].find(([x]) => Number(x) === to)?.[1] ?? 0 })); return; }
    const v = [...h].sort((a, b) => b[1] - a[1]), i = all.indexOf(k), t = g.types[i], read = is_number(t) ? num : is_time(t) ? time_of : null;
    Object.assign(k, { different: h.size, top: v.slice(0, 5).map(([x, m]) => [x, m / k.n]), bars: null });
    if (read && (is_number(t) || h.size > 8)) { const f = v.map(([x, m]) => [read(x), m]).filter(([x]) => x !== null && !Number.isNaN(x)); if (f.length) k.bars = spread(f.map(([x]) => x), 24, f.map(([, m]) => m)); }
  });
  return all;
}
/** For each column: what is in it. */
async function overview(g, box) {
  const rows = await plot_rows(g), n = rows.length, part = n < g.count;
  if (!n) return fill(box, el("p", { class: "empty" }, "No rows."));
  const card = (k, i) => {
    const t = g.types[i], c = g.columns[i], facts = [["empty", k.empty ? (k.empty * 100).toFixed(1).replace(/^0\.0$/, "< 0.1").replace(/\.0$/, "") + " %" : "none"], ["different", (k.about ? "about " : "") + k.different.toLocaleString("en-US")]]; let more;
    if (is_number(t) && k.from !== undefined) facts.push(["from", figure(k.from)], ["median", figure(k.median)], ["average", figure(k.average)], ["to", figure(k.to)]);
    else if (k.from !== undefined) facts.push(["from", k.from], ["to", k.to]);
    if (k.bars) more = tiny(k.bars, c, is_time(t) ? (x) => range_text(x, (z) => day(z, 4 * 864e5).padStart(10, new Date(z).toISOString().slice(0, 5))) : range_text);
    else if (k.top.length) more = k.empty === 0 && k.top[0][1] * (k.n ?? n) <= 1 && (k.n ?? n) > 5 ? el("p", { class: "note" }, "Every value is different, such as ", el("code", {}, cut(k.top[0][0], 40)))
      : el("ol", { class: "top" }, k.top.map(([x, m]) => { const b = el("i"); b.style.width = (m / k.top[0][1]) * 100 + "%"; return el("li", {}, b, el("span", {}, cut(x, 40) || "(empty text)"), el("em", {}, (m * 100).toFixed(m < 0.1 ? 1 : 0) + " %")); }));
    return el("article", {}, el("h2", {}, c, " ", el("small", {}, t.toLowerCase())), more, el("dl", {}, facts.map(([x, y]) => el("div", {}, el("dt", {}, x), el("dd", {}, y)))));
  };
  const show = (looks, note) => fill(box, note && el("p", { class: "note so-far", role: "status" }, note), el("div", { class: "cards" }, looks.map(card)));
  const some = `the first ${n.toLocaleString("en-US")} of ${g.count.toLocaleString("en-US")} rows`;
  if (g.looks) return show(g.looks);
  const first = g.types.map((t, i) => look_at(rows.map((r) => r[i]).filter((x) => x !== null), n, t));
  if (!part || !READS.test(g.query)) return show(first, part && `Of ${some}.`);
  show(first, `Of ${some} so far. Looking at the rest…`);
  try { g.looks = await look_at_all(g, first); } catch (x) { if (tab().got === g && g.look === "overview") show(first, `Of ${some}. The rest could not be looked at: ${x.message}`); return; }
  if (tab().got === g && g.look === "overview") show(g.looks);
}

// ---- where the time goes ----

/** The text of EXPLAIN as steps: how deep, what, how many rows, how long. */
function steps_of(text) {
  const v = []; let total = null;
  for (const l of text.split("\n")) {
    const t = l.match(/^Total Time: ([\d.]+)ms/), m = l.match(/^((?:  )*)([A-Z][A-Z_]+)(?:  \((~?)(\d+) rows(?:, ([\d.]+)ms)?\))?$/), d = l.match(/^ *· (.*)$/);
    if (t) total = Number(t[1]); else if (m) v.push({ deep: m[1].length / 2, name: m[2], more: [], about: !!m[3], rows: m[4] === undefined ? null : Number(m[4]), ms: m[5] === undefined ? null : Number(m[5]) }); else if (v.length && d) v.at(-1).more.push(d[1]); else if (v.length && l.trim()) v.at(-1).more.push(l.trim());
  }
  return { steps: v, total };
}
const is_plan = (g) => g.columns.length === 2 && g.columns[0] === "explain_key" && g.columns[1] === "explain_value" && g.rows.length > 0;
/** Every step of a question, with its share of the time. What a step reads from stands below it, further to the right. */
async function plan_view(g, box) {
  if (!g.steps) {
    if (!is_plan(g)) fill(box, el("p", { class: "empty" }, "Running it once more, with a clock…"));
    g.steps = steps_of(is_plan(g) ? g.rows[0][1] : (await sql(`EXPLAIN ${READS.test(g.query) ? "ANALYZE " : ""}${g.query}`, g.then ? { as_of: g.then } : {})).rows[0][1]);
  }
  const { steps, total } = g.steps, sum = steps.reduce((a, s) => a + (s.ms || 0), 0), most = steps.reduce((a, s) => (s.ms > (a?.ms || 0) ? s : a), null), time = (ms) => (ms < 1 ? ms.toFixed(2) : ms < 100 ? ms.toFixed(1) : Math.round(ms).toLocaleString("en-US")) + " ms";
  if (tab().got !== g || g.look !== "plan") return;
  fill(box, el("div", { class: "plan" }, el("table", {},
    el("thead", {}, el("tr", {}, el("th", {}, "Step"), el("th", { class: "num" }, "Rows"), sum > 0 && el("th", { class: "num" }, "Time"), sum > 0 && el("th", {}, "Share"))),
    el("tbody", {}, steps.map((s) => el("tr", { class: s === most ? "most" : null },
      el("td", {}, el("div", { style: { paddingLeft: Math.min(s.deep, 24) * 18 + "px" } }, el("b", {}, s.name[0] + s.name.slice(1).toLowerCase().replaceAll("_", " ")), s.more.map((m) => el("small", { title: m }, m)))),
      el("td", { class: "num" }, s.rows === null ? "" : (s.about ? "about " : "") + s.rows.toLocaleString("en-US")), sum > 0 && el("td", { class: "num" }, s.ms === null ? "" : time(s.ms)),
      sum > 0 && el("td", {}, el("i", { style: { width: ((s.ms || 0) / sum) * 100 + "%" } }), el("span", {}, Math.round(((s.ms || 0) / sum) * 100) + " %")))))),
    el("p", { class: "note" }, total === null ? "What it would do, without doing it." : `${time(total)} in all. Steps that work side by side can take more than that together.`)));
}
