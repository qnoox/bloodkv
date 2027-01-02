#!/usr/bin/env python3
"""Two servers that swap roles with FAILOVER, clients that are told where to go, and published messages that reach replicas."""
import json, os, select, signal, threading, time, urllib.request
from rig import Conn, Err, Server, eq, fails, freeze, main, until
from copies import DEBUG, fill, info, pair, same, up

LOCAL = "127.0.0.1"


def role(c):
    return c.call("ROLE")[0].decode()


def state(c):
    return info(c, "master_failover_state")


def done(c, seconds=10):
    until(lambda: state(c) == "no-failover", seconds)


def stop(s):
    freeze(s.p)


def go(s):
    s.p.send_signal(signal.SIGCONT)


def test_roles_are_swapped_and_nothing_is_lost():
    x, y, cx, cy = pair()
    z = Server(*DEBUG)
    with x, y, z:
        cz = z.conn()
        eq(cz.call("REPLICAOF", LOCAL, x.port), "OK")
        same(cx, cy, cz)
        # clients that go to whoever takes changes, and remember what they were promised
        ports, promised, stopped, waits = [x.port, y.port], [0] * 6, [], [0.0] * 6

        def work(n):
            c, at, i = Conn(ports[0], timeout=20), 0, 0
            while not stopped:
                t = time.time()
                r = c.call("INCR", "n%d" % n)
                waits[n] = max(waits[n], time.time() - t)
                if isinstance(r, Err):
                    assert r.startswith("READONLY"), r
                    at = 1 - at
                    c = Conn(ports[at], timeout=20)
                    continue
                i += 1
                eq(r, i)
                promised[n] = i
        ts = [threading.Thread(target=work, args=(n,)) for n in range(6)]
        for t in ts:
            t.start()
        try:
            for a, ca, b, cb in [(x, cx, y, cy), (y, cy, x, cx)] * 4:
                time.sleep(0.15)
                eq(ca.call("FAILOVER", "TO", LOCAL, b.port, "TIMEOUT", 8000), "OK")
                done(ca)
                eq((role(ca), role(cb)), ("slave", "master"))
                until(lambda: up(ca))
        finally:
            stopped.append(1)
            for t in ts:
                t.join()
        same(cx, cy, cz)
        eq([int(cx.call("GET", "n%d" % n)) for n in range(6)], promised)
        assert min(promised) > 20, promised
        assert max(waits) < 5, waits
        for s, n in ((x, 0), (y, 1), (z, 1)):
            eq(s.output().count("getting a copy"), n)
        assert "handed over to 127.0.0.1:%d" % y.port in x.output() and "the primary hands over" in y.output(), x.output()


def test_any_replica_will_do():
    x, y, cx, cy = pair()
    z = Server(*DEBUG)
    with x, y, z:
        cz = z.conn()
        cz.call("REPLICAOF", LOCAL, x.port)
        same(cx, cy, cz)
        stop(y)
        cx.call("SET", "a", 1)
        eq(cx.call("FAILOVER"), "OK")
        done(cx)
        eq((role(cx), role(cz)), ("slave", "master"))
        go(y)
        eq(cz.call("SET", "a", 2), "OK")
        same(cx, cy, cz)
        eq(cy.call("GET", "a"), b"2")
        eq(info(cx, "master_port"), str(z.port))


