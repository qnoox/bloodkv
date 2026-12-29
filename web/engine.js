"use strict";
// The worker of the workbench. SQL runs in here, in build/sql.wasm. Files that were dropped are read piece by piece where they
// are, and never leave the computer. Only what is about the keys of a server is asked there.
const files = new Map();          // name → File
const out = new TextDecoder(), into = new TextEncoder();
let m, den, stop, reader, listed = "", server = null;

/** Calls the module with some bytes. */
function lend(x, f) {
  const d = typeof x === "string" ? into.encode(x) : x;
  if (!d.length) return f(0, 0);
  const p = m.blood_alloc(d.length, 16) >>> 0;
  if (!p) throw new Error("Out of Memory Error: the page has no more memory");
  new Uint8Array(m.memory.buffer, p, d.length).set(d);
  try { return f(p, d.length); } finally { m.blood_free(p, d.length); }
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

const host = {
  page_size: (p, n) => files.get(words(p, n))?.size ?? -1,
  page_read(p, n, at, to, len) {
    const f = files.get(words(p, n));
    if (!f) return 1;
    try { const d = new Uint8Array(reader.readAsArrayBuffer(f.slice(at, at + (len >>> 0)))); if (d.length !== len >>> 0) return 1; new Uint8Array(m.memory.buffer, to >>> 0, d.length).set(d); return 0; } catch { return 1; }
  },
  page_list(p, n) { const front = words(p, n); listed = into.encode([...files].filter(([k]) => k.startsWith(front)).map(([k, f]) => f.size + "\t" + k + "\n").join("")); return listed.length; },
  page_listed(p, n) { new Uint8Array(m.memory.buffer, p >>> 0, n >>> 0).set(listed); return listed.length; },
  page_now: () => (stop && Atomics.load(stop, 0) ? Infinity : Date.now() * 1000),
};

async function start({ module, flag }) {
  reader = new FileReaderSync();
  stop = flag && new Int32Array(flag);
  const r = await fetch(module);
  if (!r.ok) throw new Error("SQL cannot be loaded into this page.");
  m = (await WebAssembly.instantiate(await r.arrayBuffer(), { env: host })).instance.exports;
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
/** Tells the module that none of these tables is there. */
function nothing(tables) {
  const text = "VARCHAR", none = (t) => ({ columns: ["key", "type", "head", "rows", "mark", "data"], types: [text, text, text, "BIGINT", text, text], rows: t.args.map((k) => [k, "none", "", null, null, null]) });
  lend(JSON.stringify({ result: tables.map(none) }), (p, k) => m.page_grant(den, p, k));
}
const only = (e) => /Permission Error|Catalog Error|Binder Error|IO Error/.test(e);

/** One statement. What is only about keys, or about files of the server, is asked there as a whole. */
async function ask({ query, params, rows, ms, as_of, here, readonly }) {
  let q = { query, params, rows, ms }, asked = false, tries = 0;
  for (;;) {
    const a = JSON.parse(out.decode(take(lend(JSON.stringify(q), (p, n) => m.page_ask(den, p, n)))));
    const lost = a.error && /cannot be read from here|No files found|cannot be listed/.test(a.error);
    if (!a.tables && !lost) {
      if (a.error) throw new Error(a.error);
      // Others may have changed the same table first: then once more, with how it is now.
      try { await hand_on(); } catch (e) { if (!/^TransactionContext Error: Conflict/.test(e.message) || ++tries > 10) throw e; q = { query, params, rows, ms }; continue; }
      return { ...a, live: asked };
    }
    // Where there is no server, there are only the tables that are here.
    if (a.tables && !server && a.tables.every((t) => ["table", "shape", "tables"].includes(t.name))) { nothing(a.tables); q = { ...q, again: true }; continue; }
    if (here) throw new Error("This is shown when it is run: it asks the server.");
    if (!server) throw new Error(lost ? a.error : "Catalog Error: there is no server here whose keys could be shown");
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
  server(x) { server = x; },
  /** Asks the server alone. */
  async far({ query }) { const d = read(await there(JSON.stringify({ query, readonly: true }))); if (d.error) throw new Error(d.error); return d.result; },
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
