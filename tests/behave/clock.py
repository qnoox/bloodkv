#!/usr/bin/env python3
"""Somebody sets the clock of the computer under a running server. What is a point in time goes along: TIME, the ends of keys, the history.
How long something takes, or is waited for, does not notice. A library between the server and the system plays that, so nothing is set here."""
import atexit, os, shutil, struct, subprocess, sys, tempfile, time
from rig import BIN, WINDOWS, Err, Server, eq, main, until
from copies import DEBUG, info, up
from sql import ask

HOUR = 3600
FILES = tempfile.mkdtemp(prefix="bloodkv-clock-") if __name__ == "__main__" else None
if FILES: atexit.register(shutil.rmtree, FILES, ignore_errors=True)
# Only the time of day is moved. What counts evenly is the system's own, as on a real computer.
LIB = rb"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <time.h>
int clock_gettime(clockid_t c, struct timespec *t) {
  static int (*real)(clockid_t, struct timespec *);
  static volatile long long *by;
  if (!real) real = dlsym(RTLD_NEXT, "clock_gettime");
  if (!by) by = mmap(0, 8, PROT_READ, MAP_SHARED, open(getenv("CLOCK_BY"), O_RDONLY), 0);
  int r = real(c, t);
  if (c != CLOCK_REALTIME) return r;
  long long ns = t->tv_sec * 1000000000LL + t->tv_nsec + *by;
  t->tv_sec = ns / 1000000000; t->tv_nsec = ns % 1000000000;
  return r;
}
"""


class Clock:
    """The clock of a computer that is `by` seconds ahead of this one. Servers started `within` it go by that."""
    made = 0

    def __init__(self, by=0):
        Clock.made += 1
        self.file = os.path.join(FILES, "by%d" % Clock.made)
        with open(self.file, "wb") as f: f.write(bytes(8))
        self.env = {"LD_PRELOAD": os.path.join(FILES, "clock.so"), "CLOCK_BY": self.file}
        self.within = ["env"] + ["%s=%s" % x for x in self.env.items()]
        self.set(by)

    def set(self, by):
        self.by = by
        with open(self.file, "r+b") as f: f.write(struct.pack("q", round(by * 1e9)))

    def time(self): return time.time() + self.by


def no_way():
    """Why nobody can play with the clock here, if so."""
    if not sys.platform.startswith("linux") or WINDOWS or not shutil.which("cc"): return "only on Linux, with a C compiler"
    subprocess.run(["cc", "-shared", "-fPIC", "-xc", "-", "-o", os.path.join(FILES, "clock.so"), "-ldl"], input=LIB, check=True)
    k = Clock(-HOUR)
    with Server("--appendonly", "no", "--threads", "2", within=k.within) as s:
        return "" if near(now(s.conn()), k.time()) else "a static build, nobody can answer for the system"


def now(c):
    t = c.call("TIME")
    return int(t[0]) + int(t[1]) / 1e6


def near(a, b, by=1.0): return abs(a - b) < by


def follows(c, k): until(lambda: near(now(c), k.time(), 0.2), 2)


def times(c, key):
    """When the changes to a key were, as the history has it: the newest first."""
    t = [x[0] / 1000 for x in c.call("HISTORY", key)]
    assert t == sorted(t, reverse=True), t
    return t


def test_it_is_set_forward():
    k = Clock()
    with Server("--threads", "2", within=k.within) as s:
        c = s.conn()
        began = now(c)
        assert near(began, k.time())
        for x in (["stays", 1], ["short", 1, "EX", 60], ["long", 1, "EX", 3 * HOUR], ["price", 10]): eq(c.call("SET", *x), "OK")
        c.call("HSET", "h", "f", 1, "g", 2); eq(c.call("HEXPIRE", "h", 60, "FIELDS", 1, "f"), [1])
        news = s.conn(); c.call("CONFIG", "SET", "notify-keyspace-events", "Ex"); news.call("SUBSCRIBE", "__keyevent@0__:expired")
        k.set(HOUR)
        follows(c, k)
        # Nobody asks for the key: it goes by itself.
        eq(news.read()[2], b"short"); eq(c.call("DBSIZE"), 4)
        eq(c.call("GET", "short"), None); eq(c.call("HGETALL", "h"), [b"g", b"2"]); eq(c.call("TTL", "stays"), -1)
        assert near(c.call("TTL", "long"), 2 * HOUR, 5), c.call("TTL", "long")
        # The past knows when it was.
        c.call("SET", "price", 12)
        t = times(c, "price")
        assert near(t[0] - t[1], HOUR, 5) and near(t[0], k.time()), t
        eq(c.call("ASOF", "-30m", "GET", "price"), b"10"); eq(c.call("ASOF", "-30m", "GET", "short"), None); eq(c.call("ASOF", int(t[1] * 1000) + 1, "GET", "price"), b"10")
        eq(c.call("REVERT", "price", "-30m"), "OK"); eq(c.call("GET", "price"), b"10")
        r = ask(c, "SELECT epoch(now()), (SELECT count(*) FROM keys('*'))")[0]; assert near(float(r[0]), k.time()) and r[1] == 4, r
        # What is new lives as long as it is told to.
        c.call("SET", "new", 1, "PX", 400); eq(c.call("GET", "new"), b"1"); until(lambda: c.call("GET", "new") is None, 2)
        eq(c.call("BGSAVE").split()[0], "Background"); until(lambda: near(c.call("LASTSAVE"), k.time(), 3), 10)
        assert near(int(c.call("XADD", "x", "*", "a", 1).split(b"-")[0]) / 1000, k.time())


def test_nobody_who_waits_notices():
    k = Clock()
    with Server("--threads", "2", "--timeout", "20", "--latency-monitor-threshold", "400", "--slowlog-log-slower-than", "400000", within=k.within) as s:
        c, idle, waits, reads, held, runs, asks = [s.conn(timeout=60) for _ in range(7)]
        idle.call("PING")
        waits.send("BLPOP", "q", 30); reads.send("XREAD", "BLOCK", 30000, "STREAMS", "x", "$")
        until(lambda: info(c, "blocked_clients", "clients") == "2")
        # A script, a question and a pause are under way while the clock is set.
        asks.send("SQL", "SELECT count(*) FROM range(400000000) t(i) WHERE i % 7 = 3")
        eq(c.call("CLIENT", "PAUSE", 1500, "WRITE"), "OK"); began = time.time(); held.send("SET", "a", 1)
        time.sleep(0.2); k.set(10 * HOUR); follows(c, k)
        assert int(info(c, "instantaneous_ops_per_sec", "stats")) < 10000
        eq(held.read(), "OK"); took = time.time() - began; assert 1.3 < took < 4, took
        runs.send("EVAL", "local t = os.clock() while os.clock() - t < 1 do end return redis.call('TIME')", 0)
        time.sleep(0.2); k.set(20 * HOUR)
        eq(c.call("GET", "a"), b"1")  # waits for the script, which is not said to take too long
        r = runs.read(); assert not isinstance(r, Err), r
        r = asks.read(); assert not isinstance(r, Err), r
        follows(c, k); time.sleep(1.2)  # those who are idle are looked at once a second
        names = [dict(x.split("=", 1) for x in l.split(" ")) for l in c.call("CLIENT", "LIST").decode().splitlines()]
        eq(len(names), 7); assert all(int(x["age"]) < 60 and int(x["idle"]) < 60 for x in names), names
        eq(idle.call("PING"), "PONG"); eq(info(c, "blocked_clients", "clients"), "2")
        assert int(info(c, "uptime_in_seconds", "server")) < 60
        for x in c.call("SLOWLOG", "GET"): assert 400_000 <= x[2] < 30_000_000 and x[1] >= began - 1, x
        for x in c.call("LATENCY", "LATEST"): assert x[2] < 30_000, x
        c.call("RPUSH", "q", "here"); eq(waits.read(), [b"q", b"here"])
        i = c.call("XADD", "x", "*", "f", "v"); eq(reads.read(), [[b"x", [[i, [b"f", b"v"]]]]])
        began = time.time(); eq(c.call("WAIT", 1, 500), 0); took = time.time() - began; assert 0.4 < took < 3, took


def test_a_question_is_not_given_up_on():
    """Its time is up when it has taken that long. By the clock that somebody has set, an hour has passed."""
    k = Clock()
    with Server("--threads", "2", "--sql-timeout", "60000", within=k.within) as s:
        c, asks = s.conn(), s.conn(timeout=60)
        asks.send("SQL", "SELECT count(*) FROM range(400000000) t(i) WHERE i % 7 = 3")
        time.sleep(0.3); k.set(HOUR); c.call("PING")
        r = asks.read(); assert not isinstance(r, Err), r


def pace(c, seconds=1.0):
    """How fast time goes there, next to ours."""
    a, x = time.time(), now(c); time.sleep(seconds); b, y = time.time(), now(c)
    return (y - x) / (b - a)


def test_it_is_set_back():
    """Time does not go back with it, and does not stand still either, as then no key would run out for hours. It goes at half speed."""
    k = Clock()
    with Server("--threads", "2", within=k.within) as s:
        c = s.conn()
        c.call("SET", "price", 10); began = last = now(c); assert near(pace(c, 0.5), 1, 0.1)
        for by in (-10 * HOUR, -9 * HOUR, -11 * HOUR):
            k.set(by); p = pace(c); assert near(p, 0.5, 0.1), p
            assert last < now(c) < time.time() + 0.1; last = now(c)
        c.call("SET", "price", 12); a = time.time(); c.call("SET", "k", 1, "PX", 400); eq(c.call("GET", "k"), b"1")
        until(lambda: c.call("GET", "k") is None, 3); took = time.time() - a; assert 0.7 < took < 1.5, took
        t = times(c, "price"); assert began - 1 < t[1] < t[0] <= last + 1, t
        eq(c.call("ASOF", int(t[0] * 1000), "GET", "price"), b"10")
        r = ask(c, "SELECT epoch(now())"); assert near(float(r[0][0]), now(c)), r
        eq(c.call("BGSAVE").split()[0], "Background"); until(lambda: near(c.call("LASTSAVE"), now(c), 3), 10)
        # Once the clock shows more than that, it counts again.
        k.set(HOUR); follows(c, k); assert near(pace(c, 0.5), 1, 0.1)
        # Two seconds are made up in four.
        k.set(HOUR - 2); assert near(now(c), k.time() + 2, 0.3); time.sleep(2); assert near(now(c), k.time() + 1, 0.3)
        time.sleep(2.2); assert near(now(c), k.time(), 0.05), now(c) - k.time()
        assert near(pace(c, 0.5), 1, 0.1)
        eq(s.stop(), 0); s.start(); assert near(now(s.conn()), k.time(), 0.05)


def test_it_was_wrong_for_a_moment():
    """Ten hours ahead, and right again. Nothing goes back, and after a start time goes on from there, slower until both agree."""
    k = Clock()
    with Server("--threads", "2", within=k.within) as s:
        c = s.conn(); c.call("SET", "price", 10)
        k.set(10 * HOUR); follows(c, k); c.call("SET", "price", 12); k.set(0); time.sleep(0.1)
        for again in (False, True):
            if again: eq(s.stop(), 0); s.start(); c = s.conn()
            assert near(now(c), k.time() + 10 * HOUR, 5); p = pace(c); assert near(p, 0.5, 0.1), p
            c.call("SET", "k", 1, "PX", 300); until(lambda: c.call("GET", "k") is None, 2)
            # A date comes early: by the time here it is over.
            c.call("SET", "k", 1); eq(c.call("EXPIREAT", "k", int(time.time()) + HOUR), 1); eq(c.call("EXISTS", "k"), 0)
            c.call("SET", "price", 14); times(c, "price")
        out = s.output(); assert out.count("clock of this computer") == 2, out
        assert "the clock of this computer was set forward by 10 hours, or it slept, and time here goes along\n" in out, out
        assert "the data here was last changed 10 hours later than it is by the clock of this computer. Time goes on from there, at half speed until both say the same, which is at 20" in out, out


def test_it_was_days_ahead():
    """Half speed takes long then. The log file names another way, and that leads back to before it happened."""
    k = Clock()
    with Server("--threads", "2", within=k.within) as s:
        c = s.conn(); c.call("SET", "first", 1)
        def snap():
            """One more, as there is now and then."""
            last = lambda: max([x for x in os.listdir(s.dir) if x.startswith("snap-") and not x.endswith(".tmp")], default="")
            was = last(); eq(c.call("BGSAVE").split()[0], "Background"); until(lambda: last() > was, 10)
        snap()
        c.call("SET", "session", 1, "EX", 2 * HOUR); c.call("SET", "price", 10); time.sleep(1.1); good = time.time(); time.sleep(1.1)
        k.set(72 * HOUR); follows(c, k); eq(c.call("GET", "session"), None); c.call("SET", "price", 12); k.set(0)
        for _ in range(2): c.call("SET", "price", 14); snap()
        eq(s.stop(), 0); s.start(); c = s.conn(); assert near(now(c), k.time() + 72 * HOUR, 30)
        assert "To get out of that sooner, stop the server: `bloodkv rewind --to TIME` goes back" in s.output(), s.output()
        eq(s.stop(), 0)
        p = subprocess.run([BIN, "rewind", "--dir", s.dir, "--to", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(good))], capture_output=True); eq(p.returncode, 0)
        s.start(); c = s.conn(); assert near(now(c), k.time()); assert near(pace(c, 0.5), 1, 0.1)
        eq([c.call("GET", x) for x in ("first", "session", "price")], [b"1", b"1", b"10"]); assert near(c.call("TTL", "session"), 2 * HOUR, 60)
        eq([x[1][2] for x in c.call("HISTORY", "price")], [b"14", b"14", b"12", b"10"])
        c.call("SET", "k", 1, "PX", 300); time.sleep(0.5); eq(c.call("GET", "k"), None)


def test_on_many_threads():
    """Whoever asks later gets a later time, whichever thread answers, and what is written down has times in order."""
    import threading
    k = Clock()
    with Server("--threads", "4", "--timeout", "30", within=k.within) as s:
        seen, bad, done = [0], [], []
        def work(n):
            c = s.conn(); i = 0
            while not done:
                was = seen[0]; t = now(c)
                if t < was: bad.append((was, t))
                if t > seen[0]: seen[0] = t  # maybe less than somebody else has just seen: that makes the test no stricter, and never wrong
                c.call("SET", "k:%d:%d" % (n, i % 50), i); i += 1
        all = [threading.Thread(target=work, args=(n,)) for n in range(4)]
        for x in all: x.start()
        for i in range(300): k.set([0, 0.3, -0.2, 0.05, -0.004, 2, 0.001, -1][i % 8] + i / 1000); time.sleep(0.01)
        done.append(1)
        for x in all: x.join()
        assert seen[0] > 0 and not bad, (len(bad), bad[:5])
        c = s.conn()
        for n in range(4):
            for i in range(50): times(c, "k:%d:%d" % (n, i))
    last, n = 0, 0
    for f in sorted(x for x in os.listdir(s.dir) if x.startswith("log-")):
        d, at = open(os.path.join(s.dir, f), "rb").read(), 0
        while at < len(d): size, _, us = struct.unpack_from("<QQQ", d, at + 8); assert us >= last, (f, at, us, last); last = us; at += 32 + size; n += 1
    assert n > 20, n


def test_small_steps():
    """What keeps clocks right moves them by milliseconds. Time never goes back, and is never further off than the clock was."""
    k = Clock()
    with Server("--threads", "2", "--timeout", "5", within=k.within) as s:
        c, idle = s.conn(), s.conn()
        idle.call("PING")
        last, least, most = 0, 0, 0
        for i in range(60):
            by = ((i * 7) % 11 - 5) / 1000; least = min(least, by); most = max(most, by); k.set(by)
            for _ in range(20):
                before, t = time.time(), now(c)
                assert last <= t <= time.time() + most + 0.002 and t >= before + least - 0.002, (i, t - before, least, most)
                last = t
            time.sleep(0.01)
        eq(idle.call("PING"), "PONG"); eq(c.call("SLOWLOG", "LEN"), 0)


def test_a_start_after_it_was_wrong():
    """The clock was ten hours ahead, and what was written says so. Then somebody puts it right, and the server starts again."""
    k = Clock(10 * HOUR)
    with Server("--threads", "2", within=k.within) as s:
        c = s.conn()
        for i in range(200): c.call("SET", "k:%d" % i, i)
        c.call("SET", "price", 10); was = now(c); assert near(was, k.time())
        eq(s.stop(), 0); k.set(0); s.start(); c = s.conn()
        t = now(c); assert was <= t < was + 60, t - was
        for i in range(200): c.call("SET", "k:%d" % i, i, "PX", 300)
        c.call("SET", "price", 12); eq(c.call("DBSIZE"), 201); until(lambda: c.call("DBSIZE") == 1, 3)
        t = times(c, "price"); assert t[1] <= was <= t[0] < was + 60, t
        eq(c.call("ASOF", int(t[0] * 1000), "GET", "price"), b"10"); eq(c.call("REVERT", "price", int(t[0] * 1000)), "OK"); eq(c.call("GET", "price"), b"10")


def test_a_replica():
    """Only the computer of the primary has its clock set. Nobody loses sight of the other, and the replica can take over."""
    a, b = Clock(), Clock()
    with Server(*DEBUG, within=a.within) as s, Server(*DEBUG, within=b.within) as t:
        c, d = s.conn(), t.conn()
        eq(d.call("REPLICAOF", "127.0.0.1", s.port), "OK"); until(lambda: up(d), 10)
        full, was = info(c, "sync_full", "stats"), now(d)
        c.call("SET", "price", 10); c.call("SET", "short", 1, "EX", 60)
        a.set(10 * HOUR); follows(c, a)
        end = time.time() + 1.5
        while time.time() < end:
            assert up(d) and info(c, "connected_slaves") == "1" and info(c, "slave0").endswith("lag=0"), (info(c, "slave0"), info(d, "master_link_status"))
            time.sleep(0.05)
        eq(c.call("SET", "price", 12), "OK"); eq(c.call("WAIT", 1, 5000), 1)
        eq(d.call("GET", "price"), b"12"); eq(d.call("GET", "short"), None); eq(times(d, "price"), times(c, "price")); eq(info(c, "sync_full", "stats"), full)
        # The time of day is that of its own computer until it has to answer for the data.
        assert near(now(d), b.time()) and now(d) > was
        eq(d.call("REPLICAOF", "NO", "ONE"), "OK")
        assert near(now(d), a.time(), 3), now(d) - a.time()
        p = pace(d); assert near(p, 0.5, 0.1), p
        d.call("SET", "price", 14); d.call("SET", "k", 1, "PX", 400); eq(d.call("GET", "k"), b"1"); until(lambda: d.call("GET", "k") is None, 2)
        x = times(d, "price"); eq(len(x), 3); assert near(x[0], a.time(), 3), x
        # The one that led follows now, and its clock is put right again.
        eq(c.call("REPLICAOF", "127.0.0.1", t.port), "OK"); until(lambda: up(c), 10); a.set(0)
        eq(d.call("SET", "price", 16), "OK"); eq(d.call("WAIT", 1, 5000), 1); eq(c.call("GET", "price"), b"16"); eq(times(c, "price"), times(d, "price"))


def test_a_replica_while_time_is_slower():
    """The clock of the primary was wrong for a moment. Everything there comes from its time, and whoever takes over goes on from that."""
    a, b = Clock(), Clock()
    with Server(*DEBUG, within=a.within) as s, Server(*DEBUG, within=b.within) as t:
        c, d = s.conn(), t.conn()
        eq(d.call("REPLICAOF", "127.0.0.1", s.port), "OK"); until(lambda: up(d), 10); full = info(c, "sync_full", "stats")
        def calm(seconds=1.5):
            end = time.time() + seconds
            while time.time() < end: assert up(d) and info(c, "connected_slaves") == "1" and info(c, "slave0").endswith("lag=0"); time.sleep(0.05)
        def both():
            """A key runs out on both, and both have the same past."""
            c.call("SET", "k", 1, "PX", 300); eq(c.call("WAIT", 1, 5000), 1); eq(d.call("GET", "k"), b"1")
            until(lambda: c.call("GET", "k") is None, 2); until(lambda: d.call("GET", "k") is None, 2); c.call("INCR", "price"); c.call("WAIT", 1, 5000); eq(times(d, "price"), times(c, "price"))
        a.set(HOUR); follows(c, a); a.set(0); calm(); both(); p = pace(c); assert near(p, 0.5, 0.1), p
        # The other one is ahead of its primary, and then right again, too.
        b.set(3 * HOUR); calm(); c.call("INCR", "price"); eq(c.call("WAIT", 1, 5000), 1); eq(times(d, "price"), times(c, "price")); b.set(0); calm(); eq(info(c, "sync_full", "stats"), full)
        last = now(c); s.kill(); eq(d.call("REPLICAOF", "NO", "ONE"), "OK")
        assert now(d) > last - 1 and now(d) > time.time() + HOUR / 2; p = pace(d); assert near(p, 0.5, 0.1), p
        d.call("SET", "k", 1, "PX", 300); until(lambda: d.call("GET", "k") is None, 2); d.call("INCR", "price"); eq(len(times(d, "price")), 3)
        # The first one comes back, by a clock that is right, and follows.
        s.start(); c = s.conn(); eq(c.call("REPLICAOF", "127.0.0.1", t.port), "OK"); until(lambda: up(c), 10)
        d.call("INCR", "price"); eq(d.call("WAIT", 1, 5000), 1); eq(c.call("GET", "price"), d.call("GET", "price"))


def test_no_sentinel_takes_it_for_a_failure():
    from sentinel import Sentinel, close, settle
    k = Clock()
    nodes = [Server(*DEBUG, within=k.within) for _ in range(2)]
    eq(nodes[1].conn().call("REPLICAOF", "127.0.0.1", nodes[0].port), "OK")
    guard = Sentinel(nodes[0].port, 1, down=700, within=k.within)
    settle(nodes, [guard])
    epoch = guard.view()["config-epoch"]
    for by in (10 * HOUR, 20 * HOUR, -10 * HOUR):
        k.set(by); end = time.time() + 2
        while time.time() < end:
            v = guard.view(); eq((v["flags"], guard.where(), v["config-epoch"]), ("master", nodes[0].port, epoch)); time.sleep(0.05)
    assert up(nodes[1].conn()) and "+sdown" not in guard.output(), guard.output()
    close(guard, *nodes)


def test_no_cluster_does_either():
    from fleet import Member, form
    k = Clock()
    os.environ.update(k.env)
    ms = [Member(BIN).start() for _ in range(6)]
    for x in k.env: del os.environ[x]
    try:
        form(ms[:3], ms[3:])
        def state(): return [(m.info("cluster_state"), m.info("cluster_current_epoch"), [(n, x["boss"], x["flags"]) for n, x in sorted(m.nodes().items())]) for m in ms]
        was = state(); eq([x[0] for x in was], ["ok"] * 6)
        for by in (10 * HOUR, 20 * HOUR, -10 * HOUR):
            k.set(by); end = time.time() + 3
            while time.time() < end: eq(state(), was); time.sleep(0.1)
        assert near(now(ms[0].conn()), time.time() + 20 * HOUR, 4)
    finally:
        for m in ms: m.close()


if __name__ == "__main__":
    why = no_way()
    if why: print("     left out: " + why)
    else: main(globals())
