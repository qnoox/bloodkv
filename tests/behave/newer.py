"""Commands and options that came with Redis 8 and Valkey 9. The replies are those that Redis 8.12.2 or, where only
that has them, Valkey 9.1.0 gives; tests/fuzz.py compares many more at random when one of these runs beside it."""
import os, subprocess, threading, time
from rig import *

DEBUG = ("--enable-debug-command", "yes", "--threads", "2")


def later(f, seconds=0.15):
    t = threading.Timer(seconds, f)
    t.start()
    return t


def test_values_held_against_another(r):
    eq(r.call("DIGEST", "k"), None)
    r.call("SET", "k", "")
    eq(r.call("DIGEST", "k"), b"2d06800538d394c2")
    r.call("SET", "k", "hello")
    d = r.call("DIGEST", "k")
    eq(d, b"9555e8555c62dcfd")
    eq(r.call("SET", "k", "b", "IFDNE", d), None)
    eq(r.call("SET", "k", "b", "IFDEQ", d.upper()), "OK")
    eq(r.call("SET", "k", "c", "IFNE", "b", "GET"), b"b")
    eq(r.call("SET", "k", "c", "IFNE", "x", "GET"), b"b")
    eq(r.call("SET", "new", "c", "IFEQ", "x"), None)
    eq(r.call("SET", "new", "c", "IFNE", "x"), "OK")
    fails(r.call("SET", "k", "c", "IFDEQ", "12"), "ERR must be exactly 16 hexadecimal characters")
    fails(r.call("SET", "k", "c", "IFEQ", "c", "NX"), "ERR syntax error")
    # One that comes twice: the last counts. Two different ones do not go together.
    eq(r.call("SET", "k", "c", "IFEQ", "x", "IFEQ", "c"), "OK")
    eq(r.call("SET", "k", "c", "IFNE", "x", "IFNE", "c"), None)
    fails(r.call("SET", "k", "c", "IFEQ", "c", "IFNE", "x"), "ERR syntax error")
    eq(r.call("DELEX", "k", "IFEQ", "nope"), 0)
    eq(r.call("DELEX", "k", "IFDEQ", r.call("DIGEST", "k")), 1)
    eq(r.call("DELEX", "k", "IFNE", "c"), 0)
    r.call("RPUSH", "l", 1)
    fails(r.call("DIGEST", "l"), "WRONGTYPE")
    fails(r.call("DELEX", "l", "IFEQ", 1), "ERR Key should be of string type if conditions are specified")
    eq(r.call("DELEX", "l"), 1)


def test_several_keys_at_once_with_an_expiry(r):
    eq(r.call("MSETEX", 2, "a", 1, "b", 2, "EX", 100), 1)
    assert 99 <= r.call("TTL", "a") <= 100 and 99 <= r.call("TTL", "b") <= 100
    eq(r.call("MSETEX", 2, "b", 3, "c", 3, "NX"), 0)
    eq(r.call("MSETEX", 2, "b", 3, "c", 3, "XX"), 0)
    eq(r.call("MSETEX", 2, "a", 3, "b", 3, "XX", "KEEPTTL"), 1)
    eq([r.call("MGET", "a", "b", "c"), r.call("TTL", "a") > 90], [[b"3", b"3", None], True])
    fails(r.call("MSETEX", 0, "a", 1), "ERR invalid numkeys value")
    fails(r.call("MSETEX", 2, "a", 1), "ERR wrong number of key-value pairs")


def test_counting_within_limits(r):
    eq(r.call("INCREX", "n", "UBOUND", 2, "EX", 100), [1, 1])
    eq(r.call("INCREX", "n", "UBOUND", 2), [2, 1])
    eq(r.call("INCREX", "n", "UBOUND", 2), [2, 0])
    eq(r.call("INCREX", "n", "BYINT", 5, "UBOUND", 4, "SATURATE"), [4, 2])
    eq(r.call("INCREX", "n", "BYINT", -9, "LBOUND", 0), [4, 0])
    assert 98 < r.call("TTL", "n") <= 100
    r.call("INCREX", "n", "EX", 5000, "ENX")
    assert r.call("TTL", "n") <= 100
    eq(r.call("INCREX", "f", "BYFLOAT", "0.1", "PERSIST"), [b"0.1", b"0.1"])
    fails(r.call("INCREX", "n", "BYINT", "x"), "ERR Increment is not an integer or out of range")


