"""Database files of DuckDB that are changed where they are, by desk and by DuckDB in turn, and what is left when the program ends in between:
python3 tests/tables/duckedit.py build/desk [part of a name] [seed=N] [times=N]"""
import json, os, random, re, resource, shutil, signal, sqlite3, stat, subprocess, sys, tempfile, time

try:
    import duckdb
except ImportError as e:
    print(f"skip: {e}")
    sys.exit(0)

DESK = os.path.abspath(sys.argv[1])
REST = sys.argv[2:]
SET = dict(a.split("=", 1) for a in REST if "=" in a)
ONLY = "".join(a for a in REST if "=" not in a)
SEED = int(SET.get("seed", 1))
TIMES = int(SET.get("times", 60))
DIR = tempfile.mkdtemp(prefix="duckedit-")
bad = 0


def at(name): return os.path.join(DIR, name)


def ours(db, asks, attach="(READ_WRITE)", **more):
    """Asks one after the other and gives what came of each: the number of rows, the rows, or `! what went wrong`."""
    text = "\n;;\n".join(([f"ATTACH '{db}' AS f {attach}"] if db else []) + list(asks))
    p = subprocess.run([DESK, "sql", "files"], input=text.encode(), capture_output=True, timeout=600, **more)
    out = []
    for part in p.stdout.decode().split(";;\n")[:-1]:
        lines = part.split("\n")
        err = [x for x in lines if x.startswith("! ")]
        rows = [[int(y) if isinstance(y, str) and y.isdigit() else y for y in json.loads(x)] for x in lines if x.startswith("[")]
        n = [x[2:] for x in lines if x.startswith("= ")]
        out.append(err[0] if err else rows if rows or any(x.startswith("# ") for x in lines) else int(n[0]) if n and n[0] else None)
    if p.returncode: out.append(f"! ended with {p.returncode}: {p.stderr.decode()[-300:]}")
    return out[1 if db and not (out and str(out[0]).startswith("!")) else 0:]


def fail(what, *more):
    global bad
    bad += 1
    print("FAIL", what, *[str(m)[:900] for m in more], sep="\n    ")


def check(ok, what, *more):
    if not ok: fail(what, *more)
    return ok


def theirs(db, asks, ro=False):
    c = duckdb.connect(db, read_only=ro, config={"threads": 2})
    try: return [c.execute(a).fetchall() for a in asks]
    finally: c.close()


def make(db, asks, version="v1.0.0", block=262144):
    for x in (db, db + ".wal"):
        if os.path.exists(x): os.remove(x)
    c = duckdb.connect(config={"threads": 2})
    c.execute(f"ATTACH '{db}' AS d (STORAGE_VERSION '{version}', BLOCK_SIZE {block})")
    c.execute("USE d")
    for a in asks: c.execute(a)
    c.execute("USE memory; DETACH d")
    c.close()


# A column of each type, made of a number `i`, the same here and there.
COLS = {
    "i8": ("tinyint", "((({i}) * 7) % 100)::tinyint"), "i16": ("smallint", "((({i}) * 77) % 30000)::smallint"), "i32": ("integer", "(({i}) * 3)::integer"), "i64": ("bigint", "(({i}) * 1000000007)::bigint"),
    "i128": ("hugeint", "(({i})::hugeint * 1000000007 * 1000000007 * 5)::hugeint"), "u8": ("utinyint", "(({i}) % 250)::utinyint"), "u64": ("ubigint", "(({i}) * 12345678901)::ubigint"),
    "b": ("boolean", "((({i}) * 7919) % 3 = 0)"), "f": ("float", "((({i}) % 1000) / 4.0)::float"), "d": ("double", "(({i}) / 7.0)::double"), "e": ("double", "((({i}) % 500) / 100.0)::double"),
    "dec": ("decimal(9,2)", "((({i}) % 90000) / 100.0)::decimal(9,2)"), "dec2": ("decimal(30,5)", "(({i}) * 1000003)::decimal(30,5)"),
    "t": ("varchar", "'row ' || ({i})"), "t2": ("varchar", "md5((({i}))::varchar)"), "t3": ("varchar", "case when ({i}) % 9 = 0 then repeat('long ' || ({i}) || ' ', 700) else '' end"), "t4": ("varchar", "'group ' || (({i}) % 40)"),
    "date": ("date", "(date '2020-01-01' + (({i}) % 5000)::integer)"), "ts": ("timestamp", "(timestamp '1990-01-01' + to_seconds(({i}) * 977))"),
    "tz": ("timestamptz", "make_timestamptz(({i})::bigint * 1000000)"), "iv": ("interval", "to_days((({i}) % 100)::integer)"), "blob": ("blob", "encode('b' || ({i}))"), "u": ("uuid", "md5((({i}))::varchar)::uuid"),
    "l": ("integer[]", "[(({i}) % 1000)::integer, null, 5]"), "l2": ("varchar[]", "case when ({i}) % 3 = 0 then [] else ['a' || ({i}), 'b'] end"), "s": ("struct(x integer, y varchar)", "{{'x': (({i}) % 77)::integer, 'y': 'y' || ({i})}}"),
    "ar": ("double[2]", "[(({i}) / 4.0)::double, 1.5]::double[2]"), "m": ("map(varchar, integer)", "map(['k' || (({i}) % 5)], [(({i}) % 1000)::integer])"), "one": ("integer", "42"), "en": ("enum('x','yy','zzz')", "(['x','yy','zzz'][(({i}) % 3 + 1)::integer])::enum('x','yy','zzz')"),
    "js": ("json", "('{{\"a\":' || ({i}) || '}}')::json"), "un": ("union(n integer, t varchar)", "case when ({i}) % 2 = 0 then union_value(n := ({i})::integer)::union(n integer, t varchar) else union_value(t := 'u' || ({i}))::union(n integer, t varchar) end"),
    "tss": ("timestamp_s", "(timestamp '1990-01-01' + to_seconds(({i}) * 977))::timestamp_s"), "tsn": ("timestamp_ns", "make_timestamp_ns(1577836800000000000 + ({i})::bigint * 1234567)"), "ttz": ("timetz", "(time '00:00:01' + to_seconds(({i}) % 80000))::timetz"),
    "u128": ("uhugeint", "(({i})::uhugeint * 1000000007)::uhugeint"), "l3": ("struct(a integer[], b struct(c varchar))[]", "[{{'a': [({i})::integer], 'b': {{'c': 'c' || (({i}) % 9)}}}}]"),
    "bits": ("bit", "(({i}) % 1000)::integer::bit"), "tm": ("time", "(time '00:00:01' + to_seconds(({i}) % 80000))"),
}


