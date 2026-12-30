#!/usr/bin/env python3
"""A disk that takes a third of a second to say that something is safe, and `appendfsync always`: nobody may see a change
before that, whoever made it. strace plays the disk; where there is none, these tests are left out."""
import os, select, shutil, socket, subprocess, threading, time
from rig import Server, eq, main, until

STRACE = shutil.which("strace")
SLOW = 0.3
# What was asked for right after a change comes no earlier than this; what does not depend on one no later.
LATE, SOON = SLOW * 0.9, SLOW * 0.5


def slow_disk():
    if not STRACE: return False
    try: return subprocess.run([STRACE, "-D", "-f", "-qq", "-o", os.devnull, "-e", "inject=fsync:delay_exit=1", "true"], capture_output=True).returncode == 0
    except OSError: return False


HAVE = slow_disk()


def server(*args):
    # -D: the server is our child, not the one of strace, and hears our signals.
    calls = "fsync,fdatasync"
    return Server("--appendfsync", "always", "--threads", "4", *args, within=[STRACE, "-D", "-f", "-qq", "-o", os.devnull, "-e", "trace=" + calls, "-e", "inject=%s:delay_exit=%d" % (calls, SLOW * 1e6)])


def quiet(c):
    """Waits until everything is safe, so that the next change is the only one under way."""
    eq(c.call("set", "calm", 1), "OK")


def heard(c):
    """What has arrived at a connection and tells something."""
    if not select.select([c.s], [], [], 0)[0]: return b""
    return c.s.recv(65536, socket.MSG_PEEK).replace(b"+OK\r\n", b"").replace(b"+QUEUED\r\n", b"")


def needs_strace(f):
    def test():
        if not HAVE: return print("left out: no strace, or it may not be used")
        f()
    return test


WAYS = {
    "get": [("get", "k")], "exists": [("exists", "k")], "ttl": [("ttl", "k")], "type": [("type", "k")], "dump": [("dump", "k")], "object": [("object", "encoding", "k")],
    "mget": [("mget", "k", "other")], "many": [("mget", "k", *range(100))], "a missing key": [("get", "gone")], "an error": [("lrange", "k", 0, -1)],
    "scan": [("scan", 0, "count", 1000)], "keys": [("keys", "*")], "dbsize": [("dbsize",)], "memory": [("memory", "usage", "k")], "sort": [("sort", "l", "by", "k*", "get", "k")],
    "script": [("eval", "return redis.call('get', KEYS[1])", 1, "k")], "a script that hides it": [("eval", "return redis.call('get', KEYS[1]) == 'new'", 1, "k")],
    "multi": [("multi",), ("get", "k"), ("exec",)], "watch": [("watch", "k"), ("multi",), ("get", "k"), ("exec",)], "after an own write": [("set", "mine", 1), ("get", "k")],
}


@needs_strace
def test_nobody_sees_a_change_before_it_is_safe():
    with server("--enable-debug-command", "yes") as s:
        w = s.conn()
        asked = {name: [s.conn() for _ in range(6)] for name in WAYS}  # on all threads
        w.call("rpush", "l", 1)
        w.call("mset", "k", "old", "gone", 1)
        quiet(w)
        t = time.time()
        for a in [("multi",), ("set", "k", "new"), ("del", "gone"), ("exec",)]: w.send(*a)
        time.sleep(0.03)
        for name, cs in asked.items():
            for c in cs:
                for a in WAYS[name]: c.send(*a)
        time.sleep(t + LATE - time.time())
        early = [name for name, cs in asked.items() if any(heard(c) for c in cs)]
        assert time.time() - t < SLOW, "too slow to tell"
        eq(early, [])
        for name, cs in asked.items():
            for c in cs:
                got = [c.read() for _ in WAYS[name]]
                if name == "get": eq(got, [b"new"])
                if name in ("multi", "watch"): eq(got[-1], [b"new"])
        assert time.time() - t < 4 * SLOW


@needs_strace
def test_what_has_not_changed_is_there_at_once():
    with server() as s:
        w, c = s.conn(), s.conn()
        w.call("mset", *[x for i in range(200) for x in ("k%d" % i, i)])
        quiet(w)
        w.send("set", "k", "new")
        time.sleep(0.03)
        cs = [s.conn() for _ in range(60)]
        t = time.time()
        for i, c in enumerate(cs): c.send("get", "k%d" % i)
        fast = 0
        for i, c in enumerate(cs):
            eq(c.read(), b"%d" % i)
            if time.time() - t < SOON: fast += 1
        # One of 64 parts of the data has changed; answers are read in order, so one that waits hides those after it.
        for c in cs: c.send("ping")
        w.read()
        later = time.time()
        for c in cs: eq(c.read(), "PONG")
        assert time.time() - later < SOON
        quiet(w)
        w.send("set", "k", "new")
        time.sleep(0.03)
        slow = []
        for i, c in enumerate(cs):
            t = time.time()
            c.call("get", "k%d" % i)
            if time.time() - t > SOON: slow.append(i)
        assert len(slow) <= 1, slow
        w.read()


