#!/usr/bin/env python3
"""The C library from Python: the binding in examples/, the same files as the server's, SIGKILL in the middle."""
import os, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "../../examples/embed"), os.path.join(HERE, "../behave")]
import rig
from rig import Server, eq, main
from bloodkv import BloodKV, Error


def folder(): return tempfile.mkdtemp(prefix="bloodkv-test-")


def objects(f, start=""):
    try: f()
    except Error as e: assert str(e).startswith(start), e
    else: raise AssertionError("no objection")


def test_every_type():
    with BloodKV() as db:
        eq(db("SET", b"\x00\xff", "é"), "OK"); eq(db("GET", b"\x00\xff"), "é".encode())
        db("HSET", "h", "f", 1); db("RPUSH", "l", "a", "b"); db("ZADD", "z", 1.5, "m"); db("XADD", "s", "1-1", "k", "v"); db("JSON.SET", "j", "$", '{"a":[1,2]}'); db("VADD", "v", "VALUES", 2, 1, 0, "e")
        eq(db("HGETALL", "h"), [b"f", b"1"]); eq(db("LRANGE", "l", 0, -1), [b"a", b"b"]); eq(db("ZSCORE", "z", "m"), b"1.5"); eq(db("XLEN", "s"), 1); eq(db("JSON.GET", "j", "$.a[0]"), b"[1]"); eq(db("VSIM", "v", "ELE", "e"), [b"e"])
        eq(db("TYPE", "z"), "zset"); eq(db("DBSIZE"), 7); eq(sorted(db("SCAN", 0, "COUNT", 100)[1])[:2], [b"\x00\xff", b"h"])
        eq(db("BLPOP", "none", 0), None)  # nobody else could ever fill it
        assert db("LOCK", "door", "me", 10000) > 0; eq(db("LOCK", "door", "you", 10000), None)
        assert db("MEMORY", "USAGE", "l") > 0 and db("COMMAND", "COUNT") > 290
        names = db("COMMAND", "DOCS")[::2]; eq(db("COMMAND", "COUNT"), len(names)); assert b"table._make" not in names and b"zadd" in names
        objects(lambda: db("INCR", "l"), "WRONGTYPE"); objects(lambda: db("GET"), "ERR wrong number"); objects(lambda: db("SUBSCRIBE", "x"), "ERR 'subscribe' needs the server")


def test_transactions():
    with BloodKV() as db:
        eq(db.all([["MULTI"], ["SET", "a", 1], ["SELECT", 3], ["SET", "a", 2], ["LPUSH", "a", 1], ["EXEC"]])[-1][:3], ["OK", "OK", "OK"])
        eq(db("GET", "a"), b"2"); db("SELECT", 0); eq(db("GET", "a"), b"1")
        r = db.all([["MULTI"], ["SET", "a", 9], ["NOPE"], ["EXEC"]]); assert str(r[-1]).startswith("EXECABORT"), r
        eq(db("GET", "a"), b"1"); objects(lambda: db("SELECT", 16), "ERR DB index")


def test_keys_run_out():
    with BloodKV() as db:
        db.all([["SET", "k%d" % i, "x", "PX", 30] for i in range(3000)]); db("SET", "stays", 1)
        time.sleep(0.05); eq(db("GET", "k1"), None)
        for _ in range(3): time.sleep(0.1); db("PING")
        eq(db("DBSIZE"), 1)


