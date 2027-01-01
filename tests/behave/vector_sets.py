"""Vector sets. Commands and replies follow Redis 8; searches are compared with looking at everything."""
import json, math, random, struct
from rig import *

rnd = random.Random(7)


def vec(n):
    return [rnd.gauss(0, 1) for _ in range(n)]


def fp32(v):
    return struct.pack("<%df" % len(v), *v)


def cos(a, b):
    return sum(x * y for x, y in zip(a, b)) / math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))


def pairs(l):
    return {l[i]: float(l[i + 1]) for i in range(0, len(l), 2)}


def test_basics(r):
    eq(r.call("VADD", "v", "VALUES", 2, 1, 0, "east"), 1)
    eq(r.call("VADD", "v", "VALUES", 2, 0, 1, "north", "SETATTR", '{"y":1}'), 1)
    eq(r.call("VADD", "v", "FP32", fp32([-1, 0]), "west"), 1)
    eq(r.call("VADD", "v", "VALUES", 2, 1, 1, "northeast"), 1)
    eq(r.call("VADD", "v", "VALUES", 2, 2, 0, "east"), 0)
    eq(r.call("VCARD", "v"), 4)
    eq(r.call("VDIM", "v"), 2)
    eq(r.call("TYPE", "v"), "vectorset")
    eq(r.call("VSIM", "v", "VALUES", 2, 1, 0.1), [b"east", b"northeast", b"north", b"west"])
    eq(r.call("VSIM", "v", "ELE", "north", "COUNT", 2), [b"north", b"northeast"])
    got = pairs(r.call("VSIM", "v", "ELE", "east", "WITHSCORES"))
    for k, w in {b"east": 1, b"northeast": (1 + math.sqrt(0.5)) / 2, b"north": 0.5, b"west": 0}.items():
        assert abs(got[k] - w) < 0.01, got
    eq(r.call("VSIM", "v", "ELE", "east", "EPSILON", "0.2"), [b"east", b"northeast"])
    eq([round(float(x), 2) for x in r.call("VEMB", "v", "east")], [2.0, 0.0])
    eq(r.call("VEMB", "v", "none"), None)
    eq(r.call("VISMEMBER", "v", "east"), 1)
    eq(r.call("VISMEMBER", "v", "none"), 0)
    eq(r.call("VGETATTR", "v", "north"), b'{"y":1}')
    eq(r.call("VGETATTR", "v", "east"), None)
    eq(r.call("VSETATTR", "v", "east", '{"y":2}'), 1)
    eq(r.call("VSETATTR", "v", "none", '{"y":2}'), 0)
    eq(r.call("VSIM", "v", "ELE", "north", "WITHATTRIBS", "COUNT", 2), [b"north", b'{"y":1}', b"northeast", None])
    eq(r.call("VRANGE", "v", "-", "+"), [b"east", b"north", b"northeast", b"west"])
    eq(r.call("VRANGE", "v", "(east", "[northeast", 1), [b"north"])
    eq(len(r.call("VRANDMEMBER", "v", 3)), 3)
    eq(len(set(r.call("VRANDMEMBER", "v", 3))), 3)
    eq(len(r.call("VRANDMEMBER", "v", -9)), 9)
    info = r.call("VINFO", "v")
    info = dict(zip(info[::2], info[1::2]))
    eq((info["quant-type"], info["vector-dim"], info["size"], info["attributes-count"]), ("int8", 2, 4, 2))
    eq(r.call("VREM", "v", "west"), 1)
    eq(r.call("VREM", "v", "west"), 0)
    for m in ["east", "north", "northeast"]:
        eq(r.call("VREM", "v", m), 1)
    eq(r.call("EXISTS", "v"), 0)


def test_refusals(r):
    r.call("VADD", "v", "VALUES", 3, 1, 2, 3, "a")
    fails(r.call("VADD", "v", "VALUES", 2, 1, 2, "b"), "ERR Vector dimension mismatch - got 2 but set has 3")
    fails(r.call("VSIM", "v", "VALUES", 2, 1, 2), "ERR Vector dimension mismatch")
    fails(r.call("VADD", "v", "VALUES", 3, 1, 2, "b"), "ERR")
    fails(r.call("VADD", "v", "VALUES", 3, 1, 2, "nan", "b"), "ERR invalid vector")
    fails(r.call("VADD", "v", "VALUES", 99999999999, 1, 2, "nan", "b"), "ERR invalid vector")
    fails(r.call("VADD", "v", "FP32", "abc", "b"), "ERR invalid vector")
    fails(r.call("VADD", "v", "VALUES", 3, 1, 2, 3, "b", "BIN"), "ERR asked quantization mismatch")
    fails(r.call("VADD", "v", "VALUES", 3, 1, 2, 3, "b", "WHAT"), "ERR")
    fails(r.call("VSIM", "v", "ELE", "none"), "ERR element not found")
    fails(r.call("VDIM", "none"), "ERR key does not exist")
    eq(r.call("VSIM", "none", "ELE", "none"), [])
    r.call("SET", "s", 1)
    fails(r.call("VCARD", "s"), "WRONGTYPE")
    eq(r.call("VADD", "z", "VALUES", 3, 0, 0, 0, "zero"), 1)
    eq(r.call("VSIM", "z", "VALUES", 3, 0, 0, 0), [b"zero"])


