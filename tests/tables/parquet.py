"""Parquet files of pyarrow, of DuckDB and made by hand, read and written by desk, compared with what DuckDB, pyarrow and
pandas make of them: python3 tests/tables/parquet.py build/desk [part of a name]"""
import datetime, decimal, json, os, random, shutil, struct, subprocess, sys, tempfile, uuid

try:
    import duckdb, pyarrow as pa, pyarrow.parquet as pq
except ImportError as e:
    print(f"skip: {e}")
    sys.exit(0)

DESK = os.path.abspath(sys.argv[1])
ONLY = sys.argv[2] if len(sys.argv) > 2 else ""
DIR = tempfile.mkdtemp(prefix="parquet-")
bad = 0
rnd = random.Random(7)
db = duckdb.connect(config={"threads": 2})
db.execute("set timezone = 'UTC'")


def at(name): return os.path.join(DIR, name)
def desk(*a): return subprocess.run([DESK, *a], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
def result(name, ok, why=""):
    global bad
    print("ok  " if ok else "FAIL", name, "" if ok else str(why)[:600])
    bad += not ok
def ours(path, *opts):
    r = desk("dump", path, *opts)
    if r.returncode: return "error: " + r.stderr.decode(errors="replace").strip()[:300]
    return [json.loads(l) for l in r.stdout.splitlines()]
def theirs(path, more=""):
    try: return [list(r) for r in db.execute(f"select columns(*)::varchar from read_parquet('{path}'{more})").fetchall()]
    except Exception as e: return "error: " + str(e)[:300]
def types(path, more=""): return [str(t).replace("TIMESTAMPTZ_NS", "TIMESTAMP WITH TIME ZONE") for t in db.execute(f"select * from read_parquet('{path}'{more}) limit 0").description and db.sql(f"select * from read_parquet('{path}'{more})").types]
def our_types(path, *opts):
    r = desk("sheets", path, *opts)
    return [l.strip().split(" ", 1)[1] if not l.strip().startswith('"') else l.strip().split('" ', 1)[1] for l in r.stdout.decode().splitlines()[1:]] if r.returncode == 0 else r.stderr.decode()
def differ(a, b):
    if isinstance(a, str) or isinstance(b, str): return f"{str(a)[:300]} / {str(b)[:300]}"
    if len(a) != len(b): return f"{len(a)} rows, not {len(b)}"
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y: return next(f"row {i} column {j}: {p!r:.200} / {q!r:.200}" for j, (p, q) in enumerate(zip(x, y)) if p != q) if len(x) == len(y) else f"row {i}: {x} / {y}"
def same(name, path, *opts, more="", fix=None, other=None):
    """desk reads the same as DuckDB, which may need the same table in `other`."""
    b = theirs(other or path, more)
    if fix and not isinstance(b, str): b = [fix(r) for r in b]
    d = differ(ours(path, *opts), b)
    if not d and our_types(path, *opts) != types(other or path, more): d = f"types {our_types(path, *opts)} / {types(path, more)}"
    result(name, not d, d)


# --- values of every type, some of them missing ---

def some(f, n, holes=0.2): return [None if rnd.random() < holes else f() for _ in range(n)]
WORDS = ["", "a", "Straße", "日本", "null", "x" * 200, "it's", 'say "hi"', "tab\there", "ordinary words", "🦆"]
def word(): return rnd.choice(WORDS) if rnd.random() < 0.7 else "w%d" % rnd.randrange(10**6)
def real(): return rnd.choice([0.0, -0.0, 1.5, float("inf"), float("-inf"), float("nan"), 1e300, 3.25]) if rnd.random() < 0.2 else rnd.uniform(-1000, 1000)
def day(): return datetime.date(1970, 1, 1) + datetime.timedelta(days=rnd.randrange(-30000, 60000))
def big(p, s): return lambda: decimal.Decimal(rnd.randrange(-10**p + 1, 10**p)).scaleb(-s, decimal.Context(prec=60))
def whole(lo, hi): return lambda: rnd.choice([lo, hi, 0]) if rnd.random() < 0.05 else rnd.randint(lo, hi)
def stamp(top): return lambda: rnd.randrange(-top // 10, top)

def table(n, holes=0.2):
    decimal.getcontext().prec = 60
    c = {}
    def put(name, type, f, h=None): c[name] = pa.array(some(f, n, holes if h is None else h), type)
    put("b", pa.bool_(), lambda: rnd.random() < 0.4)
    for w in (8, 16, 32, 64):
        put(f"i{w}", getattr(pa, f"int{w}")(), whole(-2**(w - 1), 2**(w - 1) - 1))
        put(f"u{w}", getattr(pa, f"uint{w}")(), whole(0, 2**w - 1))
    put("few", pa.int32(), lambda: rnd.randrange(5))
    put("up", pa.int64(), lambda c=[0]: c.__setitem__(0, c[0] + rnd.randrange(9)) or c[0])
    import numpy as np
    c["f16"] = pa.array([None if rnd.random() < holes else np.float16(rnd.uniform(-9, 9)) for _ in range(n)], pa.float16())
    put("f32", pa.float32(), lambda: rnd.choice([1.5, 0.1, float("nan"), -3e10, 16777216.0]))
    put("f64", pa.float64(), real)
    for p, s in ((1, 0), (4, 1), (9, 9), (18, 3), (19, 0), (38, 10)): put(f"d{p}", pa.decimal128(p, s), big(p, s))
    put("s", pa.string(), word)
    put("full", pa.string(), word, 0)
    put("gone", pa.string(), word, 1)
    put("bin", pa.binary(), lambda: bytes(rnd.randrange(256) for _ in range(rnd.randrange(12))))
    put("fix", pa.binary(5), lambda: bytes(rnd.randrange(256) for _ in range(5)))
    c["words"] = pa.array(some(word, n, holes), pa.string()).dictionary_encode()
    put("date", pa.date32(), day)
    put("date64", pa.date64(), day)
    put("t3", pa.time32("ms"), lambda: rnd.randrange(86400000))
    put("t6", pa.time64("us"), lambda: rnd.randrange(86400000000))
    put("t9", pa.time64("ns"), lambda: rnd.randrange(86400000000000))
    for u, k in (("s", 1), ("ms", 10**3), ("us", 10**6), ("ns", 10**9)):
        put("ts_" + u, pa.timestamp(u), stamp(4 * 10**9 * k))
        put("tz_" + u, pa.timestamp(u, "UTC"), stamp(4 * 10**9) if u == "s" else lambda k=k: rnd.randrange(4 * 10**9) * k)
    c["nothing"] = pa.nulls(n)
    ints = lambda: [None if rnd.random() < 0.2 else rnd.randrange(1000) for _ in range(rnd.choice([0, 0, 1, 2, 3, 9]))]
    put("li", pa.list_(pa.int32()), ints)
    put("ls", pa.large_list(pa.string()), lambda: [None if rnd.random() < 0.2 else word() for _ in range(rnd.randrange(4))])
    put("st", pa.struct([("a", pa.int64()), ("b", pa.string()), ("c", pa.struct([("d", pa.float64())]))]), lambda: {"a": None if rnd.random() < 0.3 else rnd.randrange(99), "b": word(), "c": None if rnd.random() < 0.3 else {"d": 1.5}})
    put("map", pa.map_(pa.string(), pa.int32()), lambda: [("k%d" % i, None if rnd.random() < 0.3 else i) for i in range(rnd.randrange(4))])
    put("deep", pa.list_(pa.struct([("x", pa.list_(pa.list_(pa.int16()))), ("y", pa.map_(pa.int32(), pa.list_(pa.string())))])),
        lambda: [None if rnd.random() < 0.2 else {"x": None if rnd.random() < 0.2 else [ints() and [1, None, 3] for _ in range(rnd.randrange(3))], "y": [(i, [word()] * i) for i in range(rnd.randrange(3))]} for _ in range(rnd.randrange(4))])
    put("sl", pa.struct([("l", pa.list_(pa.date32())), ("n", pa.int8())]), lambda: {"l": None if rnd.random() < 0.3 else [day()] * rnd.randrange(3), "n": 3})
    return pa.table(c)


def by_pyarrow():
    t = table(5000)
    flat = t.select([n for n in t.schema.names if not pa.types.is_nested(t.schema.field(n).type) and n not in ("words", "nothing")])
    def write(name, t, **k):
        if ONLY and ONLY not in name: return
        pq.write_table(t, at("x.parquet"), **k)
        same("pyarrow " + name, at("x.parquet"), fix=trim)
    # DuckDB has a type for ns with a zone, which is not there here: µs have to do.
    z = t.schema.names.index("tz_ns")
    def trim(r): return [x if i != z or x is None or "." not in x else (x[:x.index(".") + 7].rstrip("0").rstrip(".") + "+00") for i, x in enumerate(r)] if len(r) > z else r
    for c in ("none", "snappy", "gzip", "zstd", "lz4", "brotli"): write("packed with " + c, t, compression=c)
    for v in ("1.0", "2.4", "2.6"): write("version " + v, t.drop(["ts_ns", "tz_ns"]) if v != "2.6" else t, version=v)
    write("pages v2", t, data_page_version="2.0")
    write("pages v2 without packing", t, data_page_version="2.0", compression="none")
    write("small pages", t, data_page_size=200, write_batch_size=50)
    write("small pages v2", t, data_page_size=200, write_batch_size=50, data_page_version="2.0", compression="gzip")
    write("row groups", t, row_group_size=700)
    write("no dictionary", t, use_dictionary=False)
    write("small dictionary", t, dictionary_pagesize_limit=500, data_page_size=1000)
    write("page index", t, write_page_index=True, data_page_size=500, write_batch_size=100)
    write("old names in lists", t, use_compliant_nested_type=False)
    write("INT96", flat.drop(["tz_ns"]), use_deprecated_int96_timestamps=True)
    write("ms", flat.drop(["tz_ns", "tz_us", "ts_ns", "ts_us"]), coerce_timestamps="ms")
    write("decimals as integers", flat, store_decimal_as_integer=True)
    write("no arrow schema", t, store_schema=False)
    write("no rows", t.slice(0, 0))
    write("one row", t.slice(7, 1))
    write("no holes", table(3000, 0))
    many = lambda *k: {n: "DELTA_BINARY_PACKED" for n in ("few", "up", "i32", "i64", "u32", "u64", "date", "ts_us", "t6")}
    kinds = {**many(), "s": "DELTA_BYTE_ARRAY", "full": "DELTA_LENGTH_BYTE_ARRAY", "gone": "DELTA_BYTE_ARRAY", "bin": "DELTA_BYTE_ARRAY", "fix": "DELTA_BYTE_ARRAY", "d38": "DELTA_BYTE_ARRAY", "b": "RLE", "f32": "BYTE_STREAM_SPLIT", "f64": "BYTE_STREAM_SPLIT", "f16": "BYTE_STREAM_SPLIT", "i8": "BYTE_STREAM_SPLIT", "d18": "BYTE_STREAM_SPLIT", "ts_ns": "BYTE_STREAM_SPLIT", "ts_ms": "PLAIN"}
    for name, k in (("", {}), (" in small pages", {"data_page_size": 300, "write_batch_size": 40}), (" v2", {"data_page_version": "2.0"})):
        # DuckDB does not know them all.
        pq.write_table(flat, at("plain.parquet"))
        pq.write_table(flat, at("x.parquet"), use_dictionary=False, column_encoding=kinds, **k)
        same("pyarrow other encodings" + name, at("x.parquet"), fix=trim, other=at("plain.parquet"))
    pq.write_table(t.select(["up", "s", "li"]), at("x.parquet"), row_group_size=700)
    same("file_row_number", at("x.parquet"), "file_row_number=true", more=", file_row_number=true")
    write("long texts", pa.table({"s": ["x" * rnd.randrange(300000) for _ in range(300)], "b": [os.urandom(9000) for _ in range(300)]}))
    write("long lists", pa.table({"l": [list(range(i * 100)) for i in range(400)], "s": ["a%d" % i for i in range(400)]}))
    write("a dictionary with much in it", pa.table({"s": ["%0300d" % (i % 700) for i in range(30000)]}))


def by_duckdb():
    db.execute("""create or replace table t as select i::tinyint i8, i::usmallint u16, (i*77)::uinteger u32, (i*1e15)::ubigint u64, (i*1e30)::hugeint i128, i/7 f64, (i/7)::float f32, i::decimal(5,2) d5, (i/7)::decimal(18,4) d18, (i/7)::decimal(30,9) d30,
        case when i%3=0 then null else 'w'||(i%10) end s, i%2=0 b, uuid() u, date '1990-01-01' + i::int d, time '00:00:01' + interval (i) minute t, '01:02:03+02'::timetz ttz, '01:02:03.123456789'::time_ns t9,
        ('2020-01-01'::timestamp + interval (i) hour)::timestamp_s ts0, ('2020-01-01'::timestamp + interval (i) hour)::timestamp_ms ts3, '2020-01-01'::timestamp + interval (i) hour ts6, ('2020-01-01'::timestamp + interval (i) hour)::timestamp_ns ts9, '2020-01-01'::timestamptz + interval (i) hour tz,
        to_months(i::int) + to_days(i::int) + to_seconds(i) iv, ('b'||(i%3))::enum('b0','b1','b2') e, case when i%5=0 then null else range(i%4) end l, {'a': i, 'b': [i, null]} st, map {'k': i} m, ('{"a":'||i||'}')::json j, ('x'||i)::blob bl
        from range(100) r(i)""")
    for v in ("v1", "v2"):
        for c in ("uncompressed", "snappy", "gzip", "zstd", "lz4_raw", "brotli"):
            if ONLY and ONLY not in f"duckdb {v} {c}": continue
            db.execute(f"copy t to '{at('d.parquet')}' (format parquet, parquet_version {v}, compression {c}, row_group_size 2048)")
            same(f"duckdb {v} {c}", at("d.parquet"))
    db.execute(f"copy (select i, 'word '||(i%1000) s, i%7 k, [i%3, i] l from range(300000) r(i)) to '{at('d.parquet')}' (format parquet)")
    same("duckdb, many rows", at("d.parquet"))


# --- files made by hand: what others wrote long ago ---

def uv(x):
    o = b""
    while x > 127: o += bytes([x & 127 | 128]); x >>= 7
    return o + bytes([x])
def zz(x): return uv(x << 1 if x >= 0 else ((-x) << 1) - 1)
KIND = {"b": 1, "i8": 3, "i32": 5, "i64": 6, "s": 8, "l": 9, "st": 12}
def elem(t, v):
    if t == "i8": return bytes([v & 255])
    if t in ("i32", "i64"): return zz(v)
    if t == "s": v = v.encode() if isinstance(v, str) else v; return uv(len(v)) + v
    if t == "st": return v
    k, xs = v
    return (bytes([len(xs) << 4 | KIND[k]]) if len(xs) < 15 else bytes([240 | KIND[k]]) + uv(len(xs))) + b"".join(bytes([1 if x else 2]) if k == "b" else elem(k, x) for x in xs)
def st(*fields):
    """A struct from (number, type, value); fields whose value is None are left out."""
    o, last = b"", 0
    for i, t, v in fields:
        if v is None: continue
        k = KIND[t] if t != "b" else (1 if v else 2)
        o += bytes([(i - last) << 4 | k]) if 0 < i - last < 16 else bytes([k]) + zz(i)
        last = i
        if t != "b": o += elem(t, v)
    return o + b"\0"

BOOL, I32, I64, I96, F32, F64, BYTES, FIXED = range(8)
def el(name, phys=None, rep=0, kids=None, conv=None, logic=None, size=None, scale=None, prec=None):
    return st((1, "i32", phys), (2, "i32", size), (3, "i32", rep), (4, "s", name), (5, "i32", kids), (6, "i32", conv), (7, "i32", scale), (8, "i32", prec), (10, "st", logic))
def unit(u): return st((u, "st", st()))
def l_time(utc, u): return st((7, "st", st((1, "b", utc), (2, "st", unit(u)))))
def l_stamp(utc, u): return st((8, "st", st((1, "b", utc), (2, "st", unit(u)))))
def named(i): return st((i, "st", st()))
def levels(xs, top):
    if not top: return b""
    w, n, v = top.bit_length(), (len(xs) + 7) // 8, 0
    for i, x in enumerate(xs): v |= x << (i * w)
    d = uv(n << 1 | 1) + v.to_bytes(n * w, "little")
    return struct.pack("<I", len(d)) + d
def page(n, body, enc=0): return st((1, "i32", 0), (2, "i32", len(body)), (3, "i32", len(body)), (5, "st", st((1, "i32", n), (2, "i32", enc), (3, "i32", 3), (4, "i32", 3)))) + body
def text(*xs): return b"".join(struct.pack("<I", len(x)) + x for x in (y.encode() if isinstance(y, str) else y for y in xs))
def craft(path, rows, els, cols, tops=None, stats=None):
    """`cols`: for each leaf its type, path, number of values, and pages, all in one row group."""
    o, chunks = b"PAR1", []
    for phys, name, n, body in cols:
        chunks.append(st((2, "i64", len(o)), (3, "st", st((1, "i32", phys), (2, "l", ("i32", [0, 3])), (3, "l", ("s", name.split("."))), (4, "i32", 0), (5, "i64", n), (6, "i64", len(body)), (7, "i64", len(body)), (9, "i64", len(o)), (12, "st", stats)))))
        o += body
    foot = st((1, "i32", 1), (2, "l", ("st", [el("schema", kids=tops or len(cols), rep=None)] + els)), (3, "i64", rows), (4, "l", ("st", [st((1, "l", ("st", chunks)), (2, "i64", len(o)), (3, "i64", rows))])), (6, "s", "nobody"))
    open(path, "wb").write(o + foot + struct.pack("<I", len(foot)) + b"PAR1")
def i32(*x): return struct.pack(f"<{len(x)}i", *x)
def i64(*x): return struct.pack(f"<{len(x)}q", *x)

def by_hand():
    p = at("h.parquet")
    def one(name, phys, body, want=None, n=2, **k):
        if ONLY and ONLY not in name: return
        craft(p, n, [el("x", phys, **k)], [(phys, "x", n, page(n, body))])
        if want is None: same("by hand: " + name, p)
        else:
            got = (our_types(p), ours(p))
            result("by hand: " + name, got == ([want[0]], [[x] for x in want[1:]]), got)
    for c, name in [(6, "DATE"), (11, "UINT_8"), (12, "UINT_16"), (13, "UINT_32"), (15, "INT_8"), (16, "INT_16"), (17, "INT_32"), (None, "plain INT32")]: one(name, I32, i32(-1, 300), conv=c)
    one("TIME_MILLIS", I32, i32(1, 300), conv=7)
    one("DECIMAL in INT32", I32, i32(-1, 300), conv=5, scale=2, prec=9)
    for c, name in [(8, "TIME_MICROS"), (9, "TIMESTAMP_MILLIS"), (10, "TIMESTAMP_MICROS"), (14, "UINT_64"), (18, "INT_64")]: one(name, I64, i64(1 if c == 8 else -1, 3000000), conv=c)
    for w in (18, 20): one(f"DECIMAL({w}) in INT64", I64, i64(-1, 300), conv=5, scale=2, prec=w)
    for u in (1, 2, 3):
        for z in (0, 1):
            one(f"time {u} {z}", I32 if u == 1 else I64, (i32 if u == 1 else i64)(1000, 3000000), logic=l_time(z, u))
            one(f"moment {u} {z}", I64, i64(1000, 3000000), logic=l_stamp(z, u))
    one("UNKNOWN", I32, i32(1, 2), logic=named(11))
    one("only the newer DATE", I32, i32(1, 2), ["DATE", "1970-01-02", "1970-01-03"], logic=named(6))
    one("only the newer INT", I32, i32(1, 200), ["TINYINT", "1", "-56"], logic=st((10, "st", st((1, "i8", 8), (2, "b", True)))))
    one("only the newer STRING", BYTES, text("ab", "1"), ["VARCHAR", "ab", "1"], logic=named(1))
    one("BSON", BYTES, text("ab", "1"), ["BLOB", "ab", "1"], conv=20)
    one("INT96", I96, struct.pack("<qi", 1500, 2440589) + struct.pack("<qi", 86399999999999, 2440587))
    one("FLOAT16", FIXED, b"\x00\x3e\x01\x00", size=2, logic=named(15))
    one("INTERVAL", FIXED, struct.pack("<iii", 1, 2, 3) + struct.pack("<iii", 0, -1, 3), size=12, conv=21)
    one("UUID", FIXED, bytes(range(100, 132)), size=16, logic=named(14))
    one("FIXED", FIXED, b"abcd", size=2)
    one("FIXED as text", FIXED, b"abcd", size=2, conv=0)
    one("DECIMAL in FIXED", FIXED, b"\xff\xfe\x01\x00", size=2, conv=5, scale=1, prec=4)
    one("DECIMAL with 40 digits", FIXED, b"\xff" * 17 + b"\0" * 16 + b"\1", size=17, conv=5, scale=1, prec=40)
    one("DECIMAL in bytes", BYTES, text(b"\xff", b"\x01\x00"), conv=5, scale=1, prec=4)
    for c, name in [(0, "UTF8"), (4, "ENUM"), (None, "plain bytes")]: one(name, BYTES, text("ab", "1"), conv=c)
    one("booleans", BOOL, b"\x02")
    craft(p, 2, [el("x", BYTES)], [(BYTES, "x", 2, page(2, text("ab", "ü")))])
    same("binary_as_string", p, "binary_as_string=true", more=", binary_as_string=true")
    for name, body, why in (("no UTF-8", text(b"\xff", "1"), "UTF-8"), ("no time of day", None, "time of day")):
        craft(p, 2, [el("x", BYTES, conv=0) if body else el("x", I64, conv=8)], [(BYTES if body else I64, "x", 2, page(2, body or i64(-1, 1)))])
        r = ours(p)
        result("by hand: " + name, isinstance(r, str) and why in r, r)

    r, a = [0, 1, 0], dict(rep=1, kids=1, conv=3)
    def nest(name, els, cols, want=None, tops=1):
        if ONLY and ONLY not in name: return
        craft(p, 2, els, [(q, path, len(d), page(len(d), levels(r, mr) + levels(d, md) + body)) for q, path, r, mr, d, md, body in cols], tops=tops)
        if want is None: same("by hand: " + name, p)
        else: result("by hand: " + name, (our_types(p), ours(p)) == want, (our_types(p), ours(p)))
    nest("a list of three levels", [el("l", **a), el("list", rep=2, kids=1), el("element", I32, 1)], [(I32, "l.list.element", r, 1, [3, 3, 3], 3, i32(1, 2, 3))])
    nest("a list of two levels", [el("l", **a), el("array", I32, 2)], [(I32, "l.array", r, 1, [2, 2, 2], 2, i32(1, 2, 3))])
    nest("a list of groups with one field", [el("l", **a), el("array", rep=2, kids=1), el("x", I32, 0)], [(I32, "l.array.x", r, 1, [2, 2, 2], 2, i32(1, 2, 3))])
    nest("a list of groups with two fields", [el("l", **a), el("bag", rep=2, kids=2), el("x", I32, 0), el("y", I32, 0)], [(I32, "l.bag.x", r, 1, [2, 2, 2], 2, i32(1, 2, 3)), (I32, "l.bag.y", r, 1, [2, 2, 2], 2, i32(4, 5, 6))])
    nest("a list as Hive has it", [el("l", **a), el("bag", rep=2, kids=1), el("array_element", I32, 1)], [(I32, "l.bag.array_element", r, 1, [3, 2, 3], 3, i32(1, 3))])
    nest("a repeated column", [el("l", I32, 2)], [(I32, "l", r, 1, [1, 1, 1], 1, i32(1, 2, 3))])
    nest("a repeated column with nothing", [el("l", I32, 2)], [(I32, "l", [0, 0], 1, [0, 1], 1, i32(1))])
    nest("a repeated group with one field", [el("l", rep=2, kids=1), el("x", I32, 0)], [(I32, "l.x", r, 1, [1, 1, 1], 1, i32(1, 2, 3))])
    nest("a repeated group with two fields", [el("l", rep=2, kids=2), el("x", I32, 0), el("y", I32, 1)], [(I32, "l.x", r, 1, [1, 1, 1], 1, i32(1, 2, 3)), (I32, "l.y", r, 1, [1, 2, 2], 2, i32(5, 6))])
    kv = [(I32, "m.map.key", r, 1, [2, 2, 2], 2, i32(1, 2, 3)), (I32, "m.map.value", r, 1, [2, 3, 3], 3, i32(5, 6))]
    want = (["MAP(INTEGER, INTEGER)"], [["{1=NULL, 2=5}"], ["{3=6}"]])
    nest("a map", [el("m", rep=1, kids=1, conv=1), el("map", rep=2, kids=2, conv=2), el("key", I32, 0), el("value", I32, 1)], kv)
    nest("a map with the wrong name", [el("m", rep=1, kids=1, conv=2), el("map", rep=2, kids=2), el("key", I32, 0), el("value", I32, 1)], kv, want)
    nest("a map with only the newer type", [el("m", rep=1, kids=1, logic=named(2)), el("map", rep=2, kids=2), el("key", I32, 0), el("value", I32, 1)], kv, want)
    nest("a list with only the newer type", [el("l", rep=1, kids=1, logic=named(3)), el("list", rep=2, kids=1), el("element", I32, 1)], [(I32, "l.list.element", r, 1, [3, 3, 3], 3, i32(1, 2, 3))], (["INTEGER[]"], [["[1, 2]"], ["[3]"]]))
    nest("a struct with one field", [el("s", rep=1, kids=1), el("x", I32, 1)], [(I32, "s.x", [], 0, [0, 1], 2, b"")])
    nest("a list of structs with one field", [el("l", **a), el("list", rep=2, kids=1), el("element", rep=1, kids=1), el("x", I32, 1)], [(I32, "l.list.element.x", r, 1, [4, 2, 3], 4, i32(1))])


# --- what desk writes ---

def everything():
    """All types DuckDB has, as a file of DuckDB."""
    db.execute("""create or replace table e as select i%3 = 0 as b, (i%100)::tinyint i8, (i*6)::smallint i16, i*1000 i32, i::bigint*1e12::bigint i64, (i%200)::utinyint u8, i::usmallint u16, i::uinteger*1000 u32,
        18446744073709551615::ubigint - i::ubigint u64, i::float/7 f, i::double/7 d, (i/10)::decimal(4,1) d4, (i/7)::decimal(9,3) d9, (-i/7)::decimal(18,5) d18, (i/7)::decimal(38,10) d38, 'text ' || i%7 s, 'other ' || i s2,
        ('{"a": ' || i || '}')::json j, ('b' || i)::blob bl, i::bigint::bit bits, md5(i::varchar)::uuid u, date '2000-01-01' + i::int da, time '01:02:03' + to_seconds(i%3600) t, ('01:02:03.5+0' || i%10)::timetz tz,
        ('01:02:03.' || i)::time_ns tn, timestamp_s '2020-01-01 00:00:00' + to_hours(i) tss, (timestamp '2020-01-01' + to_hours(i))::timestamp_ms tsm, timestamp '2020-01-01' + to_hours(i) ts, (timestamp '2020-01-01' + to_hours(i))::timestamp_ns tsn,
        timestamptz '2020-01-01 00:00:00+00' + to_hours(i) tstz, to_days((i%99)::int) + to_seconds(i) iv, (['x','y','z'])[1 + i%3]::enum('x','y','z') en, range(i%5) l, [i, i+1, null]::int[3] ar, {a: i, b: {c: 'q' || i%3}} st, map([i, i+1], ['v', null]) m,
        case when i%2=0 then i::int::union(num integer, str varchar) else ('u' || i)::union(num integer, str varchar) end un, [[{a: [i], b: null::int}], [], null] deep, null as nothing, i::hugeint h, i::uhugeint uh
        from range(3000) r(i)""")
    db.execute("update e set " + ", ".join(f"{c[0]} = case when random() < 0.8 then {c[0]} end" for c in db.sql("describe e").fetchall() if c[0] not in ("i32", "s2", "un", "nothing", "d")))
    db.execute(f"copy e to '{at('all.parquet')}' (format parquet)")
    return at("all.parquet")

def arrow(path): return pq.read_table(path)
def by_desk():
    if ONLY and ONLY not in "written": return
    import pandas
    t = table(2500).drop(["tz_ns"])     # which would become one of µs
    pq.write_table(t, at("many.parquet"))
    pq.write_table(table(2500, 0).drop(["tz_ns"]), at("whole.parquet"))
    pq.write_table(t.slice(0, 0), at("empty.parquet"))
    db.execute(f"copy (select *, x::varchar || 'th' y, x * 0.5 z from range(300000) r(x)) to '{at('long.parquet')}' (format parquet)")
    ways = [[], ["compression=zstd"], ["compression=gzip", "row_group_size=2048"], ["compression=lz4_raw", "parquet_version=v2"], ["compression=uncompressed", "dictionary_size_limit=0"], ["compression=zstd", "compression_level=9", "parquet_version=v2"],
            ["compression=brotli"], ["parquet_version=v2", "dictionary_size_limit=0", "row_group_size=2048"], ["row_group_size_bytes=100kB"]]
    for source in (everything(), at("many.parquet"), at("whole.parquet"), at("empty.parquet"), at("long.parquet")):
        db.execute(f"copy (from read_parquet('{source}')) to '{at('theirs.parquet')}' (format parquet)")
        want, want_types = theirs(at("theirs.parquet")), types(at("theirs.parquet"))
        want_arrow = arrow(at("theirs.parquet"))
        for way in ways:
            name = " ".join([f"written {os.path.basename(source)[:-8]}", *way])
            if not source.endswith("many.parquet") and way and "parquet_version" not in way[-1]: continue
            p = at("ours.parquet")
            if os.path.exists(p): os.remove(p)
            r = desk("convert", source, p, *["to." + w for w in way])
            if r.returncode: result(name, False, r.stderr.decode()); continue
            d = differ(theirs(p), want) or differ([[x] for x in types(p)], [[x] for x in want_types])
            result(name + ": DuckDB", not d, d)
            d = differ(ours(p), want)
            result(name + ": desk", not d, d)
            try:
                a = arrow(p)
                d = differ([[str(f.type)] for f in a.schema], [[str(f.type)] for f in want_arrow.schema]) or differ([[repr(x)] for x in a.to_pylist()], [[repr(x)] for x in want_arrow.to_pylist()])
            except Exception as e: d = repr(e)
            result(name + ": pyarrow", not d, d)
            if not way:
                fit = [c for c in want_arrow.column_names if c not in ("iv", "t9", "tn")]       # pandas has nothing for these
                try: d = pandas.read_parquet(p, columns=fit).map(repr).compare(pandas.read_parquet(at("theirs.parquet"), columns=fit).map(repr)).to_string()[:300]; d = "" if d.startswith("Empty") else d
                except Exception as e: d = repr(e)
                result(name + ": pandas", not d, d)


def about():
    """What the functions about a file give, for files of all three."""
    if ONLY and ONLY not in "about": return
    everything()
    pq.write_table(table(900), at("arrow.parquet"), row_group_size=300, write_page_index=True, store_decimal_as_integer=True)
    db.execute(f"copy (select range x, 'w' || range%9 s, 'n' || range n from range(9000)) to '{at('kv.parquet')}' (format parquet, row_group_size 4096, kv_metadata {{a: 'b', c: 'd'}})")
    desk("convert", at("all.parquet"), at("ours.parquet"), "to.kv_metadata=(k=v)", "to.parquet_version=v2")
    for f in ("all", "arrow", "kv", "ours"):
        for w in ("parquet_metadata", "parquet_schema", "parquet_file_metadata", "parquet_kv_metadata"):
            b = [[None, *r[1:]] for r in db.execute(f"select columns(*)::varchar from {w}('{at(f + '.parquet')}')").fetchall()]
            a = ours(at(f + ".parquet"), "about=" + w)
            if w == "parquet_schema":       # DuckDB writes the width as the letter with that number
                for r in [*a, *b]:
                    if r[10] and r[10].startswith("IntType"): r[10] = r[10].split(",")[1]
                    if r[11] == "TIMESTAMPTZ_NS": r[11] = "TIMESTAMP WITH TIME ZONE"
            result(f"about {f}: {w}", not differ(a, b), differ(a, b))


def limits():
    """What others leave out because of the statistics and filters that desk writes must not be wanted."""
    if ONLY and ONLY not in "limits": return
    db.execute(f"""copy (select i, (i*7919%100000)::int k, 'k' || (i*31%5000) s, repeat('é', i%40) || i long, i/3.0::double d, case when i%50 <> 0 then i%700 end few, (i*3)::ubigint - 0::ubigint u, md5(i::varchar)::uuid id, (i/7)::decimal(30,4) dec,
        case when i%9=0 then 'nan'::float else i::float end f, date '2020-01-01' + (i//100)::int as dy, encode('b' || i) bl, i%2=0 b from range(20000) r(i)) to '{at('source.parquet')}' (format parquet)""")
    for way in ([], ["to.parquet_version=v2"], ["to.dictionary_size_limit=0"]):
        p = at("ours.parquet")
        if os.path.exists(p): os.remove(p)
        r = desk("convert", at("source.parquet"), p, "to.row_group_size=4096", *way)
        if r.returncode: result("limits", False, r.stderr); continue
        why = ""
        for ask in ("i = 77", "i between 5000 and 5010", "k > 99990", "k < 10", "s = 'k17'", "s = 'k5001'", "s >= 'k4999'", "long > 'é' and long < 'éé5'", "long = repeat('é', 39) || 39", "d > 6660", "d = 11", "few is null and i < 300", "few = 3", "few = 701", "u > 59900",
                    "u = 3", "u = 4", "id = md5('19000')::uuid", "id > 'ffe00000-0000-0000-0000-000000000000'", "dec = 1", "dec > 2857", "f > 19990", "f = 5", "dy = '2020-05-05'", "bl = encode('b7')", "not b and i > 19980", "k = 42 and s > 'k2'"):
            a, b = (db.execute(f"select * from '{x}' where {ask} order by i").fetchall() for x in (p, at("source.parquet")))
            if repr(a) != repr(b): why += f"{ask}: {len(a)} rows, not {len(b)}; "
        for col, there, gone in (("s", "'k17'", "'x'"), ("i", "77", "-5"), ("few", "3", "1234567"), ("dy", "date '2020-05-05'", "date '1999-05-05'"), ("u", "3::ubigint", "4::ubigint")):
            q = lambda v: [r[-1] for r in db.execute(f"from parquet_bloom_probe('{p}', '{col}', {v})").fetchall()]
            if all(q(there)): why += f"the filter for {col} says that {there} is not there; "
            if any(x == c for x, c in [(False, r[0]) for r in db.execute(f"select bloom_filter_offset is null from parquet_metadata('{p}') where path_in_schema = '{col}'").fetchall()]) and not any(q(gone)): why += f"the filter for {col} does not know that {gone} is not there; "
        import pyarrow.compute as pc
        for f in (pc.field("i") == 77, pc.field("s") == "k17", pc.field("d") > 6660, pc.field("few") == 3, pc.field("dy") == datetime.date(2020, 5, 5)):
            a, b = (repr(pq.read_table(x, filters=f).to_pylist()) for x in (p, at("source.parquet")))
            if a != b: why += f"pyarrow {f}; "
        result("limits " + " ".join(way), not why, why)


def broken():
    """Files of pyarrow with a few wrong bytes: an error or wrong values, and nothing worse."""
    if ONLY and ONLY not in "broken": return
    t = table(30)
    kinds = {f.name: "DELTA_BYTE_ARRAY" if pa.types.is_string(f.type) else "DELTA_BINARY_PACKED" if f.type in (pa.int32(), pa.int64()) else "BYTE_STREAM_SPLIT" for f in t.schema if pa.types.is_string(f.type) or f.type in (pa.int32(), pa.int64(), pa.float64())}
    pq.write_table(t, at("a.parquet"), data_page_version="2.0", compression="none")
    pq.write_table(t, at("b.parquet"), use_deprecated_int96_timestamps=True, data_page_size=50, write_batch_size=5, write_page_index=True)
    pq.write_table(t.select(list(kinds)), at("c.parquet"), use_dictionary=False, column_encoding=kinds, compression="none", data_page_version="2.0")
    good = [open(at(f + ".parquet"), "rb").read() for f in "abc"]
    why, refused = "", 0
    for i in range(900):
        d = bytearray(good[i % 3])
        foot = int.from_bytes(d[-8:-4], "little") + 8
        for _ in range(rnd.randint(1, 3)):
            k = rnd.randrange(len(d)) if rnd.random() < 0.6 else len(d) - 1 - rnd.randrange(foot)
            d[k] = rnd.randrange(256) if rnd.random() < 0.5 else d[k] ^ (1 << rnd.randrange(8))
        if rnd.random() < 0.1: a = rnd.randrange(len(d)); del d[a:rnd.randrange(a, len(d))]
        open(at("broken.parquet"), "wb").write(d)
        r = desk("dump", at("broken.parquet"))
        refused += r.returncode == 1
        if r.returncode not in (0, 1) or b"trap" in r.stderr: why += r.stderr.decode(errors="replace")[:200]
    result("broken files", not why and refused > 300, why or f"only {refused} refused")


for f in (by_pyarrow, by_duckdb, by_hand, by_desk, about, limits, broken):
    f()
shutil.rmtree(DIR)
sys.exit(1 if bad else 0)