@needs_strace
def test_who_waits_gets_it_when_it_is_safe():
    with server() as s:
        w = s.conn()
        for block, change, want in [(("blpop", "q", 5), ("rpush", "q", 1), [b"q", b"1"]), (("bzpopmin", "z", 5), ("zadd", "z", 1, "a"), [b"z", b"a", b"1"]), (("xread", "block", 5000, "streams", "x", "$"), ("xadd", "x", "1-1", "a", 1), [[b"x", [[b"1-1", [b"a", b"1"]]]]])]:
            cs = [s.conn() for _ in range(3 if block[0] == "xread" else 1)]
            for c in cs: c.send(*block)
            quiet(w)
            t = time.time()
            w.send(*change)
            for c in cs:
                eq(c.read(), want)
                assert time.time() - t >= LATE, block
            w.read()


@needs_strace
def test_messages_come_when_what_they_tell_is_safe():
    with server("--notify-keyspace-events", "KA") as s:
        subs = [s.conn() for _ in range(4)]
        for c in subs: c.call("subscribe", "__keyspace@0__:k", "news")
        for c in subs: c.read()
        web = socket.create_connection(("127.0.0.1", s.port), 5)
        web.sendall(b"GET /subscribe/news HTTP/1.1\r\nHost: x\r\n\r\n")
        w = s.conn()
        until(lambda: w.call("pubsub", "numsub", "news")[1] == 5)
        web.recv(65536)
        for name, cmds in {"one after the other": [("set", "k", 1), ("publish", "news", "k is there")], "a transaction": [("multi",), ("set", "k", 1), ("publish", "news", "k is there"), ("exec",)],
                           "a script": [("eval", "redis.call('set', 'k', 1) redis.call('publish', 'news', 'k is there')", 0)]}.items():
            quiet(w)
            t = time.time()
            for a in cmds: w.send(*a)
            for c in subs:
                got = [c.read(), c.read()]
                took = time.time() - t
                eq(sorted(got), [[b"message", b"__keyspace@0__:k", b"set"], [b"message", b"news", b"k is there"]])
                assert LATE <= took < 3 * SLOW, (name, took)
            assert b"k is there" in web.recv(65536)
            assert time.time() - t >= LATE, name
            for _ in cmds: w.read()
        # A message that follows no change does not wait for what others do.
        quiet(w)
        w.send("set", "k", 2)
        time.sleep(0.03)
        t = time.time()
        s.conn().call("publish", "news", "hello")
        eq(web.recv(65536).count(b"hello"), 1)
        assert time.time() - t < SOON
        w.read()


@needs_strace
def test_a_change_made_by_revert_is_safe_when_it_is_answered():
    with server() as s:
        c = s.conn()
        c.call("set", "k", "old")
        time.sleep(0.05)
        then = int(time.time() * 1000)
        time.sleep(0.05)
        c.call("set", "k", "new")
        quiet(c)
        t = time.time()
        eq(c.call("revert", "k", then), "OK")
        assert time.time() - t >= LATE
        eq(c.call("get", "k"), b"old")


def flood(io):
    with server("--notify-keyspace-events", "KA", "--io-uring", io) as s:
        sub = s.conn()
        sub.call("subscribe", "__keyspace@0__:k")
        # Changes come faster than the disk takes them, so there is always one that is not safe yet.
        sent, stop = {}, threading.Event()
        def write():
            w, n = s.conn(), 0
            while not stop.is_set():
                n += 1
                sent[n] = time.time()
                w.send("append", "k", "x" * 50)
                time.sleep(0.01)
            got = [w.read() for _ in range(n)]
            eq(got, [50 * (i + 1) for i in range(n)])
        t = threading.Thread(target=write)
        t.start()
        try:
            worst, end = 0, time.time() + 2.5
            n = 0
            while time.time() < end:
                eq(sub.read(), [b"message", b"__keyspace@0__:k", b"append"])
                n += 1
                took = time.time() - sent[n]
                worst = max(worst, took)
                assert took >= LATE, took
            assert n > 100 and worst < 4 * SLOW, (n, worst)
        finally:
            stop.set()
            t.join()


@needs_strace
def test_a_steady_stream_of_changes_holds_nobody_up(): flood("yes")


@needs_strace
def test_the_same_with_the_other_way_to_wait(): flood("no")


@needs_strace
def test_replies_come_one_by_one_as_they_get_safe():
    for io in ("yes", "no"):
        with server("--io-uring", io) as s:
            c = s.conn()
            quiet(c)
            for i in range(8):
                c.send("rpush", "l", i)
                c.send("lrange", "l", 0, -1)
                time.sleep(SLOW / 2)
            quiet(s.conn())
            # All of it has been there for a while. Now the first of two does not wait for the second.
            for i in range(8):
                eq(c.read(), i + 1)
                eq(c.read(), [b"%d" % j for j in range(i + 1)])
            t = time.time()
            c.send("set", "a", 1)
            time.sleep(SLOW / 2)
            c.send("set", "b", 1)
            eq(c.read(), "OK")
            one = time.time() - t
            eq(c.read(), "OK")
            two = time.time() - t
            assert one >= LATE and two >= SLOW * 1.9 and two - one >= SOON, (one, two)  # together, if the first had waited


if __name__ == "__main__":
    main(globals())
