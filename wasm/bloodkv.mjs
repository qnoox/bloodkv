// BloodKV in any JavaScript runtime: browsers, Node, Bun, Deno, workers at the edge. Nothing else is needed.
//
//   import { open } from "./bloodkv.mjs";
//   const db = await open({ name: "app" });      // stays in this browser; open() keeps nothing
//   db("SET", "hello", "world", "EX", 60);
//   db("GET", "hello");                          // "world"
//   db("ASOF", "-5m", "GET", "hello");           // null
//
// The WebAssembly module is looked for next to this file, as bloodkv.wasm.

/** What the database objects to. */
export class BloodError extends Error { }

/** Files are kept in pieces of this size. */
const PIECE = 65536;

/**
 * Opens a database.
 *
 * - `name`: it is kept in this browser under this name, in IndexedDB. Without one it is in memory only.
 * - `history`: `true`, or `{ hours, bytes }`: how much of the past to keep, for HISTORY, ASOF and REVERT. With a name
 *   it is on; if nothing else is said, 24 hours and 16 MB.
 * - `keeper`: something else that keeps the files, see `browser` below for what it has to do.
 * - `module`: where the WebAssembly comes from: an address, bytes, or a WebAssembly.Module, which is what bundlers for
 *   the edge give you. It can also be given in place of the options.
 * - `sql`: the same for the module that answers questions in SQL. It is loaded with the first of them, from bloodkv-sql.wasm.
 * - `onerror`: called when something could not be kept. It is tried again with the next change.
 */
