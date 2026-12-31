#!/usr/bin/env python3
"""Tables that are keys: everything SQL does with them, everything that keys do, and many who change one at the same time."""
import base64, json, os, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
from rig import Conn, Err, Server, eq, fails, main, until

BIN = sys.argv[1] if len(sys.argv) > 1 else None


def text(x):
    return x.decode() if isinstance(x, bytes) else [text(y) for y in x] if isinstance(x, list) else x


def table(r):
    if isinstance(r, Err): raise AssertionError(str(r))
    m = r if isinstance(r, dict) else dict(zip(r[::2], r[1::2]))
    return text(m[b"rows"])


def ask(c, q, *params): return table(c.call("SQL", q, *params))


def seal(d):
    """The checksum behind what DUMP gives."""
    c = 0
    for b in d:
        c ^= b
        for _ in range(8): c = (c >> 1) ^ (0x95ac9329ac4bc9b5 if c & 1 else 0)
    return d + c.to_bytes(8, "little")


def safe(c): eq(c.call("WAITAOF", 1, 0, 5000)[0], 1)


def bad(c, q, start="ERR "): fails(c.call("SQL", q), start)


def tool(port, *args, bad=False, cwd=None, input=None):
    p = subprocess.run([os.path.abspath(BIN), "sql", "--csv", "-p", str(port), *args], capture_output=True, text=True, timeout=60, cwd=cwd, input=input)
    if (p.returncode != 0) != bad: raise AssertionError("%r: %d %r %r" % (args, p.returncode, p.stdout, p.stderr))
    return p.stderr if bad else p.stdout


SALES = "CREATE TABLE sales (day DATE, land TEXT, amount DOUBLE)"
THREE = "INSERT INTO sales VALUES ('2026-01-01', 'de', 1.5), ('2026-01-02', 'fr', 2.5), ('2026-01-03', 'de', NULL)"


def test_statements():
    with Server() as s:
        c = s.conn(True)
        ask(c, SALES)
        eq(c.call("TYPE", "sales"), "table"); eq(c.call("OBJECT", "ENCODING", "sales"), b"columns")
        eq(ask(c, "SELECT * FROM sales"), [])
        eq(ask(c, THREE), [[3]])
        eq(ask(c, "SELECT land, sum(amount), count(*) FROM sales GROUP BY land ORDER BY land"), [["de", 1.5, 2], ["fr", 2.5, 1]])
        eq(ask(c, "SELECT day FROM main.sales WHERE amount > 2"), [["2026-01-02"]])
        bad(c, SALES, "ERR Catalog Error"); ask(c, SALES.replace("TABLE", "TABLE IF NOT EXISTS"))
        eq(ask(c, "INSERT INTO sales (land) VALUES ('se') RETURNING land, amount"), [["se", None]])
        eq(ask(c, "UPDATE sales SET amount = amount * 2, land = upper(land) WHERE land = 'de'"), [[2]])
        eq(ask(c, "SELECT land, amount FROM sales ORDER BY land, amount"), [["DE", 3], ["DE", None], ["fr", 2.5], ["se", None]])
        eq(ask(c, "UPDATE sales SET amount = 0 WHERE amount IS NULL RETURNING land"), [["DE"], ["se"]])
        eq(ask(c, "DELETE FROM sales WHERE land = 'fr' RETURNING amount"), [[2.5]])
        eq(ask(c, "DELETE FROM sales WHERE land = 'nobody'"), [[0]])
        eq(ask(c, "SELECT count(*) FROM sales"), [[3]])
        ask(c, "ALTER TABLE sales ADD COLUMN note TEXT"); eq(ask(c, "SELECT note FROM sales LIMIT 1"), [[None]])
        ask(c, "ALTER TABLE sales ADD COLUMN n INTEGER DEFAULT 7"); eq(ask(c, "SELECT sum(n)::INT FROM sales"), [[21]])
        ask(c, "INSERT INTO sales (land, note) VALUES ('it', 'x')"); eq(ask(c, "SELECT n, note FROM sales WHERE land = 'it'"), [[7, "x"]])
        ask(c, "ALTER TABLE sales RENAME COLUMN land TO country"); eq(ask(c, "SELECT count(DISTINCT country) FROM sales"), [[3]])
        bad(c, "SELECT land FROM sales", "ERR Binder Error")
        ask(c, "ALTER TABLE sales DROP COLUMN note"); eq([x[0] for x in ask(c, "DESCRIBE sales")], ["day", "country", "amount", "n"])
        # A new column with an old name has nothing of the old one.
        ask(c, "ALTER TABLE sales ADD COLUMN note TEXT"); eq(ask(c, "SELECT count(note) FROM sales"), [[0]])
        ask(c, "ALTER TABLE sales ALTER COLUMN n TYPE VARCHAR"); eq(ask(c, "SELECT DISTINCT n || '!' FROM sales"), [["7!"]])
        ask(c, "ALTER TABLE sales ALTER COLUMN n SET NOT NULL"); bad(c, "INSERT INTO sales (n) VALUES (NULL)", "ERR Constraint Error")
        bad(c, "ALTER TABLE sales ALTER COLUMN note SET NOT NULL", "ERR Constraint Error")
        ask(c, "ALTER TABLE sales ALTER COLUMN n DROP NOT NULL"); eq(ask(c, "INSERT INTO sales (n) VALUES (NULL)"), [[1]])
        ask(c, "ALTER TABLE sales RENAME TO turnover"); eq(c.call("TYPE", "sales"), "none"); eq(ask(c, "SELECT count(*) FROM turnover"), [[5]])
        ask(c, "CREATE TABLE t AS SELECT country, count(*) AS n FROM turnover GROUP BY ALL"); eq(ask(c, "SELECT sum(n)::INT FROM t"), [[5]])
        ask(c, "CREATE OR REPLACE TABLE t AS SELECT 1 AS a"); eq(ask(c, "FROM t"), [[1]])
        eq(ask(c, "INSERT INTO t SELECT a + 1 FROM t"), [[1]]); eq(ask(c, "SELECT a FROM t ORDER BY a"), [[1], [2]])
        ask(c, "TRUNCATE t"); eq(ask(c, "SELECT count(*) FROM t"), [[0]]); eq(c.call("EXISTS", "t"), 1)
        ask(c, "MERGE INTO t USING (SELECT 5 AS a) s ON t.a = s.a WHEN MATCHED THEN DELETE WHEN NOT MATCHED THEN INSERT VALUES (s.a)"); eq(ask(c, "FROM t"), [[5]])
        ask(c, "MERGE INTO t USING (SELECT 5 AS a UNION ALL SELECT 6) s ON t.a = s.a WHEN MATCHED THEN UPDATE SET a = 50 WHEN NOT MATCHED THEN INSERT VALUES (s.a)"); eq(ask(c, "FROM t ORDER BY a"), [[6], [50]])
        eq([x[0] for x in ask(c, "SHOW TABLES")], ["t", "turnover"])
        eq(ask(c, "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 't'"), [["a", "INTEGER"]])
        eq(ask(c, "SELECT column_name, count FROM (SUMMARIZE t)"), [["a", 2]])
        ask(c, "DROP TABLE t"); eq(c.call("EXISTS", "t"), 0); bad(c, "DROP TABLE t", "ERR Catalog Error"); ask(c, "DROP TABLE IF EXISTS t")
        # Several statements in one text, each a change of its own.
        eq(ask(c, "CREATE TABLE \"my table\" (a INT); INSERT INTO \"my table\" VALUES (1), (2); SELECT sum(a)::INT FROM \"my table\""), [[3]])
        # A temporary one is gone with the question.
        eq(ask(c, "CREATE TEMP TABLE x (a INT); INSERT INTO x VALUES (1); SELECT * FROM x"), [[1]]); eq(c.call("EXISTS", "x"), 0)


