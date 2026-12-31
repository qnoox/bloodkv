#!/usr/bin/env python3
"""Sends the same random commands to BloodKV and to a real Redis and compares every reply.

    fuzz.py OURS THEIRS [--seed N] [--seconds N] [--workers N] [--only family]

Prints every kind of difference once, with the commands that led there.
"""
import argparse
import json
import math
import multiprocessing
import queue
import random
import re
import struct
import sys
import time

import fuzz_hybrid
import fuzz_search
import fuzz_suggest
from resp import Conn, Err

R = random.Random()


class Typed(Conn):
    """Tells of what kind a reply is, too: in `signs`, one for each reply of the last call. A number can come as a number, as
    a decimal or as text, nothing can come in three ways, and some clients can only do with one of them."""

    def read(self):
        v, s = self.both()
        self.signs.append(s)
        return v

    def many(self, cmds):
        self.signs = []
        return super().many(cmds)

    def call(self, *args):
        self.signs = []
        return super().call(*args)

    def both(self):
        l = self.line()
        t, r = l[:1].decode("latin1"), l[1:]
        if t in "*~>%":
            if r == b"-1": return None, "*-1"
            v = [self.both() for _ in range(int(r) * (1 + (t == "%")))]
            return [x for x, _ in v], (t, [s for _, s in v])
        if t == "$": return (None, "$-1") if r == b"-1" else (self.exact(int(r)), t)
        if t == "=": x = self.exact(int(r)); return x[4:], t + x[:4].decode()
        if t == "_": return None, t
        if t == ",": return r, t
        if t == "#": return int(r == b"t"), t
        return {"+": lambda: r.decode("latin1"), "-": lambda: Err(r.decode("latin1")), ":": lambda: int(r), "(": lambda: int(r)}[t](), t


def form(s, ordered):
    """What sets and maps hold comes in any order."""
    if isinstance(s, str): return s
    v = [form(x, ordered) for x in s[1]]
    if s[0] == "%": return s[0], sorted(zip(v[::2], v[1::2]), key=repr)
    return s[0], v if ordered and s[0] != "~" else sorted(v, key=repr)

INTS = [0, 1, 2, 3, 5, 10, -1, -2, 100, 255, 4096, 9223372036854775807, -9223372036854775808]
WORDS = [b"", b"a", b"b", b"c", b"foo", b"bar", b"hello world", b"10", b"-5", b"3.5", b"\x00\xff\x01", b"x" * 70, b"y" * 200, b"0", b"007", b"1e3", b"nan"]
FIELDS = [b"f%d" % i for i in range(12)] + [b"a", b"b", b"1", b"2", b"z" * 80]


def pick(*xs):
    return R.choice(xs)


def small():
    return R.choice([0, 1, 2, 3, 4, 5, -1, -2, -3, 10, 100, -100])


def num():
    return R.choice(INTS) if R.random() < 0.15 else R.randint(-20, 20)


def flt():
    return pick(0, 1, 2, 3, -1, 1.5, 0.1, 2.25, -3.75, 1e10, "inf", "-inf", 1e-7, 123456.789, 3, 1766890000000000, 1e18)


def val():
    x = R.random()
    if x < 0.3:
        return R.randint(-30, 30)
    return R.choice(WORDS)


def key(kind):
    """Mostly keys of the right type, sometimes another's."""
    if R.random() < 0.04:
        kind = R.choice("shlzexgp")
    return "%s%d" % (kind, R.randint(0, 4))


def rep(f, lo=1, hi=5):
    return [f() for _ in range(R.randint(lo, hi))]


def opt(*xs, p=0.3):
    return list(xs) if R.random() < p else []


def exact():
    """Floats that add up without rounding: beyond that Redis works in 80 bits, BloodKV in decimals."""
    return pick(0, 1, 2, -1, 1.5, 0.25, -3.75, 100.125, 4096.5, "inf", "x")


def ykey():
    return "y%d" % R.randint(0, 3)


def ttl_opts():
    return pick([], [], [], ["EX", 100], ["PX", 100000], ["KEEPTTL"], ["EX", 0], ["EX", "x"], ["PX", -5], ["EX", 10, "KEEPTTL"])


def pairs(f, g, lo=1, hi=4):
    out = []
    for _ in range(R.randint(lo, hi)):
        out += [f(), g()]
    return out


def field():
    return R.choice(FIELDS)


def bound():
    return pick("-inf", "+inf", 0, 1, 2, "(1", "(2", -5, 5, "(0.1", "x", "inf")


def lex():
    return pick("-", "+", "[a", "(a", "[b", "[foo", "(foo", "[z", "a", "[")


def sid():
    return pick("-", "+", "1-1", "2-0", "3", "(1-1", "5-5", "0", "(2-0", "100-0", "7")


STRINGS = [
    lambda: ["SET", key("s"), val()] + ttl_opts() + pick([], [], ["NX"], ["XX"], ["GET"], ["NX", "GET"], ["NX", "XX"]),
    lambda: ["GET", key("s")],
    lambda: ["GETSET", key("s"), val()],
    lambda: ["GETDEL", key("s")],
    lambda: ["GETEX", key("s")] + pick([], ["EX", 100], ["PERSIST"], ["PX", 5000], ["EX", 0], ["FOO"]),
    lambda: ["SETNX", key("s"), val()],
    lambda: ["SETEX", key("s"), pick(100, 0, -1, "x"), val()],
    lambda: ["PSETEX", key("s"), pick(100000, 0), val()],
    lambda: ["APPEND", key("s"), val()],
    lambda: ["STRLEN", key("s")],
    lambda: ["SETRANGE", key("s"), pick(0, 1, 5, 10, 100, -1), val()],
    lambda: ["GETRANGE", key("s"), small(), small()],
    lambda: ["SUBSTR", key("s"), small(), small()],
    lambda: ["INCR", key("s")],
    lambda: ["DECR", key("s")],
    lambda: ["INCRBY", key("s"), num()],
    lambda: ["DECRBY", key("s"), num()],
    lambda: ["INCRBYFLOAT", "n%d" % R.randint(0, 2), exact()],
    lambda: ["SET", "n%d" % R.randint(0, 2), exact()],
    lambda: ["GET", "n%d" % R.randint(0, 2)],
    lambda: ["MGET"] + rep(lambda: key("s")),
    lambda: ["MSET"] + pairs(lambda: key("s"), val),
    lambda: ["MSETNX"] + pairs(lambda: key("s"), val, 1, 2),
    lambda: ["MSET", key("s")],
    lambda: ["LCS", key("s"), key("s")] + pick([], ["LEN"], ["IDX"], ["IDX", "WITHMATCHLEN"], ["IDX", "MINMATCHLEN", 2], ["LEN", "IDX"]),
]

BITS = [
    lambda: ["SETBIT", key("s"), pick(0, 1, 7, 8, 100, 1000, -1, 4294967296), pick(0, 1, 2)],
    lambda: ["GETBIT", key("s"), pick(0, 1, 7, 8, 100, 5000, -1)],
    lambda: ["BITCOUNT", key("s")] + pick([], [0, -1], [small(), small()], [small(), small(), "BIT"], [small(), small(), "BYTE"], [1], [0, 1, "X"]),
    lambda: ["BITPOS", key("s"), pick(0, 1, 2)] + pick([], [small()], [small(), small()], [small(), small(), "BIT"], [small(), small(), "BYTE"]),
    lambda: ["BITOP", pick("AND", "OR", "XOR", "NOT", "FOO"), key("s")] + rep(lambda: key("s"), 1, 3),
    lambda: ["BITFIELD", key("s")] + sum(rep(bitop, 1, 4), []),
    lambda: ["BITFIELD_RO", key("s"), "GET", pick("u8", "i5", "u63", "i64"), pick(0, 3, "#2")],
]


def bitop():
    t = pick("u8", "i8", "u4", "i16", "u1", "i64", "u63", "u64", "i65", "i0")
    o = pick(0, 1, 4, 8, 17, "#1", "#3", 100, -1)
    # Redis saturates the very lowest numbers upwards, which is not worth copying.
    return pick(["GET", t, o], ["SET", t, o, max(num(), -5000)], ["INCRBY", t, o, num()], ["OVERFLOW", pick("WRAP", "SAT", "FAIL", "X")])


LISTS = [
    lambda: ["LPUSH", key("l")] + rep(val),
    lambda: ["RPUSH", key("l")] + rep(val),
    lambda: ["LPUSHX", key("l")] + rep(val),
    lambda: ["RPUSHX", key("l")] + rep(val),
    lambda: ["LPOP", key("l")] + pick([], [], [2], [0], [-1], ["x"]),
    lambda: ["RPOP", key("l")] + pick([], [], [3], [0]),
    lambda: ["LLEN", key("l")],
    lambda: ["LRANGE", key("l"), small(), small()],
    lambda: ["LRANGE", key("l"), 0, -1],
    lambda: ["LINDEX", key("l"), small()],
    lambda: ["LSET", key("l"), small(), val()],
    lambda: ["LINSERT", key("l"), pick("BEFORE", "AFTER", "X"), val(), val()],
    lambda: ["LREM", key("l"), pick(0, 1, 2, -1, -2), val()],
    lambda: ["LTRIM", key("l"), small(), small()],
    lambda: ["RPOPLPUSH", key("l"), key("l")],
    lambda: ["LMOVE", key("l"), key("l"), pick("LEFT", "RIGHT"), pick("LEFT", "RIGHT", "UP")],
    lambda: ["LPOS", key("l"), val()] + opt("RANK", pick(1, -1, 2, 0)) + opt("COUNT", pick(0, 1, 2, -1)) + opt("MAXLEN", pick(0, 3, -1)),
    lambda: ["LMPOP", pick(1, 2, 0), key("l"), key("l"), pick("LEFT", "RIGHT")] + opt("COUNT", pick(1, 3, 0)),
    lambda: ["LMPOP", 1, key("l"), pick("LEFT", "RIGHT")] + opt("COUNT", pick(1, 3)),
]

HASHES = [
    lambda: ["HSET", key("h")] + pairs(field, val),
    lambda: ["HSET", key("h"), "f1"],
    lambda: ["HMSET", key("h")] + pairs(field, val),
    lambda: ["HSETNX", key("h"), field(), val()],
    lambda: ["HGET", key("h"), field()],
    lambda: ["HMGET", key("h")] + rep(field),
    lambda: ["HGETALL", key("h")],
    lambda: ["HKEYS", key("h")],
    lambda: ["HVALS", key("h")],
    lambda: ["HLEN", key("h")],
    lambda: ["HEXISTS", key("h"), field()],
    lambda: ["HSTRLEN", key("h"), field()],
    lambda: ["HDEL", key("h")] + rep(field, 1, 3),
    lambda: ["HINCRBY", key("h"), field(), num()],
    lambda: ["HINCRBYFLOAT", key("h"), pick("n1", "n2"), exact()],
    lambda: ["HRANDFIELD", key("h"), 1000],
    lambda: ["HRANDFIELD", key("h"), 1000, "WITHVALUES"],
]



def wide():
    """One of many short names: collections that grow up to and past the size where they change shape."""
    return b"%s%d" % (pick(b"", b"f", b"field:"), R.randint(0, pick(9, 9, 40, 170)))


def short():
    return pick(num(), b"v" * R.randint(0, 9), b"w" * pick(1, 30, 64), b"q" * (65 if R.random() < 0.01 else 3))


def wkey():
    return "w%d" % R.randint(0, 3)


def skey():
    return "%s%d" % (pick("t", "t", "n"), R.randint(0, 2))


def smem(k):
    """Sets called n hold whole numbers, with an exception now and then."""
    return (lambda: R.randint(-5, pick(9, 40, 300))) if k[0] == "n" and R.random() < 0.99 else wide


def with_set(name, f):
    k = skey()
    return [name, k] + f(smem(k))


def lkey():
    return "v%d" % R.randint(0, 2)


def ukey():
    return "u%d" % R.randint(0, 2)


def score():
    return pick(num(), R.randint(0, 9), R.randint(0, 200) / 2, R.randint(0, 100000), "inf", "-inf") if R.random() < 0.9 else pick(5, 5, 5, 5, 5, "1e400", "-1e400", "1e-400", "0e400", "5e-324")


# Collections that stay small enough for the compact form, or just outgrow it.
SMALL = [
    lambda: ["HSET", wkey()] + pairs(wide, short, 1, 12),
    lambda: ["HSET", wkey()] + pairs(wide, short, 1, 40),
    lambda: ["HSET", wkey(), wide(), short()],
    lambda: ["HSETNX", wkey(), wide(), short()],
    lambda: ["HGET", wkey(), wide()],
    lambda: ["HMGET", wkey()] + rep(wide, 1, 20),
    lambda: ["HGETALL", wkey()],
    lambda: ["HVALS", wkey()],
    lambda: ["HLEN", wkey()],
    lambda: ["HEXISTS", wkey(), wide()],
    lambda: ["HSTRLEN", wkey(), wide()],
    lambda: ["HDEL", wkey()] + rep(wide, 1, 6),
    lambda: ["HDEL", wkey()] + rep(wide, 1, 60),
    lambda: ["HINCRBY", wkey(), wide(), pick(1, -7, 100000)],
    lambda: ["HINCRBYFLOAT", wkey(), pick("n1", "n2"), exact()],
    lambda: ["HRANDFIELD", wkey(), 1000, "WITHVALUES"],
    lambda: ["HSCAN", wkey(), 0, "COUNT", 1000] + opt("MATCH", pick("*1*", "f*", "field:?")),
    lambda: ["OBJECT", "ENCODING", wkey()],
    lambda: ["COPY", wkey(), wkey(), "REPLACE"],
    lambda: ["RENAME", wkey(), wkey()],
    lambda: ["SORT", wkey() + "l", "BY", "w*->field:1", "GET", "w*->f1", "GET", "#"] + opt("ALPHA"),
    lambda: ["RPUSH", wkey() + "l", R.randint(0, 3)] if R.random() < 0.2 else ["DEL", wkey() + "l"],
    lambda: ["DEL", wkey()],
]

SMALL_SETS = [
    lambda: with_set("SADD", lambda f: rep(f, 1, 12)),
    lambda: with_set("SADD", lambda f: rep(f, 1, 60)),
    lambda: with_set("SADD", lambda f: [f()]),
    lambda: with_set("SREM", lambda f: rep(f, 1, 6)),
    lambda: with_set("SREM", lambda f: rep(f, 1, 60)),
    lambda: with_set("SISMEMBER", lambda f: [f()]),
    lambda: with_set("SMISMEMBER", lambda f: rep(f, 1, 9)),
    lambda: ["SMEMBERS", skey()],
    lambda: ["SCARD", skey()],
    lambda: ["SPOP", skey(), 1000] if R.random() < 0.3 else ["SRANDMEMBER", skey(), 1000],
    lambda: ["SSCAN", skey(), 0, "COUNT", 1000] + opt("MATCH", pick("*1*", "f*", "field:?")),
    lambda: ["SMOVE", skey(), skey(), wide()],
    lambda: [pick("SINTER", "SUNION", "SDIFF"), skey(), skey()],
    lambda: [pick("SINTERSTORE", "SUNIONSTORE", "SDIFFSTORE"), "t%d" % R.randint(0, 2), skey(), skey()],
    lambda: ["SINTERCARD", 2, skey(), skey()],
    lambda: ["SORT", skey(), "ALPHA"],
    lambda: ["OBJECT", "ENCODING", "n%d" % R.randint(0, 2)],
    lambda: ["DEL", skey()],
]

