// Questions in SQL for bloodkv.mjs, which loads this file and bloodkv-sql.wasm when somebody asks the first one.
import { BloodError, compile, reader } from "./bloodkv.mjs";

const HERE = new URL("./bloodkv-sql.wasm", import.meta.url);
const utf8 = new TextEncoder(), decoder = new TextDecoder();

/** After a question that took more than this, its memory goes back. */
const LARGE = 1 << 28;
let from, module, running;

/** The module that answers. All databases share it. */
async function start(source = HERE) {
  if (from !== source) { from = source; running = null; module = compile(source); module.catch(() => { from = undefined; }); }
  const m = await module;
  if (!running) { running = (await WebAssembly.instantiate(m, { env: { bks_now: () => Date.now() } })).exports; running.__wasm_call_ctors?.(); }
  return running;
}

/** Asks a question. `serve` does what it needs of the database. */
export async function ask(serve, source, query, params, { files = {}, asOf, timeout, memory, readonly } = {}) {
  params ??= [];
  const named = !Array.isArray(params), values = Object.values(params).map(given);
  const question = utf8.encode(JSON.stringify({
    query: String(query), params: named ? Object.fromEntries(Object.keys(params).map((k, i) => [k, values[i][0]])) : values.map((v) => v[0]), types: values.map((v) => v[1]),
    as_of: asOf === undefined ? undefined : String(asOf instanceof Date ? asOf.getTime() : asOf), timeout, memory, readonly,
  }));
  const there = await Promise.all(Object.entries(files).map(async ([name, x]) => [utf8.encode(name), x instanceof Uint8Array ? x : new Uint8Array(await new Response(x).arrayBuffer())]));
  const m = await start(source);
  // Nothing else can run until the end, so there is one question at a time.
  const lend = (bytes, f) => {
    if (!bytes.length) return f(0, 0);
    const p = m.blood_alloc(bytes.length, 16) >>> 0;
    if (!p) throw new BloodError("out of memory");
    new Uint8Array(m.memory.buffer, p, bytes.length).set(bytes);
    // Not after an error, whose reason would get lost: the module answers nothing any more then.
    const r = f(p, bytes.length);
    m.blood_free(p, bytes.length);
    return r;
  };
  const collect = (n) => {
    if (!n) return new Uint8Array(0);
    const p = m.blood_alloc(n, 16) >>> 0;
    if (!p) throw new BloodError("out of memory");
    m.bks_take(q, p, n);
    const out = new Uint8Array(m.memory.buffer, p, n).slice();
    m.blood_free(p, n);
    return out;
  };
  let q, whole = false;
  try {
    q = lend(question, (p, n) => m.bks_ask(p, n));
    for (const [name, x] of there) if (!lend(name, (p, n) => lend(x, (r, k) => m.bks_file(q, p, n, r, k)))) throw new BloodError(`${decoder.decode(name)}: this is no name for a file`);
    let brought = new Uint8Array(0), out;
    for (;;) {
      out = collect(lend(brought, (p, n) => m.bks_step(q, p, n)) >>> 0);
      if (m.bks_done(q)) break;
      brought = serve(out);
    }
    if (out[0] === 33) { whole = true; throw new BloodError(decoder.decode(out.subarray(out.indexOf(10) + 1, -2)).replace(/^ERR /, "")); }
    const made = collect(m.bks_made(q) >>> 0), v = new DataView(made.buffer);
    for (let at = 0; at < made.length;) {
      const next = () => { const n = v.getUint32(at, true); at += 4 + n; return made.slice(at - n, at); };
      const name = decoder.decode(next());
      files[name] = next();
    }
    whole = true;
    return rows(out);
  } catch (e) {
    // Out of memory, or of stack: this instance is of no more use, and the next question gets a new one.
    throw e instanceof WebAssembly.RuntimeError || e instanceof RangeError ? new BloodError(`this question was too much: ${e.message}`) : e;
  } finally {
    if (whole) m.bks_end(q);
    if (!whole || m.memory.buffer.byteLength > LARGE) running = null;
  }
}

/** The rows of an answer as objects. The array also has `columns` and `types`. */
function rows(d) {
  const says = new Map([...reader(d, false)()].map(([k, v]) => [decoder.decode(k), v]));
  const types = says.get("types").map((x) => decoder.decode(x)), made = types.map(maker), columns = [];
  // No two have the same name: a second `n` is `n_1`.
  for (const x of says.get("columns")) { const n = decoder.decode(x); let k = n; for (let i = 1; columns.includes(k); i++) k = `${n}_${i}`; columns.push(k); }
  const out = says.get("rows").map((r) => Object.fromEntries(r.map((x, i) => [columns[i], x === null ? null : made[i](x)])));
  return Object.defineProperties(out, { columns: { value: columns }, types: { value: types } });
}

