#!/usr/bin/env python3
"""Questions in SQL: about live keys, files, folders and buckets; what a server allows, and what `bloodkv sql` puts together."""
import json, os, random, re, shutil, sqlite3, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from rig import WINDOWS, Conn, Err, Server, eq, fails, main, resident, until
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import deep
from s3 import S3

BIN = sys.argv[1] if len(sys.argv) > 1 else None


def ask(c, q, *params):
    """Rows as lists. The reply is a map, which is a flat list in RESP2."""
    r = c.call("SQL", q, *params)
    if isinstance(r, Err): raise AssertionError(str(r))
    return ask_rows(r)


def ask_rows(r):
    """The rows of an answer as `ask` gives them."""
    text = lambda x: x.decode() if isinstance(x, bytes) else [text(y) for y in x] if isinstance(x, list) else x
    return text((r if isinstance(r, dict) else dict(zip(r[::2], r[1::2])))[b"rows"])


def names(c, q):
    r = c.call("SQL", q)
    return [x.decode() for x in r[1]], [x.decode() for x in r[3]]


def tool(*args, input=None, env=None, bad=False, cwd=None):
    p = subprocess.run([os.path.abspath(BIN), "sql", *args], input=input, capture_output=True, text=True, timeout=60, env={**os.environ, **(env or {})}, cwd=cwd)
    if (p.returncode != 0) != bad: raise AssertionError("%r: %d %r %r" % (args, p.returncode, p.stdout, p.stderr))
    return p.stderr if bad else p.stdout


def links(*pairs):
    """Makes links, and says whether the server can see that they are some. To Wine they are files like others, and Windows does not let everybody make them."""
    try:
        for to, at in pairs: os.symlink(to, at)
    except OSError:
        if os.name != "nt": raise
        return False
    return not WINDOWS or os.name == "nt"


def folder():
    d = tempfile.mkdtemp(prefix="bloodkv-sql-", dir=os.environ.get("TMPDIR"))
    def put(name, text):
        os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
        open(os.path.join(d, name), "w").write(text)
    put("a.csv", "id,name\n1,Ana\n2,Bo\n")
    put("logs/2026-01.csv", "day,n\n2026-01-01,1\n2026-01-02,2\n")
    put("logs/2026-02.csv", "day,n\n2026-02-01,3\n")
    put("logs/deep/2026-03.csv", "day,n\n2026-03-01,4\n")
    put("logs/_unfinished.csv", "nonsense\n")
    put("hive/year=2025/x.csv", "v\n1\n")
    put("hive/year=2026/x.csv", "v\n2\n3\n")
    put("p.ndjson", '{"id":1,"tags":["x","y"]}\n{"id":2,"tags":[]}\n')
    return d


def users(c, n=100):
    for i in range(n): c.call("HSET", "user:%d" % i, "name", "u%d" % i, "age", i % 50, "land", ("de", "fr", "se")[i % 3])


def test_live_keys():
    with Server() as s:
        c = s.conn()
        users(c)
        eq(ask(c, "SELECT count(*), sum(age)::BIGINT, min(name) FROM hashes('user:*')"), [[100, sum(i % 50 for i in range(100)), "u0"]])
        eq(ask(c, "SELECT land, count(*) FROM hashes('user:*') GROUP BY land ORDER BY land"), [["de", 34], ["fr", 33], ["se", 33]])
        eq(ask(c, "SELECT name FROM hashes('user:*') WHERE age = $1 ORDER BY name", 7), [["u57"], ["u7"]])
        eq(ask(c, json.dumps({"query": "SELECT name FROM hashes('user:*') WHERE age = $a ORDER BY name", "params": {"a": 7}})), [["u57"], ["u7"]])
        eq(names(c, "SELECT * FROM hashes('user:1')"), (["key", "name", "age", "land"], ["VARCHAR", "VARCHAR", "BIGINT", "VARCHAR"]))
        c.call("ZADD", "board", 3, "a", 1, "b"); c.call("RPUSH", "q", "x", "y"); c.call("SADD", "s", "m"); c.call("SET", "t", "text", "EX", 100)
        c.call("XADD", "x", "5-1", "f", "1"); c.call("TS.ADD", "ts", 1000, 2.5); c.call("JSON.SET", "j:1", "$", '{"a":1,"b":{"c":[1,2]}}'); c.call("JSON.SET", "j:2", "$", '{"a":2}')
        eq(ask(c, "SELECT member FROM zset('board') ORDER BY score DESC"), [["a"], ["b"]])
        eq(ask(c, "SELECT index, value FROM list('q') ORDER BY 1"), [[0, "x"], [1, "y"]])
        eq(ask(c, "SELECT member FROM set('s')"), [["m"]])
        eq(ask(c, "SELECT value FROM strings('t')"), [["text"]])
        eq(ask(c, "SELECT id, f FROM stream('x')"), [["5-1", 1]])
        eq(ask(c, "SELECT count(*) FROM series('ts') WHERE value > 2"), [[1]])
        eq(ask(c, "SELECT key, a FROM json('j:*') ORDER BY a"), [["j:1", 1], ["j:2", 2]])
        eq(ask(c, "SELECT b.c[2] FROM json('j:1')"), [[2]])
        eq(ask(c, "SELECT type, count(*) FROM keys() GROUP BY type ORDER BY type LIMIT 3"), [["ReJSON-RL", 2], ["TSDB-TYPE", 1], ["hash", 100]])
        eq(ask(c, "SELECT count(*) FROM keys() WHERE expires IS NOT NULL"), [[1]])
        # Two of them see the same moment.
        eq(ask(c, "SELECT count(*) FROM hashes('user:*') a JOIN hashes('user:1*') b USING (key)"), [[11]])
        eq(ask(c, "SELECT * FROM hashes('nobody:*')"), [])
        fails(c.call("SQL", "SELECT nothing FROM hashes('user:*')"), "ERR Binder Error")
        fails(c.call("SQL", "SELEC 1"), "ERR Parser Error")
        fails(c.call("SQL", "SELECT 1/0::UTINYINT::BLOB"), "ERR")
        c.call("SELECT", 1)
        eq(ask(c, "SELECT count(*) FROM keys()"), [[0]])
        eq(ask(c, "SELECT count(*) FROM keys(db = 0)"), [[108]])


