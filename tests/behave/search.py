#!/usr/bin/env python3
"""Search over hashes and documents: FT.*. What each query means is compared with a real Redis in tests/fuzz_search.py;
here it is about an index that has to follow whatever happens to the data."""
import random, re, struct, threading
from rig import *

rnd = random.Random(5)
DEBUG = ("--enable-debug-command", "yes")
WORDS = "lamp lantern shoe boot red green sea ship shop shelf oak pine iron steel glass".split()
HASHES = ("FT.CREATE", "h", "ON", "HASH", "PREFIX", 2, "a:", "b:", "STOPWORDS", 0, "SCHEMA", "t", "TEXT", "NOSTEM", "g", "TAG", "n", "NUMERIC", "SORTABLE", "m", "NUMERIC", "v", "VECTOR", "HNSW", 6, "TYPE", "UINT8", "DIM", 3, "DISTANCE_METRIC", "L2")
DOCS = ("FT.CREATE", "j", "ON", "JSON", "PREFIX", 1, "j:", "STOPWORDS", 0, "SCHEMA", "$.t", "AS", "t", "TEXT", "NOSTEM", "$.g[*]", "AS", "g", "TAG", "$.n", "AS", "n", "NUMERIC", "SORTABLE", "$.v", "AS", "v", "VECTOR", "FLAT", 6, "TYPE", "FLOAT32", "DIM", 2, "DISTANCE_METRIC", "L2")
# The vector that queries ask for in either.
HERE = {"h": b"mmm", "j": struct.pack("<2f", 5, 5)}


def ready(r, *names):
    until(lambda: all(field(r.call("FT.INFO", n), "indexing") == 0 for n in names), 60)


def field(l, name):
    return l[l.index(name) + 1]


def found(r, name, q, *more):
    if "$v" in q: more += ("PARAMS", 2, "v", HERE[name])
    a = r.call("FT.SEARCH", name, q, "NOCONTENT", "LIMIT", 0, 1000000, *more)
    assert isinstance(a, list), (q, a)
    eq(a[0], len(a) - 1)
    return sorted(a[1:])


def document(r, k):
    """What an index can know about a key."""
    if k.startswith(b"j:"):
        import json
        d = r.call("JSON.GET", k)
        if isinstance(d, Err) or d is None:
            return None
        d = json.loads(d)
        g = d.get("g")
        return dict(t=d.get("t"), g=[x.lower() for x in g] if g is not None else [], n=d.get("n"), far=sum((x - 5) ** 2 for x in d["v"]) if d.get("v") else None)
    d = r.call("HGETALL", k)
    if isinstance(d, Err) or not d:
        return None
    d = {a.decode(): b.decode() for a, b in zip(d[::2], d[1::2])}
    return dict(t=d.get("t"), g=[x.strip().lower() for x in d["g"].split(",") if x.strip()] if "g" in d else [], n=float(d["n"]) if "n" in d else None, m=float(d["m"]) if "m" in d else None, far=sum((ord(x) - ord("m")) ** 2 for x in d["v"]) if "v" in d else None)


def naive(r, prefixes, test):
    """The same search by reading every document."""
    out = []
    for p in prefixes:
        for k in r.call("KEYS", p + "*"):
            d = document(r, k)
            if d is not None and test(d):
                out.append(k)
    return sorted(out)


def ask():
    """A query and what it means."""
    w, v, g = (rnd.choice(WORDS) for _ in range(3))
    a, b = sorted((rnd.randrange(20), rnd.randrange(20)))
    has = lambda d, x: d["t"] is not None and x in re.split(r"\W+", d["t"].lower())
    return rnd.choice([
        (w, lambda d: has(d, w)),
        ("%s %s" % (w, v), lambda d: has(d, w) and has(d, v)),
        ("%s | %s" % (w, v), lambda d: has(d, w) or has(d, v)),
        # The same word twice may be in one place, as in RediSearch.
        ('"%s %s"' % (w, v), lambda d: has(d, w) if w == v else d["t"] is not None and " %s %s " % (w, v) in " %s " % " ".join(re.split(r"\W+", d["t"].lower()))),
        ("%s -%s" % (w, v), lambda d: has(d, w) and not has(d, v)),
        ("-%s" % w, lambda d: not has(d, w)),
        ("%s*" % w[:2], lambda d: d["t"] is not None and any(x.startswith(w[:2]) for x in re.split(r"\W+", d["t"].lower()))),
        ("@g:{%s}" % g, lambda d: g in d["g"]),
        ("@g:{%s | %s} @n:[%d %d]" % (g, w, a, b), lambda d: (g in d["g"] or w in d["g"]) and d["n"] is not None and a <= d["n"] <= b),
        ("@n:[%d (%d]" % (a, b + 1), lambda d: d["n"] is not None and a <= d["n"] < b + 1),
        ("@n>=%d" % a, lambda d: d["n"] is not None and d["n"] >= a),
        ("-@n:[%d %d]" % (a, b), lambda d: d["n"] is None or not a <= d["n"] <= b),
        ("@v:[VECTOR_RANGE %d $v]" % (a * 4), lambda d: d["far"] is not None and d["far"] <= a * 4),
        ("%s -@v:[VECTOR_RANGE %d $v]" % (w, b * 4), lambda d: has(d, w) and (d["far"] is None or d["far"] > b * 4)),
        ("*", lambda d: True)])


def nearest(r, name, q, k):
    """How far away the nearest are that match a query."""
    a = r.call("FT.SEARCH", name, "%s=>[KNN %d @v $v AS far]" % (q if q == "*" else "(%s)" % q, k), "PARAMS", 2, "v", HERE[name], "SORTBY", "far", "RETURN", 1, "far", "LIMIT", 0, 1000)
    assert isinstance(a, list), (q, a)
    return [float(x[1]) for x in a[2::2]]