def test_what_is_refused():
    s = Server(*DEBUG)
    with s:
        c = s.conn()
        fails(c.call("FAILOVER"), "ERR FAILOVER requires connected replicas.")
        fails(c.call("FAILOVER", "ABORT"), "ERR No failover in progress.")
    x, y, cx, cy = pair()
    with x, y:
        for a, why in [(("TO", "nowhere", y.port), "ERR FAILOVER target HOST and PORT is not a replica."), (("TO", LOCAL, "port"), "ERR value is not an integer"), (("TO", LOCAL, y.port, "FORCE"), "ERR FAILOVER with force option requires both a timeout"),
                       (("FORCE", "TIMEOUT", 100), "ERR FAILOVER with force option requires both"), (("TIMEOUT", 0), "ERR FAILOVER timeout must be greater than 0"), (("TIMEOUT", -5), "ERR FAILOVER timeout must be greater than 0"), (("TO", LOCAL), "ERR syntax error"),
                       (("NOW",), "ERR syntax error"), (("ABORT", "NOW"), "ERR syntax error"), (("TIMEOUT", "x"), "ERR value is not an integer")]:
            r = cx.call("FAILOVER", *a)
            assert isinstance(r, Err) and r.startswith(why), (a, r)
        fails(cy.call("FAILOVER"), "ERR FAILOVER is not valid when server is a replica.")
        cx.call("MULTI"); fails(cx.call("FAILOVER"), "ERR Command not allowed inside a transaction"); cx.call("DISCARD")
        stop(y)
        cx.call("SET", "a", 1)
        eq(cx.call("FAILOVER"), "OK")
        eq(state(cx), "waiting-for-sync")
        fails(cx.call("FAILOVER"), "ERR FAILOVER already in progress.")
        fails(cx.call("REPLICAOF", LOCAL, y.port), "ERR REPLICAOF not allowed while failing over.")
        go(y)
        done(cx)
        eq(role(cx), "slave")
        # the two that ask are asked who they are: a stranger does not get a server to take over
        z = Server(*DEBUG)
        with z:
            cz = z.conn()
            fails(cz.call("FOLLOW", "OVER", "f" * 40, 0, 0), "ERR this server is no replica")
            fails(cx.call("FOLLOW", "OVER", "f" * 40, 0, 1), "ERR this server has its data from somewhere else")
            fails(cx.call("FOLLOW", "OVER", info(cx, "master_replid"), 10**9, 0), "BEHIND")
            eq((role(cz), role(cx)), ("master", "slave"))


def test_waiting_for_a_replica_can_end_in_time_or_by_hand():
    x, y, cx, cy = pair()
    with x, y:
        w, r = x.conn(), x.conn()
        for how in ("timeout", "by hand"):
            stop(y)
            cx.call("SET", "k", how)
            t = time.time()
            eq(cx.call("FAILOVER", "TO", LOCAL, y.port, "TIMEOUT", 400 if how == "timeout" else 60000), "OK")
            eq(state(cx), "waiting-for-sync")
            w.send("SET", "late", how)
            # who reads goes on, and so does the pause of others
            eq(r.call("GET", "k"), how.encode())
            eq(r.call("CLIENT", "UNPAUSE"), "OK")
            time.sleep(0.1)
            eq(r.call("GET", "late"), None if how == "timeout" else b"timeout")
            if how == "by hand":
                time.sleep(0.4)
                eq(cx.call("FAILOVER", "ABORT"), "OK")
                eq(state(cx), "no-failover")
            eq(w.read(), "OK")
            assert 0.35 < time.time() - t < 3
            eq((role(cx), state(cx)), ("master", "no-failover"))
            go(y)
            same(cx, cy)
            eq((role(cy), cy.call("GET", "late")), ("slave", how.encode()))
        assert "aborted: Replica never caught up before timeout" in x.output() and "aborted: Failover manually aborted" in x.output(), x.output()
        eq((x.output() + y.output()).count("getting a copy"), 1)


def test_by_force():
    x, y, cx, cy = pair()
    with x, y:
        fill(cx, 100)
        same(cx, cy)
        w = x.conn()
        # it gives up on that: it is the one that takes changes again, and those who waited get their turn
        stop(y)
        cx.call("SET", "k", 1)
        eq(cx.call("FAILOVER", "TO", LOCAL, y.port, "TIMEOUT", 100, "FORCE"), "OK")
        until(lambda: state(cx) == "failover-in-progress")
        eq(role(cx), "slave")
        w.send("SET", "k", 2)
        time.sleep(0.2)
        eq(cx.call("GET", "k"), b"1")
        eq(cx.call("FAILOVER", "ABORT"), "OK")
        eq((role(cx), state(cx)), ("master", "no-failover"))
        eq(w.read(), "OK")
        go(y)
        same(cx, cy)
        eq((role(cy), cy.call("GET", "k")), ("slave", b"2"))
        # it takes over as soon as it can, and still gets what it missed
        stop(y)
        cx.call("SET", "k", 3)
        eq(cx.call("FAILOVER", "TO", LOCAL, y.port, "FORCE", "TIMEOUT", 100), "OK")
        until(lambda: state(cx) == "failover-in-progress")
        w.send("SET", "k", 4)
        go(y)
        fails(w.read(), "READONLY")
        done(cx)
        eq((role(cx), role(cy)), ("slave", "master"))
        eq(cy.call("GET", "k"), b"3")
        eq(cy.call("SET", "k", 5), "OK")
        same(cx, cy)
        eq((x.output() + y.output()).count("getting a copy"), 1)
        assert "time out exceeded, failing over." in x.output()


