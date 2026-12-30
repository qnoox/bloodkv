"""Searches for fuzz.py: random indexes, documents and queries, sent to BloodKV and to a Redis with the RediSearch module.

The module counts words of documents that are gone until it has cleaned up. So it is told to before scores are compared."""
import json as js
import random
import re
import struct
import time

from resp import Err

R = random.Random()
P = R.random

NOUNS = "hello world shop red shoe shoes running run runner lamp lamps the a of is café naïve zoo x1 42 3.5 foo-bar l'eau organisation organize easily happiness".split()
TAGS = ["red", "Red", "blue", "green sea", "a-b", "x", "", "ÄÖ", "one two", "r", "re"]
WHERE = ["13.361389,38.115556", "15.087269,37.502669", "13.4,38.2", "0,0", "-122.4,37.7", "13.361389,38.2", "junk", "200,10"]


def pick(*xs):
    return R.choice(xs)


def few(f, lo=1, hi=3):
    return [f() for _ in range(R.randint(lo, hi))]


def words(lo=1, hi=8):
    return pick(" ", " ", " ", ", ", " - ", "\n").join(few(lambda: R.choice(NOUNS), lo, hi)) + pick("", "", ".", "!")


def num():
    return pick(0, 1, 2, 3, 5, 5, 8, -1, -3, 2.5, 1e3, 0.1, 100000, -0.5, 7, R.randint(-20, 20))


def schema(json):
    """The same fields every time, with other options."""
    at = (lambda f, n: ["$." + f, "AS", n]) if json else (lambda f, n: [f] if f == n else [f, "AS", n])
    tag = lambda *o: ["TAG"] + ([] if json and not o else list(o))
    out = at("t", "t") + ["TEXT"] + pick([], [], ["WEIGHT", 3], ["SORTABLE"])
    out += at("u", "u") + ["TEXT"] + pick([], ["NOSTEM"], ["WEIGHT", 0.5, "NOSTEM"])
    out += at("s", "s") + ["TEXT"] + pick(["SORTABLE"], ["SORTABLE", "UNF"], ["NOSTEM", "SORTABLE", "NOINDEX"] if P() < 0.2 else ["SORTABLE"])
    out += at("n", "n") + ["NUMERIC"] + pick(["SORTABLE"], ["SORTABLE"], [])
    out += at("m", "m") + ["NUMERIC"]
    out += at("g", "g") + tag() + pick([], ["SORTABLE"], ["SORTABLE", "UNF"])
    out += at("c", "c") + (["TAG"] if json else tag("SEPARATOR", ";")) + ["CASESENSITIVE"] + pick([], ["INDEXEMPTY"], ["INDEXMISSING"], ["INDEXEMPTY", "INDEXMISSING", "SORTABLE"])
    out += at("z", "z") + ["NUMERIC"]
    out += at("p", "p") + ["GEO"]
    out += at("e", "e") + ["TEXT"] + pick(["INDEXEMPTY"], ["INDEXMISSING"], ["INDEXEMPTY", "INDEXMISSING"], [])
    out += at("k", "k") + ["TAG", "INDEXMISSING"]
    return out


def create(name, json):
    o = pick([], [], [], ["SCORE", 0.5], ["SCORE_FIELD", "q"], ["LANGUAGE_FIELD", "lang"], ["STOPWORDS", 0], ["STOPWORDS", 2, "red", "a"], ["PAYLOAD_FIELD", "x"], ["NOFREQS"], ["NOOFFSETS"], ["NOHL"])
    if json and o[:1] == ["SCORE_FIELD"]:
        o = ["SCORE_FIELD", "$.q"]
    if json and o[:1] in (["LANGUAGE_FIELD"], ["PAYLOAD_FIELD"]):
        o = []
    return ["FT.CREATE", name, "ON", "JSON" if json else "HASH", "PREFIX", *pick([1, "d:"], [2, "d:", "e:"], [1, ""]), *o, "SCHEMA", *schema(json)]


def value(f):
    if P() < 0.03:
        return R.choice(["", "junk", "5", "red,blue"])
    if f in "tuse":
        return words() if P() < 0.95 else ""
    if f in "nm":
        return str(num())
    if f == "g":
        return ",".join(few(lambda: R.choice(TAGS)))
    if f == "c":
        return pick(";", "; ", ";;").join(few(lambda: R.choice(TAGS)))
    if f == "p":
        return R.choice(WHERE)
    if f == "q":
        return pick("0.5", "1", "0.25", "2", "junk")
    if f == "lang":
        return "english"
    return R.choice(["a", "b", "x y"])


def typed(f):
    """The same for a JSON document."""
    if P() < 0.05:
        return R.choice([None, True, 5, "junk", ["red", "blue"]])
    if f in "nm":
        return num()
    if f == "q":
        return pick(0.5, 1, 0.25)
    if f == "g" and P() < 0.4:
        return few(lambda: R.choice(TAGS))
    return value(f)


KEYS = ["d:%d" % i for i in range(12)] + ["e:%d" % i for i in range(4)]
FIELDS = "t u s n m g c p e k q lang x".split()
INDEXED = "t u s n m g c z p e k".split()


def dumps(x):
    return js.dumps(x, ensure_ascii=P() < 0.5)


def write(json):
    """A change to a document. One that alters nothing makes it a new one in RediSearch and not here, and with a new name it
    is the old one there and not here: the order would be another. So `z` is new every time."""
    k = R.choice(KEYS)
    c = with_vector(json, change(json, k))
    write.n += 1
    if c[0] in ("RENAME", "COPY"):
        k = c[2]
    return [c, ["JSON.SET", k, "$.z", write.n] if json else ["HSET", k, "z", write.n]]


def change(json, k):
    x = P()
    if x < 0.08:
        return ["DEL", k]
    if x < 0.12:
        return [pick("RENAME", "COPY"), k, R.choice(KEYS)] 
    if x < 0.14:
        return pick(["SET", k, "str"], ["DEL", k], ["RPUSH", k, "x"], ["UNLINK", k])
    if json:
        if x < 0.75:
            return ["JSON.SET", k, "$", dumps({f: typed(f) for f in R.sample(FIELDS, R.randint(1, len(FIELDS)))})]
        f = R.choice(FIELDS)
        return pick(["JSON.SET", k, "$." + f, dumps(typed(f))], ["JSON.DEL", k, "$." + f], ["JSON.NUMINCRBY", k, "$.n", 1], ["JSON.MERGE", k, "$", dumps({f: typed(f)})], ["JSON.ARRAPPEND", k, "$.g", '"red"'])
    if x < 0.85:
        return ["HSET", k] + sum(([f, value(f)] for f in R.sample(FIELDS, R.randint(1, len(FIELDS)))), [])
    f = R.choice(FIELDS)
    return pick(["HDEL", k, f], ["HDEL", k, f], ["HINCRBY", k, "m", 1], ["HINCRBYFLOAT", k, "n", 0.5], ["HSETNX", k, f, value(f)])


write.n = 0


def term():
    w = R.choice(NOUNS)
    return pick(w, w, w, w.upper(), w.capitalize(), w[:2] + "*", w[:3] + "*", "%" + w + "%", "*" + w[-3:], "*" + w[1:3] + "*", "w'" + w[:1] + "*" + w[-1:] + "'", "$w", '"%s"' % w, "the")


def phrase():
    return '"%s"' % " ".join(few(lambda: R.choice(NOUNS), 1, 3))


def bound():
    x = pick(str(num()), str(num()), "-inf", "+inf", "inf", "$n")
    return pick("", "", "(") + x


def tag():
    return pick("red", "blue", "r*", "*e", "*re*", "green sea", '"green sea"', "green\\ sea", "a\\-b", '"a-b"', "x", "$w", "Red", "w'r*d'", "one two", "ÄÖ", "äö", "{", "")


def leaf():
    x = P()
    if x < 0.35:
        return pick(term, term, phrase)()
    f = R.choice
    if x < 0.55:
        inner = pick(term, phrase, lambda: "(%s)" % " ".join(few(term)), lambda: "(%s)" % "|".join(few(term)), lambda: "(%s)" % query(1))()
        return "@%s:%s" % (pick("t", "u", "s", "e", "t|u", "u|e|s", "n", "nosuch") if P() < 0.2 else f(["t", "u", "e", "t|u"]), inner)
    if x < 0.7:
        return "@%s:[%s %s]" % (f("nm"), bound(), bound())
    if x < 0.76:
        return "@%s%s%s" % (f("nm"), f(["==", "!=", ">", "<", ">=", "<="]), pick(num(), "$n"))
    if x < 0.9:
        return "@%s:{%s}" % (f("gck"), pick("|", " | ").join(few(tag)))
    if x < 0.94:
        return "@p:[%s %s %s %s]" % (f([13.4, 15, 0]), f([38, 37.5, 0]), f([1, 50, 200, 20000]), f(["km", "m", "mi", "ft", "xx"]) if P() < 0.2 else "km")
    if x < 0.97:
        return "ismissing(@%s)" % f("eckt")
    return pick("*", "()", '""')