def agrees(r, n=40, names=("h", "j")):
    """Whether the indexes find what a look at every document finds."""
    for _ in range(n):
        q, test = ask()
        k = rnd.randrange(1, 30)
        for name in names:
            for _ in range(200):
                a = nearest(r, name, q, k)
                far = []
                naive(r, ("a:", "b:") if name == "h" else ("j:",), lambda d: test(d) and d["far"] is not None and far.append(d["far"]))
                if a == nearest(r, name, q, k) and a == sorted(far)[:k]:
                    break
            assert a == sorted(far)[:k], "%s the nearest %d of %s\n      are %r\n   not %r" % (name, k, q, sorted(far)[:k], a)
            for _ in range(200):  # what runs out between two looks makes them differ
                a = found(r, name, q)
                want = naive(r, ("a:", "b:") if name == "h" else ("j:",), test)
                if a == found(r, name, q) and (a == want or want == naive(r, ("a:", "b:") if name == "h" else ("j:",), test)):
                    break
            assert a == want, "%s %s\n      only found %r\n      missing %r" % (name, q, set(a) - set(want), set(want) - set(a))


def text():
    return " ".join(rnd.choice(WORDS) for _ in range(rnd.randrange(1, 7)))


def tags():
    return [rnd.choice(WORDS) for _ in range(rnd.randrange(1, 4))]


def write(r):
    """One change of some kind."""
    a, b, j, k = ("%s:%d" % (p, rnd.randrange(60)) for p in ("a", "b", "j", "j"))
    n, ms = rnd.randrange(20), rnd.randrange(1, 60)
    v, w = "".join(rnd.choice("hijklmnopqrs") for _ in range(3)), "[%d,%d]" % (rnd.randrange(12), rnd.randrange(12))
    doc = '{"t":"%s","g":["%s"],"n":%d,"v":%s}' % (text(), '","'.join(tags()), n, w)
    c = rnd.choice([
        ("HSET", a, "t", text(), "g", ",".join(tags()), "n", n), ("HSET", b, "t", text(), "g", ",".join(tags()), "n", n), ("HSET", a, "t", text()), ("HSET", b, "g", rnd.choice(WORDS)), ("HSET", a, "n", n, "m", n), ("HSET", a, "v", v), ("HSET", b, "v", v, "n", n), ("JSON.SET", j, "$.v", w),
        ("HMSET", a, "t", text(), "n", n), ("HSETNX", b, "t", text()), ("HDEL", a, rnd.choice("tgnmv")), ("HINCRBY", b, "n", 1), ("HINCRBYFLOAT", a, "m", 0.5), ("HGETDEL", a, "FIELDS", 1, "t"), ("HSETEX", b, "PX", ms, "FIELDS", 1, "n", n),
        ("HPEXPIRE", a, ms, "FIELDS", 1, rnd.choice("tgnv")), ("HPERSIST", a, "FIELDS", 1, "t"), ("PEXPIRE", rnd.choice((a, b, j)), ms), ("PERSIST", a), ("DEL", rnd.choice((a, b, j))), ("UNLINK", rnd.choice((a, b, j))),
        ("RENAME", a, b), ("RENAME", b, "c:1"), ("RENAME", "c:1", a), ("RENAMENX", b, a), ("COPY", a, b, "REPLACE"), ("COPY", j, k, "REPLACE"), ("RENAME", j, k), ("SET", a, "a text"), ("MOVE", a, 3),
        ("JSON.SET", j, "$", doc), ("JSON.SET", k, "$", doc), ("JSON.SET", j, "$.t", '"%s"' % text()), ("JSON.SET", j, "$.n", n), ("JSON.NUMINCRBY", j, "$.n", 1), ("JSON.DEL", j, "$." + rnd.choice("tgnv")),
        ("JSON.ARRAPPEND", j, "$.g", '"%s"' % rnd.choice(WORDS)), ("JSON.ARRPOP", j, "$.g"), ("JSON.MERGE", j, "$", '{"n":%d,"t":null}' % n), ("JSON.STRAPPEND", j, "$.t", '" oak"'), ("JSON.MSET", j, "$", doc, k, "$", doc),
        ("EVAL", "redis.call('HSET', KEYS[1], 't', ARGV[1]); redis.call('HDEL', KEYS[2], 'n'); return redis.call('RENAME', KEYS[1], KEYS[2])", 2, a, b, text()),
        ("JSON.NUMPOWBY", j, "$.n", 1), ("MSETEX", 1, a, "a text", "PX", ms), ("HSETEX", a, "NX", "FIELDS", 1, "t", text()),
        ("restore", a, b), ("restore", j, k), ("multi", a, b), ("DEL", a, b, j, k)])
    if c[0] == "restore":
        d = r.call("DUMP", c[1])
        return d and r.call("RESTORE", c[2], rnd.choice((0, ms)), d, "REPLACE")
    if c[0] == "multi":
        r.call("MULTI"); r.call("HSET", a, "t", text(), "n", n, "v", v); r.call("DEL", b); r.call("RENAME", a, b); r.call("HSET", a, "g", "oak")
        return r.call("EXEC")
    return r.call(*c)


def fill(r, n=400):
    eq(r.call(*HASHES), "OK"); eq(r.call(*DOCS), "OK")
    for _ in range(n): write(r)


def test_an_index_follows_every_change(r):
    fill(r, 0)
    for _ in range(40):
        for _ in range(150): write(r)
        agrees(r, 4)


def test_databases(r):
    fill(r)
    r.call("SELECT", 1); r.call("HSET", "a:1", "t", "lamp in one"); r.call("SELECT", 0)
    agrees(r, 5)
    r.call("SWAPDB", 0, 1); ready(r, "h", "j")
    eq(found(r, "h", "*"), [b"a:1"])
    r.call("SWAPDB", 1, 0); ready(r, "h", "j")
    agrees(r, 5)
    r.call("SELECT", 1); fails(r.call(*HASHES), "Cannot create index on db != 0")
    eq(found(r, "h", "*") != [], True)
    r.call("FLUSHDB"); r.call("SELECT", 0)
    agrees(r, 5)
    r.call("FLUSHDB")  # and the indexes with it
    eq(r.call("FT._LIST"), [])
    fails(r.call("FT.SEARCH", "h", "*"), "SEARCH_INDEX_NOT_FOUND")