def value(col, i, r):
    """An expression for a value of a column, from the number `i`; sometimes with rows that have none."""
    x = COLS[col][1].format(i=i)
    return x if r.random() < 0.6 else f"case when ({i}) % {r.choice([2, 5, 97, 5000])} = 1 then null else {x} end"


def quote(t): return "'" + t.replace("'", "''") + "'"


def same(db, table, mirror, what):
    """The table in the file has the rows that it should have, in any order."""
    mirror.execute(f"ATTACH '{db}' AS f (READ_ONLY)")
    try:
        n, m = mirror.execute(f"SELECT (SELECT count(*) FROM f.main.{table}), (SELECT count(*) FROM m)").fetchone()
        # DuckDB takes forever over many of these, also in memory: nearly all have the same hash.
        cols = "* REPLACE (l3::varchar AS l3)" if mirror.execute("SELECT count(*) FROM duckdb_columns() WHERE table_name = 'm' AND column_name = 'l3'").fetchone()[0] else "*"
        more, less = [mirror.execute(f"SELECT count(*) FROM (SELECT {cols} FROM {a} EXCEPT ALL SELECT {cols} FROM {b})").fetchone()[0] for a, b in ((f"f.main.{table}", "m"), ("m", f"f.main.{table}"))]
        if not check((n, more, less) == (m, 0, 0), what, f"{n} rows, should be {m}; {more} wrong, {less} missing"): return False
        # DuckDB answers some questions without looking at the rows, by what is told of them.
        for c, k in mirror.execute("SELECT column_name, data_type FROM duckdb_columns() WHERE table_name = 'm'").fetchall():
            if not re.match(r"(TINYINT|SMALLINT|INTEGER|BIGINT|HUGEINT|U|BOOL|FLOAT|DOUBLE|DECIMAL|VARCHAR|DATE|TIME|BLOB)", k) or "[" in k or "(n " in k: continue
            x = mirror.execute(f"SELECT {c}::varchar FROM m LIMIT 1 OFFSET {m // 3}").fetchone()
            lit = "NULL" if not x or x[0] is None else f"{quote(x[0])}::{k}"
            asks = [f"SELECT count(*), count({c}), min({c})::varchar, max({c})::varchar FROM {{}}"] + [f"SELECT count(*) FROM {{}} WHERE {c} {op} {lit}" for op in ("=", ">", "<=", "IS DISTINCT FROM")] + [f"SELECT count(*) FROM {{}} WHERE {c} IS NULL"]
            for q in asks:
                a, b = [mirror.execute(q.format(t)).fetchone() for t in (f"f.main.{table}", "m")]
                if not check(a == b, what, q[:300], a, b): return False
        return True
    except duckdb.Error as e:
        fail(what, e)
        return False
    finally: mirror.execute("DETACH f")


