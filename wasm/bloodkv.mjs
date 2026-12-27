// BloodKV in any JavaScript runtime: browsers, Node, Bun, Deno, workers at the edge. Nothing else is needed.
//
//   import { open } from "./bloodkv.mjs";
//   const db = await open();                     // looks for bloodkv.wasm next to this file
//   db("SET", "hello", "world", "EX", 60);
//   db("GET", "hello");                          // "world"
//   const kept = db.save();                      // a Uint8Array for db.load, another day

/** What the database objects to. */
export class BloodError extends Error { }

/**
 * Opens an empty database in memory. `source` is where the module comes from: an address, bytes, or a
 * WebAssembly.Module, which is what bundlers for the edge give you.
 */
export async function open(source = new URL("./bloodkv.wasm", import.meta.url)) {
  if (typeof source === "string" || source instanceof URL) {
    const at = new URL(source, import.meta.url);
    source = at.protocol === "file:" ? await (await import("node:fs/promises")).readFile(at) : await (await fetch(at)).arrayBuffer();
  }
  const module = source instanceof WebAssembly.Module ? source : await WebAssembly.compile(source);
  const m = (await WebAssembly.instantiate(module, {})).exports;
  m.__wasm_call_ctors?.();

  /** Lends bytes to the module for one call. */
  const lend = (bytes, f) => {
    if (!bytes.length) return f(0, 0);
    const p = m.blood_alloc(bytes.length, 16) >>> 0;
    if (!p) throw new BloodError("out of memory");
    new Uint8Array(m.memory.buffer, p, bytes.length).set(bytes);
    try { return f(p, bytes.length); } finally { m.blood_free(p, bytes.length); }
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
  let h = lend(crypto.getRandomValues(new Uint8Array(16)), (p, n) => m.bkv_open(p, n));
  const alive = () => { if (!h) throw new BloodError("the database is closed"); };

  /** Bytes of the Redis protocol in, bytes of the Redis protocol out. */
  const raw = (request) => {
    alive();
    const d = typeof request === "string" ? utf8.encode(request) : request;
    return collect(lend(d, (p, n) => m.bkv_run(h, Date.now(), p, n)) >>> 0);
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
  /** Everything there is, to keep in a file, IndexedDB, or wherever you like. */
  db.save = () => { alive(); return collect(m.bkv_save(h) >>> 0); };
  /** Adds what `save` gave. */
  db.load = (bytes) => { alive(); if (!lend(bytes, (p, n) => m.bkv_load(h, Date.now(), p, n))) throw new BloodError("these bytes are damaged"); return db; };
  db.close = () => { if (h) m.bkv_close(h); h = 0n; };
  return db;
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