def test_after_a_crash():
    with Server(*DEBUG, "--appendfsync", "always") as s:
        r = s.conn(); fill(r)
        eq(r.call("FT.ALTER", "h", "SCHEMA", "ADD", "extra", "TAG"), "OK"); eq(r.call("FT.ALIASADD", "other", "h"), "OK")
        for how in ("log", "log", "snapshot", "stop"):
            for _ in range(100): write(r)
            if how == "snapshot":
                r.call("BGREWRITEAOF"); until(lambda: b"aof_rewrite_in_progress:0" in r.call("INFO", "persistence"), 20)
                for _ in range(100): write(r)
            r.call("DEL", "a:x"); eq(r.call("HSET", "a:x", "extra", "yes"), 1)
            if how == "stop": s.stop()
            else: s.kill()
            s.start(); r = s.conn()
            eq(sorted(r.call("FT._LIST")), ["h", "j"])
            ready(r, "h", "j")
            agrees(r, 10)
            eq(found(r, "other", "@extra:{yes}"), [b"a:x"])
        eq(r.call("FT.DROPINDEX", "j"), "OK"); eq(r.call("FT.ALIASDEL", "other"), "OK")
        s.kill(); s.start(); r = s.conn()
        eq(r.call("FT._LIST"), ["h"])
        fails(r.call("FT.SEARCH", "other", "*"), "SEARCH_INDEX_NOT_FOUND")
        eq(r.call("FT.DROPINDEX", "h", "DD"), "OK")
        s.kill(); s.start(); r = s.conn()
        eq((r.call("FT._LIST"), {r.call("TYPE", k) for k in r.call("KEYS", "[ab]:*")} - {"string", "none"}), ([], set()))


def test_a_replica_has_it_too():
    with Server(*DEBUG) as s, Server(*DEBUG) as t:
        r, q = s.conn(), t.conn()
        r.call(*HASHES)
        for _ in range(200): write(r)
        q.call("REPLICAOF", "127.0.0.1", s.port)
        up = lambda: b"master_link_status:up" in q.call("INFO", "replication") and digest(r) == digest(q)
        until(up, 15)
        r.call(*DOCS)
        for _ in range(3):
            for _ in range(200): write(r)
            until(up, 15); until(lambda: len(q.call("FT._LIST")) == 2)
            ready(q, "h", "j")
            agrees(q, 5)
            for _ in range(20):  # in the same order, as it is a copy
                w = rnd.choice(WORDS)
                a, b = (c.call("FT.SEARCH", "h", w, "NOCONTENT", "WITHSCORES", "LIMIT", 0, 100) for c in (r, q))
                until(lambda: r.call("FT.SEARCH", "h", w, "LIMIT", 0, 100)[0] == q.call("FT.SEARCH", "h", w, "LIMIT", 0, 100)[0])
        fails(q.call("FT.CREATE", "x", "SCHEMA", "t", "TEXT"), "READONLY"); fails(q.call("FT.DROPINDEX", "h"), "READONLY")
        r.call("FT.DROPINDEX", "h", "DD"); until(lambda: q.call("FT._LIST") == ["j"])
        until(up, 15); eq({q.call("TYPE", k) for k in q.call("KEYS", "[ab]:*")} - {"string", "none"}, set())
        q.call("REPLICAOF", "NO", "ONE")
        for _ in range(100): write(q)
        agrees(q, 5, ["j"])


def test_building_while_others_write():
    with Server(*DEBUG, "--appendonly", "no") as s:
        r = s.conn(timeout=60)
        for at in range(0, 60000, 1000):
            for i in range(at, at + 1000): r.send("HSET", "x:%d" % i, "t", "lamp %s" % text(), "g", rnd.choice(WORDS), "n", i)
            for _ in range(1000): r.read()
        stop, slow, wrote = [], [0], [0]

        def others():
            c = s.conn()
            mine = random.Random(8)
            while not stop:
                t = time.time()
                k = "x:%d" % mine.randrange(61000)
                c.call("HSET", k, "t", "boot", "g", "new", "n", -1) if mine.random() < 0.8 else c.call("DEL", k)
                slow[0] = max(slow[0], time.time() - t)
                wrote[0] += 1
        ts = [threading.Thread(target=others) for _ in range(2)]
        for t in ts: t.start()
        eq(r.call("FT.CREATE", "x", "PREFIX", 1, "x:", "SCHEMA", "t", "TEXT", "g", "TAG", "n", "NUMERIC", "SORTABLE"), "OK")
        seen = 0
        while field(r.call("FT.INFO", "x"), "indexing") == 1:
            seen += 1
            a = r.call("FT.SEARCH", "x", "@g:{new}", "RETURN", 1, "g", "LIMIT", 0, 20)
            assert all(x == [b"g", b"new"] for x in a[2::2]), a
            time.sleep(0.01)
        time.sleep(0.3)
        stop.append(1)
        for t in ts: t.join()
        assert seen > 1, "it was built at once"
        assert wrote[0] > 100 and slow[0] < 1, (wrote, slow)
        eq(found(r, "x", "*"), sorted(r.call("KEYS", "x:*")))
        eq(found(r, "x", "@g:{new}"), sorted(found(r, "x", "boot @n:[-1 -1]")))
        eq(field(r.call("FT.INFO", "x"), "num_docs"), r.call("DBSIZE"))