def test_rules():
    with Server() as s:
        c = s.conn(True)
        ask(c, "CREATE TABLE r (a INT NOT NULL, b INT DEFAULT 5 CHECK (b > 0), c INT AS (a + b))")
        ask(c, "INSERT INTO r (a) VALUES (1)"); eq(ask(c, "FROM r"), [[1, 5, 6]])
        bad(c, "INSERT INTO r (b) VALUES (1)", "ERR Constraint Error"); bad(c, "INSERT INTO r VALUES (1, 0)", "ERR Constraint Error")
        bad(c, "UPDATE r SET b = -1", "ERR Constraint Error"); eq(ask(c, "FROM r"), [[1, 5, 6]])
        ask(c, "UPDATE r SET a = 10"); eq(ask(c, "FROM r"), [[10, 5, 15]])
        for x in ("a INT PRIMARY KEY", "a INT UNIQUE", "a INT, UNIQUE (a)", "a INT REFERENCES r (a)"): bad(c, "CREATE TABLE k (%s)" % x)
        eq(c.call("EXISTS", "k"), 0)
        bad(c, "BEGIN; INSERT INTO r (a) VALUES (2); COMMIT"); eq(ask(c, "SELECT count(*) FROM r"), [[1]])
        c.call("SET", "s", 1); c.call("HSET", "h", "a", 1)
        r = c.call("SQL", "SELECT * FROM s"); assert "a string" in str(r), r
        r = c.call("SQL", "SELECT * FROM h"); assert "hashes('h')" in str(r), r
        bad(c, "CREATE TABLE s (a INT)"); eq(c.call("GET", "s"), b"1")
        bad(c, "CREATE OR REPLACE TABLE s (a INT)", "WRONGTYPE"); eq(c.call("GET", "s"), b"1")
        fails(c.call("GET", "r"), "WRONGTYPE"); fails(c.call("TABLE._CHANGE", "s", 1, "ADD", 0), "WRONGTYPE")
        r = c.call("SQL", "SELECT * FROM sale"); assert "does not exist" in str(r), r
        # A statement changes one table, and does it by itself.
        ask(c, "WITH x AS (SELECT 7 AS a) INSERT INTO r (a) SELECT a FROM x"); eq(ask(c, "SELECT count(*) FROM r"), [[2]])
        bad(c, "WITH x AS (DELETE FROM r RETURNING *) SELECT * FROM x", "ERR Not implemented Error")
        bad(c, "CREATE TEMP TABLE q AS SELECT 8 AS a; WITH x AS (DELETE FROM q RETURNING *) INSERT INTO r (a) SELECT a FROM x", "ERR Not implemented Error")
        eq(ask(c, "CREATE TEMP TABLE q AS SELECT 8 AS a; WITH x AS (DELETE FROM q RETURNING *) SELECT a FROM x"), [[8]])
        ask(c, "CREATE TEMP TABLE q AS SELECT 8 AS a; DELETE FROM q; INSERT INTO q VALUES (9); DELETE FROM r WHERE a = 7; UPDATE r SET b = (SELECT max(a) FROM q)"); eq(ask(c, "FROM r"), [[10, 9, 19]])
        # Half a statement leaves nothing behind.
        bad(c, "INSERT INTO r (a) SELECT CASE WHEN i < 9000 THEN i ELSE error('no')::INT END FROM range(10000) t(i)"); eq(ask(c, "SELECT count(*) FROM r"), [[1]])


