#!/usr/bin/env python3
"""Servers that follow other servers: REPLICAOF, what a replica answers, what it refuses, and how it finds its way back."""
import os, random, signal, socket, threading, time, urllib.error, urllib.request
from rig import Conn, Err, Server, digest, eq, fails, free_port, freeze, main, until

DEBUG = ("--enable-debug-command", "yes", "--threads", "2")


def info(c, name, section="replication"):
    for l in c.call("INFO", section).decode().splitlines():
        if l.startswith(name + ":"):
            return l[len(name) + 1:]


def up(c):
    return info(c, "master_link_status") == "up"


def same(*cs, seconds=10):
    """Waits until all hold the same data, and until those that follow know they are up to date."""
    until(lambda: all(info(c, "role") == "master" or up(c) for c in cs), seconds)
    until(lambda: len({bytes(str(digest(c)), "latin1") for c in cs}) == 1, seconds)


def pair(*more, a=(), b=()):
    x, y = Server(*DEBUG, *more, *a), Server(*DEBUG, *more, *b)
    cx, cy = x.conn(), y.conn()
    eq(cy.call("REPLICAOF", "127.0.0.1", x.port), "OK")
    until(lambda: up(cy))
    return x, y, cx, cy


def cut_off(c):
    """Closes the connections of all replicas."""
    n = [c.call("CLIENT", "KILL", "ID", l.split()[0][3:]) for l in c.call("CLIENT", "LIST").decode().splitlines() if "flags=S" in l]
    assert n


def fill(c, n=300, tag=""):
    for i in range(n):
        k = "%s%d" % (tag, i)
        c.call("SET", "s" + k, "v" * (i % 90)); c.call("HSET", "h" + k, "a", i, "b", "x" * (i % 70)); c.call("RPUSH", "l" + k, *range(i % 9 + 1))
        c.call("SADD", "e" + k, *range(i % 7 + 1)); c.call("ZADD", "z" + k, i, "m", i * 1.5, "n"); c.call("XADD", "x" + k, "*", "f", i)


def test_whoever_is_listed_has_everything():
    """A replica is in ROLE, and "online" in INFO, only when it has all that was there when it came, or got its copy."""
    with Server(*DEBUG) as a:
        x = a.conn(); fill(x, 4000); stop = threading.Event(); n = [0]
        def more():
            with a.conn() as c:
                while not stop.is_set(): c.call("SET", "more%d" % n[0], 1); n[0] += 1
        t = threading.Thread(target=more); t.start()
        try:
            for how in ("ROLE", "INFO", "ROLE", "INFO"):
                with Server(*DEBUG) as b:
                    y = b.conn(); before = x.call("DBSIZE"); y.call("REPLICAOF", "127.0.0.1", a.port)
                    there = (lambda: x.call("ROLE")[2]) if how == "ROLE" else (lambda: "state=online" in (info(x, "slave0") or ""))
                    end = time.time() + 20
                    while not there(): assert time.time() < end
                    assert y.call("DBSIZE") >= before, how
                until(lambda: not x.call("ROLE")[2])
        finally: stop.set(); t.join()


def test_everything_arrives():
    a, b = Server(*DEBUG), Server(*DEBUG)
    with a, b:
        x, y = a.conn(), b.conn()
        fill(x)
        x.call("JSON.SET", "doc", "$", '{"a":[1,2,{"b":null}]}'); x.call("VADD", "vec", "VALUES", 3, 1, 2, 3, "one"); x.call("PFADD", "hll", *range(500)); x.call("GEOADD", "geo", 13.3, 38.1, "p")
        x.call("XGROUP", "CREATE", "x1", "g", 0); x.call("XREADGROUP", "GROUP", "g", "me", "STREAMS", "x1", ">")
        x.call("SET", "soon", 1, "PX", 300); x.call("SET", "later", 1, "EX", 1000); x.call("HSET", "hx", "f", 1, "g", 2); x.call("HPEXPIRE", "hx", 300, "FIELDS", 1, "f")
        x.call("SELECT", 3); x.call("SET", "in three", 1); x.call("SELECT", 0)
        x.call("FUNCTION", "LOAD", "#!lua name=lib\nredis.register_function{function_name='get', callback=function(k) return redis.call('GET', k[1]) end, flags={'no-writes'}}")
        eq(y.call("REPLICAOF", "127.0.0.1", a.port), "OK")
        same(x, y)
        eq(y.call("FCALL", "get", 1, "s5"), b"vvvvv")
        eq(y.call("XPENDING", "x1", "g")[0], 1)
        assert 0 < y.call("TTL", "later") <= 1000
        # and from now on, as it happens
        fill(x, tag="more")
        x.call("MOVE", "s1", 5); x.call("SWAPDB", 3, 4); x.call("RENAME", "h2", "renamed"); x.call("COPY", "l3", "l4", "REPLACE")
        x.call("EVAL", "for i = 1, 100 do redis.call('INCRBY', 'sum', i) end return redis.call('SPOP', 'e6')", 2, "sum", "e6")
        x.call("MULTI"); x.call("INCR", "sum"); x.call("DEL", "s7", "s8"); x.call("EXEC")
        x.call("QPUSH", "jobs", "a", "DELAY", 200); x.call("QPUSH", "jobs", "b"); eq(len(x.call("QPOP", "jobs", "VISIBILITY", 300)), 1); x.call("LOCK", "lock", "me", 60000); x.call("THROTTLE", "user", 5, 1, 10)
        x.call("FUNCTION", "LOAD", "REPLACE", "#!lua name=lib\nredis.register_function{function_name='two', callback=function() return 2 end, flags={'no-writes'}}")
        same(x, y)
        until(lambda: y.call("FCALL", "two", 0) == 2)
        eq(y.call("SELECT", 4), "OK"); eq(y.call("GET", "in three"), b"1"); y.call("SELECT", 0)
        until(lambda: x.call("EXISTS", "soon", "hx") == 1 and y.call("EXISTS", "soon", "hx") == 1 and y.call("HLEN", "hx") == 1)
        same(x, y)
        x.call("FLUSHALL")
        until(lambda: y.call("DBSIZE") == 0)
        y.call("SELECT", 4)
        until(lambda: y.call("DBSIZE") == 0)
        x.call("SET", "after", 1)
        y.call("SELECT", 0)
        until(lambda: y.call("GET", "after") == b"1")


