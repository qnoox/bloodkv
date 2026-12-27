// The dashboard without a server: the engine runs in this page, as WebAssembly, and this file stands in for the network
// between them. `make playground` puts it together.
import { open, reader, write, BloodError } from "./bloodkv.mjs";

const wasm = await WebAssembly.compile(await (await fetch("./bloodkv.wasm")).arrayBuffer());
const db = await open(wasm);
const born = Date.now();
let ran = 0, used = 0, sent = 0, latest = "";
const calls = new Map();

// ---- the past: the server reads it from its log; here, each key's versions are kept in a list ----

const versions = new Map(); // "0 key" -> [{ at, cmd, dump, until }], newest last
const bytes_of = (x) => (x instanceof Uint8Array ? x : new TextEncoder().encode(String(x)));
const same = (a, b) => (a && b ? a.length === b.length && a.every((x, i) => x === b[i]) : a === b);

function keys_in(cmd) {
  try { return db("COMMAND", "GETKEYS", ...cmd); } catch { return []; }
}
function note(no, key, cmd) {
  const name = `${no} ${key}`, list = versions.get(name) || [], was = list.at(-1);
  const dump = db.bytes("DUMP", key), until = Number(db("PEXPIRETIME", key));
  if (was ? same(was.dump, dump) && was.until === until : dump === null) return;
  list.push({ at: Math.max(Date.now(), (was?.at ?? 0) + 1), cmd, dump, until });
  if (list.length > 200) list.shift();
  versions.set(name, list);
}
const back_then = (no, key, at) => (versions.get(`${no} ${key}`) || []).findLast((v) => v.at <= at);
function moment(s) {
  const m = /^-(\d+)(ms|s|m|h|d)?$/.exec(s);
  if (m) return Date.now() - m[1] * { ms: 1, s: 1000, m: 60000, h: 3600000, d: 86400000 }[m[2] || "s"];
  const n = /^\d+$/.test(s) ? Number(s) * (s.length > 11 ? 1 : 1000) : Date.parse(s);
  if (Number.isNaN(n)) throw new BloodError("ERR not a time: use -5m, -2h, 2026-01-31T12:00:00Z or Unix seconds");
  return n;
}
const time = {
  HISTORY: (no, [, key, ...more]) => {
    const n = Number(more[more.findIndex((x) => /^count$/i.test(x)) + 1] || 10);
    return (versions.get(`${no} ${key}`) || []).slice(-n).reverse().map((v) => [v.at, v.cmd]);
  },
  ASOF: async (no, [, when, ...cmd]) => {
    const at = moment(when), then = await open(wasm);
    try {
      for (const k of keys_in(cmd)) { const v = back_then(no, k, at); if (v?.dump) then("RESTORE", k, 0, v.dump); }
      return then.bytes(...cmd);
    } finally { then.close(); }
  },
  REVERT: (no, [, key, when]) => {
    const v = back_then(no, key, moment(when));
    if (v?.dump) db("RESTORE", key, Math.max(v.until, 0), v.dump, "REPLACE", "ABSTTL"); else db("DEL", key);
    note(no, key, ["REVERT", key, when]);
    return "OK";
  },
};

// ---- what a server knows about itself ----

const about = {
  INFO: () => {
    const lines = ["bloodkv_version:0.1.0", "threads:1", "multiplexing_api:WebAssembly", `uptime_in_seconds:${Math.ceil((Date.now() - born) / 1000)}`,
      `used_memory:${/used_memory:(\d+)/.exec(db("INFO"))[1]}`, "connected_clients:1", `total_commands_processed:${ran}`, `total_net_output_bytes:${sent}`];
    for (let i = 0; i < 16; i++) { db("SELECT", i); const n = db("DBSIZE"); if (n) lines.push(`db${i}:keys=${n},expires=0,avg_ttl=0`); }
    for (const [name, c] of calls) lines.push(`cmdstat_${name.toLowerCase()}:calls=${c.n},usec=${c.us.toFixed(0)},usec_per_call=${(c.us / c.n).toFixed(2)},rejected_calls=0,failed_calls=${c.bad}`);
    return lines.join("\r\n");
  },
  SLOWLOG: () => [],
  CONFIG: (no, cmd) => (cmd[2] === "databases" ? ["databases", "16"] : []),
  CLIENT: (no, cmd) => { if (!/^list$/i.test(cmd[1])) throw new BloodError("ERR this needs the server"); return `id=1 addr=this-tab name= user=you lib-name=WebAssembly age=${Math.ceil((Date.now() - born) / 1000)} idle=0 cmd=${latest || "-"}\n`; },
};

