#!/usr/bin/env python3
"""Words and vectors in one question: FT.HYBRID. What a real Redis answers is compared in tests/fuzz_hybrid.py; here it is about
where documents land, who may, transactions and scripts, others that write meanwhile, and arguments that make no sense."""
import math, random, struct, threading, time
from rig import *

rnd = random.Random(5)
DEBUG = ("--enable-debug-command", "yes")
WORDS = "oak pine desk lamp chair floor wood glass old new small round red blue".split()


def vec(*x): return struct.pack("<%df" % len(x), *x)


def port(r): return r.s.getpeername()[1]


def told(a):
    """The total, the rows as dicts, and the warnings of an answer in the old protocol or the new one."""
    assert isinstance(a, (list, dict)), a
    if isinstance(a, list):
        a = dict(zip(a[::2], a[1::2])); a["results"] = [dict(zip(x[::2], x[1::2])) for x in a["results"]]
    eq(list(a), ["total_results", "results", "warnings", "execution_time"])
    return a["total_results"], [{k.decode(): v for k, v in x.items()} for x in a["results"]], a["warnings"]


def shop(r):
    r.call("FT.CREATE", "shop", "PREFIX", 1, "s:", "SCHEMA", "t", "TEXT", "g", "TAG", "n", "NUMERIC", "SORTABLE", "v", "VECTOR", "HNSW", 6, "TYPE", "FLOAT32", "DIM", 2, "DISTANCE_METRIC", "L2",
           "w", "VECTOR", "FLAT", 6, "TYPE", "FLOAT32", "DIM", 2, "DISTANCE_METRIC", "COSINE")
    for i, t in enumerate(["oak desk", "desk lamp lamp", "pine desk", "floor lamp", "chair"]):
        r.call("HSET", "s:%d" % i, "t", t, "g", "ab"[i % 2], "n", i * 10, "v", vec(i, 0), "w", vec(1, i))


def near(a, b): return a == b or a is not None and b is not None and math.isclose(float(a), float(b), rel_tol=1e-5, abs_tol=1e-7)


def keys(a): return [x["__key"].decode() for x in told(a)[1]]


def test_two_lists_become_one(r):
    shop(r); q = ("PARAMS", 2, "q", vec(3, 0))
    n, rows, warned = told(r.call("FT.HYBRID", "shop", "SEARCH", "lamp", "YIELD_SCORE_AS", "words", "VSIM", "@v", "$q", "KNN", 2, "K", 3, "YIELD_SCORE_AS", "near", *q))
    # By words 1 comes before 3, by the vector 3 before 2 and 4, which are as near.
    eq((n, [x["__key"] for x in rows], warned), (4, [b"s:3", b"s:1", b"s:2", b"s:4"], []))
    for x, want in zip(rows, (1 / 62 + 1 / 61, 1 / 61, 1 / 62, 1 / 63)): assert near(x["__score"], want), (x, want)
    eq([("words" in x, float(x["near"]) if "near" in x else None) for x in rows], [(True, 1), (True, None), (False, 0.5), (False, 0.5)])
    # Sums of both, the first and the other way round.
    alone = dict(zip(*[iter(r.call("FT.SEARCH", "shop", "lamp", "WITHSCORES", "NOCONTENT")[1:])] * 2))
    for a, b in (0.3, 0.7), (1, 0), (0, 1), (2, -1):
        how = ("COMBINE", "LINEAR", 4, "ALPHA", a, "BETA", b) if (a, b) != (0.3, 0.7) else ("COMBINE", "LINEAR", 0)
        want = {k: a * float(alone.get(k, 0)) + b / (1 + (i - 3) ** 2) for i, k in enumerate(b"s:%d" % i for i in range(5))}
        n, rows, _ = told(r.call("FT.HYBRID", "shop", "2", "SEARCH", "lamp", "VSIM", "@v", "$q", *how, *q))
        eq((n, [x["__key"] for x in rows]), (5, sorted(want, key=lambda k: -want[k]))); assert all(near(x["__score"], want[x["__key"]]) for x in rows), (rows, want)
    # Of each list only as many as the window has, within a distance, and only what a filter lets through.
    eq(keys(r.call("FT.HYBRID", "shop", "SEARCH", "lamp", "VSIM", "@v", "$q", "COMBINE", "RRF", 2, "WINDOW", 1, *q)), ["s:1", "s:3"])
    eq(sorted(keys(r.call("FT.HYBRID", "shop", "SEARCH", "nothing", "VSIM", "@v", "$q", "RANGE", 2, "RADIUS", 1, *q))), ["s:2", "s:3", "s:4"])
    eq(keys(r.call("FT.HYBRID", "shop", "SEARCH", "oak", "VSIM", "@v", "$q", "KNN", 2, "K", 2, "FILTER", "@g:{b}", *q)), ["s:0", "s:3", "s:1"])
    eq(keys(r.call("FT.HYBRID", "shop", "SEARCH", "@g:{$x}", "VSIM", "@w", "$q", "KNN", 2, "K", 1, "PARAMS", 4, "x", "b", "q", vec(9, 0))), ["s:0", "s:1", "s:3"])


