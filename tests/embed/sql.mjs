// SQL in WebAssembly: node sql.mjs path/to/bloodkv.wasm path/to/bloodkv-sql.wasm
import { readFileSync } from "node:fs";
import { deepStrictEqual as eq, ok as assert, rejects } from "node:assert";
import { open, BloodError } from "../../wasm/bloodkv.mjs";

const module = await WebAssembly.compile(readFileSync(process.argv[2])), sql = await WebAssembly.compile(readFileSync(process.argv[3]));
eq(WebAssembly.Module.imports(sql).map((x) => x.name), ["bks_now"]);
const db = await open({ module, sql });
const one = async (q, ...p) => Object.values((await db.sql("SELECT " + q, p))[0])[0];
const bytes = (s) => new TextEncoder().encode(s);

db.all([["HSET", "user:1", "name", "Ana", "age", 31], ["HSET", "user:2", "name", "Bo", "age", 25], ["ZADD", "z", 1.5, "a", 2, "b"], ["JSON.SET", "o:1", "$", '{"id":1,"lines":[{"what":"pen"}]}'], ["SET", "n", 5]]);
const r = await db.sql("SELECT name, age FROM hashes('user:*') WHERE age > ? ORDER BY name", [20]);
eq([...r], [{ name: "Ana", age: 31 }, { name: "Bo", age: 25 }]); eq(r.columns, ["name", "age"]); eq(r.types, ["VARCHAR", "BIGINT"]); eq(JSON.stringify(r[0]), '{"name":"Ana","age":31}');
eq([...await db.sql("SELECT member, score FROM zset($k)", { k: "z" })], [{ member: "a", score: 1.5 }, { member: "b", score: 2 }]);
eq((await db.sql("SELECT lines FROM json('o:*')"))[0], { lines: [{ what: "pen" }] });

// ---- values ----
eq(await one("9007199254740991"), 9007199254740991); eq(await one("9007199254740993"), 9007199254740993n); eq(await one("170141183460469231731687303715884105727"), 170141183460469231731687303715884105727n);
eq(await one("18446744073709551615::UBIGINT"), 18446744073709551615n); eq(await one("sum(x) FROM range(3) t(x)"), 3); eq(await one("2.50"), "2.50"); eq(await one("0.1::DOUBLE"), 0.1); eq(await one("1.5::FLOAT"), 1.5); eq(await one("NULL"), null); eq(await one("true"), true);
eq(await one("'NaN'::DOUBLE"), NaN); eq(await one("'-inf'::DOUBLE"), -Infinity); eq(await one("'a\\xFF'::BLOB"), new Uint8Array([97, 255])); eq(await one("DATE '2026-01-31'"), new Date("2026-01-31")); eq(await one("DATE 'infinity'"), "infinity");
eq(await one("TIMESTAMP '2026-01-31 12:00:00.5'"), new Date("2026-01-31T12:00:00.5Z")); eq(await one("TIMESTAMPTZ '2026-01-31 12:00:00+02'"), new Date("2026-01-31T10:00:00Z")); eq(await one("TIME '01:02:03'"), "01:02:03");
eq(await one("[1, NULL, 9007199254740993]"), [1, null, 9007199254740993n]); eq(await one("{'a': DATE '2020-01-01', 'b \"c\", d': [1.5]}"), { a: new Date("2020-01-01"), 'b "c", d': ["1.5"] }); eq(await one("MAP {'k': 1}"), new Map([["k", 1]]));
eq(await one("'{\"a\": [1]}'::JSON"), { a: [1] }); eq(await one("row(1, 'a')"), [1, "a"]); eq(await one("'x'::ENUM('x', 'it''s, (')"), "x"); eq(await one("[[1, 2]]::INT[2][]"), [[1, 2]]);
eq({ ...(await db.sql("SELECT 1 AS n, 2 AS n, 3 AS N"))[0] }, { n: 1, n_1: 2, N: 3 }); eq((await db.sql("SELECT 1 WHERE false")).length, 0);
for (const x of [1, -5, 2 ** 40, 1.5, 1e300, -0.25, 10n ** 30n, 2n ** 60n, "é'\r\n", "", true, null, new Date(1234567890123), new Uint8Array([0, 255, 92, 39]), new Uint8Array(0), [1, 2], ["a", null], [1.5, 2], [new Date(0)], [[1], [2]], { a: [1] }]) eq(await one("?", x), x);
eq(await one("?", undefined), null); eq(await one("? = 1e19", 1e19), true); eq(await one("?", Infinity), Infinity);

