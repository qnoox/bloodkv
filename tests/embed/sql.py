#!/usr/bin/env python3
"""SQL in the C library, from Python: the same answers as the server's, and the values of Python."""
import datetime as dt, decimal, os, subprocess, sys, tempfile, threading, time, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "../../examples/embed"), os.path.join(HERE, "../behave"), os.path.join(HERE, "..")]
import deep
from rig import Server, eq, main
from bloodkv import BloodKV, Error

D = decimal.Decimal


def folder(): return tempfile.mkdtemp(prefix="bloodkv-test-")


def objects(f, *parts):
    try: f()
    except Error as e:
        for p in parts: assert p in str(e), (p, str(e))
        return str(e)
    raise AssertionError("no objection")


FILL = [["HSET", "user:1", "name", "Ana", "age", 31, "land", "de"], ["HSET", "user:2", "name", "Bo", "age", 25], ["HSET", "user:3", "name", "Cy", "age", 40, "land", "fr"],
        ["JSON.SET", "order:1", "$", '{"id":1,"to":"user:1","lines":[{"what":"pen","n":2},{"what":"ink","n":1}],"paid":true}'], ["JSON.SET", "order:2", "$", '{"id":2,"to":"user:3","lines":[],"paid":false}'],
        ["ZADD", "scores", 3.5, "ann", -1, "bob", 1e300, "cy"], ["RPUSH", "jobs", "a", "b", "c"], ["SADD", "tags", "x", "y"], ["XADD", "events", "5-1", "kind", "in", "n", 1], ["XADD", "events", "6-0", "kind", "out", "n", 2],
        ["SET", "page:1", "hello"], ["SET", b"page:\xff", b"\x00\x01"], ["TS.CREATE", "temp:a"], ["TS.ADD", "temp:a", 1000, 21.5], ["TS.ADD", "temp:a", 2000, 22]]