def test_the_past():
    d = folder()
    with BloodKV(d) as db:
        db("SET", "a", "one"); time.sleep(0.05); db("SET", "a", "two")
        eq([c[1] for c in db("HISTORY", "a")], [[b"SET", b"a", b"two"], [b"SET", b"a", b"one"]])
        eq([c[1:] for c in db("HISTORY", "a", "PREVIEW", 2)], [[[b"SET", b"a", b"tw"], [3, 1, 3]], [[b"SET", b"a", b"on"], [3, 1, 3]]])
        t = db("HISTORY", "a")[1][0] + 1
        eq(db("ASOF", t, "GET", "a"), b"one"); eq(db("REVERT", "a", t), "OK"); eq(db("GET", "a"), b"one")
        objects(lambda: db("ASOF", t, "DEL", "a"), "ERR ASOF takes")
        # Changes in one go have the same time, or nearly, and names of their own.
        for k in ("q", "r"): db.all([["QPUSH", k, "job", "ID", "j1"], ["QPOP", k], ["DEL", k], ["SET", k, "x"]])
        v = {k: [i.decode() for i, _ in db("HISTORY", k, "WITHIDS")] for k in "qr"}
        eq([int(i.split("-")[0]) for i in v["q"]], [x for x, _ in db("HISTORY", "q")]); eq(len({*v["q"], *v["r"]}), 8)
        eq([db("ASOF", i, "TYPE", "q") for i in v["q"]], ["string", "none", "jobs", "jobs"])
        ready = lambda i: db("ASOF", i, "QINFO", "q")[1]
        eq((ready(v["q"][3]), ready(v["q"][2])), (1, 0)); eq(db("REVERT", "r", v["r"][3]), "OK"); eq(db("QINFO", "r")[1], 1)
        # A key whose time is over comes back without an end, and the answer says so. One that still has time keeps it.
        db("SET", "late", "x", "PX", 60); db("SET", "far", "x", "EX", 600); time.sleep(0.02); t = int(time.time() * 1000); time.sleep(0.07); eq(db("EXISTS", "late"), 0); end = db("PEXPIRETIME", "far"); db("DEL", "far")
        eq([db("REVERT", k, t) for k in ("late", "far", "none")], ["OK, without an expiry: the old one has passed", "OK", "OK"]); eq((db("GET", "late"), db("PTTL", "late"), db("PEXPIRETIME", "far")), (b"x", -1, end))
        db("HSET", "h", "f", 1, "g", 2); db("HPEXPIRE", "h", 40, "FIELDS", 2, "f", "g"); db("LOCK", "l", "ann", 40); time.sleep(0.01); t = int(time.time() * 1000); time.sleep(0.05)
        eq([db("REVERT", k, t) for k in "hl"], ["OK, 2 fields without an expiry: the old ones have passed", "OK, but the lock is not back: its time has passed"]); eq((db("HLEN", "h"), db("HPTTL", "h", "FIELDS", 2, "f", "g"), db("LOCKINFO", "l")), (2, [-1, -1], None))
        t = db("LOCK", "l", "ann", 600_000); time.sleep(0.01); now = int(time.time() * 1000); db("UNLOCK", "l", "ann"); mine = db("LOCK", "l", "ben", 600_000); eq(mine > t, True)
        for x in (now, now - 300_000): objects(lambda: db("REVERT", "l", x), "ERR somebody holds this lock now, and REVERT does not take it from them"); eq(db("LOCKINFO", "l")[1:4:2], [b"ben", mine])
        db("UNLOCK", "l", "ben"); eq((db("REVERT", "l", now), db("LOCKINFO", "l")[1:4:2]), ("OK", [b"ann", t])); db("DEL", "l"); t = now
        r = db.all([["MULTI"], ["REVERT", "late", t], ["EXEC"]]); assert str(r[-1][0]).startswith("ERR"), r
        objects(lambda: db("ASOF", v["r"][0] + "9", "GET", "r"), "ERR there is no change"); objects(lambda: db("REVERT", "r", v["r"][0] + "x"), "ERR a change is named by")
    # The same names after the folder was closed and opened, here or by the server.
    with BloodKV(d) as db: eq([i.decode() for i, _ in db("HISTORY", "q", "WITHIDS")], v["q"]); eq(ready(v["q"][3]), 1); eq((db("GET", "late"), db("PTTL", "late")), (b"x", -1))
    with Server(dir=d) as s: eq([i.decode() for i, _ in s.conn().call("HISTORY", "q", "WITHIDS")], v["q"]); eq(s.conn().call("ASOF", v["q"][3], "QINFO", "q")[1], 1)
    with BloodKV() as db: objects(lambda: db("HISTORY", "a"), "ERR the past is only kept in files")


def test_search():
    d = folder()
    with BloodKV(d) as db:
        for i in range(2000): db("HSET", "a:%d" % i, "t", "red shoes" if i % 2 else "a lamp", "n", i)
        eq(db("FT.CREATE", "x", "PREFIX", 1, "a:", "SCHEMA", "t", "TEXT", "n", "NUMERIC"), "OK")
        eq(db("FT.SEARCH", "x", "shoe @n:[0 9]", "NOCONTENT")[0], 5); db("DEL", "a:1")
    with BloodKV(d) as db: eq(db("FT.SEARCH", "x", "shoe @n:[0 9]", "LIMIT", 0, 0), [4]); eq(db("FT._LIST"), ["x"]); db("FT.SUGADD", "s", "Shoe", 2); db("FT.SUGADD", "s", "shop", 1)
    with BloodKV(d) as db: eq(db("FT.SUGGET", "s", "SHO"), [b"Shoe", b"shop"])


