import Redis from "ioredis";
import { eq, ok, fails, done, port, tls, authority } from "./check.mjs";
const r = new Redis(port), other = new Redis(port);
await r.flushall();
eq(await r.set("k", "é ✓"), "OK"); eq(await r.get("k"), "é ✓");
const blob = Buffer.from([0, 255, 13, 10, 1]); await r.set("b", blob); eq(await r.getBuffer("b"), blob);
const p = r.pipeline(); for (let i = 0; i < 1000; i++) p.incr("n"); eq((await p.exec()).at(-1), [null, 1000]);
await r.hset("h", { a: 1, b: "two" }); eq(await r.hgetall("h"), { a: "1", b: "two" });
eq(await r.rpush("l", 1, 2, 3), 3); eq(await r.lrange("l", 0, -1), ["1", "2", "3"]);
await r.zadd("z", 1.5, "a", 2, "b"); eq(await r.zrange("z", 0, -1, "WITHSCORES"), ["a", "1.5", "b", "2"]);
eq(await r.multi().set("t", 1).incr("t").exec(), [[null, "OK"], [null, 2]]);
await r.watch("t"); await other.set("t", 9); eq(await r.multi().get("t").exec(), null);
r.defineCommand("addto", { numberOfKeys: 1, lua: "return redis.call('incrby', KEYS[1], ARGV[1])" }); eq(await r.addto("s", 5), 5); eq(await r.addto("s", 5), 10);
const heard = new Promise((yes) => other.on("message", (c, m) => yes([c, m]))); await other.subscribe("news"); eq(await r.publish("news", "hi"), 1); eq(await heard, ["news", "hi"]);
const waits = new Redis(port), popped = waits.blpop("q", 5); setTimeout(() => r.lpush("q", "x"), 50); eq(await popped, ["q", "x"]);
await r.xgroup("CREATE", "st", "g", "$", "MKSTREAM"); const id = await r.xadd("st", "*", "f", "v");
eq(await r.xreadgroup("GROUP", "g", "me", "COUNT", 5, "STREAMS", "st", ">"), [["st", [[id, ["f", "v"]]]]]); eq(await r.xack("st", "g", id), 1);
const all = []; for await (const ks of r.scanStream({ match: "?" })) all.push(...ks); ok(all.length >= 6);
await fails(r.lpush("k", 1), "WRONGTYPE");
await r.call("JSON.SET", "doc", "$", '{"a":[1,2]}'); eq(await r.call("JSON.GET", "doc", "$.a[1]"), "[2]");
ok((await r.call("HISTORY", "k")).length >= 1);
if (tls) {
  const s = new Redis(`rediss://localhost:${tls}`, { tls: { ca: authority() } }), big = Buffer.alloc(300000, "é");
  eq(await s.ping(), "PONG"); eq(s.stream.encrypted, true); eq(await s.set("big", big), "OK"); eq(await s.getBuffer("big"), big);
  const q = s.pipeline(); for (let i = 0; i < 1000; i++) q.incr("m"); eq((await q.exec()).at(-1), [null, 1000]);
  const distrusts = new Redis(`rediss://localhost:${tls}`, { retryStrategy: null, maxRetriesPerRequest: 0 }), why = new Promise((yes) => distrusts.on("error", yes)); ok(/certificate/.test((await why).message));
}
done("ioredis");