export async function open(options = {}) {
  const plain = Object.prototype.toString.call(options) === "[object Object]";
  let { module = new URL("./bloodkv.wasm", import.meta.url), sql, name, keeper, history, onerror = (e) => console.error("BloodKV:", e) } = plain ? options : { module: options };
  const m = (await WebAssembly.instantiate(await compile(module), {})).exports;
  m.__wasm_call_ctors?.();

  /** Lends bytes to the module for one call. */
  const lend = (bytes, f) => {
    if (!bytes.length) return f(0, 0);
    const p = m.blood_alloc(bytes.length, 16) >>> 0;
    if (!p) throw new BloodError("out of memory");
    new Uint8Array(m.memory.buffer, p, bytes.length).set(bytes);
    // Not after an error: when memory ran out, the module answers nothing any more, and the reason would get lost.
    const r = f(p, bytes.length);
    m.blood_free(p, bytes.length);
    return r;
  };
  const collect = (n) => {
    if (!n) return new Uint8Array(0);
    const p = m.blood_alloc(n, 16) >>> 0;
    if (!p) throw new BloodError("out of memory");
    m.bkv_reply(h, p, n);
    const out = new Uint8Array(m.memory.buffer, p, n).slice();
    m.blood_free(p, n);
    return out;
  };
  let h = lend(crypto.getRandomValues(new Uint8Array(16)), (p, n) => m.bkv_open(p, n)), closed = false;
  const alive = () => { if (closed) throw new BloodError("the database is closed"); };
  const end = () => {
    closed = true;
    try { m.bkv_close(h, Date.now()); } catch { /* it gave up before, and whoever closes it wants to open it again */ }
    h = 0n;
  };

  // ---- what is kept ----

  if (name !== undefined) keeper ??= await browser(String(name));
  if (keeper || history) {
    const { hours = 24, bytes = 16 << 20 } = typeof history === "object" && history || (history === false ? { hours: 0, bytes: 0 } : {});
    try {
      for (const [file, , piece] of keeper ? await keeper.read() : []) lend(utf8.encode(file), (p, n) => lend(piece, (q, k) => m.bkv_file(h, p, n, q, k)));
      const why = collect(m.bkv_start(h, Date.now(), hours * 3600000, bytes) >>> 0);
      if (why.length) throw new BloodError(new TextDecoder().decode(why));
    } catch (e) { end(); await keeper?.close?.(); throw e; }
  }
  let writing = null, fault = null;
  /** Hands the keeper what is new, again and again until there is nothing left. */
  const keep = () => writing ??= (async () => {
    try {
      for (;;) {
        await null; // whatever runs right now goes first
        const all = fault !== null, news = unpack(collect(m.bkv_news(h, all) >>> 0));
        if (!news.length) break;
        await keeper.write(news, all);
        fault = null;
      }
    } catch (e) {
      if (!fault) onerror(e);
      fault = e; // so that next time it gets everything, and starts anew
    } finally { writing = null; }
  })();
  const kept = async () => { await writing; await keep(); if (fault) throw fault; };

  /** Bytes of the Redis protocol in, bytes of the Redis protocol out. */
  const raw = (request) => {
    alive();
    const d = typeof request === "string" ? utf8.encode(request) : request;
    const out = collect(lend(d, (p, n) => m.bkv_run(h, Date.now(), p, n)) >>> 0);
    if (keeper) keep();
    return out;
  };
  const ask = (commands, text) => { const next = reader(raw(write(commands)), text); return commands.map(() => next()); };
  const only = (r) => { if (r instanceof BloodError) throw r; return r; };

  const db = (...command) => only(ask([command], true)[0]);
  /** Like calling the database, but strings come back as the bytes they are. */
  db.bytes = (...command) => only(ask([command], false)[0]);
  /** Several commands in one go. Errors come back in their place. */
  db.all = (commands) => ask(commands, true);
  /** All of them as one transaction. */
  db.atomic = (commands) => only(ask([["MULTI"], ...commands, ["EXEC"]], true).at(-1));
  db.raw = raw;
  /** What SQL in another module wants of the keys, as bytes, and what there is, as bytes. */
  db.serve = (errand) => { alive(); const out = collect(lend(errand, (p, n) => m.bkv_serve(h, Date.now(), p, n)) >>> 0); if (keeper) keep(); return out; };
  /**
   * A question in SQL, about keys and about files that are handed in: `await db.sql("SELECT * FROM hashes('user:*') WHERE age > ?", [30])`.
   * Resolves to the rows as objects. `options`: `asOf`, `timeout` in ms, `memory` in bytes, `readonly`, and `files`, an object with
   * names and what is in them, which afterwards also has those that were written.
   */
  db.sql = async (query, params, options) => {
    alive();
    return (await import("./bloodkv-sql.mjs")).ask(db.serve, sql, query, params, options);
  };
  /** Resolves when everything so far is kept, and throws if that does not work. */
  db.sync = async () => { alive(); if (keeper) await kept(); };
  /** Everything there is, to put wherever you like. */
  db.save = () => { alive(); return collect(m.bkv_save(h) >>> 0); };
  /** Adds what `save` gave. */
  db.load = (bytes) => { alive(); const good = lend(bytes, (p, n) => m.bkv_load(h, Date.now(), p, n)); if (keeper) keep(); if (!good) throw new BloodError("these bytes are damaged"); return db; };
  /** Gives the memory back. Resolves when everything is kept and somebody else may open it. */
  db.close = async () => {
    if (closed) return;
    if (!keeper) return end();
    closed = true;
    try { await kept(); } finally { end(); await keeper.close?.(); }
  };
  return db;
}

/** WebAssembly from an address, from bytes, or ready to run. */
export async function compile(module) {
  if (typeof module === "string" || module instanceof URL) {
    const at = new URL(module, import.meta.url);
    module = at.protocol === "file:" ? await (await import("node:fs/promises")).readFile(at) : await (await fetch(at)).arrayBuffer();
  }
  return module instanceof WebAssembly.Module ? module : WebAssembly.compile(module);
}

/** What `bkv_news` says, as the `keeper` gets it. */
function unpack(d) {
  const out = [], v = new DataView(d.buffer, d.byteOffset), text = new TextDecoder();
  for (let at = 0; at < d.length;) {
    const file = text.decode(d.subarray(at + 1, at + 1 + d[at]));
    at += 1 + d[at];
    const from = Number(v.getBigUint64(at, true)), n = Number(v.getBigUint64(at + 8, true));
    at += 16;
    if (!n) out.push([file]);
    for (let i = 0; i < n; i += PIECE) out.push([file, from + i, d.slice(at + i, at + Math.min(i + PIECE, n))]);
    at += n;
  }
  return out;
}

/**
 * Keeps the files of a database in this browser. A keeper is an object with
 *
 * - `read()`: all the pieces, as `[file, offset, bytes]`, those of one file in order,
 * - `write(pieces, all)`: puts each under its file and offset, in place of what is there. A piece without an offset means
 *   that the file is gone. With `all`, whatever is not among them goes, too. All of it happens or nothing,
 * - `close()`, if there is something to do.
 */