QUESTIONS = r'''
SELECT * FROM hashes('user:*') ORDER BY key
SELECT key, type, items FROM keys() ORDER BY key
SELECT type, count(*) AS n FROM keys('*') GROUP BY ALL ORDER BY ALL
SELECT key, field, value FROM fields('user:*') ORDER BY ALL
SELECT * FROM json('order:*') ORDER BY key
SELECT o.id, u.name, l.what FROM json('order:*') o JOIN hashes('user:*') u ON u.key = o."to", unnest(o.lines) AS t(l) ORDER BY ALL
SELECT * FROM zset('scores')
SELECT * FROM list('jobs')
SELECT * FROM set('tags') ORDER BY ALL
SELECT * FROM stream('events')
SELECT * FROM series('temp:*') ORDER BY ALL
SELECT * FROM strings('page:1')
SELECT * FROM hashes('nobody:*')
SELECT count(*) FROM hashes('user:*', db = 1)
SELECT * FROM hashes('user:*', all_varchar = true) ORDER BY key
SELECT 1, 'é', NULL, 1.5, 2.50::DECIMAL(9,2), 170141183460469231731687303715884105727, 18446744073709551615::UBIGINT, true
SELECT 'NaN'::DOUBLE, 'inf'::DOUBLE, '-inf'::FLOAT, 0.1, 1e300, -0.0::DOUBLE
SELECT DATE '2026-01-31', TIMESTAMP '2026-01-31 12:00:00.5', TIMESTAMPTZ '2026-01-31 12:00:00+02', TIME '01:02:03', INTERVAL '1 month 2 days 3 seconds', 'infinity'::DATE
SELECT [1, NULL, 3], {'a': 1, 'b c': [DATE '2020-01-01']}, MAP {'k': 1.5}, 'ab\xFF'::BLOB, '{"x": [1]}'::JSON, uuid() IS NULL, '101'::BIT, 'x'::ENUM('x', 'y')
SELECT '\r\n$5\r\n' AS "a ""name"""
SELECT 1 AS n, 2 AS n
SELECT * FROM range(100000) t(i) ORDER BY i DESC LIMIT 5
SELECT i, i % 7 AS k, 'row ' || i AS t FROM range(20000) t(i)
SELECT count(*), sum(i) FROM range(3000000) t(i)
SELECT 1; SELECT 2 AS last
SET TimeZone = 'Europe/Berlin'; SELECT TIMESTAMPTZ '2026-07-01 12:00:00+00'::VARCHAR
SELECT * FROM 'a.csv'
SELECT name, count(*) FROM 'a.csv' JOIN hashes('user:*') USING (name) GROUP BY ALL
COPY (SELECT * FROM 'a.csv') TO 'b.parquet'
SELECT * FROM 'b.parquet'
SELECT * FROM 'missing.csv'
SELECT * FROM '../outside.csv'
CREATE TABLE sales (day DATE, land TEXT, amount DOUBLE DEFAULT 1)
CREATE TABLE sales (day DATE)
INSERT INTO sales VALUES ('2026-01-01', 'de', 12.5), ('2026-01-02', 'fr', NULL)
INSERT INTO sales (day, land) SELECT DATE '2026-02-01' + i::INTEGER, 'x' || i FROM range(1000) t(i)
UPDATE sales SET land = upper(land) WHERE day < '2026-02-01'
DELETE FROM sales WHERE land = 'x5' RETURNING *
SELECT land, sum(amount) FROM sales GROUP BY land ORDER BY land LIMIT 5
SELECT name, rows, columns FROM tables() ORDER BY ALL
SHOW TABLES
DESCRIBE sales
ALTER TABLE sales ADD COLUMN note TEXT
MERGE INTO sales USING (SELECT DATE '2026-01-01' AS day) s USING (day) WHEN MATCHED THEN UPDATE SET note = 'first'
SELECT * FROM sales WHERE note IS NOT NULL
COPY (SELECT name, age FROM hashes('user:*')) TO hashes('person:{name}') (EX 3600)
SELECT * FROM hashes('person:*') ORDER BY key
COPY (SELECT 1 AS v) TO list('scores')
CREATE TABLE scores (a INT)
BEGIN; SELECT count(*) FROM sales; COMMIT
BEGIN; INSERT INTO sales (land) VALUES ('no'); COMMIT
CREATE TEMP TABLE t AS SELECT 1 AS x; INSERT INTO t VALUES (2); SELECT sum(x) FROM t
DROP TABLE sales
SELECT * FROM sales
SELEC 1
SELECT nope FROM hashes('user:*')
SELECT 1 / 'x'
SELECT 'x'::INT
SELECT ?
SELECT * FROM 'https://example.com/a.csv'
SELECT * FROM 's3://bucket/a.csv'
SET temp_directory = ''; SET memory_limit = '1MB'; SELECT count(DISTINCT i) FROM range(1000000) t(i)
'''.strip().split("\n")

# Here a server says something else: where nothing is allowed, and how it could be.
OWN = ("'missing.csv'", "'../outside", "'https:", "'s3:")


def test_the_same_answers_as_the_server():
    d, f = folder(), folder()
    for x in (d, f): open(x + "/a.csv", "w").write("id,name\n1,Ana\n2,Bo\n")
    s = Server("--sql-dir", f, "--sql-write", "yes", "--appendonly", "yes"); c = s.conn(resp3=True)
    os.chdir(d)
    with BloodKV(folder()) as db:
        for x in FILL: c.call(*x)
        db.all(FILL)
        for q in QUESTIONS:
            q = q.replace("\\r\\n", "\r\n")
            c.send("SQL", q); mine, theirs = db._ask(q.encode()), raw(c)
            if any(x in q for x in OWN): eq((mine[:1], theirs[:1]), (b"!", b"-")); continue
            # A line has no room for more than one, so there an error is all in one.
            if mine[:1] == b"!": mine, theirs = b"-" + b" ".join(mine.split(b"\n", 1)[1].split()), b" ".join(theirs.split())
            assert mine == theirs, "%s\n  library %r\n  server  %r" % (q, mine[:2000], theirs[:2000])
        # What the statements have made of the keys.
        c.call("HELLO", 2); eq(sorted(db("KEYS", "*")), sorted(c.call("KEYS", "*")))
        for k in db("KEYS", "person:*"): eq(db("HGETALL", k), c.call("HGETALL", k)); assert 3500 < db("TTL", k) <= 3600


