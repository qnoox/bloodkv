#!/usr/bin/env python3
"""Moves values of every type between BloodKV and another server with DUMP and RESTORE, both ways, and
compares what arrives. Usage: migrate.py OUR_PORT THEIR_PORT"""
import os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from resp import Conn, Err

us, them = Conn(int(sys.argv[1])), Conn(int(sys.argv[2]))
R = random.Random(7)


def word(big=False):
    k = R.random()
    if k < 0.25: return str(R.choice([0, 1, -1, 12, 127, 128, -4096, 4095, 4096, 70000, -70000, 8388607, 1 << 31, 1 << 40, -(1 << 62), R.randint(-9999, 9999)]))
    if k < 0.3 and big: return "x" * R.choice([63, 64, 4095, 4096, 20000])
    if k < 0.4: return "ab" * R.randint(10, 60)
    return "".join(R.choice("abc\x00\xff ") for _ in range(R.randint(0, 40)))


def fill(c, t, n):
    v = [word(True) for _ in range(n)]
    if t == "string": c.call("SET", "k", v[0])
    if t == "list": c.call("RPUSH", "k", *v)
    if t == "set": c.call("SADD", "k", *v)
    if t == "ints": c.call("SADD", "k", *[R.choice([R.randint(-99, 99), R.randint(-99999, 99999), R.randint(-1 << 62, 1 << 62)]) for _ in v])
    if t == "hash": c.call("HSET", "k", *[x for w in v for x in (w, word(True))])
    if t == "zset": c.call("ZADD", "k", *[x for w in v for x in (R.choice([1, 2.5, -3, "inf", "-inf", 1e300, 12345678]), w)])
    if t == "stream":
        for i, w in enumerate(v): c.call("XADD", "k", f"{i // 3 + 1}-{i % 3 + 1}", *(["f", w, "g", word()] if R.random() < 0.7 else [w, word()]))
        c.call("XDEL", "k", "2-1")
        c.call("XGROUP", "CREATE", "k", "g1", "0"); c.call("XGROUP", "CREATE", "k", "g2", "$")
        c.call("XREADGROUP", "GROUP", "g1", "alice", "COUNT", max(1, n // 2), "STREAMS", "k", ">")
        c.call("XREADGROUP", "GROUP", "g1", "bob", "COUNT", 2, "STREAMS", "k", ">")
        c.call("XACK", "k", "g1", "1-1")


def look(c, t):
    if t == "string": return c.call("GET", "k")
    if t == "list": return c.call("LRANGE", "k", 0, -1)
    if t in ("set", "ints"): return sorted(c.call("SMEMBERS", "k"))
    if t == "hash":
        r = c.call("HGETALL", "k")
        return sorted(zip(r[::2], r[1::2]))
    if t == "zset": return c.call("ZRANGE", "k", 0, -1, "WITHSCORES")
    f = c.call("XINFO", "STREAM", "k", "FULL", "COUNT", 0)
    f = dict(zip(f[::2], f[1::2]))
    for k in (b"radix-tree-keys", b"radix-tree-nodes"): f.pop(k)
    # Idle times are close, not equal.
    for g in f[b"groups"]:
        for i in range(len(g)):
            if g[i] == b"consumers":
                for x in g[i + 1]:
                    for j in range(0, len(x), 2):
                        if x[j] in (b"seen-time", b"active-time"): x[j + 1] = x[j + 1] // 1000000
    return f


bad = n = 0
for t in ("string", "list", "set", "ints", "hash", "zset", "stream"):
    for size in (1, 2, 5, 20, 100, 130, 600, 3000):
        for a, b, way in ((us, them, "ours to theirs"), (them, us, "theirs to ours")):
            for c in (a, b): c.call("DEL", "k")
            fill(a, t, size)
            d = a.call("DUMP", "k")
            r = b.call("RESTORE", "k", 0, d)
            n += 1
            x, y = look(a, t), look(b, t) if not isinstance(r, Err) else r
            if x != y or (t != "ints" and b.call("OBJECT", "ENCODING", "k") != a.call("OBJECT", "ENCODING", "k")):
                bad += 1
                print(t, size, way, str(r)[:100], str(x)[:300], str(y)[:300], a.call("OBJECT", "ENCODING", "k"), b.call("OBJECT", "ENCODING", "k"), sep="\n  ")
            # Damaged payloads must be refused, never crash.
            for _ in range(20):
                e = bytearray(d); e[R.randrange(len(e))] ^= 1 << R.randrange(8); e[-8:] = bytes(8)
                us.call("RESTORE", "k2", 0, bytes(e), "REPLACE")
                us.call("OBJECT", "ENCODING", "k2")
assert us.call("PING") == "PONG"
print(f"{n} values moved, {bad} differ")
sys.exit(1 if bad else 0)