SMALL_LISTS = [
    lambda: [pick("LPUSH", "RPUSH"), lkey()] + rep(pick(wide, short), 1, 5),
    lambda: [pick("LPUSH", "RPUSH"), lkey()] + rep(wide, 1, 40),
    lambda: [pick("LPUSH", "RPUSH"), lkey(), b"z" * pick(100, 1000, 5000, 9000)] if R.random() < 0.1 else ["LLEN", lkey()],
    lambda: [pick("LPOP", "RPOP"), lkey()] + opt(R.randint(1, 60)),
    lambda: [pick("LPOP", "RPOP"), lkey()],
    lambda: ["LRANGE", lkey(), R.randint(-9, 60), R.randint(-9, 200)],
    lambda: ["LRANGE", lkey(), 0, -1],
    lambda: ["LINDEX", lkey(), R.randint(-140, 140)],
    lambda: ["LSET", lkey(), R.randint(-140, 140), pick(wide, short)()],
    lambda: ["LINSERT", lkey(), pick("BEFORE", "AFTER"), wide(), short()],
    lambda: ["LREM", lkey(), R.randint(-3, 3), wide()],
    lambda: ["LTRIM", lkey(), R.randint(0, 5), R.randint(-20, 127)],
    lambda: ["LPOS", lkey(), wide(), "RANK", pick(1, 2, -1, -2), "COUNT", R.randint(0, 3)],
    lambda: ["LMOVE", lkey(), lkey(), pick("LEFT", "RIGHT"), pick("LEFT", "RIGHT")],
    lambda: ["LMPOP", 2, lkey(), lkey(), pick("LEFT", "RIGHT"), "COUNT", R.randint(1, 9)],
    lambda: ["COPY", lkey(), lkey(), "REPLACE"],
]

SMALL_ZSETS = [
    lambda: ["ZADD", ukey()] + pairs(score, wide, 1, 12),
    lambda: ["ZADD", ukey()] + pairs(score, wide, 1, 60),
    lambda: ["ZADD", ukey()] + pick([], ["NX"], ["XX"], ["GT"], ["LT", "CH"]) + [score(), wide()],
    lambda: ["ZINCRBY", ukey(), pick(1, -3, 0.5, 1000), wide()],
    lambda: ["ZREM", ukey()] + rep(wide, 1, 6),
    lambda: ["ZREM", ukey()] + rep(wide, 1, 60),
    lambda: ["ZSCORE", ukey(), wide()],
    lambda: [pick("ZRANK", "ZREVRANK"), ukey(), wide()] + opt("WITHSCORE"),
    lambda: ["ZRANGE", ukey(), R.randint(-9, 60), R.randint(-9, 200)] + opt("REV") + opt("WITHSCORES"),
    lambda: ["ZRANGE", ukey(), 0, -1, "WITHSCORES"],
    lambda: ["ZRANGEBYSCORE", ukey(), score(), score(), "WITHSCORES"] + opt("LIMIT", R.randint(0, 5), R.randint(-1, 20)),
    lambda: ["ZCOUNT", ukey(), score(), score()],
    lambda: [pick("ZPOPMIN", "ZPOPMAX"), ukey()] + opt(R.randint(1, 60)),
    lambda: ["ZREMRANGEBYRANK", ukey(), R.randint(0, 100), R.randint(-9, 120)],
    lambda: ["ZREMRANGEBYSCORE", ukey(), R.randint(0, 9), R.randint(0, 20)],
    lambda: ["ZSCAN", ukey(), 0, "COUNT", 1000] + opt("MATCH", pick("*1*", "f*", "field:?")),
    lambda: [pick("ZUNIONSTORE", "ZINTERSTORE", "ZDIFFSTORE"), ukey(), 2, ukey(), pick(ukey, skey)()],
    lambda: ["ZRANGESTORE", ukey(), ukey(), R.randint(0, 9), R.randint(0, 200)],
    lambda: ["OBJECT", "ENCODING", ukey()],
    lambda: ["COPY", ukey(), ukey(), "REPLACE"],
]

SETS = [
    lambda: ["SADD", key("e")] + rep(val),
    lambda: ["SADD", key("e")] + rep(lambda: R.randint(0, 9)),
    lambda: ["SREM", key("e")] + rep(val),
    lambda: ["SISMEMBER", key("e"), val()],
    lambda: ["SMISMEMBER", key("e")] + rep(val),
    lambda: ["SCARD", key("e")],
    lambda: ["SMEMBERS", key("e")],
    lambda: ["SMOVE", key("e"), key("e"), val()],
    lambda: ["SINTER"] + rep(lambda: key("e"), 1, 3),
    lambda: ["SUNION"] + rep(lambda: key("e"), 1, 3),
    lambda: ["SDIFF"] + rep(lambda: key("e"), 1, 3),
    lambda: ["SINTERSTORE", key("e")] + rep(lambda: key("e"), 1, 3),
    lambda: ["SUNIONSTORE", key("e")] + rep(lambda: key("e"), 1, 3),
    lambda: ["SDIFFSTORE", key("e")] + rep(lambda: key("e"), 1, 3),
    lambda: ["SINTERCARD", 2, key("e"), key("e")] + opt("LIMIT", pick(0, 1, 2, -1)),
    lambda: ["SINTERCARD", pick(0, 3, "x"), key("e"), key("e")],
    lambda: ["SRANDMEMBER", key("e"), 1000],
    lambda: ["SPOP", key("e"), pick(1000, 0, -1)] if R.random() < 0.2 else ["SCARD", key("e")],
]


def zmem():
    return pick("a", "b", "c", "d", "e", "foo", "bar", "x1", "x2", "x3", b"z" * 70)


ZSETS = [
    lambda: ["ZADD", key("z")] + opt("NX", p=0.1) + opt("XX", p=0.1) + opt("GT", p=0.1) + opt("LT", p=0.1) + opt("CH", p=0.2) + pairs(flt, zmem),
    lambda: ["ZADD", key("z")] + pairs(lambda: R.randint(-5, 5), zmem, 1, 6),
    lambda: ["ZADD", key("z")] + opt("NX", p=0.2) + opt("XX", p=0.2) + ["INCR", flt(), zmem()],
    lambda: ["ZADD", key("z"), "x", "a"],
    lambda: ["ZINCRBY", key("z"), flt(), zmem()],
    lambda: ["ZREM", key("z")] + rep(zmem, 1, 3),
    lambda: ["ZSCORE", key("z"), zmem()],
    lambda: ["ZMSCORE", key("z")] + rep(zmem, 1, 3),
    lambda: ["ZCARD", key("z")],
    lambda: ["ZRANK", key("z"), zmem()],
    lambda: ["ZREVRANK", key("z"), zmem()],
    lambda: ["ZCOUNT", key("z"), bound(), bound()],
    # Ranges by name only mean something while all scores are equal.
    lambda: ["ZADD", ykey()] + pairs(lambda: 0, zmem, 1, 6),
    lambda: ["ZLEXCOUNT", ykey(), lex(), lex()],
    lambda: ["ZRANGE", key("z"), small(), small()] + opt("REV") + opt("WITHSCORES"),
    lambda: ["ZRANGE", key("z"), bound(), bound(), "BYSCORE"] + opt("REV") + opt("LIMIT", pick(0, 1), pick(1, 2, -1)) + opt("WITHSCORES"),
    lambda: ["ZRANGE", ykey(), lex(), lex(), "BYLEX"] + opt("REV") + opt("LIMIT", pick(0, 1), pick(1, 2, -1)),
    lambda: ["ZREVRANGE", key("z"), small(), small()] + opt("WITHSCORES"),
    lambda: ["ZRANGEBYSCORE", key("z"), bound(), bound()] + opt("WITHSCORES") + opt("LIMIT", pick(0, 1), pick(1, 2, -1)),
    lambda: ["ZREVRANGEBYSCORE", key("z"), bound(), bound()] + opt("WITHSCORES") + opt("LIMIT", pick(0, 1), pick(1, 2, -1)),
    lambda: ["ZRANGEBYLEX", ykey(), lex(), lex()] + opt("LIMIT", 1, 2),
    lambda: ["ZREVRANGEBYLEX", ykey(), lex(), lex()] + opt("LIMIT", 0, 2),
    lambda: ["ZREMRANGEBYRANK", key("z"), small(), small()],
    lambda: ["ZREMRANGEBYSCORE", key("z"), bound(), bound()],
    lambda: ["ZREMRANGEBYLEX", ykey(), lex(), lex()],
    lambda: ["ZPOPMIN", key("z")] + pick([], [2], [0], [-1]),
    lambda: ["ZPOPMAX", key("z")] + pick([], [2]),
    lambda: ["ZMPOP", 2, key("z"), key("z"), pick("MIN", "MAX")] + opt("COUNT", pick(1, 2, 0)),
    lambda: zcombine("ZUNION") + opt("WITHSCORES"),
    lambda: zcombine("ZINTER") + opt("WITHSCORES"),
    lambda: ["ZDIFF", 2, key("z"), key("z")] + opt("WITHSCORES"),
    lambda: zcombine("ZUNIONSTORE", key("z")),
    lambda: zcombine("ZINTERSTORE", key("z")),
    lambda: ["ZDIFFSTORE", key("z"), 2, key("z"), key("z")],
    lambda: ["ZINTERCARD", 2, key("z"), key("z")] + opt("LIMIT", pick(0, 1, -1)),
    lambda: ["ZRANGESTORE", key("z"), key("z"), small(), small()] + opt("REV"),
    lambda: ["ZRANGESTORE", key("z"), key("z"), bound(), bound(), "BYSCORE"] + opt("LIMIT", 0, 2),
    lambda: ["ZRANDMEMBER", key("z"), 1000] + opt("WITHSCORES"),
]


def zcombine(cmd, *dst):
    n = R.randint(1, 3)
    return [cmd, *dst, n] + [key(pick("z", "z", "e")) for _ in range(n)] + opt("WEIGHTS", *[pick(1, 2, 0.5, -1) if R.random() < 0.98 else "1e400" for _ in range(n)]) + opt("AGGREGATE", pick("SUM", "MIN", "MAX", "X"))


GENERIC = [
    lambda: ["DEL"] + rep(lambda: key(R.choice("shlzex")), 1, 2),
    lambda: ["UNLINK", key(R.choice("shlzex"))],
    lambda: ["EXISTS"] + rep(lambda: key(R.choice("shlzex")), 1, 3),
    lambda: ["TYPE", key(R.choice("shlzex"))],
    lambda: ["EXPIRE", key(R.choice("shlzex")), pick(100, 200, -1, 0, "x")] + pick([], [], ["NX"], ["XX"], ["GT"], ["LT"], ["NX", "GT"], ["FOO"]),
    lambda: ["PEXPIRE", key(R.choice("shlzex")), pick(100000, 200000)] + pick([], ["NX"], ["GT"], ["LT"]),
    lambda: ["EXPIREAT", key(R.choice("shlzex")), pick(4102444800, 1)],
    lambda: ["PEXPIREAT", key(R.choice("shlzex")), 4102444800000],
    lambda: ["EXPIRETIME", key(R.choice("shlzex"))] if R.random() < 0.0 else ["TTL", key(R.choice("shlzex"))],
    lambda: ["PTTL", key(R.choice("shlzex"))],
    lambda: ["PERSIST", key(R.choice("shlzex"))],
    lambda: ["RENAME", key(R.choice("shlzex")), key(R.choice("shlzex"))],
    lambda: ["RENAMENX", key(R.choice("shlzex")), key(R.choice("shlzex"))],
    lambda: ["COPY", key(R.choice("shlzex")), key(R.choice("shlzex"))] + opt("REPLACE"),
    lambda: ["DBSIZE"],
    lambda: ["KEYS", pick("*", "s*", "?1", "[sl]*", "h[^0-2]", "\\s1")],
    lambda: ["TOUCH"] + rep(lambda: key("s"), 1, 3),
    lambda: ["SORT", key(R.choice("lez"))] + pick([], ["ALPHA"]) + opt("LIMIT", pick(0, 1), pick(1, 2, -1)) + pick([], ["DESC"], ["ASC"]),
    lambda: ["SORT", key(R.choice("lez")), "BY", pick("nosort", "s*", "h*->f1"), "GET", "#", "GET", pick("s*", "h*->f2")],
    lambda: ["SORT", key(R.choice("lez")), "ALPHA", "STORE", key("l")],
    lambda: ["OBJECT", "REFCOUNT", key("s")],
    lambda: ["RANDOMKEY"] if R.random() < 0.0 else ["DBSIZE"],
]


def gid():
    return "%d-%d" % (R.randint(1, 30), R.randint(0, 3))


STREAMS = [
    lambda: ["XADD", key("x")] + opt("NOMKSTREAM", p=0.1) + opt("MAXLEN", pick(3, "~", "="), p=0.0) + opt("MAXLEN", pick(5, 3, 0), p=0.15) + opt("MINID", gid(), p=0.1) + [pick(gid(), "%d-*" % R.randint(1, 30), gid(), "x-1", "0-0")] + pairs(field, val, 1, 2),
    lambda: ["XLEN", key("x")],
    lambda: ["XRANGE", key("x"), sid(), sid()] + opt("COUNT", pick(1, 2, 0, -1)),
    lambda: ["XREVRANGE", key("x"), sid(), sid()] + opt("COUNT", pick(1, 2)),
    lambda: ["XDEL", key("x")] + rep(gid, 1, 3),
    lambda: ["XTRIM", key("x")] + pick(["MAXLEN", pick(2, 5, 0)], ["MINID", gid()], ["MAXLEN", "=", 4], ["FOO", 1]),
    lambda: ["XREAD"] + opt("COUNT", 2) + ["STREAMS", key("x"), key("x"), gid(), pick("0", "$", gid())],
    lambda: ["XGROUP", "CREATE", key("x"), pick("g1", "g2"), pick("$", "0", gid())] + opt("MKSTREAM") + opt("ENTRIESREAD", 2 if CLAMPS else 0, p=0.1),
    lambda: ["XGROUP", "SETID", key("x"), pick("g1", "g2"), pick("$", "0", gid())],
    lambda: ["XGROUP", "DESTROY", key("x"), pick("g1", "g2")] if R.random() < 0.3 else ["XLEN", key("x")],
    lambda: ["XGROUP", "CREATECONSUMER", key("x"), pick("g1", "g2"), pick("c1", "c2")],
    lambda: ["XGROUP", "DELCONSUMER", key("x"), pick("g1", "g2"), pick("c1", "c2")] if R.random() < 0.3 else ["XLEN", key("x")],
    lambda: ["XREADGROUP", "GROUP", pick("g1", "g2"), pick("c1", "c2")] + opt("COUNT", pick(1, 2)) + opt("NOACK", p=0.1) + ["STREAMS", key("x"), pick(">", ">", ">", "0", gid())],
    lambda: ["XACK", key("x"), pick("g1", "g2")] + rep(gid, 1, 3),
    lambda: ["XPENDING", key("x"), pick("g1", "g2")],
    lambda: ["XPENDING", key("x"), pick("g1", "g2"), "-", "+", 10] + opt(pick("c1", "c2")),
    lambda: ["XCLAIM", key("x"), pick("g1", "g2"), pick("c1", "c2"), 0] + rep(gid, 1, 3) + opt("JUSTID") + opt("FORCE", p=0.1) + opt("RETRYCOUNT", 5, p=0.1),
    lambda: ["XAUTOCLAIM", key("x"), pick("g1", "g2"), pick("c1", "c2"), 0, pick("0", gid())] + opt("COUNT", pick(1, 2)) + opt("JUSTID"),
    lambda: ["XINFO", "STREAM", key("x")],
    lambda: ["XINFO", "GROUPS", key("x")],
    lambda: ["XSETID", key("x"), pick("50-0", gid())],
]