def test_a_replica_takes_no_changes():
    x, y, cx, cy = pair()
    with x, y:
        cx.call("SET", "k", 1); cx.call("RPUSH", "l", 1)
        same(cx, cy)
        no = "READONLY You can't write against a read only replica."
        for c in [("SET", "k", 2), ("DEL", "k"), ("DEL", "nothing"), ("LPOP", "l"), ("EXPIRE", "k", 5), ("FLUSHALL",), ("FLUSHDB",), ("SWAPDB", 0, 1), ("RESTORE", "a", 0, "x"), ("GETDEL", "k"), ("BLPOP", "l", 1), ("SORT", "l", "STORE", "m"),
                  ("QPUSH", "q", 1), ("LOCK", "a", "me", 1000), ("JSON.SET", "j", "$", "1"), ("EVAL", "return redis.call('SET', 'a', 1)", 0), ("FUNCTION", "LOAD", "#!lua name=lib\nredis.register_function('one', function() return 1 end)"),
                  ("EVAL", "#!lua\nreturn 1", 0), ("FUNCTION", "FLUSH"), ("REVERT", "k", 1), ("XADD", "s", "*", "a", 1), ("PFADD", "p", 1), ("MSET", "a", 1, "b", 2)]:
            r = cy.call(*c)
            assert isinstance(r, Err) and "READONLY" in r, (c, r)
        eq(cy.call("GET", "k"), b"1")
        eq(cy.call("EVAL_RO", "return redis.call('GET', KEYS[1])", 1, "k"), b"1")
        eq(cy.call("EVAL", "return redis.call('GET', KEYS[1])", 1, "k"), b"1")
        eq(cy.call("SORT_RO", "l"), [b"1"])
        # one that is refused spoils the transaction; one that was there before the change is caught at the end
        cy.call("MULTI"); eq(cy.call("SET", "k", 2), no); fails(cy.call("EXEC"), "EXECABORT")
        cy.call("MULTI"); eq(cy.call("GET", "k"), "QUEUED"); eq(cy.call("EXEC"), [b"1"])
        z = Server(*DEBUG)
        with z:
            c, d = z.conn(), z.conn()
            c.call("SET", "k", 0); c.call("MULTI"); c.call("SET", "k", 2)
            d.call("REPLICAOF", "127.0.0.1", x.port)
            fails(c.call("EXEC"), "EXECABORT Transaction discarded because of: READONLY")
            same(cx, d)
        # over HTTP and in the pipeline too
        try:
            got = urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/set/k/5" % y.port, method="POST")).read()
        except urllib.error.HTTPError as e:
            got = e.read()
        assert b"READONLY" in got, got
        cy.send("GET", "k"); cy.send("SET", "k", 9); cy.send("GET", "k")
        eq([cy.read(), cy.read(), cy.read()], [b"1", no, b"1"])
        eq(cx.call("GET", "k"), b"1")
        # what is no data may still change
        eq(cy.call("CONFIG", "SET", "maxmemory", "1mb"), "OK"); eq(cy.call("PUBLISH", "c", "m"), 0); eq(cy.call("SCRIPT", "LOAD", "return 1"), b"e0e1f9fabfc9d4800c877a703b823ac0578ff8db")


def test_waiting_clients_are_sent_away():
    a, b = Server(*DEBUG), Server(*DEBUG)
    with a, b:
        w, r, y = b.conn(), b.conn(), b.conn()
        w.send("BLPOP", "none", 0); r.send("XREAD", "BLOCK", 0, "STREAMS", "s", "$")
        until(lambda: b"blocked_clients:2" in y.call("INFO", "clients"))
        eq(y.call("REPLICAOF", "127.0.0.1", a.port), "OK")
        fails(w.read(), "UNBLOCKED"); fails(r.read(), "UNBLOCKED")
        # those who only read may wait on a replica, and get what comes in from the primary
        x = a.conn()
        x.call("XADD", "s", "1-1", "a", 1)
        same(x, y)
        r.send("XREAD", "BLOCK", 0, "STREAMS", "s", "$")
        until(lambda: b"blocked_clients:1" in y.call("INFO", "clients"))
        x.call("XADD", "s", "1-2", "a", 2)
        eq(r.read(), [[b"s", [[b"1-2", [b"a", b"2"]]]]])
        # events and invalidations too
        y.call("CONFIG", "SET", "notify-keyspace-events", "KEA")
        r.call("PSUBSCRIBE", "__keyevent@0__:*")
        t = b.conn(resp3=True)
        t.call("CLIENT", "TRACKING", "ON"); t.call("GET", "k")
        x.call("SET", "k", 5)
        eq(r.read()[3], b"k")
        eq(list(t.read()), [b"invalidate", [b"k"]])
        x.call("SET", "k", 5, "PX", 1)
        until(lambda: r.read()[2] == b"__keyevent@0__:expired")


def test_after_a_break_only_the_rest_is_sent():
    x, y, cx, cy = pair()
    with x, y:
        fill(cx, 100)
        same(cx, cy)
        copies = lambda s: s.output().count("getting a copy")
        n = copies(y)
        for how in ("stop", "kill", "net"):
            if how == "net":
                cut_off(cx)
                fill(cx, 50, how)
            else:
                getattr(y, how)()
                fill(cx, 50, how)
                y.args = [*y.args[:len(DEBUG)], "--replicaof", "127.0.0.1", str(x.port)]
                y.start()
                cy = y.conn()
                eq(info(cy, "role"), "slave")
            same(cx, cy)
        eq(copies(y), n)
        # the primary goes away and comes back
        for how in ("stop", "kill"):
            cx.call("SET", "last", how)
            until(lambda: cy.call("GET", "last") == how.encode())
            getattr(x, how)()
            until(lambda: not up(cy))
            eq(cy.call("GET", "last"), how.encode())
            fails(cy.call("SET", "last", 1), "READONLY")
            x.start()
            cx = x.conn()
            fill(cx, 20, how + "x")
            same(cx, cy)
        eq(copies(y), n)
        eq(info(cx, "connected_slaves"), "1")


def test_a_link_that_is_up_has_everything_from_before():
    """`master_link_status:up` right after a break: what was changed in the meantime is there."""
    a, b = Server(*DEBUG), Server(*DEBUG)
    d = Server(*DEBUG)
    with a, b, d:
        x, y, z = a.conn(), b.conn(), d.conn()
        fill(x, 50)
        y.call("REPLICAOF", "127.0.0.1", a.port); z.call("REPLICAOF", "127.0.0.1", b.port)
        same(x, y, z)
        for i in range(25):
            for who, port in (y, a.port), (z, b.port):
                who.call("REPLICAOF", "NO", "ONE")
                if who is z:
                    until(lambda: up(y))
                x.call("SET", "n", i)
                if who is z:
                    until(lambda: y.call("GET", "n") == b"%d" % i)
                who.call("REPLICAOF", "127.0.0.1", port)
                end = time.time() + 10
                while not up(who):
                    assert time.time() < end
                eq(who.call("GET", "n"), b"%d" % i)
        # Also when the one in between has nobody to follow any more.
        a.stop()
        until(lambda: not up(y))
        z.call("REPLICAOF", "NO", "ONE"); z.call("REPLICAOF", "127.0.0.1", b.port)
        until(lambda: up(z))
        eq(z.call("GET", "n"), b"24")
        a.start()


def test_takeover_and_back():
    x, y, cx, cy = pair()
    with x, y:
        cx.call("MSET", "a", 1, "b", 2)
        same(cx, cy)
        x.kill()
        eq(cy.call("REPLICAOF", "NO", "ONE"), "OK")
        eq(cy.call("REPLICAOF", "NO", "ONE"), "OK")
        eq(cy.call("INCR", "a"), 2)
        # the old one comes back as a replica of the new one: nothing has parted, so no copy is needed
        x.args = [*DEBUG, "--replicaof", "127.0.0.1", str(y.port)]
        x.start()
        cx = x.conn()
        same(cx, cy)
        eq(cx.call("GET", "a"), b"2")
        eq(x.output().count("getting a copy"), 0)
        # both take changes on their own: the replica takes over all from the other, and keeps its own aside
        cx.call("SLAVEOF", "NO", "ONE")
        cx.call("SET", "mine", 1); cy.call("SET", "yours", 1)
        eq(cx.call("SLAVEOF", "localhost", y.port), "OK")
        until(lambda: cx.call("GET", "yours") == b"1")
        same(cx, cy)
        eq(cx.call("EXISTS", "mine"), 0)
        eq(x.output().count("getting a copy"), 1)
        assert "/aside" in x.output() and os.listdir(os.path.join(x.dir, "aside")), x.output()