TYPES = {
    "b BOOLEAN": "i % 2 = 0", "t1 TINYINT": "i % 100", "t2 SMALLINT": "-i % 30000", "t4 INTEGER": "i * 7", "t8 BIGINT": "i * 10000000000", "u1 UTINYINT": "i % 200", "u8 UBIGINT": "18446744073709551615 - i",
    "h HUGEINT": "i * 100000000000000000000", "uh UHUGEINT": "i * 100000000000000000001", "f4 FLOAT": "i / 4", "f8 DOUBLE": "i / 7", "d DECIMAL(12,3)": "i / 8", "dd DECIMAL(38,10)": "i * 12345678901234567890", "v VARCHAR": "'Grüße ' || i", "x BLOB": "'\\xFF\\x00'::BLOB",
    "da DATE": "DATE '2026-01-01' + i::INT % 1000", "ti TIME": "TIME '01:02:03.5'", "ts TIMESTAMP": "TIMESTAMP '2026-01-01 00:00:00.123456' + INTERVAL (i) SECOND", "tz TIMESTAMPTZ": "TIMESTAMPTZ '2026-01-01 00:00:00+02'", "tn TIMESTAMP_NS": "TIMESTAMP_NS '2026-01-01 00:00:00.123456789'",
    "tm TIMESTAMP_MS": "TIMESTAMP_MS '2026-01-01 00:00:00.123'", "iv INTERVAL": "INTERVAL (i) HOUR", "u UUID": "'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11'", "j JSON": "'{\"a\":1}'", "l INTEGER[]": "[i, NULL, i + 1]", "a INTEGER[2]": "[i, 1]", "st STRUCT(a INT, b VARCHAR)": "{'a': i, 'b': 'x'}",
    "m MAP(VARCHAR, INT)": "MAP {'k': i}", "bi BIT": "'0101'", "e ENUM('red', 'blue')": "CASE WHEN i % 2 = 0 THEN 'red' ELSE 'blue' END", "ll VARCHAR[][]": "[['a'], [], NULL]",
}


def test_types():
    """There and back, few rows and many, after a restart as well."""
    with Server("--appendonly", "yes") as s:
        c = s.conn(True)
        for n in (3, 40000):
            for k, (t, e) in enumerate(TYPES.items()):
                if n > 3 and k % 3: continue
                name = t.split()[0]
                ask(c, "CREATE OR REPLACE TABLE x (i BIGINT, %s)" % t)
                eq(ask(c, "INSERT INTO x SELECT i, CASE WHEN i %% 10 <> 3 THEN %s END FROM range(%d) r(i)" % (e, n)), [[n]])
                want = ask(c, "SELECT count(*), sum(hash(i, CASE WHEN i %% 10 <> 3 THEN (%s)::%s END)::VARCHAR::HUGEINT)::VARCHAR FROM range(%d) r(i)" % (e, t.split(" ", 1)[1], n))
                eq(ask(c, "SELECT count(*), sum(hash(i, %s)::VARCHAR::HUGEINT)::VARCHAR FROM x" % name), want)
                c.call("RENAME", "x", "keep:%d:%d" % (n, k))
        all_of = lambda: [ask(c, 'SELECT count(*), max(COLUMNS(*))::VARCHAR FROM "%s"' % x) for x in sorted(text(c.call("KEYS", "keep:3:*")))]
        was = all_of()
        safe(c); s.kill(); s.start(); c = s.conn(True)
        eq(all_of(), was)


