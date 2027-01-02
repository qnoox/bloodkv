"""Suggestions for fuzz.py: random texts and questions to BloodKV and to a Redis with the RediSearch module.

In which order equal scores come is chance there: it depends on what else was added and taken away. Here it is that of the
letters. `best` works out what has to come by looking at every text, so that it is clear who is right."""
import math
import random
import struct
import time

from resp import Err

R = random.Random()
P = R.random
KEYS = ["a:s", "b:s", "c:s"]
WORDS = "hello help helm held hero her he h world word wort shop shoe shoes show a ab abc aab aba abaz é été Été ÉTÉ straße STRASSE Straße ΣΑΣ σας привет ПРИВЕТ приют 日本 日本語 日 ﬁn fin İx ix ᾳβ aa aaa aaaa".split()
LETTERS = "aab bcdeéÉß Σσςш日"


def pick(*xs):
    return R.choice(xs)


def text():
    x = P()
    if x < 0.5:
        return R.choice(WORDS)
    if x < 0.7:
        return R.choice(WORDS) + pick(" ", "", "-") + R.choice(WORDS)
    if x < 0.97:
        return "".join(R.choice(LETTERS) for _ in range(R.randint(1, 6)))
    return pick("", "x" * 255, "x" * 256, "é" * 255, "é" * 257, "a\0b", "日" * 170, "日" * 171, "y" * 600, "日" * 170 + "ab", "日" * 170 + "abc")


def score():
    return pick(1, 1, 1, 2, 3, 0.5, 5, 10, 100, 0, 1e-3, 12345.678, 0.1, 16777217, 1e30, R.random(), R.randint(1, 50), -1, -5, "1e39", "inf", "+3", ".5", "5.")


def typed():
    x = P()
    t = text()
    if x < 0.6:
        t = t[:R.randint(0, max(1, min(6, len(t))))]
    if P() < 0.2:
        t = pick(t.upper(), t.lower(), t.capitalize())
    if P() < 0.2 and t:  # a slip
        i = R.randrange(len(t))
        t = pick(t[:i] + t[i + 1:], t[:i] + R.choice(LETTERS) + t[i:], t[:i] + R.choice(LETTERS) + t[i + 1:])
    return t


def change():
    k = R.choice(KEYS)
    x = P()
    if x < 0.72:
        o = []
        if P() < 0.25:
            o.append([pick("INCR", "incr")])
        if P() < 0.25:
            o.append(["PAYLOAD", pick("p", "", "pay load", "é", "x" * 300, "INCR", "p\0q")])
        R.shuffle(o)
        if P() < 0.02:
            o.append([pick("FOO", "PAYLOAD", "a b c d")])
        return ["FT.SUGADD", k, text(), score() if P() < 0.98 else pick("x", "", "nan", "1 ", "1e400")] + sum(o, [])
    if x < 0.94:
        return ["FT.SUGDEL", k, text()]
    if x < 0.97:
        return ["FT.SUGLEN", k]
    if x < 0.985:
        return ["RENAME", k, R.choice(KEYS)]
    return pick(["DEL", k], ["SET", k, "x"], ["EXISTS", k], ["TYPE", k], ["GET", k], ["EXPIRE", k, 1000], ["OBJECT", "ENCODING", k])


def ask():
    o = []
    if P() < 0.35:
        o.append([pick("FUZZY", "fuzzy")])
    if P() < 0.5:
        o.append(["MAX", pick(1, 2, 3, 7, 10, 30, 1000, "1.5", "02", 4294967295) if P() < 0.97 else pick(0, -1, "x", "", 4294967296, "0.5")])
    if P() < 0.3:
        o.append(["WITHPAYLOADS"])
    if P() < 0.05:
        o.append(["TRIM"])
    if P() < 0.03:
        o.append(["OPTIMIZE"])
    if P() < 0.02:
        o.append([pick("FOO", "MAX")])
    if P() < 0.8:
        o.append(["WITHSCORES"])
    R.shuffle(o)
    return ["FT.SUGGET", R.choice(KEYS), typed()] + sum(o, [])


# ---- what has to come ----