def test_a_chain():
    x, y, cx, cy = pair()
    z = Server(*DEBUG)
    with x, y, z:
        cz = z.conn()
        fill(cx, 100)
        eq(cz.call("REPLICAOF", "127.0.0.1", y.port), "OK")
        same(cx, cy, cz)
        fill(cx, 50, "next")
        same(cx, cy, cz)
        ids = {info(c, "master_replid") for c in (cx, cy, cz)}
        eq(len(ids), 1)
        fails(cz.call("SET", "a", 1), "READONLY")
        # the one in the middle takes over: the last one goes on with it
        eq(cy.call("REPLICAOF", "NO", "ONE"), "OK")
        fill(cy, 50, "own")
        same(cy, cz)
        eq(z.output().count("getting a copy"), 1)


def test_passwords():
    a = Server(*DEBUG, "--requirepass", "secret")
    b = Server(*DEBUG)
    with a, b:
        x, y = a.client("secret"), b.conn()
        x.call("SET", "k", 1)
        y.call("REPLICAOF", "127.0.0.1", a.port)
        until(lambda: "set masterauth" in b.output())
        y.call("CONFIG", "SET", "masterauth", "wrong")
        until(lambda: "WRONGPASS" in b.output())
        y.call("CONFIG", "SET", "masterauth", "secret")
        until(lambda: y.call("GET", "k") == b"1")
        # a user that may do nothing else
        eq(x.call("ACL", "SETUSER", "copy", "on", ">pw", "+follow"), "OK")
        y.call("REPLICAOF", "NO", "ONE")
        y.call("CONFIG", "SET", "masteruser", "copy", "masterauth", "pw")
        y.call("REPLICAOF", "127.0.0.1", a.port)
        x.call("SET", "k", 2)
        until(lambda: y.call("GET", "k") == b"2")
        assert b"user=copy" in x.call("CLIENT", "LIST")
        # one that may not
        eq(x.call("ACL", "SETUSER", "other", "on", ">pw", "+@all", "-@admin"), "OK")
        c = a.conn(); c.call("AUTH", "other", "pw")
        fails(c.call("FOLLOW", 1, 1, 0, 0, 0), "NOPERM"); fails(c.call("REPLICAOF", "NO", "ONE"), "NOPERM")


def test_what_goes_wrong_is_said():
    a, b = Server(*DEBUG), Server(*DEBUG)
    with a, b:
        y = b.conn()
        y.call("SET", "k", 1)
        a.conn().call("SET", "k", 2)
        eq(y.call("REPLICAOF", "127.0.0.1", a.port), "OK")
        until(lambda: y.call("GET", "k") == b"2")
        eq(y.call("REPLICAOF", "127.0.0.1", a.port), "OK Already connected to specified master")
        y.call("REPLICAOF", "127.0.0.1", b.port)
        until(lambda: "that is this server itself" in b.output())
        n = free_port()
        y.call("REPLICAOF", "127.0.0.1", n)
        until(lambda: "cannot follow 127.0.0.1:%d at the moment: Connection refused" % n in b.output())
        # some other server
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0)); s.listen()
            y.call("REPLICAOF", "127.0.0.1", s.getsockname()[1])
            c, _ = s.accept()
            # It may be Redis, so it tries again as one of its replicas would. This one is not.
            got = b""
            for word, answers in ((b"FOLLOW", 1), (b"9.0.255\r\n", 3), (b"PSYNC", 1)):
                while word not in got: got += c.recv(1000)
                c.sendall(b"-ERR unknown command\r\n" * answers)
            until(lambda: "it is no BloodKV server" in b.output())
        # and one that is none at all; the last one is only asked again after a minute
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0)); s.listen()
            y.call("REPLICAOF", "127.0.0.1", s.getsockname()[1])
            c, _ = s.accept()
            c.recv(1000); c.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            until(lambda: "makes no sense" in b.output())
            c, _ = s.accept()
            c.recv(1000); c.sendall(b"+BLOODKV 1 a b\r\nc\xff\xff\xff\xff")
            until(lambda: b.output().count("makes no sense") >= 2)
        eq(y.call("GET", "k"), b"2")
        for bad in [("localhost", "x"), ("localhost", 70000), ("", 5), ("a b", 5)]:
            fails(y.call("REPLICAOF", *bad), "ERR Invalid master")
        fails(y.call("REPLICAOF", "x"), "ERR wrong number")
        fails(y.call("FOLLOW", "NOW"), "ERR nobody asked")
        eq(y.call("REPLICAOF", "NO", "ONE"), "OK")
        eq(y.call("SET", "k", 3), "OK")


def test_what_clients_hold_on_to_when_a_copy_comes():
    a, b = Server(*DEBUG), Server(*DEBUG)
    with a, b:
        x, y, w, t, r = a.conn(), b.conn(), b.conn(), b.conn(resp3=True), b.conn()
        y.call("REPLICAOF", "127.0.0.1", free_port())
        x.call("SET", "k", 1); x.call("XADD", "s", "5-1", "a", 1)
        w.call("WATCH", "k"); w.call("MULTI"); w.call("GET", "k")
        t.call("CLIENT", "TRACKING", "ON"); t.call("GET", "k")
        r.send("XREAD", "BLOCK", 0, "STREAMS", "s", "4-0")
        until(lambda: b"blocked_clients:1" in y.call("INFO", "clients"))
        y.call("REPLICAOF", "127.0.0.1", a.port)
        # REPLICAOF does not send away those who wait on what is a replica already
        eq(r.read(), [[b"s", [[b"5-1", [b"a", b"1"]]]]])
        eq(w.call("EXEC"), None)
        eq(list(t.read()), [b"invalidate", None])
        eq(y.call("GET", "k"), b"1")


def test_a_pause_keeps_a_replica_as_it_is():
    x, y, cx, cy = pair()
    with x, y:
        cx.call("SET", "a", 1)
        same(cx, cy)
        eq(cy.call("CLIENT", "PAUSE", 60000, "WRITE"), "OK")
        was = info(cy, "slave_repl_offset")
        cx.call("SET", "a", 2)
        until(lambda: info(cy, "slave_read_repl_offset") == info(cx, "master_repl_offset"))
        time.sleep(0.2)
        eq((cy.call("GET", "a"), info(cy, "slave_repl_offset")), (b"1", was))
        eq(cy.call("CLIENT", "UNPAUSE"), "OK")
        until(lambda: cy.call("GET", "a") == b"2", 1)
        # one that ends by itself, and one with a takeover in the middle: that still counts what has arrived
        cy.call("CLIENT", "PAUSE", 300, "WRITE"); cx.call("SET", "a", 3)
        until(lambda: cy.call("GET", "a") == b"3", 2)
        cy.call("CLIENT", "PAUSE", 60000, "WRITE"); cx.call("SET", "a", 4)
        until(lambda: info(cy, "slave_read_repl_offset") == info(cx, "master_repl_offset"))
        eq(cy.call("REPLICAOF", "NO", "ONE"), "OK")
        eq(cy.call("GET", "a"), b"4")


