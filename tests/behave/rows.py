"""Several MSET that arrive together are done together. Nobody must be able to tell, but by the clock."""
import re, threading
from rig import *


def info(s, part): return dict(l.split(":", 1) for l in s.conn().call("INFO", part).decode().splitlines() if ":" in l)


def one_by_one(c, cmds): return [c.call(*x) for x in cmds]


def some(n, keys=60):
    """MSETs with other things in between, some of them wrong."""
    out = []
    for _ in range(n):
        x = random.random()
        k = lambda: "k%d" % random.randrange(keys)
        if x < 0.8: out.append(["MSET"] + [y for _ in range(random.randint(4, 12)) for y in (k(), "v%d" % random.randrange(10**random.randint(1, 30)))])
        elif x < 0.84: out.append(["mset"] + [k() for _ in range(9 + 2 * random.randint(0, 1))])  # one is missing
        elif x < 0.88: out.append(["MGET"] + [k() for _ in range(8)])
        elif x < 0.91: out.append(["RPUSH", k(), "x"])
        elif x < 0.93: out.append(["SELECT", random.randrange(2)])
        elif x < 0.95: out.append(["PEXPIRE", k(), 1])
        elif x < 0.97: out.append(["MSETNX"] + [y for _ in range(5) for y in (k(), "new")])
        else: out.append(["DEL", k(), k()])
    return out


def test_the_same_as_one_by_one():
    with Server() as a, Server() as b:
        x, y = a.conn(), b.conn()
        for _ in range(40):
            cmds = [c for c in some(60) if c[0] != "PEXPIRE"]
            eq(x.many(cmds), one_by_one(y, cmds))
            eq(a.conn().call("DEBUG", "DIGEST"), b.conn().call("DEBUG", "DIGEST"))
        for s in (a, b): s.conn().call("INFO")
        stats = [s.conn().call("INFO", "commandstats").decode() for s in (a, b)]
        want = [re.search(r"cmdstat_mset:calls=(\d+),.*,rejected_calls=(\d+),failed_calls=(\d+)", t).groups() for t in stats]
        eq(want[0], want[1])
        assert int(want[0][0]) > 1000 and int(want[0][2]) > 20
        eq(*[re.search(r"errorstat_ERR:count=(\d+)", s.conn().call("INFO", "errorstats").decode())[1] for s in (a, b)])


def test_it_survives_and_a_replica_has_it():
    with Server("--appendfsync", "always") as s, Server("--replicaof", "127.0.0.1", str(s.port)) as r:
        c = s.conn()
        until(lambda: info(r, "replication")["master_link_status"] == "up")
        for _ in range(30): c.many(some(50))
        time.sleep(0.05); c.call("DBSIZE")
        for k in range(60): c.call("PERSIST", "k%d" % k)
        want = c.call("DEBUG", "DIGEST"); eq(c.call("WAIT", 1, 5000), 1)
        eq(r.conn().call("DEBUG", "DIGEST"), want)
        s.kill(); s.start()
        eq(s.conn().call("DEBUG", "DIGEST"), want)


def test_nobody_sees_half_of_it(r):
    port = r.s.getpeername()[1]
    keys = ["a%d" % i for i in range(12)]
    r.call("MSET", *[y for k in keys for y in (k, 0)])
    end, bad, seen = time.time() + 2, [], set()

    def write(n):
        c, i = Conn(port), n
        while time.time() < end:
            c.many([["MSET"] + [y for k in random.sample(keys, len(keys)) for y in (k, i + j * 2)] for j in range(16)]); i += 32

    def look():
        c = Conn(port)
        while time.time() < end:
            v = c.call("MGET", *keys); seen.add(v[0])
            if len(set(v)) != 1: bad.append(v); return
    ts = [threading.Thread(target=f, args=a) for f, a in ((write, (0,)), (write, (1,)), (look, ()), (look, ()))]
    for t in ts: t.start()
    for t in ts: t.join()
    eq(bad, []); assert len(seen) > 20