def test_moving_many(r):
    r.call("RPUSH", "l", *range(6))
    eq(r.call("LMOVEM", "l", "m", "LEFT", "RIGHT", "COUNT", 2, "OBO"), [b"0", b"1"])
    eq(r.call("LMOVEM", "l", "m", "RIGHT", "LEFT", "COUNT", 2, "BULK"), [b"4", b"5"])
    eq(r.call("LMOVEM", "l", "m", "LEFT", "RIGHT", "EXACTLY", 3, "BULK"), None)
    eq(r.call("LRANGE", "m", 0, -1), [b"4", b"5", b"0", b"1"])
    r.call("ZADD", "z", 1, "a", 2, "b", 3, "c", 4, "d")
    eq(r.call("ZMOVE", "z", "y", "MAX"), [[b"d", b"4"]])
    eq(r.call("ZMOVE", "z", "y", "BYSCORE", 1, "(3", "COUNT", 9), [[b"a", b"1"], [b"b", b"2"]])
    eq(r.call("ZMOVEMEMBER", "y", "z", "MEMBERS", 2, "a", "nope"), [[b"a", b"1"]])
    eq(r.call("ZRANGE", "z", 0, -1), [b"a", b"c"])


def test_moving_many_when_there_are_enough():
    with Server(*DEBUG) as s:
        r, w = s.conn(), s.conn()
        t = [later(lambda: w.call("RPUSH", "l", 1, 2), 0.1), later(lambda: w.call("RPUSH", "l", 3, 4), 0.25)]
        a = time.time()
        eq(r.call("BLMOVEM", "l", "m", "LEFT", "LEFT", 5, "EXACTLY", 3, "BULK"), [b"1", b"2", b"3"])
        assert 0.2 < time.time() - a < 3
        for x in t: x.join()
        eq([w.call("LRANGE", "l", 0, -1), w.call("LRANGE", "m", 0, -1)], [[b"4"], [b"1", b"2", b"3"]])
        eq(r.call("BLMOVEM", "none", "m", "LEFT", "LEFT", 0.05), None)
        t = later(lambda: w.call("ZADD", "z", 1, "a", 2, "b", 3, "c"))
        eq(r.call("BZMOVE", "z", "y", "MIN", 5, "COUNT", 2), [[b"a", b"1"], [b"b", b"2"]])
        t.join()
        eq(r.call("BZMOVE", "none", "y", "MIN", 0.05), None)
        # What went over is there after a restart, and nothing twice.
        was = r.call("DEBUG", "DIGEST")
        s.stop(); s.start()
        eq(s.conn().call("DEBUG", "DIGEST"), was)


def test_sets_and_bits(r):
    r.call("SADD", "a", 1, 2, 3, 4); r.call("SADD", "b", 3, 4, 5)
    eq([r.call("SDIFFCARD", 2, "a", "b"), r.call("SDIFFCARD", 2, "a", "b", "LIMIT", 1), r.call("SUNIONCARD", 2, "a", "b"), r.call("SUNIONCARD", 2, "a", "b", "APPROX")], [2, 1, 5, 5])
    r.call("ZADD", "z", 5, "x", 6, "y"); r.call("ZADD", "y", 9, "x")
    eq(r.call("ZUNION", 2, "z", "y", "AGGREGATE", "COUNT", "WITHSCORES"), [b"y", b"1", b"x", b"2"])
    r.call("SET", "s", b"\x0f"); r.call("SET", "t", b"\x03"); r.call("SET", "u", b"\x81")
    for op, want in [("DIFF", b"\x0c"), ("DIFF1", b"\x80"), ("ANDOR", b"\x03"), ("ONE", b"\x8c")]:
        r.call("BITOP", op, "d", "s", "t", "u")
        eq((op, r.call("GET", "d")), (op, want))
    eq(r.call("BITRANGEINTARRAY", "u", 0, -1), [0, 7])
    eq(r.call("BITRANGEINTARRAY", "u", 0, -1, "LIMIT", 2, "ZEROS"), [1, 2, 3, 4, 5, 6])