def test_as_keys():
    with Server("--appendonly", "yes") as s:
        c = s.conn(True)
        ask(c, SALES); ask(c, THREE)
        eq(c.call("COPY", "sales", "twin"), 1); ask(c, "DELETE FROM twin WHERE land = 'fr'")
        eq(ask(c, "SELECT (SELECT count(*) FROM sales), (SELECT count(*) FROM twin)"), [[3, 2]])
        c.call("RENAME", "twin", "other"); eq(ask(c, "SELECT count(*) FROM other"), [[2]])
        eq(sorted(text(c.call("SCAN", 0, "TYPE", "table", "COUNT", 1000)[1])), ["other", "sales"])
        assert c.call("MEMORY", "USAGE", "sales") > 100
        d = c.call("DUMP", "sales"); eq(c.call("RESTORE", "back", 0, d), "OK"); eq(ask(c, "SELECT * FROM back ORDER BY day"), ask(c, "SELECT * FROM sales ORDER BY day"))
        eq(c.call("DEL", "back", "other"), 2)
        c.call("PEXPIRE", "sales", 60000); assert 0 < c.call("PTTL", "sales") <= 60000
        ask(c, "INSERT INTO sales (land) VALUES ('no')"); assert 0 < c.call("PTTL", "sales") <= 60000
        ask(c, "CREATE TABLE soon AS SELECT 1 AS a"); c.call("PEXPIRE", "soon", 30); until(lambda: c.call("EXISTS", "soon") == 0); bad(c, "FROM soon", "ERR Catalog Error")
        # What was, and what has happened.
        c.call("PERSIST", "sales"); time.sleep(0.05); t = '%.3f' % time.time(); time.sleep(0.05)
        ask(c, "DELETE FROM sales"); eq(ask(c, "SELECT count(*) FROM sales"), [[0]])
        eq(ask(c, json.dumps({"query": "SELECT count(*) FROM sales", "as_of": t})), [[4]])
        eq(table(c.call("ASOF", t, "SQL", "SELECT count(*) FROM sales")), [[4]])
        eq(table(c.call("ASOF", t, "sql", "SELECT count(*) FROM keys() WHERE key = $1", "sales")), [[1]])
        fails(c.call("ASOF", t, "SQL", "DELETE FROM sales"), "ERR Permission Error")
        fails(c.call("ASOF", "soon", "SQL", "SELECT 1"), "ERR")
        fails(c.call("ASOF", t, "SQL"), "ERR")
        eq(ask(c, "SELECT (SELECT count(*) FROM tables('sales', as_of := '%s')), (SELECT count(*) FROM sales)" % t), [[4, 0]])
        h = c.call("HISTORY", "sales"); assert len(h) >= 4, h
        eq(c.call("REVERT", "sales", t), "OK"); eq(ask(c, "SELECT count(*) FROM sales"), [[4]])
        # A database of its own.
        c.call("SELECT", 1); bad(c, "FROM sales", "ERR Catalog Error"); eq(ask(c, "SELECT count(*) FROM tables('sales', db := 0)"), [[4]])
        ask(c, "CREATE TABLE one (a INT)"); c.call("SELECT", 0); eq([x[0] for x in ask(c, "SHOW TABLES")], ["sales"])
        c.call("CONFIG", "SET", "notify-keyspace-events", "KEA"); w = s.conn(True); w.call("SUBSCRIBE", "__keyspace@0__:sales")
        ask(c, "INSERT INTO sales (land) VALUES ('x')"); eq(w.read()[2], b"table.change")
        # The log is written anew, and more comes behind it.
        c.call("BGREWRITEAOF"); ask(c, "INSERT INTO sales (land) VALUES ('y')"); time.sleep(0.3)
        n = ask(c, "SELECT count(*), max(land) FROM sales")
        safe(c); s.kill(); s.start(); c = s.conn(True); eq(ask(c, "SELECT count(*), max(land) FROM sales"), n)
        s.stop(); s.start(); c = s.conn(True); eq(ask(c, "SELECT count(*), max(land) FROM sales"), n)


def test_encrypted():
    """Snapshot, log and history on disk say nothing, and bring back everything."""
    def kept(*args):
        with Server("--appendonly", "yes", *args) as s:
            c = s.conn(True); ask(c, "CREATE TABLE a (n INT, word TEXT DEFAULT 'quicksilver')"); ask(c, "INSERT INTO a (n) VALUES (1), (2)")
            ask(c, "CREATE TABLE b AS SELECT i AS n, CASE WHEN i = 77 THEN 'quicksilver' END AS word FROM range(50000) r(i)")
            eq(c.call("SAVE"), "OK"); ask(c, "INSERT INTO a (n) VALUES (3)"); ask(c, "UPDATE b SET word = 'quicksilver' WHERE n = 49999"); d = c.call("DUMP", "a")
            safe(c); s.kill(); s.start(); c = s.conn(True)
            eq(ask(c, "SELECT (SELECT count(*) FROM a), count(*), sum(n)::BIGINT, list(n) FILTER (word = 'quicksilver') FROM b"), [[3, 50000, 1249975000, [77, 49999]]])
            eq(c.call("RESTORE", "c", 0, d), "OK"); eq(ask(c, "SELECT * FROM c EXCEPT SELECT * FROM a"), [])
            s.stop(); found = 0
            for at, _, files in os.walk(s.dir):
                for f in files: found += open(os.path.join(at, f), "rb").read().count(b"quicksilver")
            s.start(); eq(ask(s.conn(True), "SELECT count(*) FROM b"), [[50000]])
            return found
    f = os.path.join(tempfile.mkdtemp(prefix="bloodkv-test-"), "key"); open(f, "w").write("5f" * 32 + "\n"); os.chmod(f, 0o600)
    assert kept() > 0; eq(kept("--encryption-key-file", f), 0)


def test_many_at_once():
    """No row gets lost, nobody sees half a statement."""
    with Server("--appendonly", "yes") as s:
        c = s.conn(True); ask(c, "CREATE TABLE t (who INT, n INT, k INT DEFAULT 0)")
        wrong, stop = [], []

        def adds(who):
            x = s.conn(True, 60)
            for n in range(40):
                r = x.call("SQL", "INSERT INTO t (who, n) SELECT %d, %d FROM range(5)" % (who, n))
                if isinstance(r, Err): wrong.append(str(r))

        def counts():
            x = s.conn(True, 60); was = 0
            while not stop:
                a, b = ask(x, "SELECT count(*), count(*) FILTER (who = 0) FROM t")[0]
                if a % 5 or a < was: wrong.append((a, was))
                was = a

        def changes():
            x = s.conn(True, 60)
            for i in range(20):
                r = x.call("SQL", "UPDATE t SET k = k + 1 WHERE who < 4")
                if isinstance(r, Err) and "Conflict" not in str(r): wrong.append(str(r))
                a = ask(x, "SELECT count(*) FROM (SELECT who, n FROM t GROUP BY who, n HAVING min(k) <> max(k))")
                if a != [[0]]: wrong.append(a)

        w = [threading.Thread(target=adds, args=(i,)) for i in range(8)] + [threading.Thread(target=changes)]
        r = [threading.Thread(target=counts) for _ in range(2)]
        for x in w + r: x.start()
        for x in w: x.join()
        stop.append(1)
        for x in r: x.join()
        eq(wrong, []); eq(ask(c, "SELECT count(*), count(DISTINCT (who, n)) FROM t"), [[1600, 320]])
        n = ask(c, "SELECT sum(k)::INT, sum(who * n)::INT FROM t")
        safe(c); s.kill(); s.start(); c = s.conn(True); eq(ask(c, "SELECT sum(k)::INT, sum(who * n)::INT FROM t"), n)
        # The small parts have become few.
        v = s.conn(True)
        eq(ask(v, "SELECT count(*) FROM t"), [[1600]]); assert parts(c, "t") < 80, parts(c, "t")


