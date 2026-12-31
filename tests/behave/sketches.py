"""Bloom and cuckoo filters, counts, top lists, t-digests, and suggestions. How each command answers is compared with the module of a
real Redis in tests/fuzz.py and tests/fuzz_suggest.py; here it is about what a server has to do with such values."""
import random, struct
from rig import *

rnd = random.Random(11)
DEBUG = ("--enable-debug-command", "yes")
KEYS = {"b": "MBbloom--", "c": "MBbloomCF", "g": "CMSk-TYPE", "t": "TopK-TYPE", "d": "TDIS-TYPE", "n": "trietype0"}


def items(n, most=5000):
    return ["i%d" % rnd.randrange(most) for _ in range(n)]


def start(r):
    r.call("BF.RESERVE", "b", 0.01, 100); r.call("CF.RESERVE", "c", 500); r.call("CMS.INITBYDIM", "g", 200, 5); r.call("TOPK.RESERVE", "t", 10, 50, 4, 0.9); r.call("TDIGEST.CREATE", "d"); r.call("FT.SUGADD", "n", "first", 1)


def feed(r, n=20):
    for _ in range(n):
        got = [r.call("BF.MADD", "b", *items(20)), r.call("CF.INSERT", "c", "ITEMS", *items(10)), r.call("CF.DEL", "c", items(1)[0]),
               r.call("CMS.INCRBY", "g", *sum(([x, rnd.randrange(1, 9)] for x in items(5, 300)), [])),
               r.call("TOPK.ADD", "t", *items(20, 60)), r.call("TOPK.INCRBY", "t", *sum(([x, rnd.randrange(1, 50)] for x in items(5, 60)), [])),
               r.call("TDIGEST.ADD", "d", *[rnd.gauss(0, 10) for _ in range(60)]), r.call("TDIGEST.QUANTILE", "d", 0.5) if rnd.random() < 0.5 else None,
               *[r.call("FT.SUGADD", "n", x, rnd.randrange(1, 90), *([], ["INCR"], ["PAYLOAD", x * 3])[rnd.randrange(3)]) for x in items(10, 700)], r.call("FT.SUGDEL", "n", items(1, 700)[0])]
        assert not [x for x in got if isinstance(x, Err)], got


def answers(r):
    all = ["i%d" % i for i in range(5000)]
    return [r.call("BF.MEXISTS", "b", *all), r.call("CF.MEXISTS", "c", *all), r.call("CMS.QUERY", "g", *all[:300]), r.call("TOPK.LIST", "t", "WITHCOUNT"),
            r.call("TDIGEST.QUANTILE", "d", *[i / 20 for i in range(21)]), r.call("BF.INFO", "b"), r.call("CF.INFO", "c"),
            r.call("FT.SUGGET", "n", "", "MAX", 1000, "WITHSCORES", "WITHPAYLOADS"), *[r.call("FT.SUGGET", "n", x, "FUZZY", "WITHSCORES") for x in all[:200:9]], r.call("FT.SUGLEN", "n")]


def test_have_i_seen_this(r):
    eq(r.call("BF.ADD", "seen", "a"), 1)
    eq(r.call("BF.ADD", "seen", "a"), 0)
    eq(r.call("BF.MEXISTS", "seen", "a", "b"), [1, 0])
    eq(r.call("BF.CARD", "seen"), 1)
    eq(r.call("CF.ADD", "carts", "a"), 1)
    eq(r.call("CF.DEL", "carts", "a"), 1)
    eq(r.call("CF.EXISTS", "carts", "a"), 0)
    fails(r.call("CMS.INCRBY", "none", "a", 1), "CMS: key does not exist")
    fails(r.call("BF.ADD", "carts", "a"), "WRONGTYPE")
    fails(r.call("GET", "seen"), "WRONGTYPE")
    with_flags = r.call("BF.INSERT", "exact", "CAPACITY", 2, "NONSCALING", "ITEMS", "a", "b", "c")
    eq(with_flags[:2], [1, 1]); fails(with_flags[2], "ERR non scaling filter is full")


