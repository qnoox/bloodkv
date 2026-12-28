"""RESTORE takes bytes from anyone. Damaged values of every type, with a checksum that is right
again, must be refused or give a value that every command can live with. Never may the server stop."""
import base64, json, os, random, struct, time
from rig import *

rnd = random.Random(int(os.environ.get("SEED", 11)))
TIMES = int(os.environ.get("TIMES", 1))
CRC = []
for i in range(256):
    for _ in range(8):
        i = (i >> 1) ^ (0x95ac9329ac4bc9b5 if i & 1 else 0)
    CRC.append(i)


def crc64(d):
    c = 0
    for b in d:
        c = CRC[(c ^ b) & 255] ^ (c >> 8)
    return c


def seal(d):
    return d + struct.pack("<Q", crc64(d))


# Commands that walk through all of a value, change it, and take it apart.
USE = [l.split() for l in """
TYPE x|OBJECT ENCODING x|MEMORY USAGE x|DUMP x|COPY x y REPLACE|GET x|STRLEN x|GETRANGE x -5 -1|APPEND x abc|INCR x|BITCOUNT x|SETBIT x 77 1|PFCOUNT x|PFADD x q
LRANGE x 0 -1|LINDEX x -1|LPOS x a|LINSERT x BEFORE a b|LSET x 0 v|LREM x 0 a|LTRIM x 1 -2|RPUSH x 1|LPOP x 2|RPOP x|SORT x ALPHA
SMEMBERS x|SCARD x|SISMEMBER x 1|SRANDMEMBER x 5|SADD x 1 2 zz|SREM x 1 a|SPOP x 2|SSCAN x 0|SUNION x x|SINTER x x
HGETALL x|HLEN x|HGET x a|HINCRBY x a 1|HSET x n 1|HDEL x a b|HRANDFIELD x 3|HSCAN x 0|HTTL x FIELDS 1 b|HEXPIRE x 100 FIELDS 1 n
ZRANGE x 0 -1 WITHSCORES|ZRANGEBYSCORE x -inf +inf|ZRANGEBYLEX x - +|ZRANK x a|ZADD x 3 new|ZINCRBY x 1 b|ZREM x a|ZPOPMIN x|ZPOPMAX x|ZCOUNT x 1 5|ZREMRANGEBYRANK x 0 2
XLEN x|XRANGE x - +|XREVRANGE x + - COUNT 2|XINFO STREAM x FULL|XINFO GROUPS x|XINFO CONSUMERS x g1|XPENDING x g1|XPENDING x g1 - + 10|XREADGROUP GROUP g1 c1 COUNT 2 STREAMS x >|XREADGROUP GROUP g1 c1 STREAMS x 0
XACK x g1 2-1|XAUTOCLAIM x g1 c2 0 0|XCLAIM x g1 c3 0 2-1 4-1|XADD x * a b|XDEL x 4-1|XTRIM x MAXLEN 2|XGROUP DELCONSUMER x g1 c1|XGROUP DESTROY x g1|XSETID x 99999999999999-1
JSON.GET x|JSON.GET x $..*|JSON.SET x $.n 1|JSON.DEL x $..a|QINFO x|QLIST x|QPUSH x job|QPOP x COUNT 5 VT 1|QRETRY x|LOCK x me 100|UNLOCK x me
VSIM x ELE m3|VLINKS x m3|VINFO x|VADD x VALUES 3 1 2 3 n|VREM x m3|VREM x m1|VRANGE x - +|EXPIRE x 100|PERSIST x|RENAME x z|DEL z
""".strip().replace("\n", "|").split("|")]


def try_all(r, payloads, rounds):
    taken = 0
    for name, d in payloads.items():
        for _ in range(rounds):
            b = bytearray(d[:-8])
            for _ in range(rnd.randrange(1, 4)):
                kind, at = rnd.randrange(8), rnd.randrange(1, max(2, len(b) - 2))
                if kind < 5: b[at] = rnd.choice([0, 1, 127, 128, 254, 255, rnd.randrange(256)])
                elif kind == 5: b[at] ^= 1 << rnd.randrange(8)
                elif kind == 6 and len(b) > 12: del b[at:min(at + rnd.randrange(1, 4), len(b) - 2)]
                else: b[at:at] = bytes(rnd.randrange(256) for _ in range(rnd.randrange(1, 4)))
            p = seal(bytes(b))
            try:
                got = r.call("RESTORE", "x", 0, p, "REPLACE")
                if got == "OK":
                    taken += 1
                    r.many(USE)
            except ConnectionError:
                raise AssertionError("%s: this payload stopped the server: %s" % (name, base64.b64encode(p).decode()))
    return taken