const as_is = (x) => x, as_text = (x) => decoder.decode(x);
const as_whole = (x) => { const t = decoder.decode(x), n = Number(t); return Number.isSafeInteger(n) ? n : BigInt(t); };
const as_real = (x) => (typeof x === "number" ? x : { inf: Infinity, "-inf": -Infinity }[decoder.decode(x)] ?? NaN);
/** What a `Date` cannot be, like `infinity`, stays a text. */
const as_date = (x) => { const t = decoder.decode(x), d = new Date(t.length > 10 ? t.replace(" ", "T").replace(/\+00$/, "") + "Z" : t); return isNaN(d) ? t : d; };
const BY_TYPE = {
  HUGEINT: as_whole, UBIGINT: as_whole, UHUGEINT: as_whole, FLOAT: as_real, DOUBLE: as_real, DATE: as_date, TIMESTAMP: as_date, TIMESTAMP_S: as_date, TIMESTAMP_MS: as_date, TIMESTAMP_NS: as_date,
  JSON: (x) => JSON.parse(decoder.decode(x)), BLOB: as_is, BOOLEAN: as_is, TINYINT: as_is, SMALLINT: as_is, INTEGER: as_is, BIGINT: as_is, UTINYINT: as_is, USMALLINT: as_is, UINTEGER: as_is,
};

/** What makes values out of those in an answer, for a type as it is written: `DECIMAL(9,2)[]`, `STRUCT(a DATE, "b c" BLOB)`. */
function maker(type) {
  const words = type.match(/"(?:[^"]|"")*"|'(?:[^']|'')*'|\w+|\S/g);
  let at = 0;
  const many = (f) => { const v = []; do { at++; v.push(f()); } while (words[at] === ","); at++; return v; };
  const one = () => {
    const name = words[at++];
    while (/^(WITH|TIME|ZONE)$/.test(words[at])) at++;
    let f = BY_TYPE[name] ?? as_text;
    if (words[at] === "(") {
      if (name === "STRUCT") { const v = many(() => { at++; return one(); }); f = (x) => Object.fromEntries([...x].map(([k, y], i) => [decoder.decode(k), y === null ? null : v[i](y)])); }
      else if (name === "TUPLE") { const v = many(one); f = (x) => [...x.values()].map((y, i) => (y === null ? null : v[i](y))); }
      else if (name === "MAP") { const [k, v] = many(one); f = (x) => new Map([...x].map(([a, b]) => [k(a), b === null ? null : v(b)])); }
      else if (name === "UNION") many(() => { at++; return one(); });
      else many(() => at++);
    }
    while (words[at] === "[") { while (words[at++] !== "]"); const of = f; f = (x) => x.map((y) => (y === null ? null : of(y))); }
    return f;
  };
  return one();
}

/** A value for `?`, and its type where JSON has none for it. */
function given(x) {
  if (typeof x === "bigint") return [String(x), BigInt.asIntN(64, x) === x ? "BIGINT" : "HUGEINT"];
  if (typeof x === "number") return Number.isFinite(x) ? [x, Number.isInteger(x) && !Number.isSafeInteger(x) ? "DOUBLE" : null] : [String(x), "DOUBLE"];
  if (x instanceof Date) return [x.toISOString(), "TIMESTAMPTZ"];
  if (x instanceof Uint8Array) return [Array.from(x, (b) => "\\x" + b.toString(16).padStart(2, "0")).join(""), "BLOB"];
  if (Array.isArray(x)) {
    const v = x.map(given), kinds = new Set(x.map((y, i) => (y === null ? null : v[i][1] ?? { string: "VARCHAR", boolean: "BOOLEAN", number: Number.isInteger(y) ? "BIGINT" : "DOUBLE" }[typeof y])));
    kinds.delete(null);
    if (kinds.has("DOUBLE")) kinds.delete("BIGINT");
    // Of different kinds, or objects: JSON.
    return kinds.size === 1 && !kinds.has(undefined) ? [v.map((y) => y[0]), [...kinds][0] + "[]"] : [x, null];
  }
  return [x ?? null, null];
}