def raw(c):
    """The bytes of one reply. Nothing else is on its way."""
    out = b""
    c.s.settimeout(10)
    while not whole(out): out += c.s.recv(1 << 20)
    return out


def whole(d):
    try: return end(d, 0) == len(d)
    except (IndexError, ValueError): return False


def end(d, at):
    e = d.index(b"\r\n", at); k = d[at:at + 1]; n = int(d[at + 1:e]) if k in b"$*%~!=" else 0; at = e + 2
    if k in b"$!=": return at + max(n, 0) + (2 if n >= 0 else 0)
    for _ in range(n * (2 if k == b"%" else 1)): at = end(d, at)
    if at > len(d): raise IndexError
    return at


def test_values():
    with BloodKV() as db:
        one = lambda q, *p: db.sql("SELECT " + q, p)[0][0]
        r = db.sql("SELECT 1::TINYINT a, 9007199254740993 b, 170141183460469231731687303715884105727 c, 2.50 d, 0.1::DOUBLE e, true f, NULL g, 'é' h, 'a\\xFF'::BLOB i")
        eq(tuple(r[0]), (1, 9007199254740993, 170141183460469231731687303715884105727, D("2.50"), 0.1, True, None, "é", b"a\xff"))
        eq(r.columns, list("abcdefghi")); eq(r.types[:5], ["TINYINT", "BIGINT", "HUGEINT", "DECIMAL(3,2)", "DOUBLE"])
        eq((r[0]["b"], r[0].keys()[:2], dict(r[0])["h"]), (9007199254740993, ["a", "b"], "é"))
        eq(one("DATE '2026-01-31'"), dt.date(2026, 1, 31)); eq(one("DATE 'infinity'"), "infinity"); eq(one("DATE '20260-01-01'"), "20260-01-01")
        eq(one("TIMESTAMP '2026-01-31 12:00:00.5'"), dt.datetime(2026, 1, 31, 12, 0, 0, 500000)); eq(one("TIMESTAMP '2026-01-31 12:00:00'"), dt.datetime(2026, 1, 31, 12))
        eq(one("TIMESTAMPTZ '2026-01-31 12:00:00.000001+02'"), dt.datetime(2026, 1, 31, 10, 0, 0, 1, dt.timezone.utc)); eq(one("'2026-01-31 12:00:00.123456789'::TIMESTAMP_NS"), dt.datetime(2026, 1, 31, 12, 0, 0, 123456))
        eq(one("TIME '01:02:03.25'"), dt.time(1, 2, 3, 250000)); eq(one("INTERVAL '-1 day 2 hours 0.5 seconds'"), dt.timedelta(days=-1, hours=2, seconds=0.5)); eq(one("INTERVAL '1 year 1 month'"), dt.timedelta(days=390))
        eq(one("INTERVAL '-90 minutes'"), dt.timedelta(minutes=-90))
        eq(one("'00000000-0000-0000-0000-000000000001'::UUID"), uuid.UUID(int=1)); eq(one("'{\"a\": [1, null]}'::JSON"), {"a": [1, None]})
        eq(one("[[1, NULL], NULL, []]"), [[1, None], None, []]); eq(one("[1, 2]::INT[2]"), [1, 2]); eq(one("{'a': 1.5, 'b \"c\", d': [DATE '2020-01-01']}"), {"a": D("1.5"), 'b "c", d': [dt.date(2020, 1, 1)]})
        eq(one("MAP {'k': 1, 'm': NULL}"), {"k": 1, "m": None}); eq(one("MAP {[1]: 2}"), [([1], 2)]); eq(one("'x'::ENUM('x', 'it''s, (')"), "x"); eq(one("['x'::ENUM('x', ')')]"), ["x"]); eq(one("row(1, 'a')"), (1, "a"))
        eq(one("'1:2'::VARCHAR"), "1:2"); assert one("'NaN'::DOUBLE") != one("'NaN'::DOUBLE"); eq(one("'-inf'::DOUBLE"), float("-inf"))
        eq(db.sql("SELECT 1 WHERE false"), []); eq(db.sql(""), []); eq(db.sql("SELECT 1 AS n, 2 AS n")[0]["n"], 1)