PLACES = [("13.361389", "38.115556", "Palermo"), ("15.087269", "37.502669", "Catania"), ("2.349014", "48.864716", "Paris"), ("-0.127758", "51.507351", "London"), ("-73.935242", "40.730610", "NY"), ("151.2093", "-33.8688", "Sydney"), ("13.4", "38.2", "near")]


def place():
    return R.choice(PLACES)[2]


GEO = [
    lambda: ["GEOADD", key("g")] + opt("NX", p=0.1) + opt("CH", p=0.2) + list(R.choice(PLACES)) + list(R.choice(PLACES)),
    lambda: ["GEOADD", key("g"), "200", "10", "bad"],
    lambda: ["GEOPOS", key("g"), place(), place()],
    lambda: ["GEOHASH", key("g"), place(), place()],
    lambda: ["GEODIST", key("g"), place(), place()] + pick([], ["km"], ["mi"], ["ft"], ["m"], ["x"]),
    lambda: ["GEOSEARCH", key("g"), "FROMLONLAT", 15, 37, "BYRADIUS", pick(100, 200, 2000, 20000), "km"] + pick(["ASC"], ["DESC"]) + opt("COUNT", pick(1, 2)) + opt("WITHDIST") + opt("WITHCOORD") + opt("WITHHASH"),
    lambda: ["GEOSEARCH", key("g"), "FROMMEMBER", place(), "BYBOX", pick(400, 4000), pick(400, 4000), "km", "ASC"] + opt("WITHDIST"),
    lambda: ["GEORADIUS", key("g"), 15, 37, pick(200, 3000), "km", "ASC"] + opt("WITHDIST") + opt("COUNT", 2),
    lambda: ["GEORADIUSBYMEMBER", key("g"), place(), pick(200, 3000), "km", "DESC"] + opt("WITHDIST"),
    lambda: ["GEOSEARCHSTORE", key("g"), key("g"), "FROMLONLAT", 15, 37, "BYRADIUS", pick(200, 9000), "km", "ASC"] + opt("STOREDIST", p=0.0),
]

HLL = [
    lambda: ["PFADD", key("p")] + rep(val, 0, 5),
    lambda: ["PFADD", key("p")] + ["m%d" % R.randint(0, 5000) for _ in range(60)],
    lambda: ["PFCOUNT"] + rep(lambda: key("p"), 1, 3),
    lambda: ["PFMERGE", key("p")] + rep(lambda: key("p"), 0, 2),
]


# Access rules. The names are filled in with what both servers have.
COMMANDS, CATEGORIES, USER = {}, [], ["u0"]
KNOWN_FLAGS = {"write", "readonly", "denyoom", "admin", "pubsub", "blocking", "fast", "movablekeys", "no_auth"}


def told_by(c):
    """Every command and subcommand of a server, with how many arguments it takes. Those that do nothing by themselves are left out."""
    out = {}
    for x in c.call("COMMAND", "INFO"):
        for y in ([] if x[9] and x[0] != b"command" else [x]) + x[9]:
            out[y[0].decode()] = y[1]
    return out


def learn(ours, theirs, db, loose):
    USER[0] = "u%d" % db
    for c in (ours, theirs):
        c.call("ACL", "DELUSER", USER[0])
    a, b = told_by(ours), told_by(theirs)
    # Redis 7.0 does not count WAIT among those that block, and commands of a module are neither fast nor slow.
    COMMANDS.update({n: max(abs(a[n]), abs(b[n])) for n in sorted(set(a) & set(b)) if not (loose and n == "wait") and not n.startswith("json.")})
    CATEGORIES[:] = [x.decode() for x in ours.call("ACL", "CAT") if x in set(theirs.call("ACL", "CAT"))]
    assert len(COMMANDS) > 300 and len(CATEGORIES) >= 21, (len(COMMANDS), CATEGORIES)


def rule():
    x = R.random()
    if x < 0.5:
        return pick("+", "-") + "@" + R.choice(CATEGORIES)
    n = R.choice([c for c in COMMANDS if "|" in c] if x < 0.75 else list(COMMANDS))
    return pick("+", "-") + (n.split("|")[0] if x > 0.9 else n)


def dryrun():
    n = R.choice(list(COMMANDS))
    w = n.split("|")
    return ["ACL", "DRYRUN", USER[0], *w, *["k"] * (COMMANDS[n] - len(w))]


ACL = [lambda: ["ACL", "SETUSER", USER[0], "reset", "on", "nopass", "~*", "&*", pick("+@all", "-@all"), *rep(rule, 0, 7)]] + [dryrun] * 40 + [lambda: ["COMMAND", "INFO", R.choice(list(COMMANDS))]]


# Estimates: Bloom and cuckoo filters, count-min sketches, top-k lists, t-digests. False positives and
# all, the answers have to be those of the RedisBloom module.
def ekey(kind):
    if R.random() < 0.03:
        kind = R.choice("bcmkts")
    return "%s%d" % (kind, R.randint(0, 3))


def item():
    return "i%d" % R.randint(0, 400) if R.random() < 0.9 else R.choice(WORDS)


def few_or_many():
    return rep(item, 1, 4) if R.random() < 0.7 else rep(item, 20, 90)


def zero_to_one():
    return pick(0, 1, 0.5, 0.01, 0.99, 0.001, 0.25, "%.3f" % R.random(), "%.6f" % R.random(), "%.17g" % R.random(), -0.1, 1.1, "x", "nan", "1e-3")


def measure():
    x = R.random()
    if x < 0.5:
        return R.randint(-30, 30)
    if x < 0.95:
        return "%.4f" % R.gauss(0, 100)
    return pick("inf", "-inf", "nan", "x", "", "1e300", "-1e300", "1e-300", "1e400", "+5", " 1")


def count():
    return pick(1, 1, 1, 2, 3, 10, 1000, 0, -1, "x", 100000, 100001, 4294967295) if R.random() < 0.3 else R.randint(1, 9)


FILTERS = [
    lambda: ["BF.RESERVE", ekey("b"), pick(0.01, 0.1, 0.5, 0.001, 0.3, "0.0001", 0, 1, -1, "x", "1e-9"), pick(1, 5, 10, 100, 1000, 0, -1, "x")] + opt("EXPANSION", pick(1, 2, 3, 4, 0, -1, 32769, "x")) + opt("NONSCALING"),
    lambda: ["BF.RESERVE", ekey("b"), 0.01, 100, pick("NONSCALING", "EXPANSION", "foo", "nonscaling")] + opt(pick(2, "x", "EXPANSION")),
    lambda: ["BF.ADD", ekey("b"), item()],
    lambda: ["BF.MADD", ekey("b")] + few_or_many(),
    lambda: ["BF.INSERT", ekey("b")] + opt("CAPACITY", pick(1, 10, 100, 0, -1, "x")) + opt("ERROR", pick(0.01, 0.1, 0.3, 0, 1, "x")) + opt("EXPANSION", pick(1, 2, 4, 0, "x")) + opt("NOCREATE", p=0.15) + opt("NONSCALING", p=0.15) + ["ITEMS"] + few_or_many(),
    lambda: ["BF.INSERT", ekey("b"), pick("ITEMS", "foo", "NOCREATE")] + rep(item, 0, 2),
    lambda: ["BF.EXISTS", ekey("b"), item()],
    lambda: ["BF.MEXISTS", ekey("b")] + few_or_many(),
    lambda: ["BF.INFO", ekey("b")] + opt(pick("CAPACITY", "SIZE", "FILTERS", "ITEMS", "EXPANSION", "items", "foo")),
    lambda: ["BF.CARD", ekey("b")],
    lambda: ["BF.DEBUG", ekey("b")],
    lambda: ["BF.SCANDUMP", ekey("b"), pick(0, 1, 0, 1, 2, 30, -1, "x")],
    lambda: ["CF.RESERVE", ekey("c"), pick(1, 4, 8, 16, 100, 1000, 0, -1, "x")] + opt("BUCKETSIZE", pick(1, 2, 4, 8, 0, 256, "x")) + opt("MAXITERATIONS", pick(1, 20, 500, 0, "x")) + opt("EXPANSION", pick(0, 1, 2, 3, 4, "x", 40000)) + opt("foo", p=0.05),
    lambda: ["CF.ADD", ekey("c"), item()],
    lambda: ["CF.ADDNX", ekey("c"), item()],
    lambda: [pick("CF.INSERT", "CF.INSERTNX"), ekey("c")] + opt("CAPACITY", pick(4, 8, 64, 1000, 1, 0, "x")) + opt("NOCREATE", p=0.15) + ["ITEMS"] + few_or_many(),
    lambda: ["CF.INSERT", ekey("c"), pick("ITEMS", "foo", "NOCREATE")] + rep(item, 0, 2),
    lambda: ["CF.DEL", ekey("c"), item()],
    lambda: ["CF.DEL", ekey("c"), item()],
    lambda: ["CF.EXISTS", ekey("c"), item()],
    lambda: ["CF.MEXISTS", ekey("c")] + few_or_many(),
    lambda: ["CF.COUNT", ekey("c"), item()],
    lambda: ["CF.INFO", ekey("c")],
    lambda: ["CF.DEBUG", ekey("c")],
    lambda: ["CF.COMPACT", ekey("c")] if R.random() < 0.3 else ["CF.INFO", ekey("c")],
    lambda: ["CF.SCANDUMP", ekey("c"), pick(0, 1, 0, 1, 2, 30, -1, "x")],
    lambda: ["DEL", ekey("b"), ekey("c")] if R.random() < 0.3 else ["TYPE", ekey(pick("b", "c"))],
    lambda: ["SET", ekey("s"), "x"],
]

SKETCHES = [
    lambda: ["CMS.INITBYDIM", ekey("m"), pick(5, 10, 100, 100, 100, 0, -1, "x"), pick(1, 3, 3, 3, 0, -1, "x")] + opt(pick(4, 8, 1, "x")),
    lambda: ["CMS.INITBYPROB", ekey("m"), pick(0.1, 0.01, 0.5, 0, 1, "x"), pick(0.1, 0.01, 0.5, 0, 1, "x")],
    lambda: ["CMS.INCRBY", ekey("m")] + pairs(item, count, 1, 4),
    lambda: ["CMS.INCRBY", ekey("m")] + pairs(item, lambda: R.randint(1, 50), 1, 30),
    lambda: ["CMS.INCRBY", ekey("m"), item(), pick(9223372036854775807, 4294967290, 4611686018427387904, 1)] + opt(item()),
    lambda: ["CMS.QUERY", ekey("m")] + few_or_many(),
    lambda: ["CMS.INFO", ekey("m")],
    lambda: (lambda n: ["CMS.MERGE", ekey("m"), pick(n, n, n, n, n + 1, 0, -1, "x")] + [ekey("m") for _ in range(n)] + opt("WEIGHTS", *[pick(1, 2, 3, -1, 0, "x", 1000000) for _ in range(n)]) + opt("foo", p=0.05))(R.randint(1, 3)),
    lambda: ["TOPK.RESERVE", ekey("k"), pick(1, 3, 5, 10, 0, -1, "x")] + pick([], [pick(8, 20, 50, 0, "x"), pick(1, 3, 7, 0, "x"), pick(0.9, 0.5, 1, 0.99, 0, 1.1, "x")], [5]),
    lambda: ["TOPK._ADD_SEEDED", ekey("k"), pick(R.randint(0, 1 << 62), R.randint(0, 1 << 62), 5, 0, -1, "x")] + few_or_many(),
    lambda: ["TOPK._INCRBY_SEEDED", ekey("k"), R.randint(0, 1 << 62)] + pairs(item, count, 1, 6),
    lambda: ["TOPK._INCRBY_SEEDED", ekey("k"), R.randint(0, 1 << 62)] + pairs(item, lambda: R.randint(1, 300), 1, 20),
    lambda: ["TOPK.QUERY", ekey("k")] + few_or_many(),
    lambda: ["TOPK.COUNT", ekey("k")] + few_or_many(),
    lambda: ["TOPK.LIST", ekey("k")] + pick([], ["WITHCOUNT"], ["withcount"], ["WITH"], [""], ["foo"], ["WITHCOUNTS"]),
    lambda: ["TOPK.INFO", ekey("k")],
    lambda: ["DEL", ekey("m"), ekey("k"), ekey("t")] if R.random() < 0.3 else ["TYPE", ekey(pick("m", "k", "t"))],
    lambda: ["SET", ekey("s"), "x"],
]

DIGESTS = [
    lambda: ["TDIGEST.CREATE", ekey("t")] + pick([], [], ["COMPRESSION", pick(1, 5, 10, 20, 50, 100, 1000, 0, -1, "x")], ["foo", 5], ["COMPRESSION"], [5, "COMPRESSION"]),
    lambda: ["TDIGEST.CREATE", ekey("t"), "COMPRESSION", R.randint(1, 30)],
    lambda: ["TDIGEST.ADD", ekey("t")] + rep(measure, 1, 4),
    lambda: ["TDIGEST.ADD", ekey("t")] + rep(lambda: "%.3f" % R.gauss(0, 50), 10, 400),
    lambda: ["TDIGEST.ADD", ekey("t")] + rep(lambda: R.randint(0, 40), 10, 200),
    lambda: ["TDIGEST.RESET", ekey("t")] if R.random() < 0.2 else ["TDIGEST.INFO", ekey("t")],
    lambda: (lambda n: ["TDIGEST.MERGE", ekey("t"), pick(n, n, n, n, n, n, n + 1, 0, -1, "x")] + [ekey("t") for _ in range(n)] + opt("COMPRESSION", pick(5, 100, 30, 0, "x")) + opt("OVERRIDE") + opt("foo", p=0.05))(R.randint(1, 3)),
    lambda: [pick("TDIGEST.MIN", "TDIGEST.MAX", "TDIGEST.INFO"), ekey("t")],
    lambda: ["TDIGEST.QUANTILE", ekey("t")] + rep(zero_to_one, 1, 4),
    lambda: ["TDIGEST.QUANTILE", ekey("t")] + sorted(rep(lambda: "%.4f" % R.random(), 3, 20)),
    lambda: ["TDIGEST.CDF", ekey("t")] + rep(measure, 1, 5),
    lambda: [pick("TDIGEST.RANK", "TDIGEST.REVRANK"), ekey("t")] + rep(measure, 1, 5),
    lambda: [pick("TDIGEST.BYRANK", "TDIGEST.BYREVRANK"), ekey("t")] + rep(lambda: pick(0, 1, 2, 5, R.randint(0, 2000), R.randint(0, 200), -1, "x"), 1, 5),
    lambda: ["TDIGEST.TRIMMED_MEAN", ekey("t"), zero_to_one(), zero_to_one()],
    lambda: ["TDIGEST.TRIMMED_MEAN", ekey("t"), pick(0, 0.1, 0.4), pick(0.5, 0.9, 1)],
    lambda: ["DEL", ekey("t")] if R.random() < 0.2 else ["TYPE", ekey("t")],
    lambda: ["SET", ekey("s"), "x"],
]
# Regular expressions: mostly right ones, some broken by a change of one character.
LETTERS = list("abcABk1_ -.\n\r\t") + ["\u00e9", "\u00c9", "\u00df", "\u212a", "\u017f", "\u03c3", "\u03a3", "\u03c2", "\u0661", "\u6f22", "\U0001f600", "\u2028", "\u00a0", "\u0301"]
SPECIAL = "\\.+*?()|[]{}^$#&-~"
CLASSES = ["alnum", "alpha", "ascii", "blank", "cntrl", "digit", "graph", "lower", "print", "punct", "space", "upper", "word", "xdigit"]
ESCAPES = [r"\d", r"\D", r"\w", r"\W", r"\s", r"\S", r"\pL", r"\PL", r"\p{Lu}", r"\p{Greek}", r"\p{sc=Latin}", r"\p{gc!=Ll}", r"\pN", r"\n", r"\r", r"\t", r"\x41", r"\x{e9}", r"\u00E9", r"\-", r"\.", r"\/"]