def test_fields_with_a_time(r):
    eq(r.call("HSETEX", "h", "EX", 100, "FIELDS", 2, "a", 1, "b", 2), 1)
    eq(r.call("HSETEX", "h", "FXX", "KEEPTTL", "FIELDS", 2, "a", 3, "c", 3), 0)
    eq(r.call("HSETEX", "h", "FIELDS", 1, "a", 3, "FXX", "KEEPTTL"), 1)
    eq(r.call("HGETALL", "h"), [b"a", b"3", b"b", b"2"])
    assert 99 <= r.call("HTTL", "h", "FIELDS", 1, "a")[0] <= 100
    eq([r.call("HSETEX", "h", "NX", "FIELDS", 1, "d", 1), r.call("HSETEX", "nope", "XX", "FIELDS", 1, "d", 1)], [0, 0])
    eq(r.call("HGETEX", "h", "EX", 0, "FIELDS", 1, "b"), [b"2"])
    eq(r.call("HEXISTS", "h", "b"), 0)
    eq(r.call("HGETDEL", "h", "FIELDS", 2, "a", "b"), [b"3", None])
    eq(r.call("EXISTS", "h"), 0)
    fails(r.call("HSETEX", "h", "FIELDS", 2, "a", 1), "ERR wrong number of arguments")
    fails(r.call("HSETEX", "h", "EX", 1, "PX", 1, "FIELDS", 1, "a", 1), "ERR Only one of EX, PX, EXAT, PXAT or KEEPTTL arguments can be specified")


def test_inside_a_polygon(r):
    r.call("GEOADD", "g", 13.361389, 38.115556, "Palermo", 15.087269, 37.502669, "Catania", 2.349014, 48.864716, "Paris")
    eq(r.call("GEOSEARCH", "g", "BYPOLYGON", 4, 12, 37, 16, 37, 16, 39, 12, 39, "ASC"), [b"Palermo", b"Catania"])
    eq(r.call("GEOSEARCH", "g", "BYPOLYGON", 3, 13, 39, 15, 39, 13, 37), [b"Palermo"])
    eq(r.call("GEOSEARCHSTORE", "h", "g", "BYPOLYGON", 3, 0, 45, 5, 45, 2, 50), 1)
    fails(r.call("GEOSEARCH", "g", "BYPOLYGON", 2, 12, 39, 14, 39), "ERR GEOSEARCH BYPOLYGON must have at least 3 vertices")


def test_messages_that_groups_still_need(r):
    for i in range(1, 6): r.call("XADD", "s", "%d-0" % i, "n", i)
    r.call("XGROUP", "CREATE", "s", "g", 0); r.call("XGROUP", "CREATE", "s", "h", 0)
    r.call("XREADGROUP", "GROUP", "g", "a", "COUNT", 3, "STREAMS", "s", ">"); r.call("XREADGROUP", "GROUP", "h", "a", "COUNT", 2, "STREAMS", "s", ">")
    eq(r.call("XACKDEL", "s", "g", "ACKED", "IDS", 2, "1-0", "9-9"), [2, -1])
    eq(r.call("XACKDEL", "s", "h", "ACKED", "IDS", 1, "1-0"), [1])
    eq(r.call("XDELEX", "s", "ACKED", "IDS", 2, "2-0", "5-0"), [2, 2])
    eq(r.call("XDELEX", "s", "DELREF", "IDS", 1, "2-0"), [1])
    eq([x[0] for x in r.call("XPENDING", "s", "g", "-", "+", 9)], [b"3-0"])
    eq(r.call("XTRIM", "s", "MAXLEN", 0, "ACKED"), 0)
    eq(r.call("XTRIM", "s", "MAXLEN", 1, "DELREF"), 2)
    eq(r.call("XPENDING", "s", "g")[0], 0)
    fails(r.call("XDELEX", "s", "IDS", 2, "1-1"), "ERR")