def test_params():
    with BloodKV() as db:
        db.all(FILL)
        eq([r["name"] for r in db.sql("SELECT name FROM hashes('user:*') WHERE age > ? ORDER BY name", [30])], ["Ana", "Cy"])
        eq(db.sql("SELECT $x + $y, $x", {"x": 1, "y": 2})[0], (3, 1))
        for x in (1, -5, 1 << 62, (1 << 63) - 1, 1 << 100, -(1 << 63), 1.5, 1e300, float("inf"), True, None, "it's", "\r\n\x00", "", b"", b"a\x00\xff'\\", D("12.50"), D("-0.001"), D("1E+5"), dt.date(2026, 1, 31), dt.datetime(2026, 1, 31, 1, 2, 3, 4),
                  dt.datetime(2026, 1, 31, 1, 2, 3, 4, dt.timezone.utc), dt.time(1, 2, 3), dt.timedelta(days=-2, seconds=5, microseconds=7), uuid.uuid4(), [1, 2], [1, None, 3], ["a", "b"], [1.5, 2], [dt.date(2020, 1, 1)], [b"\xff"], [[1], [2, 3]], {"a": [1, None]}):
            back = db.sql("SELECT ?", [x])[0][0]
            eq(back, x)
        eq(db.sql("SELECT ?", [dt.datetime(2026, 1, 1, tzinfo=dt.timezone(dt.timedelta(hours=2)))])[0][0], dt.datetime(2025, 12, 31, 22, tzinfo=dt.timezone.utc))
        eq(db.sql("SELECT list_contains(?, 3)", [[1, 2, 3]])[0][0], True)
        eq(db.sql("SELECT count(*) FROM hashes('user:*') WHERE name IN (SELECT unnest(?))", [["Ana", "Bo", "nobody"]])[0][0], 2)
        objects(lambda: db.sql("SELECT ?"), "Invalid Input Error"); objects(lambda: db.sql("SELECT ? + ?", [1]))