def test_nothing_wrong_and_nothing_missing():
    """While others write: each document found matches when it is handed over, and one that is there all the time is never left out."""
    with Server(*DEBUG, "--appendonly", "no") as s:
        r = s.conn()
        r.call("FT.CREATE", "x", "SCHEMA", "g", "TAG", "n", "NUMERIC", "SORTABLE", "t", "TEXT")
        for i in range(500): r.call("HSET", "still:%d" % i, "g", "on", "n", i, "t", "always")
        stop, bad = [], []

        def others(seed):
            c, mine = s.conn(), random.Random(seed)
            while not stop:
                i = mine.randrange(300)
                x = mine.random()
                if x < 0.8: on = mine.random() < 0.5; c.call("HSET", "move:%d" % i, "g", "on" if on else "off", "n", 1000 if on else 2000, "t", "always" if on else "never")
                elif x < 0.9: c.call("RENAME", "move:%d" % i, "move:%d" % mine.randrange(300))
                else: c.call("DEL", "move:%d" % i)

        def searches():
            c = s.conn()
            try:
                while not stop:
                    for q, more in (("@g:{on}", ()), ("always", ()), ("@n:[0 1000]", ("SORTBY", "n")), ("-@g:{off} @g:{on}", ("SORTBY", "n", "DESC"))):
                        a = c.call("FT.SEARCH", "x", q, "RETURN", 2, "g", "n", *more, "LIMIT", 0, 5000)
                        fs = [dict(zip(x[::2], x[1::2])) for x in a[2::2]]
                        if [f for f in fs if f[b"g"] != b"on" or float(f[b"n"]) > 1000]: bad.append((q, "wrong", [f for f in fs if f[b"g"] != b"on"][:3]))
                        if len({x for x in a[1::2] if x.startswith(b"still:")}) != 500: bad.append((q, "missing", len(a)))
                        if len(set(a[1::2])) != len(a[1::2]): bad.append((q, "twice"))
            except Exception as e:
                bad.append(repr(e))
        ts = [threading.Thread(target=others, args=(i,)) for i in range(3)] + [threading.Thread(target=searches) for _ in range(2)]
        for t in ts: t.start()
        time.sleep(3); stop.append(1)
        for t in ts: t.join()
        eq(bad[:3], [])


def rows(a):
    """The rows of an aggregate, each a dict of texts."""
    assert isinstance(a, list), a
    return [dict(zip((x.decode() for x in y[::2]), y[1::2])) for y in a[1:]]


def number(x):
    return None if x is None else float(x)


def test_sums_and_groups(r):
    """Compared with the same sums over documents that were read one by one, after many changes."""
    fill(r, 500)
    for _ in range(25):
        for _ in range(60): write(r)
        q, test = ask()
        for _ in range(100):  # what runs out between two looks makes them differ
            docs = [d for p in ("a:", "b:") for k in r.call("KEYS", p + "*") for d in [document(r, k)] if d is not None and test(d)]
            a = r.call("FT.AGGREGATE", "h", q, "LOAD", 1, "@m", "GROUPBY", 1, "@n", "REDUCE", "COUNT", 0, "AS", "c", "REDUCE", "SUM", 1, "@m", "AS", "s", "REDUCE", "MAX", 1, "@m", "AS", "hi", "REDUCE", "COUNT_DISTINCT", 1, "@t", "AS", "d",
                       "APPLY", "@c * 2 + 1", "AS", "e", "FILTER", "@c > 1", "SORTBY", 4, "@c", "DESC", "@n", "ASC", "MAX", 1000, "PARAMS", 2, "v", HERE["h"])
            want = []
            for n in {d["n"] for d in docs}:
                of = [d for d in docs if d["n"] == n]
                m = [d["m"] for d in of if d["m"] is not None]
                if len(of) > 1: want.append(dict(n=n, c=len(of), s=sum(m) if m else None, hi=max(m) if m else None, d=len({d["t"] for d in of if d["t"] is not None}), e=len(of) * 2 + 1))
            want.sort(key=lambda x: (-x["c"], x["n"] is not None, x["n"] or 0))
            got = [dict(n=number(x["n"]), c=int(x["c"]), s=number(x["s"]), hi=number(x["hi"]), d=int(x["d"]), e=int(x["e"])) for x in rows(a)]
            for x in got:  # what is no number stands for "none"
                x["s"], x["hi"] = (None if x["s"] != x["s"] else x["s"]), (None if x["hi"] in (float("-inf"),) or x["hi"] != x["hi"] else x["hi"])
            if got == want: break
        eq(got, want)


def test_sums_while_others_write():
    with Server(*DEBUG, "--appendonly", "no") as s:
        r = s.conn()
        r.call("FT.CREATE", "x", "SCHEMA", "g", "TAG", "n", "NUMERIC", "SORTABLE", "t", "TEXT")
        for i in range(3000): r.call("HSET", "still:%d" % i, "g", "on", "n", i % 7, "t", "always")
        stop, bad = [], []

        def others(seed):
            c, mine = s.conn(), random.Random(seed)
            while not stop:
                on = mine.random() < 0.5
                c.call("HSET", "move:%d" % mine.randrange(2000), "g", "on" if on else "off", "n", 9 if on else 1, "t", "sometimes")
        ts = [threading.Thread(target=others, args=(i,)) for i in range(3)]
        for t in ts: t.start()
        end = time.time() + 3
        while time.time() < end:
            a = {int(x["n"]): x for x in rows(r.call("FT.AGGREGATE", "x", "@g:{on}", "LOAD", 2, "g", "t", "GROUPBY", 1, "@n", "REDUCE", "COUNT", 0, "AS", "c", "REDUCE", "TOLIST", 1, "@g", "AS", "g", "REDUCE", "TOLIST", 1, "@t", "AS", "t", "TIMEOUT", 0))}
            if {n: int(a[n]["c"]) for n in range(7)} != {n: len(range(n, 3000, 7)) for n in range(7)} or set(a) - set(range(7)) - {9} or any(x["g"] != [b"on"] for x in a.values()) or a.get(9, {}).get("t", [b"sometimes"]) != [b"sometimes"]: bad.append(a)
            # The same with a cursor: every document that stays comes exactly once.
            got, c = [], r.call("FT.AGGREGATE", "x", "@g:{on}", "LOAD", 2, "@__key", "@g", "WITHCURSOR", "COUNT", 700, "TIMEOUT", 0)
            while True:
                got += rows(c[0])
                if not c[1]: break
                c = r.call("FT.CURSOR", "READ", "x", c[1])
            keys = [x["__key"] for x in got]
            if len(set(keys)) != len(keys) or len([k for k in keys if k.startswith(b"still:")]) != 3000 or any(x["g"] != b"on" for x in got): bad.append((len(keys), len(set(keys))))
        stop.append(1)
        for t in ts: t.join()
        eq(bad[:3], [])