def test_rows_become_keys():
    d = folder()
    with Server("--sql-dir", d) as s:
        c = s.conn()
        eq(ask(c, "COPY (SELECT * FROM 'a.csv') TO hashes('person:{id}')"), [[2]])
        eq(c.call("HGETALL", "person:1"), [b"name", b"Ana"])
        eq(ask(c, "COPY 'a.csv' TO hashes('p:{name}') (EX 100)"), [[2]])
        eq(c.call("KEYS", "p:*") and sorted(c.call("KEYS", "p:*")), [b"p:Ana", b"p:Bo"])
        assert 90 < c.call("TTL", "p:Bo") <= 100
        eq(ask(c, "COPY (SELECT * FROM 'p.ndjson') TO json('doc:{id}')"), [[2]])
        eq(json.loads(c.call("JSON.GET", "doc:1")), {"tags": ["x", "y"]})
        # What is asked about comes back the same.
        ask(c, "COPY (SELECT 1 AS id, {'a': [1.5, NULL], 'b': true} AS x, MAP {'k': DATE '2026-01-02'} AS m, 'ü\"' AS t, 9007199254740993 AS n) TO json('j:{id}')")
        eq(json.loads(c.call("JSON.GET", "j:1")), {"x": {"a": [1.5, None], "b": True}, "m": {"k": "2026-01-02"}, "t": 'ü"', "n": 9007199254740993})
        # Nothing where there is nothing, and a row without any field makes no key.
        ask(c, "COPY (VALUES (1, 'x', NULL), (2, NULL, 5), (3, NULL, NULL)) TO hashes('n:{col0}')")
        eq([c.call("HGETALL", "n:%d" % i) for i in (1, 2, 3)], [[b"col1", b"x"], [b"col2", b"5"], []])
        ask(c, "COPY (SELECT range AS i, 'v' || range AS v FROM range(3)) TO strings('{{s}}:{i}')"); eq(c.call("GET", "{s}:2"), b"v2")
        ask(c, "COPY (SELECT range * 1.5 AS score, 'm' || range AS member FROM range(3)) TO zset('z')"); eq(c.call("ZRANGE", "z", 0, -1, "WITHSCORES"), [b"m0", b"0", b"m1", b"1.5", b"m2", b"3"])
        ask(c, "COPY (SELECT range % 2 AS k, range FROM range(5)) TO list('l:{k}')"); eq(c.call("LRANGE", "l:0", 0, -1), [b"0", b"2", b"4"])
        ask(c, "COPY (SELECT range % 2 AS member FROM range(5)) TO set('s')"); eq(sorted(c.call("SMEMBERS", "s")), [b"0", b"1"])
        ask(c, "COPY (SELECT range + 1 || '-0' AS id, range AS a FROM range(2)) TO stream('x')"); eq(c.call("XRANGE", "x", "-", "+"), [[b"1-0", [b"a", b"0"]], [b"2-0", [b"a", b"1"]]])
        ask(c, "COPY (SELECT TIMESTAMP '2026-01-01' + INTERVAL (range) SECOND AS time, range / 4 AS value FROM range(3)) TO series('t')")
        eq([x[0] for x in c.call("TS.RANGE", "t", "-", "+")], [1767225600000, 1767225601000, 1767225602000])
        # There and back: a copy under other names.
        users(c)
        ask(c, "COPY (SELECT * FROM hashes('user:*')) TO hashes('copy:{key}')")
        eq(ask(c, "SELECT count(*) FROM hashes('user:*') a JOIN hashes('copy:*') b ON b.key = 'copy:' || a.key AND a.name = b.name AND a.age = b.age AND a.land = b.land"), [[100]])
        # A hundred thousand, while others go on.
        slow, o = 0, s.conn()
        t = threading.Thread(target=lambda: ask(s.conn(), "COPY (SELECT range AS id, 'name ' || range AS name, range % 7 AS n FROM range(100000)) TO hashes('many:{id}')")); t.start()
        while t.is_alive(): at = time.time(); o.call("GET", "{s}:1"); slow = max(slow, time.time() - at)
        t.join(); eq(ask(c, "SELECT count(*), sum(n)::BIGINT FROM hashes('many:*')"), [[100000, sum(i % 7 for i in range(100000))]])
        assert slow < 0.5, slow
        for q, why in (
            ("COPY 'a.csv' TO hashes('person')", "every row needs a key of its own"), ("COPY 'a.csv' TO hashes('x:{nobody}')", "there is no column \"nobody\""), ("COPY 'a.csv' TO hashes('x:{id')", "there is no }"),
            ("COPY 'a.csv' TO hashes('x:{id}') (FORMAT csv)", "has no option"), ("COPY 'a.csv' TO zset('x:{id}')", "needs a column \"score\""), ("COPY 'a.csv' TO hashes()", "takes the name of the keys"),
            ("COPY (SELECT 1 AS id, 2 AS id) TO hashes('x:{id}{id}{id_1}')", "no columns left"), ("COPY (SELECT NULL AS id, 1 AS a) TO hashes('x:{id}')", "nothing where its key"),
            ("COPY (SELECT 'z' AS k, 'one' AS v) TO hashes('{k}')", "WRONGTYPE"),
        ): fails(c.call("SQL", q), "WRONGTYPE" if why.startswith("WRONGTYPE") else "ERR"); assert why in str(c.call("SQL", q)), (q, c.call("SQL", q))
        eq(c.call("KEYS", "x:*"), [])
        # Whoever may ask may not change what they may not change.
        c.call("ACL", "SETUSER", "ann", "on", ">pw", "~*", "+@read", "+sql"); c.call("ACL", "SETUSER", "bob", "on", ">pw", "~bob:*", "+@all")
        a, b = s.conn(), s.conn(); a.call("AUTH", "ann", "pw"); b.call("AUTH", "bob", "pw")
        assert "NOPERM" in str(a.call("SQL", "COPY (SELECT 1 AS id, 2 AS a) TO hashes('ann:{id}')")); assert "NOPERM" in str(b.call("SQL", "COPY (SELECT 1 AS id, 2 AS a) TO hashes('ann:{id}')"))
        eq(c.call("EXISTS", "ann:1"), 0); ask(b, "COPY (SELECT 1 AS id, 2 AS a) TO hashes('bob:{id}')"); eq(c.call("HGET", "bob:1", "a"), b"2")
        # Not by a link, not by an agent, not by a board.
        q = "COPY (SELECT 1 AS id, 2 AS a) TO hashes('web:{id}')"
        try: got = urllib.request.urlopen("http://127.0.0.1:%d/sql/%s" % (s.port, urllib.request.quote(q, safe=""))).read().decode()
        except urllib.error.HTTPError as e: got = e.read().decode()
        assert "Permission Error" in got, got
        fails(c.call("SQL", json.dumps({"query": q, "readonly": True})), "ERR Permission Error"); eq(c.call("EXISTS", "web:1"), 0)
        c.call("SELECT", 3); ask(c, q); eq(c.call("DBSIZE"), 1)
        # The command line hands them to its server.
        tool("-p", str(s.port), "COPY 'a.csv' TO hashes('cli:{id}')", cwd=d); c.call("SELECT", 0); eq(c.call("HGETALL", "cli:2"), [b"name", b"Bo"])
        assert "WRONGTYPE" in tool("-p", str(s.port), "COPY (SELECT 'z' AS k, 1 AS v) TO hashes('{k}')", bad=True)


def test_rows_that_stay():
    """They are in the log like any other command, and a replica has them but does not take any."""
    d = tempfile.mkdtemp(prefix="bloodkv-sql-", dir=os.environ.get("TMPDIR"))
    q = "COPY (SELECT range AS id, range * 2 AS n FROM range(5000)) TO hashes('k:{id}')"
    s = Server("--appendonly", "yes", "--appendfsync", "always", dir=d)
    try:
        c = s.conn(); ask(c, q)
        with Server("--replicaof", "127.0.0.1 %d" % s.port) as r:
            x = r.conn(); until(lambda: x.call("DBSIZE") == 5000)
            assert "READONLY" in str(x.call("SQL", "COPY (SELECT 1 AS id, 2 AS n) TO hashes('no:{id}')"))
    finally: s.kill()
    with Server("--appendonly", "yes", dir=d) as s:
        eq(ask(s.conn(), "SELECT count(*), sum(n)::BIGINT FROM hashes('k:*')"), [[5000, 5000 * 4999]])


def test_one_moment():
    """Money moves between hashes all the time; the sum must always be the same."""
    with Server("--threads", "3") as s:
        c = s.conn()
        for i in range(2000): c.call("HSET", "acc:%d" % i, "v", 100)
        stop, moved = threading.Event(), [0, 0]
        def move(k):
            m, i = s.conn(), 0
            while not stop.is_set():
                m.call("MULTI"); m.call("HINCRBY", "acc:%d" % (i * 7 % 2000), "v", -5); m.call("HINCRBY", "acc:%d" % (i * 13 % 2000), "v", 5); m.call("EXEC"); i += 1; moved[k] = i
        ts = [threading.Thread(target=move, args=(k,)) for k in range(2)]
        for t in ts: t.start()
        try:
            asked, end = 0, time.time() + 30
            while (asked < 30 or sum(moved) < 300) and time.time() < end:
                eq(ask(c, "SELECT sum(v)::BIGINT, count(*) FROM hashes('acc:*')"), [[200000, 2000]]); asked += 1
        finally:
            stop.set()
            for t in ts: t.join()
        assert sum(moved) >= 300, moved


def test_the_past():
    with Server() as s:
        c = s.conn()
        c.call("HSET", "h", "v", 1)
        time.sleep(1.1); t = time.time(); time.sleep(0.1)
        c.call("HSET", "h", "v", 2); c.call("HSET", "h2", "v", 3)
        eq(ask(c, "SELECT now.v, was.v FROM hashes('h') now JOIN hashes('*', as_of = '%.3f') was USING (key)" % t), [[2, 1]])
        eq(ask(c, "SELECT count(*) FROM keys(as_of = '%.3f')" % t), [[1]])
        eq(ask(c, "SELECT count(*) FROM keys(as_of = '-100d')"), [[0]])         # there was nothing yet
        fails(c.call("SQL", "SELECT * FROM keys(as_of = 'soon')"), "ERR")


def test_zones_by_name():
    if not os.path.exists("/usr/share/zoneinfo/Europe/Berlin"): return
    q = "SET TimeZone = 'Europe/Berlin'; SELECT TIMESTAMPTZ '2026-07-01 12:00:00+00'::VARCHAR, TIMESTAMPTZ '2026-01-01 12:00:00+00'::VARCHAR"
    with Server() as s: eq(ask(s.conn(), q), [["2026-07-01 14:00:00+02", "2026-01-01 13:00:00+01"]])
    eq(tool("--csv", q).split("\n")[1], "2026-07-01 14:00:00+02,2026-01-01 13:00:00+01")


def test_deep_expressions():
    """Up to the limit they are answered, beyond it refused. No question takes the server with it."""
    with Server() as s:
        c = s.conn()
        for n in (100, 300, 400, 490):
            eq(ask(c, "SELECT 0" + "+1" * n), [[n]]); eq(ask(c, f"SELECT max(i{'+1' * n}) FROM range(300000) t(i)"), [[299999 + n]]); eq(ask(c, "SELECT " + "NOT " * n + "true"), [[True]])
            eq(ask(c, "SELECT ''" + "||'a'" * n), [["a" * n]]); eq(ask(c, "SELECT " + "(" * n + "1" + ")" * n), [[1]]); eq(ask(c, "SELECT " + "CASE WHEN true THEN " * n + "1" + " END" * n), [[1]])
        fails(c.call("SQL", "SELECT 0" + "+1" * 5000), "ERR Parser Error: Max expression depth limit"); eq(ask(s.conn(), "SELECT 1"), [[1]])


