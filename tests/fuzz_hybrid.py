"""FT.HYBRID for fuzz.py: random questions with words and a vector, to BloodKV and to a Redis with the RediSearch module.

The documents and queries are those of fuzz_search.py, which compares what FT.SEARCH finds by words and by vectors. So here
each half is first asked for alone, and only when both servers agree on both, they have to agree on the two together. What
has to come is also worked out from the halves (`right`), so that it is clear who is right.

In two things BloodKV goes its own way on purpose (`another_way`): with IP the nearest get the best score, and a radius goes
by distance also with a filter. There it is compared with what is worked out from what the module finds (`found_there`)."""
import random
import re
import struct
import time

import fuzz_search as F
from fuzz_search import dumps, flat, js, pick
from resp import Err

R = random.Random()
P = R.random
KEYS = F.KEYS
VECTORS = {}  # name of the field: whether it is a graph, metric, numbers, type and how it is packed
SMALL = [False]  # few different vectors, so that many are equally far


def vector_fields(json):
    VECTORS.clear()
    SMALL[0] = P() < 0.2
    for f in ("v", "w"):
        VECTORS[f] = (pick(True, False), pick("L2", "L2", "IP", "COSINE"), pick(1, 2, 3, 20), *pick(("FLOAT32", "f"), ("FLOAT32", "f"), ("FLOAT64", "d"), ("INT8", "b"), ("UINT8", "B")))
    out = []
    for f, (graph, metric, dim, kind, _) in VECTORS.items():
        out += ["$." + f, "AS", f] if json else [f]
        # In a graph it looks at everything: what else it finds is chance.
        out += ["VECTOR", *(["HNSW", 8, "EF_RUNTIME", 200] if graph else ["FLAT", 6]), "TYPE", kind, "DIM", dim, "DISTANCE_METRIC", metric]
    return out


def a_vector(f, json=False):
    _, metric, dim, _, code = VECTORS[f]
    dim += P() < 0.01
    low, high = (0 if code == "B" else -3, 3) if SMALL[0] else (0 if code == "B" else -120, 120)
    v = [R.randint(low, high) if code in "bB" or SMALL[0] else round(R.uniform(low, high) / 60, 3) for _ in range(dim)]
    if metric == "COSINE" and not any(v):
        v[0] = 1
    return v if json else struct.pack("<%d%s" % (dim, code), *v)


def write(json):
    """A change to a document. `z` is new every time, see fuzz_search.write."""
    k = R.choice(KEYS)
    c = F.change(json, k)
    if c[0] == "HSET" and P() < 0.8:
        c += sum(([f, a_vector(f)] for f in R.sample("vw", pick(1, 2))), [])
    if c[0] == "JSON.SET" and c[2] == "$" and P() < 0.8:
        c = c[:3] + [dumps({**js.loads(c[3]), **{f: a_vector(f, True) for f in R.sample("vw", pick(1, 2))}})]
    F.write.n += 1
    if c[0] in ("RENAME", "COPY"):
        k = c[2]
    return [c, ["JSON.SET", k, "$.z", F.write.n] if json else ["HSET", k, "z", F.write.n]]


