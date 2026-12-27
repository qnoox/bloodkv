// The WebAssembly module: node wasm.mjs path/to/bloodkv.wasm
import { readFileSync } from "node:fs";
import { deepStrictEqual as eq, throws, rejects } from "node:assert";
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
db("XADD", "s", "1-1", "k", "v"); eq(db("XRANGE", "s", "-", "+"), [["1-1", ["k", "v"]]]);
eq(db("HELLO", 3).get("server"), "bloodkv"); eq(db("SMEMBERS", "none"), new Set()); eq(db("ZSCORE", "z", "a"), 1.5); db("HELLO", 2);
throws(() => db("HISTORY", "hello"), /no files/);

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
console.log("ok");
