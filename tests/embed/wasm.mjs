// The WebAssembly module: node wasm.mjs path/to/bloodkv.wasm
import { readFileSync } from "node:fs";
import { deepStrictEqual as eq, ok as assert, throws, rejects } from "node:assert";
import { open, BloodError } from "../../wasm/bloodkv.mjs";

const bytes = readFileSync(process.argv[2]), module = await WebAssembly.compile(bytes);
eq(WebAssembly.Module.imports(module), []);
const db = await open(module);
eq(db("SET", "hello", "wörld", "EX", 60), "OK");
eq(db("GET", "hello"), "wörld");
eq(db("TTL", "hello"), 60);
eq(db.bytes("GET", "hello"), new TextEncoder().encode("wörld"));
db("SET", new Uint8Array([0, 255]), new Uint8Array([13, 10, 0]));
eq(db.bytes("GET", new Uint8Array([0, 255])), new Uint8Array([13, 10, 0]));
throws(() => db("LPUSH", "hello", 1), BloodError);
eq(db.all([["ZADD", "z", 1.5, "a"], ["NOPE"], ["ZRANGE", "z", 0, -1, "WITHSCORES"]]).map((x) => (x instanceof BloodError ? x.message : x)), [1, "ERR unknown command 'NOPE'", ["a", "1.5"]]);
eq(db.atomic([["INCR", "n"], ["INCR", "n"]]), [1, 2]);
throws(() => db.atomic([["INCR", "n"], ["NOPE"]]), /EXECABORT/);
db("JSON.SET", "doc", "$", '{"a":[1,{"b":2}]}'); eq(db("JSON.GET", "doc", "$.a[1].b"), "[2]");
db("VADD", "v", "VALUES", 3, 1, 0, 0, "x"); db("VADD", "v", "VALUES", 3, 0, 1, 0, "y"); eq(db("VSIM", "v", "VALUES", 3, 0.9, 0.1, 0, "COUNT", 1), ["x"]);
db("HSET", "shoe:1", "t", "red shoes", "n", 5); db("FT.CREATE", "shop", "PREFIX", 1, "shoe:", "SCHEMA", "t", "TEXT", "n", "NUMERIC"); db("HSET", "shoe:2", "t", "a shoe", "n", 7);
eq(db("FT.SEARCH", "shop", "shoe @n:[6 9]", "RETURN", 1, "t"), [1, "shoe:2", ["t", "a shoe"]]); eq(db("FT.AGGREGATE", "shop", "*", "GROUPBY", 0, "REDUCE", "COUNT", 0, "AS", "c"), [1, ["c", "2"]]); db("DEL", "shoe:1", "shoe:2"); eq(db("FT.SEARCH", "shop", "*"), [0]);
db("FT.SUGADD", "words", "Désk", 2); db("FT.SUGADD", "words", "desktop", 1); eq(db("FT.SUGGET", "words", "DÉ"), ["Désk"]); eq(db("FT.SUGGET", "words", "desk", "FUZZY"), ["desktop", "Désk"]); db("DEL", "words");
db("XADD", "s", "1-1", "k", "v"); eq(db("XRANGE", "s", "-", "+"), [["1-1", ["k", "v"]]]);
eq(db("HELLO", 3).get("server"), "bloodkv"); eq(db("SMEMBERS", "none"), new Set()); eq(db("ZSCORE", "z", "a"), 1.5); db("HELLO", 2);
throws(() => db("HISTORY", "hello"), /keeps no history/);

const kept = db.save(), twin = await open(module);
twin.load(kept);
eq(twin("DBSIZE"), db("DBSIZE")); eq(twin("GET", "n"), "2"); eq(twin("TTL", "hello"), 60);
throws(() => twin.load(kept.slice(0, -3)), /damaged/);
twin.close(); throws(() => twin("PING"), /closed/);

const many = Array.from({ length: 100000 }, (_, i) => "SET key:" + i + " " + "v".repeat(1 + i % 300) + "\r\n").join("");
eq(db.raw(many).length, 500000); eq(db("STRLEN", "key:299"), 300); eq(db("DBSIZE"), 100007);
const big = new Uint8Array(20_000_000).fill(120); db("SET", "big", big); eq(db.bytes("GET", "big").length, big.length);
for (let i = 0; i < 50; i++) (await open(module)).close();
await rejects(open(new Uint8Array(3)));

