#!/usr/bin/env python3
"""What could come next while somebody types: FT.SUG*. What comes for which letters is compared with a real Redis in
tests/fuzz_suggest.py, and tests/behave/sketches.py takes such a key through everything that happens to keys. Here it is
about the rest: many at once, who may, what others hear, and files."""
import os, random, subprocess, tempfile, threading
from rig import *

rnd = random.Random(3)
DEBUG = ("--enable-debug-command", "yes")


def words(n):
    return ["".join(rnd.choice("abcdeé ßш") for _ in range(rnd.randint(1, 9))) for _ in range(n)]


def test_while_somebody_types(r):
    for t, x in (("desk lamp", 5), ("desktop", 3), ("floor lamp", 2)): r.call("FT.SUGADD", "w", t, x)
    eq(r.call("FT.SUGADD", "w", "desktop", 1, "INCR", "PAYLOAD", "article:7"), 3)
    eq([r.call("FT.SUGGET", "w", "desktop"[:n]) for n in (1, 2, 5)], [[b"desk lamp", b"desktop"], [b"desk lamp", b"desktop"], [b"desktop"]])
    eq(r.call("FT.SUGGET", "w", "dekt", "FUZZY", "MAX", 1, "WITHPAYLOADS"), [b"desktop", b"article:7"])
    c = Conn(r.s.getpeername()[1]); c.call("HELLO", 3)
    eq(c.call("FT.SUGGET", "w", "DESKTOP", "WITHSCORES", "WITHPAYLOADS"), [b"desktop", 2147483648.0, b"article:7"])
    eq(c.call("FT.SUGGET", "w", "f", "WITHPAYLOADS"), [b"floor lamp", None])


def test_the_key(r):
    r.call("FT.SUGADD", "k", "a", 1); r.call("EXPIRE", "k", 1000); r.call("FT.SUGADD", "k", "b", 1); r.call("FT.SUGDEL", "k", "a")
    assert 900 < r.call("TTL", "k") <= 1000
    r.call("SELECT", 3); eq((r.call("FT.SUGLEN", "k"), r.call("FT.SUGADD", "k", "x", 1)), (0, 1)); r.call("DEL", "k"); r.call("SELECT", 0)
    r.call("MULTI"); r.call("FT.SUGADD", "k", "c", 5); r.call("FT.SUGGET", "k", ""); r.call("FT.SUGDEL", "k", "b"); r.call("FT.SUGDEL", "k", "c"); r.call("EXISTS", "k")
    eq(r.call("EXEC"), [2, [b"c", b"b"], 1, 1, 0])
    eq(r.call("EVAL", "redis.call('FT.SUGADD', KEYS[1], 'yes', 2.5); return redis.call('FT.SUGGET', KEYS[1], 'Y', 'WITHSCORES')", 1, "k"), [b"yes", b"1.4433757066726685"])
    fails(r.call("EVAL_RO", "return redis.call('FT.SUGADD', KEYS[1], 'yes', 2.5)", 1, "k"))


def test_who_may(r):
    eq([r.call("COMMAND", "INFO", "FT.SUG" + c)[0][1:6] for c in ("ADD", "GET", "DEL", "LEN")], [[-4, ["write", "denyoom"], 1, 1, 1], [-3, ["readonly"], 1, 1, 1], [3, ["write"], 1, 1, 1], [2, ["readonly"], 1, 1, 1]])
    eq(r.call("COMMAND", "GETKEYS", "FT.SUGADD", "k", "a", 1), [b"k"])
    r.call("FT.SUGADD", "a:k", "x", 1); r.call("FT.SUGADD", "b:k", "x", 1)
    r.call("ACL", "SETUSER", "ann", "on", ">pw", "~a:*", "+@read", "+auth"); r.call("ACL", "SETUSER", "bob", "on", ">pw", "~*", "+@all", "-@search")
    try:
        c = Conn(r.s.getpeername()[1]); c.call("AUTH", "ann", "pw")
        eq((c.call("FT.SUGGET", "a:k", ""), c.call("FT.SUGLEN", "a:k")), ([b"x"], 1))
        for x in (("GET", "b:k", ""), ("LEN", "b:k"), ("ADD", "a:k", "y", 1), ("DEL", "a:k", "x")): fails(c.call("FT.SUG" + x[0], *x[1:]), "NOPERM")
        c = Conn(r.s.getpeername()[1]); c.call("AUTH", "bob", "pw"); fails(c.call("FT.SUGLEN", "a:k"), "NOPERM")
    finally: r.call("ACL", "DELUSER", "ann", "bob")