def query(deep=0):
    x = P()
    if deep > 3 or x < 0.45:
        q = leaf()
    elif x < 0.65:
        q = " ".join(few(lambda: query(deep + 1), 2, 3))
    elif x < 0.8:
        q = pick("|", " | ").join(few(lambda: query(deep + 1), 2, 3))
    elif x < 0.9:
        q = pick("-", "~", "-", "~", "- ")[0:2].strip() + pick("(%s)", "%s") % query(deep + 1)
    else:
        q = "(%s)" % query(deep + 1)
    if P() < 0.06:
        q = "(%s)=>{%s}" % (q, "; ".join(few(lambda: pick("$weight: 2", "$weight: 0.5", "$slop: 1", "$slop: 0", "$inorder: true", "$inorder: false", "$foo: 1", "$weight: x"), 1, 2)))
    return q


SOUP = ["hello", "red", "the", "@t:", "@n:", "@g:", "@g:{", "}", "{", "(", ")", "[", "]", "|", "-", "~", "*", '"', "'", "%", "=>", "$weight", "$w", ":", ";", ",", ".", "1", "-1", "2.5", "+inf", "@", "@t", "@n", "==", ">", "w'he*'", "\\", " ", " ", " ", "é", "ismissing(", "as", "&", "km", "(1"]


def soup():
    return "".join(R.choice(SOUP) + pick("", " ") for _ in range(R.randint(1, 8)))


def search(name):
    x = P()
    q = soup() if x < 0.12 else "*" if x < 0.17 else query()
    if x > 0.95:
        return ["FT.EXPLAIN", name, q] + pick([], ["PARAMS", 4, "w", "red", "n", "2"])
    c = ["FT.SEARCH", name, q]
    o = []
    if P() < 0.8:
        o.append(["PARAMS", 4, "w", pick("red", "hello", "running", "green sea"), "n", num()])
    if P() < 0.4:
        o.append(["SORTBY", pick("n", "n", "s", "s", "t", "g", "c", "m", "e", "u")] + pick([], ["ASC"], ["DESC"]))
    if P() < 0.3:
        o.append(["LIMIT", pick(0, 0, 1, 3, 20), pick(0, 1, 2, 5, 100)])
    if P() < 0.3:
        o.append(["WITHSCORES"])
    if P() < 0.4:
        o.append(["NOCONTENT"])
    if P() < 0.25:
        o.append(["RETURN"] + (lambda v: [len(v)] + v)(sum(few(lambda: pick(["t"], ["n"], ["s"], ["g"], ["@n"], ["x"], ["$.t"], ["$.g"], ["$.n", "AS", "nn"], ["n", "AS", "other"], ["__key"], ["nosuch"]), 0, 4), [])))
    if P() < 0.07:
        o.append(["VERBATIM"])
    # RediSearch adds these to the words in quotes, and then misses documents that have those twice.
    quoted = q.strip("() ")[:1] == '"' or ':"' in q or ':("' in q
    if P() < 0.07 and not quoted:
        o.append(["INKEYS"] + (lambda v: [len(v)] + v)(few(lambda: R.choice(KEYS), 1, 5)))
    if P() < 0.07:
        o.append(["INFIELDS"] + (lambda v: [len(v)] + v)(few(lambda: pick("t", "u", "s", "e", "n"), 1, 3)))
    if P() < 0.07:
        o.append(["SLOP", pick(0, 1, 2, 10)] + pick([], ["INORDER"]))
    if P() < 0.05:
        o.append(["WITHSORTKEYS"])
    if P() < 0.05 and not quoted:
        o.append(["FILTER", pick("n", "m", "t"), bound().replace("$n", "3"), bound().replace("$n", "4")])
    if P() < 0.03 and not quoted:
        o.append(["GEOFILTER", "p", 13.4, 38, 50, "km"])
    if P() < 0.05:
        o.append(["SCORER", pick("BM25STD", "BM25STD.TANH", "BM25STD.NORM", "DOCSCORE")])
    if P() < 0.03:
        o.append(["LANGUAGE", pick("english", "ENGLISH", "klingon")])
    if P() < 0.02:
        o.append([pick("FOO", "LIMIT", "SORTBY", "RETURN", "INKEYS")])
    R.shuffle(o)
    return c + sum(o, []) + ["DIALECT", 2]


def sorted_fields(c, r):
    """All the fields of a hash come in the order it has them in, which is not the same once it is large."""
    if "RETURN" in c or not isinstance(r, list):
        return r
    by = str(c[c.index("SORTBY") + 1]).encode() if "SORTBY" in c[:-1] else b""
    return [sum(map(list, sorted(zip(x[::2], x[1::2]), key=lambda p: (p[0] != by or x[0] != by, p))), []) if isinstance(x, list) else x for x in r]


def scored(c):
    """The same search with every score, to see whether what is in another order is so only by the last digit."""
    out, i = c[:3], 3
    while i < len(c):
        n = {"PARAMS": 6, "LIMIT": 3, "RETURN": 0, "NOCONTENT": 1, "WITHSCORES": 1, "WITHSORTKEYS": 1}.get(c[i], 0)
        if c[i] == "RETURN":
            i += 2 + c[i + 1]
        elif c[i] in ("LIMIT", "NOCONTENT", "WITHSCORES", "WITHSORTKEYS"):
            i += n
        else:
            out.append(c[i])
            i += 1
    return out + ["NOCONTENT", "WITHSCORES", "LIMIT", 0, 1000]


def flat(r):
    return {k: flat(x) for k, x in r.items()} if isinstance(r, dict) else [flat(x) for x in r] if isinstance(r, (list, tuple)) else r


def near(a, b):
    """The same, apart from the last digits of numbers."""
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(near(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return (list(a) == list(b) or (isinstance(next(iter(a), 0), bytes) and a.keys() == b.keys())) and all(near(a[k], b[k]) for k in a)
    if a == b:
        return True
    if isinstance(a, bytes) and isinstance(b, bytes) and a[:1] == b[:1] == b"{":  # JSON, with members in another order
        return js.loads(a) == js.loads(b)
    if isinstance(a, bytes) and isinstance(b, bytes) and a[:1] in b"$#" and b[:1] == b"#":  # a sort key, with 17 digits there
        a, b = a[1:], b[1:]
    try:
        if str(b) in ("nan", "b'nan'"):  # the average length of documents without words
            return True
        return type(a) is type(b) and not isinstance(a, int) and abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(a)))
    except (TypeError, ValueError):
        return False


PATTERN = r"[^ (|{*-]\*|\*[^ )|}=*]|%|w'"


def a_set(conn, c):
    r = conn.call(*scored(c))
    return {d["id"] for d in r["results"]} if isinstance(r, dict) else set(r[1::2]) if isinstance(r, list) else None


def whole(conn, c):
    """Every document that is found, without asking for scores."""
    q = scored(c)
    q.remove("WITHSCORES")
    r = conn.call(*q)
    return {d["id"] for d in r["results"]} if isinstance(r, dict) else set(r[1:]) if isinstance(r, list) else None


def as_far(ours, theirs, c):
    """Whether both find the same with the same distances, but for the last digits, when nothing is left out."""
    i = c.index("LIMIT")
    a, b = ({d["id"]: d.get("extra_attributes") for d in r["results"]} if isinstance(r, dict) else dict(zip(r[1::2], r[2::2])) if isinstance(r, list) and isinstance((r[2:] or [0])[0], (list, dict)) else None
            for r in (roughly(sorted_fields(c, flat(x.call(*c[:i], "LIMIT", 0, 1000, *c[i + 3:])))) for x in (ours, theirs)))
    return bool(a) and same_text(a) == same_text(b)


def renew(*conns):
    """Writes to every document: the order in which an index takes in what was there is chance."""
    for k in KEYS:
        write.n += 1
        for c in conns:
            t = c.call("TYPE", k)
            if "hash" in str(t):
                c.call("HSET", k, "z", write.n)
            elif "ReJSON" in str(t):
                c.call("JSON.SET", k, "$.z", write.n)


def mended(ours, theirs, c, made):
    """Whether RediSearch finds what we find once its index is made anew: after many changes it misses words that begin with
    something."""
    if isinstance(a_set(ours, c), set) and theirs.call("FT.DROPINDEX", made[1]) and not isinstance(theirs.call(*made), Err):
        while (lambda x: x[x.index("indexing") + 1] if isinstance(x, list) else x["indexing"])(theirs.call("FT.INFO", made[1])) != 0:
            time.sleep(0.002)
        good = a_set(ours, c) == a_set(theirs, c)
        renew(ours, theirs)
        return good
    return False


def lists(conn, c):
    """Whether a search sorts by a field of JSON that is a list in some document."""
    f = c[c.index("SORTBY") + 1] if "SORTBY" in c else ""
    return f in FIELDS and any("array" in str(conn.call("JSON.TYPE", k, "$." + f)) for k in KEYS)


