"""Time series. How each command answers is compared with the module of a real Redis in tests/fuzz.py; here it is about
what a server has to do with such values: rules between keys in different places, crashes, replicas, time travel, limits."""
import random, struct, threading
from rig import *

rnd = random.Random(12)
DEBUG = ("--enable-debug-command", "yes")
HOWS = ["avg", "sum", "min", "max", "range", "count", "first", "last", "std.p", "std.s", "var.p", "var.s", "twa", "countall"]


def digest(r):
    return r.call("DEBUG", "DIGEST")


def ok(*got):
    assert not [x for x in got if isinstance(x, Err)], got


def start(r, n=4):
    """Series with rules to others, which are in shards of their own most of the time."""
    for i in range(n):
        ok(r.call("TS.CREATE", "s%d" % i, "CHUNK_SIZE", 128, "LABELS", "room", i % 2, "unit", "C"))
        for j, how in enumerate(("avg", "twa", "max")):
            ok(r.call("TS.CREATE", "s%d:%s" % (i, how), "LABELS", "room", i % 2, "of", how), r.call("TS.CREATERULE", "s%d" % i, "s%d:%s" % (i, how), "AGGREGATION", how, (50, 200, 1000)[j]))


def feed(r, at, n=30, many=4):
    """Samples that go on, and now and then one that comes too late, one that is deleted, or a rule that changes."""
    for _ in range(n):
        at += rnd.randrange(1, 60)
        x = rnd.random()
        k = "s%d" % rnd.randrange(many)
        if x < 0.5: ok(r.call("TS.MADD", *sum((["s%d" % i, at, round(rnd.gauss(20, 5), 1)] for i in range(many)), [])))
        elif x < 0.7: ok(r.call("TS.ADD", k, max(0, at - rnd.randrange(3000)), 7, "ON_DUPLICATE", "SUM"))
        elif x < 0.8: ok(r.call("TS.DEL", k, at - rnd.randrange(3000), at - rnd.randrange(1000)))
        elif x < 0.9: r.call("TS.INCRBY", k, 1.5, "TIMESTAMP", at)
        elif x < 0.95: r.call("TS.DELETERULE", k, k + ":max"); r.call("TS.CREATERULE", k, k + ":max", "AGGREGATION", rnd.choice(HOWS), 100)
        else: r.call("RENAME", k, "moved"); r.call("RENAME", "moved", k)
    return at


def answers(r):
    keys = sorted(r.call("KEYS", "*"))
    return [r.call("TS.INFO", k)[:2] + r.call("TS.INFO", k)[4:] for k in keys] + [r.call("TS.RANGE", k, "-", "+", "LATEST") for k in keys] + [r.call("TS.MRANGE", "-", "+", "LATEST", "AGGREGATION", "sum,twa", 500, "FILTER", "room=(0,1)")]


def test_a_sensor(r):
    eq(r.call("TS.CREATE", "temp", "RETENTION", 60000, "LABELS", "room", "kitchen"), "OK")
    eq(r.call("TS.CREATE", "temp:min", "LABELS", "room", "kitchen", "of", "min"), "OK")
    eq(r.call("TS.CREATERULE", "temp", "temp:min", "AGGREGATION", "avg", 1000), "OK")
    eq(r.call("TS.MADD", "temp", 100, 20, "temp", 600, 22, "temp", 1500, 30), [100, 600, 1500])
    eq(r.call("TS.RANGE", "temp:min", "-", "+"), [[0, "21"]])
    eq(r.call("TS.RANGE", "temp:min", "-", "+", "LATEST"), [[0, "21"], [1000, "30"]])
    eq(r.call("TS.MGET", "SELECTED_LABELS", "of", "FILTER", "room=kitchen"), [[b"temp", [[b"of", None]], [1500, "30"]], [b"temp:min", [[b"of", b"min"]], [0, "21"]]])
    eq(r.call("TS.MRANGE", "-", "+", "AGGREGATION", "max", 1000, "FILTER", "room=kitchen", "of="), [[b"temp", [], [[0, "22"], [1000, "30"]]]])
    fails(r.call("TS.ADD", "temp", 600, 5), "ERR TSDB: Error at upsert")
    fails(r.call("GET", "temp"), "WRONGTYPE")
    now = r.call("TS.ADD", "temp", "*", 1)
    assert abs(now - time.time() * 1000) < 2000
    fails(r.call("TS.ADD", "temp", now - 60001, 5), "ERR TSDB: Timestamp is older than retention")