def test_what_time_it_is():
    """now() and its kin next to rows of a table, wherever they stand."""
    words = ("now()", "current_timestamp", "today()", "current_date", "localtimestamp", "get_current_time()", "transaction_timestamp()")
    with Server() as s:
        c = s.conn()
        for i in range(5): c.call("HSET", "v:%d" % i, "born", "20%d1-01-01" % (i * 2 + 1))
        eq(ask(c, "SELECT count(*) FROM hashes('v:*') WHERE born::TIMESTAMP < now()"), [[1]])
        eq(ask(c, "SELECT key FROM hashes('v:*') WHERE born::DATE > today() ORDER BY now(), key LIMIT 1"), [["v:1"]])
        for n in (1, 2, 5000):
            for w in words: eq((w, ask(c, f"SELECT count(*), count(DISTINCT {w}), count({w}::VARCHAR), bool_and({w} = {w}) FROM range({n}) t(i) WHERE {w}::VARCHAR > '0' OR i < 0")), (w, [[n, 1, n, True]]))
            eq(ask(c, f"SELECT bool_and(now()::DATE = today() AND year(now()) >= 2026 AND now() - INTERVAL 1 DAY < now() AND now() BETWEEN '2026-01-01' AND '2200-01-01') FROM range({n})"), [[True]])
            eq(ask(c, f"SELECT DISTINCT date_part(CASE WHEN i % 2 = 0 THEN 'day' ELSE 'year' END, DATE '2024-02-03')::INT AS p FROM range({n}) t(i) ORDER BY p"), [[3], [2024]][:n])
        eq(ask(c, "SELECT count(*) FROM (SELECT now(), today(), count(*) FROM range(9) GROUP BY ALL)"), [[1]])
        eq(ask(c, "SELECT max(n) FROM (SELECT row_number() OVER (PARTITION BY today() ORDER BY now()) AS n FROM range(9))"), [[9]])


TOO_DEEP = "Error: Max expression depth limit of "
# So many of these are no problem, whatever it is.
FINE = 20


def deep_questions(sizes):
    for name, (text, rows) in deep.SHAPES.items():
        for n in sizes: yield "%s, %d" % (name, n), text(n), rows and rows(n), n <= FINE


def right(what, got, want, must):
    """`got` is rows, or what an error says."""
    if isinstance(got, str): assert TOO_DEEP in got and not must, (what, got[:300])
    elif want is not None: assert got == want, (what, str(got)[:300], str(want)[:300])


def test_deep_in_every_shape():
    """What can be nested in SQL, from a little to more than anybody would: it is answered, and right, or there is an error. The server stays."""
    with Server() as s:
        def some(k):
            c = s.conn(timeout=60)
            for i, (what, q, want, must) in enumerate(deep_questions((FINE, 130, 400, 3000))):
                if i % 4 != k: continue
                r = c.call("SQL", q)
                right(what, r[4:] if isinstance(r, Err) else ask_rows(r), want, must); eq((what, c.call("PING")), (what, "PONG"))
            for i, (what, q) in enumerate(deep.DOUBLING.items()):
                if i % 4 != k: continue
                r = c.call("SQL", q)
                right(what, r[4:] if isinstance(r, Err) else ask_rows(r), [[1 << 27], [1 << 28]], False)
        with ThreadPoolExecutor(4) as pool: list(pool.map(some, range(4)))
        eq((s.p.poll(), ask(s.conn(), "SELECT 1")), (None, [[1]]))


def test_deep_on_every_way():
    """The same for browsers, for agents, and for the command line."""
    with Server() as s:
        def post(path, body):
            r = urllib.request.Request("http://127.0.0.1:%d%s" % (s.port, path), json.dumps(body).encode(), {"Content-Type": "application/json"})
            try: return json.loads(urllib.request.urlopen(r, timeout=60).read())
            except urllib.error.HTTPError as e: return json.loads(e.read())
        def way(x):
            what, q, want, must = x
            r = post("/sql", {"query": q})
            right(what, r["result"]["rows"] if "result" in r else r["error"], want, must)
            r = post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "sql", "arguments": {"query": q}}})["result"]
            if r.get("isError"): right(what, r["content"][0]["text"], want, must)
            p = subprocess.run([os.path.abspath(BIN), "sql", "--ndjson"], input=q, capture_output=True, text=True, timeout=60)
            if p.returncode: assert p.returncode == 1 and TOO_DEEP in p.stderr and not must, (what, p.returncode, p.stderr[-300:])
            eq((what, s.conn().call("PING")), (what, "PONG"))
        with ThreadPoolExecutor(4) as pool: list(pool.map(way, deep_questions((FINE, 300, 3000))))
        eq((s.p.poll(), ask(s.conn(), "SELECT 1")), (None, [[1]]))


def test_deep_by_chance():
    """Shapes in shapes, as they come, for some seconds. The seed is in what fails."""
    with Server() as s:
        until_then = time.time() + 5
        def some(seed):
            r, c, n = random.Random(seed), s.conn(timeout=60), 0
            while time.time() < until_then:
                q = deep.mix(r)
                try: a = c.call("SQL", q); c.call("PING")
                except OSError as e: raise AssertionError("seed %d, question %d, %r: %s ... %s" % (seed, n, e, q[:300], q[-300:]))
                assert not isinstance(a, Err) or TOO_DEEP in a, (seed, n, a[:200], q[:1000]); n += 1
            return n
        with ThreadPoolExecutor(4) as pool: done = list(pool.map(some, range(4)))
        eq((s.p.poll(), min(done) > 3), (None, True))


def test_deep_in_a_script():
    """The tool does short statements where it is, and what turns out to be deep on a thread with more stack: each once, in their order."""
    views = "CREATE TEMP VIEW v0 AS SELECT 1 AS x;\n" + "".join("CREATE TEMP VIEW v%d AS SELECT x + 1 AS x FROM v%d;\n" % (k, k - 1) for k in range(1, 81))
    long = "SELECT 7 AS x, '%s' AS y;\n" % ("y" * 3000)
    script = "SELECT 1 AS x;\n" + views + "SELECT x FROM v80;\nSELECT 2 AS x;\n" + long + "CREATE SEQUENCE s;\nSELECT x, nextval('s') AS n FROM v80;\nSELECT nextval('s') AS n;\n"
    answers = [{"x": 1}, {"x": 81}, {"x": 2}, {"x": 7, "y": "y" * 3000}, {"x": 81, "n": 1}, {"n": 2}]
    # Within a transaction, what fails ends it.
    within = "BEGIN;\nCREATE TABLE t(x INT);\n" + views.replace(" v", " w") + "INSERT INTO t SELECT x FROM w80;\nCOMMIT;\nSELECT x FROM t;\n"
    p = subprocess.run([os.path.abspath(BIN), "sql", "--ndjson"], input=script + within, capture_output=True, text=True, timeout=60)
    eq((p.stderr, [json.loads(l) for l in p.stdout.splitlines()]), ("", answers + [{"x": 81}]))
    # What comes after an error is not done, and what was before is.
    p = subprocess.run([os.path.abspath(BIN), "sql", "--ndjson"], input="SELECT 1 AS x;\nSELECT * FROM (" + deep.SHAPES["with"][0](5000) + ");\nSELECT 2 AS x;\n", capture_output=True, text=True, timeout=60)
    eq((p.returncode, p.stdout), (1, '{"x":1}\n')); assert TOO_DEEP in p.stderr, p.stderr[-300:]
    with Server() as s:
        c = s.conn(); c.call("SET", "n", "5")
        p = subprocess.run([os.path.abspath(BIN), "sql", "--ndjson", "-p", str(s.port)], input=views + "SELECT value, x FROM strings('n'), v80;\n" * 3 + "SELECT value FROM strings('n');\n" * 20, capture_output=True, text=True, timeout=60)
        eq((p.stderr, [json.loads(l) for l in p.stdout.splitlines()]), ("", [{"value": "5", "x": 81}] * 3 + [{"value": "5"}] * 20))


def test_deep_questions_give_back():
    """The memory that their threads needed for being deep is not kept."""
    def stacks(s):
        """What is there of the stacks for questions, in KB: nothing else is that large."""
        n = large = 0
        with open("/proc/%d/smaps" % s.p.pid) as f:
            for l in f:
                w = l.split()
                if w[0].endswith("-") or "-" in w[0]: large = len(w) == 5 and w[1].startswith("rw") and int(w[0].split("-")[1], 16) - int(w[0].split("-")[0], 16) >= 60 << 20
                elif w[0] == "Rss:" and large: n += int(w[1])
        return n
    with Server() as s:
        def some(_):
            c = s.conn(timeout=60)
            for _ in range(5): eq(ask(c, deep.SHAPES["with"][0](400)), [[400]])
        def all_of_them():
            with ThreadPoolExecutor(12) as pool: list(pool.map(some, range(12)))
            return resident(s.p) >> 20
        first = all_of_them()
        assert all_of_them() < first + 40 and first < 200, (first, all_of_them())
        if os.path.exists("/proc/self/smaps"): assert until(lambda: stacks(s) < 1000), stacks(s)