def alike(a, b, q):
    """Errors that say the same in other words: which of several wrong ranges is named, and a number as it is written."""
    a, b = str(a), str(b)
    if "Invalid numeric range" in a and "Invalid numeric range" in b or a == b.replace("\\", ""):
        return True
    a, b = a.partition(" near "), b.partition(" near ")
    offset = lambda x: re.fullmatch(r"SEARCH_SYNTAX Syntax error at offset (\d+)", x[0])
    if offset(a) and offset(b) and (a[2] == b[2] and 0 < int(offset(b)[1]) - int(offset(a)[1]) <= len(a[2]) + 2 or abs(int(offset(b)[1]) - int(offset(a)[1])) < 3):
        return True  # the place behind the word, now and then
    return a[0] == b[0] and (re.fullmatch(r"-?\d+\.\d{6}", b[2]) or "\ufffd" in a[2]) is not None


def fair(ours, theirs, c, a, b):
    """Whether two answers that are not the same differ only because equal scores were added up in another order.
    For `a*` a document gets the score of one of its words that fit; which one it is there, is chance."""
    if "WITHSCORES" in c and "SORTBY" in c and re.search(PATTERN, str(c[2])):
        c = [x for x in c if x != "WITHSCORES"]
        return near(sorted_fields(c, flat(ours.call(*c))), sorted_fields(c, flat(theirs.call(*c))))
    if "SORTBY" in c or not isinstance(a, (list, dict)) or not isinstance(b, (list, dict)):
        return False
    q = scored(c)
    x, y = ours.call(*q), theirs.call(*q)
    if isinstance(x, dict) and isinstance(y, dict):
        x, y = ([r["total_results"]] + sum(([d["id"], d["score"]] for d in r["results"]), []) for r in (x, y))
    if isinstance(x, list) and isinstance(y, list) and re.search(PATTERN, str(c[2])):
        return sorted(x[1::2]) == sorted(y[1::2]) and (a[0] == b[0] and len(a) == len(b) if isinstance(a, list) else a["total_results"] == b["total_results"])
    if not isinstance(x, list) or not isinstance(y, list) or x[0] != y[0] or not near(x[2::2], y[2::2]):
        return False
    p, q = dict(zip(x[1::2], x[2::2])), dict(zip(y[1::2], y[2::2]))
    return p.keys() == q.keys() and all(near(p[k], q[k]) for k in p) and x[1::2] != y[1::2]


def where(a, b):
    """Only that part of two long answers that is not the same."""
    while isinstance(a, (list, dict)) and type(a) is type(b) and len(a) == len(b) and (isinstance(a, list) or list(a) == list(b)):
        i = [i for i in (range(len(a)) if isinstance(a, list) else a) if not near(a[i], b[i])]
        i.sort(key=lambda i: isinstance(a[i], (list, dict)))
        if len(i) != 1 or not isinstance(a[i[0]], (list, dict)):
            return ({x: a[x] for x in i[:2]}, {x: b[x] for x in i[:2]})
        a, b = a[i[0]], b[i[0]]
    return a, b


def about(theirs, json, log, a, b):
    """What the documents contain that only one of the two found, or as commands to write them again."""
    ids = lambda r: {str(x["id"], "latin1") for x in r["results"]} if isinstance(r, dict) else {x.decode() for x in r[1:] if isinstance(x, bytes) and x[:2] in (b"d:", b"e:")} if isinstance(r, list) else set()
    out = []
    for k in sorted(ids(a) ^ ids(b) or ids(a))[:3]:
        r = theirs.call("JSON.GET", k) if json else theirs.call("HGETALL", k)
        if r and not isinstance(r, Err):
            out += [x for x in log if k in x[1:3]][-8:]
            out.append(["JSON.SET", k, "$", str(r, "utf8", "replace")] if json else ["HSET", k] + [str(x, "utf8", "replace") for x in (sum(map(list, r.items()), []) if isinstance(r, dict) else r)])
    return out


# ---- FT.AGGREGATE ----

ODD = [0]  # how often, in percent, something is asked that can only be wrong


def odd():
    return P() * 100 < ODD[0]


class Steps:
    """A random plan. `has` are the names that can be used at this point, with what they are."""

    def __init__(self, made, json):
        self.json, self.has, self.c, self.grouped, self.n, self.sorted, self.free = json, {}, [], False, 0, False, True
        spec = made[made.index("SCHEMA") + 1:]
        self.sortable = {f for f in INDEXED if "SORTABLE" in self.part(spec, f)}
        for f in self.sortable:
            self.has[f] = "num" if f in "nmz" else "text"

    def part(self, spec, f):
        """The options of a field."""
        rest = spec[spec.index("$." + f if self.json else f) + 1:]
        ends = [j for j, x in enumerate(rest) if x in ["$." * self.json + y for y in INDEXED]]
        return rest[:ends[0]] if ends else rest

    def new(self, kind):
        self.n += 1
        name = "v%d" % self.n if P() < 0.9 or not self.has else R.choice(list(self.has))
        self.has[name] = kind
        return name

    def one(self, *kinds):
        v = [k for k, x in self.has.items() if not kinds or x in kinds]
        return R.choice(v) if v and not odd() else pick("n", "nosuch", "m") if odd() or not self.has else R.choice(list(self.has))

    def number(self, deep=0):
        x = P()
        if x < 0.3 or deep > 3:
            return str(num())
        if x < 0.65:
            f = self.one("num")
            return pick("@%s", "@%s", "case(exists(@%s), @%s, %d)") .replace("%s", f).replace("%d", str(num()))
        if x < 0.85:
            return pick("%s + %s", "%s - %s", "%s * %s", "%s / %s", "(%s + %s) * 2", "%s % %s", "%s ^ %s").replace("%s", "\0", 1).replace("%s", self.number(deep + 1)).replace("\0", self.number(deep + 1))
        if x < 0.93:
            return "%s(%s)" % (pick("abs", "ceil", "floor", "sqrt", "log", "log2", "exp", "year", "month", "day", "hour", "minute", "dayofweek", "dayofyear", "dayofmonth", "monthofyear"), self.number(deep + 1))
        return pick("strlen(%s)", "contains(%s, 'e')", "startswith(%s, 'h')", "to_number(%s)", "contains(%s, '')") % self.text(deep + 1)

    def text(self, deep=0):
        x = P()
        if x < 0.25 or deep > 3:
            return pick("'red'", "'a b'", '"x"', "''", "'It\\'s'", "'5'", "'%d'" % R.randint(-3, 30))
        if x < 0.6:
            f = self.one("text")
            return pick("@%s", "@%s", "case(exists(@%s), @%s, 'none')").replace("%s", f)
        if x < 0.7:
            return "%s(%s)" % (pick("lower", "upper"), self.text(deep + 1))
        if x < 0.8:
            return "substr(%s, %d, %d)" % (self.text(deep + 1), R.randint(-6, 6), R.randint(-3, 6))
        if x < 0.9:
            return "format('%%s-%%s', %s, %s)" % (self.text(deep + 1), pick(self.text, self.number)(deep + 1))
        if x < 0.95:
            return "to_str(%s)" % self.number(deep + 1)
        return "timefmt(%s%s)" % (self.number(deep + 1), pick("", ", '%Y %j'", ", '%d.%m.%y %H:%M'"))

    def test(self, deep=0):
        x = P()
        if deep < 3 and x < 0.25:
            return "%s %s %s" % (self.test(deep + 1), pick("&&", "||"), self.test(deep + 1))
        if x < 0.35:
            return "!%s" % pick("(%s)" % self.test(deep + 1), "exists(@%s)" % self.one())
        if x < 0.5:
            return "exists(@%s)" % self.one()
        f = pick(self.number, self.number, self.text)
        return "%s %s %s" % (f(2), pick("==", "!=", "<", "<=", ">", ">="), f(2))

    def load(self):
        if self.grouped and not odd():
            return
        v, k = [], R.randint(1, 4)
        if P() < 0.1:
            self.c += ["LOAD", "*"]
            return
        for _ in range(k):
            f = R.choice(FIELDS + ["__key", "x", "nosuch"] + (["$.t", "$.n", "$.g", "$.c[0]"] if self.json else []))
            kind = "num" if f in ("n", "m", "z", "$.n") else "text"
            if P() < 0.2:
                v += [pick("", "@") + f, "AS", "w" + f.strip("$.[0]")]
                self.has.setdefault("w" + f.strip("$.[0]"), kind)
            else:
                v.append(pick("@", "@", "") + f)
                self.has.setdefault(f, kind) if "$" not in f else None
        self.c += ["LOAD", len(v) + (1 if odd() else 0), *v]

    def apply(self):
        k = pick("num", "num", "text", "list") if P() < 0.9 else "num"
        e = {"num": lambda: pick(self.number, self.number, self.test)(), "text": self.text, "list": lambda: pick("split('b, a,,b')", "split(%s, 'e l')" % self.text(2))}[k]()
        self.c += ["APPLY", e, "AS", self.new(k)]

    def filter(self):
        self.c += ["FILTER", self.test()]

    def group(self):
        v = [k for k in dict.fromkeys([self.one() for _ in range(R.randint(0, 2))] + ([R.choice(FIELDS)] if P() < 0.3 and not self.grouped else []))]
        kinds = {k: "text" if self.has.get(k) == "list" else self.has.get(k, "num" if k in "nmz" else "text") for k in v}
        self.c += ["GROUPBY", len(v)] + ["@" + k for k in v]
        out = {}
        for _ in range(pick(0, 1, 1, 2, 3)):
            f = "@" + (R.choice(FIELDS) if P() < 0.3 and not self.grouped else self.one("num", "text"))
            r = pick("COUNT", "SUM", "AVG", "MIN", "MAX", "STDDEV", "COUNT_DISTINCT", "TOLIST", "QUANTILE", "FIRST_VALUE", "RANDOM_SAMPLE", "COLLECT")
            args = [] if r == "COUNT" else [f]
            if r == "QUANTILE":
                args.append(pick(0.5, 0.25, 1, 0.9, 0.99))
            if r == "FIRST_VALUE":
                if self.grouped:
                    continue  # which one is first is chance there
                args += pick([], ["BY", "@" + self.one("num")] + pick([], ["ASC"], ["DESC"]))
            if r == "RANDOM_SAMPLE":
                args.append(1000)
            if r == "COLLECT":
                if "@" + self.one() == f or self.grouped:
                    continue
                args = ["FIELDS", 1, f] + pick([], ["DISTINCT"], ["LIMIT", 0, 1000])
            self.n += 1
            name = "r%d" % self.n
            self.c += ["REDUCE", r, len(args), *args] + ["AS", name]
            out[name] = "num" if r in ("COUNT", "SUM", "AVG", "MIN", "MAX", "STDDEV", "COUNT_DISTINCT", "QUANTILE") else "none"
        self.has = {**kinds, **out}
        self.keys, self.grouped, self.sorted, self.free = v, True, False, True

    def sort(self):
        if self.sorted and not odd():
            return
        v = [k for k in self.has if self.has[k] != "none"]
        v = R.sample(v, min(len(v), R.randint(1, 3))) if v else []
        if self.grouped:  # equal ones come as chance has it there, so none are to be equal
            v += [k for k in self.keys if k not in v]
        c = sum([["@" + k] + pick([], ["ASC"], ["DESC"]) for k in v], [])
        self.c += ["SORTBY", len(c), *c] + pick([], [], ["MAX", R.randint(1, 30)])
        if P() < 0.5:
            self.c += self.limit()
        self.sorted, self.free = True, False

    def limit(self):
        return ["LIMIT", pick(0, 0, 0, 1, 3), pick(1, 2, 5, 100)] if P() < 0.95 else ["LIMIT", 0, 0]

    def make(self):
        for _ in range(R.randint(0, 5)):
            x = P()
            if x < 0.2:
                self.load()
            elif x < 0.45:
                self.apply()
            elif x < 0.6:
                self.filter()
            elif x < 0.8:
                self.group()
            elif x < 0.93:
                self.sort()
            elif not (self.grouped and self.free):
                self.c += self.limit()
        return self.c