def test_wait():
    with Server(*DEBUG) as s:
        c = s.conn()
        eq((c.call("WAIT", 0, 0), c.call("WAITAOF", 0, 0, 0)), (0, [1, 0]))
        c.call("SET", "a", 1)
        t = time.time(); eq(c.call("WAIT", 1, 100), 0); assert 0.09 < time.time() - t < 0.5, time.time() - t
        eq(c.call("WAITAOF", 1, 0, 0), [1, 0]); eq(c.call("WAITAOF", 1, 1, 50), [1, 0])
        for bad in (("x", 1), (1, "x"), (1, -1), (1, 2**63 - 1), (1, 2**63)):
            fails(c.call("WAIT", *bad), "ERR")
        for bad in ((2, 0, 0), (-1, 0, 0), (0, -1, 0), (0, 0, -1), (0, 0)):
            fails(c.call("WAITAOF", *bad), "ERR")
    x, y, cx, cy = pair()
    with x, y:
        # What WAIT confirms can be read there.
        for i in range(200):
            cx.call("SET", "k", i)
            eq(cx.call("WAIT", 1, 0), 1); eq(cy.call("GET", "k"), str(i).encode())
        eq(cx.call("WAITAOF", 1, 1, 0), [1, 1])
        fails(cy.call("WAIT", 1, 0), "ERR WAIT cannot be used with replica instances"); fails(cy.call("WAITAOF", 0, 1, 0), "ERR WAITAOF cannot be used with replica instances")
        # one that has nothing to wait for, although the replica is behind
        freeze(y.p)
        other = x.conn(); eq(other.call("INCR", "n"), 1)
        eq(cx.call("WAIT", 1, 50), 1)
        # in a script or a transaction it only counts
        eq(cx.call("INCR", "n"), 2); eq(cx.call("EVAL", "return redis.call('WAIT', 1, 0)", 0), 0)
        cx.call("MULTI"); cx.call("INCR", "n"); cx.call("WAIT", 1, 0); cx.call("WAITAOF", 0, 1, 0); eq(cx.call("EXEC")[:2], [3, 0])
        # ways to end it
        id = cx.call("CLIENT", "ID")
        blocked = lambda n: until(lambda: b"blocked_clients:%d\r" % n in other.call("INFO", "clients"))
        cx.send("WAIT", 1, 0); blocked(1); eq(other.call("CLIENT", "UNBLOCK", id), 1); eq(cx.read(), 0)
        cx.send("WAITAOF", 0, 1, 0); blocked(1); eq(other.call("CLIENT", "UNBLOCK", id, "ERROR"), 1); fails(cx.read(), "UNBLOCKED")
        gone = x.conn(); gone.call("INCR", "n"); gone.send("WAIT", 1, 0); blocked(1); gone.s.close(); blocked(0)
        many = [x.conn() for _ in range(30)]
        for i, c in enumerate(many): c.call("INCR", "n"); c.send(*(("WAIT", 1, 0) if i % 2 else ("WAITAOF", 0, 1, 0)))
        blocked(30)
        y.p.send_signal(signal.SIGCONT)
        for i, c in enumerate(many):
            r = c.read()  # nobody asked for our own disk, which may take longer than the replica's
            eq(r if i % 2 else r[1], 1)
        eq(cy.call("GET", "n"), b"34")
        # and its own demotion
        cx.call("INCR", "n"); cx.send("WAIT", 2, 0); blocked(1)
        cy.call("REPLICAOF", "NO", "ONE"); eq(other.call("REPLICAOF", "127.0.0.1", y.port), "OK")
        fails(cx.read(), "UNBLOCKED force unblock from blocking operation, instance state changed")


def test_waiting_for_files_when_the_log_is_turned_off():
    no_log = "ERR WAITAOF cannot be used when numlocal is set but appendonly is disabled."
    with Server(*DEBUG) as s:
        c, other = s.conn(), s.conn()
        c.call("INCR", "n")
        # It waits for a replica that never comes; what it wants to know of the files cannot be said any more.
        c.send("WAITAOF", 1, 1, 0)
        until(lambda: b"blocked_clients:1" in other.call("INFO", "clients"))
        eq(other.call("CONFIG", "SET", "appendonly", "no"), "OK")
        fails(c.read(), no_log); fails(c.call("WAITAOF", 1, 0, 0), no_log)
        eq(c.call("WAITAOF", 0, 1, 50), [0, 0])


def test_wait_does_not_count_old_data():
    """A replica that comes from elsewhere may be further along there. That says nothing about what it has from here."""
    x, y, z = Server(*DEBUG), Server(*DEBUG), Server(*DEBUG)
    with x, y, z:
        cx, cy, cz = x.conn(), y.conn(), z.conn()
        for i in range(200): cy.call("SET", "y%d" % i, "y" * 5000); cz.call("SET", "z%d" % i, "z" * 5000); time.sleep(0.001)
        for i in range(12):
            to, c = ((x, cx), (y, cy))[i % 2] if i else (x, cx)
            c.call("SET", "k", i)
            cz.call("REPLICAOF", "127.0.0.1", to.port)
            eq(c.call("WAIT", 1, 10000), 1)
            eq((cz.call("GET", "k"), cz.call("EXISTS", "z1")), (str(i).encode(), 0))
            cz.call("REPLICAOF", "NO", "ONE")
            for j in range(30): cz.call("INCR", "n"); time.sleep(0.0005)


def test_wait_does_not_count_a_replica_that_has_nothing_yet():
    """Changes from before there was a log have no number. A replica that is still getting its copy does not have them."""
    for _ in range(12):
        a, b = Server("--appendonly", "no", "--save", ""), Server("--appendonly", "no", "--save", "")
        with a, b:
            x, y = a.conn(), b.conn()
            y.call("REPLICAOF", "127.0.0.1", a.port)
            for k in range(20):
                x.call("SET", "k%d" % k, "v")
            eq(x.call("WAIT", 1, 0), 1)
            eq(y.call("MGET", *["k%d" % k for k in range(20)]), [b"v"] * 20)