def test_messages_given_back(r):
    r.call("XADD", "s", "1-0", "n", 1); r.call("XADD", "s", "2-0", "n", 2); r.call("XGROUP", "CREATE", "s", "g", 0)
    r.call("XREADGROUP", "GROUP", "g", "a", "STREAMS", "s", ">")
    eq(r.call("XNACK", "s", "g", "FAIL", "IDS", 2, "1-0", "9-0"), 1)
    eq(r.call("XPENDING", "s", "g", "-", "+", 9)[0], [b"1-0", b"", -1, 1])
    # They are the first that somebody else gets, whoever else still has work.
    eq(r.call("XREADGROUP", "GROUP", "g", "b", "CLAIM", 100000, "STREAMS", "s", ">")[0][1][0][:2], [b"1-0", [b"n", b"1"]])
    eq(r.call("XINFO", "STREAM", "s", "FULL")[-1][0][-1][1][1], b"b")


def test_file_for_versions_without_them():
    """What an exported file says can be read by versions that know nothing of this: what was given back is with a
    consumer without a name, and what is remembered of messages sent twice stays behind."""
    s = Server(*DEBUG)
    r = s.conn()
    for i in range(3): r.call("XADD", "s", "IDMP", "p", i, "*", "n", i)
    for g in "gh": r.call("XGROUP", "CREATE", "s", g, 0); r.call("XREADGROUP", "GROUP", g, "a", "STREAMS", "s", ">")
    r.call("XREADGROUP", "GROUP", "h", "", "STREAMS", "s", ">")
    ids = [x[0] for x in r.call("XRANGE", "s", "-", "+")]
    for g in "gh": r.call("XNACK", "s", g, "FATAL", "IDS", 2, *ids[:2])
    s.stop()
    out = os.path.join(s.dir, "old.rdb")
    subprocess.run([BIN, "export", out, "--dir", s.dir], check=True, capture_output=True)
    d = open(out, "rb").read()
    assert b"\x15\x01s" in d and b"\x1b\x01s" not in d, "a kind of stream that older versions refuse"
    with Server("--import", out) as t:
        q = t.conn()
        for g in "gh": eq([[x[0], x[1]] for x in q.call("XPENDING", "s", g, "-", "+", 9)], [[ids[0], b""], [ids[1], b""], [ids[2], b"a"]])
        assert q.call("XADD", "s", "IDMP", "p", 1, "*", "n", 1) not in ids


def test_waiting_for_what_others_leave():
    with Server(*DEBUG) as s:
        r, w = s.conn(), s.conn()
        w.call("XADD", "s", "1-0", "n", 1); w.call("XGROUP", "CREATE", "s", "g", 0)
        w.call("XREADGROUP", "GROUP", "g", "a", "STREAMS", "s", ">")
        a = time.time()
        x = r.call("XREADGROUP", "GROUP", "g", "b", "BLOCK", 5000, "CLAIM", 300, "STREAMS", "s", ">")
        eq(x[0][1][0][0], b"1-0")
        assert 0.2 < time.time() - a < 2, time.time() - a
        # Given back, it is there at once.
        t = later(lambda: w.call("XNACK", "s", "g", "SILENT", "IDS", 1, "1-0"))
        a = time.time()
        x = r.call("XREADGROUP", "GROUP", "g", "c", "BLOCK", 5000, "CLAIM", 60000, "STREAMS", "s", ">")
        eq((x[0][1][0][0], x[0][1][0][3]), (b"1-0", 1))
        assert time.time() - a < 2
        t.join()
        eq(r.call("XREADGROUP", "GROUP", "g", "c", "BLOCK", 50, "CLAIM", 60000, "STREAMS", "s", ">"), None)


