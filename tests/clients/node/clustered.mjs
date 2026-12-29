// Keys on several servers: slots move while we count, and then one of the servers is killed.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { setTimeout as rest } from "node:timers/promises";
import Redis from "ioredis";
import { createCluster } from "redis";
import { eq } from "./check.mjs";
const { GROUP, NODES } = process.env, ports = NODES.split(",").map(Number);

const a = new Redis.Cluster(ports.map((port) => ({ host: "127.0.0.1", port })), { redisOptions: { maxRetriesPerRequest: 1 } }); a.on("error", () => {});
const b = createCluster({ rootNodes: ports.map((p) => ({ url: `redis://127.0.0.1:${p}` })) }); b.on("error", () => {}); await b.connect();

async function counts(incr) {
  let n = 0;
  for (const end = Date.now() + 3000; Date.now() < end; n += 20) await Promise.all([...Array(20).keys()].map((i) => incr(`c${i}`)));
  return n;
}
const total = async () => { let s = 0; for (let i = 0; i < 20; i++) s += +(await a.get(`c${i}`)); return s; };
const first = await counts((k) => a.incr(k));
eq(await total(), first);
eq(await counts((k) => b.incr(k)), (await total()) - first);
eq(await a.pipeline([["set", "{t}a", 1], ["get", "{t}a"]]).exec(), [[null, "OK"], [null, "1"]]);
eq(await b.multi().set("{t}b", "2").get("{t}b").exec(), ["OK", "2"]);
eq(await a.eval("return redis.call('GET', KEYS[1])", 1, "{t}b"), "2");

writeFileSync(`${GROUP}/still`, "");
while (!existsSync(`${GROUP}/stopped`)) await rest(50);
await rest(500);
const at = await a.cluster("KEYSLOT", "c0"), [[, , [, port]]] = (await a.cluster("SLOTS")).filter(([x, y]) => x <= at && at <= y);
process.kill(+readFileSync(`${GROUP}/${port}.pid`, "utf8"), "SIGKILL");
// node-redis asks where a key is only when a server tells it to, so it waits for the dead one, with a real Valkey, too.
let fine = 0;
for (const from = Date.now(); fine < 50 && Date.now() - from < 30000;) try { await a.incr("c0"); fine++; } catch { await rest(50); }
eq(fine, 50);
console.log("ioredis and node-redis with a cluster: 6 checks"); process.exit(0);
