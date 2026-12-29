// The engine that the page runs SQL with (web/engine.js and build/sql.wasm), without a browser: every format there and back.
//   node tests/embed/page.js build/sql.wasm.gz [csv,xlsx]
const { readFileSync } = require("node:fs"), { deepStrictEqual: eq, match } = require("node:assert"), vm = require("node:vm"), path = require("node:path"), { gunzipSync } = require("node:zlib");
const wasm = process.argv[2].endsWith(".gz") ? gunzipSync(readFileSync(process.argv[2])) : readFileSync(process.argv[2]), code = readFileSync(path.join(__dirname, "../../web/engine.js"), "utf8");
const file = (d) => ({ d: Buffer.from(d), get size() { return this.d.length; }, slice(a, b) { return file(this.d.subarray(a, b)); } });

(async () => {
  let n = 0; const wait = new Map();
  const page = vm.createContext({
    TextDecoder, TextEncoder, WebAssembly, Atomics, console, Infinity, Date, JSON, Uint8Array, Int32Array, File: class { constructor([t]) { return file(t); } },
    FileReaderSync: class { readAsArrayBuffer(f) { return Uint8Array.from(f.d).buffer; } },
    fetch: async () => ({ ok: true, arrayBuffer: async () => wasm }),
    postMessage: ({ id, v, e }) => { const [good, bad] = wait.get(id); wait.delete(id); if (e === undefined) good(v); else bad(new Error(e)); },
  });
  vm.runInContext(code, page);
  const call = (what, x) => new Promise((good, bad) => { wait.set(++n, [good, bad]); page.onmessage({ data: { id: n, what, x } }); });
  const ask = async (query, more) => (await call("ask", { query, rows: 1000, ms: 60000, ...more })).rows.map((r) => [...r]);
  await call("start", { module: "sql.wasm" });

  eq(await ask("SELECT 1 + 1 AS a, 'x' || 'y' AS b"), [[2, "xy"]]);
  await ask("CREATE TABLE t AS SELECT i, 'n' || i AS name, i * 1.5::DOUBLE AS x, DATE '2026-01-01' + i::INTEGER AS d FROM range(3000) r(i)");
  const only = process.argv[3];
  for (const end of only ? only.split(",") : ["csv", "csv.gz", "tsv", "json", "ndjson", "ndjson.zst", "parquet", "xlsx", "xls", "ods", "duckdb"]) {
    await ask(`COPY t TO 'made.${end}'`);
    const made = [...await call("made")];
    eq(made.map((x) => x.name), ["made." + end], end);
    const d = await call("file", { name: "made." + end, drop: true });
    eq(d.length, made[0].size);
    await call("files", { add: [["back." + end, file(d)]] });
    eq(await ask(`SELECT count(*)::INTEGER, sum(i)::INTEGER, count(DISTINCT name)::INTEGER, sum(x)::INTEGER, max(d)::VARCHAR FROM 'back.${end}'`), [[3000, 4498500, 3000, 6747750, "2034-03-19"]], end);
    console.log("ok  ", end);
  }
  await call("ask", { query: "SELECT nothing FROM t", rows: 1 }).then(() => { throw new Error("no error"); }, (e) => match(e.message, /Referenced column "nothing" not found/));
  await call("ask", { query: "SELECT * FROM hashes('user:*')", rows: 1 }).then(() => { throw new Error("no error"); }, (e) => match(e.message, /no server/));
  eq(await call("pretty", { text: "select 1 from t" }), "SELECT 1\nFROM t\n");
  console.log("page.js: ok");
})().catch((e) => { console.error(e.stack); process.exit(1); });