def test_who_counts_as_a_replica():
    """One that has not caught up yet does not. This replica is made by hand."""
    with Server(*DEBUG) as x:
        c, f = x.conn(), x.conn()
        for i in range(500): c.call("SET", "k%d" % i, "v" * 200)
        eq(c.call("WAITAOF", 1, 0, 5000), [1, 0])
        eq(c.call("CONFIG", "SET", "min-replicas-to-write", 1), "OK")
        f.send("FOLLOW", 1, 7777, 0, 0, 0)
        assert f.line().startswith(b"+BLOODKV 1 ")

        def message():
            while len(f.buf) < 5: f.fill()
            n = int.from_bytes(f.buf[1:5], "little")
            while len(f.buf) < 5 + n: f.fill()
            kind, d, f.buf = f.buf[:1], f.buf[5:5 + n], f.buf[5 + n:]
            return kind, d

        kind, d = message()
        while kind == b"t": kind, d = message()
        eq(kind, b"c")
        epoch, got = int.from_bytes(d[:8], "little"), 0
        while kind != b"e":
            kind, d = message()
            if kind == b"s": got += len(d)
        assert got > 0
        seen = lambda: (info(c, "slave0").split(",")[2], info(c, "min_slaves_good_slaves"))
        top = int(info(c, "master_repl_offset"))
        for has in (0, top - 1):  # it has all bytes and takes them over; it still replays the log
            f.send("FOLLOW", "ACK", got, has, has)
            time.sleep(0.1)
            eq(seen(), ("state=send_bulk", "0")); fails(c.call("SET", "a", 1), "NOREPLICAS"); eq(c.call("WAIT", 1, 50), 0)
        f.send("FOLLOW", "ACK", got, top, top)
        until(lambda: seen() == ("state=online", "1"))
        eq(c.call("SET", "a", 1), "OK"); eq(c.call("WAIT", 1, 50), 0)
        now = info(c, "master_repl_offset"); assert int(now) > epoch
        c.send("WAIT", 1, 5000); f.send("FOLLOW", "ACK", got, now, epoch); eq(c.read(), 1)
        eq(c.call("WAITAOF", 1, 1, 50), [1, 0]); f.send("FOLLOW", "ACK", got, now, now); eq(c.call("WAITAOF", 1, 1, 5000), [1, 1])
        f.close()
        until(lambda: info(c, "connected_slaves") == "0"); fails(c.call("SET", "a", 1), "NOREPLICAS")


def test_what_a_replica_says_of_itself():
    """What it holds from elsewhere is nothing its new primary may count on. This primary is made by hand."""
    with Server(*DEBUG) as y, socket.socket() as s:
        c = y.conn()
        for i in range(50): c.call("SET", "own", i); time.sleep(0.002)
        s.bind(("127.0.0.1", 0)); s.listen()
        c.call("REPLICAOF", "127.0.0.1", s.getsockname()[1])
        p, _ = s.accept(); p.settimeout(5)
        f = Conn.__new__(Conn); f.s, f.buf = p, b""
        hello = f.read(); eq((hello[:2], int(hello[3]) > 10), ([b"FOLLOW", b"1"], True))
        p.sendall(b"+BLOODKV 1 %s %s\r\n" % (b"a" * 40, b"a" * 40))
        for _ in range(3): eq(f.read(), [b"FOLLOW", b"ACK", b"0", b"0", b"0"])
        # and when its own log goes on here, it is
        p.sendall(b"h" + bytes(4))
        while (r := f.read())[3] == b"0": pass
        eq(r, [b"FOLLOW", b"ACK", b"0", hello[3], hello[3]])


def test_answers_go_on_after_a_copy():
    """With `always` an answer waits until what its client wrote is on disk. The numbers of a copy may be
    lower than those of the data that was here, and then nothing is left to wait for."""
    always = DEBUG + ("--appendfsync", "always")
    with Server(*always) as a, Server(*always) as b:
        c, other = b.conn(), b.conn()
        for i in range(30): eq(c.call("SET", "own", i), "OK")
        a.conn().call("SET", "k", 1)
        c.send("REPLICAOF", "127.0.0.1", a.port)
        until(lambda: other.call("GET", "k") == b"1")
        eq([c.read(), c.call("GET", "k"), c.call("GET", "own")], ["OK", b"1", None])
        eq(c.call("REPLICAOF", "NO", "ONE"), "OK")
        eq([c.call("SET", "own", 1), c.call("WAITAOF", 1, 0, 3000)], ["OK", [1, 0]])


def test_nothing_gets_between_the_messages():
    """What a replica says is never answered: anything that is no message would end the connection."""
    x, y, cx, cy = pair("--busy-reply-threshold", "20", "--min-replicas-to-write", "1")
    with x, y:
        other, ops = x.conn(), x.conn()
        slow = "redis.call('SET', KEYS[1], 1) for i = 1, 1500000 do redis.call('GET', KEYS[1]) end return redis.call('INCR', KEYS[1])"
        until(lambda: not isinstance(cx.call("SET", "a", 1), Err))
        cx.send("EVAL", slow, 1, "k")
        until(lambda: isinstance(other.call("GET", "a"), Err)); fails(other.call("GET", "a"), "BUSY")
        eq(cx.read(), 2); eq(cx.call("WAIT", 1, 3000), 1); eq(cy.call("GET", "k"), b"2")
        eq(y.output().count("connected to"), 1)
        # nor when its user may do less than before, or it asks for something
        ops.call("ACL", "SETUSER", "default", "-follow"); time.sleep(0.7)
        eq([cx.call("SET", "a", 2), cx.call("WAIT", 1, 3000)], ["OK", 1])
        eq(y.output().count("connected to"), 1)
        ops.call("ACL", "SETUSER", "default", "+follow")
        with socket.create_connection(("127.0.0.1", x.port), 3) as s:
            f = Conn.__new__(Conn); f.s, f.buf = s, b""
            f.send("FOLLOW", 1, 7777, 0, 0, 0); assert f.read().startswith("BLOODKV 1 ")
            for bad in (["PING"], ["NOSUCH"], ["GET", "a"], ["FOLLOW", "ACK"], ["FOLLOW", 1, 7777, 0, 0, 0], ["MULTI"], ["SUBSCRIBE", "x"]): f.send(*bad)
            got, end = b"", time.time() + 1.5
            while time.time() < end:
                s.settimeout(0.2)
                try: got += f.buf + s.recv(65536); f.buf = b""
                except TimeoutError: pass
            kinds, at = [], 0
            while at + 5 <= len(got): kinds.append(got[at:at + 1]); at += 5 + int.from_bytes(got[at + 1:at + 5], "little")
            eq((at, set(kinds) <= {b"c", b"s", b"e", b"l", b"t"}, b"e" in kinds), (len(got), True, True))


