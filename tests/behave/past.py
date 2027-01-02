#!/usr/bin/env python3
"""HISTORY, ASOF and REVERT, down to a single change: many of them happen in one millisecond."""
import base64, calendar, hashlib, json, os, random, shutil, signal, subprocess, tempfile, threading, time
from rig import BIN, WINDOWS, Conn, Err, Server, digest, eq, fails, free_port, main, until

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
        fails(cz.call("ASOF", m[0], "GET", "m"), "ERR history does not go back that far: what was there is known from 20")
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
                if "-" in i: eq(got, b"%d" % (n - j))
                else: fails(got, "ERR history does not go back that far")



GAP, SHORT = "the log has a gap before that time", "history does not go back that far"


def keys_at(c, t): return c.call("ASOF", t if isinstance(t, str) else "%.4f" % t, "SQL", "SELECT count(*) FROM keys()")
def some_time_later(): time.sleep(0.06); t = time.time(); time.sleep(0.06); return t
def just_after(c, *keys):
    """A moment when the last change of these keys was made, in milliseconds, as the server has it. An end that is near may have passed when a slow computer wakes up from some_time_later."""
    return max(c.call("HISTORY", k)[0][0] for k in keys) + 1


def there(c, *times): return [x if isinstance(x, Err) else x[5][0][0] for x in (keys_at(c, t) for t in times)]


def unknown(c, why, *times):
    """Nobody knows what was there, and SQL, `as_of` and ASOF for a single key say from when on they do. INFO names the same moment."""
    for t in times:
        got = keys_at(c, t); fails(got, "ERR %s: what was there is known from 20" % why)
        eq(c.call("SQL", "SELECT count(*) FROM keys(as_of = '%s')" % (t if isinstance(t, str) else "%.4f" % t)), got)
        eq(c.call("ASOF", t if isinstance(t, str) else "%.4f" % t, "EXISTS", "a"), got)
    since = str(got).split(" known from ")[1].split(" ")[0]
    eq([isinstance(x, int) for x in there(c, since)], [True])
    eq(ms_of(since), known_since(c))
    return since


def ms_of(text): return calendar.timegm(time.strptime(text[:19], "%Y-%m-%dT%H:%M:%S")) * 1000 + int(text[20:23])


def known_since(c):
    """What INFO says, in ms, or nothing."""
    got = [x for x in c.call("INFO", "persistence").decode().split("\r\n") if "since:" in x]; eq(len(got) <= 1, True)
    return int(got[0].removeprefix("history_since:")) if got else None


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


def test_since_when():
    """INFO says from when on everything is known. Before the first change there was nothing, so that is where it begins."""
    with Server("--save", "", "--history-hours", "24") as s:
        c = s.conn(); eq(known_since(c), None); t0 = some_time_later(); c.call("SET", "a", 1); first = c.call("HISTORY", "a")[0][0]
        until(lambda: known_since(c), 2); eq((known_since(c), there(c, t0)), (first, [0]))
        # Nothing of this is news: not a second change, nor a snapshot, nor a start, nor an end without a warning.
        c.call("SET", "b", 1); snapshot(c); eq(known_since(c), first); c.call("SET", "c", 1)
        for stop in s.stop, s.kill: stop(); s.start(); c = s.conn(); eq(known_since(c), first)
        eq([x for x in c.call("INFO").decode().split("\r\n") if "history" in x], ["history_since:%d" % first]); assert b"history" not in c.call("INFO", "replication")
        # Without a log there is no past, and the one that was there before the gap is not enough.
        t1 = some_time_later(); c.call("CONFIG", "SET", "appendonly", "no"); until(lambda: known_since(c) is None); c.call("SET", "d", 1)
        c.call("CONFIG", "SET", "appendonly", "yes"); until(lambda: known_since(c)); now = known_since(c); assert first < t1 * 1000 < now <= time.time() * 1000 + 1, (first, t1, now)
        eq(there(c, t1, "%d" % now), [3, 4]); c = again(s, "--save", ""); eq(known_since(c), now)
        # What is not kept any more is not known any more.
        c.call("CONFIG", "SET", "history-hours", "0"); t2 = some_time_later(); snapshot(c); until(lambda: known_since(c) != now); eq(known_since(c) > t2 * 1000, True); unknown(c, SHORT, t1, t2)
    with Server("--appendonly", "no", "--save", "") as s:
        c = s.conn(); c.call("SET", "a", 1); eq(known_since(c), None); eq([x for x in os.listdir(s.dir) if x != "stderr.txt"], [])


def test_since_when_on_a_replica():
    """The past of a replica begins with the copy that it got, or with the first change of all when it was sent all of them."""
    with Server() as x:
        cx = x.conn(); cx.call("SET", "a", 1); until(lambda: known_since(cx), 2); first = known_since(cx)
        with Server("--replicaof", "127.0.0.1 %d" % x.port) as y: cy = y.conn(); linked(cy, 1); until(lambda: known_since(cy) == first)
        snapshot(cx); t = some_time_later(); cx.call("SET", "b", 1)
        with Server() as y:
            cy = y.conn(); cy.call("SET", "own", 1); own = known_since(cy); cy.call("REPLICAOF", "127.0.0.1", x.port); linked(cy, 2)
            until(lambda: known_since(cy) != own); since = known_since(cy); eq((first < since < t * 1000, known_since(cx)), (True, first))
            # Nothing happened to `a` since then, and now one can tell that this is no proof of anything.
            eq(cy.call("HISTORY", "a"), []); eq(there(cy, "%d" % since, t, "-0s"), [1, 1, 2]); unknown(cy, SHORT, "%d" % (since - 2))
            cy = again(y); eq(known_since(cy), since); cy.call("REPLICAOF", "NO", "ONE"); snapshot(cy); eq(known_since(cy), since)