def test_shape(r):
    shop(r); ask = ("FT.HYBRID", "shop", "SEARCH", "oak", "VSIM", "@v", "$q", "KNN", 2, "K", 1, "PARAMS", 2, "q", vec(0, 0))
    a = r.call(*ask); eq(a[:-1], ["total_results", 1, "results", [[b"__key", b"s:0", b"__score", b"0.0327868852459"]], "warnings", [], "execution_time"]); assert 0 < float(a[-1]) < 10000, a
    c = Conn(port(r)); c.call("HELLO", 3); a = c.call(*ask); took = a.pop("execution_time")
    eq(a, {"total_results": 1, "results": [{b"__key": b"s:0", b"__score": b"0.0327868852459"}], "warnings": []}); assert isinstance(took, float) and 0 < took < 10000, took
    i = r.call("COMMAND", "INFO", "FT.HYBRID")[0]; eq(i[:6], [b"ft.hybrid", -7, ["readonly"], 0, 0, 0]); eq(sorted(i[6]), ["@read", "@search", "@slow"])
    assert r.call("COMMAND", "DOCS", "FT.HYBRID")[1]
    eq(r.call("COMMAND", "GETKEYS", *ask), r.call("COMMAND", "GETKEYS", "FT.SEARCH", "shop", "oak"))


def test_steps(r):
    shop(r); q = ("PARAMS", 2, "q", vec(3, 0)); ask = lambda *x: told(r.call("FT.HYBRID", "shop", "SEARCH", "lamp", "VSIM", "@v", "$q", *x, *q))
    eq(ask("LOAD", 2, "@t", "@n", "LIMIT", 0, 1), (5, [{"t": b"floor lamp", "n": b"30"}], []))
    eq(ask("LOAD", 4, "@t", "AS", "what", "@__key", "SORTBY", 2, "@n", "DESC", "LIMIT", 1, 2), (5, [{"what": b"floor lamp", "__key": b"s:3", "n": b"30"}, {"__key": b"s:2", "what": b"pine desk", "n": b"20"}], []))
    eq(ask("GROUPBY", 1, "@g", "REDUCE", "COUNT", 0, "AS", "c", "SORTBY", 2, "@c", "DESC"), (2, [{"g": b"a", "c": b"3"}, {"g": b"b", "c": b"2"}], []))
    n, rows, _ = ask("APPLY", "@__score * 1000", "AS", "x", "FILTER", "@x > 20", "COMBINE", "RRF", 2, "YIELD_SCORE_AS", "both"); eq(n, 2); assert near(rows[0]["x"], 1000 * float(rows[0]["both"])), rows
    eq(ask("LIMIT", 0, 0), (5, [], [])); eq(ask("LIMIT", 1000000, 1000000), (5, [], []))
    # What is missing in a formula ends the answer, but is no error.
    n, rows, warned = ask("LOAD", 1, "@nosuch", "APPLY", "@nosuch + 1", "AS", "x"); eq((n, rows), (5, [])); assert warned[0].startswith("SEARCH_VALUE_NOT_FOUND Could not find the value for a parameter name"), warned
    # JSON, and another name for the index.
    r.call("FT.CREATE", "j", "ON", "JSON", "SCHEMA", "$.t", "AS", "t", "TEXT", "$.v", "AS", "v", "VECTOR", "FLAT", 6, "TYPE", "FLOAT32", "DIM", 2, "DISTANCE_METRIC", "L2"); r.call("FT.ALIASADD", "jay", "j")
    r.call("JSON.SET", "j:1", "$", '{"t": "oak", "v": [1, 0], "o": {"p": 5}}'); r.call("JSON.SET", "j:2", "$", '{"t": "pine", "v": [3, 0]}')
    eq(told(r.call("FT.HYBRID", "jay", "SEARCH", "oak", "VSIM", "@v", "$q", "LOAD", 5, "@__key", "@t", "$.o.p", "AS", "p", *q)), (2, [{"__key": b"j:1", "t": b"oak", "p": b"5"}, {"__key": b"j:2", "t": b"pine"}], []))


