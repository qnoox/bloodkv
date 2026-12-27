// The client that is built into Bun.
import { RedisClient } from "bun";
import { eq, port } from "./check.mjs";
const r = new RedisClient(`redis://localhost:${port}`), w = new RedisClient(`redis://localhost:${port}`);
await r.send("FLUSHALL", []);
await r.set("k", "é ✓"); eq(await r.get("k"), "é ✓"); eq(await r.incr("n"), 1); eq(await r.exists("k"), true);
await r.hmset("h", ["a", "1", "b", "two"]); eq(await r.hmget("h", ["a", "b"]), ["1", "two"]);
eq((await Promise.all(Array.from({ length: 1000 }, () => r.incr("m")))).at(-1), 1000);
const heard = new Promise((yes) => w.subscribe("news", (m, c) => yes([c, m]))); await Bun.sleep(50); await r.publish("news", "hi"); eq(await heard, ["news", "hi"]);
eq((await r.send("HISTORY", ["k"])).length >= 1, true);
console.log(`bun ${Bun.version}: built-in client`); process.exit(0);