def turns(seed):
    """The same statements for a table in a file, by desk and DuckDB in turn, and for one in the memory of DuckDB."""
    r = random.Random(seed)
    db = at(f"turns{seed}.duckdb")
    version, block = r.choice([("v1.0.0", 262144), ("v1.0.0", 262144), ("v1.2.0", 262144), ("v1.3.0", 16384), ("v2.0.0", 262144), ("latest", 65536)])
    cols = r.sample(list(COLS), r.randint(1, 9))
    n = r.choice([0, 1, 2047, 2048, 10000, 122880, 122881, 300000]) if "t3" not in cols else r.choice([5, 3000, 20000])
    rows = lambda a, b: f"SELECT i::bigint, {', '.join(value(c, 'i', r) for c in cols)} FROM range({a}, {b}) x(i)"
    decl = ", ".join(["id bigint"] + [f"{c} {COLS[c][0]}" for c in cols])
    first = rows(0, n)
    make(db, ["CREATE TABLE before AS SELECT i, 'before ' || i t, [i] l FROM range(5000) x(i)", f"CREATE TABLE t({decl})", f"INSERT INTO t {first}", "CREATE TABLE after AS SELECT i, 'after ' || i t FROM range(200000) x(i)",
              "CREATE VIEW v AS SELECT count(*) c FROM t", "CREATE SEQUENCE sq", "CREATE MACRO mac(x) AS x + 1", "CREATE SCHEMA other", "CREATE TABLE other.keyed(a integer primary key, b varchar unique)",
              "INSERT INTO other.keyed SELECT i, 'b' || i FROM range(3000) x(i)", "CREATE INDEX ix ON after(i)"], version, block)
    mirror = duckdb.connect(config={"threads": 2})
    mirror.execute(f"CREATE TABLE m({decl})")
    mirror.execute(f"INSERT INTO m {first}")
    asks, top = [], n
    for step in range(14):
        kind = r.choice(["insert", "insert", "small", "update", "update", "delete", "delete", "merge", "all"] if step > 3 else ["insert", "small", "update", "delete"])
        where = r.choice([f"id % {r.choice([2, 7, 1000])} = 1", f"id BETWEEN {(a := r.randrange(top + 1))} AND {a + r.choice([0, 500, 60000, 130000])}", f"id >= {r.randrange(top + 1)}", f"id = {r.randrange(top + 1)}"])
        if kind in ("insert", "small"):
            k = r.choice([1, 3]) if kind == "small" else r.choice([100, 2048, 30000, 130000] if "t3" not in cols else [100, 3000])
            q = f"INSERT INTO TABLE_ {rows(top, top + k)}"
            top += k
        elif kind == "update":
            some = r.sample(cols, r.randint(1, min(3, len(cols))))
            q = f"UPDATE TABLE_ SET {', '.join(f'{c} = {value(c, f'id + {step}', r)}' for c in some)} WHERE {where}"
        elif kind == "delete": q = f"DELETE FROM TABLE_ WHERE {where}"
        elif kind == "merge":
            c = r.choice(cols)
            q = f"MERGE INTO TABLE_ USING (SELECT i::bigint k FROM range({top - 50}, {top + 50}) x(i)) s ON id = s.k WHEN MATCHED AND s.k % 3 = 0 THEN DELETE WHEN MATCHED THEN UPDATE SET {c} = {value(c, 's.k + 1', r)} WHEN NOT MATCHED THEN INSERT (id, {c}) VALUES (s.k, {value(c, 's.k', r)})"
            top += 50
        else: q = "DELETE FROM TABLE_"
        who = "desk" if r.random() < 0.7 else "duckdb"
        n = mirror.execute(q.replace("TABLE_", "m")).fetchone()[0]
        if who == "desk": got = ours(db, [q.replace("TABLE_", "f.t")])
        else: got = [theirs(db, [q.replace("TABLE_", "t")])[0][0][0]]
        asks.append(f"{who}: {q}"[:300])
        name = f"turns seed={seed} step {step} {version} {block} {cols}"
        if not check(got == [n], name, asks[-1], got, n) or not same(db, "t", mirror, f"{name}\n    " + "\n    ".join(asks)): return
        # What nobody has touched is as it was.
        if step % 5 == 4:
            left = theirs(db, ["SELECT count(*), sum(i), max(t) FROM before", "SELECT count(*), sum(i), max(t) FROM after", "SELECT * FROM v", "SELECT count(*), max(b) FROM other.keyed", "SELECT mac(1)", "SELECT t FROM after WHERE i = 777", "SELECT b FROM other.keyed WHERE a = 77"], ro=True)
            check(left[:2] == [[(5000, 12497500, "before 999")], [(200000, 19999900000, "after 99999")]] and left[2] == [(mirror.execute("SELECT count(*) FROM m").fetchone()[0],)] and left[3:] == [[(3000, "b999")], [(2,)], [("after 777",)], [("b77",)]], name + " others", left)
    # DuckDB writes all of it anew without a word, and finds no block that is there twice.
    c = duckdb.connect(db, config={"threads": 2})
    c.execute("SET debug_verify_blocks = true")
    c.execute("CREATE TABLE zz AS SELECT 1 a; CHECKPOINT; DROP TABLE zz; FORCE CHECKPOINT")
    c.close()
    same(db, "t", mirror, f"turns seed={seed} after a checkpoint")
    os.remove(db)