def test_a_target_that_says_no():
    x, y, cx, cy = pair()
    with x, y:
        cx.call("SET", "k", 1)
        same(cx, cy)
        # this server has not been told the password of the other one
        cy.call("CONFIG", "SET", "requirepass", "secret")
        w = x.conn()
        stop(y)
        cx.call("SET", "k", 2)
        eq(cx.call("FAILOVER", "TO", LOCAL, y.port), "OK")
        w.send("SET", "k", 3)
        go(y)
        eq(w.read(), "OK")
        done(cx)
        eq(role(cx), "master")
        assert "Failover target rejected the request: NOAUTH" in x.output(), x.output()
        cx.call("CONFIG", "SET", "masterauth", "wrong")
        eq(cx.call("FAILOVER"), "OK")
        done(cx)
        eq(role(cx), "master")
        cx.call("CONFIG", "SET", "masterauth", "secret")
        same(cx, cy)
        eq(cx.call("FAILOVER"), "OK")
        done(cx)
        eq((role(cx), role(cy)), ("slave", "master"))
        cy.call("SET", "k", 4)
        same(cx, cy)
        eq((x.output() + y.output()).count("getting a copy"), 1)


def test_time_brings_no_changes_while_it_waits():
    x, y, cx, cy = pair()
    with x, y:
        q, b, m, h = x.conn(), x.conn(), x.conn(), x.conn()
        for i in range(200):
            cx.call("SET", "soon%d" % i, 1, "PX", 1500)
        cx.call("HSET", "h", "f", 1, "g", 1); cx.call("HPEXPIRE", "h", 1500, "FIELDS", 1, "f")
        cx.call("QPUSH", "jobs", "a", "DELAY", 1500)
        cx.call("SET", "hits", 0)
        q.send("QPOP", "jobs", "BLOCK", 0)
        b.send("BLPOP", "list", 0)
        until(lambda: b"blocked_clients:2" in cx.call("INFO", "clients"))
        same(cx, cy)
        stop(y)
        cx.call("SET", "k", 1)
        eq(cx.call("FAILOVER"), "OK")
        at = info(cx, "master_repl_offset")
        # each of these would change something, some in a roundabout way
        m.call("MULTI"); m.call("INCR", "hits"); m.send("EXEC")
        late = []
        for c in [("EVAL", "return redis.call('INCR', 'hits')", 1, "hits"), ("FUNCTION", "LOAD", "#!lua name=lib\nredis.register_function('one', function() return 1 end)"), ("PUBLISH", "c", "m"), ("XADD", "s", "*", "a", 1), ("FLUSHALL",), ("RPUSH", "list", 1)][:4]:
            late.append(x.conn()); late[-1].send(*c)
        web = []
        t = threading.Thread(target=lambda: web.append(json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/" % x.port, data=b'["INCR","hits"]'), timeout=20))))
        t.start()
        time.sleep(1.8)
        eq(h.call("MGET", "soon1", "soon2", "hits"), [None, None, b"0"])
        eq(h.call("HGET", "h", "f"), None)
        eq(info(h, "master_repl_offset"), at)
        go(y)
        done(cx)
        eq(role(cx), "slave")
        fails(q.read(), "UNBLOCKED"); fails(b.read(), "UNBLOCKED")
        fails(m.read(), "EXECABORT Transaction discarded because of: READONLY")
        got = [c.read() for c in late]
        for r in got[:2] + got[3:]:
            assert isinstance(r, Err) and "READONLY" in r, got
        eq(got[2], 0)
        same(cx, cy)
        until(lambda: cy.call("DBSIZE") == cx.call("DBSIZE") == 4)
        eq((x.output() + y.output()).count("getting a copy"), 1)
        t.join()


def test_a_script_comes_to_its_end_first():
    x, y, cx, cy = pair()
    with x, y:
        same(cx, cy)
        w = x.conn(timeout=20)
        for s in (x, y):
            s.conn().call("CONFIG", "SET", "busy-reply-threshold", 20000)
        took = []
        for _ in range(5): t = time.time(); cx.call("EVAL", "for i = 1, 3e6 do end", 0); took.append(time.time() - t)
        n = int(2 * 3e6 / min(took))  # what takes two seconds here. Some of the five may have been held up by something else
        w.send("EVAL", "for i = 1, 20000 do redis.call('INCR', KEYS[1]) end for i = 1, %d do end redis.call('APPEND', KEYS[1], ' done') return 'done'" % n, 1, "k")
        time.sleep(0.1)
        eq(select.select([w.s], [], [], 0)[0], [])  # it still runs
        # This waits for it, as everything does. How soon after it the roles are swapped is nobody's business.
        eq(cx.call("FAILOVER"), "OK")
        eq(w.read(), b"done")
        done(cx)
        eq((role(cx), role(cy)), ("slave", "master"))
        eq(cy.call("GET", "k"), b"20000 done")
        cy.call("SET", "k", 2)
        same(cx, cy)
        eq((x.output() + y.output()).count("getting a copy"), 1)


def test_swapping_while_it_is_busy_with_reads():
    x, y, cx, cy = pair()
    with x, y:
        cx.call("SET", "k", "v")
        same(cx, cy)
        stopped = []

        def read():
            c = x.conn()
            while not stopped:
                for _ in range(64):
                    c.send("GET", "k")
                for _ in range(64):
                    eq(c.read(), b"v")
        ts = [threading.Thread(target=read) for _ in range(4)]
        for t in ts:
            t.start()
        try:
            t0 = time.time()
            eq(cx.call("FAILOVER"), "OK")
            done(cx)
            assert time.time() - t0 < 2, time.time() - t0
            eq(role(cx), "slave")
        finally:
            stopped.append(1)
            for t in ts:
                t.join()


def test_stopping_and_dying_in_the_middle():
    x, y, cx, cy = pair()
    with x, y:
        # told to stop while it waits: it stops
        stop(y)
        cx.call("SET", "k", 1)
        cx.call("CONFIG", "SET", "shutdown-timeout", 1)
        eq(cx.call("FAILOVER"), "OK")
        x.p.send_signal(signal.SIGTERM)
        x.p.wait(20)
        go(y)
        x.start()
        cx = x.conn()
        same(cx, cy)
        # the replica dies: it comes back later, and takes over then
        eq(role(cx), "master")
        stop(y)
        cx.call("SET", "k", 2)
        eq(cx.call("FAILOVER", "TO", LOCAL, y.port), "OK")
        y.p.kill(); y.p.wait()
        time.sleep(0.2)
        eq(state(cx), "waiting-for-sync")
        y.args = [*DEBUG, "--replicaof", LOCAL, str(x.port)]
        y.start()
        done(cx)
        cy = y.conn()
        eq((role(cx), role(cy)), ("slave", "master"))
        eq(cy.call("GET", "k"), b"2")
        cy.call("SET", "k", 3)
        same(cx, cy)


def hears(s, *what):
    c = s.conn()
    for w in what:
        c.call(*w)
    return c


def test_published_messages_reach_replicas():
    x, y, cx, cy = pair()
    z = Server(*DEBUG)
    with x, y, z:
        cz = z.conn()
        cz.call("REPLICAOF", LOCAL, y.port)
        same(cx, cy, cz)
        here = hears(x, ("SUBSCRIBE", "news"))
        there = [hears(s, ("SUBSCRIBE", "news"), ("PSUBSCRIBE", "n?ws")) for s in (y, z)]
        parts = [hears(s, ("SSUBSCRIBE", "news")) for s in (y, z)]
        new = y.conn(resp3=True); new.call("SUBSCRIBE", "news")
        # only those who listen where it was published are counted, as with Redis
        eq(cx.call("PUBLISH", "news", "one"), 1)
        eq(here.read(), [b"message", b"news", b"one"])
        for c in there:
            eq(c.read(), [b"message", b"news", b"one"]); eq(c.read(), [b"pmessage", b"n?ws", b"news", b"one"])
        eq(list(new.read()), [b"message", b"news", b"one"])
        eq(cx.call("SPUBLISH", "news", "two"), 0)
        for c in parts:
            eq(c.read(), [b"smessage", b"news", b"two"])
        # from a script, a transaction, over HTTP; empty, binary and large ones
        big = os.urandom(6_000_000)
        cx.call("EVAL", "return redis.call('PUBLISH', 'news', ARGV[1])", 0, "three")
        cx.call("MULTI"); cx.call("PUBLISH", "news", ""); cx.call("PUBLISH", "news", b"\0\r\n\xff"); cx.call("EXEC")
        cx.call("PUBLISH", "news", big)
        urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/publish/news" % x.port, data=b"web", method="POST")).read()
        for c in there:
            for m in (b"three", b"", b"\0\r\n\xff", big, b"web"):
                eq(c.read(), [b"message", b"news", m]); eq(c.read(), [b"pmessage", b"n?ws", b"news", m])
        # published at a replica it stays there
        eq(cy.call("PUBLISH", "news", "mine"), 3)
        eq(there[0].read()[2], b"mine"); there[0].read()
        cx.call("PUBLISH", "news", "end")
        eq([c.read()[2] for c in (there[1],)], [b"end"])
        # events are not sent on: each server makes its own
        for c in (cx, cy):
            c.call("CONFIG", "SET", "notify-keyspace-events", "KEA")
        e = hears(y, ("SUBSCRIBE", "__keyevent@0__:set"))
        cx.call("SET", "k", 1); cx.call("SET", "l", 1)
        eq([e.read()[2], e.read()[2]], [b"k", b"l"])


def test_a_message_comes_after_what_it_tells_of():
    for more in ((), ("--appendfsync", "always")):
        x, y, cx, cy = pair(*more)
        with x, y:
            same(cx, cy)
            c, r = hears(y, ("SUBSCRIBE", "c")), y.conn()

            def work():
                w = x.conn()
                for i in range(3000):
                    w.send("SET", "k", i); w.send("PUBLISH", "c", i)
                    if i % 50 == 49:
                        for _ in range(100):
                            w.read()
            t = threading.Thread(target=work); t.start()
            for i in range(3000):
                eq(c.read(), [b"message", b"c", b"%d" % i])
                if i % 20 == 0:
                    assert int(r.call("GET", "k")) >= i
            t.join()
            # a pause holds back both
            cy.call("CLIENT", "PAUSE", 300, "WRITE")
            cx.call("SET", "k", "new"); cx.call("PUBLISH", "c", "new")
            t0 = time.time()
            eq(c.read()[2], b"new")
            eq(r.call("GET", "k"), b"new")
            assert time.time() - t0 > 0.15


def test_messages_do_not_pile_up_for_a_replica_that_hangs():
    x, y, cx, cy = pair(a=("--client-output-buffer-limit", "slave 30mb 0 0"))
    with x, y:
        cx.call("SET", "k", 0)
        same(cx, cy)
        stop(y)
        t = time.time()
        d = b"x" * 1_000_000
        while info(cx, "connected_slaves") == "1" and time.time() - t < 10:
            cx.call("PUBLISH", "c", d)
        eq(info(cx, "connected_slaves"), "0")
        cx.call("SET", "k", 1)
        go(y)
        same(cx, cy)
        eq(cy.call("GET", "k"), b"1")
        c = hears(y, ("SUBSCRIBE", "c"))
        cx.call("PUBLISH", "c", "again")
        eq(c.read()[2], b"again")
        eq(y.output().count("getting a copy"), 1)


def test_clients_are_told_where_to_go():
    x, y, cx, cy = pair()
    with x, y:
        cx.call("SET", "k", 1)
        same(cx, cy)
        r, there = y.conn(), "REDIRECT 127.0.0.1:%d" % x.port
        eq(r.call("CLIENT", "CAPA", "nonsense"), "OK")
        eq(r.call("GET", "k"), b"1")
        fails(r.call("SET", "k", 2), "READONLY")
        eq(r.call("CLIENT", "CAPA", "nonsense", "REDIRECT"), "OK")
        for c in (("SET", "k", 2), ("GET", "k"), ("DBSIZE",), ("EVAL", "#!lua\nreturn 1", 0), ("MGET", "a", "b"), ("BLPOP", "l", 0)):
            eq(r.call(*c), Err(there))
        eq(r.call("PING"), "PONG"); eq(r.call("PUBLISH", "c", "m"), 0)
        r.call("MULTI"); eq(r.call("SET", "k", 2), Err(there)); fails(r.call("EXEC"), "EXECABORT")
        eq(r.call("READONLY"), "OK")
        eq(r.call("GET", "k"), b"1"); eq(r.call("SET", "k", 2), Err(there))
        r.call("MULTI"); eq(r.call("GET", "k"), "QUEUED"); eq(r.call("EXEC"), [b"1"])
        eq(r.call("READWRITE"), "OK")
        eq(r.call("GET", "k"), Err(there))
        # a transaction that was begun while this server still took changes
        w = x.conn()
        w.call("CLIENT", "CAPA", "REDIRECT"); w.call("MULTI"); w.call("SET", "k", 3)
        # while the roles are being swapped nobody can say where to go: they wait
        g, s = x.conn(), x.conn()
        for c in (g, s):
            c.call("CLIENT", "CAPA", "REDIRECT")
        stop(y)
        cx.call("SET", "k", 2)
        eq(cx.call("FAILOVER", "TO", LOCAL, y.port, "TIMEOUT", 100, "FORCE"), "OK")
        until(lambda: state(cx) == "failover-in-progress")
        g.send("GET", "k"); s.send("SET", "k", 4)
        time.sleep(0.2)
        eq(cx.call("GET", "k"), b"2")
        go(y)
        there = "REDIRECT 127.0.0.1:%d" % y.port
        eq(g.read(), Err(there)); eq(s.read(), Err(there))
        eq(w.call("EXEC"), Err(there)); fails(w.call("EXEC"), "ERR EXEC without MULTI")
        eq(r.call("GET", "k"), b"2")
        eq(g.call("RESET"), "RESET"); eq(g.call("GET", "k"), b"2")


def test_without_logs_nobody_needs_everything_again():
    """Three caches with `appendonly no`: what came last is kept in memory for those that were not as quick."""
    off = (*DEBUG, "--appendonly", "no", "--save", "")
    with Server(*off) as x, Server(*off) as y, Server(*off) as z:
        cx, cy, cz = x.conn(), y.conn(), z.conn()
        fill(cx, 50)
        for c in (cy, cz): c.call("REPLICAOF", LOCAL, x.port)
        same(cx, cy, cz)
        copies = lambda: [s.output().count("getting a copy") for s in (x, y, z)]
        eq(cx.call("FAILOVER", "TO", LOCAL, y.port), "OK"); done(cx)
        cz.call("REPLICAOF", LOCAL, y.port)
        fill(cy, 50, "more")
        same(cx, cy, cz)
        eq(copies(), [0, 1, 1])
        eq([info(cy, n, "stats") for n in ("sync_full", "sync_partial_ok")], ["0", "2"])
        # This time one of them has missed something, and the one that led is gone.
        stop(z)
        fill(cy, 50, "missed")
        same(cx, cy)
        y.kill()
        eq(cx.call("REPLICAOF", "NO", "ONE"), "OK")
        fill(cx, 20, "new")
        y.start()
        go(z)
        eq(cz.call("REPLICAOF", LOCAL, x.port), "OK")
        same(cx, cz)
        eq(copies()[2], 1)
        eq([info(cx, n, "stats") for n in ("sync_full", "sync_partial_ok")][1], "1")
        # Whoever is followed can be killed and come back: it has a snapshot by then. Its replicas would lose everything, too.
        until(lambda: any(f.startswith("snap-") and not f.endswith(".tmp") for f in os.listdir(x.dir)))
        cx.call("SET", "last", 1); same(cx, cz)
        x.kill(); x.start(); cx = x.conn()
        same(cx, cz)
        eq(cx.call("GET", "last"), b"1"); eq(cz.call("GET", "last"), b"1")
        eq(copies()[2], 1)


def test_changing_roles_in_a_transaction():
    """As Sentinel does it."""
    x, y, cx, cy = pair()
    with x, y:
        cx.call("SET", "k", 1)
        same(cx, cy)
        other = y.conn(); other.call("PING")       # so that the server knows of it
        for c in (("MULTI",), ("REPLICAOF", "NO", "ONE"), ("CLIENT", "KILL", "TYPE", "normal")):
            cy.call(*c)
        eq(cy.call("EXEC")[:2], ["OK", 1])
        eq(cy.call("SET", "k", 2), "OK")
        cy = y.conn()
        eq(role(cy), "master")
        cx.send("MULTI"); cx.send("SLAVEOF", LOCAL, y.port); cx.send("GET", "k"); cx.send("EXEC"); cx.send("SET", "k", 3); cx.send("ROLE")
        eq([cx.read() for _ in range(4)], ["OK", "QUEUED", "QUEUED", ["OK", b"1"]])
        fails(cx.read(), "READONLY"); eq(cx.read()[0], b"slave")
        same(cx, cy)
        eq(cx.call("GET", "k"), b"2")
        # not over HTTP, where nobody could wait for it
        r = json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/multi-exec" % x.port, data=b'[["REPLICAOF","NO","ONE"],["PING"]]'), timeout=5))
        assert "not allowed" in json.dumps(r), r
        eq(role(cx), "slave")


if __name__ == "__main__":
    main(globals())
