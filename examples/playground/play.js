// The dashboard without a server: the engine runs in this page, as WebAssembly, and this file stands in for the network
// between them. `make playground` puts it together.
import { open, reader, write, BloodError } from "./bloodkv.mjs";

// What you do here is still there tomorrow. A second tab, or a browser that keeps nothing, gets a database of its own.
const db = await open({ name: "playground" }).catch(() => open({ history: true }));
const born = Date.now();
let ran = 0, sent = 0, latest = "";
const calls = new Map();

const bytes_of = (x) => (x instanceof Uint8Array ? x : new TextEncoder().encode(String(x)));

// ---- what a server knows about itself ----

const about = {
  INFO: () => {
    const lines = ["bloodkv_version:0.1.1", "threads:1", "multiplexing_api:WebAssembly", `uptime_in_seconds:${Math.ceil((Date.now() - born) / 1000)}`,
      `used_memory:${/used_memory:(\d+)/.exec(db("INFO"))[1]}`, "connected_clients:1", `total_commands_processed:${ran}`, `total_net_output_bytes:${sent}`];
    for (let i = 0; i < 16; i++) { db("SELECT", i); const n = db("DBSIZE"); if (n) lines.push(`db${i}:keys=${n},expires=0,avg_ttl=0`); }
    for (const [name, c] of calls) lines.push(`cmdstat_${name.toLowerCase()}:calls=${c.n},usec=${c.us.toFixed(0)},usec_per_call=${(c.us / c.n).toFixed(2)},rejected_calls=0,failed_calls=${c.bad}`);
    return lines.join("\r\n");
  },
  SLOWLOG: () => [],
  CONFIG: (no, cmd) => (cmd[2] === "databases" ? ["databases", "16"] : []),
  CLIENT: (no, cmd) => { if (!/^list$/i.test(cmd[1])) throw new BloodError("ERR this needs the server"); return `id=1 addr=this-tab name= user=you lib-name=WebAssembly age=${Math.ceil((Date.now() - born) / 1000)} idle=0 cmd=${latest || "-"}\n`; },
  UNWATCH: () => "OK",
};

// ---- instead of the network ----

const b64 = (d) => { let s = ""; for (const b of bytes_of(d)) s += String.fromCharCode(b); return btoa(s); };
/** The shape the server answers in, with every string in base64, but for an OK that is all there is. */
function shape(x, deep) {
  if (x === null || typeof x === "number" || typeof x === "bigint" || typeof x === "boolean") return x;
  if (x instanceof BloodError) return { error: x.message };
  if (Array.isArray(x)) return x.map((y) => shape(y, true));
  return x === "OK" && !deep ? x : b64(x);
}

const send = (cmds) => { const d = db.raw(write(cmds)), next = reader(d, false); sent += d.length; return cmds.map(next); };

// The page asks for things all the time, and for that has the same connection to the engine as whoever types in the console. So a
// transaction waits here until EXEC, and only then goes there as a whole.
let queue = null, spoiled = false, watched = [];
/** Another one after every change of a key, and when its time was up. The engine sees nobody who could get in between, but there is the rest of the page. */
function version(no, key) {
  db("SELECT", no);
  const there = db("EXISTS", key);
  // What empties a database is no change of a key that is not in there.
  return `${there} ${db("HISTORY", key, "COUNT", 50, "WITHIDS").find(([, [cmd]]) => there || !/^(flush|swapdb)/i.test(cmd))?.[0]}`;
}