class Question:
    """`FT.HYBRID` with its parts, so that each half can be asked for alone."""

    def __init__(self, name, steps):
        self.name, self.words = name, F.query() if P() < 0.9 else pick("*", "the", "", "hello|red|shoe|lamp")
        self.scorer = pick(None, None, None, "BM25STD", "BM25STD.TANH", "BM25STD.NORM", "DOCSCORE")
        self.field = pick("v", "w")
        graph = VECTORS[self.field][0]
        self.range = P() < 0.3
        self.k = None if self.range else pick(None, 1, 2, 3, 5, 100, 1 << 40)
        self.radius = pick(0, 0.3, 1, 2, 4.5, 30, 1000, "inf")
        self.filter = pick(None, None, F.leaf(), F.query(), "@n:[0 5]", "red|shoe", "the")
        self.linear = P() < 0.4
        self.window = pick(None, None, 1, 2, 3, 5, 100, 1000)  # it takes memory for all of them at once
        self.constant = pick(None, None, 1, 0, 0.5, 100, -0.25)
        self.weights = pick(None, None, (1, 1), (0, 1), (1, 0), (0.5, 2), (-1, 1), (0.3, 0.7))
        self.names = [pick(None, x) for x in ("wo", "ne", "bo")]
        self.params = ["w", pick("red", "hello", "green sea"), "n", F.num(), "q", a_vector(self.field)]
        aim = []
        if self.range:
            aim = ["RANGE", 4 if graph else 2, "RADIUS", self.radius] + ["EPSILON", 100] * graph
        elif self.k:
            aim = ["KNN", 2, "K", self.k]
            if graph and P() < 0.2:
                aim = ["KNN", 4, "EF_RUNTIME", 300] + aim[2:]
        near = ["VSIM", "@" + self.field, "$q", *aim]
        if self.filter is not None:
            near += ["FILTER"] + (pick([], [1]) if re.search(r"\D", self.filter) else [1]) + [self.filter]
            if not self.range and near[-2] == 1 and P() < 0.3:
                near[-2:] = [3, self.filter, "POLICY", pick("ADHOC", "BATCHES")]
        as_ = lambda i: ["YIELD_SCORE_AS", self.names[i]] if self.names[i] else []
        self.head = ["FT.HYBRID", name] + pick([], ["2"]) + ["SEARCH", self.words] + (["SCORER", self.scorer] if self.scorer else []) + as_(0) + near + as_(1)
        o = sum(([a, b] for a, b in R.sample([("WINDOW", self.window), ("CONSTANT", None if self.linear else self.constant)], 2) if b is not None), [])
        if self.linear and self.weights:
            o = pick(o + ["ALPHA", self.weights[0], "BETA", self.weights[1]], ["BETA", self.weights[1], *o, "ALPHA", self.weights[0]])
        inside = pick([], as_(2))
        self.mix = ["COMBINE", "LINEAR" if self.linear else "RRF", len(o + inside), *o, *inside] + ([] if inside else as_(2)) if o or self.linear or self.names[2] else []
        self.steps = steps(self)

    def all(self):
        parts = [self.mix, ["PARAMS", len(self.params), *self.params], *self.steps]
        if P() < 0.3:
            parts.append(["TIMEOUT", 10000])
        # Those that are steps keep their order.
        at = sorted(R.sample(range(len(parts) + 3), len(parts) - len(self.steps)))
        out, rest, steps = [], [x for x in parts if not any(x is y for y in self.steps)], list(self.steps)
        for i in range(len(parts) + 3):
            if i in at and rest:
                out += rest.pop(0)
            elif steps:
                out += steps.pop(0)
        out += sum(rest + steps, [])
        if out[:1] == ["FILTER"] and self.filter is None and not self.names[1]:
            # Right behind the vector it is the filter of that.
            self.filter, self.head, out = out[1], self.head + out[:2], out[2:]
        return self.head + out

    def plain(self, sums=None):
        """The same without steps, with every score and every document. With `sums`, such as (1, 0), all are added up in that way."""
        o = [] if self.window is None else ["WINDOW", self.window]
        o += ["ALPHA", self.weights[0], "BETA", self.weights[1]] if self.linear and self.weights else ["CONSTANT", self.constant] if not self.linear and self.constant is not None else []
        if sums:
            o = ["WINDOW", 1000, "ALPHA", sums[0], "BETA", sums[1]]
        head = [x for x in self.head if x != "YIELD_SCORE_AS" and x not in ("wo", "ne")]
        i = head.index("VSIM")
        return head[:i] + ["YIELD_SCORE_AS", "wo"] + head[i:] + ["YIELD_SCORE_AS", "ne", "COMBINE", "LINEAR" if self.linear or sums else "RRF", len(o), *o, "LIMIT", 0, 1000, "PARAMS", len(self.params), *self.params]

    def halves(self):
        """Each half as an FT.SEARCH, with what it is measured by."""
        p = ["PARAMS", len(self.params), *self.params, "LIMIT", 0, 1000, "DIALECT", 2]
        a = ["FT.SEARCH", self.name, self.words, "WITHSCORES", "NOCONTENT", *(["SCORER", self.scorer] if self.scorer else []), *p]
        q = "(%s)" % self.filter if self.filter is not None else "*"
        if self.range:
            q = "%s @%s:[VECTOR_RANGE %s $q]=>{$yield_distance_as: far%s}" % (q if q != "*" else "", self.field, self.radius, "; $epsilon: 100" if VECTORS[self.field][0] else "")
        else:
            q += "=>[KNN 1000 @%s $q AS far]" % self.field
        return a, ["FT.SEARCH", self.name, q, "SORTBY", "far", "RETURN", 1, "far", *p]