def test_nobody_waits():
    """Who leaves takes the question along, whether it is being answered or still waits for its turn."""
    with Server("--sql-timeout", "60000") as s:
        c = s.conn()
        for _ in range(10):
            x = s.conn(); x.send("SQL", "SELECT count(*) FROM range(100000000) a(i), range(100000) b(j) WHERE (i * j) % 7 = 3")
            time.sleep(0.05); x.close()
        start = time.time()
        eq(ask(c, "SELECT 1"), [[1]])
        assert time.time() - start < 5, time.time() - start


def test_more_than_fits_into_the_memory():
    """It goes to files that nobody can find, and nobody can read."""
    d = tempfile.mkdtemp(prefix="bloodkv-test-")
    temp = os.path.join(d, "sql-temp")
    os.mkdir(temp)
    for x in ("bloodkv-sql-12.tmp", "mine.txt"):
        with open(os.path.join(temp, x), "w") as f: f.write("x")
    def held(s):
        """The files that the server has open, opened here, too: one that is closed there meanwhile is left out."""
        v = []
        for x in os.scandir("/proc/%d/fd" % s.p.pid) if os.path.isdir("/proc/self/fd") else []:
            try:
                if "bloodkv-sql-" in os.readlink(x.path): v.append(open(x.path, "rb"))
            except FileNotFoundError: pass
        return [f for f in v if "bloodkv-sql-" in os.readlink("/proc/self/fd/%d" % f.fileno())]
    with Server("--sql-memory", "20mb", "--sql-timeout", "60000", dir=d) as s:
        eq(os.listdir(temp), ["mine.txt"])                                      # what a crash has left is gone
        c = s.conn(timeout=60)
        # Long enough that random bytes are not the same by chance: 22 MB have any four letters once in 200 times.
        marked = "(SELECT range i, 'MARKMARK' || (range * 7919) % 1000003 t FROM range(1000000))"
        rows = sorted((["MARKMARK%d" % (i * 7919 % 1000003), i] for i in range(1000000)))[500000:500002]
        eq(ask(c, "SELECT t, i FROM %s ORDER BY t, i LIMIT 2 OFFSET 500000" % marked), rows)
        eq(ask(c, "SELECT count(*), sum(n) FROM (SELECT t, count(*) n FROM %s GROUP BY t)" % marked)[0][0], 1000000)
        eq(ask(c, "SELECT count(*) FROM %s a JOIN %s b USING (t)" % (marked, marked)), [[1000000]])
        eq((held(s), os.listdir(temp)), ([], ["mine.txt"]))
        # Nobody can choose another folder, nor more than there is.
        other = tempfile.mkdtemp(prefix="bloodkv-test-")
        eq(ask(c, "SET temp_directory = '%s'; SET max_temp_directory_size = '1TB'; SELECT count(*) FROM (SELECT DISTINCT t FROM %s)" % (other, marked)), [[1000000]])
        eq(os.listdir(other), []); os.rmdir(other)
        fails(c.call("SQL", "SET temp_directory = ''; SELECT count(*) FROM (SELECT DISTINCT t FROM %s)" % marked), "ERR Out of Memory Error: failed to allocate")
        c.call("CONFIG", "SET", "sql-temp-size", "1mb")
        fails(c.call("SQL", "SELECT count(*) FROM (SELECT DISTINCT t FROM %s)" % marked), "ERR Out of Memory Error: failed to offload")
        eq((held(s), ask(c, "SELECT 1")), ([], [[1]]))
        c.call("CONFIG", "SET", "sql-temp-size", "1gb")
        # Who leaves takes the files along. While they are there, nothing in them can be read.
        x = s.conn(); x.send("SQL", "SELECT count(*) FROM (SELECT DISTINCT a.t, b.range FROM %s a, range(50) b)" % marked)
        if os.path.isdir("/proc/self/fd"):
            for f in until(lambda: [f for f in held(s) if os.fstat(f.fileno()).st_size > 5000000]):
                eq((b"MARKMARK" in f.read(5000000), os.fstat(f.fileno()).st_mode & 0o777), (False, 0o600))
        x.close()
        until(lambda: not held(s))
        eq(os.listdir(temp), ["mine.txt"])


def test_what_a_server_allows():
    d = folder()
    with Server() as s:
        c = s.conn()
        for q in ("SELECT * FROM '%s/a.csv'" % d, "SELECT * FROM read_csv('/etc/passwd')", "COPY (SELECT 1) TO '%s/no.csv'" % d, "SELECT * FROM 's3://b/x.csv'", "SELECT * FROM glob('/*')", "ATTACH '%s/x.duckdb'" % d): fails(c.call("SQL", q), "ERR Permission Error")
        assert not os.path.exists(d + "/no.csv")
        c.call("ACL", "SETUSER", "ann", "on", ">pw", "~user:*", "%W~order:*", "+@all")
        c.call("ACL", "SETUSER", "bob", "on", ">pw", "~*", "+@all", "-sql")
        users(c, 3); c.call("HSET", "secret:1", "x", 1); c.call("HSET", "order:1", "x", 1)
        a, b = s.conn(), s.conn()
        a.call("AUTH", "ann", "pw"); b.call("AUTH", "bob", "pw")
        eq(ask(a, "SELECT count(*) FROM keys()"), [[3]])
        eq(ask(a, "SELECT count(*) FROM hashes('*:1')"), [[1]])
        fails(b.call("SQL", "SELECT 1"), "NOPERM")
        c.call("MULTI"); fails(c.call("SQL", "SELECT 1"), "ERR"); c.call("DISCARD")
        c.call("CONFIG", "SET", "sql-rows", 10); fails(c.call("SQL", "SELECT * FROM range(100)"), "ERR Out of Memory Error"); eq(len(ask(c, "SELECT * FROM range(10)")), 10)
        c.call("CONFIG", "SET", "sql-timeout", 200); t = time.time(); fails(c.call("SQL", "SELECT count(*) FROM range(1000000000) a, range(1000) b WHERE a.range % 7 = b.range"), "ERR INTERRUPT"); assert time.time() - t < 5
        c.call("CONFIG", "SET", "sql-timeout", 20000); c.call("CONFIG", "SET", "sql-memory", "20mb")
        big = "SELECT count(*) FROM (SELECT DISTINCT range FROM range(5000000))"
        eq(ask(c, big), [[5000000]]); c.call("CONFIG", "SET", "sql-temp-size", 0)
        fails(c.call("SQL", big), "ERR Out of Memory Error"); fails(c.call("SQL", "SET memory_limit = '1GB'; " + big), "ERR Permission Error: a question may take 20.0 MiB")
        eq(ask(c, "SET memory_limit = '10MB'; SELECT current_setting('memory_limit')"), [["9.5 MiB"]]); eq(ask(c, "SELECT count(*) FROM range(5000000)"), [[5000000]])
        c.call("CONFIG", "SET", "sql-memory", 100); fails(c.call("SQL", "SELECT * FROM hashes('*')"), "ERR Out of Memory Error")
    with Server("--sql-dir", d) as s:
        c = s.conn()
        eq(ask(c, "SELECT name FROM 'a.csv' ORDER BY id"), [["Ana"], ["Bo"]])
        eq(ask(c, "SELECT count(*) FROM 'logs/'"), [[4]])
        with open(d + ".csv", "w") as f: f.write("n\n1\n")
        if links((d + "/a.csv", d + "/near.csv"), (d + ".csv", d + "/link.csv")):
            eq(ask(c, "SELECT count(*) FROM 'near.csv'"), [[2]]); fails(c.call("SQL", "SELECT * FROM 'link.csv'"), "ERR Permission Error")
        for x in (".csv", "/link.csv", "/near.csv"):
            if os.path.lexists(d + x): os.remove(d + x)
        if WINDOWS:
            for q in ("SELECT * FROM '..\\a.csv'", "SELECT * FROM 'logs\\..\\..\\x.csv'", "SELECT * FROM 'C:\\Windows\\win.ini'", "SELECT * FROM 'C:a.csv'", "SELECT * FROM 'a.csv:b.csv'", "SELECT * FROM 'NUL.csv'", "SELECT * FROM '\\\\box\\all\\a.csv'"): fails(c.call("SQL", q), "ERR Permission Error")
            eq(ask(c, "SELECT count(*) FROM 'logs\\*.csv'"), [[3]])
        for q in ("SELECT * FROM '../a.csv'", "SELECT * FROM '/etc/passwd.csv'", "SELECT * FROM 'logs/../../x.csv'", "COPY (SELECT 1) TO 'no.csv'"): fails(c.call("SQL", q), "ERR Permission Error")
    with Server("--sql-dir", d, "--sql-write", "yes") as s:
        c = s.conn()
        users(c, 5)
        eq(ask(c, "COPY (SELECT name, age FROM hashes('user:*') ORDER BY age) TO 'out.csv'"), [[5]])
        eq(open(d + "/out.csv").read(), "name,age\nu0,0\nu1,1\nu2,2\nu3,3\nu4,4\n")
        if links((tempfile.gettempdir(), d + "/away")):
            fails(c.call("SQL", "COPY (SELECT 1) TO 'away/no.csv'"), "ERR Permission Error")
            fails(c.call("SQL", "COPY (SELECT 1) TO 'away/no.xlsx' (SHEET 'x')"), "ERR Permission Error")