def test_no_changes_without_replicas():
    x, y, cx, cy = pair()
    with x, y:
        NO = "NOREPLICAS Not enough good replicas to write."
        eq(cx.call("CONFIG", "SET", "min-slaves-to-write", 1, "min-slaves-max-lag", 1), "OK"); eq(cx.call("CONFIG", "GET", "min-replicas-to-write")[1], b"1")
        until(lambda: cx.call("SET", "a", 1) == "OK"); eq(info(cx, "min_slaves_good_slaves"), "1")
        # it does not apply on a replica, and what comes from the primary is no change of its own
        cy.call("CONFIG", "SET", "min-replicas-to-write", 3); cx.call("SET", "a", 2); until(lambda: cy.call("GET", "a") == b"2"); fails(cy.call("SET", "a", 3), "READONLY")
        freeze(y.p)
        until(lambda: cx.call("INCR", "n") == NO, 5)
        eq(info(cx, "min_slaves_good_slaves"), "0")
        eq(cx.call("GET", "a"), b"2")
        eq(cx.call("EVAL", "return redis.call('GET', KEYS[1])", 1, "a"), b"2"); fails(cx.call("EVAL", "return redis.call('SET', KEYS[1], 5)", 1, "a"), NO); fails(cx.call("EVAL", "#!lua\nreturn 1", 0), NO)
        fails(cx.call("FUNCTION", "FLUSH"), NO); fails(cx.call("BLPOP", "l", 1), NO)
        cx.call("MULTI"); cx.call("GET", "a"); eq(cx.call("EXEC"), [b"2"])
        cx.call("MULTI"); fails(cx.call("SET", "a", 3), NO); fails(cx.call("EXEC"), "EXECABORT")
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/set/a/5" % x.port)
            raise AssertionError("written")
        except urllib.error.HTTPError as e:
            assert NO in e.read().decode()
        eq(cx.call("CONFIG", "SET", "min-replicas-max-lag", 0), "OK"); eq(cx.call("SET", "a", 4), "OK"); cx.call("CONFIG", "SET", "min-replicas-max-lag", 1)
        # one that leaves between a command and its EXEC
        y.p.send_signal(signal.SIGCONT)
        good = lambda n: until(lambda: info(x.conn(), "min_slaves_good_slaves") == n)
        good("1")
        cx.call("MULTI"); eq(cx.call("SET", "a", 5), "QUEUED"); y.kill()
        good("0")
        fails(cx.call("EXEC"), "EXECABORT Transaction discarded because of: " + NO); eq(cx.call("GET", "a"), b"4")
        fails(cx.call("SET", "a", 5), NO)
        eq(cx.call("CONFIG", "SET", "min-replicas-to-write", 0), "OK"); eq(cx.call("SET", "a", 5), "OK")
        y.start(); y.conn().call("REPLICAOF", "127.0.0.1", x.port); same(cx, y.conn())


def test_what_there_is_to_know_about_them():
    x, y, cx, cy = pair()
    with x, y:
        cx.call("SET", "a", 1); same(cx, cy)
        syncs = lambda: tuple(int(info(cx, "sync_" + n, "stats")) for n in ("full", "partial_ok", "partial_err"))
        eq(syncs(), (1, 0, 0))
        assert b"flags=S" in cx.call("CLIENT", "LIST", "TYPE", "replica"); assert b"flags=S" not in cx.call("CLIENT", "LIST", "TYPE", "normal")
        eq(cx.call("CLIENT", "KILL", "TYPE", "normal"), 0)
        for n, kind in enumerate(("replica", "slave")):
            eq(cx.call("CLIENT", "KILL", "TYPE", kind), 1)
            until(lambda: syncs() == (1, n + 1, 0))
            same(cx, cy)
        eq((info(cx, "connected_slaves"), info(cx, "connected_clients", "clients")), ("1", "1"))
        # one that has something else of its own
        cy.call("REPLICAOF", "NO", "ONE"); cy.call("SET", "b", 1); cx.call("SET", "c", 1); cy.call("REPLICAOF", "127.0.0.1", x.port)
        same(cx, cy)
        eq(syncs(), (2, 2, 1))


def test_stopping_waits_for_replicas():
    """So that one of them can take over and nothing is missing."""
    for how in ("signal", "command", "without a log"):
        x, y, cx, cy = pair(a=["--appendonly", "no"] if how == "without a log" else [])
        with x, y:
            cx.call("SET", "k", 1)
            until(lambda: cy.call("GET", "k") == b"1")
            freeze(y.p)
            for i in range(300): cx.call("INCR", "k")
            other, third, writer = x.conn(), x.conn(), x.conn()
            fails(other.call("SHUTDOWN", "ABORT"), "ERR No shutdown in progress."); fails(other.call("SHUTDOWN", "ABORT", "NOW"), "ERR syntax error")
            assert "shutdown_in_milliseconds" not in other.call("INFO").decode()
            if how == "signal": x.p.send_signal(signal.SIGTERM)
            else: cx.send("SHUTDOWN"); third.send("SHUTDOWN")
            ms = until(lambda: info(other, "shutdown_in_milliseconds", "server")); assert 8000 < int(ms) <= 10000, ms
            # it can still be read from, changes wait
            eq(other.call("GET", "k"), b"301"); writer.send("INCR", "k")
            time.sleep(0.1); eq(other.call("GET", "k"), b"301"); assert x.p.poll() is None
            if how == "command":
                eq(other.call("SHUTDOWN", "ABORT"), "OK")
                for c in (cx, third): fails(c.read(), "ERR Errors trying to SHUTDOWN. Check logs.")
                eq(writer.read(), 302); assert info(other, "shutdown_in_milliseconds", "server") is None
                cx.send("SHUTDOWN"); time.sleep(0.1); assert x.p.poll() is None
            y.p.send_signal(signal.SIGCONT)
            eq(x.p.wait(5), 0)
            eq(cy.call("REPLICAOF", "NO", "ONE"), "OK"); eq(cy.call("GET", "k"), b"302" if how == "command" else b"301")
            assert "waiting for replicas before stopping: 127.0.0.1:%d" % y.port in x.output(), x.output()
            x.start()
    # not for ever, and not when told so
    x, y, cx, cy = pair(a=["--shutdown-timeout", "1"])
    with x, y:
        freeze(y.p); cx.call("INCR", "k")
        t = time.time(); x.p.send_signal(signal.SIGTERM); eq(x.p.wait(5), 0); assert 0.9 < time.time() - t < 2, time.time() - t
        assert "stopping, although not every replica has the last changes: 127.0.0.1:%d" % y.port in x.output(), x.output()
        for first, then in (("NOW", None), (None, "NOW"), ("FORCE", "NOW")): # FORCE alone waits, too
            y.p.send_signal(signal.SIGCONT); x.start(); cx = x.conn(); until(lambda: info(cx, "connected_slaves") == "1"); cx.call("CONFIG", "SET", "shutdown-timeout", 30)
            cx.call("INCR", "k"); eq(cx.call("WAIT", 1, 5000), 1)
            freeze(y.p); cx.call("INCR", "k")
            t = time.time(); cx.send("SHUTDOWN", *([first] if first else []))
            if then: time.sleep(0.2); eq(x.p.poll(), None); x.conn().send("SHUTDOWN", then)
            eq(x.p.wait(5), 0); assert time.time() - t < 1.5, time.time() - t
        y.p.send_signal(signal.SIGCONT)
        x.start()


def test_functions_come_and_go():
    x, y, cx, cy = pair()
    with x, y:
        lib = "#!lua name=lib\nredis.register_function{function_name='one', callback=function() return 1 end%s}"
        cx.call("FUNCTION", "LOAD", lib % ", flags={'no-writes'}")
        until(lambda: cy.call("FCALL", "one", 0) == 1)
        cx.call("FUNCTION", "LOAD", "REPLACE", lib % "")
        until(lambda: isinstance(cy.call("FCALL", "one", 0), Err))
        fails(cy.call("FCALL", "one", 0), "READONLY You can't write against a read only replica.")
        d = cx.call("FUNCTION", "DUMP")
        cx.call("FUNCTION", "DELETE", "lib")
        until(lambda: cy.call("FUNCTION", "LIST") == [])
        cx.call("FUNCTION", "RESTORE", d)
        until(lambda: len(cy.call("FUNCTION", "LIST")) == 1)
        cx.call("FUNCTION", "FLUSH")
        until(lambda: cy.call("FUNCTION", "LIST") == [])
        for bad in (("LOAD", lib % ""), ("DELETE", "lib"), ("FLUSH",), ("RESTORE", d)):
            fails(cy.call("FUNCTION", *bad), "READONLY")


