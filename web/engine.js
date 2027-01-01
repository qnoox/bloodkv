"use strict";
// The worker of the workbench. SQL runs in here, in build/sql.wasm, packed as sql.lz. Files that were dropped are read piece by piece where they
// are, and never leave the computer. Only what is about the keys of a server is asked there. Without one, the page may have keys itself.
const files = new Map();          // name → File
const out = new TextDecoder(), into = new TextEncoder();
let m, den, stop, reader, listed = "", server = null, keys = null;

/** Calls the module with some bytes. */
function lend(x, f) {
  const d = typeof x === "string" ? into.encode(x) : x;
  if (!d.length) return f(0, 0);
  const p = m.blood_alloc(d.length, 16) >>> 0;
  if (!p) throw new Error("Out of Memory Error: the page has no more memory");
  new Uint8Array(m.memory.buffer, p, d.length).set(d);
  // Not after an error, whose reason would get lost: the module answers nothing any more then.
  const r = f(p, d.length);
  m.blood_free(p, d.length);
  return r;
}
/** What the last call left. */
function take(n) {
  n >>>= 0;
  if (!n) return new Uint8Array(0);
  const p = m.blood_alloc(n, 16) >>> 0;
  if (!p) throw new Error("Out of Memory Error: the page has no more memory");
  try { m.page_take(den, p, n); return new Uint8Array(m.memory.buffer, p, n).slice(); } finally { m.blood_free(p, n); }
}
const words = (p, n) => out.decode(new Uint8Array(m.memory.buffer, p >>> 0, n >>> 0));

// ---- files on the web, for a page without a server ----

const web = new Map();            // address → how long it is, and what is here of it
let refused = "";
const BLOCK = 1 << 18;
function send_for(u, range) {
  const x = new XMLHttpRequest();
  x.open("GET", u, false); x.responseType = "arraybuffer";
  if (range) x.setRequestHeader("Range", range);
  try { x.send(); } catch { throw new Error(`IO Error: ${u}: it cannot be reached, or that server does not let pages read it`); }
  if (x.status !== 200 && x.status !== 206) throw new Error(`IO Error: ${u}: ${x.status === 404 ? "not found" : `it answers with status ${x.status}`}`);
  return x;
}
/** In parts, if the other side can do that and lets a page see how long the file is. As a whole otherwise. */
function reach(u) {
  let f = web.get(u);
  if (f) return f;
  let x = null;
  try { x = send_for(u, `bytes=0-${BLOCK - 1}`); } catch { /* some do not let a page ask for parts */ }
  const total = x?.status === 206 && /content-range/i.test(x.getAllResponseHeaders()) && /\/(\d+)$/.exec(x.getResponseHeader("Content-Range"));
  if (total) f = { size: Number(total[1]), parts: new Map([[0, new Uint8Array(x.response)]]) };
  else { if (x?.status !== 200) x = send_for(u); f = { size: x.response.byteLength, all: new Uint8Array(x.response) }; }
  web.set(u, f);
  return f;
}
function part_of(u, at, len) {
  const f = reach(u);
  if (f.all) return f.all.subarray(at, at + len);
  const get = (a, n) => { const d = new Uint8Array(send_for(u, `bytes=${a}-${Math.min(a + n, f.size) - 1}`).response); if (d.length !== Math.min(n, f.size - a)) throw new Error(`IO Error: ${u}: it has been changed while it was read`); return d; };
  if (len >= BLOCK) return get(at, len);
  const d = new Uint8Array(len);
  for (let i = at; i < at + len;) {
    const from = Math.floor(i / BLOCK) * BLOCK, to = Math.min(at + len, from + BLOCK);
    if (!f.parts.has(from)) { if (f.parts.size > 200) f.parts.delete(f.parts.keys().next().value); f.parts.set(from, get(from, BLOCK)); }
    d.set(f.parts.get(from).subarray(i - from, to - from), i - at);
    i = to;
  }
  return d;
}
const on_web = (u) => !server && /^https?:\/\//.test(u);
const or_refused = (go, no) => { try { return go(); } catch (e) { refused = e.message; return no; } };