def test_our_own(r):
    r.call("SET", "s", "hello"); r.call("SET", "i", 12)
    r.call("RPUSH", "l", "a", "b", 3); r.call("SADD", "set", "a", 1); r.call("HSET", "h", "a", 1, "b", 2); r.call("HEXPIRE", "h", 100, "FIELDS", 1, "b")
    r.call("ZADD", "z", 1, "a", 2, "b", 2, "c")
    for i in range(1, 7): r.call("XADD", "x1", "%d-1" % i, "f", "v")
    r.call("XGROUP", "CREATE", "x1", "g1", 0); r.call("XREADGROUP", "GROUP", "g1", "c1", "COUNT", 3, "STREAMS", "x1", ">")
    r.call("JSON.SET", "j", "$", '{"a":[1,{"a":null}],"b":"x"}')
    for i in range(6): r.call("VADD", "v", "VALUES", 3, i, 1, 2 - i, "m%d" % i, "SETATTR", '{"a":1}')
    r.call("QPUSH", "q", "one"); r.call("QPUSH", "q", "two", "DELAY", 1000); r.call("QPUSH", "q", "three", "PRIORITY", 4); r.call("QPOP", "q")
    r.call("LOCK", "k", "me", 100000)
    all = {k: r.call("DUMP", k) for k in ["s", "i", "l", "set", "h", "z", "x1", "j", "v", "q", "k"]}
    for k, d in all.items():
        assert isinstance(d, bytes), (k, d)
        eq(seal(d[:-8]), d)
    assert try_all(r, all, 250 * TIMES) > 500


def test_valkeys(r):
    all = {k: base64.b64decode(v) for k, v in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "payloads.json"))).items()}
    for k, d in all.items():
        eq(r.call("RESTORE", k, 0, d), "OK")
    eq(r.call("GET", "string-lzf"), b"abc" * 60)
    eq(r.call("LRANGE", "list-listpack", 0, -1), [b"0", b"1", b"2", b"3", b"4", b"a", b"bb", b"-5000", b"9999999999"])
    eq(r.call("LLEN", "list-quicklist"), 21)
    eq(sorted(r.call("SMEMBERS", "set-intset64")), [b"1", b"1099511627776", b"2", b"3"])
    eq(r.call("SCARD", "set-hashtable"), 200)
    eq(r.call("HGET", "hash-hashtable", "b"), b"two")
    eq(r.call("ZRANGE", "zset-listpack", 0, -1, "WITHSCORES"), [b"a", b"1", b"b", b"2.5", b"c", b"inf"])
    eq(r.call("ZSCORE", "zset-skiplist", "m199"), b"298.5")
    eq([e[0] for e in r.call("XRANGE", "stream", "-", "+")], [b"1-1", b"2-1", b"4-1", b"5-1", b"6-1", b"7-1", b"9-1"])
    eq(r.call("XPENDING", "stream", "g1")[0], 2)
    eq(r.call("PFCOUNT", "hll-sparse"), 3)
    assert try_all(r, all, 150 * TIMES) > 300


def test_marks_that_do_not_fit(r):
    """Every kind says of itself that it has fields that expire. The sweep for old keys must not believe it."""
    n = 0
    for kind in range(24):
        for tail in (b"\x01\xb1", b"\x0b\x00"):
            for body in (b"\x01a", b"\x01\x01a", b"\x01\x01a\x01b\x00"):
                n += r.call("RESTORE", "x%d%d%d" % (kind, tail[0], len(body)), 100000, seal(bytes([kind, 4]) + body + tail)) == "OK"
    assert n > 5, n
    for i in range(3000): r.call("SET", "t%d" % i, i, "PX", 1 + i % 500)
    time.sleep(1.5)
    eq(r.call("DBSIZE"), n)
    r.call("FLUSHALL")


def test_noise(r):
    for _ in range(4000):
        d = bytes([rnd.randrange(24)]) + bytes(rnd.choice([0, 1, 2, 3, 255, rnd.randrange(256)]) for _ in range(rnd.randrange(30)))
        r.call("RESTORE", "x", 0, seal(d + rnd.choice([b"\x01\xb1", b"\x0b\x00"])), "REPLACE")
    eq(r.call("PING"), "PONG")


main(globals(), Server)
