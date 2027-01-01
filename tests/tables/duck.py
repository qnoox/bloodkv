"""Database files of DuckDB, read and written by desk and compared with what DuckDB makes of them:
python3 tests/tables/duck.py build/desk [part of a name]"""
import json, os, random, shutil, struct, subprocess, sys, tempfile

try:
    import duckdb
except ImportError as e:
    print(f"skip: {e}")
    sys.exit(0)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import duck_old

DESK = os.path.abspath(sys.argv[1])
ONLY = sys.argv[2] if len(sys.argv) > 2 else ""
DIR = tempfile.mkdtemp(prefix="duck-")
bad = 0
random.seed(7)

TABLES = {
    "nums": """select i::int id, (i%3)::bool b, ((hash(i)%200)::int-100)::tinyint t1, (hash(i)%9000)::smallint t2, (i*7)::int t3, i*1000000007 t4,
  (hash(i)%250)::utinyint u1, (hash(i)%60000)::usmallint u2, (hash(i)%4000000000)::uinteger u3, hash(i) u4, hash(i)::hugeint*(i-3000)*1000003 h1,
  hash(i)::uhugeint*hash(i+1)::uhugeint u5, i::hugeint*5 h2, (i%1000)/4.0::float f1, sqrt(i)*1.7::double f2, (i%500)/100.0::double f3,
  (i%99)::decimal(4,1) d1, (i/7.0)::decimal(9,2) d2, (i*31/7.0)::decimal(18,4) d3, (hash(i)/3.0)::decimal(38,5) d4, 42 same, case when i%5=0 then null else i//100 end runs,
  null::int empty, case when i<{n}/2 then null else 5 end half, case when hash(i)%100<3 then null else i end few from range({n}) r(i)""",
    "reals": """select i id, (hash(i)%100000/100.0)::float a, (hash(i)/3e7)::float b, sqrt(i)::float c, hash(i)/7e3 d, case when i%100=7 then sqrt(i) else (i%1000)/10.0 end e,
  case i%5 when 0 then 'nan'::double when 1 then 'inf' when 2 then '-inf' when 3 then -0.0 else 1e300*i end g, 1e-10*i j, i*1e17 k, case when i%3=0 then null else (hash(i)%100000/100.0) end l
  from range({n}) r(i)""",
    "bools": "select i id, i%2=0 a, hash(i)%2=0 b, case when hash(i)%50=0 then null else hash(i)%100=0 end c, i<100 d from range({n}) r(i)",
    "texts": """select i id, 'row '||i a, 'group '||(i%40) b, case when i%7=0 then null else md5(i::varchar) end c, case when i%11=0 then repeat('long '||i||' ', 1+(i%50)::int) else '' end d,
  ('\\x00ab'||chr((65+i%26)::int))::blob e, (i%1000)::int::bit f, case i%4 when 0 then 'müde' when 1 then '' when 2 then null else 'http://www.example.com/path/'||(i%300)||'/index.html' end g,
  ('{{"a":'||i||'}}')::json j, i::bignum*1000000007*1000000007*(case when i%2=0 then 1 else -1 end) big, null::varchar nn, 'one' one,
  case when i in (7, 1500) then repeat('0123456789äö', 60000) else 'x' end huge, repeat('ab',(hash(i)%2000)::int) reps,
  case when i%50=3 then repeat('z', 5000+i) when i%50=4 then null else 'y' end gaps from range({n}) r(i)""",
    "times": """select i id, date '2020-01-01'+(i%5000)::int d, time '00:00:01'+interval (i%86000) second t, timestamp '1990-01-01'+interval (i*977) second ts,
  (timestamp '1990-01-01'+interval (i*977) second)::timestamp_s tss, (timestamp '1990-01-01'+interval (i*977) second)::timestamp_ms tsm, make_timestamp_ns(1577836800000000000+i*1234567) tsn,
  (timestamp '1990-01-01'+interval (i*977) second)::timestamptz tz, interval (i%20) month + interval (i%7) day + interval (i) second iv, (time '01:02:03'+interval (i%5000) second)::timetz ttz,
  md5(i::varchar)::uuid u, make_timestamp_ns(1577836800000000000+i*1234567)::time_ns tn, case when i%97=0 then null else date '1800-01-01'+i::int end d2,
  case i%200 when 0 then 'infinity'::timestamp when 1 then '-infinity'::timestamp else null end inf from range({n}) r(i)""",
    "enums": "select i id, ('v'||(i%100))::enum_a a, ('w'||(i%700))::enum_b b, case when i%9=0 then null else ('v'||(i%7)) end::enum_a c from range({n}) r(i)",
    "nested": """select i id, {{'x':i,'y':'t'||(i%50),'z':{{'q':i%3=0}}}} s, case when i%5=0 then null else range(i%9) end l, [['a'||i,null],[],null] ll, [i,i+1,null]::int[3] ar,
  map([i%7, 100],['k'||i,null]) m, case when i%3=0 then union_value(num:=i) else null end::union(num bigint, str varchar) un, case when i%10=3 then null else {{'l':[{{'z':i::varchar}}]}} end deep,
  case when i%4=0 then null else [1.5,i]::double[2] end ar2, [md5((i//3)::varchar), 'abc'] texts, case when i=1000 then range(300000) else [i] end big from range({n}) r(i)""",
    "shapes": """select i id, (case i%8 when 0 then 'POINT('||i||' '||(i/4.0)||')' when 1 then 'LINESTRING(0 0, 1.5 2, '||i||' 3)' when 2 then 'POLYGON((0 0, 1 0, 1 1, 0 0),(0.1 0.1, 0.2 0.1, 0.2 0.2, 0.1 0.1))'
  when 3 then 'MULTIPOINT(1 2, 3 4)' when 4 then 'MULTILINESTRING((1 2, 3 4),(5 6, 7 8))' when 5 then 'MULTIPOLYGON(((0 0, 1 0, 1 1, 0 0)),((5 5, 6 5, 6 6, 5 5)))'
  when 6 then 'GEOMETRYCOLLECTION(POINT(1 2), LINESTRING(1 2, 3 4))' else null end)::geometry g, ('POINT Z('||i||' 1e20 -0.5)')::geometry z, 'POINT EMPTY'::geometry e, 'LINESTRING EMPTY'::geometry le,
  ('POINT('||(i*0.3)||' '||i||')')::geometry p, case when i%3=0 then null else ('LINESTRING(0 0, '||i||' 3)')::geometry end l from range({n}) r(i)""",
    "masks": """select case when hash(i)%2=0 then i end a, case when hash(i)%300=0 then i end b, case when hash(i)%300<>0 then i end c, case when (i//50)%2=0 then i end d, case when (i//500)%2=0 then i end e,
  case when i%2048=5 then 1 end f, case when i%2048<>5 then 1 end g, case when hash(i//9)%2=0 then true end h, case when (i//40)%2=0 then true else false end k from range({n}) r(i)""",
    "leer": "select 1 a, ['x'] b, 'y' c limit 0",
}
ENUMS = ["create type enum_a as enum (" + ",".join(f"'v{i}'" for i in range(100)) + ")", "create type enum_b as enum (" + ",".join(f"'w{i}'" for i in range(700)) + ")"]
# What makes a table hard to read apart from its values.
MORE = [
    "delete from nums where id%3=0 and id<12000", "delete from nums where id between 20000 and 24999", "delete from texts where id in (0,7,2047)", "delete from times",
    "create schema s2", "create table s2.other as select 1 x", "create table s2.leer(a int, b varchar[])", "delete from enums where id between 2048 and 4095",
    "create table gen(a int, b int generated always as (a*2) virtual, c varchar default 'x''y', d int default (3+4), check(a>0), primary key(a))", "insert into gen(a) values (1),(2)",
    "create index ix on gen(d)", "create sequence sq", "create macro mm(x) as x+1", "comment on table gen is 'hello'", "comment on column gen.a is 'col'", "update nums set t3=5 where id%1000=1",
    "create view s2.\"my view\"(p, q) as select a, d as \"as\" from gen where c <> ' as '"]


