import { createClient } from "redis";
import { eq, ok, fails, done, port, tls, authority } from "./check.mjs";
for (const RESP of [2, 3]) {
  const r = await createClient({ url: `redis://localhost:${port}`, RESP }).connect(), other = await r.duplicate().connect();
  await r.flushAll();
  eq(await r.set("k", "é ✓", { EX: 100 }), "OK"); eq(await r.get("k"), "é ✓");
  eq((await Promise.all(Array.from({ length: 1000 }, () => r.incr("n")))).at(-1), 1000);
  await r.hSet("h", { a: 1, b: "two" }); eq({ ...(await r.hGetAll("h")) }, { a: "1", b: "two" });
  eq(await r.rPush("l", ["1", "2"]), 2); eq(await r.lRange("l", 0, -1), ["1", "2"]);
  await r.zAdd("z", [{ score: 1.5, value: "a" }, { score: 2, value: "b" }]); eq(await r.zRangeWithScores("z", 0, -1), [{ value: "a", score: 1.5 }, { value: "b", score: 2 }]);
  eq(await r.sAdd("s", ["x", "y"]), 2); eq([...(await r.sMembers("s"))].sort(), ["x", "y"]);
  eq(await r.multi().set("t", "1").incr("t").exec(), ["OK", 2]);
  await r.watch("t"); await other.set("t", "9"); await fails(r.multi().get("t").exec(), "watched keys");
  eq(await r.eval("return ARGV[1] .. KEYS[1]", { keys: ["k"], arguments: ["a"] }), "ak");
  const sub = await r.duplicate().connect(); const heard = new Promise((yes) => sub.pSubscribe("ne*", (m, c) => yes([c, m])).then(() => r.publish("news", "hi"))); eq(await heard, ["news", "hi"]);
  setTimeout(() => other.lPush("q", "x"), 50); eq({ ...(await r.duplicate().connect().then((c) => c.blPop("q", 5))) }, { key: "q", element: "x" });
  await r.xGroupCreate("st", "g", "$", { MKSTREAM: true }); const id = await r.xAdd("st", "*", { f: "v" });
  const got = await r.xReadGroup("g", "me", { key: "st", id: ">" });
  if (RESP === 2) { eq(got[0].messages[0].id, id); eq({ ...got[0].messages[0].message }, { f: "v" }); } else eq(got.st, [[id, ["f", "v"]]]); // which this library hands on as it came
  eq(await r.xAck("st", "g", id), 1);
  await r.json.set("doc", "$", { a: [1, 2], b: { c: true } }); eq(await r.json.get("doc", { path: "$.a[1]" }), [2]); eq(await r.json.numIncrBy("doc", "$.a[0]", 5), [6]);
  eq(await r.ft.create("shop", { name: "TEXT", price: { type: "NUMERIC", SORTABLE: true }, tags: "TAG" }, { ON: "HASH", PREFIX: "p:" }), "OK");
  await r.hSet("p:1", { name: "desk lamp", price: 30, tags: "light,small" }); await r.hSet("p:2", { name: "floor lamp", price: 90, tags: "light" });
  if (RESP === 2) { // for RESP 3 this library has it switched off, as its shape may change
    const found = await r.ft.search("shop", "lamps @tags:{light}", { SORTBY: { BY: "price", DIRECTION: "DESC" }, LIMIT: { from: 0, size: 5 }, RETURN: ["name"], DIALECT: 2 });
    eq(found.total, 2); eq(found.documents.map((d) => [d.id, d.value.name]), [["p:2", "floor lamp"], ["p:1", "desk lamp"]]);
    eq((await r.ft.search("shop", "@price:[$a 50]", { PARAMS: { a: 10 }, DIALECT: 2 })).documents.map((d) => d.id), ["p:1"]); eq((await r.ft.info("shop")).num_docs, 2);
    const sums = await r.ft.aggregate("shop", "*", { STEPS: [{ type: "GROUPBY", REDUCE: [{ type: "COUNT", AS: "n" }, { type: "SUM", property: "@price", AS: "all" }] }] }); eq(sums.results.map((x) => ({ ...x })), [{ n: "2", all: "120" }]);
    const some = await r.ft.aggregateWithCursor("shop", "*", { COUNT: 1, STEPS: [{ type: "SORTBY", BY: "@price" }] }); eq({ ...some.results[0] }, { price: "30" }); eq({ ...(await r.ft.cursorRead("shop", some.cursor)).results[0] }, { price: "90" });
    await r.ft.create("near", { v: { type: "VECTOR", ALGORITHM: "FLAT", TYPE: "FLOAT32", DIM: 2, DISTANCE_METRIC: "L2" } }, { PREFIX: "v:" }); const vec = (...x) => Buffer.from(new Float32Array(x).buffer);
    for (let i = 0; i < 5; i++) await r.hSet(`v:${i}`, { v: vec(i, 0) });
    eq((await r.ft.search("near", "*=>[KNN 2 @v $v AS far]", { PARAMS: { v: vec(3.25, 0) }, SORTBY: "far", RETURN: "far", DIALECT: 2 })).documents.map((d) => [d.id, d.value.far]), [["v:3", "0.0625"], ["v:4", "0.5625"]]); eq(await r.ft.dropIndex("near"), "OK");
  }
  eq([...(await r.ft.tagVals("shop", "tags"))].sort(), ["light", "small"]); eq(await r.ft.dropIndex("shop"), "OK"); await fails(r.ft.tagVals("shop", "tags"), "not found");
  eq([await r.ft.sugAdd("words", "desk lamp", 5), await r.ft.sugAdd("words", "desktop", 3, { PAYLOAD: "p:3" })], [1, 2]); eq(await r.ft.sugGet("words", "DE"), ["desk lamp", "desktop"]);
  eq((await r.ft.sugGetWithPayloads("words", "dekt", { FUZZY: true, MAX: 1 })).map((x) => ({ ...x })), [{ suggestion: "desktop", payload: "p:3" }]); eq([await r.ft.sugDel("words", "desk lamp"), await r.ft.sugDel("words", "desktop"), await r.ft.sugLen("words")], [1, 1, 0]);
  await fails(r.lPush("k", "1"), "WRONGTYPE");
  ok((await r.sendCommand(["HISTORY", "k"])).length >= 1);
}
// Client side caching: the server says when what we remember is no longer true.
const c = await createClient({ url: `redis://localhost:${port}`, RESP: 3, clientSideCache: { ttl: 0, maxEntries: 0 } }).connect(), w = await c.duplicate({ clientSideCache: undefined }).connect();
await w.set("cached", "1"); eq(await c.get("cached"), "1"); eq(await c.get("cached"), "1"); await w.set("cached", "2");
await new Promise((yes) => setTimeout(yes, 50)); eq(await c.get("cached"), "2");
if (tls) {
  const s = await createClient({ url: `rediss://localhost:${tls}`, socket: { ca: authority() }, RESP: 3 }).connect(), big = "é".repeat(150000);
  eq(await s.set("big", big), "OK"); eq(await s.get("big"), big);
  eq((await Promise.all(Array.from({ length: 1000 }, () => s.incr("m")))).at(-1), 1000);
  await fails(createClient({ url: `rediss://localhost:${tls}`, socket: { reconnectStrategy: false } }).on("error", () => {}).connect(), "certificate");
}
done("redis");