def letter():
    c = R.choice(LETTERS)
    return "\\" + c if c in SPECIAL else c


def in_class(deep):
    x = R.random()
    if x < 0.45:
        return letter()
    if x < 0.65:
        return R.choice(["a-c", "A-Z", "a-z", "0-9", " -~", "\u00c0-\u00ff", "b-a", "\\t-\\r"])
    if x < 0.8:
        return R.choice(ESCAPES)
    if x < 0.88:
        return "[:%s%s:]" % (opt("^", p=0.3) and "^", R.choice(CLASSES))
    if x < 0.93:
        return R.choice(["-", "&&", "--", "~~", "^", "&", "~", "["])
    return a_class(deep + 1) if deep < 3 else "a"


def a_class(deep=0):
    v = [in_class(deep) for _ in range(R.randint(1, 4))]
    if R.random() < 0.25:
        v.insert(R.randint(0, len(v)), R.choice(["&&", "--", "~~"]))
    return "[" + pick("", "", "", "^", "]", "-", "^-") + "".join(v) + "]"


def flags():
    f = R.sample("imsUuxR", R.randint(1, 2))
    return "".join(f) if R.random() < 0.6 else pick("", "i") + "-" + R.choice("msuxR")


def pattern(deep=0):
    x = R.random()
    if deep > 3 or x < 0.35:
        return letter()
    if x < 0.45:
        return R.choice(ESCAPES)
    if x < 0.55:
        return a_class()
    if x < 0.62:
        return R.choice([r"\b", r"\B", "^", "$", ".", r"\A", r"\z", r"\<", r"\>", r"\b{start}", r"\b{end-half}", "(?m:^)", "(?mR:$)", "(?mR:^)", r"(?-u:\b)", r"(?s:.)"])
    if x < 0.72:
        return pattern(deep + 1) + R.choice(["*", "+", "?", "*?", "{2}", "{0,2}", "{1,}", "{2,3}?", "{0}", "{,2}", "**", "{ 1 , 2 }"])
    if x < 0.82:
        return "(" + pick("", "", "?:", "?P<n>", "?<m>", "?%s:" % flags()) + pattern(deep + 1) + ")"
    if x < 0.87:
        return "(?%s)" % flags() + pattern(deep + 1)
    if x < 0.93:
        return pattern(deep + 1) + "|" + pattern(deep + 1)
    return pattern(deep + 1) + pattern(deep + 1) + pattern(deep + 1)


def expression():
    p = pattern()
    if R.random() < 0.1 and p:
        i = R.randrange(len(p))
        p = p[:i] + R.choice(["", *SPECIAL, "\\x", "(?i)", ","]) + p[i + 1:]
    # RedisJSON loses spaces that a string in a path begins with.
    return '"%s"' % p.lstrip(" ").replace("\\", "\\\\").replace('"', '\\"')


def value():
    x = R.random()
    if x < 0.7:
        return "".join(R.choice(LETTERS) for _ in range(R.randint(0, 6)))
    return R.choice([None, True, False, 0, 1, 2.5, -3, "a", "b", [], {}, [1, "a"], {"a": 1}])


def side():
    return R.choice(["@", "@.a", "@.b", "@[*]", "$[0]", "$[*].a", "1", "2.5", '"a"', "null", "true", "false"])


def test():
    x = R.random()
    if x < 0.5:
        return "@ =~ " + expression()
    if x < 0.7:
        return side() + R.choice(["==", "!=", "<", "<=", ">", ">=", "=~"]) + side()
    if x < 0.8:
        return "!(%s)" % test()
    return "%s %s %s" % (test(), pick("&&", "||"), test())


def documents():
    return json.dumps([value() if R.random() < 0.8 else {"a": value(), "b": [value(), value()]} for _ in range(12)])


PATTERNS = [lambda: ["JSON.SET", "j%d" % R.randint(0, 4), "$", documents()]] + [lambda: ["JSON.GET", "j%d" % R.randint(0, 4), "$[?(%s)]" % test()]] * 12


# Lua programs in which coroutines, pcall, errors and functions that call back are thrown together. `say` notes what
# happens, `go` continues whatever `c` has, and `tick` ends what would go on for ever or nest metamethods deeper than 64,
# which only real Lua does. An error that is a table never gets out: Redis 7.0 does not survive that.
OPENING = """local out, said, n, a, b, c = {}, 0, 0, 1, 'b', {}
local function tick() n = n + 1 if n > 55 then error('enough', 0) end end
local function text(v) local t = type(v) return (t == 'thread' or t == 'function') and t or t == 'table' and 'table '..type(rawget(v, 1))..tostring(rawget(v, 'err')) or tostring(v) end
local function say(...) said = said + 1 if said > 150 then return end for i = 1, select('#', ...) do out[#out + 1] = text((select(i, ...))) end out[#out + 1] = '|' end
local function go(f, ...) if type(f) == 'thread' then return coroutine.resume(f, ...) end return f(...) end
local obj = setmetatable({}, {__index = function(t, k) return k end, __add = function(x, y) return type(x)..type(y) end, __call = function(t, ...) return ... end})
"""


def lua_value(dots, deep=0):
    x = R.random()
    if x < 0.35:
        return pick("1", "2", "-3.5", "'s'", "nil", "true", "false", "'7'")
    if x < 0.55:
        return pick("a", "b", "n", "text(a)", routine())
    if x < 0.68 and dots:
        return pick("...", "(...)", "select('#', ...)")
    if x < 0.8:
        return "coroutine.yield(%s)" % lua_values(dots, deep + 1) if deep < 2 else "a"
    if x < 0.85:
        return pick("coroutine.running()", "type(coroutine.running())", "type(%s)" % routine())
    if x < 0.9:
        return "{%s}" % lua_value(dots, deep + 1) if deep < 2 else "b"
    if x < 0.95:
        return pick("redis.call('incr', 'n')", "redis.pcall('get', 'n', 1)", "#redis.call('time')", "obj.key", "obj + 1", "obj(2, 3)")
    return pick("redis.call('no', 1)", "a + 1", "b .. 'x'", "missing", "a.x.y", "coroutine.status(%s)" % routine(), "a < b", "#a")


def lua_values(dots, deep=0):
    return ", ".join(lua_value(dots, deep) for _ in range(R.randint(0, 3)))


def lua_call(*parts):
    return "%s(%s)" % (parts[0], ", ".join(x for x in parts[1:] if x))


def routine():
    return "c[%d]" % R.randint(1, 3)


def lua_function(deep):
    names = pick("...", "...", "a", "b, ...")
    return "function(%s) tick()\n%s end" % (names, lua_block("..." in names, deep + 1))


def lua_statement(dots, deep):
    x = R.random()
    v = lambda: lua_values(dots)
    if deep < 3:
        if x < 0.16:
            return "%s = %s" % (routine(), lua_call(pick("coroutine.create", "coroutine.wrap"), lua_function(deep)))
        if x < 0.22:
            return "say(%s)" % lua_call("pcall", lua_function(deep), v())
        if x < 0.27:
            return "for i = 1, %d do tick()\n%s end" % (R.randint(1, 4), lua_block(dots, deep + 1))
        if x < 0.31:
            return "for x, y in %s do tick() say(x, y)\n%s end" % (pick("coroutine.wrap(%s)" % lua_function(deep), lua_function(deep), routine()), lua_block(dots, deep + 1))
        if x < 0.35:
            return "if %s then\n%s else\n%s end" % (lua_value(dots), lua_block(dots, deep + 1), lua_block(dots, deep + 1))
        if x < 0.38:
            return "say(string.gsub('xyz', '%s', %s))" % (pick(".", "y"), pick("coroutine.wrap(%s)" % lua_function(deep), lua_function(deep), routine()))
        if x < 0.41:
            wrapped = "coroutine.wrap(%s)" % lua_function(deep)
            return "obj = setmetatable({}, {__index = %s, __add = %s, __call = %s})" % (pick(wrapped, lua_function(deep)), lua_function(deep), pick(wrapped, "coroutine.yield", lua_function(deep)))
        if x < 0.44:
            return "local f f = %s say(%s)" % (lua_function(deep), lua_call("f", v()))
        if x < 0.46:
            # No errors in the second one: it would be called again with them, about 200 times in real Lua.
            return "say(xpcall(%s, %s))" % (lua_function(deep), pick("coroutine.running", "function(e, ...) say('handler', e, ...) return e, 2 end"))
        if x < 0.48:
            return "say(%s)" % lua_call("go", "coroutine.create(%s)" % lua_function(deep), v())
    if x < 0.66:
        return "if %s then say(%s) end" % (lambda c: (c, lua_call("go", c, v())))(routine())
    if x < 0.7:
        return "say(%s)" % lua_call(pick("coroutine.resume", "coroutine.status", routine()), routine(), v())
    if x < 0.74:
        if R.random() < 0.2:
            return "say(pcall(error, (%s)%s))" % (lua_value(dots), pick("", ", 0", ", 1", ", 2", ", 'x'"))
        return "say(%s)" % lua_call("pcall", pick(routine(), "coroutine.resume", "coroutine.yield", "coroutine.wrap", "coroutine.status"), v())
    if x < 0.84:
        return "say('yield', coroutine.yield(%s))" % v()
    if x < 0.9:
        return "%s = %s" % (pick("a", "b"), lua_value(dots))
    if x < 0.92:
        return "error(%s)" % pick(lua_value(dots), "'bad'", "'bad', 0", "'bad', 2", "{'t'}")
    if x < 0.94:
        return "say(assert(loadstring(%s%s))(%s))" % (pick("'coroutine.yield(...) return 5, ...'", "'error((...))'", "'return ...'", "'local x = ... return x.y.z'", "'x ='"), pick("", ", '=text'"), v())
    return "say(%s)" % v()


def lua_block(dots, deep):
    lines = [lua_statement(dots, deep) for _ in range(R.randint(1, 3))]
    if R.random() < 0.5:
        lines.append("return " + pick(lua_values(dots), "coroutine.yield(%s)" % lua_values(dots), lua_call("go", routine(), lua_values(dots))))
    return "\n".join(lines)


def program():
    """The main part is a coroutine itself, so it can yield, too. An error ends it, and the next part has its turn."""
    parts = []
    for i in range(R.randint(1, 4)):
        body = "\n".join(lua_statement(True, 0) for _ in range(R.randint(2, 6)))
        parts.append("local main = coroutine.create(function(...)\n%s end)\nfor i = 1, 9 do say('main', i, coroutine.resume(main, i, 'in')) if coroutine.status(main) == 'dead' then break end end\n" % body)
    first = "".join("c[%d] = %s\n" % (i, lua_call(pick("coroutine.create", "coroutine.wrap"), lua_function(1))) for i in (1, 2, 3) if R.random() < 0.7)
    return OPENING + first + "".join(parts) + pick("", "", "local ok, e = pcall(function() return %s end) if type(e) == 'string' then error(e, 0) end\n" % lua_value(False)) + "return out"


LUA = [lambda: ["DEL", "n"], lambda: ["EVAL", program(), 0]]

# In real Lua these two are the same here: it compares only the third letter of their names.
UNEQUAL = re.compile(rb"compare (two (thread|string) values|thread with string|string with thread)")


def lua_reply(r):
    if isinstance(r, list):
        r = [lua_reply(x) for x in r]
        # When pcall catches a table that is no error of theirs, Redis and Valkey add one more value: a nil, mostly.
        return [x for i, x in enumerate(r) if not (x != b"|" and i > 1 and r[i - 2] == b"false" and bytes(r[i - 1]).startswith(b"table "))]
    if isinstance(r, Err):
        return ["error", re.sub(rb" script: .*", b"", lua_reply(str(r).encode())).replace(b"Redis command", b"command")]
    if not isinstance(r, bytes):
        return r
    r = re.sub(rb"(table|function|thread): (0x\w+|<opaque>)|unknown error", lambda m: m[1] or b"table", r)
    r = re.sub(rb"to '[^']*' \(", b"to '?' (", UNEQUAL.sub(b"compare", r))
    return r.replace(b"Redis command", b"command")


# ---- time series ----
#
# What the module does not do well is kept out, so that all other differences show:
# - A sample can spoil a chunk if the series has got one from a rule that is newer than what TS.GET says. So each
#   source has targets of its own, with fixed spans, that nothing else writes to, and goes together with them.
# - An upsert into a chunk with one sample that once was larger loses that sample. So where samples are deleted
#   (a4, a5 and their targets), no small chunks.
# - RENAME over a series that is there: it goes on finding the new one by the labels of the old.
# - A rule to a series that is gone still stands in the way of TS.DEL, until TS.INFO cleans up.
# - The mean of a bucket with nothing but NaN, while it is open, is some number or other.
# - Backwards with LATEST, and no bucket open: AGGREGATION and FILTER_BY_TS find nothing at all.
NOW = [0]
SPANS = 1, 10, 5, 20, 10, 25, 50, 7, 100, 1000, 20, 100


def tick():
    """Mostly times that go on, so that rules have something to do."""
    if R.random() < 0.75:
        NOW[0] += pick(0, 1, 2, 5, 10, 10, 30, 100)
        return NOW[0]
    return past()


def past(): return max(0, NOW[0] - R.randint(0, pick(5, 50, 500, 5000)))
def tkey(): return "a%d" % R.randint(0, 5) if R.random() < 0.97 else ekey("s")
def tkey_of(n): return "r%d" % (n + pick(0, 6))
def akey(): return pick(tkey, tkey, lambda: "r%d" % R.randint(0, 11), lambda: "c%d" % R.randint(0, 1))()
def reading(k): return pick("%.1f" % R.uniform(-50, 50), "%.3f" % R.gauss(20, 3), R.randint(-5, 5), R.randint(0, 1000), 0, 5 if k in ("a0", "a1") else "nan", "1e300", "0.1", "x" if R.random() < 0.1 else 7)
def sample(k=None): k = k or tkey(); return [k, tick(), reading(k)]
def how(): return pick("avg", "sum", "min", "max", "range", "count", "first", "last", "std.p", "std.s", "var.p", "var.s", "twa", "countnan", "countall", "AVG", "foo" if R.random() < 0.1 else "twa")
def hows(): return ",".join(rep(how, 1, pick(1, 1, 1, 3)))
def span(): return pick(1, 2, 5, 10, 10, 25, 50, 100, 1000, 0 if R.random() < 0.1 else 20, "x" if R.random() < 0.1 else 20)
def label(): return pick("room", "kind", "unit")
def labels(): return pick(["LABELS"] + pairs(label, lambda: pick("a", "b", "c", "1"), 0, 3), ["LABELS", "room", pick("a", "b"), "kind", pick("a", "b")], [])
def twice(): return pick("block", "FIRST", "last", "MIN", "max", "sum", "foo" if R.random() < 0.1 else "last")


def making(k):
    size = opt("CHUNK_SIZE", pick(48, 64, 128, 4096, 50 if R.random() < 0.1 else 48)) if k in ("a0", "a1", "a2", "a3", "r0", "r1", "r2", "r3") else []
    return (opt("RETENTION", pick(0, 100, 1000, 5000, -1 if R.random() < 0.1 else 300), p=0.2) + size + opt("ENCODING", pick("COMPRESSED", "uncompressed", "x" if R.random() < 0.1 else "UNCOMPRESSED"), p=0.3)
            + opt("DUPLICATE_POLICY", twice()) + opt("IGNORE", pick(0, 5, 20), pick(0, 1, 2.5), p=0.1) + labels())