def at(name): return os.path.join(DIR, name)
def desk(*a): return subprocess.run([DESK, *a], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
def result(name, ok, why=""):
    global bad
    print("ok  " if ok else "FAIL", name, "" if ok else str(why)[:600], flush=True)
    bad += not ok
def link():
    c = duckdb.connect()
    c.execute("set threads=2; set timezone='UTC'")
    return c


def make(name, version, pack, rows, which, more=(), size=262144):
    """A file of DuckDB, and the ways in which it packed its columns."""
    c = link()
    c.execute(f"attach '{at(name)}' as d (storage_version '{version}', block_size {size}); use d")
    if pack: c.execute(f"set force_compression='{pack}'")
    for s in ENUMS: c.execute(s)
    for t in which: c.execute(f"create table {t} as " + TABLES[t].format(n=rows))
    for s in more: c.execute(s)
    c.execute("checkpoint d")
    used = set()
    for t in which: used |= {x[0] for x in c.execute(f"select distinct compression from pragma_storage_info('{t}')").fetchall()}
    c.close()
    return used


def same(a, b):
    if a == b: return True
    # DuckDB shows a FLOAT with fewer digits than there are, and other ones each time.
    try: return struct.pack("<f", float(a)) == struct.pack("<f", float(b)) and "." in b
    except (TypeError, ValueError, OverflowError): return False


def tables(c, db): return c.execute(f"select schema_name, table_name from duckdb_tables() where database_name='{db}' order by 1, 2").fetchall()
def columns(c, db, t):
    return [x[0] for x in c.execute(f"select column_name from duckdb_columns() where database_name='{db}' and schema_name='{t[0]}' and table_name='{t[1]}' order by column_index").fetchall() if (t[1], x[0]) != ("gen", "b")]


def read(name):
    """What desk reads, against what DuckDB shows. Gives the first thing that differs."""
    c = link()
    c.execute(f"attach '{at(name)}' as d (read_only)")
    for t in tables(c, "d"):
        cols = columns(c, "d", t)
        want = c.execute("select " + ",".join(f'"{x}"::varchar' for x in cols) + f' from d."{t[0]}"."{t[1]}"').fetchall()
        r = desk("dump", at(name), "sheet=" + t[1])
        if r.returncode: return f"{t}: {r.stderr.decode(errors='replace').strip()}"
        got = r.stdout.decode().splitlines()
        if len(got) != len(want): return f"{t}: {len(got)} rows, not {len(want)}"
        for i, (a, b) in enumerate(zip(got, want)):
            a = json.loads(a)
            if len(a) != len(b): return f"{t}: {len(a)} columns, not {len(b)}"
            for j in range(len(b)):
                if not same(a[j], b[j]): return f"{t} row {i} {cols[j]}: {str(a[j])[:80]} / {str(b[j])[:80]}"
    return ""


def sums(c, db, t, cols):
    """Of a UHUGEINT the text is slow to make."""
    each = ",".join(f'bit_xor(hash(rn, "{x}"{"" if x == "u5" else "::varchar"}))' for x in cols)
    return c.execute(f'select count(*), {each} from (select row_number() over () rn, * from {db}."{t[0]}"."{t[1]}")').fetchone()


def write(name):
    """What desk writes, against what it was made of. Then DuckDB goes on working with it."""
    out = at("out-" + name)
    r = desk("convert", at(name), out)
    if r.returncode: return "convert: " + r.stderr.decode(errors="replace").strip()
    c = link()
    c.execute(f"attach '{at(name)}' as a (read_only); attach '{out}' as b")
    had, has = tables(c, "a"), tables(c, "b")
    if had != has: return f"tables {has}, not {had}"
    for t in has:
        cols, it = columns(c, "b", t), f'b."{t[0]}"."{t[1]}"'
        if cols != columns(c, "a", t): return f"{t}: columns {cols}"
        a, b = sums(c, "a", t, cols), sums(c, "b", t, cols)
        if a != b: return f"{t}: {b[0]} rows and {a[0]}, not the same in {[x for x, y, z in zip(cols, a[1:], b[1:]) if y != z]}"
        # A GEOMETRY is a text here.
        x = [(y[0], y[1].replace("GEOMETRY", "VARCHAR")) for y in c.execute(f'describe a."{t[0]}"."{t[1]}"').fetchall() if y[0] in cols]
        y = [y[:2] for y in c.execute(f"describe {it}").fetchall()]
        if x != y: return f"{t}: {[z for z in zip(x, y) if z[0] != z[1]][:2]}"
        for x in cols:
            if x in ("id", "a", "t3", "u3", "h1", "d3", "ts", "c") and c.execute(f'select min("{x}")::varchar, max("{x}")::varchar from a."{t[0]}"."{t[1]}"').fetchone() != c.execute(f'select min("{x}")::varchar, max("{x}")::varchar from {it}').fetchone():
                return f"{t}: other bounds of {x}"
        c.execute(f'use b; insert into {it} select * from {it} limit 3000; update {it} set "{cols[0]}"=null where rowid%7=0; delete from {it} where rowid%5=1')
        one = sums(c, "b", t, cols)
        c.execute("checkpoint b")
        two = sums(c, "b", t, cols)
        c.execute(f"use memory; detach b; attach '{out}' as b")
        if one != two or one != sums(c, "b", t, cols): return f"{t}: other rows after some work"
    return ""


def tried(name, f, *a):
    try: why = f(*a)
    except Exception as e: why = f"{type(e).__name__}: {str(e).splitlines()[0]}"
    result(name, not why, why)


ALL = ["nums", "reals", "bools", "texts", "times", "enums", "nested", "masks", "leer"]
seen = set()
cases = [(v, None, 2500, ALL + ["shapes"], (), 262144) for v in ("v1.0.0", "v1.2.0", "v1.3.0", "v1.4.0", "v1.5.0", "v2.0.0")]
cases += [("v1.0.0", p, 2500, w, (), 262144) for p, w in (("uncompressed", ALL), ("rle", ["nums", "enums"]), ("bitpacking", ["nums"]), ("dictionary", ["texts", "nested"]), ("fsst", ["texts", "shapes"]), ("alp", ["reals"]), ("alprd", ["reals"]))]
cases += [("v1.3.0", "zstd", 2500, ["texts", "nested"], (), 262144), ("v2.0.0", "zstd", 2500, ["texts"], (), 262144), ("v2.0.0", "roaring", 9000, ["masks", "bools"], (), 262144), ("v2.0.0", "dict_fsst", 9000, ["texts", "enums"], (), 262144)]
cases += [("v1.0.0", None, 2500, ALL, (), 16384), ("v2.0.0", None, 2500, ALL + ["shapes"], (), 16384)]
cases += [(v, None, 26000, ["nums", "enums", "texts", "times"], MORE, 262144) for v in ("v1.0.0", "v2.0.0")]
cases += [("v2.0.0", None, 130000, ["bools", "masks"], (), 262144)]
for version, pack, rows, which, more, size in cases:
    name = "-".join(str(x) for x in (version, pack or "auto", rows, size // 1024))
    if ONLY not in name: continue
    try: seen |= make(name + ".duckdb", version, pack, rows, which, more, size)
    except duckdb.Error as e: print("skip", name, str(e).splitlines()[0]); continue
    tried("read " + name, read, name + ".duckdb")
    # What is written does not depend on who wrote the file that is read.
    if version in ("v1.0.0", "v2.0.0"): tried("write " + name, write, name + ".duckdb")
    for x in (name, "out-" + name): os.path.exists(at(x + ".duckdb")) and os.remove(at(x + ".duckdb"))

if not ONLY:
    want = {"Uncompressed", "Constant", "RLE", "BitPacking", "Dictionary", "FSST", "DICT_FSST", "ALP", "ALPRD", "Roaring", "ZSTD", "Empty Validity"}
    result("all ways to pack were there", want <= seen, want - seen)

for codec, word in ((8, "chimp"), (9, "patas")):
    for kind, bits in (("double", 64), ("float", 32)):
        name = f"{word}-{kind}.duckdb"
        if ONLY not in name: continue
        v = [random.choice([1.5, 2.25, -7.0, i * 1.0]) for i in range(5000)]
        c = link()
        c.execute(f"set threads=1; attach '{at(name)}' as d (storage_version 'v1.0.0'); set force_compression='uncompressed'; create table d.t(x {kind})")
        c.execute(f"insert into d.t select unnest(?::{kind}[])", [v])
        c.execute("checkpoint d")
        c.close()
        form = ("<d", "<Q") if bits == 64 else ("<f", "<I")
        duck_old.put(at(name), codec, [struct.unpack(form[1], struct.pack(form[0], x))[0] for x in v], bits)
        tried("read " + name, read, name)

if ONLY in "views":
    c = link()
    c.execute(f"attach '{at('v.duckdb')}' as d (storage_version 'v1.0.0'); use d; create table t as select i, 'a'||i s from range(9) r(i); create view v(p, q) as select i, s as \"as\" from t where s <> ' as '; create view w as select p+1 z from v")
    c.close()
    r = desk("convert", at("v.duckdb"), at("w.duckdb"))
    try:
        c = link()
        c.execute(f"attach '{at('w.duckdb')}' as d; use d; insert into t values (100, 'b'); checkpoint d")
        got = c.execute("select sum(z), (select max(q) from v) from w").fetchone()
        c.close()
        result("views", got == (36 + 100 + 10, "b") and b"" == r.stderr, got)
    except duckdb.Error as e: result("views", False, str(e).splitlines()[0] + r.stderr.decode())

if ONLY in "refused":
    c = link()
    c.execute(f"attach '{at('e.duckdb')}' as d (storage_version 'v2.0.0'); create table d.t as select 1 a, 2::variant b; attach '{at('s.duckdb')}' as s (storage_version 'v2.0.0', encryption_key 'x'); create table s.t as select 1 a")
    c.close()
    r = desk("dump", at("e.duckdb"))
    result("a VARIANT is refused", r.returncode and b"has type VARIANT" in r.stderr, r.stderr)
    r = desk("dump", at("s.duckdb"))
    result("a file with a key is refused", r.returncode and b"encrypted" in r.stderr, r.stderr)

if ONLY in "log":
    # What DuckDB has not yet moved from its log into the database. It is copied while DuckDB has it open, as after a crash.
    c = link()
    c.execute(f"set checkpoint_threshold='1GB'; attach '{at('l.duckdb')}' as d; create table d.t as select 1 a; checkpoint d; insert into d.t values (2)")
    for x in ("", ".wal"): shutil.copy(at("l.duckdb" + x), at("m.duckdb" + x))
    c.close()
    r = desk("dump", at("m.duckdb"))
    result("changes in the log are not missed", r.returncode and b"m.duckdb.wal" in r.stderr, r.stderr)
    r = desk("convert", at("l.duckdb"), at("m.duckdb"))
    result("a database with changes in its log is not replaced", r.returncode and b"m.duckdb.wal" in r.stderr, r.stderr)
    c = link(); c.execute(f"attach '{at('m.duckdb')}' as d; checkpoint d"); c.close()
    r = desk("convert", at("m.duckdb"), at("l.duckdb"))
    result("after a checkpoint it is", r.returncode == 0, r.stderr)

shutil.rmtree(DIR)
sys.exit(1 if bad else 0)
