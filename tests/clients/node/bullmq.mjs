// A job queue library that keeps all of its state in long Lua scripts.
import { Queue, Worker, QueueEvents, FlowProducer } from "bullmq";
import { eq, ok, done, port } from "./check.mjs";
const connection = { host: "localhost", port, maxRetriesPerRequest: null };
const q = new Queue("mail", { connection }), ev = new QueueEvents("mail", { connection }); await ev.waitUntilReady();
const seen = [], tries = {};
const w = new Worker("mail", async (job) => {
  tries[job.name] = (tries[job.name] ?? 0) + 1;
  if (job.name === "shaky" && tries.shaky < 3) throw new Error("not yet");
  if (job.name === "hopeless") throw new Error("never");
  await job.updateProgress(50); seen.push(job.data.n); return job.data.n * 2;
}, { connection, concurrency: 10 });
const jobs = await q.addBulk(Array.from({ length: 200 }, (_, n) => ({ name: "send", data: { n } })));
eq(await Promise.all(jobs.map((j) => j.waitUntilFinished(ev, 20000))), jobs.map((_, n) => n * 2));
eq([...seen].sort((a, b) => a - b), jobs.map((_, n) => n));
const late = await q.add("later", { n: 7 }, { delay: 300 }); eq(await late.getState(), "delayed"); eq(await late.waitUntilFinished(ev, 5000), 14);
const shaky = await q.add("shaky", { n: 1 }, { attempts: 5, backoff: { type: "fixed", delay: 20 } }); eq(await shaky.waitUntilFinished(ev, 5000), 2); eq(tries.shaky, 3);
const bad = await q.add("hopeless", { n: 0 }); eq(await bad.waitUntilFinished(ev, 5000).catch((e) => e.message), "never"); eq(await q.getFailedCount(), 1);
await w.pause(); await q.add("low", { n: 1 }, { priority: 9 }); await q.add("high", { n: 2 }, { priority: 1 }); eq(await q.getPrioritizedCount(), 2);
seen.length = 0; w.resume(); while (seen.length < 2) await new Promise((yes) => setTimeout(yes, 10)); eq(seen, [2, 1]);
const flow = await new FlowProducer({ connection }).add({ name: "parent", queueName: "mail", data: { n: 100 }, children: [{ name: "child", queueName: "mail", data: { n: 1 } }, { name: "child", queueName: "mail", data: { n: 2 } }] });
eq(await flow.job.waitUntilFinished(ev, 5000), 200); ok(Object.values(await flow.job.getChildrenValues()).length === 2);
await q.upsertJobScheduler("often", { every: 100 }, { name: "tick", data: { n: 3 } }); while ((tries.tick ?? 0) < 3) await new Promise((yes) => setTimeout(yes, 20)); ok(await q.removeJobScheduler("often"));
await w.close(); await q.obliterate({ force: true });
done("bullmq");