def parts(c, name):
    """How many parts it has, from what a program elsewhere gets."""
    r = c.call("SQL", json.dumps({"tables": [{"name": "shape", "args": [name]}]}))
    return len(table(r[0])) - 1


def test_replica():
    with Server("--appendonly", "yes") as x, Server("--appendonly", "yes") as y:
        a, b = x.conn(True), y.conn(True)
        ask(a, SALES); ask(a, THREE)
        b.call("REPLICAOF", "127.0.0.1", str(x.port)); until(lambda: b.call("EXISTS", "sales") == 1, 20)
        eq(ask(b, "SELECT count(*) FROM sales"), [[3]])
        ask(a, "INSERT INTO sales SELECT '2026-02-01', 'x', i FROM range(50000) t(i)"); ask(a, "UPDATE sales SET land = 'y' WHERE amount = 7"); ask(a, "ALTER TABLE sales RENAME COLUMN land TO l")
        until(lambda: ask(b, "SELECT count(*) FROM sales") == [[50003]], 20)
        until(lambda: "l" in [r[0] for r in ask(b, "DESCRIBE sales")]); eq(ask(b, "SELECT count(*) FROM sales WHERE l = 'y'"), [[1]])
        bad(b, "INSERT INTO sales (l) VALUES ('z')", "READONLY"); eq(ask(b, "SELECT count(*) FROM sales"), [[50003]])


def test_rights():
    with Server() as s:
        c = s.conn(True); ask(c, SALES); ask(c, THREE); ask(c, "CREATE TABLE secret AS SELECT 42 AS a")
        c.call("ACL", "SETUSER", "reads", "on", ">p", "%R~sales", "+@read", "+sql")
        c.call("ACL", "SETUSER", "writes", "on", ">p", "~sales", "+@all")
        r = s.conn(True); r.call("AUTH", "reads", "p"); w = s.conn(True); w.call("AUTH", "writes", "p")
        eq(ask(r, "SELECT count(*) FROM sales"), [[3]]); eq([x[0] for x in ask(r, "SHOW TABLES")], ["sales"])
        for q in ("INSERT INTO sales (land) VALUES ('x')", "DELETE FROM sales", "UPDATE sales SET land = 'x'", "DROP TABLE sales", "TRUNCATE sales", "ALTER TABLE sales DROP COLUMN day", "ALTER TABLE sales RENAME TO x", "CREATE TABLE sales2 (a INT)"): assert isinstance(r.call("SQL", q), Err), q
        for u in (r, w):
            x = u.call("SQL", "SELECT * FROM secret"); assert "NOPERM" in str(x), x
            x = u.call("SQL", "SELECT * FROM not_there"); assert "NOPERM" in str(x), x
            assert isinstance(u.call("SQL", "CREATE TABLE more AS SELECT 1 AS a"), Err)
            assert isinstance(u.call("SQL", json.dumps({"tables": [{"name": "table", "args": ["secret"]}]})), Err)
        eq(ask(w, "INSERT INTO sales (land) VALUES ('x')"), [[1]])
        c.call("ACL", "SETUSER", "past", "on", ">p", "~*", "+asof", "+get"); p = s.conn(True); p.call("AUTH", "past", "p")
        assert "NOPERM" in str(p.call("ASOF", "-0s", "SQL", "SELECT 1")); c.call("ACL", "SETUSER", "reads", "+asof")
        eq(table(r.call("ASOF", "-0s", "SQL", "SELECT count(*) FROM sales")), [[4]]); assert "NOPERM" in str(r.call("ASOF", "-0s", "SQL", "SELECT * FROM secret"))
        for q in ("INSERT INTO sales (land) VALUES ('x')", "DROP TABLE sales", "CREATE TABLE n (a INT)"): assert "read here" in str(c.call("SQL", json.dumps({"query": q, "readonly": True})))
        assert "read here" in str(c.call("SQL", json.dumps({"commands": "KjEKJDQKUElORwo=", "readonly": True})))
        eq(ask(c, "SELECT count(*) FROM sales"), [[4]]); eq(c.call("EXISTS", "n", "more", "x", "sales2"), 0)


def test_memory_limit():
    with Server("--maxmemory", "60mb") as s:
        c = s.conn(True, 60); ask(c, "CREATE TABLE t (a DOUBLE)")
        for _ in range(60):
            r = c.call("SQL", "INSERT INTO t SELECT random() FROM range(200000)")
            if isinstance(r, Err): break
        assert isinstance(r, Err) and "maxmemory" in str(r), r
        n = ask(c, "SELECT count(*) FROM t")[0][0]; assert n % 200000 == 0 and n > 0; ask(c, "TRUNCATE t"); eq(ask(c, "INSERT INTO t VALUES (1)"), [[1]])


