#!/usr/bin/env python3
"""Servers that follow other servers: REPLICAOF, what a replica answers, what it refuses, and how it finds its way back."""
import os, random, signal, socket, threading, time, urllib.error, urllib.request
from rig import Conn, Err, Server, eq, fails, free_port, main, until

DEBUG = ("--enable-debug-command", "yes", "--threads", "2")


def info(c, name):
    for l in c.call("INFO", "replication").decode().splitlines():
        if l.startswith(name + ":"):
            return l[len(name) + 1:]


def up(c):
    return info(c, "master_link_status") == "up"


def same(*cs, seconds=10):
    """Waits until all hold the same data, and until those that follow know they are up to date."""
    until(lambda: all(info(c, "role") == "master" or up(c) for c in cs), seconds)
    until(lambda: len({bytes(str(c.call("DEBUG", "DIGEST")), "latin1") for c in cs}) == 1, seconds)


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
    a, b = Server(*DEBUG, "--appendonly", "no", "--save", ""), Server(*DEBUG)
    with a, b:
        y = b.conn()
        y.call("SET", "k", 1)
        y.call("REPLICAOF", "127.0.0.1", a.port)
        until(lambda: "can only be followed with appendonly yes" in b.output())
        eq(y.call("GET", "k"), b"1")
        a.conn().call("CONFIG", "SET", "appendonly", "yes")
        a.conn().call("SET", "k", 2)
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
            c.recv(1000); c.sendall(b"-ERR unknown command 'FOLLOW', with args beginning with: '1' \r\n")
            until(lambda: "it is no BloodKV server" in b.output())
            c, _ = s.accept()
            c.recv(1000); c.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            until(lambda: "makes no sense" in b.output())
            c, _ = s.accept()
            c.recv(1000); c.sendall(b"+BLOODKV 1 a b\r\nc\xff\xff\xff\xff")
            until(lambda: b.output().count("makes no sense") >= 2)
        eq(y.call("GET", "k"), b"2")
        for bad in [("localhost", "x"), ("localhost", 0), ("localhost", 70000), ("", 5), ("a b", 5)]:
            fails(y.call("REPLICAOF", *bad), "ERR Invalid master")
        fails(y.call("REPLICAOF", "x"), "ERR wrong number")
        y.call("MULTI"); fails(y.call("REPLICAOF", "NO", "ONE"), "ERR"); y.call("DISCARD")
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
        eq([i[:2] for i in cx.call("ROLE")[2]], [[b"127.0.0.1", str(y.port).encode()]])
        cx.call("SET", "a", 1)
        until(lambda: cx.call("ROLE")[1] == cy.call("ROLE")[4] == int(cx.call("ROLE")[2][0][2]))
        eq(cy.call("HELLO", 3)[b"role"], b"replica")
        # with no answer from the primary
        cy.call("CONFIG", "SET", "replica-serve-stale-data", "no")
        eq(cy.call("GET", "a"), b"1")
        x.kill()
        until(lambda: not up(cy))
        fails(cy.call("GET", "a"), "MASTERDOWN"); eq(cy.call("INFO", "replication")[:13], b"# Replication")
        fails(cy.call("EVAL", "return 1", 0), "MASTERDOWN")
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
        fails(Server.conn(y).call("FOLLOW", 1, 1, 0, 0, 0), "ERR a server can only be followed")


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
        y.p.send_signal(signal.SIGSTOP)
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


main(globals())