def steps(fields):
    """What comes after the two: only what gives the same again, so equal rows are told apart by their keys."""
    def make(q):
        both = q.names[2] or "__score"
        out, has, loaded = [], {}, []
        star = P() < 0.05
        for f in R.sample(["n", "m", "z", "g", "t", "s"], pick(0, 0, 1, 2, 3)):
            name = pick(f, f, "x" + f)
            loaded.append(["@" + f] + (["AS", name] if name != f else []))
            has[name] = "num" if f in "nmz" else "text"
        if loaded or P() < 0.1:
            loaded += [["@__key"]] + pick([], [["@__score"]], [["@nosuch"]])
        # Of a field that the index can sort by the module has no value unless it is loaded.
        for f in "nmz":
            if f not in fields and f not in has and P() < 0.5:
                has[f] = "num"
        if not loaded or ["@__score"] in loaded:
            has[both] = "num"
        for i, n in enumerate(q.names[:2]):
            if n:
                has[n] = "num"
        if star:
            loaded, has = [], {}  # the module knows no names of scores then
        num = lambda: "@" + pick(*([k for k, v in has.items() if v == "num"] or ["z"]))
        grouped = seen = False
        for _ in range(pick(0, 1, 1, 2, 3)):
            x = P()
            if x < 0.3 and has:
                name = "y%d" % len(out)
                out.append(["APPLY", pick("%s * 2", "%s + 1", "case(exists(%s), %s, -1)", "exists(%s)", "abs(%s)").replace("%s", num()), "AS", name])
                has[name] = "num"
            elif x < 0.5 and has and not any(s[0] == "FILTER" for s in out):
                out.append(["FILTER", pick("%s > 1.01", "%s < 0.02", "exists(%s)", "!exists(%s)", "%s != 3") .replace("%s", num())])
            elif x < 0.75 and has and not any(s[0] == "SORTBY" for s in out):
                v = R.sample(list(has), pick(1, 1, min(2, len(has))))
                if grouped:
                    v += [k for k in keys if k not in v]
                c = sum([["@" + k] + pick([], ["ASC"], ["DESC"]) for k in v], [])
                out.append(["SORTBY", len(c), *c])
                seen = True
            elif x < 0.9 and has and not grouped:
                keys = R.sample(list(has), pick(1, 1, min(2, len(has))))
                some = num()
                out.append(["GROUPBY", len(keys)] + ["@" + k for k in keys] + ["REDUCE", "COUNT", 0, "AS", "c"] + pick([], ["REDUCE", pick("SUM", "MIN", "MAX", "AVG", "COUNT_DISTINCT"), 1, some, "AS", "r"], ["REDUCE", "TOLIST", 1, some, "AS", "l"]))
                has = {**{k: has[k] for k in keys}, "c": "num"}
                grouped, seen = True, False
        if grouped and not seen:
            out.append(["LIMIT", 0, 1000])
        elif not any(s[0] == "SORTBY" for s in out) and P() < 0.1:
            out += [["NOSORT"], ["LIMIT", 0, 1000]]
        elif P() < 0.5:
            out.insert(R.randint(max([i + 1 for i, s in enumerate(out) if s[0] == "GROUPBY"], default=0), len(out)), ["LIMIT", pick(0, 0, 1, 3), pick(1, 2, 5, 100)] if P() < 0.9 else ["LIMIT", 0, 0])
        for v in [loaded[:1], loaded[1:]] if P() < 0.3 else [loaded]:
            if v:
                v = sum(v, [])
                out.insert(R.randint(0, len(out)), ["LOAD", len(v), *v])
        if star:
            out.insert(R.randint(0, len(out)), ["LOAD", "*"])
        return out
    return make