def test_keys_and_changes():
    with BloodKV() as db:
        db.all(FILL)
        eq([tuple(r) for r in db.sql("SELECT * FROM zset('scores') ORDER BY score DESC")], [("scores", "cy", 1e300), ("scores", "ann", 3.5), ("scores", "bob", -1.0)])
        eq(db.sql("COPY (SELECT 'n' || i AS k, i AS v FROM range(3) t(i)) TO hashes('new:{k}')")[0]["Count"], 3); eq(db("HGET", "new:n2", "v"), b"2")
        db.sql("CREATE TABLE t (a INT, b TEXT)"); eq(db("TYPE", "t"), "table")
        for i in range(60): db.sql("INSERT INTO t VALUES (?, ?)", [i, "x%d" % i])
        eq(db.sql("SELECT count(*), sum(a), max(b) FROM t")[0], (60, 1770, "x9")); eq(len(db.sql("UPDATE t SET b = 'y' WHERE a < 10 RETURNING a")), 10)
        assert db("MEMORY", "USAGE", "t") < 20000  # small parts are put together
        # In another database, and in the one that is in use.
        db("SELECT", 3); eq(db.sql("SELECT count(*) FROM keys()")[0][0], 0); eq(db.sql("SELECT count(*) FROM keys(db = 0)")[0][0], db.sql("SELECT count(*) FROM keys('*', db = 0)")[0][0])
        db.sql("CREATE TABLE here AS SELECT 1 AS x"); eq(db("KEYS", "*"), [b"here"]); db("SELECT", 0); eq(db.sql("FROM tables('here', db = 3)")[0][0], 1)
        objects(lambda: db.sql("FROM keys(db = 99)"), "99")
        # Several statements see what the ones before have written.
        eq(db.sql("INSERT INTO t VALUES (1000, 'z'); SELECT max(a) FROM t")[0][0], 1000)
        objects(lambda: db.sql("CREATE TABLE t2 AS SELECT 1 AS x", readonly=True), "Permission Error"); eq(db("EXISTS", "t2"), 0); objects(lambda: db.sql("COPY (SELECT 1) TO list('l')", readonly=True)); eq(db.sql("SELECT count(*) FROM t", readonly=True)[0][0], 61)
        # Between MULTI and EXEC nobody else writes.
        db("MULTI"); eq(db.sql("SELECT count(*) FROM t")[0][0], 61); objects(lambda: db.sql("DELETE FROM t"), "TransactionContext Error"); db("PING"); eq(db("EXEC"), ["PONG"]); eq(db.sql("SELECT count(*) FROM t")[0][0], 61)


def test_the_past():
    d = folder()
    with BloodKV(d) as db:
        db("HSET", "u:1", "plan", "free"); db.sql("CREATE TABLE t AS SELECT 1 AS x"); time.sleep(0.02)
        then = dt.datetime.now(dt.timezone.utc); time.sleep(0.02)
        db("HSET", "u:1", "plan", "pro"); db.sql("INSERT INTO t VALUES (2)")
        q = "SELECT plan FROM hashes('u:*')"
        eq(db.sql(q)[0][0], "pro"); eq(db.sql(q, as_of=then)[0][0], "free"); eq(db.sql(q, as_of="-0s")[0][0], "pro"); eq(db.sql("SELECT count(*) FROM t", as_of=then)[0][0], 1)
        i = db("HISTORY", "u:1", "WITHIDS")[-1][0]; eq(db.sql(q, as_of=i)[0][0], "free"); eq(db.sql(q, as_of=i.decode())[0][0], "free")
        eq(db.sql("SELECT now.plan, was.plan FROM hashes('u:*') now JOIN hashes('u:*', as_of = ?) was USING (key)", ["%f" % then.timestamp()])[0], ("pro", "free"))
        eq(db.sql("SELECT count(*) FROM tables('t', as_of = '%f')" % then.timestamp())[0][0], 1)
        objects(lambda: db.sql(q, as_of="nonsense"), "a time is seconds since 1970"); objects(lambda: db.sql(q, as_of="2000-01-01T00:00:00Z")); objects(lambda: db.sql(q, as_of=dt.datetime.now() + dt.timedelta(days=9)), "to come")
        eq(db.sql(q)[0][0], "pro")
    with BloodKV(d) as db: eq(db.sql(q, as_of=then)[0][0], "free"); eq(db.sql("SELECT count(*) FROM t")[0][0], 2)
    with Server(dir=d) as s: eq(s.conn(resp3=True).call("SQL", "SELECT x FROM t ORDER BY x")[b"rows"], [[1], [2]])
    with BloodKV() as db: db("SET", "a", 1); objects(lambda: db.sql("FROM strings('a')", as_of="-1s"), "the past is only kept in files")
    # A folder whose log began later than the data, and then was left for a while.
    with Server("--save", "") as s:
        c = s.conn(); at = []; on = lambda x: c.call("CONFIG", "SET", "appendonly", x); q = "SELECT count(*) FROM keys()"
        for i, f in enumerate([lambda: on("no"), lambda: on("yes"), lambda: on("no"), lambda: on("yes"), lambda: 0]): f(); time.sleep(0.3); c.call("SET", "k%d" % i, 1); time.sleep(0.05); at.append("%.3f" % time.time()); time.sleep(0.05)
        s.stop()
        with BloodKV(s.dir) as db:
            for t in "-9d", at[0], at[2]: since = objects(lambda: db.sql(q, as_of=t), "the log has a gap before that time: what was there is known from ").split(" from ")[1].split(" ")[0]; db.sql(q, as_of=since)
            eq([db.sql(q, as_of=t)[0][0] for t in (at[1], at[3], at[4], "-0s")], [2, 4, 5, 5])
        s.start()