def test_a_function_is_there_before_what_it_writes():
    """What the function wrote and the function itself come in one go. Whoever sees the one has the other, and with it what is true of it: that it writes."""
    x, y, cx, cy = pair()
    with x, y:
        lib = "#!lua name=lib\nredis.register_function{function_name='one', callback=function(k) return %s end%s}"
        for i in range(60):
            cx.call("FUNCTION", "LOAD", "REPLACE", lib % ("'reads'", ", flags={'no-writes'}")); until(lambda: cy.call("FCALL", "one", 1, "x") == b"reads")
            cx.many([("FUNCTION", "LOAD", "REPLACE", lib % ("redis.call('SET', k[1], %d)" % i, "")), ("FCALL", "one", 1, "x"), *(("SET", "k%d" % n, i) for n in range(300))])
            while True:
                seen, said = cy.many([("GET", "x"), ("FCALL", "one", 1, "x")])
                if seen == b"%d" % i: break
            eq(str(said), "READONLY You can't write against a read only replica.")
        # Many at once, and none at all.
        cx.many([("FUNCTION", "LOAD", "#!lua name=l%d\nredis.register_function('f%d', function() return %d end)" % (n, n, n)) for n in range(50)]); cx.call("SET", "x", "fifty"); until(lambda: cy.call("GET", "x") == b"fifty"); eq(len(cy.call("FUNCTION", "LIST")), 51)
        cx.many([("FUNCTION", "FLUSH"), ("SET", "x", "none")]); until(lambda: cy.call("GET", "x") == b"none"); eq(cy.call("FUNCTION", "LIST"), [])


def test_reload_on_a_replica():
    x, y, cx, cy = pair()
    with x, y:
        stop = threading.Event()

        def write():
            c, i = x.conn(), 0
            while not stop.is_set():
                i += 1
                c.call("INCR", "n"); c.call("RPUSH", "l", i); c.call("LTRIM", "l", -50, -1)
        t = threading.Thread(target=write)
        t.start()
        try:
            for how in (("RELOAD",), ("LOADAOF",)) * 5:
                eq(cy.call("DEBUG", *how), "OK")
                time.sleep(0.02)
        finally:
            stop.set()
            t.join()
        same(cx, cy)
        fails(cy.call("SET", "a", 1), "READONLY")


def test_settings():
    x, y, cx, cy = pair()
    with x, y:
        conf = lambda c, n: c.call("CONFIG", "GET", n)[1].decode()
        eq(conf(cy, "replicaof"), "127.0.0.1 %d" % x.port); eq(conf(cy, "slaveof"), "127.0.0.1 %d" % x.port); eq(conf(cx, "replicaof"), "")
        fails(cy.call("CONFIG", "SET", "replicaof", "localhost 5"), "ERR"); fails(cy.call("CONFIG", "SET", "replica-read-only", "no"), "ERR")
        eq(cy.call("CONFIG", "SET", "replica-priority", 7, "replica-announce-port", 99), "OK")
        eq(info(cy, "slave_priority"), "7")
        role = cy.call("ROLE")
        eq(role[:4], [b"slave", b"127.0.0.1", x.port, b"connected"])
        until(lambda: [i[:2] for i in cx.call("ROLE")[2]] == [[b"127.0.0.1", str(y.port).encode()]])
        cy.call("CONFIG", "SET", "replica-announce-ip", "db2.example", "slave-announce-port", 7777, "primaryuser", "", "primaryauth", ""); cut_off(cx)
        until(lambda: [i[:2] for i in cx.call("ROLE")[2]] == [[b"db2.example", b"7777"]])
        cx.call("SET", "a", 1)
        until(lambda: cx.call("ROLE")[1] == cy.call("ROLE")[4] == int(cx.call("ROLE")[2][0][2]))
        eq(cy.call("HELLO", 3)[b"role"], b"replica")
        # with no answer from the primary
        cy.call("CONFIG", "SET", "replica-serve-stale-data", "no")
        eq(cy.call("GET", "a"), b"1")
        x.kill()
        until(lambda: not up(cy))
        fails(cy.call("GET", "a"), "MASTERDOWN"); eq(cy.call("INFO", "replication")[:13], b"# Replication")
        fails(cy.call("EVAL", "return 1", 0), "MASTERDOWN"); fails(cy.call("PING"), "MASTERDOWN")
        eq((cy.call("ECHO", "x"), cy.call("WATCH", "a"), cy.call("UNWATCH"), cy.call("EVAL", "#!lua flags=allow-stale,no-writes\nreturn redis.call('ECHO', 'x')", 0)), (b"x", "OK", "OK", b"x"))
        eq(cy.call("EVAL", "#!lua flags=allow-stale,no-writes\nreturn 1", 0), 1)
        fails(cy.call("EVAL", "#!lua flags=allow-stale,no-writes\nreturn redis.call('GET', KEYS[1])", 1, "a"), "ERR Can not execute the command on a stale replica")
        cy.call("CONFIG", "SET", "replica-serve-stale-data", "yes")
        cy.call("MULTI"); cy.call("GET", "a"); y.conn().call("CONFIG", "SET", "replica-serve-stale-data", "no")
        fails(cy.call("EXEC"), "EXECABORT Transaction discarded because of: MASTERDOWN"); fails(cy.call("EXEC"), "ERR EXEC without MULTI")
        cy.call("CONFIG", "SET", "replica-serve-stale-data", "yes")
        eq(cy.call("GET", "a"), b"1")
        assert int(info(cy, "master_link_down_since_seconds")) >= 0
        x.start()
        same(x.conn(), cy)
    # written to the file, and read from there
    path = os.path.join(y.dir, "my.conf")
    open(path, "w").write("replicaof 127.0.0.1 %d\nenable-debug-command yes\n" % x.port)
    y.conf, y.args = [path], []
    with x, y:
        x.start(); y.start()
        cx, cy = x.conn(), y.conn()
        cx.call("SET", "b", 1)
        same(cx, cy)
        eq(cy.call("REPLICAOF", "NO", "ONE"), "OK"); eq(cy.call("CONFIG", "REWRITE"), "OK")
        assert "replicaof 127" not in open(path).read(), open(path).read()
        eq(cy.call("REPLICAOF", "localhost", x.port), "OK"); eq(cy.call("CONFIG", "REWRITE"), "OK")
        assert "replicaof \"localhost %d\"" % x.port in open(path).read() or "replicaof localhost %d" % x.port in open(path).read(), open(path).read()


def test_without_files_of_its_own():
    x, y, cx, cy = pair(b=("--appendonly", "no", "--save", ""))
    with x, y:
        fill(cx, 100)
        same(cx, cy)
        cut_off(cx)
        fill(cx, 100, "more")
        same(cx, cy)
        eq(y.output().count("getting a copy"), 1)
        assert not [f for f in os.listdir(y.dir) if f.endswith(".log")], os.listdir(y.dir)
        cy.call("REPLICAOF", "NO", "ONE")
        eq(cy.call("SET", "own", 1), "OK")