def test_what_is_wrong_is_told(r):
    shop(r); q = ("PARAMS", 2, "q", vec(1, 0)); v = ("VSIM", "@v", "$q")
    no = lambda why, *c: fails(r.call("FT.HYBRID", *c), why)
    no("SEARCH_INDEX_NOT_FOUND", "nope", "SEARCH", "a", *v, *q)
    no("SEARCH_PARSE_ARGS FT.HYBRID currently supports only two subqueries", "shop", 3, "SEARCH", "a", *v, *q)
    no("SEARCH_SYNTAX VSIM argument is required", "shop", "SEARCH", "a", "SCORER", "BM25STD", "YIELD_SCORE_AS", "a")
    for why, near_by in (("SEARCH_SYNTAX Unknown field `x`", ("@x", "$q")), ("SEARCH_SYNTAX Expected a VECTOR field `t`", ("@t", "$q")), ("SEARCH_PARAM_NOT_FOUND Parameter not found `z`", ("@v", "$z")), ("SEARCH_SYNTAX Missing @ prefix", ("v", "$q")),
                         ("SEARCH_PARSE_ARGS Missing required argument K", ("@v", "$q", "KNN", 2, "EF_RUNTIME", 5)), ("SEARCH_SYNTAX Invalid K value", ("@v", "$q", "KNN", 2, "K", 0)), ("SEARCH_SYNTAX Invalid RADIUS value", ("@v", "$q", "RANGE", 2, "RADIUS", "nan")),
                         ("SEARCH_VECTOR_NOT_ALLOWED", ("@v", "$q", "FILTER", "*=>[KNN 2 @v $q]")), ("SEARCH_WEIGHT_NOT_ALLOWED", ("@v", "$q", "FILTER", "(oak)=>{$weight: 1}")), ("SEARCH_OPTION_INVALID", ("@w", "$q", "KNN", 4, "K", 1, "EF_RUNTIME", 5))):
        no(why, "shop", "SEARCH", "a", "VSIM", *near_by, *q)
    for why, c in (("SEARCH_PARSE_ARGS DIALECT is not supported in FT.HYBRID", ("DIALECT", 2)), ("SEARCH_PARSE_ARGS WINDOW: Value below minimum", ("COMBINE", "RRF", 2, "WINDOW", 0)), ("SEARCH_SYNTAX Missing value for BETA", ("COMBINE", "LINEAR", 2, "ALPHA", 1)),
                   ("SEARCH_PARSE_ARGS LIMIT: Argument specified multiple times", ("LIMIT", 0, 1, "LIMIT", 0, 1)), ("SEARCH_LIMIT_OVER LIMIT exceeds maximum of 1000000", ("LIMIT", 0, 1000001)), ("SEARCH_PARSE_ARGS NOSORT is not allowed with SORTBY", ("NOSORT", "SORTBY", 1, "@n")),
                   ("SEARCH_PROP_NOT_FOUND Property `x` not loaded nor in schema", ("SORTBY", 1, "@x")), ("SEARCH_PARSE_ARGS WITHCURSOR: Unknown argument", ("WITHCURSOR",)), ("SEARCH_FIELD_DUP", ("COMBINE", "RRF", 0, "YIELD_SCORE_AS", "__score"))):
        no(why, "shop", "SEARCH", "a", *v, *q, *c)
    no("SEARCH_VECTOR_NOT_ALLOWED", "shop", "SEARCH", "@v:[VECTOR_RANGE 1 $q]", *v, *q); no("SEARCH_SYNTAX", "shop", "SEARCH", "(a", *v, *q)