def f32(x):
    if abs(x) > 3.4028235677973366e38:
        return math.copysign(math.inf, x)
    return struct.unpack("<f", struct.pack("<f", x))[0]


def fold(c):
    return c.casefold()[0]


def folded(t):
    return "".join(map(fold, t))


def slips(want, t):
    """How many slips are needed for some beginning of `t` to be `want`, or None for more than one. A text is lost where
    two in a row would be too far off, though a longer beginning could be near enough again: so it is there."""
    row, best, was = [min(i, 2) for i in range(len(want) + 1)], 2, False
    for c in t:
        new = [min(row[0] + 1, 2)]
        for j, w in enumerate(want):
            new.append(min(row[j] + (w != c), row[j + 1] + 1, new[j] + 1, 2))
        if min(new) > 1:
            return best if was else None
        old, was, row = was, new[-1] < 2, new
        best = min(best, new[-1])
    return best if was or old else None


def same(want, t):
    """Whether `t` is what was typed, from the first letter to the last. Only half of it is looked at: those are bytes, and
    a letter has two of them."""
    b = lambda s: b"".join(struct.pack("<H", ord(c)) for c in s)
    return len(t) == len(want) > 0 and b(t)[:len(t)] == b(want)[:len(t)]


def worth(x, whole, size, t, slip):
    s = 2147483648.0 if whole else x
    if slip:
        s = f32(s * math.exp(-2 * slip))
    return f32(s / math.sqrt(1 + abs(len(t) - size)))


def best(have, c, theirs=False, most=5):
    """`have`: text -> (score, payload). The whole answer, with scores. Next door a text that begins like what was typed, is
    as long and has a slip further on counts as typed from the first letter to the last."""
    want, o = folded(c[2].split("\0")[0]), [str(x).upper() for x in c[3:]]
    size, out = len(c[2].encode()), []
    for i, x in enumerate(o):
        if x == "MAX":
            most = int(float(c[3 + i + 1]))
    for t, (x, more) in have.items():
        f = folded(t)
        slip = slips(want, f) if "FUZZY" in o else 0 if f.startswith(want) else None
        if slip is not None and x == x:
            out.append((worth(x, same(want, t) and (theirs or f == want), size, t, slip), t, (more or None) if "WITHPAYLOADS" in o else None))
    out.sort(key=lambda r: (folded(r[1]) != want, folded(r[1]), r[1].encode()))
    out.sort(key=lambda r: -r[0])
    out = out[:most]
    if "TRIM" in o and out and out[0][0] > 0:
        out = [r for r in out if r[0] >= out[0][0] / 10]
    return out


def rows(c, r):
    """An answer as a list of (score, text, payload); what was not asked for is None."""
    o = [str(x).upper() for x in c[3:]]
    more, scores = "WITHPAYLOADS" in o, "WITHSCORES" in o
    n = 1 + more + scores
    if len(r) % n:
        return None
    return [(float(r[i + 1]) if scores else None, r[i].decode("utf8", "replace"), r[i + n - 1] if more else None) for i in range(0, len(r), n)]


def contents(conn, k):
    r = conn.call("FT.SUGGET", k, "", "MAX", 100000, "WITHPAYLOADS")
    return sorted((r[i], r[i + 1]) for i in range(0, len(r), 2)) if isinstance(r, list) else r


def alike(a, b):
    """The same answer, but for the order of equal scores, and which of them were left out at the end."""
    if len(a) != len(b) or [x[0] for x in a] != [x[0] for x in b]:
        return False
    last = b[-1][0] if b else None
    group = lambda v, s: sorted((t, m or b"") for x, t, m in v if x == s)
    return all(group(a, s) == group(b, s) for s in {x[0] for x in a} if s != last)


def told(c):
    return [x for x in c if str(x).upper() != "WITHSCORES"] + ["WITHSCORES"]