def test_a_duckdb_file_is_changed_only_when_that_is_allowed():
    d, away = folder(), folder()
    for x in (d, away): tool("COPY (SELECT i AS id, 'n' || i AS name FROM range(1000) r(i)) TO 'shop.duckdb' (SHEET 'users')", cwd=x)
    seen = lambda x=d: tool("--csv", "ATTACH 'shop.duckdb' AS s; SELECT count(*) AS n, sum(id) AS k FROM s.users", cwd=x).splitlines()[1]
    bytes_of = lambda x=d: open(os.path.join(x, "shop.duckdb"), "rb").read()
    was = bytes_of()
    put = "INSERT INTO s.users VALUES (5000, 'new')"
    other = links((away + "/shop.duckdb", d + "/link.duckdb"))
    with Server("--sql-dir", d) as s:
        c = s.conn()
        eq(ask(c, "ATTACH 'shop.duckdb' AS s; SELECT count(*) FROM s.users"), [[1000]])
        for how in ("(READ_WRITE)", "(ACCESS_MODE 'read_write')"): fails(c.call("SQL", f"ATTACH 'shop.duckdb' AS s {how}; {put}"), "ERR Permission Error")
        for how in ("", "(READ_ONLY)", "(READ_ONLY false)"): assert "only read" in str(c.call("SQL", f"ATTACH 'shop.duckdb' AS s {how}; {put}")), how
    eq(bytes_of() == was, True)
    with Server("--sql-dir", d, "--sql-write", "yes") as s:
        c = s.conn()
        write = "ATTACH 'shop.duckdb' AS s (READ_WRITE); "
        def post(path, body): return urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d%s" % (s.port, path), json.dumps(body).encode(), {"Content-Type": "application/json"})).read().decode()
        # Not without being asked for, not for whoever only reads, and not outside of the folder.
        for how in ("", "(READ_ONLY)"): assert "only read" in str(c.call("SQL", f"ATTACH 'shop.duckdb' AS s {how}; {put}")), how
        for q in (put, "UPDATE s.users SET id = 0", "DELETE FROM s.users", "DROP TABLE s.users", "CREATE TABLE s.x (a INT)", "SELECT 1"): fails(c.call("SQL", json.dumps({"query": write + q, "readonly": True})), "ERR Permission Error")
        said = post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "sql", "arguments": {"query": write + put}}})
        assert "Permission Error" in said, said
        fails(c.call("SQL", f"ATTACH '{away}/shop.duckdb' AS s (READ_WRITE); {put}"), "ERR Permission Error")
        fails(c.call("SQL", f"ATTACH '../{os.path.basename(away)}/shop.duckdb' AS s (READ_WRITE); {put}"), "ERR Permission Error")
        if other: fails(c.call("SQL", f"ATTACH 'link.duckdb' AS s (READ_WRITE); {put}"), "ERR Permission Error")
        eq((bytes_of() == was, bytes_of(away) == was), (True, True))
        eq(ask(c, write + put), [[1]])
        eq(ask(c, write + "UPDATE s.users SET id = id + 1 WHERE id < 10; DELETE FROM s.users WHERE id = 999; SELECT count(*), sum(id)::BIGINT FROM s.users"), [[1000, 503511]])
        eq(ask(c, write + "CREATE TABLE s.old AS SELECT * FROM s.users WHERE id < 100; SELECT count(*) FROM s.old"), [[100]])
        users(c, 7)
        eq(ask(c, write + "INSERT INTO s.users SELECT age + 9000, name FROM hashes('user:*'); DELETE FROM s.users WHERE id >= 9000"), [[7]])
        # Many at the same time: each of them is all there or was told that it is not.
        done = []
        def many(n):
            k = s.conn()
            for i in range(6): done.append(not isinstance(k.call("SQL", write + f"INSERT INTO s.old SELECT i, 'x' FROM range({1000 * (n + 1)}, {1000 * (n + 1) + 50}) r(i)"), Err))
        ts = [threading.Thread(target=many, args=(n,)) for n in range(4)]
        for t in ts: t.start()
        for t in ts: t.join()
        assert sum(done) > 0
        eq(ask(c, "ATTACH 'shop.duckdb' AS s; SELECT count(*) FROM s.old"), [[100 + 50 * sum(done)]])
    eq(seen(), "1000,503511")
    # On the command line as well, only when asked.
    assert "only read" in tool(f"ATTACH 'shop.duckdb' AS s; {put}", bad=True, cwd=away)
    tool(f"ATTACH 'shop.duckdb' AS s (READ_WRITE); {put}", cwd=away)
    eq(seen(away), "1001,504500")


def test_a_duckdb_file_that_is_in_use():
    """DuckDB and we never have a file at the same time while one of us changes it, whatever the system has for that."""
    try: import duckdb
    except ImportError: return print("     left out: there is no DuckDB for Python")
    d = tempfile.mkdtemp(prefix="bloodkv-sql-")
    db = os.path.join(d, "shop.duckdb")
    c = duckdb.connect(db); c.execute("CREATE TABLE t AS SELECT i FROM range(1000) x(i)"); c.close()
    put = "ATTACH 'shop.duckdb' AS s (READ_WRITE); INSERT INTO s.t VALUES (5)"
    count = lambda: tool("--csv", "ATTACH 'shop.duckdb' AS s; SELECT count(*) AS n FROM s.t", cwd=d)
    for ro in (False, True):
        c = duckdb.connect(db, read_only=ro)
        said = tool(put, bad=True, cwd=d)
        assert "open in another program" in said or "another program has it open" in said, said
        eq(c.execute("SELECT count(*) FROM t").fetchall(), [(1000,)])
        c.close()
    tool(put, cwd=d); eq(count(), "n\n1001\n")
    # And the other way round.
    size = os.path.getsize(db)
    p = subprocess.Popen([os.path.abspath(BIN), "sql", "ATTACH 'shop.duckdb' AS s (READ_WRITE); INSERT INTO s.t SELECT hash(i) % 1000000 FROM range(12000000) x(i)"], cwd=d, stdout=subprocess.DEVNULL)
    until(lambda: os.path.getsize(db) != size or p.poll() is not None)
    try: duckdb.connect(db).close(); opened = True
    except duckdb.IOException: opened = False
    eq((opened and p.poll() is None, p.wait(60)), (False, 0))
    c = duckdb.connect(db); eq(c.execute("SELECT count(*) FROM t").fetchall(), [(12001001,)]); c.close()
    eq(count(), "n\n12001001\n")