def folder(d):
    """All that is in a folder, to the last byte."""
    return {os.path.relpath(os.path.join(a, f), d): hashlib.sha256(open(os.path.join(a, f), "rb").read()).hexdigest() for a, _, fs in os.walk(d) for f in fs}


def refused(s, why, *times):
    """Neither `rewind` nor `export` makes up what nobody knows, and both leave everything as it is. What they name as known is."""
    out, was, lock = os.path.join(s.dir, "..", "no.rdb"), folder(s.dir), os.path.join(s.dir, "lock")
    for t in times:
        for tool in (("rewind", "--to", t, "--dir", s.dir), ("export", "--at", t, "--dir", s.dir, out)):
            for there in True, False:  # a folder that no server has had yet has no lock
                if not there: os.remove(lock)
                said = run(*tool, code=1).decode(); assert said.startswith("bloodkv: %s: what was there is known from 20" % why), said
                eq((folder(s.dir), os.path.exists(out)), ({k: v for k, v in was.items() if there or k != "lock"}, False))
                open(lock, "a").close()
    since = said.split(" known from ")[1].split(" ")[0]
    assert b"wrote " in run("export", "--at", since, "--dir", s.dir, out); os.remove(out)
    return since


def test_nobody_goes_back_to_what_nobody_knows():
    ms = lambda t: "%d" % (t * 1000)
    with Server() as x:
        cx = x.conn(); t0 = some_time_later(); cx.call("SET", "a", 1); snapshot(cx); t1 = some_time_later(); cx.call("SET", "b", 1)
        with Server("--replicaof", "127.0.0.1 %d" % x.port) as y:
            cy = y.conn(); linked(cy, 2); t2 = some_time_later(); cx.call("SET", "c", 1); linked(cy, 3); since = known_since(cy); y.stop()
            eq(ms_of(refused(y, SHORT, "-9d", ms(t0))), since); assert b"1 keys" in run("rewind", "--dir", y.dir, "--to", ms(t1)); y.start(); eq(known_since(y.conn()), since)
        # Here the files go back to where nothing was. That is an answer.
        x.stop(); out = x.dir + "/then.rdb"
        assert b"wrote 0 keys" in run("export", "--at", "-9d", "--dir", x.dir, out); assert b"wrote 1 keys" in run("export", "--at", ms(t1), "--dir", x.dir, out)
        assert b"0 keys" in run("rewind", "--to", ms(t0), "--dir", x.dir); x.start(); cx = x.conn(); eq((cx.call("DBSIZE"), there(cx, "-9d", t0, t1, t2)), (0, [0, 0, 1, 2]))
        # After all that there is comes what there is now. An hour ahead counts as that, too.
        cx.call("SET", "z", 1); x.stop()
        for to in "-0s", ms(time.time() + 3600): assert b"1 keys" in run("rewind", "--to", to, "--dir", x.dir) and b"wrote 1 keys" in run("export", "--at", to, "--dir", x.dir, out)
        x.start()
    with Server("--save", "") as s:
        c = s.conn(); c.call("SET", "a", 1); t1 = some_time_later(); c.call("CONFIG", "SET", "appendonly", "no"); t2 = some_time_later(); c.call("SET", "b", 1); t3 = some_time_later()
        c.call("CONFIG", "SET", "appendonly", "yes"); until(lambda: known_since(c)); since = known_since(c); t4 = some_time_later(); c.call("SET", "c", 1); s.stop()
        eq(ms_of(refused(s, GAP, ms(t2), ms(t3))), since)
        for t, n in (t1, 1), (t4, 2), (t1, 1): assert b"%d keys" % n in run("rewind", "--to", ms(t), "--dir", s.dir)
        s.start(); c = s.conn(); eq(c.call("DBSIZE"), 1); unknown(c, GAP, t2, t3); eq((there(c, t1, t4), known_since(c)), ([1, 2], since))
    with Server("--history-hours", "0") as s:
        c = s.conn(); c.call("SET", "a", 1); t1 = some_time_later(); snapshot(c); until(lambda: isinstance(there(c, t1)[0], Err), 10); s.stop(); refused(s, SHORT, "-9d", ms(t1)); s.start()


# What a key was after each step, and ? where nobody can know it: between turning the log off and the next snapshot.
LIVES = {"1 off 2 on 3": "1??23", "1 off 2 bgsave restart 3": "1??223", "1 off 2 on off 3 on 4": "1??2??34", "1 2 to-0 3 to-1": "12132"}


