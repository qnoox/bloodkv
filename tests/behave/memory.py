#!/usr/bin/env python3
"""What `used_memory` says is what the system sees: the limit has to hold whatever the data looks like."""
import json, os, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from rig import Conn, Err, Server, main, resident

LIMIT = 60 << 20
# How much more than it says a server may take when it is full, and after as much has come and gone again. Whatever comes and
# goes leaves gaps between the blocks. With large tables that is up to a third, in Valkey as well. On a Mac it is more, see
# docs/install.md. That still finds a kind of data that is not counted: the smallest of these, 32 bytes next to a key, would come
# to 1.25 on Linux and to 1.4 on a Mac.
MAC = sys.platform == "darwin"
FULL, LATER = (1.35, 1.9) if MAC else (1.15, 1.5)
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


def info(c, name):
    for l in c.call("INFO").decode().split("\r\n"):
        if l.startswith(name + ":"): return int(l.split(":")[1])


def layout(p):
    """Where the memory of a process is. Only macOS can say it by itself."""
    if not MAC: return ""
    r = subprocess.run(["vmmap", "-summary", str(p.pid)], capture_output=True, text=True)
    return "\n" + r.stdout + r.stderr


def fill(name, limit=LIMIT):
    """Fills a server up to its limit, and then once more. How much memory it really takes, each time by what it says."""
    make = SHAPES[name]
    with Server("--maxmemory", str(limit), "--maxmemory-policy", "allkeys-lru", "--appendonly", "no", "--threads", "2") as s:
        c = s.conn(timeout=60)
        empty, full = resident(s.p), 0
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
            if gone and not full: full = (resident(s.p) - empty) / info(c, "used_memory")
            if gone >= keys and gone > 3: break
        later = (resident(s.p) - empty) / info(c, "used_memory")
        if not (0.8 < full < FULL and 0.8 < later < LATER): print(name, "empty", empty, "now", resident(s.p), "says", info(c, "used_memory"), layout(s.p), flush=True)
        return full, later, keys


def far(name):
    full, later, keys = fill(name)
    if MAC or os.environ.get("SHOW"): print("%-30s full %5.2f   after as much again %5.2f   %8d keys" % (name, full, later, keys), flush=True)
    return "" if 0.8 < full < FULL and 0.8 < later < LATER else "%s: %.2f, later %.2f" % (name, full, later)


def test_the_limit_holds_for_every_kind_of_data():
    with ThreadPoolExecutor(3) as pool:
        bad = [x for x in pool.map(far, SHAPES) if x]
    assert not bad, "resident memory, by what the server says it uses:\n  " + "\n  ".join(bad)



def test_what_was_deleted_takes_nothing_at_the_start():
    """A start reads the whole log. What was made and deleted in it needs memory once, not all of it at the same time."""
    big = [b"x" * 100] * 1000
    make = [("list", lambda c: c.call("RPUSH", "l", *big)), ("hash", lambda c: c.call("HSET", "l", *(x for j in range(500) for x in (b"f%d" % j, b"x" * 200)))),
            ("index", lambda c: c.call("FT.CREATE", "l", "SCHEMA", "t", "TEXT", "n", "NUMERIC"))]
    for name, f in make:
        with Server("--threads", "2") as s:
            c, empty = s.conn(), resident(s.p)
            for _ in range(400): f(c); c.call(*("FT.DROPINDEX", "l") if name == "index" else ("DEL", "l"))
            assert info(c, "used_memory") < 1 << 20
            s.stop(); s.start()
            more = (resident(s.p) - empty) / (1 << 20)
            assert s.conn().call("DBSIZE") == 0 and more < 35, (name, more)


if __name__ == "__main__":
    main(globals())