def a_rule():
    n = R.randint(0, 5)
    k = tkey_of(n)
    return ["TS.CREATERULE", "a%d" % n, k, "AGGREGATION", how() if n < 2 else pick("sum", "min", "MAX", "range", "count", "first", "last", "std.s", "var.p", "twa", "twa", "countnan", "countall"), SPANS[int(k[1:])]] + ([3] if n % 3 == 1 else [])


def reach(): return [pick("-", past(), past(), past(), 0), pick("+", "+", past(), NOW[0], NOW[0] + 50)] if R.random() < 0.97 else [pick("x", -1, "+", "(5"), pick("x", -1, "-", "*")]


def sums(many=1):
    if R.random() < 0.35: return []
    return (opt("ALIGN", pick("-", "+", "start", "end", 0, 3, 7, "x" if R.random() < 0.1 else 1000)) + ["AGGREGATION"] + rep(hows, many, many) + [span()] + opt("BUCKETTIMESTAMP", pick("-", "+", "~", "start", "mid", "end", "x" if R.random() < 0.1 else "~"))
            + opt("EMPTY", p=0.4))


def wants():
    return (opt("LATEST") + opt("FILTER_BY_TS", *rep(past, 1, 6), p=0.1) + opt("FILTER_BY_VALUE", pick(-10, 0, "x" if R.random() < 0.1 else 0), pick(5, 100, 1000), p=0.1)
            + opt("COUNT", pick(1, 2, 5, 100, 0 if R.random() < 0.1 else 3, "x" if R.random() < 0.1 else 3), p=0.2))


def which(): return label() + pick("=", "=", "=", "!=") + pick("a", "b", "c", "(a,b)", "(a,b,c)", "", "(", "()") if R.random() < 0.97 else pick("room", "=", "room=(a", "", "=a")
def filt(): return ["FILTER"] + pick([], [pick("room=a", "room=(a,b)", "kind=(a,b,c)")], [pick("room=(a,b)", "room=b")]) + rep(which, pick(0, 1), 1)
def shown(): return pick([], ["WITHLABELS"], ["SELECTED_LABELS"] + rep(lambda: pick("room", "kind", "ROOM", "none"), 1, 2))
def grouped(): return opt("GROUPBY", pick("room", "kind", "none"), "REDUCE", how())


def ranges(name, *q):
    """A range command, forwards or backwards."""
    c = [pick(name, name.replace("RANGE", "REVRANGE"))] + sum(q, [])
    if "REV" in c[0] and "LATEST" in c and ("AGGREGATION" in c or "FILTER_BY_TS" in c): c.remove("LATEST")
    return c


def columns():
    n = R.randint(1, 3)
    return ranges("TS.NRANGE", [n if R.random() < 0.9 else pick(0, "x", 9)] + rep(akey, n, n), reach(), wants(), sums(n))


SERIES = [
    lambda: (lambda k: ["TS.CREATE", k] + making(k))(akey()),
    lambda: ["TS.ALTER", akey()] + making("") + opt("CHUNK_SIZE", 4096, p=0.1),
    lambda: (lambda k: ["TS.ADD"] + sample(k) + opt("ON_DUPLICATE", twice(), p=0.4) + making(k))(tkey()),
    lambda: ["TS.ADD"] + sample() + opt("ON_DUPLICATE", twice(), p=0.4),
    lambda: ["TS.ADD"] + sample(),
    lambda: ["TS.ADD"] + sample(),
    lambda: ["TS.ADD", tkey(), pick("x", "-1", "1.5", "", tick()), 1],
    lambda: ["TS.MADD"] + sum(rep(sample, 1, 5), []),
    lambda: ["TS.MADD"] + sum(rep(lambda k=tkey(): sample(k), 2, 30), []) + opt("x", p=0.02),
    lambda: (lambda k: [pick("TS.INCRBY", "TS.DECRBY"), k, pick(1, 2.5, -3, "x" if R.random() < 0.1 else 5), "TIMESTAMP", tick()] + pick([], [], making(k)))(tkey()),
    lambda: ["TS.DEL", pick("a4", "a5", "a5", "r4", "r5", "r10", "r11", "none"), *(lambda x: pick([x, x + R.randint(0, 300)], [x, x], reach()))(past())],
    a_rule, a_rule,
    lambda: ["TS.CREATERULE", *pick(["a0", "a0"], ["a0", "none"], ["none", "r0"], ["r0", "r1"], ["s0", "r1"]), "AGGREGATION", how(), span()] + opt(pick(0, "x")),
    lambda: (lambda n: ["TS.DELETERULE", "a%d" % n, tkey_of(n)])(R.randint(0, 5)) if R.random() < 0.5 else ["TS.DELETERULE", tkey(), tkey()],
    lambda: ["TS.GET", akey()] + opt("LATEST"),
    lambda: ["TS.INFO", akey()] + opt("DEBUG"),
    lambda: ranges("TS.RANGE", [akey()], reach(), wants(), sums()),
    lambda: ranges("TS.RANGE", [akey(), "-", "+"], wants(), sums()),
    lambda: ranges("TS.MRANGE", reach(), wants(), shown(), opt("EXCLUDEEMPTY", p=0.2), sums(), filt(), grouped()),
    lambda: ranges("TS.MRANGE", ["-", "+"], wants(), shown(), sums(), ["FILTER", pick("room=(a,b)", "kind=(a,b)")], grouped()),
    columns,
    lambda: ["TS.MGET"] + opt("LATEST") + shown() + filt(),
    lambda: ["TS.QUERYINDEX"] + filt()[1:],
    lambda: ["TS.QUERYLABELS"] + pick(["LABELS"], ["VALUES", label()], ["values"], ["x"]) + pick([], filt(), ["x"]),
    lambda: ["TS.READ", akey(), pick(past(), past(), "-", "+", "$", "x")] + opt("MAX_COUNT", pick(1, 5, 0, "x"), p=0.4),
    lambda: pick(["RENAMENX", pick("a0", "a1", "a2", "a3", "r0", "r1"), "c%d" % R.randint(0, 1)], ["COPY", akey(), "c%d" % R.randint(0, 1)], ["TYPE", akey()], ["OBJECT", "ENCODING", akey()], ["EXISTS", akey()]),
    lambda: pick(["DEL", "c%d" % R.randint(0, 1)], ["SET", ekey("s"), "x"], (lambda n: ["DEL", "a%d" % n, "r%d" % n, "r%d" % (n + 6)])(R.randint(0, 5))),
    lambda: ["CONFIG", "SET", *pick(["ts-duplicate-policy", pick("block", "last", "max")], ["ts-retention-policy", pick(0, 0, 1000)], ["ts-ignore-max-time-diff", pick(0, 5)], ["ts-ignore-max-val-diff", pick(0, 1)],
                                    ["ts-compaction-policy", pick("", "", "", "sum:10m:0m", "max:50m:1s:5m;twa:20m:0m", "x")])] if R.random() < 0.2 else ["FLUSHDB"] if R.random() < 0.05 else ["TS.GET", akey()],
]


def in_multi():
    return ["MULTI"], [f() for f in rep(lambda: R.choice(R.choice(FAMILIES)), 1, 4)]


# What came with the latest versions: the family, what the command is called, the words that its
# COMMAND DOCS has to have, and how it is used. Only what both servers know is compared.
SUMS = []


def digest():
    return R.choice(SUMS) if R.random() < 0.9 else pick("x", "0123456789abcdef", "0123456789ABCDEF", "")


def cond():
    return pick(["IFEQ", val()], ["IFNE", val()], ["IFDEQ", digest()], ["IFDNE", digest()])


def few():
    """A number of things that is sometimes not right."""
    return pick(0, -1, "x", 100) if R.random() < 0.05 else None