def test_types_and_names(r):
    r.call("TS.ADD", "a", 1, 2); r.call("SET", "s", 1)
    eq(r.call("TYPE", "a"), "TSDB-TYPE")
    eq(r.call("OBJECT", "ENCODING", "a"), b"raw")
    for name in ("TSDB-TYPE", "tsdb-type"): eq(r.call("SCAN", 0, "TYPE", name, "COUNT", 100), [b"0", [b"a"]])
    was = r.call("MEMORY", "USAGE", "a")
    for i in range(10000): r.send("TS.ADD", "a", 1000 * i + 1000, 20 + i // 100 % 5)
    for i in range(10000): r.read()
    assert was + 1000 < r.call("MEMORY", "USAGE", "a") < was + 10000 * 2, r.call("MEMORY", "USAGE", "a")
    r.call("TS.CREATE", "b", "ENCODING", "UNCOMPRESSED"); eq(r.call("TS.INFO", "b")[14:16], ["chunkType", "uncompressed"])


def test_rules_follow_their_keys(r):
    r.call("TS.CREATE", "a"); r.call("TS.CREATE", "b"); r.call("TS.CREATERULE", "a", "b", "AGGREGATION", "sum", 10)
    rules = lambda k: r.call("TS.INFO", k)[r.call("TS.INFO", k).index("rules") + 1]
    source = lambda k: r.call("TS.INFO", k)[r.call("TS.INFO", k).index("sourceKey") + 1]
    r.call("RENAME", "a", "a2"); r.call("RENAME", "b", "b2")
    eq((rules("a2"), source("b2")), ([[b"b2", 10, "SUM", 0]], b"a2"))
    r.call("TS.MADD", "a2", 1, 5, "a2", 11, 6)
    eq(r.call("TS.RANGE", "b2", "-", "+"), [[0, "5"]])
    eq(r.call("COPY", "a2", "a3"), 1); eq((rules("a3"), source("a3")), ([], None))
    fails(r.call("TS.CREATERULE", "b2", "a3", "AGGREGATION", "sum", 10), "ERR TSDB: the source key already has a source rule")
    r.call("DEL", "b2"); eq(rules("a2"), [])
    eq(r.call("TS.ADD", "a2", 21, 7), 21); eq(r.call("EXISTS", "b2"), 0)
    r.call("TS.CREATE", "b2"); r.call("TS.CREATERULE", "a2", "b2", "AGGREGATION", "sum", 10); r.call("PEXPIRE", "a2", 5); time.sleep(0.02)
    eq(source("b2"), None)


def test_labels_are_found_wherever_the_key_goes(r):
    find = lambda *f: r.call("TS.QUERYINDEX", *(f or ("room=1",)))
    for i in range(300): r.call("TS.CREATE", "k%d" % i, "LABELS", "room", i % 3, "n", i)
    eq(len(find()), 100)
    eq(find("n=(4,5,7)", "room=1"), [b"k4", b"k7"])
    r.call("DEL", "k1"); r.call("RENAME", "k4", "q4"); r.call("SET", "k7", "x"); r.call("TS.ALTER", "k10", "LABELS", "room", 9); r.call("PEXPIRE", "k13", 5); time.sleep(0.02)
    eq(len(find()), 96); eq(find("n=(1,4,7,10,13)"), [b"q4"])
    r.call("SELECT", 1); eq(find(), []); r.call("TS.CREATE", "other", "LABELS", "room", 1); eq(find(), [b"other"])
    r.call("SWAPDB", 0, 1); eq(len(find()), 96); r.call("SELECT", 0); eq(find(), [b"other"]); r.call("MOVE", "other", 1)
    eq(find(), []); r.call("SELECT", 1); eq(len(find()), 97)
    r.call("FLUSHDB"); eq(find(), []); r.call("SELECT", 0)
    fails(find("room!=1"), "ERR TSDB: please provide at least one matcher")


def test_values_move_about(r):
    start(r, 2); feed(r, 100000, 200, 2)
    keys = ["s0", "s1", "s0:avg", "s1:twa"]
    read = lambda k: [r.call("TS.RANGE", k, "-", "+"), r.call("TS.INFO", k)[2 * 5:16], r.call("TS.INFO", k)[18:20]]
    for k in keys:
        want = read(k)
        eq(r.call("COPY", k, "x"), 1); eq(r.call("RENAME", "x", "y"), "OK"); eq(read("y"), want)
        eq(r.call("RESTORE", "z", 0, r.call("DUMP", "y")), "OK"); eq(read("z"), want)
        r.call("DEL", "x", "y", "z")


def crc(d):
    c = 0
    for b in d:
        c ^= b
        for _ in range(8): c = (c >> 1) ^ (0x95AC9329AC4BC9B5 if c & 1 else 0)
    return struct.pack("<Q", c)


def test_a_broken_payload(r):
    start(r, 1); feed(r, 100000, 100, 1); r.call("TS.CREATE", "raw", "ENCODING", "UNCOMPRESSED", "CHUNK_SIZE", 48, "LABELS", "room", 5)
    for i in range(20): r.call("TS.ADD", "raw", i, i)
    was = digest(r)
    for k in ("s0", "s0:avg", "raw"):
        d = r.call("DUMP", k)
        tail = d[-10:-8]; d = d[:-10]
        for n in range(1, len(d), 7):
            x = d[:n] + tail
            fails(r.call("RESTORE", k, 0, x + crc(x), "REPLACE"), "ERR Bad data format")
        eq(digest(r), was)
        # Any byte may be another: an answer has to come, and the server has to live on.
        for _ in range(400):
            x = bytearray(d); x[rnd.randrange(len(x))] = rnd.randrange(256); x += tail
            if r.call("RESTORE", "f", 0, bytes(x) + crc(x), "REPLACE") == "OK":
                for c in (["TS.INFO", "f", "DEBUG"], ["TS.GET", "f"], ["TS.RANGE", "f", "-", "+", "AGGREGATION", "avg,twa", 10], ["TS.REVRANGE", "f", "-", "+", "COUNT", 5], ["TS.QUERYINDEX", "room=0"],
                          ["TS.ADD", "f", 5, 1, "ON_DUPLICATE", "LAST"], ["TS.ADD", "f", "*", 1], ["TS.DEL", "f", 3, 100], ["TS.ALTER", "f", "LABELS", "a", "b"], ["COPY", "f", "g", "REPLACE"]): r.call(*c)
        r.call("DEL", "f", "g")
    eq(r.call("PING"), "PONG"); eq(digest(r), was)


def test_after_a_crash_and_in_a_replica():
    with Server(*DEBUG, "--appendfsync", "always") as s, Server(*DEBUG) as t:
        r = s.conn(); start(r); at = 10000
        q = t.conn(); q.call("REPLICAOF", "127.0.0.1", s.port)
        for _ in range(3):
            at = feed(r, at, 60)
            r.call("MULTI"); r.call("TS.ADD", "s0", at + 5000, 1); r.call("RENAME", "s1", "s1x"); r.call("TS.ADD", "s1x", at + 9000, 3); r.call("RENAME", "s1x", "s1"); ok(*r.call("EXEC"))
            ok(r.call("EVAL", "for i = 1, 20 do redis.call('TS.ADD', KEYS[1], ARGV[1] + i * 100, i) end return redis.call('TS.RANGE', KEYS[2], '-', '+')", 2, "s2", "s2:avg", at + 5000))
            at += 10000
            ok(r.call("CONFIG", "SET", "ts-compaction-policy", "sum:1s:0m;max:2s:1h", "ts-chunk-size-bytes", rnd.choice([64, 256])))
            for i in range(30): ok(r.call("TS.ADD", "auto%d" % at, at + i * 300, i, "LABELS", "room", 0))
            assert len(r.call("TS.RANGE", "auto%d_SUM_1000" % at, "-", "+")) in (8, 9)
            ok(q.call("TS.MRANGE", "-", "+", "LATEST", "FILTER", "room=0"), r.call("CONFIG", "SET", "ts-compaction-policy", ""))
            until(lambda: digest(q) == digest(r), 15)
            want, d = answers(r), digest(r)
            eq(answers(q), want)
            s.kill(); s.start(); r = s.conn()
            eq(digest(r), d)
            eq(answers(r), want)
        r.call("BGREWRITEAOF"); until(lambda: b"aof_rewrite_in_progress:0" in r.call("INFO", "persistence"), 20)
        s.kill(); s.start(); r = s.conn(); eq(answers(r), want)
        at = feed(r, at, 40); d = digest(r); want = answers(r)
        s.kill(); s.start(); r = s.conn()
        eq(digest(r), d); eq(answers(r), want)


def test_rules_while_others_write():
    """Writers in many places at once, rules that come and go, and transactions: nothing locks up or gets lost."""
    with Server(*DEBUG, "--threads", "4") as s, Server(*DEBUG) as t:
        r = s.conn(); q = t.conn(); q.call("REPLICAOF", "127.0.0.1", s.port)
        for i in range(8):
            for k in ("w%d" % i, "w%d:sum" % i, "w%d:n" % i): r.call("TS.CREATE", k, "LABELS", "all", 1)
            r.call("TS.CREATERULE", "w%d" % i, "w%d:sum" % i, "AGGREGATION", "sum", 10); r.call("TS.CREATERULE", "w%d" % i, "w%d:n" % i, "AGGREGATION", "count", 100)
        bad, stop = [], threading.Event()

        def write(i):
            c = s.conn(timeout=60)
            try:
                for at in range(0, 6000, 30):
                    got = c.many([["TS.ADD", "w%d" % i, at + j, 1] for j in range(0, 30, 3)] + [["TS.MADD", "w%d" % i, at + 28, 1, "x%d" % (i % 3), "*", 1], ["MULTI"], ["TS.ADD", "w%d" % i, at + 29, 1], ["GET", "x"], ["EXEC"]])
                    if [x for x in got[:10] + got[-1] if isinstance(x, Err)]: bad.append(got)
            except Exception as e: bad.append(e)

        def disturb():
            c = s.conn(timeout=60)
            try:
                while not stop.is_set():
                    c.call("TS.CREATE", "d1"); c.call("TS.CREATERULE", "w1", "d1", "AGGREGATION", "avg", 5); c.call("RENAME", "d1", "d2"); c.call("TS.MRANGE", "-", "+", "LATEST", "AGGREGATION", "sum", 100, "FILTER", "all=1", "GROUPBY", "all", "REDUCE", "sum")
                    c.call("TS.NRANGE", 2, "w1:sum", "w2:sum", "-", "+", "LATEST"); c.call("TS.DELETERULE", "w1", "d2"); c.call("DEL", "d2"); c.call("EVAL", "return redis.call('TS.GET', KEYS[1], 'LATEST')", 1, "w3:sum")
            except Exception as e: bad.append(e)
        ts = [threading.Thread(target=write, args=(i,)) for i in range(8)]; d = threading.Thread(target=disturb); d.start()
        for x in ts: x.start()
        for x in ts: x.join()
        stop.set(); d.join()
        assert not bad, bad[:2]
        for i in range(8):
            for k, span in (("w%d:sum", 10), ("w%d:n", 100)):
                want = {}
                for at in range(6000):
                    if at % 30 % 3 == 0 or at % 30 > 27: want[at // span * span] = want.get(at // span * span, 0) + 1
                assert r.call("TS.RANGE", k % i, "-", "+", "LATEST") == [[at, str(n)] for at, n in want.items()], (k, i)
        until(lambda: digest(q) == digest(r), 15)
        want = digest(r); s.kill(); s.start(); eq(digest(s.conn()), want)


def test_how_it_was():
    with Server(*DEBUG) as s:
        r = s.conn(); start(r, 2); feed(r, 100000, 100, 2)
        ask = [("TS.RANGE", "s0", "-", "+"), ("TS.INFO", "s0"), ("TS.RANGE", "s0:avg", "-", "+", "LATEST"), ("TS.GET", "s1:twa", "LATEST"), ("TS.INFO", "s1:max")]
        see = lambda f: [f(*c) if c[0] != "TS.INFO" else f(*c)[4:] for c in ask]
        moment = lambda: (time.sleep(0.01), int(r.call("TIME")[0]) * 1000 + int(r.call("TIME")[1]) // 1000, time.sleep(0.01))[1]
        want, t = see(r.call), moment()
        feed(r, 200000, 50, 2); r.call("DEL", "s0:avg"); assert see(lambda *c: r.call(*c) if r.call("EXISTS", c[1]) else [0] * 9) != want
        eq(see(lambda *c: r.call("ASOF", t, *c)), want)
        r.call("BGREWRITEAOF"); until(lambda: b"aof_rewrite_in_progress:0" in r.call("INFO", "persistence"), 20)
        eq(see(lambda *c: r.call("ASOF", t, *c)), want)
        # Right after a snapshot no command says any more what belongs together.
        r.call("TS.CREATE", "s0:avg"); r.call("TS.CREATERULE", "s0", "s0:avg", "AGGREGATION", "avg", 50); r.call("TS.ADD", "s0", 300000, 5)
        r.call("BGREWRITEAOF"); until(lambda: b"aof_rewrite_in_progress:0" in r.call("INFO", "persistence"), 20)
        want, t = see(r.call), moment(); r.call("TS.ADD", "s0", 400000, 5)
        eq(see(lambda *c: r.call("ASOF", t, *c)), want)
        assert [x[1][0] for x in r.call("HISTORY", "s0")][0].upper() == b"TS.ADD", r.call("HISTORY", "s0")
        eq(r.call("REVERT", "s0", t), "OK")
        eq(r.call("TS.RANGE", "s0", "-", "+"), want[0])


def test_what_is_too_much():
    with Server(*DEBUG, "--maxmemory", "30mb", "--maxmemory-policy", "allkeys-lru") as s:
        r = s.conn(timeout=60)
        r.call("TS.ADD", "a", 0, 1, "LABELS", "x", 1); r.call("TS.ADD", "a", 2**62, 1, "LABELS", "x", 1); r.call("TS.ADD", "b", 5, 1, "LABELS", "x", 1)
        t = time.time()
        for c in (("TS.RANGE", "a", "-", "+"), ("TS.REVRANGE", "a", "-", "+"), ("TS.MRANGE", "-", "+", "FILTER", "x=1"), ("TS.NRANGE", 2, "a", "b", "-", "+")):
            i = c.index("FILTER") if "FILTER" in c else len(c)
            fails(r.call(*c[:i], "AGGREGATION", *["count"] * (2 if c[0] == "TS.NRANGE" else 1), 1, "EMPTY", *c[i:]), "ERR TSDB: too many empty buckets")
            fails(r.call(*c[:i], "AGGREGATION", *["twa"] * (2 if c[0] == "TS.NRANGE" else 1), 1, "EMPTY", *c[i:]), "ERR TSDB: too many empty buckets")
            assert not isinstance(r.call(*c[:i], "COUNT", 5, "AGGREGATION", *["last"] * (2 if c[0] == "TS.NRANGE" else 1), 1, "EMPTY", *c[i:]), Err)
        assert time.time() - t < 10, time.time() - t
        fails(r.call("TS.CREATE", "big", "CHUNK_SIZE", 2**40), "ERR TSDB: CHUNK_SIZE")
        fails(r.call("TS.NRANGE", 2**62, "a", "-", "+")); fails(r.call("TS.NRANGE", -1, "a", "-", "+"))
        r.call("CONFIG", "SET", "ts-chunk-size-bytes", 1048576)
        for i in range(200):  # a chunk takes the room that its samples need, and what fits makes room for itself
            ok(r.call("TS.ADD", "k%d" % i, 1, 1, "LABELS", "k", i, "y", "z" * 1000))
        eq(r.call("DBSIZE"), 202)
        eq(len(r.call("TS.QUERYINDEX", "k!=", "y=" + "z" * 1000)), 200)
        r.call("CONFIG", "SET", "ts-chunk-size-bytes", 4096)
        for i in range(300): ok(*r.many([["TS.ADD", "k%d" % i, j * 1000 + rnd.randrange(900), rnd.random()] for j in range(15000)][:100]), r.call("SET", "fill%d" % i, "x" * 200000))
        assert int(next(l for l in r.call("INFO", "memory").decode().splitlines() if l.startswith("used_memory:")).split(":")[1]) < 32 << 20
        eq(r.call("TS.QUERYINDEX", "k!=", "y=" + "z" * 1000), sorted(k for k in r.call("KEYS", "k*") if r.call("TS.INFO", k)[19]))


def test_waiting_for_samples():
    with Server(*DEBUG) as s, Server(*DEBUG) as t:
        r, w = s.conn(), s.conn()
        r.send("TS.READ", "a", "$", "BLOCK", 5000, 2); time.sleep(0.05)
        w.call("TS.ADD", "a", 5, 1); time.sleep(0.05); eq(w.call("INFO", "clients").decode().count("blocked_clients:1"), 1)
        w.call("TS.ADD", "a", 7, 2); eq(r.read(), [[5, "1"], [7, "2"]])
        r.send("TS.READ", "a", "+", "BLOCK", 100, 5); eq(r.read(), [[7, "2"]])
        r.send("TS.READ", "a", "$", "BLOCK", 50, 1, "MAX_COUNT", 1); eq(r.read(), [])
        # A rule writes, too.
        w.call("TS.CREATE", "sum"); w.call("TS.CREATERULE", "a", "sum", "AGGREGATION", "sum", 10)
        r.send("TS.READ", "sum", "$", "BLOCK", 5000, 1); time.sleep(0.05); w.call("TS.ADD", "a", 8, 3); w.call("TS.ADD", "a", 20, 1); eq(r.read(), [[0, "3"]])
        r.send("TS.READ", "sum", "$", "BLOCK", 5000, 1); time.sleep(0.05); w.call("DEL", "sum"); eq(r.read(), [])
        me = r.call("CLIENT", "ID")
        r.send("TS.READ", "a", "$", "BLOCK", 5000, 1); time.sleep(0.05); eq(w.call("CLIENT", "UNBLOCK", me), 1); eq(r.read(), [])
        r.send("TS.READ", "a", "$", "BLOCK", 5000, 1); time.sleep(0.05); eq(w.call("CLIENT", "UNBLOCK", me, "ERROR"), 1); fails(r.read(), "UNBLOCKED")
        r.call("MULTI"); r.call("TS.READ", "a", "$", "BLOCK", 5000, 1); fails(r.call("EXEC")[0], "TSDB: blocking TS.READ")
        q = t.conn(); q.call("REPLICAOF", "127.0.0.1", s.port); until(lambda: digest(q) == digest(w))
        q.send("TS.READ", "a", "$", "BLOCK", 5000, 1); time.sleep(0.05); w.call("TS.ADD", "a", 30, 9); eq(q.read(), [[30, "9"]])


def test_who_may_read_what():
    with Server(*DEBUG) as s:
        r = s.conn()
        for k in ("a:1", "a:2", "b:1"): r.call("TS.CREATE", k, "LABELS", "room", 1, k[0], 1); r.call("TS.ADD", k, 1, 1)
        r.call("ACL", "SETUSER", "u", "on", ">p", "+@all", "~a:*"); r.call("ACL", "SETUSER", "v", "on", ">p", "+@read", "~*", "-@timeseries")
        u = s.conn(); u.call("AUTH", "u", "p")
        eq(len(u.call("TS.MGET", "FILTER", "a=1")), 2)
        fails(u.call("TS.MGET", "FILTER", "room=1"), "NOPERM")
        fails(u.call("TS.MRANGE", "-", "+", "FILTER", "room=1"), "NOPERM")
        eq(u.call("TS.QUERYINDEX", "room=1"), [b"a:1", b"a:2", b"b:1"])
        fails(u.call("TS.ADD", "b:1", 2, 1), "NOPERM"); fails(u.call("TS.NRANGE", 2, "a:1", "b:1", "-", "+"), "NOPERM"); fails(u.call("TS.CREATERULE", "a:1", "b:1", "AGGREGATION", "sum", 1), "NOPERM")
        # Only the key that is named has to be allowed. What a rule does with it goes on.
        r.call("TS.CREATE", "b:2"); r.call("TS.CREATERULE", "a:1", "b:2", "AGGREGATION", "sum", 1)
        eq(u.call("TS.ADD", "a:1", 5, 1), 5); eq(u.call("TS.ADD", "a:1", 6, 1), 6); eq(r.call("TS.RANGE", "b:2", "-", "+"), [[5, "1"]])
        v = s.conn(); v.call("AUTH", "v", "p"); fails(v.call("TS.GET", "a:1"), "NOPERM")
        assert b"ts.add" in r.call("ACL", "CAT", "timeseries")
        fails(r.call("TS._WITH", "", 1, "a:1", "TS.ADD", "a:1", 9, 9), "ERR"); eq(r.call("TS.GET", "a:1"), [6, "1"])


def test_settings(r):
    try:
        for k, v, want in (("ts-duplicate-policy", "LAST", b"last"), ("ts-encoding", "uncompressed", b"uncompressed"), ("ts-chunk-size-bytes", 512, b"512"), ("ts-retention-policy", 5000, b"5000"), ("ts-ignore-max-time-diff", 5, b"5"),
                           ("ts-compaction-policy", "avg:1M:30d;max:1h:0d", b"avg:1M:30d;max:1h:0d")):
            eq(r.call("CONFIG", "SET", k, v), "OK"); eq(r.call("CONFIG", "GET", k), [k.encode(), want])
        r.call("TS.ADD", "a", 1, 1); i = r.call("TS.INFO", "a"); i = dict(zip(i[::2], i[1::2]))
        eq((i["retentionTime"], i["chunkSize"], i["chunkType"], i["duplicatePolicy"], i["ignoreMaxTimeDiff"]), (5000, 512, "uncompressed", "last", 5))
        eq(sorted(r.call("KEYS", "*")), [b"a", b"a_AVG_60000", b"a_MAX_3600000"])
        eq(r.call("TS.QUERYINDEX", "aggregation=AVG"), [b"a_AVG_60000"])
        for k, v in (("ts-chunk-size-bytes", 50), ("ts-duplicate-policy", "x"), ("ts-encoding", "x"), ("ts-compaction-policy", "avg:1"), ("ts-retention-policy", -1)): fails(r.call("CONFIG", "SET", k, v))
    finally:
        for k, v in (("ts-duplicate-policy", "block"), ("ts-encoding", "compressed"), ("ts-chunk-size-bytes", 4096), ("ts-retention-policy", 0), ("ts-ignore-max-time-diff", 0), ("ts-compaction-policy", "")): r.call("CONFIG", "SET", k, v)


def test_the_guide_is_right(r):
    """Runs what docs/time-series.md shows, line by line, and compares it with the answers there."""
    flat = lambda x: " ".join(flat(y) for y in x if y != []) if isinstance(x, list) else x.decode() if isinstance(x, bytes) else str(x)
    text = open(os.path.join(os.path.dirname(__file__), "../../docs/time-series.md")).read()
    lines = [l for block in text.split("```")[1::2] for l in block.strip().splitlines()]
    assert len(lines) > 15
    for l in lines:
        cmd, _, want = l.partition("→")
        got = r.call(*cmd.split())
        ok(got)
        if want: eq((cmd, flat(got)), (cmd, want.strip()))
    with Server("--ts-compaction-policy", "avg:1h:365d;max:1h:365d") as s:
        c = s.conn(); ok(c.call("TS.ADD", "temp:cellar", "*", 9)); eq(sorted(c.call("KEYS", "*")), [b"temp:cellar", b"temp:cellar_AVG_3600000", b"temp:cellar_MAX_3600000"])


main(globals(), lambda: Server(*DEBUG))
