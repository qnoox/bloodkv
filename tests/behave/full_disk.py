#!/usr/bin/env python3
"""A disk without room, and what stopping has to do with it. The disk is a small one in memory, which Linux lets anybody
have in a namespace of their own; where that is not allowed, those tests are left out."""
import os, re, shutil, signal, subprocess, sys, tempfile, time, urllib.request
import rig
from rig import Server, eq, fails, freeze, main, until


class Disk:
    """A file system of a few megabytes, and a server on it."""

    def __init__(self, *args, size="6m"):
        self.at = tempfile.mkdtemp(prefix="bloodkv-small-")
        self.holder = subprocess.Popen(["unshare", "-rm", "sh", "-c", 'mount -t tmpfs -o size=%s tmpfs "$0" && echo ready && exec sleep 600' % size, self.at], stdout=subprocess.PIPE)
        assert self.holder.stdout.readline() == b"ready\n", "no small disk"
        self.seen = "/proc/%d/root%s" % (self.holder.pid, self.at)
        self.s = Server(*args, within=["nsenter", "-t", str(self.holder.pid), "-U", "-m", "--preserve-credentials"], data=self.at + "/kv", start=False)
        self.s.start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.s.p.poll() is None:
            self.s.kill()
        self.holder.kill()
        self.holder.wait()
        os.rmdir(self.at)

    def fill(self, spare=0):
        """Leaves `spare` bytes. It is never full for a moment in between, when the server may be writing."""
        s = os.statvfs(self.seen)
        with open(self.seen + "/hog", "wb", 0) as f:
            try:
                for _ in range(max(0, s.f_bavail * s.f_bsize - spare) // 4096 if spare else 1 << 30): f.write(bytes(4096))
            except OSError: pass

    def make_room(self):
        os.remove(self.seen + "/hog")

    def files(self):
        return sorted(os.listdir(self.seen + "/kv"))

    def write_until_refused(self, c, size=3000):
        """Answers how many writes were acknowledged."""
        for n in range(5000):
            r = c.call("set", "k%d" % n, str(n) * (size // len(str(n))))
            if r != "OK":
                fails(r, "MISCONF Errors writing to the log: %s/kv" % self.at)
                assert "No space left on device" in r, r
                return n
        raise AssertionError("the disk never got full")

    def all_there(self, n):
        c = self.s.client()
        gone = [i for i in range(n) if c.call("exists", "k%d" % i) != 1]
        eq(gone, [])


def can_have_disks():
    if not shutil.which("unshare") or not shutil.which("nsenter"):
        return False
    d = tempfile.mkdtemp()
    ok = subprocess.run(["unshare", "-rm", "mount", "-t", "tmpfs", "tmpfs", d], capture_output=True).returncode == 0
    os.rmdir(d)
    return ok


def fine(s):
    """What /metrics says of the disk: whether the last write to the log worked, the last rewrite of it, the last snapshot. It does not wait for the disk."""
    t = urllib.request.urlopen("http://127.0.0.1:%d/metrics" % s.port, timeout=3).read().decode()
    return [int(re.search(r"^# TYPE bloodkv_%s gauge\nbloodkv_%s ([01])$" % (x, x), t, re.M)[1]) for x in ("aof_last_write_ok", "aof_last_rewrite_ok", "rdb_last_save_ok")]


def test_it_says_so_and_goes_on_when_there_is_room():
    with Disk() as d:
        c = d.s.client()
        eq(fine(d.s), [1, 1, 1])
        d.fill(200_000)
        n = d.write_until_refused(c)
        assert n > 20, n
        eq(c.call("exists", "k0"), 1)
        assert b"aof_last_write_status:err" in c.call("info", "persistence")
        eq(fine(d.s), [0, 0, 0])
        eq(d.s.output().count("cannot write to the disk: %s/kv" % d.at), 1)
        was = d.files()
        time.sleep(2.6)
        eq(d.files(), was)
        fails(c.call("set", "more", 1), "MISCONF")
        d.make_room()
        until(lambda: c.call("set", "more", 1) == "OK", 3)
        assert "writing to the disk works again" in d.s.output()
        assert b"aof_last_write_status:ok" in c.call("info", "persistence")
        until(lambda: fine(d.s) == [1, 1, 1])
        c.call("waitaof", 1, 0, 0)
        d.s.kill()
        d.s.start()
        d.all_there(n)


def test_scripts_and_transactions_are_refused_too():
    with Disk() as d:
        c, m = d.s.client(), d.s.client()
        eq((m.call("MULTI"), m.call("SET", "m", 1)), ("OK", "QUEUED"))
        eq(c.call("SET", "k", 1), "OK")
        d.fill(100_000)
        d.write_until_refused(c)
        for start in ("", "#!lua\n"):
            fails(c.call("EVAL", start + "return redis.call('SET', KEYS[1], 1)", 1, "e"), "MISCONF Errors writing to the log")
        fails(c.call("FUNCTION", "LOAD", "#!lua name=l\nredis.register_function('f', function() end)"), "MISCONF")
        fails(c.call("PING"), "MISCONF")
        fails(m.call("EXEC"), "EXECABORT Transaction discarded because of: MISCONF")
        # Reading goes on.
        eq(c.call("EVAL", "return redis.call('EXISTS', KEYS[1])", 1, "k0"), 1)
        eq(c.call("EVAL", "#!lua flags=no-writes\nreturn redis.call('EXISTS', KEYS[1])", 1, "e"), 0)
        eq((c.call("MULTI"), c.call("EXISTS", "m"), c.call("EXEC")), ("OK", "QUEUED", [0]))
        d.make_room()
        until(lambda: c.call("PING") == "PONG", 3)
        eq(c.call("EVAL", "return redis.call('SET', KEYS[1], 1)", 1, "e"), "OK")


def test_without_a_log_a_failed_snapshot_stops_changes():
    with Disk("--appendonly", "no", "--save", "3600 1000000") as d:
        c = d.s.client()
        for i in range(300):
            eq(c.call("SET", "k%d" % i, os.urandom(5000)), "OK")
        d.fill(400_000)
        fails(c.call("SAVE"), "ERR %s/kv: No space left on device" % d.at)
        fails(c.call("SET", "more", 1), "MISCONF The last snapshot failed")
        eq(fine(d.s), [1, 0, 0])
        fails(c.call("EVAL", "return redis.call('SET', KEYS[1], 1)", 1, "e"), "MISCONF")
        fails(c.call("PING"), "MISCONF")
        eq(c.call("EXISTS", "k1"), 1)
        # Whoever does not care says so.
        eq((c.call("CONFIG", "SET", "stop-writes-on-bgsave-error", "no"), c.call("SET", "more", 1)), ("OK", "OK"))
        eq((c.call("CONFIG", "SET", "stop-writes-on-bgsave-error", "yes"), str(c.call("SET", "more", 2))[:7]), ("OK", "MISCONF"))
        d.make_room()
        eq((c.call("SAVE"), c.call("SET", "more", 2)), ("OK", "OK"))
        eq(fine(d.s), [1, 1, 1])
        # Nobody has to ask for the next one.
        d.fill(400_000)
        fails(c.call("SAVE"), "ERR")
        d.make_room()
        until(lambda: c.call("SET", "more", 3) == "OK", 8)
        assert b"rdb_last_bgsave_status:ok" in c.call("INFO", "persistence")


def test_it_does_not_stop_while_something_would_be_lost():
    with Disk() as d:
        c = d.s.client()
        d.fill(200_000)
        n = d.write_until_refused(c)
        d.s.p.send_signal(signal.SIGTERM)
        until(lambda: "not stopping, because" in d.s.output())
        time.sleep(0.2)
        eq(d.s.p.poll(), None)
        eq(c.call("exists", "k%d" % (n - 1)), 1)
        fails(c.call("set", "more", 1), "MISCONF")
        fails(d.s.client().call("shutdown"), "ERR Errors trying to SHUTDOWN. Check logs.")
        eq(d.s.output().count("not stopping, because"), 2)
        d.make_room()
        eq(d.s.stop(), 0)
        d.s.start()
        d.all_there(n)


def test_always_holds_for_those_who_waited_too():
    """Whoever is served while waiting hears of it no sooner than whoever brought it: once it is on the disk."""
    with Disk("--appendfsync", "always") as d:
        c, w, x = d.s.client(), d.s.client(), d.s.client()
        c.call("SET", "k", 1)
        d.fill()
        w.send("BLPOP", "l", 0); x.send("XREAD", "BLOCK", 0, "STREAMS", "s", "$")
        until(lambda: b"blocked_clients:2" in c.call("INFO", "clients"))
        # As one: once it is known that the disk is full, nothing more is accepted, and that can be between two commands.
        c.call("MULTI"); c.call("RPUSH", "l", "a" * 9000); c.call("XADD", "s", "1-1", "f", "b" * 9000); c.send("EXEC")
        for one in (w, x, c):
            one.s.settimeout(0.5)
            try:
                raise AssertionError("an answer before it is safe: %s" % repr(one.read())[:60])
            except TimeoutError:
                one.s.settimeout(30)
        eq(fine(d.s), [0, 0, 0])
        d.make_room()
        eq(w.read(), [b"l", b"a" * 9000]); eq(len(x.read()), 1); eq(c.read(), [1, b"1-1"])


def test_what_always_acknowledges_is_there():
    with Disk("--appendfsync", "always") as d:
        c = d.s.conn(timeout=1)
        d.fill(100_000)
        n = 0
        try:
            while c.call("set", "k%d" % n, "x" * 2000) == "OK":
                n += 1
        except OSError:
            pass  # neither a yes nor a no: it is not on the disk
        assert n > 5, n
        eq(d.s.client().call("exists", "k%d" % (n - 1)), 1)
        fails(d.s.client().call("set", "more", 1), "MISCONF")
        d.s.kill()
        d.make_room()
        d.s.start()
        d.all_there(n)


def test_force_stops_at_any_price():
    for args, stop in (((), "shutdown"), (("--shutdown-on-sigterm", "force"), "signal")):
        with Disk(*args) as d:
            c = d.s.client()
            d.fill(100_000)
            d.write_until_refused(c)
            if stop == "signal":
                d.s.p.send_signal(signal.SIGTERM)
            else:
                try:
                    c.call("shutdown", "force")
                except (EOFError, OSError):
                    pass
            eq(d.s.p.wait(5), 1)
            assert "stopped, and lost what could not be written" in d.s.output(), d.s.output()


def test_a_snapshot_that_does_not_fit_stops_nobody():
    with Disk() as d:
        c = d.s.client()
        for i in range(300):
            eq(c.call("set", "k%d" % i, os.urandom(5000)), "OK")
        c.call("waitaof", 1, 0, 0)
        d.fill(400_000)
        fails(c.call("save"), "ERR %s/kv: No space left on device" % d.at)
        assert b"rdb_last_bgsave_status:err" in c.call("info", "persistence")
        assert b"aof_last_write_status:ok" in c.call("info", "persistence")
        eq(fine(d.s), [1, 0, 0])
        assert "could not make a snapshot" in d.s.output()
        for i in range(300, 320):
            eq(c.call("set", "k%d" % i, "x" * 1000), "OK")
        eq([f for f in d.files() if f.endswith(".tmp")], [])
        eq(d.s.stop(), 0)
        d.s.start()
        d.all_there(320)


def test_without_a_log_stopping_makes_the_last_snapshot():
    s = Server("--appendonly", "no", "--save", "3600 1")
    c = s.client()
    for how, there in (("signal", 1), ("shutdown", 1), ("nosave", 0), ("save", 1)):
        eq(c.call("set", how, 1), "OK")
        if how == "signal":
            s.stop()
        else:
            try:
                c.call("shutdown", *([] if how == "shutdown" else [how]))
            except (EOFError, OSError):
                pass
        eq(s.p.wait(5), 0)
        s.start()
        c = s.client()
        eq((how, c.call("exists", how)), (how, there))
    s.stop()


def test_shutdown_save_needs_no_save_points():
    s = Server("--appendonly", "no")
    c = s.client()
    eq(c.call("set", "a", 1), "OK")
    try:
        c.call("shutdown", "save")
    except (EOFError, OSError):
        pass
    eq(s.p.wait(5), 0)
    assert any(f.startswith("snap-") for f in os.listdir(s.dir)), os.listdir(s.dir)
    # And it is there again, though nothing is written unless somebody asks.
    s.start()
    c = s.client()
    eq(c.call("get", "a"), b"1")
    eq(c.call("set", "b", 2), "OK")
    eq(s.stop(), 0)
    s.start()
    c = s.client()
    eq(c.call("mget", "a", "b"), [b"1", None])
    # What belongs to a server that is running is left alone.
    other = Server("--appendonly", "no", dir=s.dir)
    eq(other.client().call("dbsize"), 0)
    eq(other.stop(), 0)
    eq((c.call("set", "b", 3), c.call("save"), s.stop()), ("OK", "OK", 0))
    s.start()
    eq(s.client().call("mget", "a", "b"), [b"1", b"3"])
    s.stop()
    fails(Server("--appendonly", "no").client().call("shutdown", "save", "nosave"), "ERR syntax error")


def test_a_replica_on_a_full_disk():
    with Server() as a, Disk() as d:
        x, y = a.client(), d.s.client()
        x.call("set", "first", 1)
        eq(y.call("replicaof", "127.0.0.1", a.port), "OK")
        until(lambda: y.call("get", "first") == b"1")
        # What does not fit has to wait, and what is there can still be read.
        d.fill(spare=100_000)
        for i in range(200):
            x.call("set", "k%d" % i, str(i) * 1000)
        until(lambda: "No space left on device" in d.s.output())
        x.call("set", "last", 1)
        time.sleep(1.2)
        eq(y.call("get", "first"), b"1"); eq(y.call("get", "last"), None)
        assert y.call("role")[4] < x.call("role")[1]
        d.make_room()
        until(lambda: y.call("get", "last") == b"1")
        eq(y.call("dbsize"), x.call("dbsize"))
        # A takeover does not wait for the disk: what has arrived counts.
        d.fill(spare=20_000)
        for i in range(100):
            x.call("set", "m%d" % i, "x" * 1000)
        time.sleep(0.5)
        # Nor does the primary wait for that disk for ever.
        x.call("config", "set", "shutdown-timeout", 1)
        a.stop()
        eq(y.call("replicaof", "no", "one"), "OK")
        eq([i for i in range(100) if y.call("exists", "m%d" % i) != 1], [])
        fails(y.call("set", "own", 1), "MISCONF")
        d.make_room()
        until(lambda: y.call("set", "own", 1) == "OK")
        d.s.kill()
        d.s.start()
        eq([i for i in range(100) if d.s.client().call("exists", "m%d" % i) != 1], [])
        a.start()


def test_replicas_get_what_does_not_fit():
    """What a primary has said yes to reaches its replicas even when it can't write it down itself."""
    for args in ((), ("--appendonly", "no")):
        with Disk(*args) as d:
            r, late = Server(), Server()
            try:
                c = d.s.client()
                for x in (r, late):
                    eq(x.conn().call("REPLICAOF", "127.0.0.1", d.s.port), "OK")
                eq(c.call("SET", "first", 1), "OK")
                eq(c.call("WAIT", 2, 9000), 2)
                freeze(late.p)
                d.fill(200_000)
                if args:
                    # The files are there only for the replicas. Nobody is refused anything.
                    for i in range(600):
                        eq(c.call("SET", "k%d" % i, "x" * 1000), "OK")
                    n = 600
                else:
                    n = d.write_until_refused(c)
                until(lambda: "cannot write to the disk" in d.s.output())
                eq(r.client().call("DBSIZE"), n + 1) if c.call("WAIT", 1, 5000) == 1 else fails(0, "WAIT")
                # One that has been away gets the rest, too, without a new copy of everything: there is no room for that.
                before = re.search(rb"sync_full:(\d+)", c.call("INFO", "stats"))[1]
                c.call("CLIENT", "KILL", "TYPE", "replica")
                late.p.send_signal(signal.SIGCONT)
                for x in (r, late):
                    until(lambda: x.client().call("DBSIZE") == n + 1, 20)
                until(lambda: c.call("INFO", "replication").count(b"state=online") == 2, 20)
                eq(re.search(rb"sync_full:(\d+)", c.call("INFO", "stats"))[1], before)
                # And one of them can take over.
                eq(c.call("FAILOVER", "TO", "127.0.0.1", r.port), "OK")
                until(lambda: r.client().call("ROLE")[0] == b"master", 20)
                eq(r.client().call("DBSIZE"), n + 1)
                eq(r.client().call("SET", "more", 1), "OK")
                d.make_room()
                for x in (d.s, late):
                    if x is late:
                        x.conn().call("REPLICAOF", "127.0.0.1", r.port)
                    until(lambda: x.client().call("GET", "more") == b"1", 20)
                    eq(x.client().call("DBSIZE"), n + 2)
            finally:
                late.p.send_signal(signal.SIGCONT)
                r.stop(); late.stop()


def test_a_copy_that_does_not_fit():
    with Server() as a, Disk() as d:
        x, y = a.client(), d.s.client()
        for i in range(100):
            x.call("set", "k%d" % i, os.urandom(10_000))
        x.call("save")
        y.call("set", "own", 1)
        d.fill(spare=300_000)
        eq(y.call("replicaof", "127.0.0.1", a.port), "OK")
        until(lambda: "cannot write the copy" in d.s.output())
        eq(y.call("get", "own"), b"1")
        d.make_room()
        until(lambda: y.call("dbsize") == 100, 12)
        eq(y.call("exists", "own"), 0)


def test_save_points_set_later_count():
    with Server("--appendonly", "no") as s:
        c = s.client()
        eq(c.call("config", "set", "save", "1 1"), "OK")
        eq(c.call("set", "a", 1), "OK")
        until(lambda: b"rdb_saves:0" not in c.call("info", "persistence"), 4)


def test_ways_to_stop_on_a_signal():
    with Server() as s:
        c = s.client()
        for name in ("shutdown-on-sigterm", "shutdown-on-sigint"):
            eq(c.call("config", "get", name), [name.encode(), b"default"])
            for good, shown in (("nosave now", b"nosave now"), ("save", b"save"), ("FORCE now", b"now force"), ("default", b"default")):
                eq(c.call("config", "set", name, good), "OK")
                eq(c.call("config", "get", name), [name.encode(), shown])
            for bad in ("", "soon", "save nosave", "default now"):
                fails(c.call("config", "set", name, bad), "ERR CONFIG SET failed")


def test_a_short_script_is_not_cut_in_half():
    s = Server()
    for _ in range(4):
        c = s.conn()
        c.send("eval", "for i = 1, 60000 do redis.call('incr', 'a') end for i = 1, 60000 do redis.call('incr', 'b') end return 1", 0)
        time.sleep(0.03)
        eq(s.stop(), 0)
        s.start()
        a, b = s.client().call("mget", "a", "b")
        eq(a, b)
    s.stop()


if __name__ == "__main__":
    names = dict(globals())
    if not can_have_disks():
        print("small disks left out: this system does not allow them")
        names = {k: v for k, v in names.items() if not (callable(v) and getattr(v, "__code__", None) and "Disk" in v.__code__.co_names)}
    main(names)