const host = {
  page_size(p, n) { const u = words(p, n); return files.get(u)?.size ?? (on_web(u) ? or_refused(() => reach(u).size, -1) : -1); },
  page_read(p, n, at, to, len) {
    const u = words(p, n), f = files.get(u);
    if (!f && on_web(u)) return or_refused(() => { new Uint8Array(m.memory.buffer, to >>> 0, len >>> 0).set(part_of(u, at, len >>> 0)); return 0; }, 1);
    if (!f) return 1;
    try { const d = new Uint8Array(reader.readAsArrayBuffer(f.slice(at, at + (len >>> 0)))); if (d.length !== len >>> 0) return 1; new Uint8Array(m.memory.buffer, to >>> 0, d.length).set(d); return 0; } catch { return 1; }
  },
  page_list(p, n) { const front = words(p, n); listed = into.encode([...files].filter(([k]) => k.startsWith(front)).map(([k, f]) => f.size + "\t" + k + "\n").join("")); return listed.length; },
  page_listed(p, n) { new Uint8Array(m.memory.buffer, p >>> 0, n >>> 0).set(listed); return listed.length; },
  page_now: () => (stop && Atomics.load(stop, 0) ? Infinity : Date.now() * 1000),
};

/** Undoes LZMA: a header of 13 bytes that says how large it is, then one stream. This is a quarter smaller than gzip. */
function unpack(d) {
  const lc = d[0] % 9, lp = Math.floor(d[0] / 9) % 5, pb = Math.floor(d[0] / 45), size = new DataView(d.buffer, d.byteOffset).getUint32(5, true), to = new Uint8Array(size);
  const odds = (n) => new Uint16Array(n).fill(1024), lengths = () => ({ how: odds(2), low: odds(16 << 3), mid: odds(16 << 3), high: odds(256) });
  const lit = odds(0x300 << (lc + lp)), match = odds(12 << 4), rep = odds(12), rep0 = odds(12), rep1 = odds(12), rep2 = odds(12), long = odds(12 << 4), slots = odds(4 << 6), far = odds(128), low4 = odds(16), len = lengths(), again = lengths();
  let at = 18, n = 0, code = new DataView(d.buffer, d.byteOffset).getUint32(14), range = 0xffffffff, st = 0, r0 = 0, r1 = 0, r2 = 0, r3 = 0;
  const bit = (p, i) => {
    const x = p[i], b = (range >>> 11) * x;
    let y;
    if (code < b) { range = b; p[i] = x + ((2048 - x) >> 5); y = 0; } else { range -= b; code -= b; p[i] = x - (x >> 5); y = 1; }
    if (range < 0x1000000) { range = (range << 8) >>> 0; code = ((code << 8) | d[at++]) >>> 0; }
    return y;
  };
  const tree = (p, from, bits) => { let m = 1; for (let i = 0; i < bits; i++) m = (m << 1) | bit(p, from + m); return m - (1 << bits); };
  const back = (p, from, bits) => { let m = 1, x = 0; for (let i = 0; i < bits; i++) { const b = bit(p, from + m); m = (m << 1) | b; x |= b << i; } return x; };
  const length = (l, s) => (!bit(l.how, 0) ? tree(l.low, s << 3, 3) : !bit(l.how, 1) ? 8 + tree(l.mid, s << 3, 3) : 16 + tree(l.high, 0, 8));
  while (n < size) {
    const s = n & ((1 << pb) - 1);
    if (!bit(match, (st << 4) + s)) {
      const p = 0x300 * (((n & ((1 << lp) - 1)) << lc) + ((n ? to[n - 1] : 0) >> (8 - lc)));
      let m = 1;
      if (st >= 7) { let x = to[n - r0 - 1]; do { const b = (x >> 7) & 1, y = bit(lit, p + ((1 + b) << 8) + m); x <<= 1; m = (m << 1) | y; if (b !== y) break; } while (m < 256); }
      while (m < 256) m = (m << 1) | bit(lit, p + m);
      to[n++] = m; st = st < 4 ? 0 : st < 10 ? st - 3 : st - 6;
      continue;
    }
    let k;
    if (bit(rep, st)) {
      if (!bit(rep0, st)) { if (!bit(long, (st << 4) + s)) { st = st < 7 ? 9 : 11; to[n] = to[n - r0 - 1]; n++; continue; } }
      else { let x; if (!bit(rep1, st)) x = r1; else { if (!bit(rep2, st)) x = r2; else { x = r3; r3 = r2; } r2 = r1; } r1 = r0; r0 = x; }
      k = length(again, s); st = st < 7 ? 8 : 11;
    } else {
      r3 = r2; r2 = r1; r1 = r0; k = length(len, s); st = st < 7 ? 7 : 10;
      const slot = tree(slots, Math.min(k, 3) << 6, 6);
      if (slot < 4) r0 = slot;
      else {
        const more = (slot >> 1) - 1; r0 = ((2 | (slot & 1)) << more) >>> 0;
        if (slot < 14) r0 += back(far, r0 - slot, more);
        else {
          let x = 0;
          for (let i = 0; i < more - 4; i++) { range >>>= 1; if (code >= range) { code -= range; x = x * 2 + 1; } else x *= 2; if (range < 0x1000000) { range = (range << 8) >>> 0; code = ((code << 8) | d[at++]) >>> 0; } }
          r0 += x * 16 + back(low4, 0, 4);
        }
      }
    }
    if (r0 >= n) throw new Error("SQL for this page is damaged.");
    for (k = Math.min(k + 2, size - n); k > 0; k--) { to[n] = to[n - r0 - 1]; n++; }
  }
  return to;
}