def test_types_and_names(r):
    start(r); feed(r, 2)
    r.call("JSON.SET", "j", "$", "1"); r.call("SET", "s", 1)
    for k, t in KEYS.items():
        eq(r.call("TYPE", k), t)
        eq(r.call("OBJECT", "ENCODING", k), b"raw")
        assert r.call("MEMORY", "USAGE", k) > 100
        for name in (t, t.lower(), t.upper()):
            eq(r.call("SCAN", 0, "TYPE", name, "COUNT", 100), [b"0", [k.encode()]])
    eq(r.call("SCAN", 0, "TYPE", "ReJSON-RL", "COUNT", 100), [b"0", [b"j"]])


def test_values_move_about(r):
    start(r); feed(r, 5)
    want = answers(r)
    for k in KEYS:
        eq(r.call("COPY", k, k + "2"), 1); eq(r.call("RENAME", k + "2", k + "3"), "OK")
        eq(r.call("RESTORE", k + "4", 0, r.call("DUMP", k + "3")), "OK")
        eq(r.call("RESTORE", k, 0, r.call("DUMP", k + "4"), "REPLACE"), "OK")
        eq(r.call("DEL", k + "3", k + "4"), 2)
    eq(answers(r), want)
    for n, k in (("BF", "b"), ("CF", "c")):
        at, piece = r.call(n + ".SCANDUMP", k, 0)
        while at:
            eq(r.call(n + ".LOADCHUNK", k + "5", at, piece), "OK")
            at, piece = r.call(n + ".SCANDUMP", k, at)
        r.call("RENAME", k + "5", k)
    eq(answers(r), want)