// ---- keys ----
eq((await db.sql("COPY (SELECT i AS id, i * i AS sq FROM range(3) t(i)) TO hashes('sq:{id}')"))[0].Count, 3); eq(db("HGET", "sq:2", "sq"), "4");
await db.sql("CREATE TABLE sales (land TEXT, amount DOUBLE)"); await db.sql("INSERT INTO sales VALUES (?, ?), ('fr', 2)", ["de", 1.5]); eq(db("TYPE", "sales"), "table");
eq([...await db.sql("UPDATE sales SET amount = amount * 2 RETURNING *")], [{ land: "de", amount: 3 }, { land: "fr", amount: 4 }]); eq((await db.sql("SELECT sum(amount) AS s FROM sales"))[0].s, 7);
await rejects(db.sql("DELETE FROM sales", [], { readonly: true }), /Permission Error/);

// ---- files: only those that are handed in ----
const files = { "a.csv": "id,name\n1,Ana\n2,Bo\n", "more/b.csv": bytes("id,name\n3,Cy\n") };
eq((await db.sql("SELECT string_agg(name, ' ' ORDER BY id) AS s FROM read_csv(['a.csv', 'more/*.csv'])", [], { files }))[0].s, "Ana Bo Cy");
await db.sql("COPY (SELECT * FROM 'a.csv') TO 'out.parquet'", [], { files }); eq(Object.keys(files), ["a.csv", "more/b.csv", "out.parquet"]); assert(typeof files["a.csv"] === "string");
eq((await db.sql("SELECT count(*) AS n FROM 'x.parquet'", [], { files: { "x.parquet": new Blob([files["out.parquet"]]) } }))[0].n, 2);
await rejects(db.sql("SELECT * FROM 'a.csv'"), /^Error: a.csv: there is no such file. There is no disk here: hand it in/); await rejects(db.sql("SELECT * FROM 'https://example.com/a.csv'"), /no network/);

// ---- errors, limits, several at once ----
await rejects(db.sql("SELECT 1\nFROM nope"), (e) => e instanceof BloodError && /^Catalog Error/.test(e.message) && e.message.includes("LINE 2: FROM nope\n             ^"));
// A module has little stack: what is too deep is refused, and the next question is answered.
eq(await one("0" + "+1".repeat(150)), 150); for (const n of [400, 5000]) for (const q of ["0" + "+1".repeat(n), "(SELECT ".repeat(n) + "1" + ")".repeat(n)]) { await rejects(db.sql("SELECT " + q), BloodError); eq(await one("1"), 1); }
let t = Date.now(); await rejects(db.sql("SELECT count(*) FROM range(10000000) a(i), range(10000000) b(j) WHERE i * j % 7 = 3", [], { timeout: 200 }), BloodError); assert(Date.now() - t < 3000);
await rejects(db.sql("SELECT count(DISTINCT i) FROM range(5000000) t(i)", [], { memory: 5e6 }), /Out of Memory Error/); await rejects(db.sql("SELECT " + "(".repeat(20000) + "1" + ")".repeat(20000)), BloodError); eq(await one("1"), 1);
eq((await Promise.all(Array.from({ length: 20 }, (_, i) => db.sql("SELECT ? + count(*) AS n FROM hashes('user:*')", [i])))).map((x) => x[0].n), Array.from({ length: 20 }, (_, i) => i + 2));
const other = await open({ module, sql }); other("SET", "n", 7); eq((await other.sql("SELECT value FROM strings('n')"))[0].value, "7"); eq((await db.sql("SELECT value FROM strings('n')"))[0].value, "5"); other.close(); await rejects(other.sql("SELECT 1"), /closed/);
await rejects(db.sql("SELECT 1", [], { asOf: "-1s" }).then(() => db.sql("FROM keys()", [], { asOf: "-1s" })), BloodError);

// ---- the past ----
const past = await open({ module, sql, history: true });
past("HSET", "u:1", "plan", "free"); past("HSET", "u:1", "plan", "pro"); const [, [id]] = past("HISTORY", "u:1", "WITHIDS");
eq([...await past.sql("SELECT now.plan, was.plan AS before FROM hashes('u:*') now JOIN hashes('u:*', as_of = ?) was USING (key)", [id])], [{ plan: "pro", before: "free" }]); eq((await past.sql("SELECT plan FROM hashes('u:*')", [], { asOf: id }))[0].plan, "free");
await past.sql("CREATE TABLE t AS SELECT 1 AS x"); eq(past("HISTORY", "t").length, 1);

// ---- what a keeper gets ----
const kept = new Map(), keeper = { read: () => [...kept].map(([k, v]) => [k.split("@")[0], Number(k.split("@")[1]), v]).sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] - b[1])), write(p, all) { if (all) kept.clear(); for (const [f, o, b] of p) if (b) kept.set(f + "@" + o, b); else for (const k of [...kept.keys()]) if (k.startsWith(f + "@")) kept.delete(k); } };
const a = await open({ module, sql, keeper }); await a.sql("CREATE TABLE t AS SELECT 42 AS x"); await a.close(); const b = await open({ module, sql, keeper }); eq((await b.sql("FROM t"))[0].x, 42); await b.close();
db.close(); console.log("all of it");