def test_files():
    d = folder(); os.chdir(d)
    with BloodKV() as db:
        open("a.csv", "w").write("id,name\n1,Ana\n2,Bo\n")
        eq([tuple(r) for r in db.sql("SELECT * FROM 'a.csv'")], [(1, "Ana"), (2, "Bo")]); eq(db.sql("SELECT name FROM '%s/*.csv' WHERE id = ?" % d, [2])[0][0], "Bo")
        eq(db.sql("COPY 'a.csv' TO 'b.parquet'")[0][0], 2); eq(db.sql("COPY 'b.parquet' TO hashes('p:{id}')")[0][0], 2); eq(db("HGET", "p:1", "name"), b"Ana")
        e = objects(lambda: db.sql("SELECT * FROM 'none*.csv'"), "No files found"); assert "server" not in e, e; objects(lambda: db.sql("SELECT * FROM 'none.csv'"), "there is no such file")
        for q in ("FROM 'a.csv'", "COPY 'a.csv' TO 'c.csv'"): e = objects(lambda: db.sql(q, files=False), "Error"); assert "owner" not in e, e
        objects(lambda: db.sql("COPY 'a.csv' TO 'c.csv'", readonly=True)); eq(os.path.exists("c.csv"), False); eq(len(db.sql("FROM 'a.csv'", readonly=True)), 2)
        objects(lambda: db.sql("FROM 'https://example.com/a.csv'"), "no network"); objects(lambda: db.sql("FROM 's3://b/a.csv'"), "no network")


def test_objections():
    with BloodKV() as db:
        e = objects(lambda: db.sql("SELECT 1\nFROM nope"), "Catalog Error", "LINE 2: FROM nope"); eq(e.split("\n")[-1].index("^"), len("LINE 2: FROM ")); assert not e.startswith("ERR"), e
        objects(lambda: db.sql("SELEC 1"), "Parser Error", "LINE 1"); objects(lambda: db.sql("SELECT 'x'::INT"), "Conversion Error"); objects(lambda: db.sql('{"query": 1}'), '"query"'); objects(lambda: db.sql("SELECT 1; SELECT x"), "Binder Error")
        objects(lambda: db.sql("SELECT sum(length(x)) FROM (SELECT " + "(" * 5000 + "1" + ")" * 5000 + ")"))
        eq(db.sql("SELECT 1")[0][0], 1)
    objects(lambda: db.sql("SELECT 1"), "closed")