def test_messages_sent_twice():
    with Server(*DEBUG) as s, Server(*DEBUG) as t:
        r, q = s.conn(), t.conn()
        q.call("REPLICAOF", "127.0.0.1", s.port)
        a = r.call("XADD", "s", "IDMP", "p", "one", "*", "n", 1)
        eq(r.call("XADD", "s", "IDMP", "p", "one", "*", "n", 1), a)
        b = r.call("XADD", "s", "IDMPAUTO", "p", "*", "n", 2, "m", 3)
        eq(r.call("XADD", "s", "IDMPAUTO", "p", "*", "m", 3, "n", 2), b)
        assert r.call("XADD", "s", "IDMP", "other", "one", "*", "n", 1) not in (a, b)
        eq(r.call("XLEN", "s"), 3)
        x = r.call("XINFO", "STREAM", "s")
        x = dict(zip(x[::2], x[1::2]))
        eq([x[k] for k in (b"pids-tracked", b"iids-tracked", b"iids-added", b"iids-duplicates")], [2, 3, 3, 2])
        fails(r.call("XADD", "s", "IDMP", "p", "one", "5-5", "n", 1), "ERR syntax error, IDMP/IDMPAUTO can be used only with auto-generated IDs")
        r.call("COPY", "s", "copy")
        eq(r.call("RESTORE", "again", 0, r.call("DUMP", "s")), "OK")
        for k in ("copy", "again"): eq(r.call("XADD", k, "IDMP", "p", "one", "*", "n", 1), a)
        # It is still known after a crash, after a snapshot and on a replica that takes over.
        eq(r.call("WAITAOF", 1, 0, 5000)[0], 1)
        until(lambda: q.call("DEBUG", "DIGEST") == r.call("DEBUG", "DIGEST"))
        s.kill(); s.start()
        r = s.conn()
        eq(r.call("XADD", "s", "IDMP", "p", "one", "*", "n", 1), a)
        r.call("SAVE"); s.kill(); s.start()
        eq(s.conn().call("XADD", "s", "IDMP", "p", "one", "*", "n", 1), a)
        q.call("REPLICAOF", "NO", "ONE")
        eq(q.call("XADD", "s", "IDMP", "p", "one", "*", "n", 1), a)
        # Other settings make it forget.
        eq(q.call("XCFGSET", "s", "IDMP-MAXSIZE", 1), "OK")
        c = q.call("XADD", "s", "IDMP", "p", "one", "*", "n", 1)
        assert c != a
        q.call("XADD", "s", "IDMP", "p", "two", "*", "n", 1)
        assert q.call("XADD", "s", "IDMP", "p", "one", "*", "n", 1) != c


def test_reading_so_much_and_no_more(r):
    for i in range(1, 6): r.call("XADD", "s", "%d-0" % i, "n", "x" * 100); r.call("XADD", "t", "%d-0" % i, "n", 1)
    eq([len(x[1]) for x in r.call("XREAD", "MAXCOUNT", 7, "STREAMS", "s", "t", 0, 0)], [5, 2])
    eq([len(x[1]) for x in r.call("XREAD", "COUNT", 2, "MAXCOUNT", 3, "STREAMS", "s", "t", 0, 0)], [2, 1])
    eq([len(x[1]) for x in r.call("XREAD", "MAXSIZE", 10, "STREAMS", "s", "t", 0, 0)], [1])


def test_json(r):
    r.call("JSON.SET", "d", "$", '{"a":3,"b":[1,2.5,"x"],"c":{"d":null,"e":true}}')
    eq(r.call("JSON.RESP", "d"), ["{", b"a", 3, b"b", ["[", 1, b"2.5", b"x"], b"c", ["{", b"d", None, b"e", "true"]])
    eq(r.call("JSON.RESP", "d", "$.a"), [3])
    eq(r.call("JSON.RESP", "none"), None)
    eq(r.call("JSON.NUMPOWBY", "d", "$.a", 4), b"[81]")
    fails(r.call("JSON.NUMPOWBY", "d", ".a", 1000), "ERR")
    # All or nothing.
    r.call("JSON.SET", "n", "$", "[4,-1]")
    fails(r.call("JSON.NUMPOWBY", "n", "$[*]", 0.5), "ERR result is not a number")
    eq(r.call("JSON.GET", "n"), b"[4,-1]")
    assert r.call("JSON.DEBUG", "MEMORY", "d") > r.call("JSON.DEBUG", "MEMORY", "d", ".b") > 0
    eq([r.call("JSON.DEBUG", "MEMORY", "none"), r.call("JSON.DEBUG", "MEMORY", "d", "$.none")], [0, []])
    eq(r.call("JSON.SET", "d", "$", "1", "FORMAT", "JSON"), "OK")