/** What was typed in the console and is about a transaction. Nothing for all else, which is answered as ever. */
function typed(no, name, cmd) {
  const no_way = (why) => { spoiled = queue !== null; return new BloodError(why); }, alone = cmd.length === 1;
  // These would change what the page itself gets.
  if (name === "SELECT" || name === "HELLO") return no_way(`ERR ${name.toLowerCase()} needs a connection that lasts`);
  if (!queue) {
    if (name === "MULTI" && alone) queue = [];
    else if (name === "WATCH" && !alone) watched.push(...cmd.slice(1).map((key) => [no, key, version(no, key)]));
    else { if (name === "UNWATCH" || name === "RESET") watched = []; return; }
    return "OK";
  }
  if (alone && /^(EXEC|DISCARD|RESET)$/.test(name)) {
    const all = queue, bad = spoiled, late = watched.some(([n, key, was]) => version(n, key) !== was);
    queue = null; spoiled = false; watched = [];
    if (name === "RESET") return;
    if (name === "DISCARD") return "OK";
    if (bad) return new BloodError("EXECABORT Transaction discarded because of previous errors.");
    if (late) return null;
    // Each goes to the database that was chosen when it was typed.
    return send([["MULTI"], ...all.flatMap(([n, c]) => [["SELECT", n], c]), ["EXEC"]]).at(-1).filter((_, i) => i % 2)
      .map((r, i) => { const [n, c] = all[i], mine = about[c[0].toUpperCase()]; try { return mine ? mine(n, c) : r; } catch (e) { return e; } });
  }
  if (name === "WATCH" && !alone) return new BloodError("ERR Command not allowed inside a transaction");
  // The engine says what it thinks of this one, and forgets it again.
  const r = send([["MULTI"], cmd, ["DISCARD"]])[1];
  if (r === "QUEUED") queue.push([no, cmd]); else spoiled = true;
  return r;
}

async function serve(no, cmd, by_hand) {
  cmd = cmd.map(String);
  const name = (cmd[0] || "").toUpperCase(), mine = about[name];
  try {
    if (!mine) { ran++; latest = name.toLowerCase(); }
    db("SELECT", no);
    const from = performance.now();
    let r = by_hand ? typed(no, name, cmd) : undefined;
    if (r === undefined) r = mine ? mine(no, cmd) : send([cmd])[0];
    if (!mine) {
      const c = calls.get(name) || { n: 0, us: 0, bad: 0 };
      c.n++; c.us += (performance.now() - from) * 1000; c.bad += r instanceof BloodError; calls.set(name, c);
    }
    return r instanceof BloodError ? { error: r.message } : { result: shape(r) };
  } catch (e) { return { error: e.message }; }
}

const network = window.fetch.bind(window);
window.fetch = async (path, o) => {
  if (o?.method !== "POST" || !["/", "/#console", "/pipeline"].includes(path)) return network(path, o);
  const body = JSON.parse(o.body), no = Number(o.headers["X-DB"] || 0), many = path === "/pipeline";
  const out = many ? [] : await serve(no, body, path === "/#console");
  if (many) for (const c of body) out.push(await serve(no, c));
  const d = JSON.stringify(out, (_, x) => (typeof x === "bigint" ? JSON.rawJSON?.(String(x)) ?? Number(x) : x));
  return { status: 200, json: async () => JSON.parse(d), text: async () => d };
};

// ---- something to look at ----

const pause = (ms) => new Promise((f) => setTimeout(f, ms));
if (!db("DBSIZE")) for (const cmd of [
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

// SQL runs in a worker, in a module of its own. What a question needs of the keys, it says here, and gets a copy of that, all of it from one moment.
self.BLOODKV_ALONE = true; document.body.classList.add("alone");
self.BLOODKV_KEYS = () => {
  const { port1, port2 } = new MessageChannel();
  port1.onmessage = ({ data }) => {
    let d;
    try { db("SELECT", state.db); d = db.serve(data); } catch (e) { d = bytes_of(`-${e.message}`); }
    port1.postMessage(d, [d.buffer]);
  };
  return port2;
};
for (const name of ["app", "plot", "board", "note", "kinds", "bench"]) { const s = document.createElement("script"); s.src = `./${name}.js`; s.async = false; document.body.append(s);
  // The page has long been read by now, so the dashboard has to be told when all of it is there.
  if (name === "bench") s.onload = () => window.dispatchEvent(new Event("DOMContentLoaded"));
}