def test_limits():
    with BloodKV() as db:
        t = time.time(); objects(lambda: db.sql("SELECT count(*) FROM range(10000000) a(i), range(10000000) b(j) WHERE i * j % 7 = 3", timeout=0.3)); assert time.time() - t < 5
        objects(lambda: db.sql("SELECT count(DISTINCT i) FROM range(5000000) t(i)", memory=5_000_000), "Out of Memory Error")
        db.all([["SET", "k%d" % i, "x" * 1000] for i in range(5000)]); e = objects(lambda: db.sql("SELECT count(*) FROM strings()", memory=1_000_000), "Out of Memory Error"); eq(db.sql("SELECT count(*) FROM strings()")[0][0], 5000)
        # Somebody else may stop it.
        import bloodkv, ctypes
        lib = bloodkv._sql_next_to(db.lib._name); lib.bks_stop.argtypes = [ctypes.c_uint64]
        brake, n, q = ctypes.c_uint64(), ctypes.c_uint64(), b"SELECT count(*) FROM range(10000000) a(i), range(10000000) b(j) WHERE i * j % 7 = 3"
        ask = lib.bks_ask(q, len(q), brake); threading.Timer(0.3, lambda: lib.bks_stop(brake.value)).start(); t = time.time(); eq(lib.bks_step(ask, None, 0, n), 2); assert time.time() - t < 5
        eq((lib.bks_end(ask), lib.bks_end(ask), lib.bks_stop(brake.value), lib.bks_step(ask, None, 0, n), lib.bks_take(ask, None, 0)), (0, -1, -1, 0, -1))


def test_threads():
    d = folder(); bad = []
    with BloodKV(d) as db, BloodKV() as other:
        db.sql("CREATE TABLE t (who INT, i INT)"); other("SET", "a", 1)
        def work(who):
            try:
                for i in range(25):
                    db.sql("INSERT INTO t VALUES (?, ?)", [who, i]); db("INCR", "n")
                    eq(db.sql("SELECT count(*) FROM t WHERE who = ?", [who])[0][0], i + 1); eq(other.sql("SELECT value FROM strings('a')")[0][0], "1")
                    eq(db.sql("SELECT sum(x) FROM range(200000) t(x)")[0][0], 19999900000)
            except BaseException as e: bad.append(e)
        ts = [threading.Thread(target=work, args=(k,)) for k in range(8)]; [t.start() for t in ts]; [t.join() for t in ts]
        eq(bad, []); eq(db.sql("SELECT count(*), count(DISTINCT (who, i)) FROM t")[0], (200, 200)); eq(db("GET", "n"), b"200")
        # A database is free while a long question is on its way.
        t = threading.Thread(target=lambda: objects(lambda: db.sql("SELECT count(*) FROM range(10000000) a(i), range(10000000) b(j) WHERE i * j % 7 = 3", timeout=1))); t.start(); time.sleep(0.2)
        t0 = time.time(); db("INCR", "n"); assert time.time() - t0 < 0.5; assert t.is_alive(); t.join()


def test_deep_questions_on_a_small_stack():
    """The threads of some programs have little stack. What is too deep is refused, and never takes the program with it."""
    said = {}
    def work():
        with BloodKV() as db:
            for n in (100, 240, 480, 5000):
                for k, q in {"paren": "SELECT " + "(" * n + "1" + ")" * n, "sub": "SELECT * FROM " + "(SELECT * FROM " * n + "range(1)" + ")" * n, "add": "SELECT 0" + "+1" * n, "column": "SELECT max(i" + "+1" * n + ") FROM range(300000) t(i)",
                             "case": "SELECT " + "CASE WHEN true THEN " * n + "1" + " END" * n, "list": "SELECT " + "[" * n + "1" + "]" * n, "not": "SELECT " + "NOT " * n + "true", "json": "SELECT '" + "[" * n + "]" * n + "'::JSON"}.items():
                    try: said[k, n] = db.sql(q)[0][0]
                    except Error as e: said[k, n] = str(e).split(":")[0]
                said["with", n] = db.sql("WITH a0 AS (SELECT 1 AS x)" + "".join(f", a{k} AS (SELECT x + 1 AS x FROM a{k - 1})" for k in range(1, n)) + f" SELECT * FROM a{n - 1}")[0][0]
    was = threading.stack_size(512 << 10); t = threading.Thread(target=work); t.start(); threading.stack_size(was); t.join()
    eq((said["add", 240], said["add", 480], said["add", 5000], said["paren", 480], said["column", 240], said["not", 100], said["with", 5000]), (240, 480, "Parser Error", 1, 300239, True, 5000)); eq(len(said), 36)