def test_a_broken_payload_leaves_the_old_value(r):
    def crc(d):
        c = 0
        for b in d:
            c ^= b
            for _ in range(8):
                c = (c >> 1) ^ (0x95AC9329AC4BC9B5 if c & 1 else 0)
        return struct.pack("<Q", c)
    start(r); feed(r, 1)
    r.call("SET", "s", "v", "EX", 1000); r.call("RPUSH", "l", *range(1000))
    tail = r.call("DUMP", "s")[-10:-8]
    dumps = {k: r.call("DUMP", k)[:-10] for k in KEYS}
    before = {k: r.call("DUMP", k) for k in ("s", "l", *KEYS)}
    for d in (b"\x01\x05\x00", b"\x07\x81" + bytes(8) + b"\x00", *(d[:len(d) // 2] for d in dumps.values())):
        d += tail
        for k in before:
            fails(r.call("RESTORE", k, 0, d + crc(d), "REPLACE"), "ERR Bad data format")
            eq(r.call("DUMP", k), before[k])
    assert r.call("TTL", "s") > 900
    # Any byte may be another: an answer has to come, and the server has to live on.
    for d in dumps.values():
        for _ in range(150):
            x = bytearray(d); x[rnd.randrange(min(len(x), 200))] = rnd.randrange(256); x += tail
            if r.call("RESTORE", "f", 0, bytes(x) + crc(x), "REPLACE") == "OK":
                for c in ("BF.INFO", "CF.INFO", "CMS.INFO", "TOPK.LIST", "TDIGEST.INFO"): r.call(c, "f")
                r.call("BF.ADD", "f", "x"); r.call("CF.ADD", "f", "x"); r.call("CF.DEL", "f", "x"); r.call("CMS.INCRBY", "f", "x", 1); r.call("TOPK.ADD", "f", "x"); r.call("TDIGEST.ADD", "f", 1); r.call("TDIGEST.QUANTILE", "f", 0.5)
                r.call("FT.SUGGET", "f", "i", "FUZZY", "WITHPAYLOADS"); r.call("FT.SUGADD", "f", "i1", 1, "INCR"); r.call("FT.SUGDEL", "f", "i2")
    eq(r.call("PING"), "PONG")


def test_after_a_crash_and_in_a_replica():
    with Server(*DEBUG, "--appendfsync", "always") as s, Server(*DEBUG) as t:
        r = s.conn(); start(r)
        q = t.conn(); q.call("REPLICAOF", "127.0.0.1", s.port)
        for _ in range(3):
            feed(r)
            r.call("MULTI"); r.call("TOPK.ADD", "t", *items(50, 60)); r.call("TDIGEST.ADD", "d", 1, 2, 3); r.call("EXEC")
            r.call("EVAL", "redis.call('TOPK.INCRBY', KEYS[1], 'i1', 7, 'i2', 3); redis.call('TDIGEST.QUANTILE', KEYS[2], 0.5); return redis.call('TDIGEST.ADD', KEYS[2], 5)", 2, "t", "d")
            r.call("CMS.INITBYDIM", "sum", 200, 5); r.call("CMS.MERGE", "sum", 2, "g", "sum", "WEIGHTS", 2, 1); r.call("TDIGEST.MERGE", "all", 2, "d", "d")
            q.call("TDIGEST.QUANTILE", "d", 0.3)  # what a replica is asked changes nothing
            until(lambda: digest(q) == digest(r), 15)
            want, d = answers(r), digest(r)
            eq(answers(q), want)
            s.kill(); s.start(); r = s.conn()
            eq(digest(r), d)
            eq(answers(r), want)
        r.call("BGREWRITEAOF"); until(lambda: b"aof_rewrite_in_progress:0" in r.call("INFO", "persistence"), 20)
        feed(r, 3); d = digest(r)
        s.kill(); s.start(); r = s.conn()
        eq(digest(r), d)


def test_how_it_was():
    with Server(*DEBUG) as s:
        r = s.conn(); start(r); feed(r, 2)
        want = answers(r); time.sleep(0.01)
        t = int(r.call("TIME")[0]) * 1000 + int(r.call("TIME")[1]) // 1000; time.sleep(0.01)
        feed(r, 2); now = answers(r)
        eq([r.call("ASOF", t, *c) for c in (("TOPK.LIST", "t", "WITHCOUNT"), ("BF.INFO", "b"), ("CMS.QUERY", "g", *["i%d" % i for i in range(300)]), ("FT.SUGGET", "n", "", "MAX", 1000, "WITHSCORES", "WITHPAYLOADS"))], [want[3], want[5], want[2], want[7]])
        assert now != want and r.call("HISTORY", "t")
        for k in KEYS: eq(r.call("REVERT", k, t), "OK")
        eq(answers(r), want)


def test_what_takes_too_much_room():
    with Server(*DEBUG, "--maxmemory", "20mb", "--maxmemory-policy", "allkeys-lru") as s:
        r = s.conn()
        for c in (("BF.RESERVE", "x", 0.001, 10**9), ("CF.RESERVE", "x", 10**9), ("CMS.INITBYDIM", "x", 10**9, 10), ("TOPK.RESERVE", "x", 10, 10**9, 10, 0.9), ("TDIGEST.CREATE", "x", "COMPRESSION", 10**8),
                  ("CMS.INITBYDIM", "x", 2**63 - 1, 2**63 - 1), ("BF.RESERVE", "x", 1e-300, 2**62), ("CF.RESERVE", "x", 2**62), ("TOPK.RESERVE", "x", 2**31, 2**31, 2**31, 0.9), ("BF.INSERT", "x", "CAPACITY", 10**12, "ITEMS", 1)):
            fails(r.call(*c)); eq(r.call("EXISTS", "x"), 0)
        for i in range(200):  # and what fits makes room for itself
            eq(r.call("CMS.INITBYDIM", "k%d" % i, 10000, 5), "OK")
        assert 20 < r.call("DBSIZE") < 120, r.call("DBSIZE")
        assert int(re_find(r.call("INFO", "memory").decode(), "used_memory:")) < 22 << 20


def re_find(text, name):
    return next(l[len(name):] for l in text.splitlines() if l.startswith(name))



main(globals(), Server)
