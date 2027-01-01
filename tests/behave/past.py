#!/usr/bin/env python3
"""HISTORY, ASOF and REVERT, down to a single change: many of them happen in one millisecond."""
import os, random, shutil, signal, subprocess, tempfile, time
from rig import BIN, Conn, Err, Server, digest, eq, fails, free_port, main, until

DEBUG = ("--enable-debug-command", "yes")


def at_once(c, *lines):
    """Sends all commands in one go."""
    c.s.sendall(b"".join(c.pack(x if isinstance(x, tuple) else x.split()) for x in lines))
    return [c.read() for _ in lines]


def ids(c, key, *more): return [i.decode() for i, _ in c.call("HISTORY", key, "WITHIDS", *more)]
def told(h): return [(i.decode(), b" ".join(a).decode("latin1")) for i, a in h]


def together(c, make, n):
    """Tries until `n` changes of a new key fall into one millisecond. `make` answers the commands for a key."""
    for i in range(200):
        k = "k%d" % i
        at_once(c, *make(k))
        h = c.call("HISTORY", k)
        eq(len(h), n)
        if len({t for t, _ in h}) == 1: return k, h[0][0]
    raise AssertionError("never in one millisecond")


def run(*args, code=0):
    r = subprocess.run([BIN, *map(str, args)], stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    assert r.returncode == code, (args, r.returncode, r.stdout, r.stderr)
    return r.stdout + r.stderr


def test_what_was_there_between_two_changes():
    with Server() as s:
        c = s.conn()
        k, t = together(c, lambda k: ("QPUSH %s a ID j1" % k, "QPOP %s" % k), 2)
        h = c.call("HISTORY", k, "WITHIDS")
        eq([(int(i.split(b"-")[0]), a) for i, a in h], [(x, a) for x, a in c.call("HISTORY", k)])
        (popped, _), (pushed, _) = told(h)
        eq(int(popped.split("-")[1]), int(pushed.split("-")[1]) + 1)
        ready = lambda *at: dict(zip(*[iter(c.call(*at, "QINFO", k) or [])] * 2)).get(b"ready")
        eq((ready("ASOF", pushed), ready("ASOF", popped), ready("ASOF", t + 1)), (1, 0, 0))
        eq((c.call("ASOF", t - 1, "EXISTS", k), c.call("REVERT", k, pushed), ready()), (0, "OK", 1))
        eq(ids(c, k)[1:], [popped, pushed])
        # The options go together in any order, and an id says where to begin as a time does.
        eq((ids(c, k, "COUNT", 2)[1], ids(c, k, "SINCE", popped)[1:]), (popped, [popped]))
        eq(told(c.call("HISTORY", k, "SINCE", pushed, "WITHIDS", "COUNT", 9))[1:], told(h))
        eq([a for _, a in c.call("HISTORY", k, "SINCE", popped)][1:], [h[0][1]])


def test_deleted_and_made_again():
    with Server() as s:
        c = s.conn()
        k, t = together(c, lambda k: ("SET %s one" % k, "DEL %s" % k, "HSET %s f 1" % k, "DEL %s" % k, "SET %s two" % k), 5)
        v = ids(c, k)[::-1]
        eq([c.call("ASOF", i, "TYPE", k) for i in v], ["string", "none", "hash", "none", "string"])
        eq([c.call("REVERT", k, i) and c.call("TYPE", k) for i in v], ["string", "none", "hash", "none", "string"])
        eq((c.call("GET", k), len(set(ids(c, k)))), (b"two", 10))


def test_a_transaction_is_one_change():
    with Server() as s:
        c = s.conn()
        eq(at_once(c, "SET a 0", "MULTI", "SET a 1", "SET b 1", "INCR a", "EXEC", "INCR a")[-2:], [["OK", "OK", 2], 3])
        h = told(c.call("HISTORY", "a", "WITHIDS"))
        eq([x for _, x in h], ["INCR a", "INCR a", "SET a 1", "SET a 0"])
        assert h[1][0] == h[2][0] and len({i for i, _ in h}) == 3, h
        eq(ids(c, "b"), [h[1][0]])
        eq([c.call("ASOF", i, "MGET", "a", "b") for i, _ in h], [[b"3", b"1"], [b"2", b"1"], [b"2", b"1"], [b"0", None]])
        # So is a script.
        c.call("EVAL", "for i = 1, 5 do redis.call('incr', KEYS[1]) end redis.call('set', KEYS[2], 'x')", 2, "n", "m")
        n = ids(c, "n"); eq((len(n), len(set(n)), ids(c, "m")), (5, 1, n[:1]))
        eq(c.call("ASOF", n[0], "MGET", "n", "m"), [b"5", b"x"])


def test_ids_count_over_all_keys():
    """So one names a moment for any number of keys, and for a question in SQL."""
    with Server() as s:
        c = s.conn()
        for _ in range(100):
            c.call("FLUSHALL"); time.sleep(0.002)
            at_once(c, *("SET %s %d" % (k, i) for i in range(3) for k in "abc"))
            v = [ids(c, k) for k in "abc"]
            if len({i.split("-")[0] for x in v for i in x}) == 1: break
        t = v[0][0].split("-")[0]
        eq([[i for i in x if i.startswith(t)][:3] for x in v], [["%s-%d" % (t, 3 * i + j) for i in (2, 1, 0)] for j in range(3)])
        eq([c.call("ASOF", "%s-%d" % (t, i), "MGET", *"abc") for i in (0, 4, 8)], [[b"0", None, None], [b"1", b"1", b"0"], [b"2"] * 3])
        q = "SELECT key, value FROM strings('*') ORDER BY key"
        r = c.call("ASOF", "%s-4" % t, "SQL", q)
        assert not isinstance(r, Err), r
        assert repr(r).count("b'1'") + repr(r).count("'1'") >= 2 and repr(r) != repr(c.call("SQL", q)), r
        eq(repr(c.call("SQL", "SELECT key, value FROM strings('*', as_of := '%s-4') ORDER BY key" % t)), repr(r))
        fails(c.call("ASOF", "%s-9" % t, "SQL", q), "ERR")
        # `rewind` and `export` take one as well.
        s.stop()
        out = os.path.join(s.dir, "then.rdb")
        run("export", "--at", "%s-4" % t, out, s.dir)
        with Server("--import", out) as x: eq(x.conn().call("MGET", *"abc"), [b"1", b"1", b"0"])
        assert b"there is no change %s-9" % t.encode() in run("rewind", "--to", "%s-9" % t, s.dir, code=1)
        assert b"3 keys" in run("rewind", "--to", "%s-4" % t, s.dir)
        s.start(); c = s.conn()
        eq(c.call("MGET", *"abc"), [b"1", b"1", b"0"])
        eq([ids(c, k)[:3] for k in "abc"], [x[:3] for x in v])
        eq(c.call("ASOF", "%s-8" % t, "MGET", *"abc"), [b"2"] * 3)  # what came after is not gone


def test_what_is_no_id():
    with Server() as s:
        c = s.conn(); c.call("SET", "k", 1)
        i = ids(c, "k")[0]; t, n = i.split("-")
        for x in ("%s-%d" % (t, int(n) + 1), "%d-0" % (int(t) - 1)):
            for cmd in (("ASOF", x, "GET", "k"), ("REVERT", "k", x), ("HISTORY", "k", "SINCE", x)): eq(c.call(*cmd), Err("ERR there is no change %s" % x))
        for x in (t + "-", t + "-*", t + "-x", i + "-0", t + "--1", "9" * 30 + "-0"):
            for cmd in (("ASOF", x, "GET", "k"), ("REVERT", "k", x), ("HISTORY", "k", "SINCE", x)): fails(c.call(*cmd), "ERR a change is named by its time and a number, like ")
        eq(c.call("ASOF", "%d-0" % (int(t) + 10**7), "GET", "k"), Err("ERR that time is still to come"))
        fails(c.call("ASOF", "x-0", "GET", "k"), "ERR a time is seconds since 1970")
        fails(c.call("HISTORY", "k", "WITHID"), "ERR syntax error"); fails(c.call("HISTORY", "k", "COUNT", "WITHIDS"), "ERR value is not an integer")
        # What there was before says what it said before.
        eq(c.call("HISTORY", "k"), [[int(t), [b"SET", b"k", b"1"]]])
        eq((c.call("GET", "k"), c.call("ASOF", int(t) + 1, "GET", "k")), (b"1", b"1"))


def crowd(c, r, n=400):
    """Random changes in bursts, and what `m` was after each of its own."""
    for _ in range(n // 20):
        at_once(c, *(r.choice(["INCR m", "APPEND s x", "RPUSH l %d" % r.randrange(9), "LPOP l", "SADD e %d" % r.randrange(99), "SPOP e", "INCR m"]) for _ in range(20)))


def every(c, keys=("m", "s", "l", "e")): return {k: told(c.call("HISTORY", k, "COUNT", 5000, "WITHIDS")) for k in keys}


def reads(c, i): return [c.call("ASOF", i, "GET", "m"), c.call("ASOF", i, "STRLEN", "s"), c.call("ASOF", i, "LRANGE", "l", 0, -1), sorted(c.call("ASOF", i, "SMEMBERS", "e"))]


def test_they_stay_the_same():
    """After a new snapshot, a kill and a start, and on a replica, whether it was there from the beginning or not."""
    r = random.Random(7)
    with Server(*DEBUG, "--appendfsync", "always") as s, Server(*DEBUG) as y, Server(*DEBUG) as z:
        c, cy, cz = s.conn(), y.conn(), z.conn()
        up = lambda x: b"master_link_status:up" in x.call("INFO", "replication")
        def same(x): until(lambda: up(x) and digest(x) == digest(c), 10)
        eq(cy.call("REPLICAOF", "127.0.0.1", s.port), "OK"); until(lambda: up(cy), 10)
        crowd(c, r)
        for _ in range(2):
            c.call("BGREWRITEAOF"); crowd(c, r)
            until(lambda: b"aof_rewrite_in_progress:0" in c.call("INFO", "persistence"), 10)
        want = every(c)
        assert max(int(i.split("-")[1]) for h in want.values() for i, _ in h) > 5
        # `m` only ever counts up by one, so what it was tells whether the right change was meant.
        m = [i for i, _ in want["m"]][::-1]
        for j in r.sample(range(len(m)), 25): eq(c.call("ASOF", m[j], "GET", "m"), b"%d" % (j + 1))
        some = {i: reads(c, i) for i in r.sample([i for h in want.values() for i, _ in h], 12)}
        same(cy)
        eq(every(cy), want)
        for i in some: eq(reads(cy, i), some[i])
        # One that comes later has only what comes after the snapshot that it was sent. In that very millisecond, nobody
        # there knows how many changes there were before.
        eq(cz.call("REPLICAOF", "127.0.0.1", s.port), "OK"); until(lambda: up(cz), 10); time.sleep(0.01)
        crowd(c, r, 100); same(cz)
        late, all_ = every(cz), every(c)
        assert sum("-" in i for h in late.values() for i, _ in h) > 100
        first = min((i.split("-")[0] for h in late.values() for i, _ in h), key=int)
        for k in late:
            for (i, x), (j, y) in zip(late[k], all_[k]): assert x == y and i in (j, first) and j.startswith(i), (k, i, j, first)
        eq(cz.call("ASOF", m[0], "GET", "m"), Err("ERR history does not go back that far"))
        s.kill(); s.start(); c = s.conn()
        eq(every(c), all_)
        for i in some: eq(reads(c, i), some[i])
        s.stop(); s.start(); c = s.conn(); crowd(c, r, 60)
        now = every(c)
        for k in now: eq(now[k][-len(all_[k]):], all_[k])


def test_where_the_history_ends():
    """What went with older files does not count, so the same millisecond has no numbers any more: only the time is left."""
    r = random.Random(3)
    with Server(*DEBUG, "--history-hours", "0") as s:
        c = s.conn()
        for _ in range(40):
            crowd(c, r, 100); c.send("BGREWRITEAOF"); crowd_after = [c.pack(("INCR", "m"))] * 50
            c.s.sendall(b"".join(crowd_after)); [c.read() for _ in range(51)]
            until(lambda: b"aof_rewrite_in_progress:0" in c.call("INFO", "persistence"), 10)
            time.sleep(0.05)
            h = told(c.call("HISTORY", "m", "COUNT", 5000, "WITHIDS"))
            bare = [i for i, _ in h if "-" not in i]
            assert [i for i, _ in h][len(h) - len(bare):] == bare and len(set(bare)) <= 1, (bare, h[-3:])
            if bare: break
        n = int(c.call("GET", "m"))
        for j, (i, _) in enumerate(h):
            if j % 7 == 0 or len(h) - j < 5:
                got = c.call("ASOF", i if "-" in i else i + "-0", "GET", "m")
                eq(got, b"%d" % (n - j) if "-" in i else Err("ERR history does not go back that far"))



GAP, SHORT = "the log has a gap before that time", "history does not go back that far"


def keys_at(c, t): return c.call("ASOF", t if isinstance(t, str) else "%.4f" % t, "SQL", "SELECT count(*) FROM keys()")
def some_time_later(): time.sleep(0.06); t = time.time(); time.sleep(0.06); return t
def there(c, *times): return [x if isinstance(x, Err) else x[5][0][0] for x in (keys_at(c, t) for t in times)]


def unknown(c, why, *times):
    """SQL does not know what was there, and says from when on it does. So do `as_of` and, in fewer words, ASOF for a single key."""
    for t in times:
        got = keys_at(c, t); fails(got, "ERR %s: what was there is known from 20" % why)
        eq(c.call("SQL", "SELECT count(*) FROM keys(as_of = '%s')" % (t if isinstance(t, str) else "%.4f" % t)), got)
        eq(c.call("ASOF", t if isinstance(t, str) else "%.4f" % t, "EXISTS", "a"), Err("ERR " + why))
    since = str(got).split(" known from ")[1].split(" ")[0]
    eq([isinstance(x, int) for x in there(c, since)], [True])
    return since


def again(s, *more):
    s.stop(); s.args = list(more); s.start(); return s.conn()


def linked(c, n):
    until(lambda: b"master_link_status:up" in c.call("INFO", "replication") and c.call("DBSIZE") == n, 20)


def snapshot(c):
    c.call("BGREWRITEAOF"); time.sleep(0.1); until(lambda: b"aof_rewrite_in_progress:0" in c.call("INFO", "persistence"), 10)


def test_sql_about_a_time_before_a_copy():
    """A copy of the data does not say what was before it. But whoever has all of the log knows that there was nothing."""
    with Server() as x:
        cx = x.conn(); t0 = some_time_later(); cx.call("SET", "a", 1); t1 = some_time_later()
        with Server("--replicaof", "127.0.0.1 %d" % x.port) as y:
            cy = y.conn(); linked(cy, 1); eq((there(cx, "-9d", t0, t1), there(cy, "-9d", t0, t1)), ([0, 0, 1],) * 2)
        snapshot(cx); cx.call("SET", "b", 1)
        with Server("--replicaof", "127.0.0.1 %d" % x.port) as y:
            cy = y.conn(); linked(cy, 2); t2 = some_time_later(); cx.call("SET", "c", 1); linked(cy, 3); t3 = some_time_later()
            eq(there(cx, "-9d", t0, t1, t2, t3), [0, 0, 1, 2, 3])
            since = unknown(cy, SHORT, "-9d", t0, t1); eq(there(cy, t2, t3, "-0s"), [2, 3, 3])
            cy = again(y); eq((unknown(cy, SHORT, "-9d", t1), there(cy, t2, t3)), (since, [2, 3]))
            # A replica of its own, and the one that takes over.
            cy.call("SET", "d", 1); eq((unknown(cy, SHORT, t1), there(cy, t3, "-0s")), (since, [3, 4]))


def test_sql_about_a_time_before_a_replica_of_redis():
    real = shutil.which("valkey-server") or shutil.which("redis-server")
    if not real: return print("left out: neither valkey-server nor redis-server found")
    port, d = free_port(), tempfile.mkdtemp()
    r = subprocess.Popen([real, "--port", str(port), "--dir", d, "--save", "", "--repl-diskless-sync-delay", "0"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        def up():
            try: return Conn(port).call("PING") == "PONG"
            except OSError: return False
        until(up, 10); cr = Conn(port); t0 = some_time_later(); cr.call("SET", "a", 1); t1 = some_time_later()
        with Server("--replicaof", "127.0.0.1 %d" % port) as s:
            c = s.conn(); linked(c, 1); t2 = some_time_later(); cr.call("SET", "b", 1); linked(c, 2); t3 = some_time_later()
            unknown(c, GAP, "-9d", t0, t1); eq(there(c, t2, t3), [1, 2])
            c = again(s); unknown(c, GAP, "-9d", t0, t1); eq(there(c, t2, t3), [1, 2])
        # What a server did by itself before that is its own past, and known.
        with Server() as s:
            c = s.conn(); t0 = some_time_later(); c.call("MSET", "own", 1, "two", 2, "three", 3); t1 = some_time_later(); c.call("REPLICAOF", "127.0.0.1", port); linked(c, 2); t2 = some_time_later()
            eq(there(c, "-9d", t0, t1, t2), [0, 0, 3, 2])
    finally:
        r.kill(); r.wait(); shutil.rmtree(d)


def test_sql_about_a_time_before_an_import():
    """Data that came from elsewhere. What is asked about the time since then has an answer."""
    f = tempfile.mkdtemp()
    with Server() as s:
        c = s.conn(); t0 = some_time_later(); c.call("MSET", "a", 1, "b", 2)
        s.stop(); run("export", "--dir", s.dir, f + "/dump.rdb"); s.start()
    with Server("--import", f + "/dump.rdb") as s:
        c = s.conn(); until(lambda: c.call("DBSIZE") == 2, 10); snapshot(c); t1 = some_time_later(); c.call("SET", "c", 1); t2 = some_time_later()
        since = unknown(c, SHORT, "-9d", t0); eq(there(c, t1, t2, "-0s"), [2, 3, 3])
        c = again(s); eq((unknown(c, SHORT, "-9d", t0), there(c, t1, t2)), (since, [2, 3]))
        # The tools go by the same.
        s.stop(); run("export", "--dir", s.dir, "--at", "%.3f" % t1, f + "/then.rdb"); run("rewind", "--dir", s.dir, "--to", "%.3f" % t1); s.start(); c = s.conn()
        eq((c.call("DBSIZE"), there(c, t1, t2)), (2, [2, 3]))
    shutil.rmtree(f)


def test_sql_about_a_time_without_a_log():
    with Server("--save", "") as s:
        c = s.conn(); t0 = some_time_later(); c.call("SET", "a", 1); t1 = some_time_later(); c.call("CONFIG", "SET", "appendonly", "no"); t2 = some_time_later(); c.call("SET", "b", 1); t3 = some_time_later()
        for t in (t0, t3): fails(keys_at(c, t), "ERR the past is only kept with appendonly yes")
        c.call("CONFIG", "SET", "appendonly", "yes"); until(lambda: not isinstance(there(c, "-0s")[0], Err), 10); t4 = some_time_later(); c.call("SET", "c", 1); t5 = some_time_later()
        for _ in range(2):
            eq(there(c, "-9d", t0, t1, t4, t5), [0, 0, 1, 2, 3]); unknown(c, GAP, t2, t3); c = again(s)
    # The same from the beginning.
    with Server("--appendonly", "no", "--save", "") as s:
        c = s.conn(); t0 = some_time_later(); c.call("SET", "a", 1); t1 = some_time_later(); c.call("CONFIG", "SET", "appendonly", "yes"); snapshot(c); t2 = some_time_later(); c.call("SET", "b", 1); t3 = some_time_later()
        for _ in range(2):
            unknown(c, SHORT, "-9d", t0, t1); eq(there(c, t2, t3), [1, 2]); c = again(s)


def test_sql_about_a_time_that_is_kept_no_more():
    with Server("--history-hours", "0") as s:
        c = s.conn(); t0 = some_time_later(); c.call("SET", "a", 1); t1 = some_time_later(); eq(there(c, "-9d", t0, t1), [0, 0, 1])
        snapshot(c); t2 = some_time_later(); c.call("SET", "b", 1); t3 = some_time_later()
        until(lambda: isinstance(there(c, t1)[0], Err), 10); unknown(c, SHORT, "-9d", t0, t1); eq(there(c, t2, t3), [1, 2])


def test_sql_about_a_time_before_going_back():
    """`rewind` leaves numbers out in the log, but nothing that has happened. So everything is known, before it and after."""
    with Server() as s:
        c = s.conn(); t0 = some_time_later(); c.call("SET", "a", 1); t1 = some_time_later(); c.call("SET", "b", 1); t2 = some_time_later(); s.stop(); t3 = some_time_later()
        for to in (t1, t3, t1):  # back, forward and back
            run("rewind", "--dir", s.dir, "--to", "%.3f" % to); t4 = some_time_later()
        s.start(); c = s.conn(); c.call("MSET", "c", 1, "d", 1); eq(there(c, "-9d", t0, t1, t2, t3, t4, "-0s"), [0, 0, 1, 2, 2, 1, 3])


def test_the_dashboard_says_what_it_does_not_know():
    """In a real browser. Needs node and Playwright; says so and passes when they are missing."""
    here = os.path.dirname(os.path.abspath(__file__))
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], cwd=here, capture_output=True).returncode: return print("left out: no node with Playwright")
    with Server() as s:
        c = s.conn(); c.call("CONFIG", "SET", "appendonly", "no"); c.call("SET", "a", 1); c.call("CONFIG", "SET", "appendonly", "yes"); snapshot(c); got = keys_at(c, "-1h"); fails(got, "ERR " + GAP)
        r = subprocess.run(["node", here + "/past.js", str(s.port), s.dir, str(got)[4:]], capture_output=True, text=True, timeout=90)
        assert r.returncode == 0, r.stderr[-1500:]


def test_what_a_user_may_not_read():
    """A command that sets several keys tells of a key only what it set there."""
    with Server() as r:
        c = r.conn()
        c.call("ACL", "SETUSER", "shop", "on", ">pw", "~shop:*", "%W~drop:*", "+@all"); c.call("ACL", "SETUSER", "drop", "on", ">pw", "~drop:*", "+history")
        lines = {"m": ("MSET", "shop:m", "1", "secret:m", "hidden", "drop:m", "hidden", "shop:x", "2"),
                 "n": ("MSETNX", "secret:n", "hidden", "shop:n", "1"),
                 "e": ("MSETEX", 3, "secret:e", "hidden", "shop:e", "1", "shop:f", "2", "EX", "1000"),
                 "j": ("JSON.MSET", "secret:j", "$", '"hidden"', "shop:j", "$", "1"),
                 "t": ("TS.MADD", "secret:t", "7", "4711", "shop:t", "7", "1")}
        c.call("TS.CREATE", "secret:t"); c.call("TS.CREATE", "shop:t")
        for x in lines.values(): assert not isinstance(c.call(*x), Err), x
        c.call("EVAL", "redis.call('MSET', KEYS[1], 'hidden', KEYS[2], 'open')", 2, "secret:l", "shop:l")
        at_once(c, "MULTI", "MSET shop:q 1 secret:q hidden", "EXEC"); c.call("COPY", "secret:m", "shop:c")
        whole = lambda k: c.call("HISTORY", k)[0][1]
        u = r.conn(); eq(u.call("AUTH", "shop", "pw"), "OK")
        seen = lambda k: u.call("HISTORY", k)[0][1]
        fails(u.call("HISTORY", "secret:m"), "NOPERM"); fails(u.call("HISTORY", "drop:m"), "NOPERM")
        eq(seen("shop:m"), [b"MSET", b"shop:m", b"1", b"shop:x", b"2"]); eq(seen("shop:x"), seen("shop:m"))
        eq(seen("shop:n")[-2:], [b"shop:n", b"1"]); eq(len(seen("shop:n")), 3)
        e = seen("shop:e"); eq(e[:6], [b"MSETEX", b"2", b"shop:e", b"1", b"shop:f", b"2"]); eq(e[6:], whole("shop:e")[8:])
        eq(seen("shop:j"), [b"JSON.MSET", b"shop:j", b"$", b"1"]); eq(seen("shop:t"), [b"TS.MADD", b"shop:t", b"7", b"1"])
        eq(seen("shop:l")[-2:], [b"shop:l", b"open"]); eq(seen("shop:q"), [b"MSET", b"shop:q", b"1"]); eq(seen("shop:c"), [b"COPY", b"secret:m", b"shop:c"])
        for k in "mxnefjtlqc": assert b"hidden" not in b" ".join(seen("shop:" + k)) and b"4711" not in seen("shop:" + k), seen("shop:" + k)
        # Whoever may read everything gets it as it was, and also a user who may read all of its keys.
        eq(whole("shop:m"), [str(x).encode() for x in lines["m"]]); eq(whole("secret:t"), [str(x).encode() for x in lines["t"]])
        c.call("ACL", "SETUSER", "shop", "%R~secret:*", "%R~drop:*"); eq(seen("shop:m"), whole("shop:m")); eq(seen("shop:e"), whole("shop:e"))


def test_a_preview():
    """Long values come shortened, and one can tell. What the past is asked for stays whole."""
    with Server() as s:
        c = s.conn(); n = 300_000; big = [os.urandom(n) for _ in range(20)]
        for v in big: c.call("SET", "k", v)
        c.call("SET", "k", "short"); h = c.call("HISTORY", "k", "COUNT", 50, "WITHIDS"); eq([len(x) for x in h], [2] * 21)
        # The same changes, the newest first, with the first bytes of each word and how long it was. The command stays whole.
        short = lambda w, m: [w[0], *(x[:m] for x in w[1:])]
        for m in (0, 1, 10, n - 1, n, 2**62): eq(c.call("HISTORY", "k", "COUNT", 50, "WITHIDS", "PREVIEW", m), [[i, short(w, m), [len(x) for x in w]] for i, w in h])
        eq(c.call("HISTORY", "k", "preview", 3, "COUNT", 2, "SINCE", h[1][0]), [[int(i.split(b"-")[0]), short(w, 3), [len(x) for x in w]] for i, w in h[:2]])
        eq(c.call("HISTORY", "none", "PREVIEW", 3), [])
        for bad, why in (("PREVIEW",), "syntax error"), (("PREVIEW", "x"), "value is not an integer"), (("PREVIEW", -1), "value is not an integer"), (("PREVIEW", 1, 2), "syntax error"), (("COUNT", "PREVIEW", 1), "value is not an integer"):
            fails(c.call("HISTORY", "k", *bad), "ERR " + why)
        first = c.call("HISTORY", "k", "COUNT", 50, "WITHIDS", "PREVIEW", 1)[-1][0]
        eq((c.call("ASOF", first, "GET", "k") == big[0], c.call("REVERT", "k", first), c.call("GET", "k") == big[0]), (True, "OK", True))
        # Names that are longer than that are still told apart.
        a, b = "shop:" + "a" * 50, "secret:" + "b" * 50; c.call("MSET", a, "1234567890", b, "hidden")
        c.call("ACL", "SETUSER", "shop", "on", ">pw", "~shop:*", "+@all"); u = s.conn(); eq(u.call("AUTH", "shop", "pw"), "OK")
        eq(u.call("HISTORY", a, "PREVIEW", 6)[0][1:], [[b"MSET", b"shop:a", b"123456"], [4, 55, 10]]); eq(c.call("HISTORY", a, "PREVIEW", 6)[0][2], [4, 55, 10, 57, 6])


if __name__ == "__main__":
    main(globals())