def test_rules():
    """What a table asks of its rows holds, and what cannot be kept is refused before anything happens."""
    db = at("rules.duckdb")
    for version in ("v1.0.0", "v2.0.0"):
        make(db, ["CREATE SEQUENCE sq", """CREATE TABLE t(a INTEGER NOT NULL, b VARCHAR DEFAULT 'none', c DOUBLE DEFAULT (1 + 2) * 1.5, d DATE DEFAULT date '2024-02-03', e INTEGER[] DEFAULT [1, 2], g INTEGER DEFAULT nextval('sq'),
                  CHECK (a > 0), CHECK (b <> 'bad' AND (c IS NULL OR c < 100)))""", "INSERT INTO t(a, g) SELECT i, 0 FROM range(1, 11) x(i)",
                  "CREATE TABLE pk(a INTEGER PRIMARY KEY, b INTEGER)", "INSERT INTO pk VALUES (1, 1)", "CREATE TABLE un(a INTEGER UNIQUE)", "INSERT INTO un VALUES (1)", "CREATE TABLE fk(a INTEGER REFERENCES pk(a))", "INSERT INTO fk VALUES (1)",
                  "CREATE TABLE ix(a INTEGER)", "INSERT INTO ix VALUES (1)", "CREATE INDEX i1 ON ix(a)", "CREATE TABLE gen(a INTEGER, b INTEGER GENERATED ALWAYS AS (a * 2))", "INSERT INTO gen VALUES (4)", "CREATE VIEW v AS SELECT a FROM t", "CREATE TABLE ty1(a VARCHAR COLLATE NOCASE)", "CREATE TABLE ty2(a BIGNUM)", "CREATE TABLE ty3(a STRUCT(b BIGNUM))"], version)
        before = open(db, "rb").read()
        no = ["INSERT INTO f.t(a, g) VALUES (NULL, 1)", "INSERT INTO f.t(a, g) VALUES (0, 1)", "INSERT INTO f.t(a, b, g) VALUES (1, 'bad', 1)", "UPDATE f.t SET a = NULL WHERE a = 3", "UPDATE f.t SET a = a - 5", "UPDATE f.t SET c = 100", "INSERT INTO f.t(a) VALUES (20)",
              "INSERT INTO f.pk VALUES (1, 2)", "INSERT INTO f.pk VALUES (3, 2)", "UPDATE f.pk SET b = 5", "DELETE FROM f.pk", "DROP TABLE f.pk", "INSERT INTO f.un VALUES (1)", "DELETE FROM f.fk", "INSERT INTO f.ix VALUES (2)", "UPDATE f.ix SET a = 2", "DROP TABLE f.ix",
              "INSERT INTO f.v VALUES (1)", "DELETE FROM f.v", "ALTER TABLE f.t ADD COLUMN z INTEGER", "ALTER TABLE f.t RENAME TO tt", "ALTER TABLE f.t DROP COLUMN b", "COMMENT ON TABLE f.t IS 'x'", "COMMENT ON COLUMN f.t.a IS 'x'", "CREATE INDEX i2 ON f.t(a)",
              "INSERT INTO f.nothing VALUES (1)", "DROP TABLE f.nothing", "CREATE TABLE f.t(a INTEGER)", "CREATE TABLE f.v(a INTEGER)", "CREATE OR REPLACE TABLE f.V AS SELECT 1 a", "DROP TABLE f.v", "ALTER VIEW f.v RENAME TO w", "DROP VIEW f.v", "CREATE VIEW f.w AS SELECT 1", "CREATE SCHEMA f.s", "DROP SCHEMA f.main", "CREATE TABLE f.n(a INTEGER PRIMARY KEY)", "CREATE TABLE f.n(a INTEGER CHECK (a > 1))", "CREATE TABLE f.n(a INTEGER DEFAULT 3)", "CREATE TABLE f.nowhere.n(a INTEGER)",
              "BEGIN; INSERT INTO f.t(a, g) VALUES (5, 5); COMMIT", "INSERT INTO f.gen VALUES ('x')", "INSERT INTO f.ty1 VALUES ('x')", "INSERT INTO f.ty2 VALUES (NULL)", "INSERT INTO f.ty3 VALUES (NULL)", "ATTACH 'x' AS f"]
        for q, got in zip(no, ours(db, no)): check(str(got).startswith("!") and "INTERNAL" not in got, f"{version} {q} should not work", got)
        check(open(db, "rb").read() == before, f"{version} a file that is not changed is as it was")
        yes = ["INSERT INTO f.t(a, g) VALUES (11, 0)", "INSERT INTO f.t(a, b, g) VALUES (12, NULL, 7)", "UPDATE f.t SET b = 'x', c = NULL WHERE a < 3", "UPDATE f.t SET c = DEFAULT, e = [3] WHERE a = 1", "DELETE FROM f.t WHERE a = 5", "INSERT INTO f.gen(a) VALUES (5)", "UPDATE f.gen SET a = 6 WHERE a = 4",
               "CREATE TABLE IF NOT EXISTS f.t(a INTEGER)", "DROP TABLE IF EXISTS f.nothing"]
        got = ours(db, yes)
        check(got == [1, 1, 2, 1, 1, 1, 1, None, None], f"{version} changes that keep to the rules", got)
        got = theirs(db, ["SELECT a, b, c, d::varchar, e, g FROM t WHERE a IN (1, 2, 11, 12) ORDER BY a", "SELECT count(*) FROM t", "SELECT * FROM gen ORDER BY a", "SELECT count(*) FROM v", "SELECT sql FROM duckdb_tables() WHERE table_name = 't'"], ro=True)
        check(got[:4] == [[(1, "x", 4.5, "2024-02-03", [3], 0), (2, "x", None, "2024-02-03", [1, 2], 0), (11, "none", 4.5, "2024-02-03", [1, 2], 0), (12, None, 4.5, "2024-02-03", [1, 2], 7)], [(11,)], [(5, 10), (6, 12)], [(11,)]], f"{version} what the changes have done", got)
        for word in ("NOT NULL", "nextval('sq')", "CHECK", "DEFAULT"): check(word in got[4][0][0], f"{version} {word} is still there", got[4])
        c = duckdb.connect(db)
        c.execute("INSERT INTO t(a) VALUES (30); INSERT INTO pk VALUES (2, 2)")
        check(c.execute("SELECT g FROM t WHERE a = 30").fetchall() == [(1,)], f"{version} the sequence has not moved")
        for q in ("INSERT INTO t(a) VALUES (NULL)", "INSERT INTO t(a) VALUES (0)", "INSERT INTO pk VALUES (1, 1)", "INSERT INTO un VALUES (1)", "INSERT INTO fk VALUES (9)"):
            try: c.execute(q); fail(f"{version} DuckDB has forgotten a rule", q)
            except duckdb.ConstraintException: pass
        c.close()


def test_statements():
    """Other ways to say what is to change, and what comes back."""
    db = at("said.duckdb")
    make(db, ["CREATE TABLE t(a INTEGER, b VARCHAR, c INTEGER[])", "INSERT INTO t SELECT i, 'b' || i, [i] FROM range(5) x(i)", "CREATE TABLE o AS SELECT i k, 'o' || i v FROM range(3, 9) x(i)"])
    con = duckdb.connect()
    con.execute(f"ATTACH '{db}' AS d (READ_ONLY); CREATE TABLE t AS FROM d.t; CREATE TABLE o AS FROM d.o; DETACH d")
    asks = ["INSERT INTO T_ VALUES (10, 'x', NULL), (11, NULL, [1, 2]) RETURNING a, b, c::varchar", "UPDATE T_ SET b = b || '!', a = a * 10 WHERE a > 2 RETURNING a, b, c::varchar", "DELETE FROM T_ WHERE a = 1 RETURNING b", "UPDATE T_ SET b = v FROM O_ WHERE a = k * 10", "DELETE FROM T_ USING O_ WHERE T_.b = v AND k = 3",
            "INSERT INTO T_ BY NAME SELECT 'named' b, 77 a", "INSERT INTO T_(c) VALUES ([9])", "UPDATE T_ SET c = list_append(c, 1), a = -a", "MERGE INTO T_ USING O_ ON b = v WHEN MATCHED THEN UPDATE SET a = k WHEN NOT MATCHED BY SOURCE THEN DELETE WHEN NOT MATCHED THEN INSERT VALUES (k, v, [])",
            "WITH n AS (SELECT max(a) m FROM T_) INSERT INTO T_ SELECT m + 1, 'w', NULL FROM n", "UPDATE T_ SET a = (SELECT count(*) FROM O_) WHERE a IN (SELECT k FROM O_ WHERE k > 6)", "INSERT INTO T_ SELECT * FROM T_", "TRUNCATE T_", "INSERT INTO T_ SELECT 1, 'after', [2]"]
    for q in asks:
        got = ours(db, [q.replace("T_", "f.t").replace("O_", "f.o")])[0]
        cur = con.execute(q.replace("T_", "t").replace("O_", "o"))
        want = [list(x) for x in cur.fetchall()]
        if "RETURNING" not in q: want = want[0][0] if want else None
        elif isinstance(got, list): got, want = sorted(got, key=str), sorted(want, key=str)
        if "TRUNCATE" in q: want = got
        if not check(got == want, q, got, want): return
        now, then = theirs(db, ["FROM t ORDER BY ALL"], ro=True)[0], con.execute("FROM t ORDER BY ALL").fetchall()
        if not check(now == then, q, now, then): return
    got = ours(db, ["CREATE TABLE f.z AS SELECT 1 a; SELECT table_name FROM information_schema.tables ORDER BY 1; DROP TABLE f.z; SELECT count(*) FROM information_schema.tables; DELETE FROM f.o WHERE k = 3; SELECT count(*) FROM f.o"])
    check(got == [[["o"], ["t"], ["z"], [2], [5]]], "several in one text", got)