def test_deep_in_every_shape():
    """Whatever a text can be deep in, from little to very much: it is answered, or refused in the same words as everywhere, and soon."""
    with BloodKV() as db:
        for k, (text, rows) in deep.SHAPES.items():
            for n in (20, 130, 1000):
                t = time.time()
                try: r = [list(x) for x in db.sql(text(n))]
                except Error as e: r = str(e)
                assert time.time() - t < 30, (k, n)
                if isinstance(r, str): assert n > 20 and "Max expression depth limit of " in r, (k, n, r[:300])
                elif rows: eq(r, rows(n))
        eq([list(x) for x in db.sql(deep.DOUBLING["conditions"])], [[1 << 27], [1 << 28]])
        for k, q in deep.DOUBLING.items():
            if k != "conditions": objects(lambda: db.sql(q), "Max expression depth limit of 1000 exceeded")
        # Planning is over when the time is.
        t = time.time(); objects(lambda: db.sql(deep.SHAPES["side by side"][0](4000), timeout=1), "takes longer than it may"); assert time.time() - t < 10
        eq(db.sql("SELECT 1")[0][0], 1)


def test_a_child_can_ask():
    if os.name == "nt": return  # which has no fork
    code = "import sys, os; sys.path.insert(0, %r); from bloodkv import BloodKV\ndb = BloodKV(); q = 'SELECT sum(x) FROM range(3000000) t(x)'; assert db.sql(q)[0][0] == 4499998500000\np = os.fork()\nif p == 0: os._exit(0 if BloodKV().sql(q)[0][0] == 4499998500000 else 1)\nassert os.waitpid(p, 0)[1] == 0; print('good')" % os.path.join(HERE, "../../examples/embed")
    r = subprocess.run([sys.executable, "-W", "ignore", "-c", code], capture_output=True, text=True, timeout=60); eq((r.stdout, r.stderr), ("good\n", ""))


def test_nonsense():
    import bloodkv, ctypes, random
    with BloodKV() as db:
        db.all(FILL); db.sql("CREATE TABLE t AS SELECT 1 AS x"); lib, rest = bloodkv._sql_next_to(db.lib._name), ctypes.c_uint64()
        serve = lambda e: (db.lib.bkv_serve(db.db, e, len(e), None, 0, rest), db._take(rest.value))[1]
        n, brake = ctypes.c_uint64(), ctypes.c_uint64()
        def begin(q):
            ask = lib.bks_ask(q, len(q), brake); eq(lib.bks_step(ask, None, 0, n), 1); b = ctypes.create_string_buffer(n.value); lib.bks_take(ask, b, n.value); return ask, b.raw
        ask, errand = begin(b"SELECT * FROM hashes('user:*') u, t, tables()"); lib.bks_end(ask); good = serve(errand); eq(good[:1], b"+"); r = random.Random(1)
        for i in range(3000):
            b = bytearray(errand); [b.__setitem__(r.randrange(len(b)), r.randrange(256)) for _ in range(r.randrange(1, 4))]; b = bytes(b[:r.randrange(1, len(b) + 1)]); assert serve(b)[:1] in (b"+", b"-"), b
            ask, _ = begin(b"SELECT * FROM hashes('user:*') u, t, tables()"); b = bytearray(good); [b.__setitem__(r.randrange(len(b)), r.randrange(256)) for _ in range(r.randrange(0, 4))]; b = bytes(b[:r.randrange(0, len(b) + 1)])
            # Only the other library speaks to it. What makes no sense it may refuse without a word, and nothing else happens.
            lib.bks_step(ask, b, len(b), n); lib.bks_end(ask)
        eq(db.sql("SELECT count(*) FROM t")[0][0], 1)


main(globals())