def test_cursors(r):
    r.call("FT.CREATE", "x", "PREFIX", 1, "a:", "SCHEMA", "n", "NUMERIC", "SORTABLE"); r.call("FT.CREATE", "y", "PREFIX", 1, "a:", "SCHEMA", "n", "NUMERIC", "SORTABLE")
    for i in range(1000): r.call("HSET", "a:%d" % i, "n", i, "long", "x" * 100)
    held = lambda: field(field(r.call("FT.INFO", "x"), "cursor_stats"), "index_total")
    used = lambda: field(r.call("FT.INFO", "x"), "vector_index_sz_mb") and 0 or int(re.search(rb"used_memory:(\d+)", r.call("INFO", "memory")).group(1))
    a, at = r.call("FT.AGGREGATE", "x", "*", "SORTBY", 2, "@n", "DESC", "MAX", 1000, "WITHCURSOR", "COUNT", 300)
    eq((a[0], len(a), rows(a)[0], held()), (1000, 301, {"n": b"999"}, 1))
    fails(r.call("FT.CURSOR", "READ", "y", at), "Cursor not found"); fails(r.call("FT.CURSOR", "READ", "no", at), "SEARCH_INDEX_NOT_FOUND"); fails(r.call("FT.CURSOR", "READ", "x", at + 1), "Cursor not found")
    b, at = r.call("FT.CURSOR", "READ", "x", at, "COUNT", 50); eq((len(b), rows(b)[0]), (51, {"n": b"699"}))
    b, same = r.call("FT.CURSOR", "READ", "x", at); eq((len(b), rows(b)[0], same), (51, {"n": b"649"}, at))
    b, at = r.call("FT.CURSOR", "READ", "x", at, "COUNT", 10**9); eq((len(b), at, held()), (601, 0, 0))
    # It counts as memory, goes after a while, on demand, and with its index.
    before = used()
    _, at = r.call("FT.AGGREGATE", "x", "*", "LOAD", 1, "@long", "WITHCURSOR", "COUNT", 1, "MAXIDLE", 60_000)
    assert used() > before + 50_000, (used(), before)
    eq(r.call("FT.CURSOR", "DEL", "x", at), "OK"); fails(r.call("FT.CURSOR", "DEL", "x", at), "Cursor does not exist"); eq(held(), 0)
    assert used() < before + 50_000, (used(), before)
    _, at = r.call("FT.AGGREGATE", "x", "*", "WITHCURSOR", "COUNT", 1, "MAXIDLE", 100); eq(held(), 1); time.sleep(0.15)
    fails(r.call("FT.CURSOR", "READ", "x", at), "Cursor not found"); eq(held(), 0)
    ids = [r.call("FT.AGGREGATE", "x", "*", "WITHCURSOR", "COUNT", 1)[1] for _ in range(128)]
    eq(len(set(ids)), 128); fails(r.call("FT.AGGREGATE", "x", "*", "WITHCURSOR", "COUNT", 1), "SEARCH_LIMIT_OVER"); eq(r.call("FT.AGGREGATE", "y", "*", "WITHCURSOR", "COUNT", 5000)[1], 0)
    eq(r.call("FT.DROPINDEX", "x"), "OK"); r.call("FT.CREATE", "x", "PREFIX", 1, "a:", "SCHEMA", "n", "NUMERIC", "SORTABLE"); fails(r.call("FT.CURSOR", "READ", "x", ids[0]), "Cursor not found")
    # In a transaction, a script, and with a name that is not the index's own.
    ready(r, "x"); r.call("FT.ALIASADD", "other", "x")
    r.call("MULTI"); r.call("FT.AGGREGATE", "other", "*", "SORTBY", 1, "@n", "WITHCURSOR", "COUNT", 4); (_, at), = r.call("EXEC")
    a, at = r.call("EVAL", "return redis.call('FT.CURSOR', 'READ', 'other', ARGV[1])", 0, at); eq(rows(a), [{"n": b"4"}, {"n": b"5"}, {"n": b"6"}, {"n": b"7"}])
    r.call("FLUSHALL"); fails(r.call("FT.CURSOR", "READ", "x", at), "SEARCH_INDEX_NOT_FOUND")


def test_what_runs_out_is_gone(r):
    r.call("FT.CREATE", "x", "SCHEMA", "t", "TEXT", "n", "NUMERIC")
    r.call("HSET", "a", "t", "lamp", "n", 1); r.call("HSET", "b", "t", "lamp", "n", 2); r.call("HSET", "c", "t", "lamp", "n", 3)
    r.call("PEXPIRE", "a", 80); r.call("HPEXPIRE", "b", 80, "FIELDS", 1, "t")
    eq(found(r, "x", "lamp"), [b"a", b"b", b"c"])
    end = time.time() + 2
    while found(r, "x", "lamp") != [b"c"]: assert time.time() < end
    eq((found(r, "x", "@n:[1 2]"), found(r, "x", "*")), ([b"b"], [b"b", b"c"]))


def test_how_it_was(r):
    r.call("FT.CREATE", "x", "SCHEMA", "t", "TEXT")
    r.call("HSET", "a", "t", "lamp"); time.sleep(0.02); t = int(time.time() * 1000); time.sleep(0.02)
    r.call("HSET", "a", "t", "boot"); eq(found(r, "x", "lamp"), [])
    eq(r.call("REVERT", "a", t), "OK")
    eq((found(r, "x", "lamp"), found(r, "x", "boot")), ([b"a"], []))