def test_the_lists_are_those_of_a_search():
    """Many documents in many shards: what comes is what follows from the two lists, which FT.SEARCH gives one at a time."""
    with Server(*DEBUG, "--shards", "8") as s:
        r = s.conn()
        for metric, kind in ("L2", "HNSW"), ("COSINE", "FLAT"):
            r.call("FLUSHALL"); r.call("FT.CREATE", "x", "SCHEMA", "t", "TEXT", "g", "TAG", "n", "NUMERIC", "v", "VECTOR", kind, 6, "TYPE", "FLOAT32", "DIM", 4, "DISTANCE_METRIC", metric)
            for i in range(3000): r.send("HSET", "d:%d" % i, "t", " ".join(rnd.choices(WORDS, k=rnd.randint(1, 9))), "g", rnd.choice("abc"), "n", i, "v", vec(*(rnd.gauss(0, 1) for _ in range(4))))
            for _ in range(3000): r.read()
            for turn in range(40):
                q, k, window = vec(*(rnd.gauss(0, 1) for _ in range(4))), rnd.choice((1, 10, 50, 400)), rnd.choice((1, 20, 100, 1000))
                words, only = rnd.choice(("lamp", "oak|pine", "red round", "-desk old", "@n:[0 900] lamp")), rnd.choice((None, "@g:{a}", "glass @n:[100 2900]", "@n:[5 9]"))
                more = ("PARAMS", 2, "q", q)
                a = r.call("FT.SEARCH", "x", words, "NOCONTENT", "WITHSCORES", "LIMIT", 0, window, *more); a = list(zip(a[1::2], map(float, a[2::2])))
                b = r.call("FT.SEARCH", "x", "(%s)=>[KNN %d @v $q AS far]" % (only or "*", min(k, window)), "SORTBY", "far", "RETURN", 1, "far", "LIMIT", 0, window, "DIALECT", 2, *more)
                b = [(x, (lambda d: 1 / (1 + d) if metric == "L2" else (2 - d) / 2)(float(y[1]))) for x, y in zip(b[1::2], b[2::2])]
                want, linear = {}, turn % 2
                for side, v in enumerate((a, b)):
                    for i, (x, score) in enumerate(v): want[x] = want.get(x, 0) + ((0.3, 0.7)[side] * score if linear else 1 / (61 + i))
                n, rows, warned = told(r.call("FT.HYBRID", "x", "SEARCH", words, "VSIM", "@v", "$q", "KNN", 2, "K", k, *(("FILTER", only) if only else ()), "COMBINE", "LINEAR" if linear else "RRF", 2, "WINDOW", window, "LIMIT", 0, 5000, *more))
                eq((n, warned, len(rows)), (len(want), [], len(want))); assert all(near(x["__score"], want[x["__key"]]) for x in rows), (words, only, k, window)
                score = [float(x["__score"]) for x in rows]; eq(score, sorted(score, reverse=True))
                first = told(r.call("FT.HYBRID", "x", "SEARCH", words, "VSIM", "@v", "$q", "KNN", 2, "K", k, *(("FILTER", only) if only else ()), "COMBINE", "LINEAR" if linear else "RRF", 2, "WINDOW", window, "LIMIT", 3, 5, *more))
                eq(first, (n, rows[3:8], []))