async function start({ module, flag, port }) {
  keys = port;
  reader = new FileReaderSync();
  stop = flag && new Int32Array(flag);
  const r = await fetch(module);
  if (!r.ok) throw new Error("SQL cannot be loaded into this page.");
  m = (await WebAssembly.instantiate(unpack(new Uint8Array(await r.arrayBuffer())), { env: host })).instance.exports;
  m.__wasm_call_ctors?.();
  den = m.page_open();
}

/** What the server says. Whole numbers that JavaScript would round stay texts. */
const read = (d) => JSON.parse(out.decode(d), (k, v, c) => (typeof v === "number" && Number.isInteger(v) && !Number.isSafeInteger(v) && /^-?\d+$/.test(c?.source) ? c.source : v));

/** Asks the server. `null` when there is none. */
async function there(body, to = "sql") {
  if (!server) return null;
  let r;
  try { r = await fetch(server.url.replace(/sql$/, to), { method: "POST", headers: { "Content-Type": "application/json", ...server.headers }, body }); } catch { throw new Error("The server does not answer."); }
  if (r.status === 401) throw new Error("NOAUTH the server wants a password");
  return new Uint8Array(await r.arrayBuffer());
}
/** Commands that rows have become, as a Redis client would send them: done by the server, a thousand at a time. */
async function hand_on() {
  const d = take(lend("$commands", (p, n) => m.page_file(den, p, n, 1)));
  if (!d.length) return;
  if (!server) throw new Error("Permission Error: there is no server here whose keys could be written");
  const next = (i) => d.indexOf(13, i), v = [];
  for (let i = 0; i < d.length;) {
    let e = next(i), c = []; const n = Number(out.decode(d.subarray(i + 1, e))); i = e + 2;
    for (let k = 0; k < n; k++) { e = next(i); const l = Number(out.decode(d.subarray(i + 1, e))); c.push(out.decode(d.subarray(e + 2, e + 2 + l))); i = e + 4 + l; }
    v.push(c);
  }
  // What becomes of a table is one command, and only that.
  if (v.length === 1 && /^(TABLE\._|DEL$|RENAMENX$)/.test(v[0][0])) {
    let t = ""; for (let i = 0; i < d.length; i += 24576) t += btoa(String.fromCharCode(...d.subarray(i, i + 24576)));
    const a = read(await there(JSON.stringify({ commands: t })));
    if (a.error) throw new Error(a.error);
    return;
  }
  for (let i = 0; i < v.length; i += 1000) {
    const all = read(await there(JSON.stringify(v.slice(i, i + 1000)), "pipeline")), bad = Array.isArray(all) ? all.find((x) => x?.error) : all;
    if (bad?.error) throw new Error(bad.error.replace(/^ERR /, ""));
  }
}
/** Gets what these calls show from the keys that are in the page: one look for each time that they are about. The keys lie in another module, which only the page can reach. */
async function look(calls, then = "") {
  const checked = (d) => { if (d[0] === 123) throw new Error(JSON.parse(out.decode(d)).error.replace(/^ERR /, "")); return d; };
  for (let i = 0; i < calls; i++) {
    const errand = checked(take(lend(then, (p, n) => m.page_errand(den, i, p, n))));
    if (!errand.length) continue;
    const got = await new Promise((yes) => { keys.onmessage = ({ data }) => yes(data); keys.postMessage(errand); });
    checked(take(lend(then, (p, n) => lend(got, (q, k) => m.page_lay(den, i, p, n, q, k)))));
  }
}
/** Tells the module that none of these tables is there. */
function nothing(tables) {
  const text = "VARCHAR", none = (t) => ({ columns: ["key", "type", "head", "rows", "mark", "data"], types: [text, text, text, "BIGINT", text, text], rows: t.args.map((k) => [k, "none", "", null, null, null]) });
  lend(JSON.stringify({ result: tables.map(none) }), (p, k) => m.page_grant(den, p, k));
}
const of_tables = (t) => ["table", "shape", "tables"].includes(t.name);
const only = (e) => /Permission Error|Catalog Error|Binder Error|IO Error/.test(e);