def counted(xs, each=1):
    n = few()
    return [len(xs) // each if n is None else n] + xs


def until():
    return pick([], [], ["EX", 100], ["PX", 100000], ["PERSIST"], ["EX", 0], ["EXAT", 4102444800], ["EX", "x"])


def fields(f, each=1):
    return ["FIELDS"] + counted(f, each)


def hexpire():
    a, b = pick([], [], ["NX"], ["XX"], ["GT"], ["LT"]), fields(rep(field, 1, 3))
    c, x = pick(("HEXPIRE", (100, 200, 0)), ("HPEXPIRE", (100000, 200000)), ("HEXPIREAT", (4102444800, 1)), ("HPEXPIREAT", (4102444800000, 4102444900000)))
    # Which of two is later is not left to the millisecond in which they arrived.
    if a in (["GT"], ["LT"]) and x[0] < 10**9:
        a = []
    return [c, key("h"), R.choice(x)] + a + b


def refs():
    return pick([], ["KEEPREF"], ["DELREF"], ["ACKED"], ["ACKED"])


def group():
    return pick("g1", "g2")


def mover():
    """Producers send to keys of their own: the IDs there come from the clock."""
    return "i%d" % R.randint(0, 2)


def zfew():
    return opt("COUNT", pick(1, 2, 3, 0, "x"), p=0.5)


CORNERS = [(0, 0), (20, 0), (20, 45), (0, 60), (-80, 60), (-80, 30), (160, -40), (150, -30), (14, 38), (15, 39), (13, 37), (16, 37)]


def polygon():
    v = [x for _ in range(R.randint(2, 6)) for x in R.choice(CORNERS)]
    return ["BYPOLYGON"] + counted(v, 2)


def jkey():
    return "j%d" % R.randint(0, 3)


def jpath():
    return pick("$", "$.a", "$.b", "$.c", "$..a", "$.c[0]", "$.c[*]", "$.*", ".", ".a", ".b", ".c", ".c[1]", "a", "$.nope", ".nope")


def jput():
    """Never what is in an array, see below."""
    return pick("$", "$.a", "$.b", ".c", "a", ".nope.x", "$.c[7]", "$..nope", "$.nope[0]", ".nope.*")


def jval(deep=2):
    if deep and R.random() < 0.5:
        if R.random() < 0.5:
            # Never only numbers: Redis 8.12.2 keeps those in another way, and crashes when something else gets in.
            return "[" + ",".join(['"s"'] + [jval(deep - 1) for _ in range(R.randint(0, 2))]) + "]"
        return "{" + ",".join('"%s":%s' % (k, jval(deep - 1)) for k in R.sample("abcd", R.randint(0, 3))) + "}"
    return pick("1", "-3", "0", "2.5", "-0.25", "null", "true", "false", '"x"', '"hello"', '""', str(R.choice([2**53 + 1, 2**63, 2**64 - 1, 2**64, 0.00002, 0.0000012, 1e15, 123456789012345.6, 1e16, 1.5e17])))


def jnum(op, path):
    """Too large a number only for one place: with several, theirs changes some of them and then says no."""
    return [op, jkey(), path, pick(2**62, 2**63) if R.random() < 0.1 and "*" not in path and ".." not in path else pick(1, 2, 3, -1, 0, 0.5, -2, 10)]


JSON = [
    lambda: ["JSON.SET", jkey(), "$", jval(3)],
    lambda: ["JSON.SET", jkey(), jput(), jval()] + opt(pick("NX", "XX")) + opt("FORMAT", pick("STRING", "JSON"), p=0.1),
    lambda: ["JSON.MERGE", jkey(), pick("$", "$.a", "$.c"), jval().replace("null", "true")],  # to them null is a value here, to us it removes
    lambda: ["JSON.GET", jkey()] + pick([], [jpath()], [jpath(), "$.b"]),
    lambda: ["JSON.TYPE", jkey(), jpath()],
    lambda: ["JSON.RESP", jkey()] + pick([], [jpath()], [jpath()]),
    lambda: ["JSON.RESP", jkey(), jpath()],
    lambda: jnum("JSON.NUMINCRBY", jpath()),
    lambda: jnum("JSON.NUMMULTBY", jpath()),
    # One number at a time: when one of several has no result, theirs has changed the others by then.
    lambda: jnum("JSON.NUMPOWBY", pick("$", "$.a", "$.b", ".b", ".c[1]", "$.c[1]", "$.nope")),
    lambda: ["JSON.ARRAPPEND", jkey(), jpath()] + rep(jval, 1, 2),
    lambda: ["JSON.ARRLEN", jkey(), jpath()],
    lambda: ["JSON.OBJLEN", jkey(), jpath()],
    lambda: ["JSON.STRLEN", jkey(), jpath()],
    lambda: ["JSON.OBJKEYS", jkey(), jpath()],
    lambda: ["JSON.TOGGLE", jkey(), jpath()],
    lambda: ["JSON.DEL", jkey(), "$"] if R.random() < 0.3 else ["JSON.GET", jkey(), "$"],
    lambda: ["JSON.STRAPPEND", jkey(), jpath(), '"z"'],
    lambda: ["JSON.DEBUG", "MEMORY", jkey()] + pick([], [jpath()]),
]


def vkey():
    """Those with an even number have three dimensions, the others two. Few elements, so that both search all of them."""
    return "v%d" % R.randint(0, 3)


def vector(k):
    n = 2 + (int(k[1]) + 1) % 2 if R.random() < 0.97 else pick(1, 4)
    v = [pick(0, 1, -1, 0.5, 2, -0.25, 3, round(R.gauss(0, 1), 3)) for _ in range(n)]
    if R.random() < 0.3: return ["FP32", struct.pack("<%df" % n, *v)]
    return ["VALUES", n if R.random() < 0.97 else pick(0, -1, "x"), *v]


def velem():
    return "m%d" % R.randint(0, 9)


def attr():
    return pick('{"n":%d}' % R.randint(0, 5), '{"n":%d,"t":"%s"}' % (R.randint(0, 5), pick("a", "b", "long text")), '{"t":["a",%d],"b":true}' % R.randint(0, 3), "{}", "", "nonsense")


def vfilter():
    one = lambda: pick(".n > %d" % R.randint(0, 5), ".n == 2", ".n != 3", '.t == "a"', "'a' in .t", ".n in [1, 2, 3]", ".b", "not .b", ".n * 2 + 1 >= 5", ".n % 2 == 0", ".n ** 2 < 10", "(.n - 1) / 2 <= 1", ".n >", "(.n", "1", "0", "")
    return one() if R.random() < 0.7 else one() + pick(" and ", " or ", " && ", " || ") + one()


def vadd():
    k = vkey()
    # What is said nowhere means what the set has here, and what a new one would have there. An empty attribute is none here.
    kind = pick([], ["Q8"]) if k == "v0" else [["NOQUANT", "BIN", "Q8"][int(k[1]) - 1]] if R.random() < 0.97 else [pick("NOQUANT", "BIN", "Q8", "foo")]
    return ["VADD", k] + opt("REDUCE", pick(0, 9), p=0.02) + vector(k) + [velem()] + opt("CAS", p=0.05) + kind + opt("EF", pick(200, 10, 0, "x"), p=0.1) + opt("SETATTR", attr() or "{}", p=0.3) + opt("M", pick(16, 16, 5000), p=0.02)


def vsim():
    k = vkey()
    return ["VSIM", k] + (["ELE", velem()] if R.random() < 0.4 else vector(k)) + opt("WITHSCORES", p=0.6) + opt("WITHATTRIBS", p=0.3) + ["COUNT", 100 if R.random() < 0.95 else pick(0, -1, "x")] + opt("EPSILON", pick(0.2003, 0.5, 1, 0, "x") if k == "v1" else 0, p=0.1) + opt("EF", pick(500, 100, 0), p=0.1) + opt("FILTER", vfilter(), p=0.4) + opt("FILTER-EF", pick(0, 1000), p=0.05) + opt("TRUTH", p=0.3) + opt("NOTHREAD", p=0.1)


VECTORS = [
    vadd, vadd, vadd, vadd, vsim, vsim, vsim, vsim,
    lambda: ["VREM", vkey(), velem()],
    lambda: [pick("VCARD", "VDIM", "VINFO", "TYPE", "EXISTS", "PTTL"), vkey()],
    lambda: ["VEMB", vkey(), velem()] + opt("RAW", p=0.2) + opt("foo", p=0.02),
    lambda: [pick("VISMEMBER", "VGETATTR", "VGETATTR"), vkey(), velem()],
    lambda: ["VSETATTR", vkey(), velem(), attr()],
    lambda: ["VRANGE", vkey(), pick("-", "[m3", "(m3", "m3"), pick("+", "[m7", "(m7", "-")] + opt(pick(0, 1, 5, -1, "x")),
    lambda: ["VRANDMEMBER", vkey(), 100],
    lambda: ["DEL", vkey()] if R.random() < 0.1 else ["VCARD", vkey()],
    lambda: ["SET", "v0", "x"] if R.random() < 0.03 else ["VCARD", "s0"],
]


def about_vectors(c, a, b):
    """Close enough, and in the same order where one is nearer than the other. Whole steps of a byte may be rounded the other way."""
    name = c[0]
    if isinstance(a, Err) or isinstance(b, Err): return isinstance(a, Err) and isinstance(b, Err)
    if not isinstance(a, list) or not isinstance(b, list): return near(a, b)
    if name == "VINFO" and a and b:
        a, b = ({k: v for k, v in zip(r[::2], r[1::2]) if k in (b"quant-type", b"vector-dim", b"size", b"attributes-count", b"hnsw-m", b"projection-input-dim")} for r in (a, b))
    if name == "VRANDMEMBER" and a and b: return sorted(a) == sorted(b)
    if name == "VSIM" and a and b and len(a) == len(b):
        n = 1 + ("WITHSCORES" in c) + ("WITHATTRIBS" in c)
        a, b = ([y for x in r for y in (x if isinstance(x, list) else [x])] for r in (a, b))  # in RESP3 what belongs together is
        a, b = ([(round(float(r[i + 1]), 4) if "WITHSCORES" in c else 0, r[i], r[i + 2:i + n]) for i in range(0, len(r), n)] for r in (a, b))
        return near(sorted(a, key=lambda x: x[1]), sorted(b, key=lambda x: x[1])) and (not a or all(x[0] >= y[0] - 1e-3 for x, y in zip(a, a[1:])))
    if name == "VEMB" and "RAW" in c and a and b and a[0] == b[0] == "f32":
        a, b = ([*struct.unpack("<%df" % (len(r[1]) // 4), r[1]), r[2]] for r in (a, b))
    if name == "VEMB" and "RAW" in c and a and b and a[0] == b[0] == "int8":
        return len(a[1]) == len(b[1]) and all((x - y) % 256 in (0, 1, 255) for x, y in zip(a[1], b[1])) and near(a[2:], b[2:])
    return near(a, b, 0.03 if name == "VEMB" else 0.012)


def near(a, b, by=0.012):
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)): return len(a) == len(b) and all(near(x, y, by) for x, y in zip(a, b))
    if a == b: return True
    try: x, y = float(a), float(b)
    except (TypeError, ValueError): return False
    return abs(x - y) <= by * max(1, abs(x), abs(y))


def jplain(r):
    return [jplain(x) for x in r] if isinstance(r, list) else r.encode() if isinstance(r, str) else r


def jshape(r):
    """How many bytes something takes is up to each."""
    return [jshape(x) for x in r] if isinstance(r, list) else r and "bytes"


NEWER = [
    ("strings", "set", "IFEQ", lambda: ["SET", key("s"), val(), "IFEQ", val()] + pick([], [], ["GET"], ["EX", 100], ["KEEPTTL"], ["NX"])),
    ("strings", "set", "IFDEQ", lambda: ["SET", key("s"), val()] + cond() + pick([], [], ["EX", 100], ["KEEPTTL"], ["XX"], ["IFEQ", "a"])),
    ("strings", "set", "IFDEQ", lambda: ["SET", key("s"), val(), pick("IFEQ", "IFNE"), val(), "GET"]),
    ("strings", "delifeq", "", lambda: ["DELIFEQ", key("s"), val()]),
    ("strings", "delex", "", lambda: ["DELEX", key("s")] + (cond() if R.random() < 0.9 else pick([], ["FOO", "x"], ["IFEQ"], ["IFEQ", "a", "b"]))),
    ("strings", "digest", "", lambda: ["DIGEST", key("s")]),
    ("strings", "msetex", "", lambda: ["MSETEX"] + counted(pairs(lambda: key("s"), val), 2) + pick([], ["NX"], ["XX"]) + ttl_opts()),
    ("strings", "increx", "", lambda: ["INCREX"] + pick([key("s")] + pick([], ["BYINT", num()], ["BYINT", num()], ["BYINT", "x"]), ["n%d" % R.randint(0, 2), "BYFLOAT", exact()]) + opt("LBOUND", pick(-10, 0, "x")) + opt("UBOUND", pick(10, 100, 5)) + opt("SATURATE") + until() + opt("ENX", p=0.1)),
    ("strings", "increx", "", lambda: ["GET", "n%d" % R.randint(0, 2)]),
    ("bits", "bitop", "ANDOR", lambda: ["BITOP", pick("DIFF", "DIFF1", "ANDOR", "ONE"), key("s")] + rep(lambda: key("s"), 1, 3)),
    ("bits", "bitrangeintarray", "", lambda: ["BITRANGEINTARRAY", key("s"), small(), small()] + pick([], ["BIT"], ["BYTE"]) + opt("LIMIT", pick(1, 5, 0, -1)) + opt("ZEROS")),
    ("lists", "lmovem", "", lambda: ["LMOVEM", key("l"), key("l"), pick("LEFT", "RIGHT"), pick("LEFT", "RIGHT", "RIGHT", "UP")] + opt(pick("COUNT", "EXACTLY"), pick(1, 2, 3, 0, "x"), pick("OBO", "BULK"), p=0.8)),
    # These wait for a moment, so there are few of them.
    ("lists", "blmovem", "", lambda: ["LLEN", key("l")] if R.random() < 0.95 else ["BLMOVEM", key("l"), key("l"), pick("LEFT", "RIGHT"), pick("LEFT", "RIGHT"), 0.001] + opt(pick("COUNT", "EXACTLY"), pick(1, 2, 3), pick("OBO", "BULK"), p=0.8)),
    ("hashes", "hgetdel", "", lambda: ["HGETDEL", key("h")] + fields(rep(field, 1, 3))),
    ("hashes", "hexpire", "", hexpire),
    ("hashes", "hexpire", "", lambda: [pick("HTTL", "HPTTL", "HEXPIRETIME", "HPEXPIRETIME", "HPERSIST"), key("h")] + fields(rep(field, 1, 3))),
    ("hashes", "hgetex", "", lambda: ["HGETEX", key("h")] + until() + fields(rep(field, 1, 3))),
    ("hashes", "hsetex", "", lambda: ["HSETEX", key("h")] + pick([], [], ["FNX"], ["FXX"]) + pick([], ["EX", 100], ["PX", 100000], ["KEEPTTL"], ["EXAT", 4102444800], ["EX", "x"]) + fields(pairs(field, val, 1, 3), 2)),
    ("hashes", "hsetex", "NX", lambda: ["HSETEX", key("h"), pick("NX", "XX")] + opt("EX", 100) + fields(pairs(field, val, 1, 3), 2)),
    ("sets", "sdiffcard", "", lambda: ["SDIFFCARD"] + counted(rep(lambda: key("e"), 1, 3)) + opt("LIMIT", pick(0, 1, 2, -1))),
    ("sets", "sunioncard", "", lambda: ["SUNIONCARD"] + counted(rep(lambda: key("e"), 1, 3)) + pick(opt("LIMIT", pick(0, 1, 2, -1)), ["APPROX"])),
    ("zsets", "zunion", "COUNT", lambda: [pick("ZUNION", "ZINTER"), 2, key("z"), key(pick("z", "e")), "AGGREGATE", "COUNT", "WITHSCORES"]),
    ("zsets", "zunionstore", "COUNT", lambda: [pick("ZUNIONSTORE", "ZINTERSTORE"), key("z"), 3, key("z"), key("z"), key("z"), "WEIGHTS", 2, 1, 0.5, "AGGREGATE", "COUNT"]),
    ("zsets", "zmove", "", lambda: ["ZMOVE", key("z"), key("z")] + pick(["MIN"], ["MAX"], ["BYSCORE", bound(), bound()], ["X"]) + zfew()),
    ("zsets", "bzmove", "", lambda: ["ZCARD", key("z")] if R.random() < 0.95 else ["BZMOVE", key("z"), key("z"), pick("MIN", "MAX"), 0.001] + zfew()),
    ("zsets", "zmovemember", "", lambda: ["ZMOVEMEMBER", key("z"), key("z")] + pick([], [], ["NX"], ["XX"]) + ["MEMBERS"] + counted(rep(zmem, 1, 4))),
    ("streams", "xdelex", "", lambda: ["XDELEX", key("x")] + refs() + ["IDS"] + counted(rep(gid, 1, 3))),
    ("streams", "xackdel", "", lambda: ["XACKDEL", key("x"), group()] + refs() + ["IDS"] + counted(rep(gid, 1, 3))),
    ("streams", "xadd", "DELREF", lambda: ["XADD", key("x")] + refs() + pick([], ["MAXLEN", pick(5, 3, 0)], ["MINID", gid()]) + [gid(), "a", val()]),
    ("streams", "xtrim", "DELREF", lambda: ["XTRIM", key("x")] + pick(["MAXLEN", pick(2, 5, 0)], ["MINID", gid()]) + refs()),
    ("streams", "xnack", "", lambda: ["XNACK", key("x"), group(), pick("SILENT", "FAIL", "FATAL")] + ["IDS"] + counted(rep(gid, 1, 3)) + opt("RETRYCOUNT", pick(0, 3, -1), p=0.2) + opt("FORCE", p=0.2)),
    ("streams", "xreadgroup", "CLAIM", lambda: ["XREADGROUP", "GROUP", group(), pick("c1", "c2"), "CLAIM", pick(0, 0, 100000, -1), "STREAMS", key("x"), pick(">", ">", ">", "0")]),
    ("streams", "xread", "MAXCOUNT", lambda: ["XREAD"] + opt("COUNT", pick(1, 2)) + opt("MAXCOUNT", pick(1, 3, 0), p=0.6) + opt("MAXSIZE", pick(1, 60, 200), p=0.4) + ["STREAMS", key("x"), key("x"), "0", gid()]),
    ("streams", "xcfgset", "", lambda: ["XCFGSET", key("x")] + opt("IDMP-DURATION", pick(1, 50, 0), p=0.5) + opt("IDMP-MAXSIZE", pick(1, 2, 0), p=0.5)),
    ("streams", "xadd", "IDMP", lambda: ["XADD", mover(), "IDMP", pick("p1", "p2"), "n%d" % R.randint(0, 5), "*", "a", 1]),
    ("streams", "xadd", "IDMP", lambda: ["XADD", mover(), "IDMPAUTO", pick("p1", "p2"), "*"] + pairs(lambda: pick("a", "b"), lambda: R.randint(0, 2), 1, 2)),
    ("streams", "xadd", "IDMP", lambda: ["XCFGSET", mover(), "IDMP-MAXSIZE", pick(3, 2)] if R.random() < 0.1 else ["XINFO", "STREAM", mover()]),
    ("geo", "geosearch", "BYPOLYGON", lambda: ["GEOSEARCH", key("g")] + polygon() + pick(["ASC"], ["DESC"]) + opt("COUNT", pick(1, 2)) + opt("WITHDIST")),
]


def knows(conn, name, *words):
    d = conn.call("COMMAND", "DOCS", name)
    return bool(d) and all(b"'%s'" % w.encode() in repr(d).encode() for w in words if w)


def grow(ours, theirs):
    """Adds what both servers can do."""
    if knows(theirs, "json.resp"):
        FAMILY["json"] = JSON
        FAMILIES.append(JSON)
    if knows(theirs, "vsim"):
        FAMILY["vectors"] = VECTORS
        FAMILIES.append(VECTORS)
    CLAMPS.extend([1] if knows(theirs, "xdelex") else [])
    theirs.call("RPUSH", "sortme", "")
    PICKY.extend([1] if isinstance(theirs.call("SORT", "sortme"), Err) else [])
    # Before Valkey 9.1, SORT in a script refuses all numbers after a command that met one that was too large.
    theirs.call("DEL", "sortme"), theirs.call("RPUSH", "sortme", "1.5")
    STALE.extend([1] if isinstance(theirs.call("EVAL", "redis.pcall('ZADD', KEYS[2], '1e400', 'a') return redis.pcall('SORT', KEYS[1])", 2, "sortme", "sortmetoo"), Err) else [])
    theirs.call("DEL", "sortme", "sortmetoo")
    theirs.call("DEL", "sortme")
    for fam, name, word, f in NEWER:
        if all(knows(c, name, word) for c in (ours, theirs)):
            FAMILY[fam].append(f)
            if name == "digest":
                for w in WORDS:
                    theirs.call("SET", "w", w)
                    SUMS.append(theirs.call("DIGEST", "w"))
                theirs.call("DEL", "w")


FAMILY = {"strings": STRINGS, "bits": BITS, "lists": LISTS, "hashes": HASHES, "sets": SETS, "zsets": ZSETS, "generic": GENERIC, "streams": STREAMS, "geo": GEO, "hll": HLL, "small": SMALL + SMALL_SETS + SMALL_LISTS + SMALL_ZSETS}
FAMILIES = list(FAMILY.values())


class Script(list):
    """A command that runs a script, which answers with what `inner` answers."""


SCRIPTS = []  # those sent before: one that is known already may be run in another way


def script():
    """A program that calls some random commands, most of the time with names from KEYS."""
    if SCRIPTS and R.random() < 0.6:
        src, inner, keys, args = R.choice(SCRIPTS)
        return bind(src, inner, keys, args)
    fam = FAMILY[pick("strings", "lists", "hashes", "sets", "zsets", "bits", "generic", "streams")]
    lines, inner, keys, args = ["local r = {}"], [], [], []

    def word(x):
        if isinstance(x, str) and len(x) == 2 and x[1].isdigit() and x[0].isalpha() and R.random() < 0.96:
            keys.append(x)
            return "KEYS[%d]" % len(keys)
        if isinstance(x, str) and x.isalnum() and not x.isdigit() and R.random() < 0.8: return "'%s'" % x
        args.append(x)
        return "ARGV[%d]" % len(args)

    def call(c): return "redis.%s('%s'%s)" % (pick("pcall", "pcall", "pcall", "call"), c[0], "".join(", " + word(x) for x in c[1:]))

    for i in range(1, R.randint(1, 5) + 1):
        c = R.choice(fam)()
        # Ranges by name mean nothing for a sorted set with several scores, which another key may well be.
        if STALE and c[0].startswith("SORT") and "ALPHA" not in c: continue
        if len(c) < 2 or c[0] == "MULTI" or "LEX" in c[0] or "BYLEX" in c: continue
        n = len(inner) + 1
        if R.random() < 0.15:
            fits = lambda d: d[0] == c[0] and len(d) == len(c) and all((x in d) == (x in c) for x in ("ALPHA", "BYLEX"))
            a, b = call(c), call(next((d for d in (R.choice(fam)() for _ in range(30)) if fits(d)), c))
            lines.append("if redis.call('exists', %s) == 1 then r[%d] = %s else r[%d] = %s end" % (word("s1"), n, a, n, b))
        elif R.random() < 0.1 and "FLOAT" not in c[0]: lines.append("local k = %s for i = 1, 3 do r[%d] = redis.pcall('%s', k%s) end" % (word("s1"), n, c[0], "".join(", " + word(x) for x in c[2:])))
        # What is in other keys does not add up to the letter, see `exact`.
        elif R.random() < 0.1 and "FLOAT" not in c[0] and c[0] not in ("APPEND", "SETRANGE"): lines.append("for _, k in ipairs(KEYS) do r[%d] = redis.pcall('%s', k%s) end" % (n, c[0], "".join(", " + word(x) for x in c[2:])))
        else: lines.append("r[%d] = %s" % (n, call(c)))
        lines.append("if r[%d] == nil then r[%d] = 'nil' end" % (n, n))
        inner.append(c)
    lines.append("return r")
    p = "\n".join(lines), inner, keys, args
    if len(SCRIPTS) >= 50: SCRIPTS.pop(0)
    SCRIPTS.append(p)
    return bind(*p)


def bind(src, inner, keys, args):
    c = Script(["EVAL", src, len(keys), *keys, *args])
    c.inner = inner
    return c


FAMILY["scripts"] = [script]
FAMILY["acl"] = ACL  # by itself only: it has no keys
FAMILY["filters"], FAMILY["sketches"], FAMILY["digests"] = FILTERS, SKETCHES, DIGESTS  # only next to a server that has the RedisBloom module
FAMILY["series"] = SERIES  # the same with RedisTimeSeries
ESTIMATES = ("filters", "sketches", "digests", "series")
FAMILY["patterns"] = PATTERNS  # regular expressions in JSON paths, next to a server that has the RedisJSON module
FAMILY["lua"] = LUA  # by itself only: more programs that way

UNORDERED = {"SMEMBERS", "SINTER", "SUNION", "SDIFF", "HKEYS", "HVALS", "KEYS", "SRANDMEMBER", "SPOP", "ZRANDMEMBER", "HRANDFIELD"}
PAIRED = {"HGETALL"}
LOOSE_TIME = {"TTL", "PTTL", "XPENDING", "XINFO"}
# Redis 7.0 words these differently from later versions, which BloodKV follows.
WORDING = set()


def alike(c, p, q):
    """Whether two replies are of the same kind all through."""
    name = str(c[0]).upper()
    if name == "VSIM":  # what is equally near comes in any order, and so do the elements without attributes
        p, q = ((s[0], sorted(map(repr, s[1]))) if isinstance(s, tuple) else s for s in (p, q))
    if p == q or isinstance(c, Script) or name in ("COMMAND", "XINFO", "EVAL"): return True  # those of `program` answer with text only
    if p == "-" or q == "-": return True  # `same` has had its say about those
    return form(p, name not in UNORDERED and name not in PAIRED) == form(q, name not in UNORDERED and name not in PAIRED)


def norm(c, r):
    name = str(c[0]).upper()
    if name in ("HRANDFIELD", "ZRANDMEMBER") and r and isinstance(r[0], list):  # in RESP3 they come in pairs
        r = [y for x in r for y in x]
    if name.startswith("TDIGEST."):
        return nearly(r)
    if name.startswith("TS."):
        return without(r)
    if name == "FT.SUGGET" and isinstance(r, list) and "WITHPAYLOADS" in c:  # equal scores come in any order
        return sorted(zip(*[map(rough, r[i::3]) for i in range(3)]), key=repr)
    if isinstance(r, list):
        if name in PAIRED or (name in ("HRANDFIELD", "ZRANDMEMBER") and len(c) > 3):
            return sorted(zip(map(rough, r[::2]), map(rough, r[1::2])), key=repr)
        if name == "SSCAN":
            return r[0], sorted(r[1])
        if name == "ZSCAN":  # Valkey has a spelling of its own here once the set is large
            return r[0], sorted(zip(r[1][::2], map(number, r[1][1::2])), key=repr)
        if name == "HSCAN":
            return r[0], sorted(zip(r[1][::2], map(rough, r[1][1::2])), key=repr)
        if name in UNORDERED:
            return sorted(map(rough, r), key=repr)
    return deep(r)


def without(r):
    """What commands on time series say, but for the memory in TS.INFO: each server counts its own."""
    if isinstance(r, dict): return {k: without(v) for k, v in r.items() if k != "memoryUsage"}
    if isinstance(r, list): return [b"" if i and r[i - 1] == "memoryUsage" else without(x) for i, x in enumerate(r)]
    if r != r: return "nan"
    # Where the sum for a mean is too large, the module goes on with ten bytes for a number.
    if isinstance(r, float) and abs(r) > 1e300 or isinstance(r, str) and re.fullmatch(r"-?[\d.]+E30\d", r): return ("f", "%.13g" % float(r))
    return rough(r)


def nearly(r):
    """The last digits of a logarithm are not the same everywhere."""
    if isinstance(r, list):
        return [nearly(x) for x in r]
    try:
        return "%.12g" % float(r) if isinstance(r, (bytes, float)) else r
    except ValueError:
        return r


def deep(r):
    if isinstance(r, list):
        return [deep(x) for x in r]
    return rough(r)


# Decimals, and what has more digits than fit in a float and so ends in zeros. Never other whole numbers: those are exact.
LONG = re.compile(rb"-?\d+\.\d+(e[+-]\d+)?|-?\d{15,17}0{3,}")


def rough(x):
    """In a HyperLogLog, the count Redis keeps in the header may be missing. BloodKV has no minus
    zero. Numbers have to be the same to the letter, except next to Redis 7.0, which prints 0.1 as
    0.10000000000000001."""
    if isinstance(x, bytes) and x[:4] == b"HYLL":
        return x[:8] + x[16:]
    if to_the_letter and x != b"-0":
        # With this many digits, two spellings can mean the same: Redis does not always find the shortest one.
        return ("f", float(x)) if isinstance(x, bytes) and (len(x) > 16 and LONG.fullmatch(x) or re.fullmatch(rb"-?\d(\.\d+)?e[+-]\d\d+", x)) else x
    return number(x)


def by_value(x):
    """The same with numbers of so many digits that two spellings can mean the same one."""
    if isinstance(x, list): return [by_value(y) for y in x]
    return ("f", float(x)) if isinstance(x, bytes) and len(x) > 16 and re.fullmatch(rb"-?\d+\.\d+(e[+-]?\d+)?", x) else x


def a_hair(a, b):
    """Whether two powers only differ in the last bit. Ours are rounded as they should be, those of a C library nearly always."""
    if isinstance(a, bytes) and isinstance(b, bytes): a, b = json.loads(a), json.loads(b)
    a, b = ([float(x) if isinstance(x, bytes) else x for x in (y if isinstance(y, list) else [y])] for y in (a, b))
    return len(a) == len(b) and all(x == y or isinstance(x, float) and isinstance(y, float) and math.nextafter(x, y) == y for x, y in zip(a, b))


def half_done(batch, said):
    """Whether theirs may have changed some places of a document and then said that the next one does not fit."""
    if batch[0][0] == "MULTI": batch, said = batch[1:-1], said[-1] if isinstance(said[-1], list) else []
    return any(c[0].startswith("JSON.NUM") and ("*" in c[2] or ".." in c[2]) and isinstance(x, Err) and "path" not in x for c, x in zip(batch, said))


def number(x):
    """By value where it looks like a number."""
    if x == b"-0":
        return b"0"
    if isinstance(x, bytes) and 0 < len(x) < 40 and (b"." in x or b"e" in x or len(x) > 15):
        try:
            return ("f", float("%.15g" % float(x)))
        except ValueError:
            pass
    return x


# The answers to XADD with an ID from the clock: which of the messages of its key each one is.
NTH = ({}, {})


def nth(d, key, x):
    d = d.setdefault(key, {})
    return d.setdefault(x, len(d))


CLAMPS, IS_REDIS, PICKY, STALE = [], [], [], []  # PICKY: an empty text is no number for SORT, as in Redis 8.12 and Valkey 9.1; STALE: see `grow`
HTTLS = {"HTTL": 1, "HPTTL": 1500, "HEXPIRETIME": 1, "HPEXPIRETIME": 1500}


def apart(c, a, b):
    """Where the latest Redis went another way than Valkey, which BloodKV follows."""
    name = str(c[0]).upper()
    if name == "BITCOUNT" and len(c) == 3:
        return b == "ERR syntax error" and not isinstance(a, Err)
    if name == "OBJECT":
        return (a, b) == (b"skiplist", b"btree")
    return False


FIELDED = {"HGETDEL", "HGETEX", "HSETEX", "HPERSIST", "HTTL", "HPTTL", "HEXPIRETIME", "HPEXPIRETIME", "HEXPIRE", "HPEXPIRE", "HEXPIREAT", "HPEXPIREAT"}


def wording(name, a, b):
    """The same mistakes as Valkey calls them: here BloodKV talks like Redis, which had the commands first."""
    if name == "GETEX":  # Valkey 9.1 looks at the time even when there is no key
        return a is None and b == "ERR invalid expire time in 'getex' command"
    if not isinstance(a, Err) or not isinstance(b, Err):
        return False
    if name in ("GEOSEARCH", "GEORADIUSBYMEMBER"):
        return b.startswith("ERR member ")
    if name in FIELDED:
        return b in ("ERR value is not an integer or out of range", "ERR syntax error", "ERR numfields should be greater than 0 and match the provided number of fields")
    return name == "MSETEX" and b in ("ERR invalid numkeys value or out of range", "ERR syntax error")


def same(c, a, b):
    name = str(c[0]).upper()
    if isinstance(c, Script) and isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(in_script(x, p, q) for x, p, q in zip(c.inner, a, b))
    if name == "EVAL" and not isinstance(c, Script):
        return lua_reply(a) == lua_reply(b)
    if name == "SORT" and PICKY and isinstance(a, list) and b == "ERR One or more scores can't be converted into double":
        return True
    if apart(c, a, b) if IS_REDIS else not loose_words and wording(name, a, b):
        return True
    if name == "XADD" and "*" in c and isinstance(a, bytes) and isinstance(b, bytes):
        return nth(NTH[0], c[1], a) == nth(NTH[1], c[1], b)
    if name[0] == "V" and name != "VERSION": return about_vectors(c, a, b)
    if name.startswith("JSON."):
        if isinstance(a, Err) and isinstance(b, Err):
            return True  # theirs come in several wordings, depending on the version
        if name == "JSON.GET" and isinstance(a, Err) and isinstance(b, bytes):
            return "property of characters" in a  # which we do not know, and there finds nothing
        if name == "JSON.SET" and "NX" in c and a is None and isinstance(b, Err):
            return True  # there is something already, and the path may lead to several places
        if name == "JSON.DEBUG":
            a, b = jshape(a), jshape(b)
        if name == "JSON.TYPE":
            a, b = jplain(a), jplain(b)
        if name in ("JSON.GET", "JSON.NUMINCRBY", "JSON.NUMMULTBY", "JSON.NUMPOWBY") and isinstance(a, bytes) and isinstance(b, bytes):
            # Very small numbers can be written in two ways, and several paths come in any order.
            a, b = json.loads(a), json.loads(b)
            return a == b if len(c) > 3 else repr(a) == repr(b)
        if name in ("JSON.NUMINCRBY", "JSON.NUMMULTBY") and isinstance(a, list) and isinstance(b, list): a, b = [rough(x) for x in a], [rough(x) for x in b]
        if name in ("JSON.RESP", "JSON.NUMPOWBY"): a, b = by_value(a), by_value(b)  # when a number is in the middle of two spellings, either will do
        if "$.*" in c and isinstance(a, list) and isinstance(b, list):  # the members of an object have no order there
            return sorted(map(repr, a)) == sorted(map(repr, b))
        return a == b
    if name in HTTLS and isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(x == y or (x > 0 and y > 0 and abs(x - y) <= HTTLS[name]) for x, y in zip(a, b))
    if isinstance(a, Err) and isinstance(b, Err):
        if a == b or (isinstance(c, Script) and a.split("on @")[-1] == b.split("on @")[-1]):
            return True
        return a.split(" ")[0] == b.split(" ")[0] and (loose_words or (name, str(b)[:40]) in WORDING)
    if name in ("TTL", "PTTL") and isinstance(a, int) and isinstance(b, int):
        return a == b or (a > 0 and b > 0 and abs(a - b) <= (1 if name == "TTL" else 1500))
    if name == "XPENDING" and isinstance(a, list) and isinstance(b, list) and len(c) > 4:
        return [[x[0], x[1], x[3]] for x in a] == [[x[0], x[1], x[3]] for x in b]
    if name == "ACL":
        return (a == "OK") == (b == "OK")
    if name == "COMMAND":
        return loose_words or [about(x) for x in a] == [about(x) for x in b]
    if name == "XINFO" and isinstance(a, list) and isinstance(b, list):
        if len(c) > 2 and c[1] == "STREAM":
            # What only one of them tells is left out, and so are IDs from the clock.
            a, b = dict(zip(a[::2], a[1::2])), dict(zip(b[::2], b[1::2]))
            both = [k for k in a if k in b and not (str(c[2])[0] == "i" and (b"-id" in k or b"entry" in k))]
            a, b = ([y for k in both for y in (k, d[k])] for d in (a, b))
        if len(c) > 2 and c[1] == "GROUPS" and not CLAMPS:
            # Others may take the lag of a group for more than there is left to read, or not know it.
            b = [y[:11] + [x[11] if y[11] is None or isinstance(x[11], int) and isinstance(y[11], int) and x[11] < y[11] else y[11]] for x, y in zip(a, b)] if len(a) == len(b) else b
        return xinfo(a) == xinfo(b)
    return norm(c, a) == norm(c, b)


def in_script(c, a, b):
    """A key of another type can be one of several things that are wrong, and each server looks in its own order."""
    # What comes from a set is in no order, and a zero byte ends a text there, so that several are the same.
    if c[0] == "SORT" and isinstance(a, list) and isinstance(b, list): return len(a) == len(b) and ("LIMIT" in c or sorted(a, key=repr) == sorted(b, key=repr))
    # Which of two commands like this one ran depends on what was there.
    if c[0] == "XINFO" and len(c) > 2 and isinstance(a, list): c = ["XINFO", "STREAM" if a[:1] == [b"length"] else "GROUPS"] + c[2:]
    if "EXPIRE" in c[0] and c[-1] in ("GT", "LT"): return True  # than a time that was set in the same millisecond, or not
    return same(c, a, b) or (isinstance(a, Err) and isinstance(b, Err)) or [str(x) for x in c[:2]] == ["OBJECT", "REFCOUNT"] or norm(c, plain(a)) == norm(c, plain(b))


def plain(r):
    """Numbers by value. The largest one of all comes out of a script as the smallest, there and on this kind of machine."""
    if isinstance(r, list): return [plain(x) for x in r]
    return (1 << 63) - 1 if r == -1 << 63 else number(r)


def about(x):
    """What COMMAND INFO says about a command, without what only one server has: tips, some flags, that Valkey 9.1
    has another argument for SCRIPT DEBUG and CLUSTER REPLICATE, and that Redis 8.12 lets nobody subscribe when the memory is full."""
    return x and [x[0], x[1] if x[0] not in (b"script|debug", b"cluster|replicate") else 3, sorted((KNOWN_FLAGS - ({"denyoom"} if x[0].endswith(b"subscribe") else set())) & {str(f) for f in x[2]}), x[3:6], sorted(str(k) for k in x[6])]


def xinfo(r):
    if r and isinstance(r[0], bytes):
        d = dict(zip(r[::2], r[1::2]))
        for k in (b"radix-tree-keys", b"radix-tree-nodes", b"idle", b"inactive"):
            d.pop(k, None)
        return sorted(d.items(), key=repr)
    return [xinfo(x) if isinstance(x, list) else x for x in r]


loose_words = False
to_the_letter = False
HISTORY = 14


def dump(conn, k):
    t = conn.call("TYPE", k)
    q = {"string": ["GET", k], "list": ["LRANGE", k, 0, -1], "hash": ["HGETALL", k], "set": ["SMEMBERS", k], "zset": ["ZRANGE", k, 0, -1, "WITHSCORES"], "stream": ["XRANGE", k, "-", "+"]}.get(t)
    return (t, norm(q, conn.call(*q)) if q else None)


def worker(db, a, out):
    global loose_words, to_the_letter, HISTORY
    loose_words, HISTORY = a.loose, a.history
    seed = a.seed * 1000 + db
    R.seed(seed)
    ours, theirs = Conn(a.ours), Conn(a.theirs)
    if a.only in ("search", "suggest", "hybrid"):  # which have all of the server for themselves: an index is only in database 0, and FLUSHALL is what ends it
        n = {"search": fuzz_search, "suggest": fuzz_suggest, "hybrid": fuzz_hybrid}[a.only].run(ours, theirs, seed, a.seconds, a.most, lambda *x: out.put(x))
        out.put((seed, n, None, None, None, None))
        return
    ours, theirs = Typed(a.ours), Typed(a.theirs)
    to_the_letter = b"valkey_version" in theirs.call("INFO", "server")
    IS_REDIS.extend([] if to_the_letter or a.loose else [1])
    for c in (ours, theirs):
        c.call("SELECT", db)
        c.call("FLUSHDB")
    grow(ours, theirs)
    fams = [FAMILY[a.only]] if a.only else FAMILIES
    if a.only == "acl":
        learn(ours, theirs, db, a.loose)
    if a.only in ESTIMATES:
        need = "TS.ADD" if a.only == "series" else "BF.ADD"
        if theirs.call("COMMAND", "INFO", need) in ([None], [[]]):
            print("left out: the server next door has no %s" % need)
            out.put((seed, 0, None, None, None, None))
            return
        for c in (ours, theirs) if a.only == "series" else ():
            for x in ("ts-duplicate-policy", "block"), ("ts-retention-policy", 0), ("ts-ignore-max-time-diff", 0), ("ts-ignore-max-val-diff", 0), ("ts-compaction-policy", ""):
                c.call("CONFIG", "SET", *x)
        # How TOPK tells its replicas where chance starts. Only replicas may say so, and tests.
        if theirs.call("DEBUG", "MARK-INTERNAL-CLIENT") != "OK":
            fams = [[f for f in fams[0] if "_SEEDED" not in str(f.__code__.co_consts)]]
    ears = [Ear(p, db) for p in (a.ours, a.theirs)] if a.told else None
    log, n, bad, seen = [], 0, [], set()
    end = time.time() + a.seconds
    while time.time() < end:
        if n == 0 or R.random() < 0.05:
            speak = R.choice([2, 3])
            for c in (ours, theirs):
                c.call("HELLO", speak)
            log.append(["HELLO", speak])
        batch = [R.choice(R.choice(fams))() for _ in range(50)]
        # Valkey tells nobody of a key that BITFIELD made for a number that then did not fit.
        if ears and to_the_letter: batch = [c for c in batch if c[0] != "BITFIELD" or "FAIL" not in c]
        # Redis and Valkey do not clear `errno` before SORT reads a number: after one that was out of range somewhere, a good
        # one may be refused, too. An id that is none clears it.
        batch = [x for c in batch for x in ([["XRANGE", "none", "x", "+"], c] if c[0] == "SORT" else [c])]
        if R.random() < 0.2 and a.only not in ("acl", "patterns", "lua"):
            batch = [["MULTI"]] + batch[:8] + [["EXEC"]]
        told = None
        if ears: ra, rb, told = listened(ours, theirs, ears, batch)
        else: ra, rb = ours.many(batch), theirs.many(batch)
        for i, c in enumerate(batch):
            n += 1
            p, q = ours.signs[i], theirs.signs[i]
            ok = same(c, ra[i], rb[i])
            if c[0] == "EXEC" and isinstance(ra[i], list) and isinstance(rb[i], list):
                ok = len(ra[i]) == len(rb[i]) and all(same(*x) for x in zip(batch[1:-1], ra[i], rb[i])) and all(alike(*x) for x in zip(batch[1:-1], p[1], q[1]))
            elif ok and not alike(c, p, q):
                bad.append((c, "%s %r" % (p, ra[i]), "%s %r" % (q, rb[i]), (log + batch[:i])))
                break
            if not ok:
                # Of a transaction the command in it that has another reply.
                odd = [x for x in zip(batch[1:-1], ra[i], rb[i]) if not same(*x)] if c[0] == "EXEC" and isinstance(ra[i], list) and isinstance(rb[i], list) else []
                bad.append((*(odd[0] if odd else (c, ra[i], rb[i])), (log + batch[:i])))
                break
        if told and not bad: bad.append((*told, log + batch))
        log = (log + batch)[-4000:]
        if bad and a.only == "series" and spoilt(theirs):
            theirs = Typed(a.theirs)
            theirs.call("SELECT", db), theirs.call("HELLO", speak)
            for c in (ours, theirs):
                c.call("FLUSHDB")
            bad, log = [], []
            continue
        if bad and bad[0][0][0] == "JSON.NUMPOWBY" and a_hair(bad[0][1], bad[0][2]) or half_done(batch, rb):
            for c in (ours, theirs):
                c.call("FLUSHDB")
            bad, log = [], []
            continue
        if bad:
            c, x, y, hist = bad.pop()
            kind = (str(c[0]).upper(), str(x)[:30] if isinstance(x, Err) else type(x).__name__, str(y)[:30] if isinstance(y, Err) else type(y).__name__)
            if told: kind = ("told", str(c[0]).upper())
            if kind not in seen:
                seen.add(kind)
                out.put((seed, n, c, x, y, related(hist, c)))
            if len(seen) >= a.most:
                break
            for c in (ours, theirs):
                c.call("FLUSHDB")
            NTH[0].clear(), NTH[1].clear()
            log = []
            continue
        if R.random() < a.check * 5 and a.only in ESTIMATES:
            for k in ["%s%d" % (kind, j) for kind in "bcmkta" for j in range(4)]:
                off = moved(ours, theirs, k)
                if off and off[0] not in seen:
                    seen.add(off[0])
                    out.put((seed, n, ["moved", k, off[0]], off[1], off[2], related(log, ["", k])))
            if len(seen) >= a.most:
                break
        elif R.random() < a.check and a.only not in ("acl", "patterns", "lua"):
            for kind in "shlzexgp":
                for j in range(5):
                    k = "%s%d" % (kind, j)
                    x, y = dump(ours, k), dump(theirs, k)
                    if x != y and ("contents", kind) not in seen:
                        seen.add(("contents", kind))
                        out.put((seed, n, ["contents of", k], x, y, related(log, ["", k])))
                        for c in (ours, theirs):
                            c.call("FLUSHDB")
                        log = []
        if R.random() < 0.01:
            for c in (ours, theirs):
                c.call("FLUSHDB")
            log = []
    out.put((seed, n, None, None, None, None))


class Ear(Conn):
    """Listens to all events and to what goes stale. `MARK` tells after which command they came."""

    def __init__(self, port, db):
        super().__init__(port)
        self.db = db
        for c in (["HELLO", 3], ["CLIENT", "TRACKING", "ON", "BCAST"], ["PSUBSCRIBE", "__key*@%d__:*" % db], ["SUBSCRIBE", "mark%d" % db]): self.call(*c)

    def hear(self, last):
        """The events after each command, and all keys that changed."""
        steps, now, stale = [], [], set()
        while len(steps) <= last:
            m = self.read()
            if m[0] == b"pmessage": now.append((m[2].split(b"__:", 1), m[3]))
            elif m[0] == b"message": steps.append(now); now = []
            elif m[0] == b"invalidate": stale.update(m[1] if m[1] is not None else [b"(all)"])
        return steps, stale


def listened(ours, theirs, ears, batch):
    """Sends a batch and returns the replies as `many` does, and the first command after which others heard different things."""
    cmds, at, inside = [], [], False
    for c in batch:
        at.append(len(cmds))
        cmds.append(c)
        inside = c[0] == "MULTI" or inside and c[0] != "EXEC"
        if not inside: cmds.append(["PUBLISH", "mark%d" % ears[0].db, len(at) - 1])
    marks = [i for i, c in enumerate(cmds) if c[0] == "PUBLISH"]
    r, heard = [], []
    for c, e in zip((ours, theirs), ears):
        v = c.many(cmds)
        r.append([v[i] for i in at])
        signs = [c.signs[i] for i in at]
        c.call("PUBLISH", "mark%d" % e.db, "end")  # what went stale may be told at the end of it all
        c.signs = signs
        heard.append(e.hear(len(marks)))
    (a, x), (b, y) = heard
    for i, p, q in zip(marks, a, b):
        what = cmds[i - 1] if cmds[i - 1][0] != "EXEC" else batch
        # MSETEX of Redis tells of the time first, and its SET last.
        if p != q and not (IS_REDIS and "MSETEX" in str(what) and sorted(p) == sorted(q)): return *r, (what, p, q)
    return *r, (["what went stale after"] + [c for c in batch if set(map(str, c)) & {k.decode("latin1") for k in x ^ y}], sorted(x - y), sorted(y - x)) if x != y else None


def spoilt(c, *keys):
    """Whether the module is not to be believed any more. When a series refuses what a rule has for it, the
    module says so on top of its answer, and every answer after that belongs to another question. And
    there are ways left to have samples out of order, or lost."""
    if c.call("ECHO", "here") != b"here": return True
    for k in keys or c.call("KEYS", "*"):
        if c.call("TYPE", k) != "TSDB-TYPE": continue
        i = c.call("TS.INFO", k)
        i = i if isinstance(i, dict) else dict(zip(i[::2], i[1::2]))
        at = [x[0] for x in c.call("TS.RANGE", k, "-", "+")]
        if at != sorted(set(at)) or not i["retentionTime"] and len(at) != i["totalSamples"]: return True
    return False


def moved(ours, theirs, k):
    """Takes a value from each server to the other, by DUMP and piece by piece, and asks both about it."""
    kind = theirs.call("TYPE", k)
    asks = {
        "MBbloom--": [["BF.INFO"], ["BF.DEBUG"], ["BF.SCANDUMP", 0], ["BF.SCANDUMP", 1]],
        "MBbloomCF": [["CF.INFO"], ["CF.DEBUG"], ["CF.SCANDUMP", 0], ["CF.SCANDUMP", 1]],
        "CMSk-TYPE": [["CMS.INFO"], ["CMS.QUERY"] + ["i%d" % i for i in range(400)]],
        "TopK-TYPE": [["TOPK.INFO"], ["TOPK.LIST", "WITHCOUNT"], ["TOPK.COUNT"] + ["i%d" % i for i in range(400)]],
        "trietype0": [["FT.SUGLEN"], ["FT.SUGGET", "", "MAX", 100000, "WITHSCORES", "WITHPAYLOADS"]],
        "TDIS-TYPE": [["TDIGEST.INFO"], ["TDIGEST.QUANTILE"] + [i / 50 for i in range(51)]],
        "TSDB-TYPE": [["TS.INFO"], ["TS.RANGE", "-", "+"], ["TS.GET"]],
    }.get(kind)
    if not asks:
        return None
    a, b = ours.call("DUMP", k), theirs.call("DUMP", k)
    for c in (ours, theirs): c.call("DEL", "to:" + k)
    x, y = ours.call("RESTORE", "to:" + k, 0, b, "REPLACE"), theirs.call("RESTORE", "to:" + k, 0, a, "REPLACE")
    if (x, y) != ("OK", "OK"):
        return "restore " + kind, x, y
    name = kind[:7] == "MBbloom" and ("CF" if kind[7:] == "CF" else "BF")
    if name:
        for c, d in ((ours, theirs), (theirs, ours)):
            c.call("DEL", "by:" + k)
            r = d.call(name + ".SCANDUMP", k, 0)
            if isinstance(r, Err):
                return "scandump " + kind, r, d is ours
            at, piece = r
            if at == 0:  # with nothing in it, there is nothing to take
                name = ""
                break
            while at:
                r = c.call(name + ".LOADCHUNK", "by:" + k, at, piece)
                if r != "OK":
                    return "loadchunk " + kind, r, at
                at, piece = d.call(name + ".SCANDUMP", k, at)
    for q in asks:
        for to in ("to:", "by:") if name else ("to:",):
            q = [q[0], to + k] + q[1:]
            x, y, z = norm(q, ours.call(*q)), norm(q, theirs.call(*q)), norm(q, theirs.call(q[0], k, *q[2:]))
            q = [q[0]] + q[2:]
            if x != y or x != z and not (to == "by:" and q[0].endswith("INFO")) and q[0] != "TS.INFO":
                return "%s %s" % (to, q[0]), x, (y, z)
    return None


def related(hist, c):
    if c[0] == "EVAL" and not isinstance(c, Script):
        return []
    said = [x for x in hist if x[0] == "HELLO"][-1:]
    return said + [x for x in about_keys(hist, c) if x not in said]


def about_keys(hist, c):
    if c[0] == "ACL":
        return [x for x in hist if x[1] == "SETUSER"][-1:]
    if c[0] == "JSON.GET":
        return [x for x in hist if x[0] == "JSON.SET" and x[1] == c[1]][-1:]
    keys = {str(x) for x in c[1:] if isinstance(x, str) and len(x) == 2}
    h = [x for x in hist if x[0] in ("MULTI", "EXEC") and False or keys & {str(y) for y in x[1:] if isinstance(y, str)}]
    return h[-HISTORY:]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ours", type=int)
    p.add_argument("theirs", type=int)
    p.add_argument("--seed", type=int, default=int(time.time()))
    p.add_argument("--seconds", type=float, default=10)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--most", type=int, default=10, help="stop a worker after this many kinds of difference")
    p.add_argument("--history", type=int, default=14, help="how many earlier commands to print")
    p.add_argument("--check", type=float, default=0.02, help="how often to compare all contents, 0 to 1")
    p.add_argument("--only")
    p.add_argument("--db", type=int, default=0, help="first database to use")
    p.add_argument("--told", action="store_true", help="also compare what others hear: events, and which keys changed")
    p.add_argument("--loose", action="store_true", help="compare only the first word of errors")
    a = p.parse_args()
    rare = {"json": "json.resp", "patterns": "json.resp", "vectors": "vsim"}.get(a.only)
    if rare and not knows(Conn(a.theirs), rare):
        print("left out, as the other one has none of this: 0 kinds of difference")
        return
    if a.told:
        a.workers = 1  # they would hear each other
        for port in (a.ours, a.theirs): Conn(port).call("CONFIG", "SET", "notify-keyspace-events", "KEA")
    out = multiprocessing.Queue()
    ps = [multiprocessing.Process(target=worker, args=(a.db + i, a, out)) for i in range(a.workers)]
    for x in ps:
        x.start()
    total = bad = 0
    left = len(ps)
    while left:
        while True:
            try: seed, n, c, x, y, hist = out.get(timeout=1)
            except queue.Empty:
                if any(x.exitcode for x in ps): sys.exit("one of the workers broke down")
                continue
            break
        if c is None:
            left -= 1
            total += n
        else:
            bad += 1
            print("--- seed %d after %d commands" % (seed, n))
            for h in hist:
                print("    ", *(repr(y) if "\n" in str(y) else y for y in h))
            print("  command:", *c)
            print("  ours:  ", repr(x)[:600])
            print("  theirs:", repr(y)[:600])
    for x in ps:
        x.join()
    print("%d commands compared, %d kinds of difference" % (total, bad))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
