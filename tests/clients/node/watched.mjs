// Clients that ask Sentinels where the primary is, and that primary is killed.
import { readFileSync } from "node:fs";
import { setTimeout as rest } from "node:timers/promises";
import Redis from "ioredis";
import { createSentinel } from "redis";
import { eq, ok, done } from "./check.mjs";
const sentinels = process.env.SENTINELS.split(",").map((p) => ({ host: "127.0.0.1", port: +p }));
const asker = new Redis(sentinels[0].port), where = async () => +(await asker.call("SENTINEL", "GET-PRIMARY-ADDR-BY-NAME", "main"))[1];
const kill = (port) => process.kill(+readFileSync(`${process.env.GROUP}/${port}.pid`, "utf8"), "SIGKILL");

async function goes_on(incr) {
  const old = await where(); let n = 0, fine = 0;
  for (let i = 0; i < 50; i++) n = await incr();
  kill(old);
  for (const from = Date.now(); fine < 50 && Date.now() - from < 30000;) try { await incr(); fine++; } catch { await rest(50); }
  eq(fine, 50); ok((await where()) !== old);
}

const a = new Redis({ sentinels, name: "main", maxRetriesPerRequest: 1 }); a.on("error", () => {});
await goes_on(() => a.incr("a"));
const b = createSentinel({ name: "main", sentinelRootNodes: sentinels }); b.on("error", () => {}); await b.connect();
await goes_on(() => b.incr("b"));
console.log("ioredis and node-redis with Sentinels: 4 checks"); process.exit(0);