def test_a_primary_without_a_log():
    """`appendonly no` stands in many a redis.conf. A log for the replicas is kept all the same, as long as there are any."""
    off = ("--appendonly", "no", "--save", "")
    x, y, z = Server(*DEBUG, *off), Server(*DEBUG, *off), Server(*DEBUG)
    with x, y, z:
        cx, cy, cz = x.conn(), y.conn(), z.conn()
        fill(cx, 100)
        logs = lambda s: [f for f in os.listdir(s.dir) if f.startswith("log-")]
        eq(logs(x), [])
        eq(cy.call("REPLICAOF", "127.0.0.1", x.port), "OK")
        same(cx, cy)
        eq(cz.call("REPLICAOF", "127.0.0.1", y.port), "OK")
        same(cx, cy, cz)
        assert b"aof_enabled:0" in cx.call("INFO", "persistence")
        fill(cx, 50, "more")
        same(cx, cy, cz)
        assert logs(x) and logs(y)
        cut_off(cx); cut_off(cy)
        fill(cx, 50, "again")
        same(cx, cy, cz)
        eq([s.output().count("getting a copy") for s in (y, z)], [1, 1])
        # Switching it off now makes no difference to them.
        eq(cx.call("CONFIG", "SET", "appendonly", "yes"), "OK"); cx.call("SET", "a", 1); time.sleep(0.1)
        eq(cx.call("CONFIG", "SET", "appendonly", "no"), "OK"); cx.call("SET", "a", 2)
        same(cx, cy, cz)
        # Once they have all left for good, so does the log.
        eq(cx.call("CONFIG", "SET", "repl-backlog-ttl", 1), "OK")
        cy.call("REPLICAOF", "NO", "ONE")
        time.sleep(1.5)
        size = lambda: sum(os.path.getsize(os.path.join(x.dir, f)) for f in logs(x))
        n = size()
        fill(cx, 50, "alone")
        time.sleep(0.2)
        eq(size(), n)
        cy.call("REPLICAOF", "127.0.0.1", x.port)
        same(cx, cy, cz)


def test_a_primary_that_only_makes_snapshots():
    """What was changed before the first replica came is in no log, and in the snapshot only if there was a new one."""
    for saved in (False, True):
        with Server(*DEBUG, "--appendonly", "no", "--save", "3600 1000000") as x, Server(*DEBUG) as y:
            cx, cy, other = x.conn(), y.conn(), y.conn()
            if saved:
                cx.call("SET", "k", "old"); eq(cx.call("SAVE"), "OK")
            cx.call("SET", "k", "new")
            for i in range(300): cx.call("MSET", *sum(([f"{i}:{j}", "x" * 100] for j in range(100)), []))
            seen = set()
            cy.call("REPLICAOF", "127.0.0.1", x.port)
            until(lambda: seen.add(str(other.call("GET", "k"))) or up(cy))
            same(cx, cy)
            eq(cy.call("DBSIZE"), cx.call("DBSIZE"))
            assert str(b"old") not in seen, seen
            eq(y.output().count("getting a copy"), 1)


def test_what_ran_without_a_log_leaves_nothing_behind():
    """Commands that are logged as something else: what they came to while there was no log must not turn up in it later."""
    with Server(*DEBUG, "--appendonly", "no", "--save", "", "--threads", "1") as x, Server(*DEBUG) as y:
        cx, cy = x.conn(), y.conn()
        for k in "abc": cx.call("SADD", k, *range(100))
        for _ in range(5): cx.call("SPOP", "a")
        cx.call("LOCK", "lock", "me", 60000); cx.call("XADD", "s", "MAXLEN", "~", 5, "*", "f", 1)
        cy.call("REPLICAOF", "127.0.0.1", x.port)
        same(cx, cy)
        cx.call("SPOP", "b"); cx.call("SPOP", "a", 3)
        same(cx, cy)
        eq([cy.call("SCARD", k) for k in "abc"], [92, 99, 100])


def test_a_primary_with_a_limit():
    x, y, cx, cy = pair(a=("--maxmemory", "6mb", "--maxmemory-policy", "allkeys-lru"), b=("--maxmemory", "1mb", "--maxmemory-policy", "allkeys-lru"))
    with x, y:
        for i in range(3000):
            cx.call("SET", "k%d" % i, "x" * 3000)
        same(cx, cy)
        n = cx.call("DBSIZE")
        assert 300 < n < 3000 and cy.call("DBSIZE") == n, n
        assert b"evicted_keys:0" in cy.call("INFO", "stats")


def test_copying_while_it_changes():
    """Several replicas come and go while clients write and snapshots and new files begin."""
    x = Server(*DEBUG, "--save", "1 1000")
    ys = [Server(*DEBUG) for _ in range(3)]
    with x, ys[0], ys[1], ys[2]:
        stop = threading.Event()

        def write(n):
            c, r = x.conn(), random.Random(n)
            while not stop.is_set():
                for _ in range(100):
                    k = r.randrange(3000)
                    c.send("SET", "s%d" % k, "v" * r.randrange(2000)); c.send("HINCRBY", "h%d" % (k % 100), k, 1); c.send("RPUSH", "l%d" % (k % 50), k); c.send("LTRIM", "l%d" % (k % 50), -100, -1); c.send("PEXPIRE", "s%d" % (k // 2), r.randrange(1, 900))
                for _ in range(500):
                    c.read()
        ts = [threading.Thread(target=write, args=(i,)) for i in range(2)]
        [t.start() for t in ts]
        try:
            c = x.conn()
            cs = [y.conn(timeout=20) for y in ys]
            for r in range(6):
                for i, y in enumerate(cs):
                    if (r + i) % 3 == 0:
                        y.call("REPLICAOF", "NO", "ONE"); y.call("SET", "of its own", r)
                    y.call("REPLICAOF", "127.0.0.1", x.port)
                if r % 2:
                    c.call("BGSAVE")
                time.sleep(0.5)
        finally:
            stop.set()
            [t.join() for t in ts]
        same(c, *cs, seconds=20)


def test_a_replica_that_stands_still():
    x, y, cx, cy = pair(a=("--repl-timeout", "2"))
    with x, y:
        cx.call("SET", "a", 1)
        same(cx, cy)
        freeze(y.p)
        t = time.time()
        for i in range(400):
            cx.call("SET", "big%d" % (i % 40), os.urandom(100_000))
        assert time.time() - t < 8
        until(lambda: info(cx, "connected_slaves") == "0", 10)
        used = [int(l.split(b":")[1]) for l in cx.call("INFO", "memory").split(b"\r\n") if l.startswith(b"used_memory:")][0]
        assert used < 40_000_000, used
        y.p.send_signal(signal.SIGCONT)
        same(cx, cy, seconds=20)
        eq(y.output().count("getting a copy"), 1)


def test_time_travel_on_a_replica():
    x, y, cx, cy = pair()
    with x, y:
        for i in range(5):
            cx.call("SET", "k", i); time.sleep(0.03)
        same(cx, cy)
        h = lambda c: [e[-1] for e in c.call("HISTORY", "k")]
        eq(len(h(cy)), len(h(cx)))
        eq(cy.call("HISTORY", "k"), cx.call("HISTORY", "k"))


if __name__ == "__main__":
    main(globals())