def aggregate(name, made, json):
    ODD[0] = pick(0, 0, 0, 5)
    q = "*" if P() < 0.7 else pick("hello|red|shoe", "@n:[-3 6]", "@g:{red}", "@m:[-inf (5]", "@s:(run|shop)", "nosuch")
    c = ["FT.AGGREGATE", name, q]
    if P() < 0.1:
        c += ["ADDSCORES"]
    if P() < 0.05:
        c += ["WITHSCORES"]
    if P() < 0.05:
        c += ["NOCONTENT"]
    c += Steps(made, json).make()
    return c + pick([], ["WITHCURSOR", "COUNT", R.randint(1, 30)] if P() < 0.5 else []) + ["TIMEOUT", 10000]


def in_any_order(x):
    return sorted((in_any_order(y) if isinstance(y, (list, dict)) else y for y in x), key=repr) if isinstance(x, list) else {k: in_any_order(y) for k, y in x.items()} if isinstance(x, dict) else x


def rows(c, r):
    """Total and rows. Those of groups come in any order, and what is in a list, too."""
    if not isinstance(r, (list, dict)) or not r:
        return r
    total, r = (r["total_results"], [[x.get("extra_attributes"), x.get("score")] for x in r["results"]]) if isinstance(r, dict) else (r[0], r[1:])
    r = [dict(zip(x[::2], x[1::2])) if isinstance(x, list) and not isinstance(x[:1], dict) and x and isinstance(x[0], bytes) else x for x in r]
    if "GROUPBY" in c:
        r = [in_any_order(x) if isinstance(x, dict) or not x else [in_any_order(x[0]), *x[1:]] if isinstance(x, list) else x for x in r]
        if "SORTBY" not in c[len(c) - c[::-1].index("GROUPBY"):]:
            r.sort(key=lambda x: repr(rounded(x)))
    # Without a step that has to see all rows, it says how many it has looked at so far.
    if "WITHCURSOR" in c and "FILTER" in c or "LIMIT" in c and not ({"GROUPBY", "SORTBY"} & set(map(str, c[:c.index("LIMIT")]))):
        total = 0
    return [total, *r]


def rounded(x):
    if isinstance(x, dict):
        return {k: rounded(v) for k, v in x.items()}
    if isinstance(x, list):
        return [rounded(v) for v in x]
    try:
        return "%.9g" % float(x)
    except (TypeError, ValueError):
        return x


def drain(conn, c, r):
    """All chunks of a cursor, one after another."""
    if "WITHCURSOR" not in c or not isinstance(r, list):
        return r, []
    out, sizes, n = [], [], 0
    while True:
        part, at = r
        got = rows([], part)
        n += got[0]
        sizes.append(len(got) - 1)
        out += got[1:]
        if not at:
            return [n, *out], sizes
        # The number of the first read stays for the others.
        r = conn.call("FT.CURSOR", "READ", c[1], at, *(["COUNT", len(c)] if len(c) % 3 == 0 and len(sizes) == 1 else []))
        if isinstance(r, Err):
            return r, sizes


def odd_order(conn, c):
    """Whether it sorts by a list or by something that is not a number in some group, or takes the least or the most
    of such: what comes first then is chance there."""
    many = {"@" + str(c[i + 2]) for i in range(1, len(c) - 2) if c[i + 1] == "AS" and ("COLLECT" in c[max(0, i - 8):i] or {"TOLIST", "RANDOM_SAMPLE"} & set(map(str, c[max(0, i - 3):i])))}
    for i in range(3, len(c) - 3):
        if c[i] == "APPLY" and c[i + 1] in many:
            many.add("@" + str(c[i + 3]))
        if c[i] in ("APPLY", "FILTER") and c[i + 1] not in many and many & set(re.findall(r"@\w+", str(c[i + 1]))):
            return True  # which of a list comes first counts there
    groups = [i for i in range(3, len(c)) if c[i] == "GROUPBY"]
    keys = {str(x)[1:] for i in groups for x in c[i + 2:i + 2 + int(c[i + 1])]}
    if groups and {"LIMIT", "SORTBY"} & set(map(str, c[groups[0]:])) and any(c[i] == "APPLY" and c[i + 2] == "AS" and c[i + 3] in keys for i in range(groups[0], len(c) - 3)):
        return True  # what the groups were told apart by is gone, and which come first is chance
    if len(groups) > 1 and many & set(map(str, c[groups[1]:])):
        return True
    for i in groups[1:]:
        if {"MIN", "MAX", "QUANTILE"} & set(map(str, c[i:])) and "nan" in repr(conn.call(*c[:i], "TIMEOUT", 10000)):
            return True
    made = {"@" + str(c[i + 2]) for i in range(1, len(c) - 2) if c[i + 1] == "AS" and ("REDUCE" in c[max(0, i - 4):i] or c[i - 1] == "APPLY")}
    # After `LOAD *` a second `LOAD` of the same names brings back the texts.
    stars = [i for i in range(3, len(c) - 1) if c[i] == "LOAD" and c[i + 1] == "*"]
    named = [[str(x).lstrip("@") for x in c[i + 2:i + 2 + int(c[i + 1])]] for i in range(3, len(c) - 1) if c[i] == "LOAD" and c[i + 1] != "*" and stars and i > stars[0]]
    if "SORTBY" in c and any(set(named[i]) <= set(sum(named[:i], [])) for i in range(1, len(named))):
        return True
    # After `LOAD *` a number is a text, and one next to the numbers of a formula is in no order there.
    mixed = {"@" + str(c[i + 3]) for i in range(3, len(c) - 3) if c[i] == "APPLY" and "case(" in str(c[i + 1]) and "'LOAD', '*'" in str(c[:i])}
    for i in range(3, len(c) - 3):
        if c[i] == "APPLY" and c[i + 1] in mixed: mixed.add("@" + str(c[i + 3]))  # under another name
    for i in range(3, len(c) - 1):
        if c[i] == "SORTBY" and mixed & set(map(str, c[i + 2:i + 2 + int(c[i + 1])])):
            return True
        if c[i] == "SORTBY" and many & set(map(str, c[i + 2:i + 2 + int(c[i + 1])])):
            return True
        if c[i] == "SORTBY" and made & set(map(str, c[i + 2:i + 2 + int(c[i + 1])])):
            return "nan" in repr(conn.call(*c[:i], "TIMEOUT", 10000))
    return False