def half(r, far):
    """The documents and what they are measured by, or nothing for an error."""
    if isinstance(r, dict):
        return [(x["id"], float(x["extra_attributes"][b"far"] if far else x["score"])) for x in r["results"]]
    if not isinstance(r, list):
        return None
    return [(r[i], float(dict(zip(r[i + 1][::2], r[i + 1][1::2]))[b"far"] if far else r[i + 1])) for i in range(1, len(r), 2)]


def even(a, b, far=1e-5):
    return a == b or a != a and b != b or abs(a - b) <= far * max(abs(a), abs(b), 0.1)


def halves_agree(x, y):
    return x is not None and y is not None and [k for k, _ in x] == [k for k, _ in y] and all(even(p, q) for (_, p), (_, q) in zip(x, y))


def tight(v, at=None, twins=False):
    """Whether two that follow each other differ only by the last digits (with `twins` also not at all), or the last one that
    counts is as far as the next."""
    return any((twins or p != q) and even(p, q) for (_, p), (_, q) in zip(v, v[1:])) or at is not None and 0 < at < len(v) and even(v[at - 1][1], v[at][1])


def right(q, words, near):
    """What has to come: for each document its three scores, the best first."""
    window = 20 if q.window is None else q.window
    metric = VECTORS[q.field][1]
    near = near[:min(window, q.k or 10) if not q.range else window]
    most = max([1] + [abs(1 - d) for _, d in near])  # of the products
    good = {"L2": lambda d: 1 / (1 + d), "IP": lambda d: (1 + (1 - d) / most) / 2, "COSINE": lambda d: (2 - d) / 2}[metric]
    a, b = q.weights or (0.3, 0.7)
    c = 60 if q.constant is None else q.constant
    out = {}
    for side, v in enumerate((words[:window], [(k, good(d)) for k, d in near])):
        for i, (k, s) in enumerate(v):
            row = out.setdefault(k, [None, None, 0.0])
            row[side] = s
            row[2] += (a, b)[side] * s if q.linear else 1 / (c + i + 1)
    return out


def is_right(a, want):
    """Whether the answer to `Question.plain` has all of these, each with its scores, in the order of their points."""
    have = {r[b"__key"]: [float(r[x]) if x in r else None for x in (b"wo", b"ne", b"__score")] for r in a[1]}
    order = [float(r[b"__score"]) for r in a[1]]
    return a[0] == len(a[1]) == len(want) and not a[2] and have.keys() == want.keys() and all(same(have[k], want[k]) for k in want) and not any(x < y for x, y in zip(order, order[1:]))


def another_way(q, near):
    """Whether the module comes to something else, which is not wanted here."""
    window = 20 if q.window is None else q.window
    if q.range and q.filter is not None and len(near) > (window if q.linear else 1):
        return True  # it goes by the order of indexing: for the place, and for what is left out
    return VECTORS[q.field][1] == "IP" and len(near) > 0 and bool(q.names[1] or q.linear and (q.weights or (0, 1))[1])


