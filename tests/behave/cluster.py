#!/usr/bin/env python3
"""Cluster mode: who serves a slot, what the others say, and what becomes of clients and keys when a slot moves."""
import json, os, shutil, signal, socket, ssl as tls, subprocess, tempfile, threading, time, urllib.error, urllib.request
from contextlib import contextmanager
from rig import BIN, P256, WINDOWS, Err, ask_to_stop, digest, eq, fails, freeze, main, openssl, until
from fleet import SLOTS, Conn, Member, form, free_port, settled, slot  # noqa

NO_SIX = False
try:
    with socket.socket(socket.AF_INET6) as s: s.bind(("::1", 0))
except OSError: NO_SIX = True


@contextmanager
def cluster(leads=2, replicas=0, *args):
    """Servers that share the slots. The first one has the lower ones."""
    ms = [Member(BIN, *args) for _ in range(leads + replicas)]
    try:
        for m in ms: m.start()
        form(ms[:leads], ms[leads:])
        yield ms
        for m in ms: assert m.alive() or m.p.returncode == 0, "a server is gone:\n" + m.log()[-3000:]
    finally:
        for m in ms: m.close()


@contextmanager
def one(*args, slots=True):
    m = Member(BIN, *args)
    try:
        m.start()
        if slots:
            eq(m.call("CLUSTER", "ADDSLOTSRANGE", 0, SLOTS - 1), "OK")
            until(lambda: m.info("cluster_state") == "ok")
        yield m
    finally: m.close()


def restart(m, *args):
    """Stops it as an administrator would, and starts it again with other settings."""
    ask_to_stop(m.p); eq(m.p.wait(20), 0)
    if args: m.args = [str(x) for x in args]
    m.start()