def test_what_others_hear(r):
    port = r.s.getpeername()[1]
    was = r.call("CONFIG", "GET", "notify-keyspace-events")
    r.call("CONFIG", "SET", "notify-keyspace-events", "KEA")
    ear, copy, watch, wait = Conn(port), Conn(port), Conn(port), Conn(port)
    r.call("DEL", *["e%d" % i for i in range(30)]); r.call("RPUSH", "e3", 1); r.call("SET", "e4", 1)
    ear.call("PSUBSCRIBE", "__keyevent@0__:*")
    copy.call("HELLO", 3); copy.call("CLIENT", "TRACKING", "ON"); eq(copy.call("GET", "e4"), b"1")
    watch.call("WATCH", "e5"); watch.call("MULTI"); watch.call("PING")
    wait.send("BLPOP", "e6", 0); until(lambda: b" cmd=blpop" in r.call("CLIENT", "LIST"))
    want, cmds = [], []
    for _ in range(12):
        ks = ["e%d" % random.randrange(30) for _ in range(6)] + ["e4", "e5", "e6"]
        cmds.append(["MSET"] + [y for k in ks for y in (k, "x")]); want += ks
    eq(r.many(cmds), ["OK"] * 12)
    got = [ear.read() for _ in want]
    eq([m[3].decode() for m in got], want); eq({m[2] for m in got}, {b"__keyevent@0__:set"})
    eq(copy.read(), [b"invalidate", [b"e4"]])
    eq(watch.call("EXEC"), None)
    eq(r.call("DEL", "e6"), 1); r.call("RPUSH", "e6", "at last"); eq(wait.read(), [b"e6", b"at last"])
    r.call("CONFIG", "SET", "notify-keyspace-events", was[1])


def test_where_every_command_is_looked_at():
    big = [["MSET"] + [y for i in range(6) for y in ("k%d" % (i + n), "v%d" % n)] for n in range(10)]
    with Server("--slowlog-log-slower-than", "0") as s:
        c, m = s.conn(), s.conn()
        m.call("MONITOR"); eq(c.many(big), ["OK"] * 10)
        for x in big: assert '"MSET" "%s"' % x[1] in m.read()
        m.s.close(); until(lambda: info(s, "clients")["connected_clients"] in ("1", "2"))
        c.call("SLOWLOG", "RESET"); eq(c.many(big), ["OK"] * 10)
        eq([x[3][:3] for x in c.call("SLOWLOG", "GET", 10)], [[y.encode() for y in x[:3]] for x in big[::-1]])
        # What a user may not do
        c.call("ACL", "SETUSER", "u", "on", ">p", "~k0", "~k1", "~k2", "~k3", "~k4", "~k5", "+@all")
        u = s.conn(); u.call("AUTH", "u", "p"); got = u.many(big)
        eq(got[0], "OK"); [fails(x, "NOPERM") for x in got[1:]]
        # Quiet clients, transactions, and those who left behind half a command
        q = s.conn(); q.send("CLIENT", "REPLY", "OFF")
        for x in big: q.send(*x)
        q.send("CLIENT", "REPLY", "ON"); eq(q.read(), "OK")
        eq(c.many([["MULTI"]] + big + [["EXEC"]]), ["OK"] + ["QUEUED"] * 10 + [["OK"] * 10])
        half = b"".join(b"*%d\r\n" % len(x) + b"".join(b"$%d\r\n%s\r\n" % (len(y), y.encode()) for y in x) for x in big)
        for cut in range(1, len(half), 97):
            c.s.sendall(half[:cut]); time.sleep(0.001); c.s.sendall(half[cut:]); eq([c.read() for _ in big], ["OK"] * 10)
        c.s.sendall(half + b"*3\r\n$x\r\n"); eq([c.read() for _ in big], ["OK"] * 10); fails(c.read(), "ERR Protocol error")
        c = s.conn(); c.call("CONFIG", "SET", "maxmemory", 1)
        [fails(x, "OOM") for x in c.many(big)]
        c.call("CONFIG", "SET", "maxmemory", 0); eq(c.many(big), ["OK"] * 10)
        # A pause, and somebody else's script
        d = s.conn(); d.call("CLIENT", "PAUSE", 300, "WRITE"); t = time.time(); eq(c.many(big), ["OK"] * 10); assert time.time() - t > 0.2
        d.call("CONFIG", "SET", "busy-reply-threshold", 50)
        d.send("EVAL", "while redis.call('EXISTS', 'stop') == 0 do end", 0); time.sleep(0.3)
        [fails(x, "BUSY") for x in c.many(big)]
        c.call("SCRIPT", "KILL"); fails(d.read()); eq(c.many(big), ["OK"] * 10)


def test_a_replica_refuses_them_all():
    big = [["MSET"] + [y for i in range(6) for y in ("k%d" % (i + n), n)] for n in range(5)]
    with Server() as s, Server("--replicaof", "127.0.0.1", str(s.port)) as r:
        until(lambda: info(r, "replication")["master_link_status"] == "up")
        [fails(x, "READONLY") for x in r.conn().many(big)]
        c = s.conn(); eq(c.many(big), ["OK"] * 5)
        eq(c.call("WAIT", 1, 5000), 1); eq(r.conn().call("DBSIZE"), 10)


main(globals(), Server)