def found_there(q, theirs):
    """What the module finds by words, with the points, and near the vector, with the distances, the best first."""
    words, near = (answers(theirs, q.plain(sums)) for sums in ((1, 0), (0, 1)))
    if not (type(words) is type(near) is tuple) or words[2] or near[2]:
        return None
    far = {"L2": lambda s: 1 / s - 1 if s else float("inf"), "IP": lambda s: 2 * s - 1, "COSINE": lambda s: 2 - 2 * s}[VECTORS[q.field][1]]
    return [(r[b"__key"], float(r[b"wo"])) for r in words[1] if b"wo" in r], sorted([(r[b"__key"], far(float(r[b"ne"]))) for r in near[1] if b"ne" in r], key=lambda x: x[1])


def told(r):
    """Total, rows and warnings of an answer in either protocol. Every number is a float, a row a dict of texts."""
    if isinstance(r, Err) or r is None:
        return r
    if isinstance(r, list):
        if r[::2] != ["total_results", "results", "warnings", "execution_time"]:
            return ("shape", r)
        r = dict(zip(r[::2], r[1::2]))
        r["results"] = [dict(zip(x[::2], x[1::2])) for x in r["results"]]
    if list(r) != ["total_results", "results", "warnings", "execution_time"] or not 0 <= float(r["execution_time"]) < 1e5:
        return ("shape", r)
    return r["total_results"], r["results"], r["warnings"]


def same(a, b):
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    try:
        return a == b or type(a) is type(b) and even(float(a), float(b))
    except (TypeError, ValueError):
        return False


def loose(rows):
    """Lists come in any order, and what is in an object of JSON, too."""
    short = lambda v: (0, float(v)) if re.fullmatch(rb"-?\d*\.?\d+(e[-+]?\d+)?|-?inf", v or b"") else (1, repr(v))
    plain = lambda k, v: sorted(v, key=short) if isinstance(v, list) else js.dumps(js.loads(v), sort_keys=True).encode() if k == b"$" else v
    return [{k: plain(k, v) for k, v in r.items()} for r in rows]


def same_rows(a, b, free):
    """If `free` in any order: those of groups and with NOSORT."""
    if not free or len(a) != len(b):
        return same(a, b)
    rest = list(b)
    for x in a:
        i = rest.index(x) if x in rest else next((i for i, y in enumerate(rest) if same(x, y)), None)
        if i is None:
            return False
        del rest[i]
    return True


JUNK = ["", "x", "0", "-1", "1", "2", "3", "1.5", "99999999999999999999", "nan", "inf", "@", "$", "@v", "@nosuch", "$q", "$nosuch", "*", "SEARCH", "VSIM", "KNN", "RANGE", "FILTER", "YIELD_SCORE_AS", "COMBINE", "RRF", "LINEAR", "LOAD", "SORTBY",
        "GROUPBY", "REDUCE", "APPLY", "AS", "LIMIT", "PARAMS", "TIMEOUT", "DIALECT", "NOSORT", "WINDOW", "CONSTANT", "ALPHA", "BETA", "K", "EF_RUNTIME", "RADIUS", "EPSILON", "SCORER", "POLICY", "BATCH_SIZE", "WITHCURSOR", "RETURN", "FORMAT", "SHARD_K_RATIO"]


def spoiled(c):
    """The same with something missing, twice, or in the place of something else."""
    c = list(c)
    for _ in range(pick(1, 1, 1, 2)):
        i = R.randrange(2, len(c))
        x = P()
        if x < 0.35:
            del c[i]
        elif x < 0.7:
            c[i] = R.choice(JUNK)
        elif x < 0.85:
            c.insert(i, R.choice(JUNK))
        elif x < 0.95:
            c = c[:i]
        else:
            j = R.randrange(2, len(c))
            c[i], c[j] = c[j], c[i]
        if len(c) < 8:
            break
    return c


def answers(conn, c):
    return told(flat(conn.call(*c)))