def live(s, steps):
    """Lives through it, and answers the time after each step in ms."""
    c, then = s.conn(), []
    for w in steps.split():
        if w in ("on", "off"): c.call("CONFIG", "SET", "appendonly", "yes" if w == "on" else "no"); until(lambda: isinstance(c.call("HISTORY", "a"), Err) == (w == "off"))
        elif w == "bgsave": c.call("BGSAVE"); until(lambda: b"rdb_bgsave_in_progress:0" in c.call("INFO", "persistence"), 10)
        elif w == "restart": s.stop(); s.start(); c = s.conn()
        elif w.startswith("to-"): s.stop(); run("rewind", "--dir", s.dir, "--to", then[int(w[3:])]); s.start(); c = s.conn()
        else: c.call("SET", "a", w)
        then.append(int(some_time_later() * 1000))
    return then


def ask_everybody(d, then, want, marked):
    """`rewind`, `export`, SQL, ASOF and REVERT about each of these times. All refuse the same ones, and name the next that is known."""
    copy = tempfile.mkdtemp(); out = copy + ".rdb"
    def fresh(): shutil.rmtree(copy); shutil.copytree(d, copy); return copy
    def value(**how):
        with Server("--history-hours", "1000000", **how) as x: return x.conn().call("GET", "a").decode()
    with Server("--history-hours", "1000000", dir=d) as s:
        c = s.conn()
        for i, t in enumerate(then):
            one, all = c.call("ASOF", t, "GET", "a"), c.call("ASOF", t, "SQL", "SELECT value FROM strings('a')")
            if want[i] != "?":
                eq(all[5], [[want[i].encode()]])
                # Who went back with 0.1 left no mark, so a single key is not told from a gap. That was so then, too.
                if marked or not isinstance(one, Err): eq(one, want[i].encode())
                else: fails(one, "ERR " + GAP)
                continue
            until_then = next(x for j, x in enumerate(then) if j > i and want[j] != "?")
            fails(one, "ERR %s: what was there is known from 20" % GAP); eq((all, c.call("REVERT", "a", t)), (one, one))
            named = ms_of(one.split(" known from ")[1]); eq(t < named <= until_then, True)
            eq(c.call("ASOF", named, "GET", "a"), want[then.index(until_then)].encode())
    for i, t in enumerate(then):
        for tool in ("rewind", "--dir", fresh(), "--to", t), ("export", "--at", t, "--dir", d, out):
            there = folder(tool[2] if tool[0] == "rewind" else d)
            if want[i] == "?":
                said = run(*tool, code=1).decode(); assert said.startswith("bloodkv: %s: what was there is known from 20" % GAP), said
                eq((folder(tool[2] if tool[0] == "rewind" else d), os.path.exists(out)), (there, False))
            else:
                run(*tool)
                if tool[0] == "rewind": eq(value(dir=copy), want[i])
                else:
                    with Server("--import", out) as x: eq(x.conn().call("GET", "a").decode(), want[i])
                    os.remove(out)
    shutil.rmtree(copy)


def test_old_history_that_cannot_be_deleted():
    """It would fill the disk. So the log says it once, and once when it works again, and everything else goes on."""
    if WINDOWS: return  # nobody there takes the place of a file that is in use
    with Server("--history-hours", "0") as s:
        c = s.conn(); kept = lambda: sorted(x for x in os.listdir(s.dir) if x[:4] in ("log-", "snap"))
        def snapshot(n):
            c.call("SET", "k", n); eq(c.call("SAVE"), "OK")
        said = lambda: [x.split(" ", 1)[1] if x[:2] == "20" else x for x in open(s.dir + "/stderr.txt", errors="replace").read().splitlines() if "old history" in x]
        snapshot(1); until(lambda: len(kept()) == 2); eq(said(), [])
        for n in (1, 2):
            # A folder with something in it has taken the place of the log file that the next snapshot makes old.
            old = s.dir + "/" + [x for x in kept() if x.startswith("log-")][-1]; os.rename(old, s.dir + "/aside"); os.mkdir(old); open(old + "/x", "w").close()
            snapshot(2); until(lambda: len(said()) == 2 * n - 1); snapshot(3); snapshot(4); eq(len(said()), 2 * n - 1)
            assert said()[-1].startswith("cannot delete old history: %s: " % old) and said()[-1].endswith(". It takes up room on the disk until that works; trying again after every snapshot"), said()
            assert os.path.isdir(old) and len(kept()) > 2; eq(c.call("GET", "k"), b"4"); eq(c.call("PING"), "PONG")
            os.remove(old + "/x"); os.rmdir(old); os.rename(s.dir + "/aside", old); snapshot(5); until(lambda: len(said()) == 2 * n); eq(said()[-1], "deleting old history works again"); eq(len(kept()), 2); snapshot(6); eq(len(said()), 2 * n)
        # A file that somebody else has deleted is no trouble.
        os.remove(s.dir + "/" + [x for x in kept() if x.startswith("log-")][-1]); snapshot(7); snapshot(8); eq(len(said()), 4); until(lambda: len(kept()) == 2)


def test_everybody_refuses_the_same_times():
    for steps, want in LIVES.items():
        with Server("--save", "") as s: then = live(s, steps); s.stop(); ask_everybody(s.dir, then, want, True); s.start()