def test_the_nearest_count_most():
    """Worked out here from the vectors, which have any length: as FT.SEARCH measures it, the nearest first, by place and by score,
    also within a distance and with a filter, and it is the nearest that are kept. A real Redis turns that round in two places."""
    far = {"L2": lambda q, v: sum((a - b) ** 2 for a, b in zip(q, v)), "IP": lambda q, v: 1 - sum(a * b for a, b in zip(q, v)), "COSINE": lambda q, v: 1 - sum(a * b for a, b in zip(q, v)) / math.hypot(*q) / math.hypot(*v)}
    with Server(*DEBUG, "--shards", "8") as s:
        r = s.conn()
        r.call("FT.CREATE", "x", "SCHEMA", "t", "TEXT", "g", "TAG", *sum([[m, "VECTOR", kind, 6, "TYPE", "FLOAT32", "DIM", 3, "DISTANCE_METRIC", m] for m, kind in (("L2", "FLAT"), ("IP", "HNSW"), ("COSINE", "FLAT"))], []))
        docs = {}
        for i in range(800):
            v, g = [rnd.gauss(0, 1) * rnd.choice((0.1, 1, 30)) for _ in range(3)], rnd.choice("abc"); docs[b"d:%d" % i] = v, g
            r.call("HSET", "d:%d" % i, "t", "oak", "g", g, *sum([[m, vec(*v)] for m in far], []))
        for turn in range(150):
            m, q, only, window = rnd.choice(list(far)), [rnd.gauss(0, 1) * rnd.choice((0.1, 1, 30)) for _ in range(3)], rnd.choice((None, "a")), rnd.choice((1, 7, 50, 1000))
            want = sorted((far[m](q, v), k) for k, (v, g) in docs.items() if only in (None, g))
            if turn % 2: radius = rnd.choice(want)[0]; radius += abs(radius) * 1e-3; near_by, want = ("RANGE", 2, "RADIUS", max(radius, 0)), [x for x in want if x[0] <= max(radius, 0)]
            else: k = rnd.choice((1, 5, 400)); near_by, want = ("KNN", 4, "K", k, "EF_RUNTIME", 800) if m == "IP" else ("KNN", 2, "K", k), want[:k]
            want = want[:window]; most = max([1] + [abs(1 - d) for d, _ in want])
            good = {"L2": lambda d: 1 / (1 + d), "IP": lambda d: (1 + (1 - d) / most) / 2, "COSINE": lambda d: 1 - d / 2}[m]
            for how in "RRF", "LINEAR":
                n, rows, _ = told(r.call("FT.HYBRID", "x", "SEARCH", "nobody", "VSIM", "@" + m, "$q", *near_by, *(("FILTER", "@g:{a}") if only else ()), "YIELD_SCORE_AS", "near", "COMBINE", how, 2, "WINDOW", window, "LIMIT", 0, 1000, "PARAMS", 2, "q", vec(*q)))
                what = (m, near_by, only, window, how)
                assert n == len(rows) == len(want), (what, n, len(rows), len(want)); assert all(0 <= float(x["near"]) <= 1 for x in rows), (what, rows[:3])
                for i, (x, (d, k)) in enumerate(zip(rows, want)):
                    # Two may be equally far for a float of 32 bits.
                    assert x["__key"] == k or near(far[m](q, docs[x["__key"]][0]), d), (what, i, x, k, d)
                    assert math.isclose(float(x["near"]), good(d), rel_tol=1e-4, abs_tol=1e-5) and near(x["__score"], 0.7 * float(x["near"]) if how == "LINEAR" else 1 / (61 + i)), (what, i, x, good(d))


def test_products(r):
    """IP is COSINE for vectors of length 1. For others there is an order, too, and nothing that is not a number."""
    r.call("FT.CREATE", "x", "SCHEMA", "t", "TEXT", "c", "VECTOR", "FLAT", 6, "TYPE", "FLOAT32", "DIM", 2, "DISTANCE_METRIC", "COSINE", "p", "VECTOR", "FLAT", 6, "TYPE", "FLOAT32", "DIM", 2, "DISTANCE_METRIC", "IP", "b", "VECTOR", "FLAT", 6, "TYPE", "INT8", "DIM", 2, "DISTANCE_METRIC", "IP")
    for i in range(7): v = vec(math.cos(i / 2), math.sin(i / 2)); r.call("HSET", "d:%d" % i, "t", WORDS[i], "c", v, "p", v)
    ask = lambda f, q, *c, near_by=(): told(r.call("FT.HYBRID", "x", "SEARCH", "desk|lamp", "VSIM", "@" + f, "$q", *near_by, "YIELD_SCORE_AS", "near", *c, "PARAMS", 2, "q", q))[1]
    for how in ("COMBINE", "LINEAR", 0), ():
        a, b = ask("c", vec(0.6, 0.8), *how), ask("p", vec(0.6, 0.8), *how)
        eq(len(a), 7); eq([x["__key"] for x in a], [x["__key"] for x in b]); assert all(near(x[k], y[k]) for x, y in zip(a, b) for k in ("near", "__score")), (a, b)
    # Bytes, whose products are large: what the words say still counts, and the vector, too.
    for i in range(7): r.call("HSET", "d:%d" % i, "b", struct.pack("2b", 100 - i * 30, 20))
    a = ask("b", struct.pack("2b", 100, 0), "COMBINE", "LINEAR", 4, "ALPHA", 0, "BETA", 1)
    eq([(x["__key"], round(float(x["near"]), 5)) for x in a], [(b"d:%d" % i, round(1 - i * 0.15, 5)) for i in range(7)])
    # No product is too large, and none of them hides the order of the rest.
    for i, v in enumerate([(3e38, 3e38), (1e38, 0), (1, 0), (0, 0), (-1, 0), (-1e38, 0), (-3e38, -3e38)]): r.call("HSET", "d:%d" % i, "p", vec(*v))
    for q in (1, 1), (3e38, 3e38), (1e-30, 1e-30):
        for how in ("COMBINE", "LINEAR", 4, "ALPHA", 0, "BETA", 1), ("COMBINE", "LINEAR", 0), ():
            for near_by in (), ("RANGE", 2, "RADIUS", "inf"):
                a = ask("p", vec(*q), *how, near_by=near_by); score = {x["__key"]: float(x["near"]) for x in a if "near" in x}
                assert len(score) == 7 and all(0 <= x <= 1 for x in score.values()) and all(math.isfinite(float(x["__score"])) for x in a), (q, a)
                v = [score[b"d:%d" % i] for i in range(7)]; assert v == sorted(v, reverse=True) and v[0] > v[3] > v[6], (q, v)
    # A distance that is none.
    r.call("HSET", "d:0", "p", vec(float("nan"), 1))
    assert all(0 <= float(x.get("near", 0)) <= 1 and math.isfinite(float(x["__score"])) for x in ask("p", vec(1, 1), "COMBINE", "LINEAR", 0))