def test_limits(r):
    r.call("FT.CREATE", "x", "SCHEMA", "t", "TEXT", "n", "NUMERIC", "SORTABLE", "g", "TAG")
    for at in range(0, 30000, 1000):
        for i in range(at, at + 1000): r.send("HSET", "d:%d" % i, "t", "w%d common w%d" % (i, i * 7 % 30000), "n", i, "g", "t%d" % (i % 100))
        for _ in range(1000): r.read()
    ready(r, "x")
    deep = 100000
    for q in ("(" * deep + "common" + ")" * deep, "(" * deep, "-(" * deep, "~" * deep, "-" * deep + "common", "@t:" * deep, '"' * deep, "|" * deep, "a|" * 100000, " ".join("(common" for _ in range(50000)), "@g:{" * 1000,
              "%" * 5000 + "a", "[" * deep, "=>{" * 1000, "$" * deep, "\\" * deep, "*" * deep, "a" * 5_000_000, b"\xff" * 100000, "@n:[" + "9" * 100000 + " 1]"):
        t = time.time()
        a = r.call("FT.SEARCH", "x", q, "LIMIT", 0, 0)
        assert time.time() - t < 5, (q[:20], time.time() - t)
        assert isinstance(a, (list, Err)), a
    # Many parts, each of which leads to something: it stops when the time is up, and nobody waits long.
    slow, stop = [0], []

    def other():
        c = s2()
        while not stop:
            t = time.time(); c.call("SET", "k%d" % rnd.randrange(1000), 1); slow[0] = max(slow[0], time.time() - t)
    port = r.s.getpeername()[1]
    s2 = lambda: Conn(port)
    w = threading.Thread(target=other); w.start()
    for q in ("|".join("w%d" % i for i in range(10000)), " ".join("-w%d" % i for i in range(10000)), "|".join("(common w%d*)" % i for i in range(5000)), "w*", "*1*", "%w1%|%w2%", "w'*1*2*3*'", "|".join("*%d*" % i for i in range(1000)),
              " ".join("~common" for _ in range(10000)), "|".join("@n:[%d %d]" % (i, 30000 - i) for i in range(5000)), "@g:{%s}" % "|".join("t%d*" % i for i in range(5000))):
        for more in ((), ("SORTBY", "n"), ("LIMIT", 0, 1000000, "NOCONTENT"), ("LIMIT", 999999, 1000000)):
            t = time.time()
            a = r.call("FT.SEARCH", "x", q, "TIMEOUT", 200, *more)
            assert time.time() - t < 4, (q[:40], more, time.time() - t)
            assert isinstance(a, list) or "LIMIT" in a or "Timeout" in a or "too " in a, a
    many = lambda f, n: sum((f(i) for i in range(n)), [])
    for more in (["GROUPBY", 1, "@n", "REDUCE", "TOLIST", 1, "@t", "AS", "l"], ["GROUPBY", 0] + many(lambda i: ["REDUCE", "TOLIST", 1, "@n", "AS", "l%d" % i], 10), ["GROUPBY", 0] + many(lambda i: ["REDUCE", "COUNT_DISTINCT", 1, "@n", "AS", "l%d" % i], 1000), ["SORTBY", 1, "@t", "MAX", 10**9], ["LOAD", "*", "SORTBY", 1, "@n", "MAX", 1000000],
                 many(lambda i: ["APPLY", "format('%s%s', @n, @n)" if i == 0 else "format('%s%s', @v, @v)", "AS", "v"], 60), many(lambda i: ["APPLY", "@n + %d" % i, "AS", "v%d" % i], 500), ["APPLY", "split('%s', ',')" % ("a," * 50000), "AS", "v", "GROUPBY", 1, "@v"],
                 ["APPLY", "split('%s', ',')" % ("a," * 5000), "AS", "v", "APPLY", "split('%s', ',')" % ("b," * 5000), "AS", "w", "GROUPBY", 2, "@v", "@w"], ["FILTER", "(" * 100000 + "1" + ")" * 100000], ["FILTER", "!" * 100000 + "1"], ["FILTER", "1" + "+1" * 100000],
                 ["APPLY", "timefmt(@n, '%s')" % ("%c" * 100000), "AS", "v"], ["APPLY", "timefmt(@n, '%999999999Y')", "AS", "v"], ["GROUPBY", 1, "@t", "REDUCE", "COLLECT", 7, "FIELDS", 2, "@t", "@n", "SORTBY", 1, "@n"], ["GROUPBY", 1, "@g", "REDUCE", "QUANTILE", 2, "@n", 0.5, "REDUCE", "RANDOM_SAMPLE", 2, "@n", 1000]):
        for end in (("GROUPBY", 0, "REDUCE", "COUNT", 0, "AS", "all"), ("WITHCURSOR", "COUNT", 1)):  # all of it is done, and little is sent
            t = time.time()
            a = r.call("FT.AGGREGATE", "x", "*", "TIMEOUT", 200, *more, *end)
            assert time.time() - t < 4, (more[:6], end, time.time() - t)
            assert isinstance(a, list) or "SEARCH_" in a or "too " in a or "Timeout" in a or "wrong" in a, (more[:6], a)
    stop.append(1); w.join()
    assert slow[0] < 1.5, slow
    for c in (("LOAD", 10**12, "a"), ("GROUPBY", 2**63 - 1, "@n"), ("GROUPBY", 1, "@n", "REDUCE", "SUM", 2**62, "@n"), ("SORTBY", -1, "@n"), ("SORTBY", 1, "@n", "MAX", "x"), ("WITHCURSOR", "COUNT", 0), ("WITHCURSOR", "MAXIDLE", "x"), ("LIMIT", 0, 2**63), ("FILTER", ""), ("APPLY", "nosuch(1)")): fails(r.call("FT.AGGREGATE", "x", "*", *c))
    for c in (("READ", "x", 2**64), ("READ", "x", "x"), ("DEL", "x", -1), ("READ", "x", 0), ("NO", "x", 1), ("READ",)): fails(r.call("FT.CURSOR", *c))
    fails(r.call("FT.SEARCH", "x", "*", "LIMIT", 0, 10**9)); fails(r.call("FT.SEARCH", "x", "*", "LIMIT", -1, 10)); fails(r.call("FT.SEARCH", "x", "*", "LIMIT", 2**63, 1))
    for c in (("PARAMS", 10**9, "a", "b"), ("INKEYS", 2**62, "a"), ("RETURN", 2**63 - 1, "a"), ("INFIELDS", 10**9), ("PARAMS", 1, "a"), ("TIMEOUT", -5), ("DIALECT", 99)): fails(r.call("FT.SEARCH", "x", "*", *c))
    for c in (("PREFIX", 10**9, "a", "SCHEMA", "t", "TEXT"), ("STOPWORDS", 2**62, "SCHEMA", "t", "TEXT"), ("SCHEMA",), ("SCHEMA", *sum((("f%d" % i, "TEXT") for i in range(3000)), ()))): fails(r.call("FT.CREATE", "y", *c))
    eq(r.call("PING"), "PONG")