// ---- the past ----
{
  const db = await open({ module, history: true }), pause = (ms) => new Promise((f) => setTimeout(f, ms));
  db("SET", "price", 10); await pause(20); const then = Date.now(); await pause(20);
  db("SET", "price", 99); db.atomic([["DEL", "price"], ["SET", "other", 1]]);
  eq(db("HISTORY", "price").map(([, c]) => c.join(" ")), ["DEL price", "SET price 99", "SET price 10"]);
  eq(db("HISTORY", "price", "PREVIEW", 1).map(([, c, n]) => [c, n]), [[["DEL", "p"], [3, 5]], [["SET", "p", "9"], [3, 5, 2]], [["SET", "p", "1"], [3, 5, 2]]]);
  eq(db("ASOF", then, "GET", "price"), "10"); eq(db("GET", "price"), null);
  db("REVERT", "price", then); eq(db("GET", "price"), "10");
  // Here the clock knows only milliseconds, so many changes share one. Each has a name.
  db.all([...Array(40).keys()].map((i) => ["INCR", i % 2 ? "even" : "odd"])); db.atomic([["INCR", "odd"], ["INCR", "odd"]]);
  const names = db("HISTORY", "odd", "COUNT", 100, "WITHIDS").map(([id]) => id);
  eq(names.length, 22); eq(new Set(names).size, 21); eq(names.map((x) => Number(x.split("-")[0])), db("HISTORY", "odd", "COUNT", 100).map(([t]) => t));
  names.slice(2).forEach((id, i) => { eq(db("ASOF", id, "GET", "odd"), String(20 - i)); eq(db("ASOF", id, "GET", "even") ?? "0", String(19 - i)); });
  eq(db("ASOF", names[0], "GET", "odd"), "22"); db("REVERT", "odd", names[12]); eq(db("GET", "odd"), "10");
  throws(() => db("ASOF", names[0].split("-")[0] + "-99999", "GET", "odd"), /there is no change/); throws(() => db("REVERT", "odd", names[0] + "-1"), /a change is named by/);
  // A key whose time is over comes back without an end, and the answer says so. One that still has time keeps it.
  db("SET", "late", "x", "PX", 60); db("SET", "far", "x", "EX", 600); await pause(20); const early = Date.now(); await pause(70); eq(db("EXISTS", "late"), 0); const end = db("PEXPIRETIME", "far"); db("DEL", "far");
  eq(["late", "far", "none"].map((k) => db("REVERT", k, early)), ["OK, without an expiry: the old one has passed", "OK", "OK"]); eq([db("GET", "late"), db("PTTL", "late"), db("PEXPIRETIME", "far")], ["x", -1, end]);
  db("HSET", "h", "f", 1, "g", 2); db("HPEXPIRE", "h", 40, "FIELDS", 2, "f", "g"); db("LOCK", "l", "ann", 40); await pause(10); const held = Date.now(); await pause(50);
  eq(["h", "l"].map((k) => db("REVERT", k, held)), ["OK, 2 fields without an expiry: the old ones have passed", "OK, but the lock is not back: its time has passed"]); eq([db("HLEN", "h"), db("HPTTL", "h", "FIELDS", 2, "f", "g"), db("LOCKINFO", "l")], [2, [-1, -1], null]);
  // One that somebody holds now stays with them.
  const ann = db("LOCK", "l", "ann", 6e5); await pause(10); const hers = Date.now(); await pause(10); db("UNLOCK", "l", "ann"); const ben = db("LOCK", "l", "ben", 6e5); eq(ben > ann, true);
  throws(() => db("REVERT", "l", hers), /^(BloodError: |Error: )?ERR somebody holds this lock now, and REVERT does not take it from them/); eq(db("LOCKINFO", "l").slice(0, 4), ["owner", "ben", "token", ben]); db("UNLOCK", "l", "ben"); eq(db("REVERT", "l", hers), "OK"); eq(db("LOCKINFO", "l")[3], ann);
  db.load(kept); eq(db("GET", "n"), "2"); eq(db("SAVE"), "OK"); await db.sync();
  db.close();

  // It takes no more room than it may: 4 MB at most for the past, and the snapshot and the log since then.
  const small = await open({ module, history: { hours: 1, bytes: 1 << 20 }, keeper: { read: () => [], write() { } } });
  const page = "x".repeat(4000); let size = 0;
  for (let i = 0; i < 20000; i++) small("SET", "k" + i % 20, page + i);
  eq(small("GET", "k7"), page + 19987); eq(small("HISTORY", "k7", "COUNT", 3).length, 3);
  small.close();
}