def two_zeros(theirs, c):
    """Whether there are two groups for the same there: 0 and -0, which it writes alike."""
    for i in range(3, len(c) - 1):
        if c[i] == "GROUPBY" and " * " in str(c[:i]):
            r = flat(theirs.call(*c[:i + 2 + int(c[i + 1])], "TIMEOUT", 10000))
            keys = [] if isinstance(r, (Err, bytes)) else [repr(x) for x in rows(c, r)[1:]]
            if len(set(keys)) < len(keys):
                return True
    return False


def odd_groups(ours, c):
    """Whether it makes a group for every member of a list in which something is not a number. See `plain_nan`."""
    lists = {"@" + str(c[i + 5]): i for i in range(3, len(c) - 5) if c[i:i + 3] == ["REDUCE", "TOLIST", 1]}
    return any(c[i] == "GROUPBY" and any(x in lists and "nan" in repr(ours.call(*c[:lists[x] + 6], "TIMEOUT", 10000)) for x in map(str, c[i + 2:i + 2 + int(c[i + 1])])) for i in range(3, len(c) - 1))


def same_rows(c, a, b):
    if isinstance(a, Err) and isinstance(b, Err):
        return True  # which of several mistakes it finds first is chance
    if isinstance(b, Err) and "LIMIT" in c and str(b).startswith(("SEARCH_VALUE_NOT_FOUND", "SEARCH_NUMERIC_VALUE_INVALID", "SEARCH_PARSE_ARGS to_number", "SEARCH_PARSE_ARGS Invalid type")):
        return True  # it goes on to rows that nobody wants to see, and one of them has a mistake
    if isinstance(a, Err) and "LIMIT" in c and c[c.index("LIMIT") + 1:][:2] == [0, 0]:
        return True  # nothing is looked at after that there
    if isinstance(a, (Err, bytes)) or isinstance(b, (Err, bytes)):
        return False
    # What MIN and MAX of something that is not a number are depends on the order of groups there.
    odd = [bytes(str(c[i + 4]), "utf8") for i in range(1, len(c) - 4) if c[i - 1] == "REDUCE" and c[i] in ("MIN", "MAX") and any(c[j - 1] == "AS" and "@" + str(c[j]) == c[i + 2] and "REDUCE" in c[max(0, j - 6):j] for j in range(1, i))]
    # A `null` that an expression gave counts as one there.
    if "APPLY" in c:
        odd += [bytes(str(c[i + 4]), "utf8") for i in range(1, len(c) - 4) if c[i - 1] == "REDUCE" and c[i] == "COUNT_DISTINCT"]
    # What is made of them is as odd.
    for i in range(3, len(c) - 3):
        used = [] if c[i + 2] != "AS" else c[i + 1:i + 2] if c[i] == "APPLY" else c[max(0, i - 3):i + 2] if "REDUCE" in c[max(0, i - 3):i + 1] else []
        if any("@%s" % str(x, "utf8") in re.findall(r"@\w+", " ".join(map(str, used))) for x in odd):
            odd.append(bytes(str(c[i + 3]), "utf8"))
    # Then groups by one of these are others, too, and there can be more or fewer of them.
    if any("@" + str(x, "utf8") in map(str, c[i + 2:i + 2 + int(c[i + 1])]) for x in odd for i in range(len(c) - 1) if c[i] == "GROUPBY"):
        return True
    if odd:
        a, b = (without(odd, r) for r in (a, b))
    x, y = plain_nan(rows(c, a)), plain_nan(rows(c, b))
    # Where no document has words there is no average length, and it answers that `*` is worth no number.
    for i in range(min(len(x), len(y))):
        if isinstance(y[i], bytes) and y[i] == b"none" or isinstance(y[i], float) and y[i] != y[i]:
            x[i] = y[i]
        for u, v in ((x[i], y[i]), (x[i][0], y[i][0]) if isinstance(x[i], list) and isinstance(y[i], list) and x[i] and y[i] else (0, 0)):
            if isinstance(v, dict) and isinstance(u, dict) and v.get(b"__score") == b"none":
                v[b"__score"] = u.get(b"__score")
            if isinstance(v, list) and isinstance(u, list) and v[-1:] == [b"none"]:
                v[-1] = u[-1]
    return near(*odd_lists(x, y))


def without(names, r):
    """An answer without some columns, in the old protocol and in the new one."""
    if isinstance(r, dict):
        return {k: [{**x, "extra_attributes": without(names, [x["extra_attributes"]])[0]} if isinstance(x.get("extra_attributes"), dict) else x for x in v] if k == "results" else v for k, v in r.items()}
    if not isinstance(r, list):
        return r
    return [{k: v for k, v in x.items() if k not in names} if isinstance(x, dict) else [without(names, x[:1])[0], *x[1:]] if isinstance(x, list) and isinstance((x or [0])[0], dict) else [v for i, v in enumerate(x) if x[i - i % 2] not in names] if isinstance(x, list) else x for x in r]


def odd_lists(x, y):
    """The same two, but for lists in which one of them has something that is not a number: it can lack that there, or others."""
    if isinstance(x, dict) and isinstance(y, dict) and x.keys() == y.keys():
        both = {k: odd_lists(x[k], y[k]) for k in x}
        return {k: v[0] for k, v in both.items()}, {k: v[1] for k, v in both.items()}
    if (x == b"odd") != (y == b"odd") and isinstance(x if y == b"odd" else y, list):
        return b"odd", b"odd"
    if isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
        both = [odd_lists(u, v) for u, v in zip(x, y)]
        return [u for u, _ in both], [v for _, v in both]
    return x, y


def small(x):
    """Everything in small letters."""
    if isinstance(x, (list, dict)):
        return [small(v) for v in x] if isinstance(x, list) else {k: small(v) for k, v in x.items()}
    return str(x, "utf8", "replace").lower() if isinstance(x, bytes) else x


def plain_nan(x):
    if isinstance(x, dict):
        return {k: plain_nan(v) for k, v in x.items()}
    if isinstance(x, list):
        # A list that has it can lack a number there, as it is taken for equal to any.
        return b"odd" if any(v in (b"nan", b"-nan") for v in x if isinstance(v, bytes)) and all(isinstance(v, bytes) for v in x) else [plain_nan(v) for v in x]
    return b"none" if x in (b"nan", b"-nan") or x != x else re.sub(rb"-(?=nan\b)", b"", x) if isinstance(x, bytes) else x


def asked_again(theirs, name, c, r):
    """Their answer once what was deleted no longer counts in the scores: the collector may have been too busy before."""
    if isinstance(r, (Err, bytes)):
        return r
    theirs.call("_FT.DEBUG", "GC_FORCEINVOKE", name)
    return flat(theirs.call(*c))


def no_rows(r):
    return isinstance(r, list) and len(r) == 1 or isinstance(r, dict) and not r.get("results", 1)