def run(ours, theirs, seed, seconds, most, out):
    R.seed(seed)
    end, n, seen = time.time() + seconds, 0, set()
    if theirs.call("COMMAND", "INFO", "FT.SUGADD") in ([None], [[]]):
        print("left out: no RediSearch next door")
        return 0
    while time.time() < end and len(seen) < most:
        log, have, v3 = [], {k: {} for k in KEYS}, P() < 0.3
        ghosts = set()  # there, a text that was deleted can have its payload back when it is added again without one
        for c in (ours, theirs):
            c.call("FLUSHALL")
            c.call("HELLO", 3 if v3 else 2)

        def differs(kind, c, a, b):
            if kind not in seen:
                seen.add(kind)
                out(seed, n, c, a, b, [x for x in log if c[1] in x[1:3]][-14:])

        for _ in range(R.choice([3, 10, 40])):
            for _ in range(R.choice([1, 5, 30, 300])):
                c = change()
                log.append(c)
                a, b = ours.call(*c), theirs.call(*c)
                n += 1
                if str(a).upper() != str(b).upper() or type(a) is not type(b):
                    differs(c[0], c, a, b)
                note(have, c, a)
                if c[0] == "FT.SUGDEL" and a == 1:
                    ghosts.add(c[2].split("\0")[0])
            for _ in range(25):
                c = ask()
                a, b = ours.call(*c), theirs.call(*c)
                n += 1
                if not isinstance(a, list) or not isinstance(b, list):
                    if str(a).upper() != str(b).upper() or type(a) is not type(b):  # next door the name of the command is in capitals when there are too many words
                        differs("error", c, a, b)
                    continue
                x, y = rows(c, a), rows(c, b)
                q = told(c)
                right = best(have[c[1]], c)
                full = rows(q, ours.call(*q))
                if x is None or full != right or [t for _, t, _ in x] != [t for _, t, _ in full]:
                    differs("right", c, a, right)
                    continue
                z = rows(q, theirs.call(*q))
                there = best(have[c[1]], q, True)
                z = z and [(s, t, None if t in ghosts and not have[c[1]].get(t, (0, 1))[1] else m) for s, t, m in z]
                if y is None or z is None or not alike(z, there):
                    # It passes by whole branches whose best score is not enough, and forgets that a text that was typed from
                    # the first letter to the last is worth more than that, and one below zero more when it is long.
                    known = {t: s for s, t, _ in best(have[c[1]], [x for x in c if str(x).upper() != "TRIM"] + ["MAX", 1 << 30], True)}
                    lost = z is not None and all(known.get(t) == s for s, t, _ in z) and (len(z) <= len(there) or "TRIM" in c)
                    if not (lost and len(known) > len(z) and (any(s < 0 for s, _ in have[c[1]].values()) or any(s > 1e8 for s in known.values()))):
                        differs("order", c, there, z)
        for k in KEYS:  # and from one to the other
            a, b = ours.call("DUMP", k), theirs.call("DUMP", k)
            if a is None and b is None or ours.call("TYPE", k) != "trietype0":
                continue
            for conn, d in ((ours, b), (theirs, a)):
                r = conn.call("RESTORE", "copy", 0, d, "REPLACE")
                x, y = contents(conn, "copy"), contents(ours, k)
                if [t for t, _ in x] != [t for t, _ in y] or any(p != q and t.decode() not in ghosts for (t, p), (_, q) in zip(x, y)):
                    differs("moved", ["DUMP", k], r if isinstance(r, Err) else [z for z in x if z not in y], [z for z in y if z not in x])
    return n


def note(have, c, r):
    """Keeps up with what is there."""
    k = c[1]
    if isinstance(r, Err):
        return
    if c[0] == "FT.SUGADD":
        t = c[2].split("\0")[0]
        if not t or len(t) > 255 or len(c[2].encode()) > 512:
            return
        o = [str(x).upper() for x in c[4:]]
        x = f32(float(c[3]))
        was, more = have[k].get(t, (None, None))
        i = 4
        while i < len(c):
            if str(c[i]).upper() == "PAYLOAD":
                more = c[i + 1].encode() or more
                i += 1
            elif was is not None:
                x = f32(was + x)
                was = None
            i += 1
        have[k][t] = (x, more)
    elif c[0] == "FT.SUGDEL":
        have[k].pop(c[2].split("\0")[0], None)
    elif c[0] == "RENAME" and c[2] != k:
        have[c[2]], have[k] = have[k], {}
    elif c[0] in ("DEL", "SET"):
        have[k] = {}