def test_who_may(r):
    shop(r); r.call("FT.CREATE", "all", "SCHEMA", "t", "TEXT", "v", "VECTOR", "FLAT", 6, "TYPE", "FLOAT32", "DIM", 2, "DISTANCE_METRIC", "L2")
    ask = lambda name: ("FT.HYBRID", name, "SEARCH", "lamp", "VSIM", "@v", "$q", "PARAMS", 2, "q", vec(3, 0))
    r.call("ACL", "SETUSER", "ann", "on", ">pw", "+@read", "+auth", "+multi", "+exec", "+eval", "~s:*"); r.call("ACL", "SETUSER", "bob", "on", ">pw", "+@all", "%W~*", "%R~s:*"); r.call("ACL", "SETUSER", "cat", "on", ">pw", "+@all", "-@search", "~*")
    try:
        c = Conn(port(r))
        for who in ("ann", "bob"):
            eq(c.call("AUTH", who, "pw"), "OK"); eq(len(keys(c.call(*ask("shop")))), 5); fails(c.call(*ask("all")), "NOPERM"); fails(c.call("FT.HYBRID", "all", "junk", 1, 2, 3, 4), "NOPERM")
            c.call("MULTI"); c.call(*ask("all")); x = c.call("EXEC"); assert isinstance(x, Err) or isinstance(x[0], Err), x
            fails(c.call("EVAL", "return redis.call('FT.HYBRID', 'all', 'SEARCH', 'lamp', 'VSIM', '@v', '$q', 'PARAMS', 2, 'q', ARGV[1])", 0, vec(3, 0)))
        eq(c.call("AUTH", "cat", "pw"), "OK"); fails(c.call(*ask("shop")), "NOPERM")
    finally: r.call("ACL", "DELUSER", "ann", "bob", "cat")


def test_in_transactions_and_scripts(r):
    shop(r); q = ("PARAMS", 2, "q", vec(9, 0)); ask = ("FT.HYBRID", "shop", "SEARCH", "stool", "VSIM", "@v", "$q", "KNN", 2, "K", 1, *q)
    r.call("MULTI"); r.call(*ask); r.call("HSET", "s:0", "t", "stool", "v", vec(9, 0)); r.call(*ask); r.call("FT.HYBRID", "shop", "junk", 1, 2, 3, 4); a = r.call("EXEC")
    eq((keys(a[0]), a[1], keys(a[2])), (["s:4"], 0, ["s:0"])); fails(a[3], "SEARCH_SYNTAX")
    eq(r.call("EVAL", "redis.call('HSET', 's:0', 't', 'oak'); local a = redis.call('FT.HYBRID', 'shop', 'SEARCH', 'stool', 'VSIM', '@v', '$q', 'KNN', 2, 'K', 1, 'PARAMS', 2, 'q', ARGV[1]); return {a[2], a[4][1][2], #a}", 0, vec(9, 0)), [1, b"s:0", 8])
    eq(r.call("EVAL_RO", "return redis.call('FT.HYBRID', 'shop', 'SEARCH', 'oak', 'VSIM', '@v', '$q', 'PARAMS', 2, 'q', ARGV[1])[2]", 0, vec(9, 0)), 5)