def aggregates(ours, theirs, name, made, json, seen, out):
    """A few of them, and what is not the same."""
    asks = [aggregate(name, made, json) for _ in range(15)]
    for c, a, b in zip(asks, ours.many(asks), theirs.many(asks)):
        a, x = drain(ours, c, flat(a))
        b, y = drain(theirs, c, flat(b))
        if (x == y or isinstance(a, Err) or isinstance(b, Err)) and same_rows(c, a, b):
            continue
        if re.search(r"'LIMIT', 0, 0.*('LIMIT'|'SORTBY')", str(c)):
            continue  # after LIMIT 0 0 no other one counts there, and it looks at nothing
        b, y = drain(theirs, c, asked_again(theirs, name, c, b))
        if x == y and same_rows(c, a, b):
            continue
        if no_rows(a) and no_rows(b) and re.search(r"'LIMIT', 0, 0,", str(c)):
            continue  # how many there are is a guess there
        if re.search(r"(to_str|format|upper|lower)\(.*(log2?\(|% |/ |\^ |sqrt\()", str(c)):
            continue  # it writes `-nan` for what is not a number, or `nan`, as the processor has it
        if "-nan" in repr(b) and "APPLY" in c:
            continue  # the same, and how long it is as a text
        if re.search(r"(to_str|format|upper|lower)\(", str(c)) and re.search(r"log2?\(|% |/ |\^ |sqrt\(", str(c)) and "nan" in repr(a) + repr(b):
            continue  # the same, where a step before has made it
        if any(len(x) <= len(m) < len(x.encode()) + 1 and len(x) < len(x.encode()) for m, x in re.findall(r"(%{1,3})\s*([^%\s]+)\s*%", str(c[2]))):
            continue  # whether an empty text is near enough it tells by the bytes, not the letters
        if c[0] == "FT.SEARCH" and "SORTBY" not in c and "WITHSCORES" not in c and "b'nan'" in repr(theirs.call(*c[:3], "WITHSCORES", *c[3:])):
            continue  # the average length of documents without words again, which comes last here
        if str(c[2]).count("yield_distance_as") > 1 and sorted(re.findall(r"b'[^']*'|[-\d.e]+", repr(a))) == sorted(re.findall(r"b'[^']*'|[-\d.e]+", repr(b))):
            continue  # which of two distances is told first
        if re.search(r"(hour|day|dayofweek|dayofmonth|dayofyear|month|monthofyear|minute|year|timefmt)\(", str(c)) and any(float(x) > 4.1e9 for x in re.findall(r"\d{10,}", repr(a) + repr(b))):
            continue  # it takes 2100 for a leap year, and years with more than four digits are wrong
        broken = isinstance(a, (Err, bytes)) or isinstance(b, (Err, bytes))
        if odd_order(theirs, c) or odd_groups(ours, c) or two_zeros(theirs, c):
            continue
        if re.search(r"'LIMIT'.*'LOAD'.*@", str(c)):
            continue  # a step after those takes what the index keeps for sorting, but shows what is in the hash
        if "'LOAD', '*'" in str(c) and "SORTABLE" in made and not broken and small(rows(c, a)) == small(rows(c, b)):
            continue  # the same: what is kept for sorting is in small letters
        if "GROUPBY" in c and " % " in str(c):
            continue  # 0 and -0 are two groups there
        if isinstance(a, Err) and no_rows(b) and (str(a).endswith("not loaded nor in schema") or re.search(r"'LIMIT', 0, 0,", str(c))):
            continue  # it finds the mistake only when there are rows
        if "Error converting string" in (str(a), str(b)) or "Invalid geo string" in str(b):
            continue  # which rows it compares depends on how it sorts
        if isinstance(a, Err) and isinstance(b, Err) and "WITHCURSOR" in c and str(a).split(" ")[0] == str(b).split(" ")[0]:
            continue  # and how many come before depends on the order of groups
        if json and any(re.search(r"@%s\b" % f, str(c)) and lists(theirs, ["SORTBY", f]) for f in Steps(made, json).sortable):
            continue  # what it keeps of a list to sort by is no value of the document
        kind = (str(a)[:24] if isinstance(a, Err) else "", str(b)[:24] if isinstance(b, Err) else "", "GROUPBY" in c, "SORTBY" in c)
        if kind in seen:
            continue
        seen.add(kind)
        out(c, a if broken else rows(c, a), b if broken else rows(c, b), [] if broken else x, [] if broken else y)
    return len(asks)


VECTORS = {}  # name of the field: algorithm, metric, numbers, type and how it is packed


def vector_fields(json):
    VECTORS.clear()
    for f in ("v", "w"):
        VECTORS[f] = (pick("FLAT", "HNSW"), pick("L2", "L2", "IP", "COSINE"), pick(1, 2, 3), *pick(("FLOAT32", "f"), ("FLOAT32", "f"), ("FLOAT64", "d"), ("FLOAT16", "e"), ("INT8", "b"), ("UINT8", "B")))
    out = []
    for f, (algorithm, metric, dim, kind, _) in VECTORS.items():
        out += ["$." + f, "AS", f] if json else [f]
        more = pick([], [], ["M", 4], ["EF_RUNTIME", 100, "EF_CONSTRUCTION", 100]) if algorithm == "HNSW" else pick([], [], ["BLOCK_SIZE", 10])
        out += ["VECTOR", algorithm, 6 + len(more), *more, "TYPE", kind, "DIM", dim, "DISTANCE_METRIC", metric] + pick([], [], ["INDEXMISSING"])
    return out


def a_vector(f, json=False):
    _, metric, dim, _, code = VECTORS[f]
    dim += P() < 0.02
    v = [R.randint(0 if code == "B" else -3, 3) for _ in range(dim)]
    if metric == "COSINE" and not any(v):
        v[0] = 1
    return v if json else struct.pack("<%d%s" % (dim, code), *v)


def with_vector(json, c):
    if not VECTORS:
        return c
    if c[0] == "HSET" and P() < 0.7:
        c = c + sum(([f, a_vector(f)] for f in few(lambda: pick("v", "w"), 1, 2)), [])
    if c[0] == "JSON.SET" and c[2] == "$" and P() < 0.7:
        c = c[:3] + [dumps({**js.loads(c[3]), **{f: a_vector(f, True) for f in few(lambda: pick("v", "w"), 1, 2)}})]
    return c


GRAPHS = set()  # the vectors that have one now


def around(names):
    f = pick("v", "w")
    name = pick("", "d%d" % len(names))
    names += [name] if name else []
    # In a graph it stops looking early, unless told not to.
    more = ["$yield_distance_as: " + name] * bool(name) + ["$epsilon: 100"] * (f in GRAPHS)
    return "@%s:[VECTOR_RANGE %s $q%s]" % (f, pick("0.01", "1", "2", "4.5", "9", "0.3", "$r"), f) + ("=>{%s}" % "; ".join(more) if more else "")


def near_query(names):
    x = P()
    if x < 0.6:
        base = pick("*", "*", "(*)", "(%s)" % leaf(), "(%s %s)" % (leaf(), leaf()), "(%s|%s)" % (leaf(), leaf()), "(-%s)" % leaf(), "(%s)" % around(names), "red", "(@n:[0 5])")
        f = pick("v", "w")
        name = pick("", "", "d")
        after = P() < 0.3
        names += [name or "__%s_score" % f]
        return base + "=>[KNN %s @%s $q%s%s%s]" % (pick(0, 1, 2, 3, 5, 100, "$k"), f, f, pick("", "", "", " EF_RUNTIME 50", " HYBRID_POLICY ADHOC_BF"), " AS " + name if name and not after else "") + ("=>{$yield_distance_as: %s}" % name if name and after else "")
    y = [around(names)] + few(lambda: leaf() if P() < 0.6 else around(names), 0, 2)
    y = [pick("", "", "", "", "-", "~") + z for z in y]
    R.shuffle(y)
    return pick(" ", " ", " | ").join(y)


def near_ones(name):
    names = []
    q = near_query(names)
    o = [["PARAMS", 12, "qv", a_vector("v"), "qw", a_vector("w"), "k", pick(1, 3), "r", pick(1, 5), "n", 2, "w", "red"]]
    names = names or ["n"]
    if P() < 0.05:
        return ["FT.EXPLAIN", name, q] + o[0]
    if P() < 0.35:
        o += R.sample([["LOAD", 2, "@" + pick(*names), "@n"], ["SORTBY", 4, "@" + pick(*names), pick("ASC", "DESC"), "@__key", "ASC", "MAX", 100], ["APPLY", "exists(@%s)" % pick(*names), "AS", "e"], ["APPLY", "@%s * 2" % pick(*names), "AS", "f"],
            ["GROUPBY", 1, "@" + pick(*names), "REDUCE", "COUNT", 0, "AS", "c"], ["GROUPBY", 1, "@n", "REDUCE", pick("MIN", "MAX"), 1, "@" + pick(*names), "AS", "c"]], pick(0, 1, 2, 2))
        return ["FT.AGGREGATE", name, q, "LOAD", 1, "@__key"] + sum(o[1:], []) + o[0] + ["DIALECT", 2]
    if P() < 0.5:
        o.append(["SORTBY", pick(*names, *names, "n")] + pick([], ["ASC"], ["DESC"]))
    if P() < 0.4:
        o.append(["LIMIT", pick(0, 0, 1, 3), pick(0, 1, 2, 5, 100)])
    if P() < 0.3:
        o.append(["WITHSCORES"])
    if P() < 0.2:
        o.append(["NOCONTENT"])
    if P() < 0.4:
        r = few(lambda: pick(*names, *names, "n", "v", "t", "nosuch"), 0, 3)
        o.append(["RETURN", len(r), *r])
    if P() < 0.1:
        o.append(["INKEYS"] + (lambda v: [len(v)] + v)(few(lambda: R.choice(KEYS), 1, 8)))
    if P() < 0.1:
        o.append(["FILTER", "n", 0, 6])
    if P() < 0.1:
        o.append(["WITHSORTKEYS"])
    R.shuffle(o)
    return ["FT.SEARCH", name, q] + sum(o, []) + ["DIALECT", 2]


def roughly(x):
    """Distances are counted with 32 bits, and not in the same order."""
    if isinstance(x, dict):
        return {k: roughly(v) for k, v in x.items()}
    if isinstance(x, list):
        return [roughly(v) for v in x]
    try:
        return round(float(x[1:] if x[:1] in (b"#", b"$") else x), 4) + 0.0 if isinstance(x, (bytes, float)) and len(x) < 30 else x
    except (TypeError, ValueError):
        return x