# Two tags, one for the lower third of all slots and one for the upper half.
LOW = next("{%d}" % i for i in range(100) if slot("{%d}" % i) < SLOTS // 3)
HIGH = next("{%d}" % i for i in range(100) if slot("{%d}" % i) >= SLOTS // 2)


def begin(a, b, j):
    """Slot `j` starts to go from a to b."""
    eq(b.call("CLUSTER", "SETSLOT", j, "IMPORTING", a.id()), "OK")
    eq(a.call("CLUSTER", "SETSLOT", j, "MIGRATING", b.id()), "OK")


def end(a, b, j):
    for m in (b, a): eq(m.call("CLUSTER", "SETSLOT", j, "NODE", b.id()), "OK")


def test_without_the_setting_nothing_is_different():
    m = Member(BIN)
    try:
        m.args = ["--cluster-enabled", "no"]
        m.start()
        c = m.conn()
        eq(c.call("MSET", "a", 1, "b", 2), "OK")
        fails(c.call("CLUSTER", "NODES"), "ERR This instance has cluster support disabled")
        eq(c.call("CLUSTER", "KEYSLOT", "a"), slot("a"))
        assert b"cluster_enabled:0" in c.call("INFO", "cluster")
        assert not os.path.exists(m.dir + "/nodes.conf")
    finally: m.close()


def test_who_serves_a_key():
    with cluster() as (a, b):
        x, y = a.conn(), b.conn()
        eq(x.call("SET", LOW + "k", 1), "OK")
        moved = "MOVED %d 127.0.0.1:%d" % (slot(HIGH), b.port)
        eq(str(x.call("GET", HIGH + "k")), moved)
        fails(x.call("MGET", LOW + "k", HIGH + "k"), "CROSSSLOT")
        # In a transaction the wrong command ends all of it.
        x.call("MULTI"); eq(str(x.call("SET", HIGH + "k", 1)), moved); x.call("SET", LOW + "k", 2)
        fails(x.call("EXEC"), "EXECABORT")
        eq(x.call("GET", LOW + "k"), b"1")
        eq(str(x.call("EVAL", "return redis.call('GET', KEYS[1])", 1, HIGH + "k")), moved)
        fails(x.call("EVAL", "return redis.call('GET', '%sk')" % HIGH, 1, LOW + "k"), "ERR Script attempted to access")
        eq(str(x.call("SPUBLISH", HIGH, "hi")), moved)
        # What has no keys goes anywhere, and so do channels.
        eq(x.call("PUBLISH", HIGH, "hi"), 0); eq(x.call("DBSIZE"), 1)
        eq(sorted(k for r in x.call("CLUSTER", "SLOTS") for k in [r[0], r[1], r[2][1]]), sorted([0, SLOTS // 2 - 1, a.port, SLOTS // 2, SLOTS - 1, b.port]))
        eq(y.call("HELLO", 3)[b"mode"], b"cluster")
        fails(x.call("REPLICAOF", "127.0.0.1", b.port), "ERR REPLICAOF not allowed in cluster mode.")


def test_whoever_comes_first():
    """The first connection that a server ever has gets its answers, too."""
    m = Member(BIN, "--threads", "1")
    try:
        p = subprocess.Popen([BIN, "--port", str(m.port), "--dir", m.dir, "--cluster-enabled", "yes", "--threads", "1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        m.p, end = p, time.time() + 20
        while True:
            try: c = Conn(m.port, timeout=5); break
            except OSError: assert time.time() < end; time.sleep(0.01)
        eq(c.call("CLUSTER", "ADDSLOTSRANGE", 0, 16383), "OK")
        until(lambda: c.call("SET", "k", "v") == "OK", 5)
        fails(c.call("CLUSTER", "RESET"), "ERR CLUSTER RESET can't")
    finally: m.close()


def test_a_slot_moves():
    with cluster() as (a, b):
        j = slot(LOW)
        x, y = a.conn(), b.conn()
        x.call("MSET", LOW + "1", "one", LOW + "2", "two"); x.call("PEXPIRE", LOW + "2", 100_000)
        begin(a, b, j)
        ask = "ASK %d 127.0.0.1:%d" % (j, b.port)
        eq(x.call("GET", LOW + "1"), b"one"); eq(str(x.call("GET", LOW + "3")), ask); eq(str(x.call("SET", LOW + "3", 1)), ask)
        fails(x.call("MGET", LOW + "1", LOW + "3"), "TRYAGAIN")
        fails(y.call("SET", LOW + "3", "three"), "MOVED")
        eq(y.call("ASKING"), "OK"); eq(y.call("SET", LOW + "3", "three"), "OK")
        fails(y.call("GET", LOW + "3"), "MOVED")
        eq(sorted(x.call("CLUSTER", "GETKEYSINSLOT", j, 10)), [LOW.encode() + b"1", LOW.encode() + b"2"])
        eq(x.call("MIGRATE", "127.0.0.1", b.port, "", 0, 5000, "KEYS", LOW + "1", LOW + "2", LOW + "9"), "OK")
        eq(x.call("MIGRATE", "127.0.0.1", b.port, LOW + "1", 0, 5000), "NOKEY")
        eq(x.call("CLUSTER", "COUNTKEYSINSLOT", j), 0)
        # Half moved, it is still half moved after a restart.
        restart(a); restart(b)
        until(lambda: a.info("cluster_state") == b.info("cluster_state") == "ok", 20)
        x, y = a.conn(), b.conn()
        eq(str(x.call("GET", LOW + "1")), ask)
        end(a, b, j)
        assert int(b.info("cluster_my_epoch")) > int(a.info("cluster_my_epoch"))
        eq(y.call("MGET", LOW + "1", LOW + "2", LOW + "3"), [b"one", b"two", b"three"])
        assert 0 < y.call("PTTL", LOW + "2") <= 100_000
        fails(x.call("GET", LOW + "1"), "MOVED")


def test_every_kind_of_value_can_move():
    with cluster() as (a, b):
        x, y = a.conn(), b.conn()
        k = lambda n: LOW + n
        x.call("SET", k("int"), 12); x.call("SET", k("str"), os.urandom(3000)); x.call("APPEND", k("str"), "x")
        x.call("RPUSH", k("list"), *range(2000)); x.call("SADD", k("ints"), 1, 2, 3); x.call("SADD", k("set"), *["m%d" % i for i in range(700)])
        x.call("HSET", k("hash"), "f", 1, "g", 2); x.call("HPEXPIRE", k("hash"), 90_000, "FIELDS", 1, "f")
        x.call("ZADD", k("zset"), 1.5, "a", 2, "b"); x.call("PFADD", k("hll"), *range(900)); x.call("SETBIT", k("bits"), 999, 1)
        x.call("XADD", k("stream"), "1-1", "f", "v"); x.call("XGROUP", "CREATE", k("stream"), "g", 0); x.call("XREADGROUP", "GROUP", "g", "me", "STREAMS", k("stream"), ">")
        x.call("JSON.SET", k("json"), "$", '{"a":[1,2,{"b":null}]}'); x.call("VADD", k("vectors"), "VALUES", 3, 1, 2, 3, "one")
        x.call("BF.ADD", k("bloom"), "x"); x.call("TS.ADD", k("series"), 1000, 1.5); x.call("GEOADD", k("geo"), 13.4, 52.5, "Berlin"); x.call("FT.SUGADD", k("hints"), "Berlin", 1.5, "PAYLOAD", "x")
        x.call("SQL", "CREATE TABLE \"%s\" AS SELECT i AS n, 'row ' || i AS t FROM range(30000) r(i)" % k("table"))
        names = sorted(x.call("CLUSTER", "GETKEYSINSLOT", slot(LOW), 100))
        assert len(names) >= 15, names
        each = lambda c: {n: digest(c, n) for n in names}
        want = each(x)
        begin(a, b, slot(LOW))
        eq(x.call("MIGRATE", "127.0.0.1", b.port, "", 0, 5000, "KEYS", *names), "OK")
        end(a, b, slot(LOW))
        eq(each(y), want)
        eq(y.call("XPENDING", k("stream"), "g")[0], 1)
        eq(y.call("TYPE", k("json")), "ReJSON-RL"); eq(y.call("FT.SUGGET", k("hints"), "ber", "WITHPAYLOADS"), [b"Berlin", b"x"])
        eq(y.call("SQL", 'SELECT count(*), min(t) FROM "%s"' % k("table"))[-1], [[30000, b"row 0"]])
        assert 0 < y.call("HPTTL", k("hash"), "FIELDS", 1, "f")[0] <= 90_000


def test_migrate_says_what_is_wrong():
    with one() as a, one() as b:
        x, y = a.conn(), b.conn(); y.call("CONFIG", "SET", "requirepass", "secret")
        x.call("SET", "k", 1)
        go = lambda *more: x.call("MIGRATE", "127.0.0.1", b.port, "k", 0, 2000, *more)
        fails(go(), "ERR Target instance replied with error: NOAUTH")
        fails(go("AUTH", "wrong"), "ERR Target instance replied with error: WRONGPASS")
        eq(go("COPY", "AUTH", "secret"), "OK"); eq(x.call("EXISTS", "k"), 1)
        fails(go("AUTH2", "default", "secret"), "ERR Target instance replied with error: BUSYKEY")
        eq(go("REPLACE", "AUTH2", "default", "secret"), "OK"); eq(x.call("EXISTS", "k"), 0); eq(y.call("GET", "k"), b"1")
        fails(x.call("MIGRATE", "127.0.0.1", b.port, "k", 0, 10, "KEYS", "a"), "ERR When using MIGRATE KEYS")
        x.call("SET", "k", 2)
        fails(x.call("MIGRATE", "127.0.0.1", free_port(), "k", 0, 500), "IOERR")
        eq(x.call("GET", "k"), b"2")
        # Passwords are nobody's business.
        x.call("CONFIG", "SET", "slowlog-log-slower-than", 0); go("AUTH", "secret"); go("AUTH2", "default", "secret")
        assert "secret" not in str(x.call("SLOWLOG", "GET", 10)) and "redacted" in str(x.call("SLOWLOG", "GET", 10))


def test_a_large_value_goes_out_bit_by_bit():
    """The network takes only a part of it at once. The rest has to follow, and whoever stops reading must not hold up everybody else."""
    with one() as a, one() as b, socket.socket() as l:
        x = a.conn(); x.s.settimeout(30)
        big = os.urandom(24 << 20); x.call("SET", "k", big)
        l.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096); l.bind(("127.0.0.1", 0)); l.listen(2)
        said = []
        def slow():
            c = l.accept()[0]; time.sleep(0.3); end = b""
            while not end.endswith(b"REPLACE\r\n"): d = c.recv(1 << 20); said.append(len(d)); end = (end + d)[-9:]
            c.sendall(b"+OK\r\n"); said.append(c)
        t = threading.Thread(target=slow, daemon=True); t.start()
        eq(x.call("MIGRATE", "127.0.0.1", l.getsockname()[1], "k", 0, 5000, "COPY", "REPLACE"), "OK"); t.join()
        said.pop().close(); assert sum(said) > len(big), sum(said)
        with socket.socket() as deaf:
            deaf.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096); deaf.bind(("127.0.0.1", 0)); deaf.listen(2)
            t = time.time(); fails(x.call("MIGRATE", "127.0.0.1", deaf.getsockname()[1], "k", 0, 700), "IOERR"); assert 0.6 < time.time() - t < 10, time.time() - t
        eq(x.call("MIGRATE", "127.0.0.1", b.port, "k", 0, 5000), "OK"); eq(x.call("EXISTS", "k"), 0); eq(b.call("GET", "k"), big)


def test_a_key_stays_when_the_other_server_falls_silent():
    """It has the key, but its replica does not, and it may be dying. Then the replica would take over without the key."""
    with cluster(2, 2) as ms:
        a, b, _, copy = ms
        k = LOW + "k"; j = slot(k)
        a.call("SET", k, "x"); begin(a, b, j)
        copy.freeze()
        said = []
        t = threading.Thread(target=lambda: said.append(a.conn().call("MIGRATE", "127.0.0.1", b.port, k, 0, 600)))
        try:
            t.start()
            until(lambda: b.call("CLUSTER", "COUNTKEYSINSLOT", j) == 1, 5)  # and now it asks its replica
            b.freeze()
            t.join()
        finally: b.thaw(); copy.thaw()
        fails(said[0], "IOERR")
        eq(a.call("GET", k), b"x")
        settled(ms)
        until(lambda: a.call("MIGRATE", "127.0.0.1", b.port, k, 0, 2000, "REPLACE") == "OK", 5)
        end(a, b, j)
        eq(b.call("GET", k), b"x")


def test_who_waits_is_told():
    with cluster() as (a, b):
        j, w = slot(LOW), a.conn()
        w.send("BLPOP", LOW + "list", 0)
        until(lambda: "blocked_clients:1" in a.call("INFO", "clients").decode())
        begin(a, b, j)
        # The key may still come while the slot is on its way.
        time.sleep(0.2)
        assert "blocked_clients:1" in a.call("INFO", "clients").decode()
        end(a, b, j)
        eq(str(w.read()), "MOVED %d 127.0.0.1:%d" % (j, b.port))


def test_watched_keys_that_move():
    with cluster() as (a, b):
        x, j = a.conn(), slot(LOW)
        x.call("SET", LOW + "k", 1); x.call("WATCH", LOW + "k"); eq(x.call("GET", LOW + "k"), b"1")
        begin(a, b, j); a.call("MIGRATE", "127.0.0.1", b.port, LOW + "k", 0, 5000)
        x.call("MULTI"); x.call("PING"); eq(x.call("EXEC"), None)


def test_channels_go_with_their_slot():
    with cluster(2, 1) as (a, b, c):
        s, r = a.conn(), c.conn()
        for x in (s, r):
            x.call("HELLO", 3); x.send("SSUBSCRIBE", LOW + "news"); eq(x.read()[0], b"ssubscribe")
        eq(a.call("SPUBLISH", LOW + "news", "hello"), 1)
        eq(s.read()[2], b"hello"); eq(r.read()[2], b"hello")
        fails(b.call("SPUBLISH", LOW + "news", "hello"), "MOVED")
        begin(a, b, slot(LOW)); end(a, b, slot(LOW))
        for x in (s, r): eq(list(x.read())[:2], [b"sunsubscribe", LOW.encode() + b"news"])
        # Other channels reach everybody.
        t = c.conn(); t.call("SUBSCRIBE", "all"); eq(b.call("PUBLISH", "all", "hi"), 0); eq(t.read()[2], b"hi")


def test_a_replica():
    with cluster(1, 1) as (a, c):
        eq(a.call("SET", "k", 1), "OK"); eq(a.call("WAIT", 1, 5000), 1)
        x = c.conn()
        eq(str(x.call("GET", "k")), "MOVED %d 127.0.0.1:%d" % (slot("k"), a.port))
        eq(x.call("READONLY"), "OK"); eq(x.call("GET", "k"), b"1"); fails(x.call("SET", "k", 2), "MOVED")
        eq(x.call("READWRITE"), "OK"); fails(x.call("GET", "k"), "MOVED")
        # Somebody wants them to swap places: nothing is lost, and those who write are kept waiting for a moment.
        stop, done, bad = threading.Event(), [0], []
        def write():
            y = a.conn()
            while not stop.is_set():
                r = y.call("INCR", "n")
                if isinstance(r, Err):
                    if not r.startswith("MOVED"): bad.append(r)
                    y = c.conn(); continue
                done[0] += 1
        t = threading.Thread(target=write); t.start(); time.sleep(0.3)
        eq(c.call("CLUSTER", "FAILOVER"), "OK")
        until(lambda: a.nodes()[a.id()]["boss"] == c.id(), 10)
        time.sleep(0.3); stop.set(); t.join()
        eq(bad, []); eq(int(c.call("GET", "n")), done[0])
        settled([a, c])


def test_the_primary_dies():
    with cluster(3, 3) as ms:
        a, c = ms[0], ms[3]
        a.call("SET", LOW + "k", 1); eq(a.call("WAIT", 1, 5000), 1)
        a.kill()
        until(lambda: c.nodes()[c.id()]["boss"] == "-" and c.info("cluster_state") == "ok", 20)
        eq(c.call("GET", LOW + "k"), b"1")
        a.start(); settled(ms)
        eq(a.nodes()[a.id()]["boss"], c.id())


def test_most_primaries_are_gone():
    """Nobody can be elected then. Somebody who knows better can still have a replica take over."""
    with cluster(3, 3) as ms:
        for m in ms[:2]: m.kill()
        rest = ms[2:]
        until(lambda: all(m.info("cluster_state") == "fail" for m in rest), 20)
        fails(ms[2].call("SET", HIGH + "k", 1), "CLUSTERDOWN")
        time.sleep(1); assert all(m.nodes()[m.id()]["boss"] != "-" for m in ms[3:])
        for m in ms[3:5]:
            r = m.call("CLUSTER", "FAILOVER", "TAKEOVER")
            assert r == "OK" or m.nodes()[m.id()]["boss"] == "-", r
        settled(rest); eq(ms[2].call("SET", HIGH + "k", 1), "OK")
        for m in ms[:2]: m.start()
        settled(ms); assert all(m.nodes()[m.id()]["boss"] != "-" for m in ms[:2])


def test_leaving_in_good_order():
    """A server that is about to stop has a replica take over first, whether SHUTDOWN or a signal says so."""
    with cluster(3, 3, "--shutdown-timeout", "0", "--shutdown-on-sigterm", "default") as ms:
        a, c = ms[0], ms[3]
        fails(a.call("SHUTDOWN", "SAFE"), "ERR")
        if not WINDOWS: eq(a.call("CONFIG", "SET", "shutdown-on-sigterm", "safe"), "OK"); a.p.terminate(); time.sleep(0.5); assert a.alive()
        for i, (old, new) in enumerate(((a, c), (c, a))[:1 if WINDOWS else 2]):  # it has no signals
            old.call("SET", LOW + "k", i); eq(old.call("WAIT", 1, 5000), 1)
            if i:
                eq(old.call("CONFIG", "SET", "shutdown-on-sigterm", "failover"), "OK")
                eq(old.call("CONFIG", "GET", "shutdown-on-sigterm"), [b"shutdown-on-sigterm", b"failover"]); old.p.terminate()
            else:
                try: old.call("SHUTDOWN", "FAILOVER")
                except (ConnectionError, EOFError, OSError): pass
            eq(old.p.wait(20), 0)
            until(lambda: new.nodes()[new.id()]["boss"] == "-" and new.info("cluster_state") == "ok", 1.5)
            eq(new.call("GET", LOW + "k"), b"%d" % i)
            if not i: old.start(); settled(ms); until(lambda: old.info("master_link_status", "replication") == "up", 20)


def test_a_slot_lost_on_the_way_out():
    """A server that waits for its replica before it stops still learns that a slot went away, and drops its keys."""
    with cluster(3, 1, "--shutdown-timeout", "60", "--shutdown-on-sigterm", "force") as ms:
        a, b, _, c = ms
        k = LOW + "k"
        eq(a.call("SET", k, 0), "OK"); eq(a.call("WAIT", 1, 5000), 1)
        freeze(c.p)
        try:
            eq(a.call("INCR", k), 1); a.p.terminate()
            until(lambda: int(a.info("shutdown_in_milliseconds") or 0) > 0, 10)
            b.call("CLUSTER", "BUMPEPOCH"); eq(b.call("CLUSTER", "SETSLOT", slot(k), "NODE", b.id()), "OK")
            until(lambda: "Deleting keys in dirty slot" in a.log(), 10)
            assert a.alive()
        finally: c.p.send_signal(signal.SIGCONT)
        eq(a.p.wait(20), 0)
        until(lambda: c.nodes()[c.id()]["boss"] == "-", 20)
        # What the old one did not pass on before it was gone, the new one deletes by itself, a moment after it took over.
        until(lambda: c.call("CLUSTER", "COUNTKEYSINSLOT", slot(k)) == 0, 10)


def test_data_of_a_server_that_was_alone():
    """Switching the cluster on keeps all data, and switching it off again, too."""
    m = Member(BIN, "--cluster-enabled", "no")
    try:
        m.start()
        for i in range(500): m.call("SET", "k%d" % i, i)
        m.call("SELECT", 0); m.call("RPUSH", "l", 1, 2, 3); d = digest(m)
        restart(m, "--cluster-enabled", "yes")
        eq(m.call("DBSIZE"), 501); eq(digest(m), d)
        eq(m.call("CLUSTER", "COUNTKEYSINSLOT", slot("l")), 1)
        have = lambda: [j for x, y in m.nodes()[m.id()]["slots"] for j in range(x, y + 1)]
        want = {slot("k%d" % i) for i in range(500)} | {slot("l")}
        until(lambda: set(have()) == want); mine = have()
        eq(m.call("CLUSTER", "ADDSLOTS", *sorted(set(range(SLOTS)) - set(mine))), "OK")
        until(lambda: m.info("cluster_state") == "ok")
        eq(m.call("INCR", "k7"), 8); m.call("BGSAVE"); d = digest(m)
        restart(m); until(lambda: m.info("cluster_state") == "ok")
        eq(digest(m), d)
        restart(m, "--cluster-enabled", "no")
        eq(digest(m), d); eq(m.call("MGET", "k7", "k8"), [b"8", b"8"])
    finally: m.close()


def test_databases_that_are_not_there():
    """A cluster has one database, unless somebody wants more. What lies in another one is not thrown away without a word."""
    m = Member(BIN, "--cluster-enabled", "no")
    try:
        m.start()
        c = m.conn(); c.call("SELECT", 3); c.call("SET", "k", 1)
        for snap in (False, True):
            if snap: m.call("BGREWRITEAOF"); until(lambda: "aof_rewrite_in_progress:0" in m.call("INFO", "persistence").decode())
            m.p.terminate(); m.p.wait(20)
            p = subprocess.run([BIN, "--port", str(m.port), "--dir", m.dir, "--cluster-enabled", "yes"], capture_output=True, text=True, timeout=20)
            assert p.returncode == 1 and "database 3" in p.stderr and "--cluster-databases" in p.stderr, p
            m.args = ["--cluster-enabled", "yes", "--cluster-databases", "4"]; m.start()
            until(lambda: m.nodes()[m.id()]["slots"] == [(slot("k"), slot("k"))])
            until(lambda: m.info("cluster_size") == "1"); m.call("CONFIG", "SET", "cluster-require-full-coverage", "no")
            c = m.conn(); eq(c.call("SELECT", 3), "OK"); until(lambda: c.call("GET", "k") == b"1")
            m.args = ["--cluster-enabled", "no"]; m.p.terminate(); m.p.wait(20); m.start()
    finally: m.close()


def test_the_past_and_queues():
    with cluster() as (a, b):
        x = a.conn()
        for i in range(3): x.call("SET", LOW + "k", i); time.sleep(0.02)
        eq(x.call("HISTORY", LOW + "k")[0][-1][-1], b"2")
        fails(x.call("HISTORY", HIGH + "k"), "MOVED")
        assert not isinstance(x.call("QPUSH", LOW + "jobs", "work"), Err); fails(x.call("QPUSH", HIGH + "jobs", "work"), "MOVED")


def test_back_to_a_key_whose_time_is_over():
    with cluster(2, 1) as (a, b, c):
        x, k = a.conn(), LOW + "k"; x.call("SET", k, "v", "PX", 100); time.sleep(0.03); t = int(time.time() * 1000); until(lambda: x.call("EXISTS", k) == 0)
        fails(b.call("REVERT", k, t), "MOVED"); eq((x.call("REVERT", k, t), x.call("GET", k), x.call("PTTL", k)), ("OK, without an expiry: the old one has passed", b"v", -1))
        y = c.conn(); y.call("READONLY"); until(lambda: y.call("GET", k) == b"v"); eq(y.call("PTTL", k), -1)
        l = LOW + "l"; x.call("LOCK", l, "ann", 600_000); time.sleep(0.03); t = int(time.time() * 1000); x.call("UNLOCK", l, "ann"); mine = x.call("LOCK", l, "ben", 600_000); fails(x.call("REVERT", l, t), "ERR somebody holds this lock now"); eq(x.call("LOCKINFO", l)[3], mine)


def test_questions_in_sql():
    """Every server knows its own keys, and says where a table is that it does not have."""
    with cluster(2) as (a, b):
        t = "far" + HIGH; j = slot(t); moved = "MOVED %d 127.0.0.1:%d" % (j, b.port)
        ask = lambda m, q: m.call("SQL", q)
        fails(ask(a, 'CREATE TABLE "%s" (n INT)' % t), moved); assert isinstance(ask(b, 'CREATE TABLE "%s" (n INT)' % t), list)
        for q in ('INSERT INTO "%s" VALUES (1)', 'SELECT * FROM "%s"', "SELECT * FROM tables('%s')", 'DROP TABLE "%s"'): fails(ask(a, q % t), moved)
        fails(a.call("ASOF", "-0s", "SQL", 'SELECT * FROM "%s"' % t), moved)
        ask(b, 'INSERT INTO "%s" VALUES (1)' % t); eq(ask(b, 'SELECT * FROM "%s"' % t)[5], [[1]])
        fails(ask(a, 'SELECT * FROM "near%s"' % LOW), "ERR Catalog Error"); fails(ask(b, 'SELECT * FROM "not%s"' % HIGH), "ERR Catalog Error")
        ask(a, 'CREATE TABLE "near%s" AS SELECT 1 AS n' % LOW)
        for m in (a, b): fails(ask(m, 'SELECT * FROM "near%s" JOIN "%s" USING (n)' % (LOW, t)), "CROSSSLOT" if m is a else ("CROSSSLOT", "MOVED"))
        begin(b, a, j); eq(b.call("MIGRATE", "127.0.0.1", a.port, t, 0, 5000), "OK"); end(b, a, j)
        eq(ask(a, 'SELECT * FROM "%s"' % t)[5], [[1]]); fails(ask(b, 'INSERT INTO "%s" VALUES (2)' % t), "MOVED %d 127.0.0.1:%d" % (j, a.port))


def test_a_script_is_alone_with_the_data():
    """Not even SQL writes while it reads, however much the thread for the cluster has to do meanwhile."""
    twice = "local n = redis.call('DBSIZE'); for i = 1, 60 do local x = 0; for j = 1, 2000 do x = x + 1 end; if redis.call('DBSIZE') ~= n then return 'changed' end end; return 'same'"
    with one("--threads", "2") as m:
        done, seen = [], []
        def write():
            try:
                with m.conn(timeout=60) as c: seen.append(c.call("SQL", "COPY (SELECT range AS id, range AS n FROM range(70000)) TO hashes('many:{id}')"))
            finally: done.append(1)
        def tell():
            with m.conn() as c:
                while not done: c.call("PUBLISH", "news", "x")
        ts = [threading.Thread(target=f) for f in (write, tell)]
        for t in ts: t.start()
        with m.conn() as c:
            while not done: seen.append(c.call("EVAL", twice, 0))
            for t in ts: t.join()
            eq(c.call("DBSIZE"), 70000)
        eq([x for x in seen if isinstance(x, Err) or x == b"changed"], [])
        assert b"same" in seen


def test_over_http():
    with cluster() as (a, b):
        def get(path, data=None):
            try: r = urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d%s" % (a.port, path), data=data), timeout=5)
            except urllib.error.HTTPError as e: r = e
            return r.status, json.loads(r.read())
        q = lambda *c: get("/", json.dumps(c).encode())
        eq(q("SET", LOW + "k", "v"), (200, {"result": "OK"}))
        code, r = q("GET", HIGH + "k")
        assert code >= 400 and r["error"] == "MOVED %d 127.0.0.1:%d" % (slot(HIGH), b.port), (code, r)


def test_the_tool():
    with cluster() as (a, b):
        cli = lambda *x, **k: subprocess.run([BIN, "cli", "-p", str(a.port), *x], capture_output=True, text=True, timeout=20, **k)
        eq(cli("-c", "SET", HIGH + "k", "v").stdout, "OK\n"); eq(b.call("GET", HIGH + "k"), b"v")
        r = cli("GET", HIGH + "k"); assert r.returncode == 1 and r.stdout.startswith("MOVED")
        eq(cli("-c", input="SET %s 1\nGET %s\nSET %s 2\nGET %s\n" % (LOW, LOW, HIGH, HIGH)).stdout, "OK\n1\nOK\n2\n")
        begin(a, b, slot(LOW))
        eq(cli("-c", "SET", LOW + "new", "x").stdout, "OK\n"); eq(b.call("CLUSTER", "GETKEYSINSLOT", slot(LOW), 9), [LOW.encode() + b"new"])


def test_encrypted():
    if not shutil.which("openssl"): print("left out: no openssl command to make certificates with"); return
    d = tempfile.mkdtemp(prefix="cluster-")
    ssl = lambda *a: openssl(d, *a)
    for ca in ("ca", "other"):
        ssl("req", "-x509", "-newkey", "ec", *P256, "-nodes", "-keyout", ca + ".key", "-out", ca + ".crt", "-days", "2", "-subj", "/CN=" + ca)
        ssl("req", "-new", "-newkey", "ec", *P256, "-nodes", "-keyout", ca + "-s.key", "-out", "s.csr", "-subj", "/CN=server")
        ssl("x509", "-req", "-sha256", "-in", "s.csr", "-CA", ca + ".crt", "-CAkey", ca + ".key", "-CAcreateserial", "-days", "2", "-out", ca + "-s.crt")
    how = lambda ca: ["--tls-cluster", "yes", "--tls-replication", "yes", "--tls-cert-file", "%s/%s-s.crt" % (d, ca), "--tls-key-file", "%s/%s-s.key" % (d, ca), "--tls-ca-cert-file", "%s/%s.crt" % (d, ca)]
    ms = []
    try:
        for ca in ("ca", "ca", "ca", "other"):
            m = Member(BIN); m.safe = free_port(); m.args = [*how(ca), "--tls-port", str(m.safe)]; m.start(); ms.append(m)
        a, b, c, stranger = ms
        for i, m in enumerate((a, b, c)): eq(m.call("CLUSTER", "SET-CONFIG-EPOCH", i + 1), "OK")
        for m in (b, c): eq(m.call("CLUSTER", "MEET", "127.0.0.1", a.safe), "OK")
        until(lambda: all(len(m.nodes()) == 3 and "handshake" not in str(m.nodes()) for m in (a, b, c)), 20)
        eq(a.call("CLUSTER", "ADDSLOTSRANGE", 0, SLOTS // 2), "OK"); eq(b.call("CLUSTER", "ADDSLOTSRANGE", SLOTS // 2 + 1, SLOTS - 1), "OK")
        until(lambda: a.id() in c.nodes() and c.nodes()[a.id()]["slots"]); eq(c.call("CLUSTER", "REPLICATE", a.id()), "OK")
        settled((a, b, c)); until(lambda: c.info("master_link_status", "replication") == "up", 20)
        # Everybody is told the port that is like the one they came to.
        x = a.conn(); eq(str(x.call("GET", HIGH + "k")), "MOVED %d 127.0.0.1:%d" % (slot(HIGH), b.port))
        x.call("SET", LOW + "k", "v"); eq(x.call("WAIT", 1, 5000), 1)
        how = tls.create_default_context(cafile=d + "/ca.crt"); how.check_hostname = False; how.load_cert_chain(d + "/ca-s.crt", d + "/ca-s.key")
        how.verify_flags &= ~getattr(tls, "VERIFY_X509_STRICT", 0)
        y = a.conn(); y.s = how.wrap_socket(socket.create_connection(("127.0.0.1", a.safe)))
        eq(str(y.call("GET", HIGH + "k")), "MOVED %d 127.0.0.1:%d" % (slot(HIGH), b.safe))
        ask = "return redis.call('CLUSTER', 'SLOTS')"
        for one, port in ((x, a.port), (y, a.safe)):
            for args in (("CLUSTER", "SLOTS"), ("EVAL", ask, 0), ("EVAL", ask, 1, LOW + "k")): eq(one.call(*args)[0][2][1], port)
        begin(a, b, slot(LOW)); eq(x.call("MIGRATE", "127.0.0.1", b.safe, LOW + "k", 0, 5000), "OK"); end(a, b, slot(LOW))
        eq(b.call("GET", LOW + "k"), b"v")
        # Neither without encryption nor with papers of somebody else.
        stranger.call("CLUSTER", "MEET", "127.0.0.1", a.safe); time.sleep(1.5)
        assert stranger.id() not in a.nodes() and all("handshake" in n["flags"] or "myself" in n["flags"] for n in stranger.nodes().values()), stranger.nodes()
        with socket.create_connection(("127.0.0.1", a.safe + 10_000), timeout=3) as s:
            s.sendall(b"RCmb\x00\x00\x08\x00" + b"\0" * 3000)
            try: assert b"RCmb" not in s.recv(100)
            except ConnectionError: pass
    finally:
        for m in ms: m.close()
        shutil.rmtree(d, ignore_errors=True)


def test_nonsense_on_the_bus():
    with cluster() as (a, b):
        for d in (b"GET / HTTP/1.1\r\n\r\n", b"RCmb" + b"\xff" * 5000, b"RCmb\x00\x00\x08\x00\x00\x01" + b"\0" * 3000, os.urandom(9000)):
            with socket.create_connection(("127.0.0.1", a.port + 10_000), timeout=5) as s:
                s.sendall(d); s.shutdown(socket.SHUT_WR)
                try:
                    while s.recv(1000): pass
                except OSError: pass
        many = [socket.create_connection(("127.0.0.1", a.port + 10_000), timeout=5) for _ in range(50)]
        eq(a.call("SET", LOW + "k", 1), "OK")
        for s in many: s.close()
        settled([a, b])


def test_the_file():
    with cluster() as (a, b):
        t = open(a.dir + "/nodes.conf").read()
        assert "myself,master" in t and t.rstrip().splitlines()[-1].startswith("vars currentEpoch"), t
        a.p.terminate(); a.p.wait(20)
        # Whoever changed it by hand and made a mistake wants to hear of it.
        open(a.dir + "/nodes.conf", "w").write(t.replace("myself,master", "myself,king"))
        p = subprocess.run([BIN, "--port", str(a.port), "--dir", a.dir, "--cluster-enabled", "yes"], capture_output=True, text=True, timeout=20)
        assert p.returncode != 0 and "corrupted cluster config file" in p.stdout + p.stderr, p
        open(a.dir + "/nodes.conf", "w").write(t)
        a.start(); settled([a, b])


def in_the_way(m):
    """A folder where its file belongs. The server may write that file at any moment, also between the two steps."""
    for _ in range(1000):
        try: os.remove(m.dir + "/nodes.conf")
        except FileNotFoundError: pass
        try: return os.mkdir(m.dir + "/nodes.conf")
        except FileExistsError: pass
    raise AssertionError("the file came back a thousand times")


def test_the_folder_is_made():
    """As without a cluster: a new server needs no folder, and what it makes is for its owner only."""
    with tempfile.TemporaryDirectory() as t:
        d = os.path.join(t, "not", "there")
        m = Member(BIN, "--dir", d)
        try:
            m.start(); name = m.call("CLUSTER", "MYID"); eq(m.call("CONFIG", "GET", "dir")[1], d.encode())
            m.kill(); m.start(); eq(m.call("CLUSTER", "MYID"), name)
            if not WINDOWS: eq([os.stat(x).st_mode & 0o077 for x in (d, d + "/nodes.conf")], [0, 0])
        finally: m.close()


def test_a_file_that_cannot_be_written():
    """Nobody hears of what is not written down: such a server falls silent, and its replica steps in."""
    with cluster(3, 1) as ms:
        a, b, _, c = ms
        eq(a.call("SET", LOW + "k", 1), "OK"); eq(a.call("WAIT", 1, 5000), 1)
        in_the_way(a)
        fails(a.call("CLUSTER", "BUMPEPOCH"), "ERR error saving the cluster node config")
        eq(a.call("PING"), "PONG"); assert "cannot write the cluster config file" in a.log()
        until(lambda: c.nodes()[c.id()]["boss"] == "-" and c.info("cluster_state") == "ok", 20)
        until(lambda: a.info("cluster_state") == "fail", 20)
        os.rmdir(a.dir + "/nodes.conf")
        until(lambda: a.nodes()[a.id()]["boss"] == c.id(), 20); until(lambda: a.info("master_link_status", "replication") == "up", 20)
        # With best-effort, it goes on as if nothing were.
        eq(c.call("CONFIG", "SET", "cluster-config-save-behavior", "best-effort"), "OK")
        in_the_way(c)
        # `a` and `c` had taken the same epoch, one without a vote and one with. If `c` had to give way, `b` has to know first, or
        # it takes the same one again.
        until(lambda: b.nodes()[c.id()]["epoch"] == c.nodes()[c.id()]["epoch"], 10)
        eq(str(b.call("CLUSTER", "BUMPEPOCH"))[:6], "BUMPED"); until(lambda: c.nodes()[b.id()]["epoch"] == b.nodes()[b.id()]["epoch"], 10)
        eq(str(c.call("CLUSTER", "BUMPEPOCH"))[:6], "BUMPED"); epoch = c.info("cluster_my_epoch")
        until(lambda: b.nodes()[c.id()]["epoch"] == int(epoch), 10); os.rmdir(c.dir + "/nodes.conf")


def test_an_address_that_is_not_there():
    if not NO_SIX: return
    m = Member(BIN, "--bind", "127.0.0.1", "::1")
    try: m.start(); eq(m.call("PING"), "PONG")
    finally: m.close()


if __name__ == "__main__":
    main(globals())