def test_who_watches_hears_of_it(r):
    a = Conn(r.s.getpeername()[1])
    for c, then in ((("FT.SUGADD", "k", "x", 1), None), (("FT.SUGLEN", "k"), []), (("FT.SUGDEL", "k", "no"), []), (("FT.SUGDEL", "k", "x"), None)):
        a.call("WATCH", "k"); r.call(*c); a.call("MULTI"); eq(a.call("EXEC"), then)


def test_many_at_once():
    with Server(*DEBUG, "--threads", "4") as s:
        def one(i):
            c, d = s.conn(), random.Random(i)
            for n in range(300): c.call("FT.SUGADD", "k", "w%d" % d.randrange(100), 1, "INCR"); c.call("FT.SUGGET", "k", "w%d" % d.randrange(10), "FUZZY")
        ts = [threading.Thread(target=one, args=(i,)) for i in range(4)]
        for t in ts: t.start()
        for t in ts: t.join()
        r = s.conn(); a = r.call("FT.SUGGET", "k", "", "MAX", 1000, "WITHSCORES")
        # What is behind the letters is divided out again; every addition has to be there.
        eq(round(sum(float(x) * (1 + len(t)) ** 0.5 for t, x in zip(a[::2], a[1::2]))), 1200)


def test_files():
    """Killed, encrypted, and as an .rdb file. What a Redis with the search module says to that, tests/moving.py knows."""
    here = lambda c: sorted(zip(*[iter(c.call("FT.SUGGET", "k", "", "MAX", 10000, "WITHSCORES", "WITHPAYLOADS"))] * 3))
    key = tempfile.mkdtemp(prefix="bloodkv-test-") + "/key"
    with open(os.open(key, os.O_CREAT | os.O_WRONLY, 0o600), "w") as f: f.write("12" * 32)
    with Server(*DEBUG, "--appendfsync", "always", "--encryption-key-file", key) as s:
        r = s.conn()
        for w in words(500): r.call("FT.SUGADD", "k", w, rnd.randint(0, 99) / 7, *rnd.choice([(), ("PAYLOAD", w * 2), ("INCR",)]))
        r.call("FT.SUGADD", "none", "", 1); r.call("FT.SUGADD", "smile", "\U0001f600 emoji", 1); r.call("PEXPIREAT", "k", 9999999999999)
        want, d = here(r), digest(r)
        s.kill(); s.start(); r = s.conn(); eq((here(r), digest(r)), (want, d))
        r.call("BGREWRITEAOF"); until(lambda: b"aof_rewrite_in_progress:0" in r.call("INFO", "persistence"), 20)
        s.kill(); s.start(); r = s.conn(); eq((here(r), digest(r)), (want, d))
    s = Server(*DEBUG); r = s.conn()
    for t, x, p in want: r.call("FT.SUGADD", "k", t, 1, "PAYLOAD", p or "")
    r.call("RPUSH", "l", 1); eq(s.stop(), 0)
    out = tempfile.mkdtemp(prefix="bloodkv-test-") + "/dump.rdb"
    run = lambda *a: subprocess.run([BIN, *a], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout
    assert "left out 1 keys with JSON, filters, estimates or suggestions" in run("export", out, s.dir)
    assert "left out" not in run("export", "--modules", out, s.dir)
    with Server("--import", out) as s: eq([(t, p) for t, _, p in here(s.conn())], [(t, p) for t, _, p in want]); eq(s.conn().call("DBSIZE"), 2)


main(globals(), lambda: Server(*DEBUG))