def test_tables():
    """Tables that are made, filled, taken the place of and removed."""
    db = at("tables.duckdb")
    for version, block in (("v1.0.0", 262144), ("v2.0.0", 16384)):
        make(db, ["CREATE TABLE a AS SELECT i, 'x' || i t FROM range(200000) x(i)", "CREATE VIEW v AS SELECT count(*) c FROM a", "CREATE SCHEMA other", "CREATE MACRO m(x) AS x + 1", "CREATE TYPE mood AS ENUM ('a', 'b')", "CREATE TABLE typed(m mood)", "INSERT INTO typed VALUES ('b')"], version, block)
        types = ", ".join(f"{COLS[c][1].format(i='i')} AS {c}" for c in COLS)
        got = ours(db, [f"CREATE TABLE f.b AS SELECT i, {types} FROM range(130000) x(i)", "CREATE TABLE f.other.b(a INTEGER NOT NULL, b VARCHAR)", "INSERT INTO f.other.b SELECT i, NULL FROM range(5) x(i)", "INSERT INTO f.other.b VALUES (NULL, 'x')", "CREATE OR REPLACE TABLE f.a AS SELECT i, t || '!' u FROM f.a WHERE i % 2 = 0",
                        "CREATE TABLE f.gone AS SELECT 1 a", "DROP TABLE f.gone", "CREATE TABLE f.none AS SELECT 1 a, 'x' b LIMIT 0", "INSERT INTO f.typed VALUES ('a')", "SELECT count(*) FROM f.b", "SELECT count(*) FROM f.a; INSERT INTO f.a VALUES (1, 'y'); SELECT count(*) FROM f.a", "CREATE TABLE f.other.c AS FROM f.other.b WITH NO DATA"])
        check(got[:3] == [130000, None, 5] and str(got[3]).startswith("! Constraint Error: NOT NULL") and got[4:] == [100000, 1, None, 0, 1, [[130000]], [[100000], [100001]], None], f"{version} tables that are made", got)
        same_types = ", ".join(f"{COLS[c][1].format(i='i')} AS {c}" for c in COLS)
        got = theirs(db, [f"SELECT count(*) FROM (SELECT * FROM b EXCEPT ALL SELECT i, {same_types} FROM range(130000) x(i))", "SELECT count(*), count(b) FROM other.b", "SELECT count(*), min(u), max(i) FROM a", "SELECT * FROM v", "SELECT m(1)", "SELECT table_schema || '.' || table_name FROM information_schema.tables ORDER BY 1", "SELECT * FROM typed", "SELECT is_nullable FROM information_schema.columns WHERE table_name = 'b' AND table_schema = 'other'"])
        check(got[0] == [(0,)] and got[1] == [(5, 0)] and got[2] == [(100001, "x0!", 199998)] and got[3:5] == [[(100001,)], [(2,)]] and [x[0] for x in got[5]] == ["main.a", "main.b", "main.none", "main.typed", "main.v", "other.b", "other.c"] and got[6] == [("b",), ("a",)] and got[7] == [("NO",), ("YES",)], f"{version} what DuckDB sees of them", got)
        c = duckdb.connect(db)
        c.execute("SET debug_verify_blocks = true; INSERT INTO other.b VALUES (7, 'x'); CREATE TABLE zz AS FROM b; DROP TABLE b; FORCE CHECKPOINT; DROP TABLE zz; FORCE CHECKPOINT")
        c.close()
    # A file that has never had a table.
    db = at("bare.duckdb")
    make(db, [])
    check(ours(db, ["CREATE TABLE f.a AS SELECT 5 a", "INSERT INTO f.a VALUES (6)"]) == [1, 1], "the first table of a file")
    check(theirs(db, ["FROM a"]) == [[(5,), (6,)]], "the first table of a file, read")
    open(at("in.csv"), "w").write("a\n7\n8\n")
    check(ours(db, [f"COPY f.a FROM '{at('in.csv')}'", "SELECT sum(a) FROM f.a"])[0] == 2 and theirs(db, ["SELECT sum(a) FROM a"]) == [[(26,)]], "COPY into a table of a file")