def test_limits_of_vectors(r):
    """However many, however long, however odd: an answer or an error, soon, and nobody waits."""
    dim = 64
    vec = lambda: struct.pack("<%df" % dim, *(rnd.gauss(0, 1) for _ in range(dim)))
    eq(r.call("FT.CREATE", "x", "SCHEMA", "v", "VECTOR", "HNSW", 6, "TYPE", "FLOAT32", "DIM", dim, "DISTANCE_METRIC", "COSINE", "w", "VECTOR", "FLAT", 6, "TYPE", "FLOAT32", "DIM", dim, "DISTANCE_METRIC", "L2", "n", "NUMERIC", "SORTABLE"), "OK")
    for at in range(0, 20000, 500):
        for i in range(at, at + 500): r.send("HSET", "d:%d" % i, "v", vec(), "w", vec(), "n", i)
        for _ in range(500): r.read()
    slow, stop = [0], []
    port = r.s.getpeername()[1]

    def other():
        c = Conn(port)
        while not stop:
            t = time.time(); c.call("SET", "k%d" % rnd.randrange(1000), 1); slow[0] = max(slow[0], time.time() - t)
    w = threading.Thread(target=other); w.start()
    v = vec()
    near = lambda n, far, field="w": " | ".join("@%s:[VECTOR_RANGE %s $v]=>{$yield_distance_as: d%d}" % (field, far, i) for i in range(n))
    for q in ("*=>[KNN 10 @v $v]", "*=>[KNN 1000000 @v $v]", "*=>[KNN 1000000 @w $v]", "*=>[KNN 10 @v $v EF_RUNTIME 65536]", "*=>[KNN 0 @v $v]", "(@n:[0 5])=>[KNN 10 @v $v]", "@w:[VECTOR_RANGE 1e300 $v]", near(256, 200),
              near(256, 200, "v"), "(%s)=>[KNN 1000 @v $v AS far]" % near(255, 200), "((((%s))))=>[KNN 1000 @v $v AS far]" % near(20, 100)):
        for more in ((), ("SORTBY", "n"), ("LIMIT", 0, 1000000, "NOCONTENT")):
            t = time.time()
            a = r.call("FT.SEARCH", "x", q, "TIMEOUT", 200, "PARAMS", 2, "v", v, *more)
            assert time.time() - t < 4, (q[:60], more, time.time() - t)
            assert isinstance(a, list) or "LIMIT" in a or "Timeout" in a or "too " in a, (q[:60], a)
    stop.append(1); w.join()
    assert slow[0] < 1.5, slow
    for q in (near(257, 1), near(5000, 1), "*=>[KNN 9999999999 @v $v]", "*=>[KNN 1000001 @v $v]", "*=>[KNN %s @v $v]" % ("9" * 1000), "*=>[KNN -1 @v $v]", "*=>[KNN 1 @v $v EF_RUNTIME 0]", "*=>[KNN 1 @n $v]",
              "*=>[KNN 1 @v $v AS]", "*=>[KNN" * 1000, "*" + "=>[KNN 1 @v $v]" * 1000, "@v:[VECTOR_RANGE -1 $v]", "@v:[VECTOR_RANGE nan $v]", "@v:[VECTOR_RANGE 1 $nobody]"):
        fails(r.call("FT.SEARCH", "x", q, "PARAMS", 2, "v", v))
    for bad in (b"", v[:-1], v + b"\0", b"x" * 1_000_000):
        fails(r.call("FT.SEARCH", "x", "*=>[KNN 1 @v $v]", "PARAMS", 2, "v", bad))
        eq(r.call("HSET", "d:bad", "v", bad, "n", -5), 2 if bad == b"" else 0)
        eq(r.call("FT.SEARCH", "x", "@n:[-5 -5]"), [0])  # a document with a vector that does not fit is not in the index
    for shape in (("FLAT", 6, "TYPE", "FLOAT32", "DIM", 10**12, "DISTANCE_METRIC", "L2"), ("FLAT", 6, "TYPE", "FLOAT64", "DIM", 2**61, "DISTANCE_METRIC", "L2"), ("FLAT", 6, "TYPE", "FLOAT32", "DIM", 0, "DISTANCE_METRIC", "L2"),
                  ("FLAT", 6, "TYPE", "FLOAT32", "DIM", -1, "DISTANCE_METRIC", "L2"), ("HNSW", 8, "TYPE", "FLOAT32", "DIM", 2, "DISTANCE_METRIC", "L2", "M", 0), ("HNSW", 2**62, "TYPE", "FLOAT32"), ("HNSW", 4, "TYPE", "FLOAT32", "DIM", 2), ("HNSW", 0), ("FLAT",)):
        fails(r.call("FT.CREATE", "y", "SCHEMA", "v", "VECTOR", *shape))
    # The largest there are.
    eq(r.call("FT.CREATE", "y", "PREFIX", 1, "y:", "SCHEMA", "y", "VECTOR", "HNSW", 10, "TYPE", "FLOAT32", "DIM", 65536, "DISTANCE_METRIC", "L2", "M", 512, "EF_CONSTRUCTION", 4096), "OK")
    for i in range(5): eq(r.call("HSET", "y:%d" % i, "y", struct.pack("<f", i) * 65536), 1)
    eq(r.call("FT.SEARCH", "y", "*=>[KNN 2 @y $v AS d]", "PARAMS", 2, "v", struct.pack("<f", 3) * 65536, "NOCONTENT", "SORTBY", "d", "LIMIT", 0, 1), [2, b"y:3"])
    eq(r.call("PING"), "PONG")