def a_draw(c, asked, rounded):
    """Whether the last of the nearest is as far away as the first that is not among them; with `rounded` also at the ends of LIMIT."""
    m = re.search(r"\[KNN (\S+) @([vw]) \$q[vw]", asked[2])
    k = int(m[1]) if m[1] != "$k" else asked[asked.index("k") + 1]
    more = [asked[1], asked[2][:m.start()] + "[KNN 1000 @%s $q%s AS draw]" % (m[2], m[2])]
    for x, n in (("FILTER", 4), ("PARAMS", 14), ("INKEYS", 2 + asked[asked.index("INKEYS") + 1] if "INKEYS" in asked else 0)):
        if x in asked:
            more += asked[asked.index(x):][:n]
    r = c.call("FT.SEARCH", *more, "SORTBY", "draw", "RETURN", 1, "draw", "LIMIT", 0, 1000, "DIALECT", 2)
    r = flat(r)
    far = [float(x[1]) for x in r[2::2]] if isinstance(r, list) else [float(x["extra_attributes"][b"draw"]) for x in r["results"]] if isinstance(r, dict) else []
    ends = [k] + ([asked[asked.index("LIMIT") + 1], sum(asked[asked.index("LIMIT") + 1:][:2])] if rounded and "LIMIT" in asked else [])
    return any(0 < x < len(far) and close(far[x - 1], far[x]) for x in ends)


def lost_words(c, asked):
    """Whether it no longer knows a word that `la*` stands for, though it finds the word itself."""
    found = lambda q: set(re.findall(rb"\b[de]:\d+\b", repr(c.call("FT.SEARCH", asked[1], q, "VERBATIM", "NOCONTENT", "LIMIT", 0, 1000, "DIALECT", 2)).encode()))
    for p in re.findall(r"(?<![\w*'])([a-z]{2,})\*", asked[2]):
        words = {w for w in NOUNS if w.isalpha() and w.startswith(p)}
        if words and found("|".join(words)) - found(p + "*"):
            return True
    return False


def found_by(conn, asked):
    """The documents that a query finds, whatever is done with them then."""
    q = ["FT.SEARCH", asked[1], asked[2], *(asked[asked.index("PARAMS"):][:14] if "PARAMS" in asked else []), "DIALECT", 2]
    return a_set(conn, q) or set()


def cut_off(ours, theirs, asked, f, made):
    """Whether its graph no longer leads to every document, not even when a thousand are asked for, and does when it is made anew."""
    q = ["FT.SEARCH", asked[1], "*=>[KNN 1000 @%s $q%s]" % (f, f), *(asked[asked.index("PARAMS"):][:14] if "PARAMS" in asked else []), "DIALECT", 2]
    a, b = a_set(ours, q), a_set(theirs, q)
    return bool(a) and b is not None and b < a and mended(ours, theirs, q, made)


def forgets(c, asked):
    """Whether it finds other documents for a query near something than for the same query alone."""
    i = asked[2].index("=>[KNN")
    more = sum((asked[asked.index(x):][:n] for x, n in (("FILTER", 4), ("PARAMS", 14), ("INKEYS", 2 + asked[asked.index("INKEYS") + 1] if "INKEYS" in asked else 0)) if x in asked), [])
    k, f = re.search(r"\[KNN (\S+) (@[vw] \$q[vw])", asked[2]).groups()
    k = int(k) if k != "$k" else asked[asked.index("k") + 1]
    found = [set(re.findall(rb"\b[de]:\d+\b", repr(c.call("FT.SEARCH", asked[1], q, *more, "NOCONTENT", "LIMIT", 0, 1000, "DIALECT", 2)).encode())) for q in (asked[2][:i], "*=>[KNN 1000 %s]" % f, asked[2])]
    right = found[0] & found[1]
    return found[2] - right or len(found[2]) < min(k, len(right))


def dumps_sorted(x):
    try:
        return js.dumps(js.loads(x), sort_keys=True)
    except ValueError:
        return repr(x)


def same_text(x):
    return "{%s}" % sorted((repr(k), same_text(v)) for k, v in x.items()) if isinstance(x, dict) else dumps_sorted(x) if isinstance(x, bytes) and x[:1] == b"{" else "[%s]" % ", ".join(map(same_text, x)) if isinstance(x, list) else repr(x)


def close(a, b):
    """The same, apart from half a percent."""
    if isinstance(a, (list, dict)) and type(a) is type(b) and len(a) == len(b):
        return all(close(x, y) for x, y in zip(a, b)) if isinstance(a, list) else a.keys() == b.keys() and all(close(a[k], b[k]) for k in a)
    return a == b or isinstance(a, float) and isinstance(b, float) and abs(a - b) <= 0.005 * max(abs(a), 1)


def no_scores(c, r):
    """Which documents were found."""
    return sorted(str(x["id"]) for x in r["results"]) if isinstance(r, dict) else sorted(str(x) for x in r[1:] if isinstance(x, bytes) and re.fullmatch(rb"[de]:\d+", x))


def vectors(ours, theirs, name, made, json, seen, out):
    asks = [near_ones(name) for _ in range(20)]
    for c, a, b in zip(asks, ours.many(asks), theirs.many(asks)):
        a, b = flat(a), flat(b)
        if c[0] == "FT.AGGREGATE" and not isinstance(a, (Err, bytes)) and not isinstance(b, (Err, bytes)):
            a, b = rows(c, a), rows(c, b)
        else:
            a, b = sorted_fields(c, a), sorted_fields(c, b)
        if isinstance(a, Err) and isinstance(b, Err) and (alike(a, b, c[2]) or str(a).split(" ")[0] == str(b).split(" ")[0] or c[0] != "FT.EXPLAIN"):
            continue
        if isinstance(a, bytes) and isinstance(b, bytes) and str(a, "utf8").lower() == str(b, "utf8").replace("\\", "").lower():
            continue  # backslashes and capitals in tags: only sometimes there
        if '""' in c[2] and "`INDEXEMPTY`" in str(a) + str(b) or isinstance(a, Err) and not isinstance(b, (Err, bytes)) and (b["total_results"] if isinstance(b, dict) else b[0]) == 0:
            continue  # what is wrong with options and sizes is only said there when there is something to look at
        a, b = roughly(a), roughly(b)
        if a == b or near(a, b):
            continue
        if isinstance(a, Err) and not isinstance(b, Err) and re.search("is only valid for|blob size", str(a)):
            continue  # it looks at those only when there is a vector at all
        if c[0] == "FT.EXPLAIN" and "n/a" in str(b):
            continue  # a field with NOINDEX has lost its name there
        b = asked_again(theirs, name, c, b)
        b = roughly(b if isinstance(b, (Err, bytes)) else rows(c, b) if c[0] == "FT.AGGREGATE" else sorted_fields(c, b))
        if a == b or near(a, b):
            continue
        if "COSINE" in made and "FLOAT16" in made and (close(a, b) or re.search("KNN|VECTOR", c[2]) and (not isinstance(a, Err) and not isinstance(b, Err) or found_by(ours, c) != found_by(theirs, c))):
            continue  # it keeps vectors with the length 1 in 16 bits
        if "COSINE" in made and "GROUPBY" in c and not isinstance(a, Err) and not isinstance(b, Err):
            continue  # which of the distances are the same number
        if "COSINE" in made and (re.search(r"VECTOR_RANGE (\d|\$r) ", c[2]) or "VECTOR_RANGE" in c[2] and "LIMIT" in c and "SORTBY" in c):
            continue  # whether 0.99999994 is 1, and which of two distances that differ in the last digit is less
        if "COSINE" in made and "KNN" in c[2] and "LIMIT" in c and "SORTBY" in c and as_far(ours, theirs, c):
            continue  # the same, where only some of them are asked for
        if "KNN" in c[2] and "WITHSCORES" in c and not isinstance(a, (Err, bytes)) and not isinstance(b, (Err, bytes)) and no_scores(c, a) == no_scores(c, b):
            continue  # it leaves out what the filter counted when it takes it for useless
        if c[0] == "FT.SEARCH" and ("KNN" in c[2] and "SORTBY" not in c or re.search(PATTERN, c[2])) and not isinstance(a, Err) and not isinstance(b, Err) and a_set(ours, c) == a_set(theirs, c):
            continue  # the same without scores being asked for; and which of the words that fit a pattern it counts
        if c[0] == "FT.EXPLAIN" and isinstance(b, Err) and "blob size" in str(b) or "~@" in c[2] and "$yield" in c[2]:
            continue  # sometimes it looks at that, sometimes not; and distances of what need not be there are sometimes missing
        if '""' in c[2] and not isinstance(a, (Err, bytes)) and not isinstance(b, (Err, bytes)) and a_set(ours, c) == a_set(theirs, c):
            continue  # documents that had an empty text count on
        if any(VECTORS[f][1] == "IP" and f in GRAPHS and "@%s:[VECTOR_RANGE" % f in c[2] for f in VECTORS) and not isinstance(a, (Err, bytes)) and not isinstance(b, (Err, bytes)) and (set(no_scores(c, b)) < set(no_scores(c, a)) or found_by(theirs, c) < found_by(ours, c)):
            continue  # looking further than asked for is a factor there, which does not help with what is less than nothing
        if any(f in GRAPHS and found_by(theirs, [0, c[1], x, *c[3:]]) < found_by(ours, [0, c[1], x, *c[3:]]) for x, f in re.findall(r"(@([vw]):\[VECTOR_RANGE [^\]]*\](?:=>\{[^}]*\})?)", c[2])):
            continue  # a graph does not lead to everything, which is more where that is not wanted
        if lost_words(theirs, c) and not lost_words(ours, c):
            continue
        if re.search(PATTERN, c[2]) and mended(ours, theirs, c, made):
            continue
        if any(cut_off(ours, theirs, c, f, made) for f in sorted(GRAPHS) if re.search(r"(KNN \S+ @%s|@%s:\[VECTOR)" % (f, f), c[2])):
            continue
        if "KNN" in c[2] and forgets(theirs, c) and not forgets(ours, c):
            continue
        if "KNN" in c[2] and a_draw(theirs, c, "COSINE" in made):
            continue  # of those as far away as the last one, any may be there
        # As far away as each other, but for the last digit.
        if "COSINE" in made and any(isinstance(a, t) and isinstance(b, t) and sorted(map(same_text, a if t is list else a["results"])) == sorted(map(same_text, b if t is list else b["results"])) for t in (list, dict)):
            continue
        kind = ("vector", str(a)[:24] if isinstance(a, Err) else "", str(b)[:24] if isinstance(b, Err) else "", "KNN" in c[2], c[0], "SORTBY" in c)
        if kind in seen:
            continue
        seen.add(kind)
        out(c, a, b)
    return len(asks)