/** One statement. What is only about keys, or about files of the server, is asked there as a whole. */
async function ask({ query, params, rows, ms, as_of, here, readonly }) {
  let q = { query, params, rows, ms }, asked = false, tries = 0;
  web.clear(); refused = "";
  for (;;) {
    const a = JSON.parse(out.decode(take(lend(JSON.stringify(q), (p, n) => m.page_ask(den, p, n)))));
    const lost = a.error && /cannot be read from here|No files found|cannot be listed/.test(a.error);
    if (!a.tables && !lost) {
      if (a.error) throw new Error((/cannot be read any more/.test(a.error) && refused) || a.error);
      // Others may have changed the same table first: then once more, with how it is now.
      try { await hand_on(); } catch (e) { if (!/^TransactionContext Error: Conflict/.test(e.message) || ++tries > 10) throw e; q = { query, params, rows, ms }; continue; }
      return { ...a, live: asked };
    }
    if (a.tables && keys) {
      if (here && !a.tables.every(of_tables)) throw new Error("This is shown when it is run.");
      await look(a.tables.length, as_of); asked = true; q = { ...q, again: true }; continue;
    }
    // Where there is no server, there are only the tables that are here.
    if (a.tables && !server && a.tables.every(of_tables)) { nothing(a.tables); q = { ...q, again: true }; continue; }
    if (here && server) throw new Error("This is shown when it is run: it asks the server.");
    if (!server) throw new Error(lost ? refused || a.error : "Catalog Error: there is no server here whose keys could be shown");
    if (!asked && !a.stays) {
      asked = true;
      const d = read(await there(JSON.stringify({ query, params, as_of, readonly })));
      if (d.result) return { ...d.result, count: d.result.rows.length, there: true };
      if (lost) throw new Error(only(d.error) ? a.error : d.error);
      if (!only(d.error)) throw new Error(d.error.replace(/^ERR /, ""));
    }
    asked = true;
    const n = lend(await there(JSON.stringify({ tables: a.tables, as_of })), (p, k) => m.page_grant(den, p, k));
    if (n) throw new Error(JSON.parse(out.decode(take(n))).error);
    q = { ...q, again: true };
  }
}