def test_memory_counts():
    with Server(*DEBUG, "--maxmemory", "30mb", "--maxmemory-policy", "allkeys-lru") as s:
        r = s.conn()
        used = lambda: int(re.search(rb"used_memory:(\d+)", r.call("INFO", "memory"))[1])
        vec = lambda i: ("v", struct.pack("<16f", *(rnd.gauss(0, 1) for _ in range(16)))) if i % 20 == 0 else ()
        for i in range(2000): r.call("HSET", "x:%d" % i, "t", text(), "n", i, *vec(i))
        before = used()
        r.call("FT.CREATE", "x", "SCHEMA", "t", "TEXT", "n", "NUMERIC", "SORTABLE", "v", "VECTOR", "HNSW", 6, "TYPE", "FLOAT32", "DIM", 16, "DISTANCE_METRIC", "L2"); ready(r, "x")
        with_it = used()
        assert before + 2000 * 50 < with_it < before + 2000 * 1000, (before, with_it)
        r.call("FT.DROPINDEX", "x"); until(lambda: used() < before * 1.05 + 100000)
        r.call("FT.CREATE", "x", "SCHEMA", "t", "TEXT", "n", "NUMERIC", "SORTABLE", "v", "VECTOR", "HNSW", 6, "TYPE", "FLOAT32", "DIM", 16, "DISTANCE_METRIC", "L2")
        for i in range(200000): r.send("HSET", "x:%d" % i, "t", text(), "n", i, *vec(i)) or (i % 1000 == 999 and [r.read() for _ in range(1000)])
        assert used() < 32 << 20
        # Keys may still be going while it is asked: what it finds was there just before, and what is there just after, it has found.
        before = set(r.call("KEYS", "x:*")); got = found(r, "x", "*"); after = set(r.call("KEYS", "x:*"))
        assert after <= set(got) <= before, (sorted(after - set(got))[:9], sorted(set(got) - before)[:9])
        eq(len(got), len(set(got)))


def test_who_may_search_what(r):
    for i in range(3): r.call("HSET", "a:%d" % i, "t", "lamp"); r.call("HSET", "b:%d" % i, "t", "lamp")
    r.call("FT.CREATE", "a", "PREFIX", 1, "a:", "SCHEMA", "t", "TEXT"); r.call("FT.CREATE", "both", "PREFIX", 2, "a:", "b:", "SCHEMA", "t", "TEXT"); r.call("FT.CREATE", "all", "SCHEMA", "t", "TEXT")
    r.call("ACL", "SETUSER", "ann", "on", ">pw", "+@all", "~a:*"); r.call("ACL", "SETUSER", "bob", "on", ">pw", "+@all", "%W~*", "%R~a:*"); r.call("ACL", "SETUSER", "cat", "on", ">pw", "+@all", "-@search", "~*")
    try:
        c = Conn(r.s.getpeername()[1])
        for who in ("ann", "bob"):
            eq(c.call("AUTH", who, "pw"), "OK")
            eq(found(c, "a", "lamp"), [b"a:0", b"a:1", b"a:2"])
            for name in ("both", "all"):
                for cmd in (("FT.SEARCH", name, "lamp"), ("FT.INFO", name), ("FT.TAGVALS", name, "t"), ("FT.EXPLAIN", name, "lamp"), ("FT.AGGREGATE", name, "lamp"), ("FT.CURSOR", "READ", name, 1), ("FT.CURSOR", "DEL", name, 1), ("FT.DROPINDEX", name, "DD")):
                    fails(c.call(*cmd), "NOPERM")
                c.call("MULTI"); c.call("FT.SEARCH", name, "lamp"); x = c.call("EXEC"); assert isinstance(x, Err) or isinstance(x[0], Err), x
                fails(c.call("EVAL", "return redis.call('FT.SEARCH', '%s', 'lamp')" % name, 0))
        eq(c.call("AUTH", "cat", "pw"), "OK"); fails(c.call("FT.SEARCH", "a", "lamp"), "NOPERM")
        eq(len(r.call("KEYS", "*")), 6)
    finally:
        r.call("ACL", "DELUSER", "ann", "bob", "cat")


def test_in_transactions_and_scripts(r):
    r.call("FT.CREATE", "x", "SCHEMA", "t", "TEXT")
    r.call("MULTI"); r.call("HSET", "a", "t", "lamp"); r.call("FT.SEARCH", "x", "lamp", "NOCONTENT"); r.call("HSET", "a", "t", "boot"); r.call("FT.SEARCH", "x", "lamp", "NOCONTENT")
    eq(r.call("EXEC"), [1, [1, b"a"], 0, [0]])
    eq(r.call("EVAL", "redis.call('HSET', 'b', 't', 'lamp'); return redis.call('FT.SEARCH', 'x', 'lamp', 'NOCONTENT')", 0), [1, b"b"])
    r.call("MULTI"); r.call("FT.CREATE", "y", "SCHEMA", "t", "TEXT"); r.call("HSET", "c", "t", "lamp"); x = r.call("EXEC"); assert "OK" in x, x
    ready(r, "y"); eq(found(r, "y", "lamp"), [b"b", b"c"])


main(globals(), lambda: Server(*DEBUG))