def test_filters(r):
    films = {"Alien": (1979, "horror", 8.5, ["space"]), "Heat": (1995, "crime", 8.3, []), "Up": (2009, "family", 8.3, ["sky", "dog"]), "Cube": (1997, "horror", 7.2, ["maths"])}
    for i, (n, (y, g, s, t)) in enumerate(films.items()):
        r.call("VADD", "f", "VALUES", 2, 1, i, n, "SETATTR", json.dumps({"year": y, "genre": g, "score": s, "tags": t, "old": y < 1990}))
    r.call("VADD", "f", "VALUES", 2, 1, 0, "bare")
    r.call("VADD", "f", "VALUES", 2, 1, 0, "broken", "SETATTR", "{oops")
    def names(x):
        g = r.call("VSIM", "f", "VALUES", 2, 1, 0, "FILTER", x)
        return g if isinstance(g, Err) else sorted(m.decode() for m in g)
    eq(names(".year > 1990"), ["Cube", "Heat", "Up"])
    eq(names(".year > 1990 and .genre == 'horror'"), ["Cube"])
    eq(names('.genre in ["crime", "family"]'), ["Heat", "Up"])
    eq(names('"dog" in .tags'), ["Up"])
    eq(names('"orr" in .genre'), ["Alien", "Cube"])
    eq(names(".old"), ["Alien"])
    eq(names("not .old && .score >= 8"), ["Heat", "Up"])
    eq(names("(.year - 1900) / 10 < 8 || .score * 2 == 14.4"), ["Alien", "Cube"])
    eq(names(".year % 2 == 1 and .year ** 2 > 0"), ["Alien", "Cube", "Heat", "Up"])
    eq(names(".nothing == 1 or .year == 1979"), [])  # as in Redis: who lacks what is asked for does not match
    eq(names("0 == 1 or .year == 1979"), ["Alien"])
    eq(names(".genre != 'horror'"), ["Heat", "Up"])
    eq(names("2 ** 3 ** 2 == 512 and -.year < 0 and .year == 1995"), ["Heat"])
    for bad in ["", ".year >", "(.year", ".year 5", "[1,2", ".", "foo", "'x", "(" * 9999]:
        fails(names(bad), "ERR syntax error in FILTER")


def recall(r, key, dim, k=10, tries=40, ef=()):
    hit = 0
    for _ in range(tries):
        q = fp32(vec(dim))
        near = r.call("VSIM", key, "FP32", q, "COUNT", k, *ef)
        true = r.call("VSIM", key, "FP32", q, "COUNT", k, "TRUTH")
        hit += len(set(near) & set(true))
    return hit / (k * tries)


def fill(r, key, dim, names, *opt):
    vs = {n: vec(dim) for n in names}
    for r_ in r.many([("VADD", key, "FP32", fp32(v), n, *opt) for n, v in vs.items()]):
        assert r_ in (0, 1), r_
    return vs


def test_truth_is_true(r):
    for form, slack in [("NOQUANT", 1e-5), ("Q8", 0.01), ("BIN", 0.45)]:
        r.call("DEL", "t")
        vs = fill(r, "t", 24, ["m%d" % i for i in range(300)], form)
        for _ in range(10):
            q = vec(24)
            got = pairs(r.call("VSIM", "t", "FP32", fp32(q), "COUNT", 300, "WITHSCORES", "TRUTH"))
            eq(len(got), 300)
            for n, s in got.items():
                want = (1 + cos(q, vs[n.decode()])) / 2
                assert abs(s - want) < slack, (form, n, s, want)


def test_search_finds_what_is_near(r):
    for form in ["NOQUANT", "Q8"]:
        r.call("DEL", "g")
        fill(r, "g", 16, ["m%d" % i for i in range(4000)], form)
        x = recall(r, "g", 16)
        assert x > 0.95, (form, x)