def run(ours, theirs, seed, seconds, most, out):
    R.seed(seed)
    end, n, seen, rounds = time.time() + seconds, 0, set(), 0
    if theirs.call("COMMAND", "INFO", "FT.SEARCH") in ([None], [[]]):
        print("left out: no RediSearch next door")
        return 0
    theirs.call("CONFIG", "SET", "search-default-dialect", 2)
    while time.time() < end and len(seen) < most:
        json, log, name = P() < 0.4, [], "ix"
        rounds += 1
        near_by = ["FT.CREATE", "iv", "ON", "JSON" if json else "HASH", "SCHEMA", *schema(json), *vector_fields(json)]
        GRAPHS.clear()
        GRAPHS.update(near_by[i - 1] for i in range(len(near_by)) if near_by[i] == "VECTOR" and near_by[i + 1] == "HNSW")
        for c in (ours, theirs):
            c.call("FLUSHALL")
            c.call("HELLO", 2)
        early = P() < 0.3  # an index of what is there already
        first = sum([write(json) for _ in range(20)], []) if early else []
        first += [near_by, create(name, json)]
        for c in first:
            log.append(c)
            a, b = ours.call(*c), theirs.call(*c)
            if flat(a) != flat(b) and ("write", str(c[0])) not in seen and not isinstance(a, Err) and c[0] != "COPY":
                seen.add(("write", str(c[0])))
                out(seed, n, c, a, b, log[-6:])
        if isinstance(a, Err):
            continue
        while early and any((lambda x: x[x.index("indexing") + 1])(c.call("FT.INFO", i)) != 0 for i in (name, "iv") for c in (ours, theirs)):
            time.sleep(0.002)
        for turn in range(8):
            if early and turn == 1:
                renew(ours, theirs)
            for c in sum([write(json) for _ in range(R.randint(1, 12))], []):
                log.append(c)
                a, b = ours.call(*c), theirs.call(*c)
                if flat(a) != flat(b) and not isinstance(a, Err) and ("write", str(c[0])) not in seen:
                    seen.add(("write", str(c[0])))
                    out(seed, n, c, a, b, log[-6:])
            for i in (name, "iv"):
                theirs.call("_FT.DEBUG", "GC_FORCEINVOKE", i)
            v3 = P() < 0.2
            asks = [search(name) for _ in range(30)]
            if not v3:
                asks.append(["FT.TAGVALS", name, pick("g", "c", "k", "t")])
            for c in (ours, theirs):
                c.call("HELLO", 3 if v3 else 2)
            ra, rb = ours.many(asks), theirs.many(asks)
            for c, a, b in zip(asks, ra, rb):
                n += 1
                if c[0] == "FT.TAGVALS" and isinstance(a, list) and isinstance(b, list):
                    a, b = sorted(a), sorted(b)
                a, b = sorted_fields(c, flat(a)), sorted_fields(c, flat(b))
                if '""' in str(c[2]) and "`INDEXEMPTY`" in str(a) + str(b):
                    continue  # a tag anywhere in front of it decides whether it may be asked for there
                if ("$slop" in str(c[2]) or "$inorder" in str(c[2]) or "SLOP" in c) and ({"FILTER", "GEOFILTER", "INKEYS"} & set(map(str, c)) or re.search("@[gckpnm][:=!<>]", str(c[2]))):
                    continue  # it takes some of what is not text for a word that is nowhere
                if a != b and not near(roughly(a), roughly(b)) and c[0] == "FT.SEARCH":
                    b = sorted_fields(c, asked_again(theirs, name, c, b))
                if (re.search(PATTERN, str(c[2])) or "-" in str(c[2])) and ("$slop" in str(c[2]) or "$inorder" in str(c[2]) or "SLOP" in c or "INORDER" in c) and not isinstance(a, (Err, bytes)) and not isinstance(b, (Err, bytes)):
                    continue  # it looks at the places of one of the words that fit, whichever comes first; so it does with a word and its stem behind a minus
                if '"' in str(c[2]) and "GEOFILTER" in c:
                    continue  # the same: the place becomes a part of the phrase
                if c[0] == "FT.EXPLAIN" and isinstance(a, bytes) and isinstance(b, bytes) and str(a, "utf8").lower() == str(b, "utf8").replace("\\", "").lower():
                    continue  # backslashes and capitals in tags: only sometimes there
                if "$weight" in str(c) and re.search(r"[-*%|]", str(c[2])) and not isinstance(a, (Err, bytes)) and not isinstance(b, (Err, bytes)) and a_set(ours, c) == a_set(theirs, c) is not None:
                    continue  # the weight of a group in which only one of the words exists is lost there
                if "NOOFFSETS" in first[-1] and ("SLOP" in c or "INORDER" in c or "$slop" in str(c[2]) or "$inorder" in str(c[2])):
                    continue  # how near words are is not known then: there two that were stemmed are never near
                if c[0] == "FT.EXPLAIN" and "n/a" in str(b):
                    continue  # a field with NOINDEX has lost its name there
                if isinstance(a, Err) and isinstance(b, Err) and alike(a, b, c[2]):
                    continue
                if (str(c[2]).count("~") > 1 or '""' in str(c[2]) or "~" in str(c[2]) and ("$weight" in str(c) or "ismissing" in str(c))) and not isinstance(a, (Err, bytes)) and not isinstance(b, (Err, bytes)) and a_set(ours, c) == a_set(theirs, c) is not None:
                    continue  # `~~a` is worth something where there is no `a`, and more of the kind; documents that had an empty text count on
                if json and lists(theirs, c) and whole(ours, c) == whole(theirs, c):
                    continue  # lists and texts in the field that is sorted by are in no order there
                if str(b) == "Error converting string":
                    continue  # it cannot sort by a field that is a number in one document and a text in the other
                if early and turn == 0 and not isinstance(a, (Err, bytes)) and not isinstance(b, (Err, bytes)) and a_set(ours, c) == a_set(theirs, c) is not None:
                    continue
                if near(a, b) or fair(ours, theirs, c, a, b):
                    continue
                if re.search(PATTERN, str(c[2])) and mended(ours, theirs, c, first[-1]):
                    continue
                kind = (str(a)[:24] if isinstance(a, Err) else "", str(b)[:24] if isinstance(b, Err) else "", "SORTBY" in c, "RETURN" in c)
                if kind in seen:
                    continue
                seen.add(kind)
                out(seed, n, c, *where(a, b), [x for x in log if x[0] == "FT.CREATE"] + about(theirs, json, log, a, b))
                if len(seen) >= most:
                    return n
            if early and turn == 0:
                continue
            n += aggregates(ours, theirs, name, first[-1], json, seen, lambda c, a, b, x, y: out(seed, n, c, *(where(a, b) if x == y else (x, y)), [first[-1]] + about(theirs, json, log, [], [b"d:%d" % i for i in range(3)])))
            if len(seen) >= most:
                return n
            n += vectors(ours, theirs, "iv", near_by, json, seen, lambda c, a, b: out(seed, n, c, *((a, b) if len(repr(a)) < 400 else where(a, b)), [near_by] + about(theirs, json, log, a, b)))
            if len(seen) >= most:
                return n
            for c in (ours, theirs):
                c.call("HELLO", 2)
    return n
