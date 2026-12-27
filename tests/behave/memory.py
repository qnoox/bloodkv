#!/usr/bin/env python3
"""What `used_memory` says is what the system sees: the limit has to hold whatever the data looks like."""
import json, os, random
from concurrent.futures import ThreadPoolExecutor
from rig import Conn, Err, Server, main

LIMIT = 60 << 20
R = random.Random(5)
WORDS = [bytes(R.choices(b"abcdefghijklmnopqrstuvwxyz0123456789", k=4000)) for _ in range(16)]


def text(i, n):
    w = WORDS[i % 16]
    return w[i % 3000:][:n]


def fields(i, n, size):
    out = []
    for j in range(n):
        out += [b"field:%d" % j, text(i + j, size)]
    return out


# What to fill the server with: a name, and the command that makes the key of number i.
SHAPES = {
    "strings of 8 bytes": lambda k, i: ("SET", k, text(i, 8)),
    "strings of 32 bytes": lambda k, i: ("SET", k, text(i, 32)),
    "strings of 100 bytes": lambda k, i: ("SET", k, text(i, 100)),
    "strings of 1500 bytes": lambda k, i: ("SET", k, text(i, 1500)),
    "strings of any size": lambda k, i: ("SET", k, text(i, i * 37 % 900)),
    "strings that expire": lambda k, i: ("SET", k, text(i, 20), "EX", 1000 + i % 1000),
    "hashes with 4 fields": lambda k, i: ("HSET", k, b"name", text(i, 12), b"born", b"1815", b"city", b"London", b"visits", i),
    "hashes with 50 fields": lambda k, i: ("HSET", k, *fields(i, 50, 20)),
    "hashes with 2000 fields": lambda k, i: ("HSET", k, *fields(i, 2000, 40)),
    "sets with 3 members": lambda k, i: ("SADD", k, b"red", b"green", text(i, 10)),
    "sets of 100 numbers": lambda k, i: ("SADD", k, *range(i, i + 100)),
    "sorted sets with 5 members": lambda k, i: ("ZADD", k, 1, b"a", 2, b"b", 3, b"c", i, text(i, 10), 5, b"e"),
    "sorted sets with 1000 members": lambda k, i: ("ZADD", k, *(x for j in range(1000) for x in (j * 7 % 1000, b"member:%d" % j))),
    "lists with 5 items": lambda k, i: ("RPUSH", k, b"a", b"bb", b"ccc", i, text(i, 30)),
    "lists with 1000 items": lambda k, i: ("RPUSH", k, *(text(i + j, 60) for j in range(1000))),
    "streams with 1 entry": lambda k, i: ("XADD", k, "*", b"sensor", i, b"temperature", b"21.5"),
    "streams with 500 entries": lambda k, i: ("XADD", b"s:%d" % (i // 500), "*", b"sensor", i, b"temperature", b"21.5"),
    "documents": lambda k, i: ("JSON.SET", k, "$", json.dumps({"id": i, "name": "Ada", "tags": ["a", "b", "c"], "address": {"city": "London", "zip": 12345, "geo": [51.5, -0.12]}, "ok": True})),
    "vectors": lambda k, i: ("VADD", b"v:%d" % (i // 200), "VALUES", 32, *(((i * 31 + j * 17) % 100) / 50 - 1 for j in range(32)), b"e:%d" % i),
    "jobs": lambda k, i: ("QPUSH", b"q:%d" % (i // 100), json.dumps({"to": "ada@example.org", "n": i})),
}


def resident(s):
    with open("/proc/%d/status" % s.p.pid) as f:
        return next(int(l.split()[1]) * 1024 for l in f if l.startswith("VmRSS"))


def info(c, name):
    for l in c.call("INFO").decode().split("\r\n"):
        if l.startswith(name + ":"): return int(l.split(":")[1])


def fill(name, limit=LIMIT):
    """Fills a server up to its limit, and then once more. How much memory it really takes, each time by what it says."""
    make = SHAPES[name]
    with Server("--maxmemory", str(limit), "--maxmemory-policy", "allkeys-lru", "--appendonly", "no", "--threads", "2") as s:
        c = s.conn(timeout=60)
        empty, full = resident(s), 0
        i, size = 0, 1
        while True:
            batch = [make(b"key:%d" % j, j) for j in range(i, i + size)]
            data = b"".join(Conn.pack(x) for x in batch)
            c.s.sendall(data)
            for x in batch:
                r = c.read()
                assert not isinstance(r, Err), (x[:3], r)
            i += size
            size = max(1, min(2000, (1 << 19) * size // len(data)))
            gone, keys = info(c, "evicted_keys"), c.call("DBSIZE")
            if gone and not full: full = (resident(s) - empty) / info(c, "used_memory")
            if gone >= keys and gone > 3: break
        return full, (resident(s) - empty) / info(c, "used_memory"), keys


def far(name):
    full, later, keys = fill(name)
    if os.environ.get("SHOW"): print("%-30s full %5.2f   after as much again %5.2f   %8d keys" % (name, full, later, keys), flush=True)
    # Whatever comes and goes leaves gaps between the blocks. With large tables that is up to a third, in Valkey as well.
    return "" if 0.8 < full < 1.15 and 0.8 < later < 1.5 else "%s: %.2f, later %.2f" % (name, full, later)


def test_the_limit_holds_for_every_kind_of_data():
    with ThreadPoolExecutor(3) as pool:
        bad = [x for x in pool.map(far, SHAPES) if x]
    assert not bad, "resident memory, by what the server says it uses:\n  " + "\n  ".join(bad)


if __name__ == "__main__":
    main(globals())