def test_others():
    """Somebody else has the file, or has left something beside it."""
    db = at("others.duckdb")
    make(db, ["CREATE TABLE t AS SELECT i FROM range(1000) x(i)"])
    ins = ["INSERT INTO f.t VALUES (5)", "SELECT count(*) FROM f.t"]
    for ro in (False, True):
        c = duckdb.connect(db, read_only=ro)
        got = ours(db, ins)
        c.close()
        check(str(got[0]) == f"! IO Error: {db} is open in another program. Close it there first", f"DuckDB has it open, read_only={ro}", got)
    check(ours(db, ins) == [1, [[1001]]], "the same when it is closed")
    # While we change it, DuckDB cannot open it.
    size = os.path.getsize(db)
    p = subprocess.Popen([DESK, "sql", "files"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    p.stdin.write(f"ATTACH '{db}' AS f (READ_WRITE)\n;;\nINSERT INTO f.t SELECT hash(i) % 1000000 FROM range(12000000) x(i)".encode())
    p.stdin.close()
    while os.path.getsize(db) == size and p.poll() is None: time.sleep(0.01)
    try:
        duckdb.connect(db).close()
        check(p.poll() is not None, "DuckDB opens a file while it is changed")
    except duckdb.IOException as e: check("lock" in str(e), "DuckDB cannot open a file while it is changed", e)
    p.stdout.read()
    p.wait()
    check(theirs(db, ["SELECT count(*) FROM t"], ro=True) == [[(12001001,)]], "all of it is there")
    # Several of us at the same time: each change happens as a whole, or is refused.
    make(db, ["CREATE TABLE t AS SELECT 0 i"])
    text = f"ATTACH '{db}' AS f (READ_WRITE)" + "".join(f"\n;;\nINSERT INTO f.t SELECT i FROM range(1000) x(i)\n;;\nUPDATE f.t SET i = i + 1" for _ in range(15))
    ps = [subprocess.Popen([DESK, "sql", "files"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) for _ in range(4)]
    for p in ps: p.stdin.write(text.encode()); p.stdin.close()
    said = [p.stdout.read().decode() for p in ps]
    for p in ps: p.wait()
    # Where the file could not even be attached, nothing else can work.
    said = "".join(x.split("\n;;\n")[0] + "\n" if x.startswith("! ") else x for x in said)
    bads = set(x for x in said.split("\n") if x.startswith("! "))
    check(all("open in another program" in x or "ask again" in x or "changed while it was read" in x for x in bads), "several at the same time", bads)
    check(theirs(db, ["SELECT count(*) FROM t"], ro=True) == [[(1 + 1000 * said.count("= 1000\n"),)]], "several at the same time: all rows", said.count("= 1000\n"))
    # What DuckDB has written into its log is for the file as it is.
    make(db, ["CREATE TABLE t AS SELECT i FROM range(1000) x(i)"])
    subprocess.run([sys.executable, "-c", f"import duckdb, os; c = duckdb.connect({db!r}); c.execute('PRAGMA disable_checkpoint_on_shutdown'); c.execute('INSERT INTO t VALUES (-1)'); os._exit(0)"], check=True)
    log, was = open(db + ".wal", "rb").read(), open(db, "rb").read()
    got = ours(db, ins[:1] + ["DROP TABLE f.t", "CREATE TABLE f.new AS SELECT 1 a"])
    check(len(log) > 0 and str(got[0]).startswith("!") and ".wal" in got[0] and all(str(x).startswith("!") for x in got) and open(db + ".wal", "rb").read() == log and open(db, "rb").read() == was, "a log beside it", got)
    check(theirs(db, ["SELECT count(*), min(i) FROM t"]) == [[(1001, -1)]], "nothing of the log is lost")
    # Encrypted files.
    c = duckdb.connect()
    c.execute(f"ATTACH '{at('secret.duckdb')}' AS s (ENCRYPTION_KEY 'abc'); CREATE TABLE s.t AS SELECT 1 a; DETACH s")
    c.close()
    was = open(at("secret.duckdb"), "rb").read()
    got = ours(at("secret.duckdb"), ins)
    check(str(got[0]).startswith("!") and open(at("secret.duckdb"), "rb").read() == was, "an encrypted file", got)


def test_sizes():
    """Numbers of every length, each alone in its column, where only the statistics tell what it is."""
    v = []
    whole = lambda t, low, high: v.extend(f"'{x}'::{t}" for x in sorted({y for k in range(128) for z in (1 << k,) for y in (z - 1, z, z + 1, -z - 1, -z, 1 - z) if low <= y <= high}))
    for bits, t, u in ((8, "tinyint", "utinyint"), (16, "smallint", "usmallint"), (32, "integer", "uinteger"), (64, "bigint", "ubigint"), (128, "hugeint", "uhugeint")):
        whole(t, -(1 << bits - 1) + (bits == 128), (1 << bits - 1) - 1)
        whole(u, 0, (1 << bits) - 1)
    for t, most in (("decimal(4,1)", 999), ("decimal(9,1)", 10 ** 8 - 1), ("decimal(18,1)", 10 ** 17 - 1), ("decimal(38,1)", 10 ** 37 - 1)): whole(t, -most, most)
    for k in range(37):
        us = min(1 << k, 86_399_999_999)
        for x in (us - 1, us):
            v += [f"make_time(0, 0, 0) + to_microseconds({x})", f"(make_time(0, 0, 0) + to_microseconds({x}))::timetz", f"((make_time(0, 0, 0) + to_microseconds({x}))::varchar || '+05:30')::timetz", f"((make_time(0, 0, 0) + to_microseconds({x}))::varchar || '-11')::timetz"]
    for k in range(55): v += [f"make_timestamp({x}::bigint)" for x in (1 << k, (1 << k) - 1, -(1 << k))] + [f"make_timestamptz({1 << k}::bigint)", f"make_timestamp_ns({1 << k}::bigint)"]
    for k in range(21): v += [f"date '1970-01-01' + {x}" for x in (1 << k, (1 << k) - 1)] + [f"date '1970-01-01' - {1 << k}"]
    for k in range(0, 1000, 37): v += [f"{x}::double" for x in (f"'{2.0 ** k}'", f"'-{2.0 ** -k}'")]
    db, mirror = at("sizes.duckdb"), duckdb.connect()
    mirror.execute("CREATE TABLE m AS SELECT " + ", ".join(f"{x} c{i}" for i, x in enumerate(v)))
    types = [x[1] for x in mirror.execute("DESCRIBE m").fetchall()]
    make(db, ["CREATE TABLE t(" + ", ".join(f"c{i} {t}" for i, t in enumerate(types)) + ")"])
    # The same goes for a file that is written new.
    new = at("sizes2.duckdb")
    got = ours(db, ["INSERT INTO f.t SELECT " + ", ".join(v), f"COPY f.t TO '{new}'"])
    if not check(got == [1, 1], f"{len(v)} values", str(got)[:500]): return
    for f in (db, new):
        c = duckdb.connect(f, read_only=True)
        name = c.execute("SELECT table_name FROM duckdb_tables()").fetchone()[0]
        # All at once, and one by one to say which it is.
        say = lambda c, t, i: c.execute(f"SELECT {', '.join(f'c{j}::varchar, hash(c{j})' for j in i)} FROM {t}").fetchone()
        def wrong(i):
            try:
                if say(c, name, i) == say(mirror, "m", i): return []
            except duckdb.Error: pass
            return list(i) if len(i) == 1 else wrong(i[:len(i) // 2]) + wrong(i[len(i) // 2:])
        bad = wrong(range(len(v)))
        check(not bad, f"{len(bad)} values in {os.path.basename(f)}", *[v[i] for i in bad[:9]])
        c.close()
    back = ours(new, [f"SELECT {', '.join(f'c{i}::varchar' for i in range(len(v)))} FROM f.{name}"])
    want = mirror.execute(f"SELECT {', '.join(f'c{i}::varchar' for i in range(len(v)))} FROM m").fetchall()
    # Whoever reads the answers has made numbers of texts.
    check([str(x) for x in back[0][0]] == [str(int(x)) if x.isdigit() else x for x in want[0]], "read again here", str(back)[:200], str(want)[:200])


def test_place():
    """Links, permissions and the owner stay, and nothing is changed without being asked for."""
    db, link = at("real.duckdb"), at("link.duckdb")
    make(db, ["CREATE TABLE t AS SELECT i FROM range(1000) x(i)"])
    os.chmod(db, 0o640)
    if os.getuid() == 0: os.chown(db, 1234, 1235)
    os.symlink(db, link)
    a = os.stat(db)
    check(ours(link, ["INSERT INTO f.t VALUES (5)", "CREATE TABLE f.u AS SELECT 1 a"]) == [1, 1], "through a link")
    b = os.stat(db)
    check(os.path.islink(link) and (a.st_mode, a.st_uid, a.st_gid, a.st_ino) == (b.st_mode, b.st_uid, b.st_gid, b.st_ino), "mode, owner and links", a, b)
    check(theirs(db, ["SELECT count(*) FROM t"], ro=True) == [[(1001,)]], "through a link, read")
    # Without READ_WRITE, a file is only read.
    was = open(db, "rb").read()
    asks = ["INSERT INTO f.t VALUES (5)", "UPDATE f.t SET i = 1", "DELETE FROM f.t", "DROP TABLE f.t", "CREATE TABLE f.x(a INTEGER)", "CREATE OR REPLACE TABLE f.t AS SELECT 1 a", f"COPY f.t FROM '{at('real.duckdb')}'", "SELECT count(*) FROM f.t"]
    for how in ("", "(READ_ONLY)", "(READ_ONLY true)", "(ACCESS_MODE 'read_only')"):
        got = ours(db, asks, how)
        check(all(str(x).startswith("!") for x in got[:-1]) and got[-1] == [[1001]] and open(db, "rb").read() == was, f"attached with {how or 'nothing'}", got)
    for how in ("(READ_WRITE)", "(READ_ONLY false)", "(ACCESS_MODE 'read_write')", "(TYPE duckdb, READ_WRITE)"): check(ours(db, ["UPDATE f.t SET i = i"], how) == [1001], f"attached with {how}")
    # The name does not say what it is, the file does.
    shutil.copy(db, at("other.db"))
    check(ours(at("other.db"), ["DELETE FROM f.t WHERE i < 5"]) == [5] and theirs(at("other.db"), ["SELECT count(*) FROM t"], ro=True) == [[(996,)]], "a DuckDB file called .db")
    # Another kind of file.
    c = sqlite3.connect(at("app.db")); c.execute("CREATE TABLE t(i INTEGER)"); c.execute("INSERT INTO t VALUES (1)"); c.commit(); c.close()
    was = open(at("app.db"), "rb").read()
    got = ours(at("app.db"), ["INSERT INTO f.t VALUES (2)"])
    check(str(got[0]).startswith("!") and "only DuckDB files" in got[0], "an SQLite file with READ_WRITE", got)
    got = ours(at("app.db"), ["INSERT INTO f.t VALUES (2)", "DELETE FROM f.t", "DROP TABLE f.t", "SELECT * FROM f.t"], "")
    check(all(str(x).startswith("!") for x in got[:-1]) and got[-1] == [[1]] and open(at("app.db"), "rb").read() == was, "an SQLite file is only read", got)
    open(at("a.csv"), "w").write("a\n1\n")
    got = ours(at("a.csv"), ["INSERT INTO f.a VALUES (2)"])
    check(str(got[0]).startswith("!") and "only DuckDB files" in got[0], "a CSV file with READ_WRITE", got)


CHANGES = ["INSERT INTO f.t SELECT i, 'new ' || i, i / 7 FROM range(3000) x(i)", "UPDATE f.t SET b = b || '!' WHERE a % 3 = 0", "DELETE FROM f.t WHERE a % 5 = 1", "INSERT INTO f.t VALUES (1, 'one', 1.5)", "CREATE TABLE f.n AS SELECT i, md5(i::varchar) h FROM range(20000) x(i)",
           "UPDATE f.t SET c = a, b = NULL WHERE a > 100000", "CREATE OR REPLACE TABLE f.n AS SELECT a, h FROM f.t, f.n WHERE a = i", "DROP TABLE f.u", "DELETE FROM f.t WHERE a > 60000", "DROP TABLE f.n"]
STATE = ["SELECT count(*), sum(hash(a, b, c)) FROM t", "SELECT count(*), sum(hash(COLUMNS(*))) FROM keep", "SELECT string_agg(table_name || ' ' || estimated_size, ',' ORDER BY table_name) FROM duckdb_tables()"]


def stages():
    """A file, and what is in it after each of the changes."""
    db = at("stage.duckdb")
    make(db, ["CREATE TABLE t AS SELECT i a, 'text ' || i b, i / 3 c FROM range(150000) x(i)", "CREATE TABLE u AS SELECT i FROM range(100000) x(i)", "CREATE TABLE keep AS SELECT i, md5(i::varchar) h FROM range(50000) x(i)"])
    now, v = at("now.duckdb"), [theirs(db, STATE, ro=True)]
    shutil.copy(db, now)
    for q in CHANGES:
        got = ours(now, [q])
        check(not str(got[0]).startswith("!"), q, got)
        v.append(theirs(now, STATE, ro=True))
    check(len(set(map(str, v))) == len(v), "each change does something")
    return db, now, v


def settled(db, v, least, what):
    """The file is in one of these states, and not in one before `least`. DuckDB can change it, and so can we."""
    try: got = theirs(db, STATE, ro=True)
    except duckdb.Error as e: return fail(what, e)
    if not check(got in v and v.index(got) >= least, what, f"at least {least}, it is {v.index(got) if got in v else got}"): return None
    return v.index(got)


def test_killed():
    """The program ends at any moment."""
    db, now, v = stages()
    r = random.Random(SEED)
    text = "\n;;\n".join([f"ATTACH '{now}' AS f (READ_WRITE)"] + CHANGES).encode()
    t = time.time()
    shutil.copy(db, now)
    subprocess.run([DESK, "sql", "files"], input=text, capture_output=True)
    t = time.time() - t
    seen = {}
    for i in range(TIMES):
        shutil.copy(db, now)
        with open(at("said"), "w+b") as out:
            p = subprocess.Popen([DESK, "sql", "files"], stdin=subprocess.PIPE, stdout=out)
            p.stdin.write(text)
            p.stdin.close()
            time.sleep(r.random() * t)
            p.send_signal(signal.SIGKILL)
            p.wait()
            out.seek(0)
            done = max(out.read().count(b";;\n") - 1, 0)
        k = settled(now, v, done, f"killed {i}")
        if k is None: break
        seen[k] = seen.get(k, 0) + 1
        # And all goes on from there.
        if i % 8 == 0 and k < len(CHANGES):
            check(ours(now, CHANGES[k:]) and settled(now, v, len(v) - 1, f"killed {i}, and the rest of it") is not None, "goes on")
            c = duckdb.connect(now)
            c.execute("SET debug_verify_blocks = true; CREATE TABLE zz AS FROM t; FORCE CHECKPOINT")
            c.close()
    print(f"  killed {TIMES} times within {t:.2f} s; states found after n changes: {dict(sorted(seen.items()))}")


def test_full():
    """No room is left on the disk, or a file cannot grow."""
    db, now, v = stages()
    size = os.path.getsize(db)
    def small(n):
        def f():
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (n, n))
        return f
    def ends(what, **more):
        got = ours(now, CHANGES, **more)
        done = 0
        while done < len(got) and not str(got[done]).startswith("!"): done += 1
        # Later changes can go well when one did not, so only what comes first tells the state. The table that nobody touches is always there.
        first = ours(now, ["SELECT count(*) FROM f.keep"], "")
        try: state = theirs(now, STATE, ro=True)
        except duckdb.Error as e: return fail(what, got, e)
        check(first == [[[50000]]], what, first)
        check(state[1] == v[0][1], what, state)
        check(done < len(CHANGES) or state == v[-1], what, got, state)
        return got
    some = 0
    for i in range(12):
        shutil.copy(db, now)
        got = ends(f"a file with {size} bytes can grow by {i * 300000}", preexec_fn=small(size + i * 300000))
        some += any(str(x).startswith("!") for x in got or [])
        # One change that does not fit: all is as it was.
        shutil.copy(db, now)
        one = ours(now, CHANGES[1:2], preexec_fn=small(size + i * 100000))
        check(theirs(now, STATE, ro=True)[0] == (v[0][0] if str(one[0]).startswith("!") else theirs(now, STATE, ro=True)[0]) , f"one change, {i}", one)
        if str(one[0]).startswith("!"): check(theirs(now, STATE, ro=True) == v[0] and os.path.getsize(now) == size, f"nothing is left of a change that failed, {i}", one, os.path.getsize(now), size)
    check(some > 3, "some of them had too little room", some)
    # The same on a disk that is full.
    disk = at("disk")
    os.mkdir(disk)
    if subprocess.run(["mount", "-t", "tmpfs", "-o", f"size={size + 1_000_000}", "tmpfs", disk], capture_output=True).returncode: return print("  no small disk here")
    try:
        was, now = now, os.path.join(disk, "x.duckdb")
        for i in range(8):
            shutil.copy(db, now)
            with open(os.path.join(disk, "fill"), "wb") as f:
                try: f.write(b"x" * i * 140000)
                except OSError: pass
            ends(f"a disk with {1_000_000 - i * 140000} bytes left")
            os.remove(os.path.join(disk, "fill"))
    finally: subprocess.run(["umount", disk])


def main():
    tests = {f"turns{i}": (lambda i=i: turns(i)) for i in range(SEED, SEED + int(SET.get("seeds", 12)))}
    tests.update({k: v for k, v in globals().items() if k.startswith("test_")})
    try:
        for name, f in tests.items():
            if ONLY not in name: continue
            was = bad
            try: f()
            except Exception as e: fail(name, type(e).__name__, e)
            print(f"{'ok' if bad == was else 'FAIL'} {name}", flush=True)
    finally: shutil.rmtree(DIR, ignore_errors=True)
    sys.exit(1 if bad else 0)


main()