def test_a_part_of_a_cluster():
    """It answers from the keys that are here, as FT.SEARCH does."""
    with Server("--cluster-enabled", "yes", "--cluster-port", str(free_port())) as s:
        r = s.conn(); r.call("CLUSTER", "ADDSLOTSRANGE", 0, 16383); until(lambda: b"cluster_state:ok" in r.call("CLUSTER", "INFO"), 20)
        shop(r); eq(len(r.call("FT.SEARCH", "shop", "*", "NOCONTENT")), 6)
        eq(len(keys(r.call("FT.HYBRID", "shop", "SEARCH", "lamp", "VSIM", "@v", "$q", "PARAMS", 2, "q", vec(3, 0)))), 5)


def test_while_others_write():
    """A document that is handed over fits, none comes twice, and one that is there all the time is never left out."""
    with Server(*DEBUG, "--appendonly", "no", "--threads", "4") as s:
        r = s.conn(); r.call("FT.CREATE", "x", "SCHEMA", "g", "TAG", "n", "NUMERIC", "SORTABLE", "t", "TEXT", "v", "VECTOR", "FLAT", 6, "TYPE", "FLOAT32", "DIM", 2, "DISTANCE_METRIC", "L2")
        for i in range(300): r.call("HSET", "still:%d" % i, "g", "on", "n", i, "t", "always", "v", vec(i, 0))
        stop, bad = [], []

        def others(seed):
            c, mine = s.conn(), random.Random(seed)
            while not stop:
                i, x = mine.randrange(200), mine.random()
                if x < 0.8: on = mine.random() < 0.5; c.call("HSET", "move:%d" % i, "g", "on" if on else "off", "n", 1000 if on else 2000, "t", "always" if on else "never", "v", vec(i, 1))
                elif x < 0.9: c.call("RENAME", "move:%d" % i, "move:%d" % mine.randrange(200))
                else: c.call("DEL", "move:%d" % i)

        def asks():
            c = s.conn()
            try:
                while not stop:
                    for words, near_by in (("always", ("KNN", 2, "K", 5000, "FILTER", "@g:{on}")), ("@g:{on} @n:[0 1000]", ("RANGE", 2, "RADIUS", 1000000, "FILTER", "always"))):
                        a = c.call("FT.HYBRID", "x", "SEARCH", words, "VSIM", "@v", "$q", *near_by, "COMBINE", "RRF", 2, "WINDOW", 5000, "LOAD", 3, "@__key", "@g", "@n", "LIMIT", 0, 5000, "PARAMS", 2, "q", vec(1, 1))
                        n, rows, _ = told(a); names = [x["__key"] for x in rows]
                        if [x for x in rows if x["g"] != b"on" or float(x["n"]) > 1000]: bad.append((words, "wrong", rows[:3]))
                        if len({x for x in names if x.startswith(b"still:")}) != 300: bad.append((words, "missing", len(rows)))
                        if len(set(names)) != len(names) or n != len(rows): bad.append((words, "twice", n, len(rows)))
            except Exception as e: bad.append(repr(e))
        ts = [threading.Thread(target=others, args=(i,)) for i in range(3)] + [threading.Thread(target=asks) for _ in range(2)]
        for t in ts: t.start()
        time.sleep(3); stop.append(1)
        for t in ts: t.join()
        eq(bad[:3], [])