def run(ours, theirs, seed, seconds, most, out):
    R.seed(seed)
    F.R.seed(seed)
    end, n, seen = time.time() + seconds, 0, set()
    if theirs.call("COMMAND", "INFO", "FT.HYBRID") in ([None], [[]]):
        print("left out: no FT.HYBRID next door")
        return 0
    theirs.call("CONFIG", "SET", "search-default-dialect", 2)
    compared = [0, 0, 0]
    while time.time() < end and len(seen) < most:
        json, log, name = P() < 0.3, [], "ix"
        made = ["FT.CREATE", name, "ON", "JSON" if json else "HASH", *pick([], [], ["SCORE_FIELD", "$.q" if json else "q"]), "SCHEMA", *F.schema(json), *vector_fields(json)]
        for c in (ours, theirs):
            c.call("FLUSHALL")
            c.call("HELLO", 2)
        x, y = ours.call(*made), theirs.call(*made)
        if isinstance(x, Err) or isinstance(y, Err):
            continue
        sortable = F.Steps(made, json).sortable
        log.append(made)

        def differs(kind, c, a, b):
            if kind not in seen and len(seen) < most:
                seen.add(kind)
                out(seed, n, c, a, b, [made] + F.about(theirs, json, log, [], [b"d:%d" % i for i in range(12)]))

        for _ in range(6):
            for c in sum([write(json) for _ in range(R.randint(1, 20))], []):
                log.append(c)
                ours.call(*c), theirs.call(*c)
            theirs.call("_FT.DEBUG", "GC_FORCEINVOKE", name)
            v3 = P() < 0.3
            for c in (ours, theirs):
                c.call("HELLO", 3 if v3 else 2)
            for _ in range(25):
                q = Question(name, steps(sortable))
                c = q.all()
                asks = q.halves()
                (wa, na), (wb, nb) = (([half(flat(r), far) for r, far in zip(conn.many(asks), (False, True))]) for conn in (ours, theirs))
                n += 1
                if P() < 0.25:
                    c = spoiled(c)
                    a, b = answers(ours, c), answers(theirs, c)
                    if c.count("COMBINE") > 1 or re.search("blob size|_IRRELEVANT", str(a)) or isinstance(a, Err) and "blob size" in str(b):
                        continue  # there the second one is read before the first is found, and the vector is looked at last, or not at all when there are none
                    if isinstance(a, Err) != isinstance(b, Err) or str(a) != str(b) and isinstance(a, Err):
                        if not alike(a, b) and not ("not loaded nor in" in str(b) or "No such property" in str(b)):  # here such a name often is known
                            differs(("error", re.sub(r"[`'0-9].*", "", str(a))[:40] if isinstance(a, Err) else "", re.sub(r"[`'0-9].*", "", str(b))[:40] if isinstance(b, Err) else ""), c, a, b)
                    continue
                if not (halves_agree(wa, wb) and halves_agree(na, nb)):
                    if (wa is None) != (wb is None) or (na is None) != (nb is None) or wa is not None and na is not None:
                        continue  # fuzz_search.py looks into that
                    a, b = answers(ours, c), answers(theirs, c)
                    if isinstance(a, Err) != isinstance(b, Err) and not alike(a, b) and "blob size" not in str(a):  # which nobody looks at there when the filter leaves nothing
                        differs(("half", type(a) is Err, type(b) is Err), c, a, b)
                    continue
                if re.search(r"@[gck]:\{[^}]*(\*|w')|~.*@[gck]:.*\|", q.words):
                    continue  # tags count nothing, but there one does that alone fits a pattern, or is all that there is of an optional list
                cut = min(20 if q.window is None else q.window, 1 << 60 if q.range else q.k or 10)
                twins = q.range and q.filter is None  # which come as they are in memory there
                if tight(wa) or tight(wb) or tight(na, cut, twins) or tight(nb, cut, twins):
                    continue  # which one comes first hangs on the last digit
                odd = q.filter is not None and "$weight" in q.filter or "ADHOC" in c and "EF_RUNTIME" in c  # which is not allowed
                other = odd or q.filter is not None and re.search(r'(?i)\b(the|is|of|a|and)\b|""|\(\)', q.filter)  # which leaves nothing here and everything there
                if "{" not in q.words and not other:
                    want, a = right(q, wa, na), answers(ours, q.plain())
                    compared[0] += 1
                    if isinstance(a, Err) or not is_right(a, want):
                        differs(("right",), q.plain(), a, want)
                a, b = answers(ours, c), answers(theirs, c)
                if type(a) is type(b) is tuple and another_way(q, nb) and (found := found_there(q, theirs)):
                    if not tight(found[0]) and not tight(found[1], cut):
                        want, a = right(q, *found), answers(ours, q.plain())
                        compared[2] += 1
                        if isinstance(a, Err) or not is_right(a, want):
                            differs(("another way", VECTORS[q.field][1], q.range), q.plain(), a, want)
                    continue
                compared[1] += 1
                if isinstance(a, tuple) and isinstance(b, tuple) and len(a) == len(b) == 3:
                    a, b = ((x[0], loose(x[1]), x[2]) for x in (a, b))
                if isinstance(a, tuple) and isinstance(b, tuple) and all(x[2] and "VALUE_NOT_FOUND" in x[2][0] for x in (a, b)):  # there it can be another document that fails first
                    a, b = ((0, x[1], []) for x in (a, b))  # how many a filter had left out by then
                free = "NOSORT" in c or "GROUPBY" in c and "SORTBY" not in c[c.index("GROUPBY"):]
                if alike(a, b) or type(a) is type(b) is tuple and len(a) == len(b) == 3 and a[::2] == b[::2] and same_rows(a[1], b[1], free):
                    continue
                if isinstance(a, Err) and "WEIGHT_NOT" in str(a) and re.search(r'""|-\((-|\(*@\w+!=)', q.filter):
                    continue  # the weight of nothing, or of what is turned round twice
                if isinstance(a, Err) and re.search("blob size|_IRRELEVANT", str(a)) and not nb:
                    continue  # it does not look when there are no vectors
                differs((type(a) is Err, type(b) is Err, "GROUPBY" in c, "SORTBY" in c, a[2] != b[2] if type(a) is type(b) is tuple else 0), c, a, b)
        if len(seen) >= most:
            break
    if n > 500 and (min(compared[:2]) * 10 < n or compared[2] * 50 < n):
        out(seed, n, ["compared"], compared, "too few of them", [])
    return n


