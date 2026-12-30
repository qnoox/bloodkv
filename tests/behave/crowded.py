#!/usr/bin/env python3
"""Thousands of clients on two threads that all want something at the same moment, more than the kernel takes orders for at once."""
import selectors, time
from rig import Conn, Server, eq, main, until

MANY = 2400
BIG = 600_000
SCRIPT = "local n = 0; for i = 1, 200000 do n = n + 1 end; return #redis.call('GET', KEYS[1])"


def room():
    """How many clients may be opened here: the server needs as many files as this program."""
    try: import resource
    except ImportError: return 200
    have, most = resource.getrlimit(resource.RLIMIT_NOFILE)
    want = MANY + 200
    if have != resource.RLIM_INFINITY and have < want:
        have = want if most == resource.RLIM_INFINITY else min(want, most)
        resource.setrlimit(resource.RLIMIT_NOFILE, (have, most))
    return MANY if have == resource.RLIM_INFINITY else min(MANY, have - 200)


def crowd(s, n):
    """`n` connections whose sockets do not wait."""
    out = []
    for _ in range(n):
        c = Conn.reach(("127.0.0.1", s.port), 20)
        c.setblocking(False)
        out.append(c)
    return out


def answers(cs, asks, wants, seconds=60):
    """Sends `asks[i]` to each one, all at the same time, and waits until each has got `wants[i]`. Answers what became of those who have not."""
    bad, end = [], time.time() + seconds
    with selectors.DefaultSelector() as p:
        for c, ask, want in zip(cs, asks, wants): p.register(c, selectors.EVENT_READ | selectors.EVENT_WRITE, [memoryview(ask), want, b""])
        while p.get_map() and time.time() < end:
            for k, may in p.select(0.2):
                c, x = k.fileobj, k.data
                try:
                    if may & selectors.EVENT_WRITE:
                        x[0] = x[0][c.send(x[0]):]
                        if not len(x[0]): p.modify(c, selectors.EVENT_READ, x)
                    if not may & selectors.EVENT_READ: continue
                    d = c.recv(1 << 20)
                except BlockingIOError: continue
                except OSError as e: bad.append(type(e).__name__); p.unregister(c); continue
                x[2] += d
                if d and x[1] != x[2] and x[1].startswith(x[2]): continue
                if not d: bad.append("closed")
                elif x[1] != x[2]: bad.append("got something else")
                p.unregister(c)
        return bad + ["no answer"] * len(p.get_map())


def none_lost(bad, n): assert not bad, "%d of %d: %s" % (len(bad), n, {x: bad.count(x) for x in set(bad)})


def one_on_each(s):
    """Two connections, the first one with the thread that lets everybody in."""
    a, b = s.conn(timeout=60), s.conn(timeout=60)
    for c in a, b: eq(c.call("PING"), "PONG")
    lost = []
    # While that thread sleeps nobody comes in. While the other one does, every second one is answered.
    while not lost:
        a.send("DEBUG", "SLEEP", 0.5)
        cs = crowd(s, 2)
        lost = answers(cs, [b"PING\r\n"] * 2, [b"+PONG\r\n"] * 2, 0.25)
        for c in cs: c.close()
        eq(a.read(), "OK")
    return (a, b) if len(lost) == 2 else (b, a)


def talk(a, b):
    """Threads hear from each other: somebody waits on each, and is woken from the other."""
    for x, y in ((a, b), (b, a)) * 3:
        x.send("BLPOP", "wait", 0)
        until(lambda: b" cmd=blpop" in y.call("CLIENT", "LIST"))
        t = time.time()
        eq(y.call("RPUSH", "wait", "here"), 1)
        eq(x.read(), [b"wait", b"here"])
        assert time.time() - t < 5, time.time() - t


def crowds(*more):
    n = room()
    with Server("--threads", "2", "--maxclients", "10000", "--appendonly", "no", "--enable-debug-command", "yes", *more) as s:
        a, b = one_on_each(s)
        # The second thread has other things to do while its half of them comes in.
        b.send("DEBUG", "SLEEP", 1.5)
        cs = crowd(s, n)
        none_lost(answers(cs, [b"PING\r\n"] * n, [b"+PONG\r\n"] * n), n)
        eq(b.read(), "OK")
        talk(a, b)
        eq(a.call("SET", "big", b"x" * BIG), "OK")
        big = b"$%d\r\n%s\r\n" % (BIG, b"x" * BIG)
        for turn in range(6):
            # Whoever is busy finds all of them waiting at once. Some send so much that there is no buffer left for the others.
            for c in (a, b) if turn % 2 else (b,): c.send("DEBUG", "SLEEP", 0.7)
            asks, wants = [], []
            for i in range(n):
                v = b"%d of %d" % (i, turn) if i % 100 > 1 else b"%d" % i * (BIG // len(b"%d" % i))
                ask, want = Conn.pack(["ECHO", v]), b"$%d\r\n%s\r\n" % (len(v), v)
                # A long reply that is still on its way when a script begins stays ahead of what comes after it.
                if i % 100 == 2: ask, want = Conn.pack(["GET", "big"]) + ask + Conn.pack(["EVAL", SCRIPT, 1, "big"]), big + want + b":%d\r\n" % BIG
                asks.append(ask); wants.append(want)
            none_lost(answers(cs, asks, wants), n)
            for c in (a, b) if turn % 2 else (b,): eq(c.read(), "OK")
            # New ones get in, on both threads.
            for _ in range(4):
                with s.conn() as c: eq(c.call("PING"), "PONG")
            talk(a, b)
        # They all leave at once, and nothing of them stays.
        b.send("DEBUG", "SLEEP", 0.5)
        for c in cs: c.close()
        eq(b.read(), "OK")
        until(lambda: b"connected_clients:2\r\n" in a.call("INFO", "clients"), 20)


def test_all_at_once(): crowds()


def test_all_at_once_when_polling(): crowds("--io-uring", "no")


if __name__ == "__main__":
    main(globals())