def test_still_finds_after_churn(r):
    dim, alive = 16, ["m%d" % i for i in range(3000)]
    fill(r, "g", dim, alive)
    fresh = 3000
    for _ in range(6):
        rnd.shuffle(alive)
        gone, alive = alive[:1000], alive[1000:]
        eq(sum(r.many([("VREM", "g", n) for n in gone])), 1000)
        new = ["m%d" % i for i in range(fresh, fresh + 1000)]
        fresh += 1000
        fill(r, "g", dim, new)
        alive += new
    eq(r.call("VCARD", "g"), 3000)
    x = recall(r, "g", dim)
    assert x > 0.93, x
    # Links have to go both ways, or members would vanish from searches.
    for n in alive[:50]:
        for layer in r.call("VLINKS", "g", n):
            for m in layer:
                assert any(n.encode() in l for l in r.call("VLINKS", "g", m)), (n, m)
    # A copy made through DUMP is the same graph.
    eq(r.call("RESTORE", "h", 0, r.call("DUMP", "g")), "OK")
    eq(r.call("VSIM", "h", "ELE", alive[0]), r.call("VSIM", "g", "ELE", alive[0]))
    eq(sum(r.many([("VREM", "g", n) for n in alive])), 3000)
    eq(r.call("EXISTS", "g"), 0)
    eq(r.call("VCARD", "h"), 3000)


def test_the_same_vector_many_times(r):
    for kind in ["NOQUANT", "Q8", "BIN"]:
        r.call("DEL", "s")
        names = ["m%d" % i for i in range(4000)]
        one = fp32(vec(8))
        r.many([("VADD", "s", "FP32", one, n, kind) for n in names])
        for n in names[:100] + names[-100:]:
            layers = r.call("VLINKS", "s", n)
            # No more than any other may have.
            assert any(layers) and max(map(len, layers)) <= 32, (kind, n, [len(l) for l in layers])
        eq(len(r.call("VSIM", "s", "FP32", one, "COUNT", 50)), 50)
        eq(r.call("RESTORE", "t", 0, r.call("DUMP", "s"), "REPLACE"), "OK")
        eq(sum(r.many([("VREM", "s", n) for n in names[:3900]])), 3900)
        eq(len(r.call("VSIM", "s", "FP32", one, "COUNT", 200)), 100)


def test_filter_on_a_big_set(r):
    vs = {"m%d" % i: vec(8) for i in range(5000)}
    r.many([("VADD", "b", "FP32", fp32(v), n, "SETATTR", '{"n":%d}' % i) for i, (n, v) in enumerate(vs.items())])
    got = r.call("VSIM", "b", "FP32", fp32(vec(8)), "FILTER", ".n % 10 == 3", "COUNT", 20)
    eq(len(got), 20)
    for m in got:
        eq(int(m[1:]) % 10, 3)


def test_projection(r):
    vs = {"m%d" % i: vec(256) for i in range(100)}
    for n, v in vs.items():
        r.call("VADD", "p", "REDUCE", 64, "FP32", fp32(v), n)
    eq(r.call("VDIM", "p"), 64)
    for n in list(vs)[:20]:
        eq(r.call("VSIM", "p", "FP32", fp32(vs[n]), "COUNT", 1), [n.encode()])


def crc64(d):
    c = 0
    for b in d:
        c = CRC[(c ^ b) & 255] ^ (c >> 8)
    return c


CRC = []
for i in range(256):
    for _ in range(8):
        i = (i >> 1) ^ (0x95ac9329ac4bc9b5 if i & 1 else 0)
    CRC.append(i)


def test_a_payload_that_lies(r):
    """RESTORE takes bytes from anyone, so false links, counts and sizes must not get far."""
    names = ["m%d" % i for i in range(25)]
    fill(r, "g", 4, names)
    d = r.call("DUMP", "g")
    eq(struct.pack("<Q", crc64(d[:-8])), d[-8:])
    taken = 0
    for _ in range(800):
        b = bytearray(d[:-8])
        for _ in range(rnd.randrange(1, 3)):
            b[rnd.randrange(1, len(b) - 2)] = rnd.choice([0, 1, 255, rnd.randrange(256)])
        got = r.call("RESTORE", "x", 0, bytes(b) + struct.pack("<Q", crc64(b)), "REPLACE")
        if got == "OK":
            taken += 1
            r.many([("VSIM", "x", "ELE", "m3"), ("VLINKS", "x", "m3"), ("VADD", "x", "FP32", fp32(vec(4)), "new")] + [("VREM", "x", n) for n in names])
    eq(r.call("PING"), "PONG")
    assert taken > 50, taken


main(globals(), Server)