def test_what_took_long_and_what_was_large():
    with Server("--commandlog-request-larger-than", "1000", "--commandlog-reply-larger-than", "1000", "--commandlog-execution-slower-than", "0") as s:
        r = s.conn()
        for x in ("SLOW", "LARGE-REQUEST", "LARGE-REPLY"): eq(r.call("COMMANDLOG", "RESET", x), "OK")
        r.call("SET", "k", "v" * 2000); r.call("GET", "k"); r.call("GET", "none")
        eq([r.call("COMMANDLOG", "LEN", x) for x in ("LARGE-REQUEST", "LARGE-REPLY")], [1, 1])
        q, a = r.call("COMMANDLOG", "GET", -1, "LARGE-REQUEST")[0], r.call("COMMANDLOG", "GET", 5, "LARGE-REPLY")[0]
        eq((q[3][:2], q[2]), ([b"SET", b"k"], len(b"*3\r\n$3\r\nSET\r\n$1\r\nk\r\n$2000\r\n") + 2002))
        eq((a[3], a[2]), ([b"GET", b"k"], 2009))
        assert r.call("COMMANDLOG", "LEN", "SLOW") >= 3
        eq(r.call("COMMANDLOG", "LEN", "SLOW") - r.call("SLOWLOG", "LEN"), -1)
        eq(r.call("CONFIG", "GET", "commandlog-slow-execution-max-len"), [b"commandlog-slow-execution-max-len", b"128"])
        r.call("CONFIG", "SET", "commandlog-reply-larger-than", -1); r.call("GET", "k")
        eq(r.call("COMMANDLOG", "LEN", "LARGE-REPLY"), 1)
        fails(r.call("COMMANDLOG", "GET", 1, "FOO"), "ERR type should be one of the following: slow, large-request, large-reply")


def test_picking_clients():
    with Server("--threads", "2") as s:
        cs = [s.conn() for _ in range(4)]
        ids = [c.call("CLIENT", "ID") for c in cs]
        cs[1].call("CLIENT", "SETNAME", "one"); cs[2].call("SELECT", 3); cs[3].call("CLIENT", "SETINFO", "LIB-NAME", "lib"); cs[3].call("SUBSCRIBE", "x")
        r = cs[0]

        def found(*q):
            return sorted(ids.index(int(l.split()[0][3:])) for l in r.call("CLIENT", "LIST", *q).decode().splitlines())

        eq(found("ID", ids[1], ids[2], "NOT-ID", ids[2]), [1])
        eq([found("NAME", "one"), found("NOT-NAME", "one")], [[1], [0, 2, 3]])
        eq([found("DB", 3), found("NOT-DB", 0), found("LIB-NAME", "lib"), found("FLAGS", "P"), found("TYPE", "pubsub")], [[2], [2], [3], [3], [3]])
        eq([found("IP", "127.0.0.1", "SKIPME", "YES"), found("NOT-IP", "127.0.0.1"), found("IDLE", 1000)], [[1, 2, 3], [], []])
        fails(r.call("CLIENT", "LIST", "FLAGS", "Pq"), "ERR Unknown flags found in the provided filter: Pq")
        fails(r.call("CLIENT", "LIST", "DB", 99), "ERR DB number should be between 0 and 15")
        eq(r.call("CLIENT", "KILL", "ID", ids[1], ids[2], "NOT-NAME", "one"), 1)
        until(lambda: found() == [0, 1, 3])
        eq(r.call("CLIENT", "KILL", "NOT-FLAGS", "N"), 1)
        until(lambda: found() == [0, 1])


main(globals(), lambda: Server(*DEBUG))