def test_server_and_library_share_files():
    d = folder()
    with BloodKV(d) as db:
        db.all([["SET", "k%d" % i, i] for i in range(500)]); eq(db("SAVE"), "OK"); db("DEL", "k1"); db("SELECT", 5); db("RPUSH", "l", "x")
    s = Server(dir=d); c = s.client()
    eq(c.call("dbsize"), 498 + 1); eq(c.call("get", "k7"), b"7"); c.call("select", 5); eq(c.call("lrange", "l", 0, -1), [b"x"])
    c.call("function", "load", "#!lua name=lib\nredis.register_function('f', function() return 1 end)"); c.call("rpush", "l", "y")
    try: BloodKV(d)
    except Error as e: assert "another program uses" in str(e)
    else: raise AssertionError("two at once")
    eq(s.stop(), 0)
    with BloodKV(d) as db:
        db("SELECT", 5); eq(db("LRANGE", "l", 0, -1), [b"x", b"y"]); eq(db("SAVE"), "OK")
    s.start(); eq(s.client().call("fcall", "f", 0), 1)  # what the library cannot use, it keeps
    eq(s.stop(), 0)


def test_encrypted_files_are_left_to_the_server():
    d = folder()
    os.environ["BLOODKV_ENCRYPTION_KEY"] = "ab" * 32
    try: s = Server(dir=d)
    except RuntimeError as e:
        assert "the static one" in str(e), e; print("     left out: the static build cannot encrypt"); return
    finally: del os.environ["BLOODKV_ENCRYPTION_KEY"]
    s.client().call("set", "a", 1); eq(s.stop(), 0)
    had = {f: open(os.path.join(d, f), "rb").read() for f in os.listdir(d)}
    try: BloodKV(d)
    except Error as e: assert "is encrypted, and only the server and its tools can read that" in str(e), e
    else: raise AssertionError("it opens encrypted files")
    eq({f: open(os.path.join(d, f), "rb").read() for f in os.listdir(d)}, had)


def test_kill():
    """A program that dies loses nothing that was answered."""
    code = "import sys; from bloodkv import BloodKV\ndb = BloodKV(sys.argv[1])\nfor i in range(10**9): db.all([['INCR', 'n'], ['RPUSH', 'l', i]]); sys.stdout.write('%d\\n' % (i + 1)); sys.stdout.flush()"
    d, had = folder(), 0
    for _ in range(4):
        p = subprocess.Popen([sys.executable, "-c", code, d], stdout=subprocess.PIPE, env={**os.environ, "PYTHONPATH": os.path.join(HERE, "../../examples/embed")})
        time.sleep(0.6); p.kill(); said = p.stdout.read().split(b"\n")[:-1]; p.wait()
        with BloodKV(d) as db: n, l = int(db("GET", "n")), db("LLEN", "l")
        eq(n, l); assert had + len(said) <= n <= had + len(said) + 1, (had, len(said), n); had = n
    assert had > 1000, had


def test_big_logs_are_folded():
    d = folder()
    with BloodKV(d) as db:
        for i in range(90): db.all([["SET", "k%d" % (i % 3), os.urandom(1 << 20)]])
        assert any(f.startswith("snap-") for f in os.listdir(d)), os.listdir(d)
        want = [db("GET", "k%d" % i) for i in range(3)]
    with BloodKV(d) as db: eq([db("GET", "k%d" % i) for i in range(3)], want)



def test_what_is_deleted_is_given_back():
    try: import resource
    except ImportError: return  # Windows has no such thing
    most = lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // (1 << 20 if sys.platform == "darwin" else 1 << 10)
    big = ["x" * 100] * 1000
    with BloodKV() as db:
        ways = [["RPUSH", "k", *big]], [["SADD", "k", *("%d%s" % (i, "x" * 90) for i in range(1000))]], [["HSET", "k", *(x for i in range(500) for x in ("f%d" % i, "x" * 180))]], [["JSON.SET", "k", "$", '["%s"]' % '","'.join(big)]]
        ends = [["DEL", "k"]], [["PEXPIRE", "k", 0]], [["SET", "k", 1], ["DEL", "k"]], [["FLUSHALL"]]
        for i in range(100): db.all([*ways[i % 4], *ends[i // 4 % 4]])
        had = most()
        for i in range(1600): db.all([*ways[i % 4], *ends[i // 4 % 4]])
        eq(db("DBSIZE"), 0)
        assert most() - had < 40, (had, most())


if __name__ == "__main__": main(globals())