def test_files_of_0_1_1():
    """Written by BloodKV 0.1.1, which lived through the same. It left no marks, but an empty frame where the log was turned off. Some are encrypted."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "older.json")) as f: older = json.load(f)
    eq({x["steps"] for x in older}, set(LIVES))
    for x in older:
        d = tempfile.mkdtemp()
        for name, text in x["files"].items():
            with open(os.path.join(d, name), "wb") as f: f.write(base64.b64decode(text))
        if x["key"]: os.environ["BLOODKV_ENCRYPTION_KEY"] = x["key"]
        try: ask_everybody(d, [t for t, _ in x["then"]], LIVES[x["steps"]], False)
        finally: os.environ.pop("BLOODKV_ENCRYPTION_KEY", None); shutil.rmtree(d)


def test_a_server_without_a_log_makes_snapshots():
    """Only the snapshots are known then, not what was between them. Once a question about that time got what was there before as an answer."""
    with Server("--save", "") as s:
        c = s.conn(); c.call("SET", "n", 1); t1 = some_time_later(); c.call("CONFIG", "SET", "appendonly", "no"); c.call("SET", "n", 2); t2 = some_time_later(); c.call("SET", "n", 3)
        c.call("BGSAVE"); until(lambda: b"rdb_bgsave_in_progress:0" in c.call("INFO", "persistence"), 10); t3 = some_time_later()
        c = again(s, "--save", ""); c.call("SET", "n", 4); unknown(c, GAP, t2); eq([c.call("ASOF", "%.4f" % t, "GET", "n") for t in (t1, t3)], [b"1", b"3"])
        eq(t2 * 1000 < known_since(c) < t3 * 1000, True); s.stop(); refused(s, GAP, "%d" % (t2 * 1000)); s.start()


def test_going_back_leaves_no_gap():
    """However often and from wherever one goes back, also right after a start or a crash: all moments before and since have the same answer as they had."""
    r = random.Random(11)
    for life in range(4):
        with Server(*DEBUG, "--appendfsync", "always") as s:
            c = s.conn(); marks = [(some_time_later(), None)]; n = 0
            def ask(c): eq([c.call("ASOF", "%.4f" % t, "GET", "n") for t, _ in marks], [v for _, v in marks]); eq([(x[5] or [[None]])[0][0] for x in (c.call("ASOF", "%.4f" % t, "SQL", "SELECT value FROM strings('n')") for t, _ in marks)], [v for _, v in marks])
            for step in r.sample(["set", "set", "snapshot", "start", "back", "back", "back", "back"], 8) + ["back", "set"]:
                if step == "set": n += 1; c.call("SET", "n", n)
                elif step == "snapshot": snapshot(c)
                else:
                    r.choice([s.stop, s.kill])(); marks.append((some_time_later(), marks[-1][1]))
                    if step == "back": t, _ = r.choice(marks); run("rewind", "--dir", s.dir, "--to", "%.4f" % t)
                    s.start(); c = s.conn()
                marks.append((some_time_later(), c.call("GET", "n")))
            ask(c); eq(known_since(c) is None or known_since(c) <= marks[-1][0] * 1000, True); first = known_since(c)
            s.kill(); s.start(); c = s.conn(); ask(c); eq(known_since(c), first); eq(c.call("HISTORY", "n")[-1][1], [b"SET", b"n", b"1"]); eq(c.call("HISTORY", "n")[-1][0] >= first, True)


def test_going_back_is_cut_short():
    """`rewind` is killed at every call that changes something on the disk. Then all is as it was or as it should be, nothing is missing, and it can be done again."""
    trace = ["strace", "-f", "-qq", "-o", os.devnull]
    if not shutil.which("strace") or subprocess.run([*trace, "true"], capture_output=True).returncode: return print("left out: no strace, or it may not be used")
    with Server("--appendfsync", "always") as s:
        c = s.conn(); c.call("SET", "n", 1); t1 = some_time_later(); c.call("MSET", "n", 2, "big", "x" * 3_000_000); t2 = some_time_later(); s.stop(); some = tempfile.mkdtemp(); seen = []
        for call in "write,pwrite64", "fsync,fdatasync", "rename,renameat,renameat2", "openat":
            for i in range(1, 60):
                d = os.path.join(some, "%s-%d" % (call.split(",")[0], i)); shutil.copytree(s.dir, d)
                p = subprocess.run([*trace, "-e", "trace=" + call, "-e", "inject=%s:signal=SIGKILL:when=%d" % (call, i), BIN, "rewind", "--dir", d, "--to", "%d" % (t1 * 1000)], stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
                if p.returncode == 0: shutil.rmtree(d); break
                with Server(data=d) as x:
                    c = x.conn(); got = c.call("GET", "n"); seen.append(got); eq(got in (b"1", b"2"), True); eq([c.call("ASOF", "%d" % (t * 1000), "GET", "n") for t in (t1, t2)], [b"1", b"2"]); eq(known_since(c) < t1 * 1000, True); x.stop()
                    assert b"1 keys" in run("rewind", "--dir", d, "--to", "%d" % (t1 * 1000)); x.start(); eq(x.conn().call("GET", "n"), b"1"); eq([x.conn().call("ASOF", "%d" % (t * 1000), "GET", "n") for t in (t1, t2)], [b"1", b"2"])
                shutil.rmtree(d)
        eq(({b"1", b"2"} <= set(seen), len(seen) > 8), (True, True)); shutil.rmtree(some); s.start()


def test_the_dashboard_says_what_it_does_not_know():
    """In a real browser. Needs node and Playwright; says so and passes when they are missing."""
    here = os.path.dirname(os.path.abspath(__file__))
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], cwd=here, capture_output=True).returncode: return print("left out: no node with Playwright")
    with Server() as s:
        c = s.conn(); c.call("CONFIG", "SET", "appendonly", "no"); c.call("SET", "a", 1); c.call("CONFIG", "SET", "appendonly", "yes"); snapshot(c); got = keys_at(c, "-1h"); fails(got, "ERR " + GAP)
        r = subprocess.run(["node", here + "/past.js", str(s.port), s.dir, str(got)[4:], str(known_since(c))], capture_output=True, text=True, timeout=90)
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


LATE = "OK, without an expiry: the old one has passed"
# A key of each kind, and one that is none.
KINDS = [("SET", "str", "v"), ("RPUSH", "list", "a", "b"), ("SADD", "set", "a", "b"), ("ZADD", "zset", 1, "a"), ("HSET", "hash", "f", "v"), ("XADD", "stream", "1-1", "f", "v"), ("JSON.SET", "json", "$", '{"a":[1]}'),
         ("QPUSH", "jobs", "work", "ID", "j"), ("BF.ADD", "bloom", "a"), ("CMS.INITBYDIM", "grid", 9, 2), ("TS.ADD", "series", 5, 1), ("VADD", "vectors", "VALUES", 2, 1, 1, "a"), ("FT.SUGADD", "hints", "tea", 1)]


def test_back_to_a_key_whose_time_is_over():
    """With its old end it would be gone again at once. So it comes back without one, and the answer says so."""
    with Server(*DEBUG) as s, Server(*DEBUG, "--replicaof", "127.0.0.1 %d" % s.port) as y:
        c, r = s.conn(), y.conn(); names = [k[1] for k in KINDS]; is_there = lambda x, k: (x.call("EXISTS", k), x.call("PTTL", k))
        until(lambda: b"master_link_status:up" in r.call("INFO", "replication"), 20)
        for k in KINDS: got = c.call(*k); assert not isinstance(got, Err), (k, got)
        was = [digest(c, k) for k in names]
        for k in names: eq(c.call("PEXPIRE", k, 400), 1)
        named = [ids(c, k)[0] for k in names]; then = just_after(c, *names)
        until(lambda: c.call("EXISTS", *names) == 0); c.call("SET", "list", "another"); c.call("SET", "str", "next", "PX", 600_000)
        for k, d, i in zip(names, was, named):
            eq((k, c.call("REVERT", k, then), *is_there(c, k), digest(c, k)), (k, LATE, 1, -1, d))
            # The change is one like any other: it has a place in the history, and can be taken back.
            (new, did), *_ = told(c.call("HISTORY", k, "WITHIDS")); assert did.startswith("RESTORE %s 0 " % k) and did.endswith(" REPLACE ABSTTL"), did
            eq((c.call("ASOF", new, "EXISTS", k), c.call("ASOF", new, "PTTL", k), c.call("DEL", k), c.call("REVERT", k, new), *is_there(c, k)), (1, -1, 1, "OK", 1, -1))
            eq((c.call("REVERT", k, i), *is_there(c, k), digest(c, k)), (LATE, 1, -1, d))
        # It is the same on a replica, and after a start from the log, from a snapshot and after going back.
        d = digest(c); until(lambda: digest(r) == d); eq([is_there(r, k) for k in names], [(1, -1)] * len(names)); fails(r.call("REVERT", "str", then), "READONLY")
        c.call("WAITAOF", 1, 0, 0); s.p.kill(); s.p.wait(); s.start(); c = s.conn(); eq((digest(c), [is_there(c, k) for k in names]), (d, [(1, -1)] * len(names)))
        snapshot(c); c = again(s, *DEBUG); eq(digest(c), d)
        t = some_time_later(); c.call("FLUSHALL"); s.stop(); run("rewind", "--to", int(t * 1000), "--dir", s.dir); s.start(); c = s.conn(); eq((digest(c), [is_there(c, k) for k in names]), (d, [(1, -1)] * len(names)))


def test_back_to_a_key_that_still_has_time():
    """There it is with its old end, whatever it has now, and nothing is said. So is a key that never had one."""
    with Server() as s:
        c = s.conn(); c.call("SET", "far", 1, "PX", 600_000); c.call("SET", "ever", 1); end = c.call("PEXPIRETIME", "far"); then = int(some_time_later() * 1000)
        for after in (("DEL",), ("PERSIST",), ("PEXPIRE", 900_000), ("PEXPIRE", 1)):
            for k in ("far", "ever"): c.call(after[0], k, *after[1:])
            time.sleep(0.01); eq([c.call("REVERT", k, then) for k in ("far", "ever")], ["OK", "OK"]); eq([c.call("PEXPIRETIME", k) for k in ("far", "ever")], [end, -1])
        # An end that somebody took away before that moment has nothing to do with it, nor one that passed before.
        c.call("SET", "k", 1, "PX", 40); c.call("PERSIST", "k"); c.call("SET", "gone", 1, "PX", 1); then = int(some_time_later() * 1000)
        for k in ("k", "gone"): c.call("SET", k, 2)
        eq([c.call("REVERT", k, then) for k in ("k", "gone", "none")], ["OK"] * 3); eq([c.call("TTL", k) for k in ("k", "gone", "none")], [-1, -2, -2])
        # Nobody can ask for it where the answer would have to wait.
        eq(at_once(c, "MULTI", "REVERT k %d" % then, "EXEC")[1:], [Err("ERR Command not allowed inside a transaction"), Err("EXECABORT Transaction discarded because of previous errors.")])
        for how in ("call", "pcall"): fails(c.call("EVAL", "return redis.%s('REVERT', KEYS[1], ARGV[1])" % how, 1, "k", then), "ERR This command is not allowed from script")


# For each hash how many of its fields have an end that will have passed, how many one that is still to come, how many none, its own end, and what REVERT says.
HASHES = {"one": (1, 1, 1, None, "OK, 1 field without an expiry: the old one has passed"), "some": (2, 1, 1, None, "OK, 2 fields without an expiry: the old ones have passed"), "all": (2, 0, 0, None, "OK, 2 fields without an expiry: the old ones have passed"),
          "many": (700, 300, 9, None, "OK, 700 fields without an expiry: the old ones have passed"), "far": (2, 1, 0, 600_000, "OK, 2 fields without an expiry: the old ones have passed"), "both": (2, 1, 1, 300, "OK, the key and 2 fields without an expiry: the old ones have passed"),
          "nothing": (1, 0, 0, 300, "OK, the key and 1 field without an expiry: the old ones have passed"), "key": (0, 2, 1, 300, LATE), "ahead": (0, 2, 1, 600_000, "OK"), "never": (0, 0, 2, None, "OK")}


def fields(c, k):
    """All of a hash, with the end of each field, and its own."""
    h = c.call("HGETALL", k); v = dict(zip(h[::2], h[1::2])); return v, dict(zip(v, c.call("HPEXPIRETIME", k, "FIELDS", len(v), *v))) if v else {}, c.call("PEXPIRETIME", k)


def back_to_fields():
    with Server(*DEBUG) as s, Server(*DEBUG, "--replicaof", "127.0.0.1 %d" % s.port) as y:
        c, r = s.conn(), y.conn(); until(lambda: b"master_link_status:up" in r.call("INFO", "replication"), 20); want = {}
        for k, (late, far, ever, end, _) in HASHES.items():
            names = {n: ["%s%d" % (n, i) for i in range(x)] for n, x in (("late", late), ("far", far), ("ever", ever))}; c.call("HSET", k, *(w for v in names.values() for n in v for w in (n, "the value of " + n)))
            for n, ms in ("late", 300), ("far", 600_000):
                if names[n]: eq(set(c.call("HPEXPIRE", k, ms, "FIELDS", len(names[n]), *names[n])), {1})
            if end: c.call("PEXPIRE", k, end)
            v, ends, own = fields(c, k); eq(len(v), late + far + ever); want[k] = v, {f: -1 if f.startswith(b"late") else x for f, x in ends.items()}, -1 if end == 300 else own
        then = just_after(c, *HASHES); named = {k: ids(c, k)[0] for k in HASHES}; looks = lambda c: {k: c.call("OBJECT", "ENCODING", k) for k in HASHES}; look = looks(c); time.sleep(0.35)
        was = lambda c: {k: (len(c.call("ASOF", then, "HGETALL", k)), c.call("ASOF", then, "PEXPIRETIME", k)) for k in HASHES}; before = was(c); c.call("HSET", "some", "late0", "new", "more", 1); c.call("DEL", "far", "ahead"); c.call("SET", "one", "no hash")
        for at in lambda k: then, named.get:
            for k, x in HASHES.items(): eq((k, c.call("REVERT", k, at(k)), fields(c, k)), (k, x[-1], want[k]))
        eq((was(c), before["nothing"][0], looks(c)), (before, 2, look))
        # Going back to right after that is going back to just this, and nothing more needs to be said.
        new = ids(c, "both")[0]; c.call("DEL", "both"); eq((c.call("REVERT", "both", new), fields(c, "both")), ("OK", want["both"]))
        # So it is on a replica, and after a start from the log, from a snapshot and after going back.
        every = lambda c: {k: fields(c, k) for k in HASHES}; d = digest(c); until(lambda: digest(r) == d); eq(every(r), want)
        c.call("WAITAOF", 1, 0, 0); s.p.kill(); s.p.wait(); s.start(); c = s.conn(); eq((digest(c), every(c)), (d, want))
        snapshot(c); c = again(s, *DEBUG); eq((digest(c), every(c)), (d, want))
        t = some_time_later(); c.call("FLUSHALL"); s.stop(); run("rewind", "--to", int(t * 1000), "--dir", s.dir); s.start(); c = s.conn(); eq((digest(c), every(c)), (d, want))
        # They can go again when somebody says so, and one that may do nothing else can bring them back.
        c.call("ACL", "SETUSER", "u", "on", ">p", "~all", "+revert"); u = s.conn(); u.call("AUTH", "u", "p"); c.call("DEL", "all"); eq(u.call("REVERT", "all", then), HASHES["all"][-1]); eq(fields(c, "all"), want["all"]); fails(u.call("REVERT", "some", then), "NOPERM")
        c.call("HPEXPIRE", "all", 1, "FIELDS", 2, "late0", "late1"); until(lambda: c.call("EXISTS", "all") == 0)


def test_back_to_fields_whose_time_is_over():
    """Those with an end of their own come back without it, too, and the answer says how many. The others keep theirs."""
    back_to_fields()
    os.environ["BLOODKV_ENCRYPTION_KEY"] = "ab" * 32
    try: back_to_fields()
    finally: del os.environ["BLOODKV_ENCRYPTION_KEY"]


def test_back_to_a_lock_whose_time_is_over():
    """Without an end nobody else would ever get it. So it stays away, whoever holds it now keeps it, and the log has nothing of it."""
    over = "OK, but the lock is not back: its time has passed"
    with Server(*DEBUG) as s, Server(*DEBUG, "--replicaof", "127.0.0.1 %d" % s.port) as y:
        c, r = s.conn(), y.conn(); until(lambda: b"master_link_status:up" in r.call("INFO", "replication"), 20); info = lambda k="l": dict(zip(*[iter(c.call("LOCKINFO", k) or [])] * 2))
        c.call("LOCK", "far", "ann", 600_000); c.call("LOCK", "ever", "ann", 100); c.call("PERSIST", "ever"); end = c.call("PEXPIRETIME", "far"); c.call("LOCK", "l", "ann", 100); then = just_after(c, "l"); named = ids(c, "l")[0]; until(lambda: c.call("EXISTS", "l") == 0)
        def nothing_happens(what):
            was = digest(c), c.call("HISTORY", "l"), what()
            for at in then, named: eq((c.call("REVERT", "l", at), (digest(c), c.call("HISTORY", "l"), what())), (over, was))
        nothing_happens(lambda: c.call("EXISTS", "l"))
        # Somebody else has it, then the same one again, then nobody, and the name is used for something else.
        token = c.call("LOCK", "l", "ben", 600_000); nothing_happens(lambda: (info()[b"owner"], info()[b"token"], c.call("PEXPIRETIME", "l"))); eq((info()[b"owner"], info()[b"token"]), (b"ben", token))
        eq(c.call("UNLOCK", "l", "ben"), 1); nothing_happens(lambda: c.call("EXISTS", "l")); token = c.call("LOCK", "l", "ann", 600_000); nothing_happens(lambda: info()[b"token"]); eq(info()[b"token"], token)
        c.call("SET", "l", "words"); nothing_happens(lambda: c.call("GET", "l")); eq(c.call("GET", "l"), b"words")
        # One that still has time, or that somebody had made to last, comes back as it was.
        c.call("DEL", "ever"); c.call("UNLOCK", "far", "ann"); eq([c.call("REVERT", k, then) for k in ("far", "ever")], ["OK", "OK"]); eq([(info(k)[b"owner"], c.call("PEXPIRETIME", k), c.call("LOCK", k, "ben", 99)) for k in ("far", "ever")], [(b"ann", end, None), (b"ann", -1, None)])
        d = digest(c); until(lambda: digest(r) == d); c.call("WAITAOF", 1, 0, 0); s.p.kill(); s.p.wait(); s.start(); eq(digest(s.conn()), d)


HELD = "ERR somebody holds this lock now, and REVERT does not take it from them: wait until they release it or its time is over"


def test_a_lock_stays_with_whoever_holds_it():
    """Going back to when it was somebody else's, or nobody's, or no lock at all changes nothing. Otherwise two would work on the same thing."""
    with Server(*DEBUG) as s, Server(*DEBUG, "--replicaof", "127.0.0.1 %d" % s.port) as y:
        c, r, w = s.conn(), y.conn(), s.conn(); until(lambda: b"master_link_status:up" in r.call("INFO", "replication"), 20); at = {}
        def moment(name): at[name] = int(some_time_later() * 1000)
        def held(k="l"): return dict(zip(*[iter(c.call("LOCKINFO", k) or [])] * 2))
        def stays(*names):
            as_it_is = lambda: (held().get(b"owner"), held().get(b"token"), c.call("PEXPIRETIME", "l"), c.call("HISTORY", "l"), digest(c)); was = as_it_is()
            for n in names: eq((n, c.call("REVERT", "l", at[n]), as_it_is()), (n, Err(HELD), was))
        moment("nothing"); c.call("SET", "l", "words"); moment("words"); c.call("DEL", "l")
        first = c.call("LOCK", "l", "ann", 600_000); moment("ann"); mine = ids(c, "l")[0]; at["by id"] = mine; c.call("UNLOCK", "l", "ann")
        c.call("LOCK", "l", "ann", 70); at["short"] = just_after(c, "l"); until(lambda: c.call("EXISTS", "l") == 0)
        # Somebody else has it, for some time or for good.
        ben = c.call("LOCK", "l", "ben", 600_000); stays("nothing", "words", "ann", "by id"); eq(held()[b"owner"], b"ben"); eq(c.call("REVERT", "l", at["short"]), "OK, but the lock is not back: its time has passed"); eq(held()[b"token"], ben)
        # Whoever waits for it goes on waiting, and is the next one.
        w.s.sendall(w.pack(("LOCK", "l", "cat", 600_000, "WAIT", 20_000))); until(lambda: b"blocked_clients:1" in c.call("INFO", "clients")); stays("nothing", "ann"); eq(c.call("UNLOCK", "l", "ben"), 1); cat = w.read(); eq((held()[b"owner"], held()[b"token"]), (b"cat", cat))
        c.call("PERSIST", "l"); stays("nothing", "words", "ann", "by id"); moment("cat"); c.call("UNLOCK", "l", "cat")
        # The same name is not enough: that is another time that it was given, and the program that has it knows it by its token.
        again = c.call("LOCK", "l", "ann", 600_000); stays("nothing", "words", "ann", "by id", "cat"); eq((held()[b"token"], first < ben < cat < again), (again, True))
        # Whoever has had it all the time still has it. Only the end is as it was.
        moment("ann again"); end = c.call("PEXPIRETIME", "l"); c.call("RENEW", "l", "ann", 900_000); eq((c.call("REVERT", "l", at["ann again"]), held()[b"token"], c.call("PEXPIRETIME", "l")), ("OK", again, end))
        # Nobody has it: then it comes back, or goes, as everything else does.
        c.call("UNLOCK", "l", "ann"); eq((c.call("REVERT", "l", at["ann"]), held()[b"owner"], held()[b"token"]), ("OK", b"ann", first)); stays("nothing", "ann again", "cat"); c.call("UNLOCK", "l", "ann")
        eq((c.call("REVERT", "l", at["nothing"]), c.call("EXISTS", "l")), ("OK", 0)); eq((c.call("REVERT", "l", at["words"]), c.call("GET", "l")), ("OK", b"words")); eq((c.call("REVERT", "l", at["ann"]), held()[b"token"]), ("OK", first)); c.call("UNLOCK", "l", "ann")
        c.call("LOCK", "l", "ben", 30); time.sleep(0.05); eq((c.call("REVERT", "l", at["ann"]), held()[b"owner"]), ("OK", b"ann"))
        d = digest(c); until(lambda: digest(r) == d); c.call("WAITAOF", 1, 0, 0); s.p.kill(); s.p.wait(); s.start(); eq(digest(s.conn()), d)


def test_tokens_grow_after_going_back():
    """Whatever a lock was guarding refuses smaller ones than it has seen. So the next one that is given is larger than all before, also after a start from the log or from a snapshot, and on a replica that takes over."""
    with Server(*DEBUG) as s, Server(*DEBUG, "--replicaof", "127.0.0.1 %d" % s.port) as y:
        c, r = s.conn(), y.conn(); until(lambda: b"master_link_status:up" in r.call("INFO", "replication"), 20); given = []
        def grant(c, who):
            t = c.call("LOCK", "l", who, 600_000); assert isinstance(t, int) and t > max(given, default=0), (t, given); given.append(t); return t
        def back(c, t):  # to the lock that somebody had at that time, which is let go of again
            eq(c.call("REVERT", "l", t), "OK"); eq(c.call("LOCKINFO", "l")[1], b"ann"); eq(c.call("LOCK", "l", "ben", 9), None); eq(c.call("UNLOCK", "l", "ann"), 1)
        grant(c, "ann"); then = int(some_time_later() * 1000); c.call("UNLOCK", "l", "ann")
        for i in range(50): grant(c, "ben%d" % i); c.call("UNLOCK", "l", "ben%d" % i)
        for _ in range(3): back(c, then); grant(c, "ben"); c.call("UNLOCK", "l", "ben")
        back(c, then); c.call("WAITAOF", 1, 0, 0); s.p.kill(); s.p.wait(); s.start(); c = s.conn(); grant(c, "ben"); c.call("UNLOCK", "l", "ben")
        back(c, then); snapshot(c); c = again(s, *DEBUG); grant(c, "ben"); c.call("UNLOCK", "l", "ben"); back(c, then)
        c.call("SET", "last", 1); until(lambda: r.call("EXISTS", "last"), 20); r.call("REPLICAOF", "NO", "ONE"); grant(r, "ben")


def test_nobody_loses_a_lock_while_somebody_goes_back():
    """Many take and release it while others bring an old one back. Nothing can get in between the look at who has it and the change."""
    with Server() as s:
        c = s.conn(); c.call("LOCK", "l", "ann", 600_000); then = int(some_time_later() * 1000); c.call("UNLOCK", "l", "ann"); end, lost, got, said, tokens = time.time() + 3, [], [], [], []
        def work(me):
            c = s.conn()
            while time.time() < end:
                t = c.call("LOCK", "l", me, 600_000)
                if t is None: c.call("UNLOCK", "l", "ann"); continue
                a = c.call("LOCKINFO", "l"); b = c.call("UNLOCK", "l", me); got.append(t); tokens.append(t)
                if (a[1], a[3], b) != (me.encode(), t, 1): lost.append((me, t, a, b))
        def go_back():
            c = s.conn()
            while time.time() < end: said.append(str(c.call("REVERT", "l", then)))
        v = [threading.Thread(target=work, args=("w%d" % i,)) for i in range(4)] + [threading.Thread(target=go_back) for _ in range(2)]
        for t in v: t.start()
        for t in v: t.join()
        eq((lost[:3], len(lost), set(said) == {"OK", HELD}, len(set(tokens)) == len(got) > 100), ([], 0, True, True))


if __name__ == "__main__":
    main(globals())