def test_http_and_agents():
    with Server() as s:
        c = s.conn()
        users(c, 3)
        def post(path, body): return json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d%s" % (s.port, path), body.encode(), {"Content-Type": "application/json"})).read())
        eq(post("/sql", "SELECT name, age FROM hashes('user:*') ORDER BY age")["result"], {"columns": ["name", "age"], "types": ["VARCHAR", "BIGINT"], "rows": [["u0", 0], ["u1", 1], ["u2", 2]]})
        eq(post("/sql", json.dumps({"query": "SELECT $1 + 1 AS x, [1, 2] AS l", "params": [1]}))["result"]["rows"], [[2, [1, 2]]])
        r = post("/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "sql", "arguments": {"query": "SELECT count(*) AS n FROM hashes('user:*') WHERE age > $1", "params": [0]}}}))["result"]
        assert not r.get("isError") and '"n"' in r["content"][0]["text"] and "2" in r["content"][0]["text"], r


def test_scripts_that_load_extensions():
    """Scripts for DuckDB begin with INSTALL and LOAD. Nothing is missing when that is built in. Anything else they hear of, before they miss it."""
    d = folder(); db = sqlite3.connect(d + "/s.db"); db.execute("CREATE TABLE t AS SELECT 7 AS n"); db.commit(); db.close()
    zone = "Europe/Berlin" if os.path.exists("/usr/share/zoneinfo/Europe/Berlin") else "Etc/GMT-2"  # Windows has no files of zones
    with open(d + "/w.csv", "wb") as f: f.write("n\n\u20ac\n".encode("cp1252"))
    for names, q, want in (("json", "SELECT json_extract_string('{\"n\":\"7\"}', '$.n') AS n", "7"), ("parquet", "COPY (SELECT 7 AS n) TO 'e.parquet'; SELECT n FROM 'e.parquet'", "7"), ("core_functions", "SELECT abs(-7) AS n", "7"),
                           ("icu", "SELECT hour(TIMESTAMPTZ '2026-07-01 12:00:00+00' AT TIME ZONE '%s') - 7 AS n" % zone, "7"), ("excel", "COPY (SELECT 7 AS n) TO 'e.xlsx' (FORMAT xlsx); SELECT n FROM read_xlsx('e.xlsx')", "7"),
                           ("sqlite sqlite3 sqlite_scanner", "ATTACH 's.db' AS s (TYPE sqlite); SELECT n FROM s.t", "7"), ("encodings", "SELECT n FROM read_csv('w.csv', encoding = 'windows-1252')", "\u20ac"),
                           ("vss", "CREATE TABLE v (n INT, e FLOAT[2]); CREATE INDEX i ON v USING HNSW (e); INSERT INTO v VALUES (1, [1, 1]), (7, [5, 5]); SELECT n FROM v ORDER BY array_distance(e, [5, 4]::FLOAT[2]) LIMIT 1", "7"), ("httpfs http https s3", "SELECT 7 AS n", "7")):
        for x in names.split():
            for form in ("INSTALL %s; LOAD %s", "install '%s' from core; load '%s'", 'INSTALL %s FROM \'http://extensions.example\'; LOAD "%s"'): eq((x, tool("--csv", input="%s; %s;" % (form % (x, x.upper()), q), cwd=d).splitlines()[-1]), (x, want))
    for q, x in [(w + n, n) for n in ("spatial", "fts", "postgres", "aws", "bogus") for w in ("INSTALL ", "LOAD ", "load ")] + [("LOAD 'dir/json.duckdb_extension'", "dir/json.duckdb_extension"), ("INSTALL h3 FROM community", "h3"), ("LOAD ''", "")]:
        # What stands in front of it is done, and what comes after it is not.
        eq(tool("--csv", input="SELECT 1 AS a; %s; SELECT 2 AS b;" % q, bad=True, cwd=d).strip(), 'Not implemented Error: There are no extensions here, and "%s" is not built in' % x)
    with Server() as s:
        c = s.conn(); eq(ask(c, "LOAD httpfs"), []); fails(c.call("SQL", "LOAD spatial"), 'ERR Not implemented Error: There are no extensions here, and "spatial" is not built in')


def test_a_plan_is_a_text():
    t = tool("EXPLAIN ANALYZE SELECT i % 3 AS k, count(*) FROM range(9) t(i) GROUP BY k")
    eq(t.startswith("Total Time: ") and "\nPROJECTION" in t or "GROUP_BY" in t, True)
    eq("│" in t or "\\n" in t, False)
    eq(json.loads(tool("--json", "EXPLAIN SELECT 1"))[0]["explain_key"], "physical_plan")


def test_tool_on_files():
    d = folder()
    eq(tool("--csv", "SELECT * FROM 'a.csv'", cwd=d), "id,name\n1,Ana\n2,Bo\n")
    eq(tool("--json", "SELECT * FROM 'p.ndjson'", cwd=d), '[{"id":1,"tags":["x","y"]},\n{"id":2,"tags":[]}]\n')
    eq(tool("--csv", "SELECT count(*) AS k, sum(n) AS s FROM 'logs/2026-*.csv'", cwd=d), "k,s\n3,6\n")
    eq(tool("--csv", "SELECT count(*) AS k, sum(n) AS s FROM 'logs/**/2*.csv'", cwd=d), "k,s\n4,10\n")
    eq(tool("--csv", "SELECT year, sum(v) AS s FROM 'hive/*/x.csv' GROUP BY year ORDER BY year", cwd=d), "year,s\n2025,1\n2026,5\n")
    eq(tool("--csv", "SELECT filename, n FROM read_csv('logs/2026-*.csv', filename = true) ORDER BY n LIMIT 1", cwd=d), "filename,n\nlogs/2026-01.csv,1\n")
    eq(tool("--csv", "SELECT * FROM read_csv(['a.csv', 'hive/year=2025/x.csv'], union_by_name = true, hive_partitioning = false) ORDER BY v NULLS FIRST, id", cwd=d), "id,name,v\n1,Ana,\n2,Bo,\n,,1\n")
    assert "union_by_name" in tool("SELECT * FROM read_csv(['a.csv', 'hive/year=2025/x.csv'])", bad=True, cwd=d)
    assert "No files found" in tool("SELECT * FROM 'no/*.csv'", bad=True, cwd=d)
    eq(tool("--csv", input="CREATE TABLE t AS SELECT * FROM 'a.csv'; INSERT INTO t VALUES (3, 'x;y');\nSELECT count(*) AS n FROM t;", cwd=d).splitlines()[-1], "3")
    tool("COPY (SELECT * FROM 'logs/2026-*.csv') TO 'all.csv.gz'; COPY (SELECT 1 AS x) TO 'one.json'", cwd=d)
    eq(tool("--csv", "SELECT count(*) AS n FROM 'all.csv.gz'", cwd=d), "n\n3\n")
    eq([x for x in os.listdir(d) if x.endswith(".part")], [])
    eq(tool("--csv", "SELECT $1 || 'x' AS a", "y", cwd=d), "a\nyx\n")
    assert "bloodkv sql" in tool("--help")
    # Nobody wants it any more.
    p = subprocess.Popen([os.path.abspath(BIN), "sql", "--csv", "SELECT * FROM range(100000000)"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    p.stdout.read(100); p.stdout.close(); p.wait(20)


FORMATS = ("csv", "csv.gz", "tsv", "json", "json.gz", "ndjson", "ndjson.zst", "parquet", "xlsx", "xls", "ods", "duckdb")


def test_every_format():
    """There and back, and all kinds of files in one folder."""
    d = folder()
    rows = "SELECT i AS id, 'n' || i AS name, (i * 0.5)::DOUBLE AS x, DATE '2026-01-01' + i::INTEGER AS day, CASE WHEN i % 7 = 0 THEN NULL ELSE i % 2 = 0 END AS even FROM range(5000) r(i)"
    os.mkdir(os.path.join(d, "all"))
    for end in FORMATS:
        tool(f"COPY ({rows}) TO 'all/f.{end}'", cwd=d)
        eq(tool("--csv", f"SELECT count(*) AS n, sum(id)::BIGINT AS i, count(DISTINCT name) AS k, sum(x)::BIGINT AS x, max(day)::VARCHAR AS day, count(even) AS e FROM 'all/f.{end}'", cwd=d), "n,i,k,x,day,e\n5000,12497500,5000,6248750,2039-09-09,4285\n")
        eq(tool("--csv", f"SELECT id, name, x, day::VARCHAR AS day, even FROM 'all/f.{end}' WHERE id > 1 LIMIT 2", cwd=d), "id,name,x,day,even\n2,n2,1.0,2026-01-03,true\n3,n3,1.5,2026-01-04,false\n")
    for end in ("csv", "parquet", "ndjson"):
        os.makedirs(os.path.join(d, "many", end))
        tool("; ".join(f"COPY (SELECT * FROM ({rows}) WHERE id % 3 = {k}) TO 'many/{end}/{k}.{end}'" for k in range(3)), cwd=d)
        for path in (f"many/{end}/", f"many/{end}/*.{end}", f"many/*/?.{end}"): eq(tool("--csv", f"SELECT count(*) AS n, sum(id)::BIGINT AS i FROM '{path}'", cwd=d), "n,i\n5000,12497500\n")
    eq(tool("--csv", "SELECT count(*) AS n, sum(id)::BIGINT AS i FROM 'many/'", cwd=d), "n,i\n15000,37492500\n")
    eq(tool("--csv", "SELECT count(*) AS n FROM glob('all/*')", cwd=d), f"n\n{len(FORMATS)}\n")
    assert "macros" in tool("COPY (SELECT 1) TO 'x.xlsm'", bad=True, cwd=d)


def test_sheets_and_databases():
    d = folder()
    go = lambda q: tool("--csv", q, cwd=d)
    go("COPY (SELECT 1 AS a) TO 'two.xlsx' (SHEET 'first')")
    eq(go("SELECT sheet FROM sheets('two.xlsx')"), "sheet\nfirst\n")
    eq(go("SELECT a FROM read_xlsx('two.xlsx', sheet = 'first')"), "a\n1\n")
    go("COPY (SELECT i AS id, 'x' AS name FROM range(3) r(i)) TO 'shop.duckdb'")
    table = go("SELECT sheet FROM sheets('shop.duckdb')").split()[-1]
    eq(go(f"ATTACH 'shop.duckdb' AS shop; SELECT count(*) AS n FROM shop.{table} s JOIN 'a.csv' a ON a.id = s.id"), "n\n2\n")
    eq(tool("--csv", "--open", "shop.duckdb", f"SELECT sum(id)::BIGINT AS s FROM {table}", cwd=d), "s\n3\n")
    eq(tool("--csv", "shop.duckdb", f"SELECT sum(id)::BIGINT AS s FROM {table}", cwd=d), "s\n3\n")
    eq(go("ATTACH IF NOT EXISTS 'shop.duckdb' AS s; ATTACH IF NOT EXISTS 'shop.duckdb' AS s; ATTACH IF NOT EXISTS 'other.duckdb' AS s; SELECT count(*) AS n FROM s.shop"), "n\n3\n")
    assert "already exists" in tool("ATTACH 'shop.duckdb' AS s; ATTACH 'shop.duckdb' AS s", bad=True, cwd=d)
    go("COPY (SELECT i AS id, 'x' AS name FROM range(3000) r(i)) TO 'p.parquet'")
    eq(go("SELECT file_name, name, type FROM parquet_schema('p.parquet') WHERE name = 'name'"), "file_name,name,type\np.parquet,name,BYTE_ARRAY\n")
    eq(go("SELECT num_rows FROM parquet_file_metadata('p.parquet')"), "num_rows\n3000\n")
    eq(go("SELECT count(DISTINCT path_in_schema) AS n, sum(num_values)::BIGINT AS v FROM parquet_metadata('p.parquet')"), "n,v\n2,6000\n")


def app(path, *more):
    """The database of an app."""
    c = sqlite3.connect(path, isolation_level=None)
    c.executescript("""create table users(id integer primary key, name text not null, born date);
        create table orders(id integer primary key, user int references users(id), total decimal(10,2), at datetime);
        insert into users values (1, 'Ann', '1990-05-01'), (2, 'Bo', null), (7, 'Cy', '2001-12-31');
        insert into orders values (1, 1, 9.5, '2024-01-01 10:00:00'), (2, 1, 20, '2024-02-01'), (3, 2, 1.25, 1700000000);
        create view names as select name from users; create virtual table box using rtree(id, a, b);""")
    for q in more: c.execute(q)
    return c


def test_files_of_sqlite():
    d = folder()
    at = lambda n: os.path.join(d, n)
    go = lambda q, **k: tool(q, cwd=d, **k) if k.get("bad") else tool("--csv", q, cwd=d)
    app(at("app.sqlite")).close(); shutil.copy(at("app.sqlite"), at("app.db")); shutil.copy(at("app.sqlite"), at("app.data"))
    c = sqlite3.connect(at("one.db3")); c.executescript("create table t(id integer primary key, v real); insert into t values (3, 0.5), (4, 1.5); create view w as select 1"); c.close()
    # The only table, one of several, and a file whose name says little.
    eq(go("SELECT * FROM 'one.db3' WHERE id > 3"), "id,v\n4,1.5\n")
    said = go("SELECT * FROM 'app.sqlite'", bad=True)
    assert "has 5 tables: users, orders, box_rowid, box_node, box_parent. ATTACH it" in said, said
    for n in ("app.sqlite", "app.db"): eq(go(f"SELECT name FROM read_sqlite('{n}', sheet = 'users') ORDER BY 1 DESC LIMIT 1"), "name\nCy\n")
    eq(go("SELECT sheet FROM sheets('app.db')"), "sheet\nusers\norders\nbox_rowid\nbox_node\nbox_parent\n")
    # Together with another file.
    for n in ("app.sqlite", "app.db", "app.data"):
        eq(go(f"ATTACH '{n}' AS x (TYPE sqlite, READ_ONLY); SELECT u.name, a.name AS b, sum(o.total) AS s, max(o.at) AS at FROM x.orders o JOIN x.users u ON u.id = o.user JOIN 'a.csv' a ON a.id = u.id GROUP BY ALL ORDER BY 1"),
           "name,b,s,at\nAnn,Ana,29.5,2024-02-01 00:00:00\nBo,Bo,1.25,2023-11-14 22:13:20\n")
    eq(go("ATTACH 'app.db'; SELECT table_name, column_name, data_type FROM information_schema.columns WHERE table_name = 'orders'"), "table_name,column_name,data_type\norders,id,BIGINT\norders,user,BIGINT\norders,total,DOUBLE\norders,at,TIMESTAMP\n")
    eq(tool("--csv", "app.sqlite", "SELECT count(*) AS n FROM users", cwd=d), "n\n3\n"); eq(tool("--csv", "app.db", "SELECT count(*) AS n FROM users", cwd=d), "n\n3\n")
    eq(go("SELECT count(*) AS n, min(id) AS a FROM read_sqlite(['one.db3', 'one.db3'])"), "n,a\n4,3\n")
    # What has no rows here says so. Nothing is written.
    for q, says in (("SELECT * FROM x.names", "select name from users"), ("SELECT * FROM x.box", "virtual table (rtree)"), ("SELECT * FROM x.nothing", "does not exist"), ("INSERT INTO x.users VALUES (9, 'x', NULL)", "read"), ("CREATE TABLE x.y AS SELECT 1", "does not exist")):
        said = go(f"ATTACH 'app.db' AS x; {q}", bad=True); assert says in said, (q, said)
    said = go("COPY (SELECT 1 AS a) TO 'new.sqlite'", bad=True); assert "only read" in said and not os.path.exists(at("new.sqlite")), said
    # A folder is still the files it was before.
    os.mkdir(at("some")); shutil.copy(at("a.csv"), at("some")); shutil.copy(at("one.db3"), at("some"))
    eq(go("SELECT count(*) AS n FROM 'some/'"), "n\n2\n"); eq(go("SELECT count(*) AS n FROM 'some/*'"), "n\n2\n"); eq(go("SELECT count(*) AS n FROM 'some/*.db3'"), "n\n2\n")
    # A database of DuckDB is one under any name, too, and an own table called app.db comes before a file.
    go("COPY (SELECT 5 AS five) TO 'd.duckdb' (SHEET 'f')"); os.rename(at("d.duckdb"), at("d.db"))
    eq(go("SELECT * FROM 'd.db'"), "five\n5\n"); eq(go("CREATE TABLE \"app.db\" AS SELECT 6 AS six; SELECT * FROM 'app.db'"), "six\n6\n")


def test_sqlite_while_it_is_used():
    """The app goes on writing while its database is attached."""
    d = folder()
    c = app(os.path.join(d, "app.db"), "pragma journal_mode=wal", "pragma wal_autocheckpoint=0", "insert into users values (8, 'Di', null)")
    if WINDOWS: return
    import pty
    # One question after the other is only taken from somebody who types.
    keys, end = pty.openpty()
    p = subprocess.Popen([os.path.abspath(BIN), "sql", "--csv"], cwd=d, stdin=end, stdout=subprocess.PIPE); os.close(end)
    def upto():
        t = b""
        while not t.endswith(b"\n\rsql> \x1b[K"): t += os.read(p.stdout.fileno(), 65536)
        return t[:-len(b"\rsql> \x1b[K")].decode()
    def ask(q): os.write(keys, q.encode() + b"\r"); return upto().split("\x1b[K\r\n")[1]
    upto(); ask("ATTACH 'app.db' AS x;")
    eq(ask("SELECT count(*) AS n FROM x.users;"), "n\n4\n")
    for q, n in (("insert into users values (9, 'Ed', null)", 5), ("pragma wal_checkpoint(truncate)", 5), ("delete from users where id < 3", 3), ("pragma journal_mode=delete", 3), ("insert into users values (10, 'Flo', null)", 4), ("begin", 4), ("drop table users", 4)):
        c.execute(q); eq((q, ask("SELECT count(*) AS n FROM x.users;")), (q, "n\n%d\n" % n))
    os.write(keys, b"\x04"); p.wait(30); p.stdout.close(); os.close(keys)
    # Half a change is not shown.
    c.execute("rollback"); c.execute("pragma cache_size=2"); c.execute("begin"); c.executemany("insert into orders(at) values (?)", [("x" * 3000,)] * 50)
    said = tool("ATTACH 'app.db' AS x; SELECT count(*) FROM x.orders", bad=True, cwd=d); assert "is not complete" in said, said
    c.execute("rollback"); c.close()


def test_tool_with_a_server():
    d = folder()
    with Server() as s:
        c = s.conn()
        users(c, 10)
        go = lambda q, *a: tool("-p", str(s.port), "--csv", q, *a, cwd=d)
        eq(go("SELECT count(*) AS n FROM hashes('user:*')"), "n\n10\n")
        eq(go("SELECT f.name, u.age FROM 'a.csv' f JOIN hashes('user:*') u ON u.age = f.id ORDER BY 1"), "name,age\nAna,1\nBo,2\n")
        eq(go("SELECT name FROM hashes('user:*') WHERE age = $1", "3"), "name\nu3\n")
        go("COPY (SELECT * FROM hashes('user:*')) TO 'users.csv'")
        eq(go("SELECT count(*) AS n FROM 'users.csv'"), "n\n10\n")
        go("CREATE TABLE t AS SELECT * FROM hashes('user:*')")
    assert "connect" in tool("-p", "1", "SELECT * FROM keys()", bad=True).lower()


def between():
    """The time now, apart from what came before and from what comes next. However long a busy machine takes after that, it stays the same."""
    time.sleep(0.05); t = time.time(); time.sleep(0.05)
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".%03dZ" % (t % 1 * 1000)


def test_a_time_that_counts_back():
    """`as_of = '-1s'` is a second ago, for keys and for tables of the server."""
    with Server("--appendonly", "yes") as s:
        c = s.conn(); ask(c, "CREATE TABLE sums(n INTEGER)"); ask(c, "INSERT INTO sums VALUES (0)")
        for i in range(1, 30):
            time.sleep(1.1); t = time.time()
            c.call("HSET", "stock:1", "pieces", i); ask(c, f"UPDATE sums SET n = {i}")
            if i == 1: continue
            got = [ask(c, "SELECT now.pieces::INT, was.pieces::INT FROM hashes('stock:*') now JOIN hashes('stock:*', as_of = '-1s') was USING (key)"), ask(c, "SELECT * FROM tables('sums', as_of = '-1s')")]
            if time.time() - t < 0.9: return eq(got, [[[i, i - 1]], [[i - 1]]])  # or the machine was so busy that this says nothing
        raise AssertionError("never fast enough to tell")


def test_the_guides():
    """Every question in the guides gets an answer."""
    d = folder()
    for sub in ("sales", "logs/a"): os.makedirs(os.path.join(d, sub), exist_ok=True)
    with Server("--appendonly", "yes", "--sql-dir", d, "--sql-write", "yes") as s:
        c = s.conn()
        for i in range(20): c.call("HSET", "user:%d" % i, "name", "u%d" % i, "age", 20 + i, "plan", ("free", "pro")[i % 2], "land", ("de", "fr", "se")[i % 3])
        c.call("HSET", "page:1", "title", "x"); c.call("JSON.SET", "order:1", "$", '{"id":1,"sum":3.5}'); c.call("ZADD", "scores", 1, "a"); c.call("RPUSH", "jobs", "a")
        c.call("SADD", "tags", "a"); c.call("XADD", "events", "*", "kind", "x"); c.call("TS.ADD", "temp:1", "*", 20.5); c.call("SET", "page:x", "y")
        c.call("HSET", "stock:1", "item", "Pen", "pieces", 9)
        for i in range(3): c.call("HSET", "bull:mail:%d" % i, "data", '{"customer":"Ann"}', *(("failedReason", "mailbox full") if i else ()))
        for m, v in ((0, 3), (1, 9), (20, 4)): c.call("TS.ADD", "fridge:dairy", 1772320000000 + m * 60000, v)
        for did in ("look", "basket", "pay"): c.call("XADD", "visits", "*", "who", 986, "did", did, "came", "newsletter")
        then = between()
        c.call("HSET", "user:1", "plan", "free"); c.call("HSET", "stock:1", "pieces", 4)
        go = lambda q, *a, **k: tool("-p", str(s.port), "--csv", *a, q, cwd=d, **k)
        sale = "SELECT i AS id, i % 20 AS customer, (i * 1.5)::DOUBLE AS amount, DATE '2026-01-01' + (i % 300)::INTEGER AS day, ['de','fr','se'][i % 3 + 1] AS land FROM range(1000) r(i)"
        go(f"COPY ({sale}) TO 'sales.csv'; COPY ({sale}) TO 'report.xlsx'; COPY ({sale}) TO 'sales/2026-01.parquet'; COPY ({sale}) TO 'sales/2026-02.parquet'; COPY (SELECT 1 AS a) TO 'logs/a/x.json'; COPY (SELECT i AS id, 'n' || i AS name, 'Paris' AS city FROM range(3) r(i)) TO 'users.csv'")
        go(f"COPY ({sale}) TO 'shop.duckdb' (SHEET 'orders')")
        for n in ("app.sqlite", "app.db"): app(os.path.join(d, n)).close()
        c2 = sqlite3.connect(os.path.join(d, "notes.sqlite")); c2.executescript("create table notes(id integer primary key, text); insert into notes values (1, 'x')"); c2.close()
        go("COPY (SELECT 'rug' AS item, 3 AS pieces) TO 'south.xlsx'; COPY (SELECT 'north' AS region, 380000 AS plan) TO 'plan.xlsx'")
        c2 = sqlite3.connect(os.path.join(d, "people.sqlite")); c2.executescript("create table visitors(shop text, people integer); insert into visitors values ('north', 5)"); c2.close()
        os.makedirs(os.path.join(d, "more"), exist_ok=True)
        go("; ".join(f"COPY (SELECT day, land, amount FROM ({sale})) TO '{x}'" for x in ("january.csv", "orders.xlsx", "more/a.csv", "plan.csv")))
        n = 0
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../..")
        for guide in ("README.md", "docs/sql.md", "docs/formats.md"):
            for q in re.findall(r"```sql\n(.*?)```", open(os.path.join(root, guide)).read(), re.S):
                q = q.replace("'-1h'", f"'{then}'").replace("'2026-03-02T00:00:00Z'", f"'{then}'").replace("s3://shop/", "")
                if guide == "README.md": q = q.replace("app.sqlite", "people.sqlite")  # one with a single table
                # Tables of the server are made there, and one has a past.
                if "CREATE TABLE sales" in q: assert len(ask(c, q)) > 3; then = between(); ask(c, "DELETE FROM sales WHERE land = 'de'"); n += 1; continue
                try: got = go(q)
                except AssertionError as e: raise AssertionError(f"{guide}: {q}\n{e}")
                assert "COPY" in q or len(got.splitlines()) > 1, (guide, q, got); n += 1
        assert n > 4, n
        # what the table of the guide says about each function
        for q, want in (("keys('user:*')", "key,type,expires,bytes,items"), ("hashes('page:*')", "key,title"), ("fields('page:*')", "key,field,value"), ("json('order:*')", "key,id,sum"), ("strings('page:*')", "key,value"),
                        ("zset('scores')", "key,member,score"), ("list('jobs')", "key,index,value"), ("set('tags')", "key,member"), ("stream('events')", "key,id,time,kind"), ("series('temp:*')", "key,time,value")):
            got = go("SELECT * FROM " + q).splitlines(); eq((got[0], len(got) > 1), (want, True))


def test_buckets():
    d = folder()
    with S3() as b:
        env = {**b.env(), "AWS_ENDPOINT_URL_S3": b.url, "AWS_REGION": b.zone}
        for n in ("a.csv", "logs/2026-01.csv", "logs/2026-02.csv"): b.files["data/" + n] = open(d + "/" + n, "rb").read()
        b.files["data/big.csv"] = b"id,v\n" + b"".join(b"%d,%d\n" % (i, i * 3) for i in range(300000))
        go = lambda q: tool("--csv", q, env=env, cwd=d)
        eq(go("SELECT * FROM 's3://kv/data/a.csv'"), "id,name\n1,Ana\n2,Bo\n")
        eq(go("SELECT count(*) AS k, sum(n) AS s FROM 's3://kv/data/logs/*.csv'"), "k,s\n3,6\n")
        eq(go("SELECT count(*) AS k, sum(v) AS s FROM 's3://kv/data/big.csv'"), "k,s\n300000,%d\n" % (3 * sum(range(300000))))
        # The database of an app, first by itself, then with the log that has its newest rows.
        c = app(d + "/s3.db", "pragma journal_mode=wal", "pragma wal_autocheckpoint=0"); c.execute("insert into users values (8, 'Di', null)")
        for end, n in (("", 3), ("-wal", 4)):
            b.files["data/app.db" + end] = open(d + "/s3.db" + end, "rb").read()
            eq(go("ATTACH 's3://kv/data/app.db' AS x; SELECT count(*) AS n FROM x.users"), "n\n%d\n" % n)
        c.close()
        go("COPY (SELECT id FROM 's3://kv/data/big.csv' WHERE id < 5) TO 's3://kv/out/few.csv'")
        eq(b.files["out/few.csv"], b"id\n0\n1\n2\n3\n4\n")
        b.whole = True
        eq(go("SELECT count(*) AS k FROM 's3://kv/data/a.csv'"), "k\n2\n")
        assert "not found" in tool("SELECT * FROM 's3://kv/none.csv'", env=env, bad=True).lower()
        assert "AWS_ACCESS_KEY_ID" in tool("SELECT * FROM 's3://kv/none.csv'", env={"AWS_ACCESS_KEY_ID": ""}, bad=True)
        with Server("--sql-buckets", "yes", "--s3-endpoint", b.url, "--s3-access-key-id", b.key, "--s3-secret-access-key", b.secret) as s:
            eq(ask(s.conn(), "SELECT count(*) FROM 's3://kv/data/a.csv'"), [[2]])
            fails(s.conn().call("SQL", "COPY (SELECT 1) TO 's3://kv/x.csv'"), "ERR Permission Error")


if __name__ == "__main__":
    main(globals())