const does = {
  start, ask,
  files({ add = [], drop = [] }) { for (const k of drop) files.delete(k); for (const [k, f] of add) files.set(k, f); return [...files].map(([name, f]) => ({ name, size: f.size })); },
  server(x) { server = x.url ? x : null; },
  /** Asks the server alone, if there is one. */
  async far({ query }) { if (!server) return ask({ query, rows: 1e9 }); const d = read(await there(JSON.stringify({ query, readonly: true }))); if (d.error) throw new Error(d.error); return d.result; },
  /** The kinds of keys among the keys that a question brings, as type, name, bytes and whether they run out. What somebody has typed goes first. */
  async kinds({ query, own }) {
    if (typeof kinds_of === "undefined") importScripts("kinds.js");
    const all = (await does.far({ query })).rows, facts = new Map(all.map((r) => [r[0] + "\n" + r[1], r])), types = new Map(), typed = own.map(kind_from), mine = new Map();
    const row = (k, type, names) => { const f = names.map((n) => facts.get(type + "\n" + n)), { re, names: _, ...x } = k; return { ...x, type, n: names.length, bytes: f.reduce((s, r) => s + Number(r[2]), 0), out: f.filter((r) => r[3]).length }; };
    const put = (m, id, n) => { if (m.has(id)) m.get(id).push(n); else m.set(id, [n]); };
    for (const [t, n] of all) { const i = typed.findIndex((k) => fits_kind(k, n)); if (i < 0) { put(types, t, n); continue; } put(mine, `${i} ${t}`, n); if (typed[i].some.length < 20) typed[i].some.push(n); }
    return { seen: all.length, typed: typed.map(({ re, ...k }) => k), own: [...mine].map(([id, v]) => { const at = id.indexOf(" "); return row(typed[Number(id.slice(0, at))], id.slice(at + 1), v); }), found: [...types].flatMap(([type, v]) => kinds_of(v).map((k) => row(k, type, k.names))) };
  },
  /** Where each statement begins and ends, counted in characters. */
  split({ text }) {
    const v = JSON.parse(out.decode(take(lend(text, (p, n) => m.page_split(den, p, n)))));
    if (/^[\0-\x7f]*$/.test(text)) return v;
    const d = into.encode(text);
    return v.map((x) => x.map((i) => out.decode(d.subarray(0, i)).length));
  },
  pretty({ text }) { return out.decode(take(lend(text, (p, n) => m.page_pretty(den, p, n)))); },
  /** The files that COPY has written, as names and lengths. */
  made() { return out.decode(take(m.page_made(den))).split("\n").filter((l) => l && !l.endsWith("\t$commands")).map((l) => { const i = l.indexOf("\t"); return { name: l.slice(i + 1), size: Number(l.slice(0, i)) }; }); },
  file({ name, drop }) { return take(lend(name, (p, n) => m.page_file(den, p, n, drop ? 1 : 0))); },
};
// One after the other: a question that waits for the server must not be overtaken.
let line = Promise.resolve();
onmessage = ({ data: { id, what, x } }) => { line = line.then(async () => {
  try { const v = await does[what](x || {}); postMessage({ id, v }, v instanceof Uint8Array ? [v.buffer] : []); }
  catch (e) { postMessage({ id, e: e instanceof WebAssembly.RuntimeError ? "INTERNAL Error: " + e.message : String(e.message || e), dead: e instanceof WebAssembly.RuntimeError }); }
}); };