def test_making_room():
    """When no memory is left, a table may still get smaller, by every way there is, but not larger."""
    with Server("--maxmemory", "40mb") as s:
        c = s.conn(True, 60)
        ask(c, "CREATE TABLE t (a DOUBLE)"); ask(c, "CREATE TABLE u (a INT)"); ask(c, "INSERT INTO t SELECT random() FROM range(400000)"); ask(c, "INSERT INTO u VALUES (1), (2)")
        def fill():
            # What is used is counted anew several times a second. A change at that very moment counts twice until the next time,
            # so: after that, and once more.
            for n in range(2):
                time.sleep(0.3)
                for size in 1000000, 20000, 500:
                    for i in range(100000):
                        if isinstance(c.call("SET", "x%d:%d:%d" % (n, size, i), "x" * size), Err): break
        def full(q): assert "maxmemory" in str(c.call("SQL", q)), q
        fill(); full("INSERT INTO u SELECT 3 FROM range(100000)"); full("INSERT INTO t VALUES (1)")
        n = ask(c, "SELECT count(*) FROM t WHERE a < 0.5")[0][0]
        eq(ask(c, "DELETE FROM t WHERE a < 0.5"), [[n]])
        eq(ask(c, "SELECT count(*) FROM t"), [[400000 - n]])
        fill(); full("INSERT INTO t SELECT random() FROM range(400000)")
        ask(c, "TRUNCATE t"); eq(ask(c, "INSERT INTO t VALUES (1)"), [[1]])
        fill(); eq(ask(c, "DELETE FROM u"), [[2]]); eq(ask(c, "SELECT count(*) FROM t"), [[1]])


def test_garbage():
    """Nothing that a table is restored from can do harm."""
    import random
    with Server() as s:
        c = s.conn(True); ask(c, SALES); ask(c, THREE); d = c.call("DUMP", "sales"); ask(c, "INSERT INTO sales SELECT '2026-01-01', 'x' || i, i FROM range(20000) t(i)"); e = c.call("DUMP", "sales")
        g = random.Random(7)
        for i in range(300):
            x = bytearray(g.choice((d, e)))
            for _ in range(g.randrange(1, 4)): x[g.randrange(len(x))] = g.randrange(256)
            c.call("RESTORE", "g", 0, bytes(x[:g.randrange(len(x))] if i % 5 == 0 else x), "REPLACE")
        # Blobs with a right checksum around them, but nonsense inside.
        for i in range(200):
            good = head = b"1 3 0,1,2\nCREATE TABLE t(a INTEGER, b VARCHAR, c DOUBLE);"
            blob = g.choice((b"BKS\x01", b"PAR1", b"")) + bytes(g.randrange(256) for _ in range(g.randrange(60))) + g.choice((b"", b"PAR1"))
            if i % 3 == 0: head = g.choice((b"", b"1 1 0\n", b"1 9 0,0,0\nCREATE TABLE t(a INT);", b"\xff\xfe", b"1 1 0\nDROP TABLE sales;", b"1 1 0\nCREATE TABLE t AS SELECT 1;", b"1 99999999999999999999 0\nCREATE TABLE t(a INT);", head[:-1]))
            c.call("TABLE._MAKE", "g", "ANY", head, g.choice((1, 5, 2048, 1048576)), blob)
            if head != good:
                # Some of these are turned away by now, so they come the other way, too.
                eq(c.call("TABLE._MAKE", "g", "ANY", good, g.choice((1, 5, 2048, 1048576)), blob), 1)
                d = c.call("DUMP", "g"); at = d.index(good); eq(d[at - 1], len(good))
                eq(c.call("RESTORE", "g", 0, seal(d[:at - 1] + bytes([len(head)]) + head + d[at + len(good):-8]), "REPLACE"), "OK")
            for q in ("SELECT * FROM g", "SELECT count(*) FROM g", "UPDATE g SET a = 1", "INSERT INTO g VALUES (1, 'x', 1)", "SHOW TABLES", "ALTER TABLE g ADD COLUMN z INT DEFAULT 1", "DELETE FROM g WHERE a = 1"): c.call("SQL", q)
        eq(ask(c, "SELECT count(*) FROM sales"), [[20003]]); eq(c.call("PING"), "PONG")


