// A web API with a rate limit and a cache that never stampedes. Needs nothing but Node: it talks HTTP to BloodKV.
//
//   build/bloodkv &
//   node examples/api.mjs
//   curl localhost:3000/report
import { createServer } from "node:http";

const at = process.env.BLOODKV || "http://localhost:6379", token = process.env.BLOODKV_TOKEN;
async function kv(...command) {
  const r = await fetch(at, { method: "POST", body: JSON.stringify(command), headers: token ? { Authorization: `Bearer ${token}` } : {} });
  const { result, error } = await r.json();
  if (error) throw new Error(error);
  return result;
}

/** From the cache, or from `compute`. However many ask at once, one computes and the others wait for it. */
async function cached(key, ttl, compute) {
  const [status, value, lease] = await kv("FETCH", key, "LEASE", 10_000, "EARLY", ttl / 10);
  if (status === "hit") return value;
  const fresh = await compute();
  await kv("FILL", key, lease, fresh, ttl);
  return fresh;
}

const report = async () => {
  console.log("computing the report");
  await new Promise((done) => setTimeout(done, 1000));
  return JSON.stringify({ made: new Date(), visits: await kv("INCR", "reports") });
};

createServer(async (request, response) => {
  try {
    // 20 requests per minute and address, spread evenly
    const [allowed, left, retry] = await kv("THROTTLE", `api:${request.socket.remoteAddress}`, 20, 60_000);
    response.setHeader("X-RateLimit-Remaining", left);
    if (!allowed) return response.writeHead(429, { "Retry-After": Math.ceil(retry / 1000) }).end("slow down\n");
    if (request.url !== "/report") return response.writeHead(404).end("try /report\n");
    response.setHeader("Content-Type", "application/json");
    response.end(await cached("report", 30_000, report));
  } catch (e) { response.writeHead(500).end(e.message + "\n"); }
}).listen(process.env.PORT || 3000, () => console.log("http://localhost:" + (process.env.PORT || 3000) + "/report"));