// ---- instead of the network ----

const b64 = (d) => { let s = ""; for (const b of bytes_of(d)) s += String.fromCharCode(b); return btoa(s); };
/** The shape the server answers in, with every string in base64. */
function shape(x) {
  if (x === null || typeof x === "number" || typeof x === "boolean") return x;
  if (typeof x === "bigint") return Number(x);
  if (x instanceof BloodError) return { error: x.message };
  if (Array.isArray(x)) return x.map(shape);
  return x === "OK" ? x : b64(x);
}

async function serve(no, cmd) {
  cmd = cmd.map(String);
  const name = (cmd[0] || "").toUpperCase(), mine = time[name] || about[name];
  try {
    if (!mine) { ran++; latest = name.toLowerCase(); }
    db("SELECT", no);
    const from = performance.now();
    let r;
    if (mine) r = await mine(no, cmd);
    else {
      const d = db.raw(write([cmd]));
      sent += d.length;
      r = reader(d, false)();
      const c = calls.get(name) || { n: 0, us: 0, bad: 0 };
      c.n++; c.us += (performance.now() - from) * 1000; c.bad += r instanceof BloodError; calls.set(name, c);
      if (/^FLUSH/.test(name)) { for (const [k] of versions) { const i = k.indexOf(" "); if (name === "FLUSHALL" || k.slice(0, i) === String(no)) { db("SELECT", k.slice(0, i)); note(k.slice(0, i), k.slice(i + 1), cmd); } } } else for (const k of keys_in(cmd)) note(no, k, cmd);
    }
    return r instanceof BloodError ? { error: r.message } : { result: shape(r) };
  } catch (e) { return { error: e.message }; }
}

const network = window.fetch.bind(window);
window.fetch = async (path, o) => {
  if (o?.method !== "POST" || (path !== "/" && path !== "/pipeline")) return network(path, o);
  const body = JSON.parse(o.body), no = Number(o.headers["X-DB"] || 0);
  const out = path === "/" ? await serve(no, body) : [];
  if (path !== "/") for (const c of body) out.push(await serve(no, c));
  return { status: 200, json: async () => out };
};

// ---- something to look at ----

const pause = (ms) => new Promise((f) => setTimeout(f, ms));
for (const cmd of [
  ["SET", "greeting", "Hello! This database runs in your browser tab."],
  ["JSON.SET", "user:1001", "$", '{"name":"Ada","plan":"free","visits":3}'], ["JSON.SET", "user:1001", "$.plan", '"pro"'], ["JSON.NUMINCRBY", "user:1001", "$.visits", 1],
  ["JSON.SET", "user:1001", "$", '{"name":"oops"}'],
  ["HSET", "cart:1001", "sku:42", 2, "sku:77", 1, "sku:90", 12], ["HSET", "cart:1001", "sku:42", 3],
  ["ZADD", "scores", 310, "ann", 275, "bo", 190, "cy", 90, "dee"], ["ZINCRBY", "scores", 60, "bo"],
  ["SADD", "tags:post:7", "blood", "databases", "fast"], ["SET", "session:9f2c", "eyJ1c2VyIjoxMDAxfQ", "EX", 1800],
  ["XADD", "events", "*", "type", "click", "page", "/"], ["XADD", "events", "*", "type", "buy", "page", "/cart"],
  ["VADD", "films", "VALUES", 3, 0.9, 0.1, 0, "alien"], ["VADD", "films", "VALUES", 3, 0.8, 0.2, 0, "aliens"], ["VADD", "films", "VALUES", 3, 0, 0.1, 0.9, "amelie"],
  ["LOCK", "deploy", "ann", 600000], ["QPUSH", "mail", '{"to":"ann"}', "PRIORITY", 2], ["QPUSH", "mail", '{"to":"bo"}', "DELAY", 60000],
]) { await serve(0, cmd); await pause(4); }

const s = document.createElement("script");
s.src = "./app.js";
document.body.append(s);