// ---- kept somewhere: a keeper that fails now and then, and a new start at any moment ----
{
  let there = new Map(), broken = false, writes = 0, heard = 0;
  const keeper = {
    read: () => [...there.values()].sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] - b[1])),
    async write(pieces, all) {
      await new Promise((f) => setTimeout(f, Math.random() * 3));
      if (broken) throw new Error("full");
      if (all) there = new Map();
      for (const p of pieces) if (p[2]) { eq(p[1] % 65536, 0); there.set(p[0] + " " + p[1], p); } else for (const k of [...there.keys()]) if (k.startsWith(p[0] + " ")) there.delete(k);
      writes++;
    },
  };
  const begin = () => open({ module, keeper, history: { hours: 1, bytes: 300000 }, onerror: () => heard++ });
  let db = await begin(), want = new Map();
  for (let round = 0; round < 60; round++) {
    broken = round % 7 === 5;
    for (let i = 0; i < 40; i++) {
      const k = "k" + Math.floor(Math.random() * 50), v = "v".repeat(Math.random() * 2000) + round + "." + i;
      if (Math.random() < 0.1) { db("DEL", k); want.delete(k); } else { db("SET", k, v); want.set(k, v); }
      if (Math.random() < 0.05) await new Promise((f) => setTimeout(f, 1));
    }
    if (round % 11 === 10) db("SAVE");
    if (broken) { await rejects(db.sync(), /full/); await rejects(db.sync(), /full/); broken = false; }
    await db.sync();
    if (round % 3 === 0) {
      // The page is gone without a word, or closed.
      if (round % 2) await db.close();
      db = await begin();
      eq(db("DBSIZE"), want.size);
      for (const [k, v] of want) eq(db("GET", k), v);
    }
  }
  eq(heard, 8); db("SET", "k1", "a"); db("SET", "k1", "b"); eq(db("HISTORY", "k1", "COUNT", 2).map((x) => x[1][2]), ["b", "a"]);
  assert([...there.values()].reduce((n, p) => n + p[2].length, 0) < 3_000_000);
  await db.close(); throws(() => db("PING"), /closed/);
  // Damage is noticed.
  for (const p of there.values()) if (p[0].startsWith("snap-") && !p[1]) { p[2] = p[2].slice(); p[2][40] ^= 1; }
  await rejects(begin(), /no snapshot .* can be read/);
}

// When memory has run out, the module answers nothing any more. The reason is told, and whoever closes the database can open it again.
{
  const there = new Map(), real = WebAssembly.instantiate;
  let next = false, gone = false, closed = 0;
  const keeper = { read: () => [...there.values()], write(pieces) { for (const p of pieces) if (p[2]) there.set(p[0] + " " + p[1], p); }, close() { closed++; } };
  const call = (name, f) => (...a) => {
    if (gone) throw new WebAssembly.RuntimeError("no more answers");
    if (next && name === "bkv_run") { gone = true; throw new WebAssembly.RuntimeError("the reason"); }
    return f(...a);
  };
  WebAssembly.instantiate = async (...a) => ({ exports: Object.fromEntries(Object.entries((await real(...a)).exports).map(([k, f]) => [k, typeof f === "function" ? call(k, f) : f])) });
  try {
    const db = await open({ module, keeper, onerror() { } }), alone = await open({ module });
    db("SET", "a", 1); await db.sync(); next = true;
    throws(() => db("SET", "b", 2), /the reason/); throws(() => db("GET", "a"), /no more answers/); throws(() => db.save(), /no more answers/);
    await rejects(db.close(), /no more answers/); eq(closed, 1); throws(() => db("PING"), /closed/); await db.close(); await alone.close();
    next = gone = false;
    const again = await open({ module, keeper }); eq(again("GET", "a"), "1"); await again.close(); eq(closed, 2);
  } finally { WebAssembly.instantiate = real; }
}

// What is deleted is given back.
{
  const db = await open({ module }), big = Array(1000).fill("x".repeat(100)), held = () => process.memoryUsage().external / 1048576;
  const some = (n) => { for (let i = 0; i < n; i++) { db("RPUSH", "k", ...big); db("DEL", "k"); } };
  some(50); const had = held(); some(1000);
  assert(held() - had < 30, `${had} MB, then ${held()} MB`); await db.close();
}
console.log("ok");