def test_what_no_table_is_made_of():
    """`bloodkv sql` tells a server about tables with commands that anybody could send. A head that nobody can read makes no table."""
    good = b"1 1 0\nCREATE TABLE t(a INTEGER);"
    with Server() as s:
        c = s.conn(True)
        for bad in ("nonsense", "", b"\xff", "1 1 0", "1 1 0\nnonsense", "2 1 0\nCREATE TABLE t(a INTEGER);", "1 1 0,0\nCREATE TABLE t(a INTEGER);", "1 x 0\nCREATE TABLE t(a INTEGER);"):
            fails(c.call("TABLE._MAKE", "t", "ANY", bad), "ERR this says nothing about columns")
            fails(c.call("EVAL", "return redis.call('TABLE._MAKE', KEYS[1], 'NX', ARGV[1])", 1, "t", bad), "ERR this says nothing about columns")
        eq(c.call("EXISTS", "t"), 0)
        eq(c.call("TABLE._MAKE", "t", "NX", good), 1); eq(ask(c, "SELECT * FROM t"), [])
        ask(c, "INSERT INTO t VALUES (1)"); one = c.call("DUMP", "t")
        # Wherever the head is: behind what is cut, and behind what looks like one.
        for more in (("HEAD", "x"), ("OF", 1, 2, "HEAD", "x"), ("CUT", 0, 1, 5, 1, 1, "HEAD", "HEAD", "x"), ("ADD", 1, 1, "HEAD", "HEAD", "x")):
            fails(c.call("TABLE._CHANGE", "t", 7, *more), "ERR this says nothing about columns")
        for more in (("ADD", 1, 1, "HEAD"), ("CUT", 0, 1, 5, 1, 1, "HEAD"), ("HEAD", good)): eq(c.call("TABLE._CHANGE", "t", 7, *more), 0)
        for more in (("HEAD",), ("OF",), ("OF", 1), ("CUT", 0), ("CUT", 0, 1, 5, 2**64 - 1), ("CUT", 0, 1, 5, 2**63, "HEAD", "x"), ("ADD",), ("ADD", 2**64 - 1), ("ADD", -1, "HEAD", "x"), ("x", "HEAD", "x")):
            fails(c.call("TABLE._CHANGE", "t", 7, *more), "ERR syntax")
        eq(c.call("DUMP", "t"), one); eq(ask(c, "SELECT * FROM t"), [[1]]); ask(c, "DROP TABLE t"); eq(c.call("EXISTS", "t"), 0)
        c.call("MULTI"); fails(c.call("TABLE._MAKE", "t", "ANY", "nonsense"), "ERR this says"); fails(c.call("EXEC"), "EXECABORT")


def test_large():
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as d, Server("--appendonly", "yes", "--sql-dir", d) as s:
        with open(os.path.join(d, "x.csv"), "w") as f:
            f.write("id,land,amount\n")
            for i in range(300000): f.write("%d,%s,%d.5\n" % (i, ("de", "fr", "se")[i % 3], i % 100))
        c = s.conn(True, 60); ask(c, "CREATE TABLE x (id BIGINT, land TEXT, amount DOUBLE)")
        eq(ask(c, "COPY x FROM 'x.csv'"), [[300000]]); eq(ask(c, "SELECT land, sum(amount) FROM x GROUP BY land ORDER BY land"), ask(c, "SELECT land, sum(amount) FROM 'x.csv' GROUP BY land ORDER BY land"))
        ask(c, "CREATE TABLE y AS FROM 'x.csv'"); eq(ask(c, "SELECT count(*) FROM (FROM x EXCEPT FROM y)"), [[0]])
        assert c.call("MEMORY", "USAGE", "x") < os.path.getsize(os.path.join(d, "x.csv"))
        eq(ask(c, "UPDATE x SET amount = -1 WHERE id = 150000"), [[1]]); eq(ask(c, "DELETE FROM x WHERE id % 1000 = 999"), [[300]])
        eq(ask(c, "SELECT count(*), min(amount), sum(id)::VARCHAR FROM x"), [[299700, -1, str(sum(i for i in range(300000) if i % 1000 != 999))]])
        eq(ask(c, "COPY (SELECT * FROM x ORDER BY id) TO 'out.parquet'") if c.call("CONFIG", "SET", "sql-write", "yes") == "OK" else [[299700]], [[299700]])
        safe(c); s.kill(); s.start(); c = s.conn(True, 60); eq(ask(c, "SELECT count(*), min(amount) FROM x"), [[299700, -1]])


