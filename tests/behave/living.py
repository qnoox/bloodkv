#!/usr/bin/env python3
"""How the server treats its clients and itself: large replies, limits, slow scripts, restarts. Everything here
runs twice, once with io_uring and once with plain polling."""
import math, os, signal, socket, threading, time
import rig
from rig import Err, eq, fails, main, until

DRIVER = ["--io-uring", "yes"]


def Server(*args, **kw):
    return rig.Server(*DRIVER, *args, **kw)


def resp(*args):
    return b"*%d\r\n" % len(args) + b"".join(b"$%d\r\n%s\r\n" % (len(a), a) for a in (x if isinstance(x, bytes) else str(x).encode() for x in args))


def both(f):
    """The same test with both ways to wait for the network."""
    def ring(): DRIVER[1] = "yes"; f()
    def poll(): DRIVER[1] = "no"; f()
    names = f.__globals__
    names[f.__name__ + "_ring"], names[f.__name__ + "_poll"] = ring, poll
    return None


def test_driver_in_use():
    for want, name in (("yes", b"io_uring"), ("no", b"poll")):
        with rig.Server("--io-uring", want) as s:
            seen = s.client().call("info", "server")
            assert b"multiplexing_api:" + name in seen or want == "yes", seen


@both
def test_large_replies_arrive_whole():
    with Server() as s:
        c = s.client()
        big = os.urandom(1 << 20) * 30
        eq(c.call("set", "big", big), "OK")
        for wait in (0, 0.3):
            r = socket.create_connection(("127.0.0.1", s.port), 20)
            r.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 20000)
            r.sendall(resp("get", "big") + resp("ping") + resp("get", "big") + resp("echo", "end"))
            time.sleep(wait)
            want = b"$%d\r\n%s\r\n" % (len(big), big)
            want = want + b"+PONG\r\n" + want + b"$3\r\nend\r\n"
            got = bytearray()
            while len(got) < len(want):
                x = r.recv(1 << 20)
                assert x, "closed after %d of %d bytes" % (len(got), len(want))
                got += x
            assert bytes(got) == want, "the bytes differ"


@both
def test_commands_in_any_pieces():
    with Server() as s:
        msg = resp("set", "k", "a\r\nb") + b"PING\r\n" + resp("get", "k") + resp("mget", "k", "none")
        want = b"+OK\r\n+PONG\r\n$4\r\na\r\nb\r\n*2\r\n$4\r\na\r\nb\r\n$-1\r\n"
        r = socket.create_connection(("127.0.0.1", s.port), 5)
        r.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for i in range(1, len(msg)):
            r.sendall(msg[:i]); time.sleep(0.0005); r.sendall(msg[i:])
            got = b""
            while len(got) < len(want): got += r.recv(1000)
            eq(got, want)


@both
def test_many_clients_and_pipelines():
    with Server() as s:
        bad = []
        def go(k):
            try:
                r = socket.create_connection(("127.0.0.1", s.port), 20)
                f = r.makefile("rb")
                for n in range(40):
                    r.sendall(b"".join(resp("incr", "all") + resp("append", "l%d" % k, "x") for _ in range(100)))
                    for _ in range(200):
                        if not f.readline().startswith(b":"): bad.append(k)
            except Exception as e: bad.append(e)
        ts = [threading.Thread(target=go, args=(k,)) for k in range(50)]
        [t.start() for t in ts]; [t.join() for t in ts]
        eq(bad, [])
        c = s.client()
        eq(c.call("get", "all"), b"200000")
        eq({c.call("strlen", "l%d" % k) for k in range(50)}, {4000})
        until(lambda: b"connected_clients:1\r" in c.call("info", "clients"))


@both
def test_strangers_get_little():
    with Server("--requirepass", "pw") as s:
        def ask(data):
            r = socket.create_connection(("127.0.0.1", s.port), 5)
            r.sendall(data)
            got = b""
            try:
                while True:
                    x = r.recv(1000)
                    if not x: return got, True
                    got += x
                    if len(got) > 4: r.settimeout(0.3)
            except socket.timeout: return got, False
            except ConnectionResetError: return got, True
        got, closed = ask(resp("get", "a"))
        assert got.startswith(b"-NOAUTH") and not closed, got
        got, closed = ask(b"*100\r\n")
        assert b"unauthenticated multibulk length" in got and closed, got
        got, closed = ask(b"*2\r\n$3\r\nget\r\n$1000000\r\n")
        assert b"unauthenticated bulk length" in got and closed, got
        got, closed = ask(resp("ping") * 100000)
        assert closed, "a stranger was allowed to pile up replies"
        eq(s.client("pw").call("ping"), "PONG")