async function browser(name) {
  if (!globalThis.indexedDB) throw new BloodError("there is no IndexedDB here: give open() a `keeper` to keep the data elsewhere");
  // Two tabs that write the same files would ruin them.
  let let_go = () => { };
  if (globalThis.navigator?.locks) await new Promise((good, bad) => navigator.locks.request("bloodkv:" + name, { ifAvailable: true }, (lock) => {
    if (!lock) return bad(new BloodError(`"${name}" is open already, maybe in another tab`));
    return new Promise((f) => { let_go = f; good(); });
  }).catch(bad));
  const done = (r) => new Promise((good, bad) => { r.onsuccess = r.oncomplete = () => good(r.result); r.onerror = r.onabort = () => bad(r.error); });
  let db;
  try {
    const r = indexedDB.open("bloodkv:" + name, 1);
    r.onupgradeneeded = () => r.result.createObjectStore("files");
    db = await done(r);
  } catch (e) { let_go(); throw e; }
  // Not every browser has those locks, or has them everywhere. Whoever came last is the one who may write.
  const me = crypto.getRandomValues(new Uint8Array(16)).join();
  const t = db.transaction("files", "readwrite");
  t.objectStore("files").put(me, "owner");
  await done(t);
  return {
    async read() {
      const s = db.transaction("files").objectStore("files"), range = IDBKeyRange.lowerBound([]);
      const [keys, pieces] = await Promise.all([done(s.getAllKeys(range)), done(s.getAll(range))]);
      return keys.map(([file, offset], i) => [file, offset, pieces[i]]);
    },
    write(pieces, all) {
      const t = db.transaction("files", "readwrite"), s = t.objectStore("files"), end = done(t);
      let lost = false;
      s.get("owner").onsuccess = (e) => {
        if (e.target.result !== me) { lost = true; return t.abort(); }
        if (all) s.delete(IDBKeyRange.lowerBound([]));
        for (const [file, offset, bytes] of pieces) if (bytes) s.put(bytes, [file, offset]); else s.delete(IDBKeyRange.bound([file], [file, []]));
      };
      return end.catch((e) => { throw lost ? new BloodError(`"${name}" was opened elsewhere, and is only kept there now`) : e; });
    },
    close() { db.close(); let_go(); },
  };
}

const utf8 = new TextEncoder();
const END = utf8.encode("\r\n");

/** Commands, each a list of strings, numbers or Uint8Arrays, as the bytes a Redis client would send. */
export function write(commands) {
  const parts = [];
  let size = 0;
  const put = (d) => { parts.push(d); size += d.length; };
  for (const c of commands) {
    put(utf8.encode("*" + c.length + "\r\n"));
    for (const x of c) {
      const d = x instanceof Uint8Array ? x : utf8.encode(String(x));
      put(utf8.encode("$" + d.length + "\r\n")); put(d); put(END);
    }
  }
  const out = new Uint8Array(size);
  let at = 0;
  for (const d of parts) { out.set(d, at); at += d.length; }
  return out;
}

/** Answers a function that reads the replies in `d` one after another. */
export function reader(d, text = true) {
  let at = 0;
  const decoder = new TextDecoder();
  const next = () => {
    const end = d.indexOf(13, at), kind = String.fromCharCode(d[at]), head = decoder.decode(d.subarray(at + 1, end));
    at = end + 2;
    const many = (n) => Array.from({ length: n }, next);
    switch (kind) {
      case "+": return head;
      case "-": return new BloodError(head);
      case ":": return Number.isSafeInteger(Number(head)) ? Number(head) : BigInt(head);
      case ",": return head === "inf" ? Infinity : head === "-inf" ? -Infinity : Number(head);
      case "#": return head === "t";
      case "_": return null;
      case "$": case "=": {
        const n = Number(head);
        if (n < 0) return null;
        const s = d.subarray(at + (kind === "=" ? 4 : 0), at + n);
        at += n + 2;
        return text ? decoder.decode(s) : s.slice();
      }
      case "*": return Number(head) < 0 ? null : many(Number(head));
      case "~": return new Set(many(Number(head)));
      case "%": return new Map(Array.from({ length: Number(head) }, () => [next(), next()]));
      default: throw new BloodError("a reply that starts with " + kind);
    }
  };
  return next;
}