def web(s, body):
    q = urllib.request.Request("http://127.0.0.1:%d/sql" % s.port, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try: return json.load(urllib.request.urlopen(q))
    except urllib.error.HTTPError as e: return json.load(e)


def test_what_repeats():
    """Long texts that repeat a lot become tiny when they are packed. They have to come back all the same, also after a restart."""
    with tempfile.TemporaryDirectory(prefix="bloodkv-", ignore_cleanup_errors=True) as d:
        with Server(dir=d) as s:
            c = s.conn(True, 60)
            ask(c, "CREATE TABLE t AS SELECT i, repeat('wide ', 10000) AS a, repeat(chr((97 + i % 3)::INT), 100000) AS b FROM range(20) r(i)")
            eq(ask(c, "SELECT count(*), sum(length(a)), min(a = repeat('wide ', 10000)), sum(length(b)), min(b = repeat(chr((97 + i % 3)::INT), 100000)) FROM t"), [[20, "1000000", True, "2000000", True]])
            ask(c, "DELETE FROM t WHERE i < 5"); ask(c, "UPDATE t SET a = 'short' WHERE i = 7")
        with Server(dir=d) as s:
            eq(ask(s.conn(True, 60), "SELECT count(*), sum(length(a)), sum(length(b)) FROM t"), [[15, "700005", "1500000"]])


def test_over_http():
    """What a program that has the engine itself does, like the page: it takes the parts, and brings new ones."""
    with Server("--enable-debug-command", "yes") as s:
        c = s.conn(True); ask(c, SALES); ask(c, THREE)
        eq(web(s, {"query": "SELECT count(*) AS n FROM sales"})["result"]["rows"], [[3]])
        r = web(s, {"tables": [{"name": "table", "args": ["sales"]}, {"name": "tables", "args": []}, {"name": "table", "args": ["x"]}]})["result"]
        head = r[0]["rows"][0]; eq(head[:2], ["sales", "table"]); eq(len(r[0]["rows"]), 2); eq(r[0]["rows"][1][3], 3)
        assert base64.b64decode(r[0]["rows"][1][5]).startswith(b"BKS"); eq([x[0] for x in r[1]["rows"] if x[0]], ["sales"]); eq(r[2]["rows"][0][:2], ["x", "none"])
        said = lambda *w: base64.b64encode(b"*%d\r\n" % len(w) + b"".join(b"$%d\r\n%s\r\n" % (len(x), x) for x in w)).decode()
        # A command that is not complete, one that comes too late, and one about something else.
        assert "error" in web(s, {"commands": said(b"TABLE._CHANGE", b"sales", b"1", b"ADD", b"1", b"3")}); eq(ask(c, "SELECT count(*) FROM sales"), [[3]])
        assert "Conflict" in web(s, {"commands": said(b"TABLE._CHANGE", b"sales", b"1", b"ADD", b"0")})["error"], web(s, {"commands": said(b"TABLE._CHANGE", b"sales", b"1", b"ADD", b"0")})
        assert "error" in web(s, {"commands": "%%%"})
        for x in (said(b"FLUSHALL"), said(b"DEL", b"sales")[:-4], base64.b64encode(b"DEL sales\r\n" * 2).decode()): assert "error" in web(s, {"commands": x})
        eq(ask(c, "SELECT count(*) FROM sales"), [[3]])


def test_from_elsewhere():
    """`bloodkv sql`: what is made there stays there, what the server has is there as well."""
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as d, Server() as s:
        c = s.conn(True); ask(c, SALES); ask(c, THREE)
        open(os.path.join(d, "x.csv"), "w").write("day,land,amount\n2026-03-01,it,9\n2026-03-02,de,10\n")
        go = lambda *a, **k: tool(s.port, *a, cwd=d, **k)
        eq(go("SELECT count(*) AS n FROM sales"), "n\n3\n")
        eq(go("SELECT s.amount, x.amount AS y FROM sales s JOIN 'x.csv' x USING (land) ORDER BY 1 NULLS LAST"), "amount,y\n1.5,10\n,10\n")
        go("CREATE TABLE mine AS SELECT * FROM sales"); eq(c.call("EXISTS", "mine"), 0)
        eq(go("CREATE TABLE mine AS SELECT * FROM sales; DELETE FROM mine; SELECT count(*) AS n FROM mine").splitlines()[-1], "0"); eq(ask(c, "SELECT count(*) FROM sales"), [[3]])
        go("INSERT INTO sales SELECT * FROM 'x.csv'"); eq(ask(c, "SELECT count(*), max(amount) FROM sales"), [[5, 10]])
        go("UPDATE sales SET amount = 0 WHERE land = 'fr'"); go("UPDATE sales SET amount = 1 FROM 'x.csv' x WHERE x.land = sales.land AND x.land = 'it'"); eq(ask(c, "SELECT sum(amount) FROM sales"), [[12.5]])
        go("CREATE TABLE server.y AS SELECT * FROM 'x.csv'"); eq(ask(c, "SELECT count(*) FROM y"), [[2]]); assert "already exists" in go("CREATE TABLE server.y (a INT)", bad=True)
        eq(go("SELECT count(*) AS n FROM server.y"), "n\n2\n"); go("COPY y FROM 'x.csv'"); eq(ask(c, "SELECT count(*) FROM y"), [[4]])
        assert "y" in go("SHOW ALL TABLES")
        # One here has the same name.
        eq(go("CREATE TABLE y AS SELECT 1 AS a; SELECT count(*) AS n FROM y").splitlines()[-1], "1")
        eq(go("CREATE TABLE y AS SELECT 1 AS a; SELECT count(*) AS n FROM y, sales").splitlines()[-1], "5")
        # Small parts are put together, wherever they come from.
        go("COPY y FROM 'x.csv';" * 40); eq(ask(c, "SELECT count(*) FROM y"), [[84]]); assert len(c.call("SQL", '{"tables":[{"name":"shape","args":["y"]}]}')[0][b"rows"]) < 25
        go("DROP TABLE server.y"); eq(c.call("EXISTS", "y"), 0)
        assert "BEGIN" in go("BEGIN; DELETE FROM sales; COMMIT", bad=True); eq(ask(c, "SELECT count(*) FROM sales"), [[5]])
        # A view and a WITH of the same name are here as well.
        eq(go("CREATE VIEW sales AS SELECT 1 AS a; SELECT count(*) AS n FROM sales").splitlines()[-1], "1")
        eq(go("WITH sales AS (SELECT 1 AS a) SELECT count(*) AS n FROM sales"), "n\n1\n")
        c.call("CONFIG", "SET", "requirepass", "p")
        assert "NOAUTH" in go("SELECT * FROM sales", bad=True); eq(go("CREATE TABLE here (a INT); SHOW TABLES").splitlines()[-1], "here")
    # Nor is a server needed for what is here.
    go = lambda *a, **k: tool(s.port, *a, **k)
    eq(go("CREATE TABLE here (a INT); SHOW TABLES").splitlines()[-1], "here"); go("DROP TABLE IF EXISTS nothing")
    x = go("SELECT * FROM nothing", bad=True); assert "does not exist" in x and "No server was asked" in x, x


if __name__ == "__main__": main(globals())