def test_nonsense():
    """Numbers from nowhere take no memory and no time, and nothing brings it down."""
    with Server(*DEBUG, "--appendonly", "no") as s:
        r = s.conn(timeout=60); shop(r); q = ("PARAMS", 2, "q", vec(1, 0)); v = ("VSIM", "@v", "$q"); big = (2**31 - 1, 2**31, 2**63 - 1, 2**63, 2**64, 10**30, "1e18", -1, "nan", "inf", "")
        was = resident(s.p)
        def ask(*c):
            t = time.time(); a = r.call("FT.HYBRID", "shop", "SEARCH", *c); assert time.time() - t < 2, (str(c)[:200], time.time() - t); return a
        for x in big:
            for c in (("KNN", 2, "K", x), ("KNN", x, "K", 1), ("KNN", 4, "K", x, "EF_RUNTIME", x), ("RANGE", 2, "RADIUS", x), ("RANGE", 4, "RADIUS", x, "EPSILON", x), ("FILTER", x, "*", "BATCH_SIZE", 5), ("FILTER", 3, "@g:{a}", "BATCH_SIZE", x),
                      ("COMBINE", "RRF", 2, "WINDOW", x), ("COMBINE", "RRF", x, "WINDOW", 1), ("COMBINE", "RRF", 2, "CONSTANT", x), ("COMBINE", "LINEAR", 4, "ALPHA", x, "BETA", x), ("KNN", 2, "K", x, "COMBINE", "RRF", 2, "WINDOW", x), ("LIMIT", 0, x), ("LIMIT", x, x), ("LIMIT", x, 1),
                      ("SORTBY", x, "@n"), ("LOAD", x, "@n"), ("GROUPBY", x, "@g"), ("GROUPBY", 1, "@g", "REDUCE", "COUNT", x), ("PARAMS", x, "q", "x"), ("TIMEOUT", x)): ask("lamp", *v, *c, *(() if c[0] == "PARAMS" else q))
        eq(told(ask("lamp", *v, "KNN", 2, "K", 2**63 - 1, "COMBINE", "RRF", 2, "WINDOW", 2**31 - 1, "LIMIT", 0, 1000000, *q))[0], 5)
        deep = 100000
        for x in ("(" * deep, "-(" * deep, "a|" * deep, "%" * 5000 + "a", "@n:[" + "9" * deep + " 1]", b"\xff" * deep, "a" * 1_000_000): ask(x, *v, *q); ask("lamp", *v, "FILTER", x, *q); ask("lamp", *v, "APPLY", x, "AS", "y", *q); ask("lamp", *v, "FILTER", "*", "FILTER", x, *q)
        ask("lamp", *v, *q, *("APPLY", "1", "AS", "x") * 20000); ask("lamp", *v, *q, *("LOAD", 1, "@n") * 20000); ask("lamp", *v, *q, "SORTBY", 20000, *("@n",) * 20000); ask("lamp", *v, *q, "GROUPBY", 1, "@g", *("REDUCE", "COUNT", 0) * 20000)
        words = [b"SEARCH", b"VSIM", b"@v", b"$q", b"KNN", b"RANGE", b"K", b"RADIUS", b"FILTER", b"COMBINE", b"RRF", b"LINEAR", b"WINDOW", b"LOAD", b"SORTBY", b"GROUPBY", b"REDUCE", b"COUNT", b"APPLY", b"AS", b"LIMIT", b"PARAMS", b"q", vec(1, 0), b"0", b"1", b"2", b"4", b"-1", b"9999999999", b"*", b"lamp", b"@n",
                 b"@__score", b"@n + 1", b"", b"\0", b"YIELD_SCORE_AS", b"x", b"SCORER", b"NOSORT"]
        good = [b"lamp", b"VSIM", b"@v", b"$q", b"KNN", b"2", b"K", b"3", b"COMBINE", b"RRF", b"2", b"WINDOW", b"5", b"LOAD", b"2", b"@n", b"@__key", b"APPLY", b"@n * 2", b"AS", b"x", b"SORTBY", b"2", b"@x", b"DESC", b"LIMIT", b"0", b"3", b"PARAMS", b"2", b"q", vec(1, 0)]
        for _ in range(4000):
            c = list(good) if rnd.random() < 0.7 else [rnd.choice(words) for _ in range(rnd.randint(4, 40))]
            for _ in range(rnd.randint(1, 4)):
                i, x = rnd.randrange(len(c)), rnd.random()
                if x < 0.3 and len(c) > 5: del c[i]
                elif x < 0.7: c[i] = rnd.choice(words)
                else: c.insert(i, rnd.choice(words))
            r.send("FT.HYBRID", "shop", "SEARCH", *c); a = r.read(); assert isinstance(a, (Err, list)), a
        eq(r.call("PING"), "PONG"); assert resident(s.p) - was < 300 << 20, (was, resident(s.p))


main(globals(), lambda: Server(*DEBUG))