def alike(a, b):
    """Errors that say the same in other words."""
    if "NUMERIC_VALUE_INVALID" in str(a) + str(b) and "VALUE_NOT_FOUND" in str(a) + str(b):
        return True  # one document has a text there and another one nothing: each server finds another one first
    if "INDEXEMPTY" in str(a) + str(b):
        return True  # `@g:{a} ""` is one there
    if "Bad lower range: inf" in str(b) or re.search("Bad (low|upp)er range: (nan)?$", str(a)):
        return True  # `[($n 5]` with inf for n; written out it is none there, too. An empty n is 0 there, and nan one like others
    if not isinstance(a, Err) or not isinstance(b, Err):
        return False
    a, b = str(a).replace("ft.hybrid", "FT.HYBRID"), str(b)
    if a == b or a.startswith("SEARCH_EXPR ") and b.startswith("SEARCH_EXPR "):
        return True
    if "SEARCH_PARAM_NOT_FOUND" in (a.split()[0], b.split()[0]):
        return True  # the end is gone, and something else is wrong, too
    known = ": Unknown argument"
    if a.endswith(known) and b.endswith((known, "but none provided")) or "WEIGHT_NOT" in a and "Invalid numeric range" in b:
        return True  # two things are wrong
    if "GeoFilter unit" in a:
        return True  # so are they here: there, that one is found last
    # What is no text it writes in its own way, or only as far as a zero.
    return re.search("[\0-\x1f\ufffd]|\xef\xbf\xbd", a) and a.split()[0] == b.split()[0] or any(x in a and x in b for x in ("for LOAD", "Shard k ratio"))