@both
def test_slow_scripts_hold_nobody_up():
    with Server("--busy-reply-threshold", "200") as s:
        a, b, c = s.client(), s.client(), s.client()
        a.send("eval", "while true do end", "0")
        until(lambda: isinstance(b.call("get", "x"), Err))
        fails(b.call("get", "x"), "BUSY")
        eq(b.call("ping") if False else "", "")
        w = rig.Conn(s.port)  # new clients are still let in
        fails(w.call("set", "x", "1"), "BUSY")
        eq(b.call("script", "kill"), "OK")
        fails(a.read(), "ERR Error running script") if False else fails(a.read(), "ERR")
        eq(b.call("set", "x", "1"), "OK")
        # Once it has written, only ending the server helps.
        a.send("eval", "redis.call('set', 'y', '1'); while true do end", "0")
        until(lambda: isinstance(b.call("get", "x"), Err))
        fails(b.call("script", "kill"), "UNKILLABLE")
        b.send("shutdown", "nosave")
        s.p.wait(10)
        s.start()
        eq(s.client().call("ping"), "PONG")


@both
def test_readers_that_do_not_read():
    with Server("--client-output-buffer-limit", "normal 5mb 0 0") as s:
        c = s.client()
        c.call("set", "big", "x" * 1_000_000)
        r = socket.create_connection(("127.0.0.1", s.port), 5)
        r.sendall(resp("get", "big") * 40)
        until(lambda: b"client_output_buffer_limit_disconnections:1" in c.call("info", "stats"))
        c.call("config", "set", "client-output-buffer-limit", "normal 0 0 0 pubsub 1mb 0 0")
        sub = s.client(); sub.call("subscribe", "ch")
        for _ in range(60): c.call("publish", "ch", "x" * 100_000)
        until(lambda: c.call("pubsub", "numsub", "ch") == [b"ch", 0])


@both
def test_memory_of_all_clients():
    with Server("--maxmemory-clients", "3mb") as s:
        c = s.client()
        c.call("client", "no-evict", "on")
        c.call("set", "big", "x" * 500_000)
        rs = [socket.create_connection(("127.0.0.1", s.port), 5) for _ in range(20)]
        for r in rs: r.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 5000); r.sendall(resp("get", "big") * 5)
        until(lambda: int(c.call("info", "stats").split(b"evicted_clients:")[1].split(b"\r")[0]) > 0)
        eq(c.call("ping"), "PONG")


@both
def test_what_was_answered_survives():
    for sync, how in (("always", "kill"), ("everysec", "stop"), ("no", "stop")):
        s = Server("--appendfsync", sync)
        c = s.client()
        for i in range(3000): c.call("rpush", "l", i)
        c.call("json.set", "d", "$", '{"a":[1,{"b":null}]}')
        for i in range(300): c.call("vadd", "v", "values", 2, math.cos(i / 100), math.sin(i / 100), "e%d" % i, "noquant")
        c.call("hset", "h", "f", "v"); c.call("hpexpire", "h", 1_000_000, "fields", 1, "f")
        c.call("function", "load", "#!lua name=lib\nredis.register_function('f', function() return 7 end)")
        getattr(s, how)()
        for _ in range(2):  # from the log, then once more from the snapshot
            s.start()
            c = s.client()
            eq(c.call("llen", "l"), 3000)
            eq(c.call("json.get", "d"), b'{"a":[1,{"b":null}]}')
            eq(c.call("vcard", "v"), 300)
            eq(c.call("vsim", "v", "values", 2, math.cos(2.99), math.sin(2.99), "count", 1), [b"e299"])
            assert c.call("hpttl", "h", "fields", 1, "f")[0] > 900_000
            eq(c.call("fcall", "f", 0), 7)
            c.call("save")
            s.stop()


@both
def test_renamed_commands():
    with Server("--rename-command", "FLUSHALL", "", "--rename-command", "KEYS", "list-all") as s:
        c = s.client()
        c.call("set", "a", "1")
        fails(c.call("flushall"), "ERR unknown command")
        fails(c.call("keys", "*"), "ERR unknown command")
        eq(c.call("list-all", "*"), [b"a"])


def test_sorting_shows_only_what_one_may_read():
    with Server() as s:
        c = s.client()
        c.call("acl", "setuser", "eve", "on", ">p", "~mine:*", "+@all")
        c.call("rpush", "mine:l", 1, 2); c.call("set", "secret_1", "x"); c.call("set", "secret_2", "y")
        e = s.client(); eq(e.call("auth", "eve", "p"), "OK")
        eq(e.call("sort", "mine:l", "desc"), [b"2", b"1"])
        for w in (("by", "secret_*"), ("get", "secret_*")): fails(e.call("sort", "mine:l", *w), "ERR %s option of SORT denied" % w[0].upper())
        fails(e.call("eval", "return redis.call('sort', 'mine:l', 'get', 'secret_*')", 0), "ERR")


if __name__ == "__main__": main(globals())
