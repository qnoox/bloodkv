"""What clients see of each other: transactions, waiting, events, copies that go stale.
`tests/crowd.py` found most of these, next to a real server."""
from rig import *


def heard(c, n):
    """The next `n` things that came without being asked for."""
    return [c.read() for _ in range(n)]


def beside(r): return Conn(r.s.getpeername()[1])


def inside(r, *cmds):
    """The replies of a transaction."""
    eq(r.call("MULTI"), "OK")
    for c in cmds: eq(r.call(*c), "QUEUED")
    return r.call("EXEC")


def test_it_is_the_script_that_was_sent(r):
    """One that did not get to run is not kept for whoever comes next."""
    fails(r.call("EVAL", "return 1", "x"), "ERR value is not an integer")
    eq(r.call("EVAL", "return 3", 0, *["a"] * 2000), 3)
    fails(r.call("EVAL", "return 1", "x"))
    eq(inside(r, ["EVAL", "return 2", 0], ["EVAL", "return 4", 0]), [2, 4])
    r.call("MULTI"); r.call("EVAL", "return redis.call('GET', KEYS[1])", 1, "a"); r.call("DISCARD")
    eq(r.call("EVAL", "return redis.call('SET', KEYS[1], 5)", 1, "a", *["x"] * 2000), "OK")
    eq(r.call("GET", "a"), b"5")


def test_commands_that_look_at_clients_or_all_data_in_a_transaction(r):
    other = beside(r)
    who = other.call("CLIENT", "ID")
    eq(r.call("MSET", "a", 1, "b", 2), "OK")
    eq(inside(r, ["CLIENT", "TRACKING", "ON", "BCAST"], ["GET", "a"], ["CLIENT", "TRACKING", "OFF"]), ["OK", b"1", "OK"])
    eq(inside(r, ["SET", "a", 1], ["CLIENT", "TRACKING", "ON"], ["GET", "a"], ["CLIENT", "TRACKING", "OFF"]), ["OK", "OK", b"1", "OK"])
    x, y = inside(r, ["DEBUG", "DIGEST-VALUE", "a", "b"], ["DEBUG", "DIGEST-VALUE", "a"])
    eq(x[:1], y)
    assert inside(r, ["SET", "b", 1], ["MEMORY", "USAGE", "a"], ["DEBUG", "OBJECT", "a"])[1] > 0
    other.send("BLPOP", "list", 0)
    until(lambda: b" cmd=blpop" in r.call("CLIENT", "LIST"))
    eq(inside(r, ["SET", "a", 1], ["CLIENT", "UNBLOCK", who], ["CLIENT", "UNBLOCK", who], ["SET", "b", 1]), ["OK", 1, 0, "OK"])
    eq(other.read(), None)


def test_what_was_read_in_a_transaction_goes_stale_too(r):
    other = beside(r)
    r.call("HELLO", 3)
    eq(inside(r, ["CLIENT", "TRACKING", "ON"], ["GET", "a"]), ["OK", None])
    other.call("SET", "a", 1)
    eq(heard(r, 1), [[b"invalidate", [b"a"]]])
    r.send("XREAD", "BLOCK", 0, "STREAMS", "s", "$")
    until(lambda: b" cmd=xread" in other.call("CLIENT", "LIST"))
    other.call("XADD", "s", "1-1", "f", "v")
    eq(sorted(map(type, heard(r, 2)), key=str), sorted([Push, dict], key=str))
    r.call("CLIENT", "TRACKING", "OFF")


def test_a_word_about_copies_holds_for_a_whole_script_or_transaction(r):
    other = beside(r)
    r.call("HELLO", 3)
    script = ["EVAL", "return redis.call('GET', KEYS[1])", 1, "a"]
    for mode, word, hears in ("OPTIN", "YES", True), ("OPTOUT", "NO", False):
        eq(r.call("CLIENT", "TRACKING", "ON", mode), "OK")
        for read in lambda: r.call(*script), lambda: inside(r, ["PING"], ["GET", "a"]), lambda: inside(r, ["PING"], script), lambda: r.call("GET", "a"):
            eq(r.call("CLIENT", "CACHING", word), "OK")
            read()
            other.call("SET", "a", 1)
            if hears: eq(heard(r, 1), [[b"invalidate", [b"a"]]])
            # It was for this once only.
            read()
            other.call("SET", "a", 1)
            if not hears: eq(heard(r, 1), [[b"invalidate", [b"a"]]])
            eq(r.call("PING"), "PONG")
        r.call("CLIENT", "TRACKING", "OFF")


def test_notes_to_itself_come_when_the_protocol_changed_along_with_it(r):
    other = beside(r)
    me = r.call("CLIENT", "ID")
    for mode in [], ["BCAST"]:
        r.call("HELLO", 2)
        r.many([["HELLO", 3], ["CLIENT", "TRACKING", "ON", "REDIRECT", me, *mode], ["GET", "a"]])
        other.call("SET", "a", 1)
        eq(heard(r, 1), [[b"invalidate", [b"a"]]])
        r.call("CLIENT", "TRACKING", "OFF")


def test_an_error_names_the_first_prefix_in_the_way(r):
    r.call("CLIENT", "TRACKING", "ON", "BCAST", "PREFIX", "sb", "PREFIX", "sa")
    for ask, name in (["s"], "existing prefix 'sa'"), (["x", "xy", "s"], "another provided prefix 'xy'"), (["s", "x", "xy"], "existing prefix 'sa'"):
        eq(name in str(r.call("CLIENT", "TRACKING", "ON", "BCAST", *[w for p in ask for w in ("PREFIX", p)])), True)
    r.call("CLIENT", "TRACKING", "OFF")


def test_everything_goes_in_a_transaction_that_changes_the_protocol(r):
    r.call("CLIENT", "TRACKING", "ON")
    r.call("MULTI"); r.call("FLUSHDB"); r.call("HELLO", 3)
    r.call("EXEC")
    eq(heard(r, 1), [[b"invalidate", None]])


def test_subscriptions_follow_the_protocol(r):
    other = beside(r)
    r.call("HELLO", 3)
    eq(r.call("SUBSCRIBE", "news"), [b"subscribe", b"news", 1])
    r.call("HELLO", 2)
    other.call("PUBLISH", "news", "one")
    m = heard(r, 1)[0]
    eq((m, type(m)), ([b"message", b"news", b"one"], list))
    r.call("UNSUBSCRIBE")


def test_what_was_published_before_the_protocol_changed_comes_in_the_old_one(r):
    r.call("CONFIG", "SET", "notify-keyspace-events", "K$")
    r.call("HELLO", 3); r.call("SUBSCRIBE", "news"); r.call("SSUBSCRIBE", "part"); r.call("PSUBSCRIBE", "__keyspace@0__:*")
    inside(r, ["PUBLISH", "news", "1"], ["SPUBLISH", "part", "2"], ["SET", "k", 3], ["HELLO", 2], ["PUBLISH", "news", "4"], ["SET", "k", 5], ["HELLO", 3], ["PUBLISH", "news", "6"])
    eq([(type(m), m[-1]) for m in heard(r, 6)], [(Push, b"1"), (Push, b"2"), (Push, b"set"), (list, b"4"), (list, b"set"), (Push, b"6")])
    r.call("PUBLISH", "news", "7")
    eq([type(m) for m in heard(r, 1)], [Push])
    r.call("UNSUBSCRIBE"); r.call("SUNSUBSCRIBE"); r.call("PUNSUBSCRIBE"); r.call("HELLO", 2); r.call("CONFIG", "SET", "notify-keyspace-events", "")


def test_events_come_in_the_order_of_what_happened(r):
    ear = beside(r)
    r.call("CONFIG", "SET", "notify-keyspace-events", "EA")
    ear.call("HELLO", 3)
    ear.call("PSUBSCRIBE", "__keyevent@0__:*"); ear.call("SUBSCRIBE", "news")
    names = ["k%d" % i for i in range(20)]
    inside(r, *[["SET", k, 1] for k in names[:10]], ["PUBLISH", "news", "half"], *[["SET", k, 1] for k in names[10:]])
    eq([m[-1].decode() for m in heard(ear, 21)], names[:10] + ["half"] + names[10:])
    r.call("RPUSH", "from", 1)
    r.call("LMOVE", "from", "to", "LEFT", "RIGHT")
    eq([m[2].split(b":")[1] for m in heard(ear, 4)], [b"rpush", b"rpush", b"lpop", b"del"])
    r.call("CONFIG", "SET", "notify-keyspace-events", "")


def test_who_waits_for_streams_hears_of_a_wrong_key_when_another_is_new_or_gets_something(r):
    w = beside(r)
    waits = lambda: b"blocked_clients:1" in r.call("INFO", "clients")
    wrong = "WRONGTYPE Operation against a key holding the wrong kind of value"
    def wait(*first):
        r.call("DEL", "s1", "s2")
        for c in first: r.call(*c)
        w.send("XREAD", "BLOCK", 0, "STREAMS", "s1", "s2", "$", "$")
        until(waits)
        r.call("SET", "s1", "no stream")
    there = ["XADD", "s2", "1-1", "f", "v"], ["XADD", "s2", "1-2", "f", "v"], ["XGROUP", "CREATE", "s2", "g", "0"], ["XREADGROUP", "GROUP", "g", "a", "COUNT", 1, "STREAMS", "s2", ">"]
    # Only touched.
    wait(*there)
    for c in (["XGROUP", "CREATECONSUMER", "s2", "g", "b"], ["XREADGROUP", "GROUP", "g", "c", "STREAMS", "s2", ">"], ["XACK", "s2", "g", "1-1"], ["XCLAIM", "s2", "g", "d", 0, "1-2"], ["XGROUP", "CREATE", "s2", "h", "$"], ["XGROUP", "SETID", "s2", "g", "0"],
              ["XGROUP", "DELCONSUMER", "s2", "g", "a"], ["EXPIRE", "s2", 1000], ["PERSIST", "s2"], ["XDEL", "s2", "1-1"], ["XTRIM", "s2", "MAXLEN", 0], ["XSETID", "s2", "3-3"], ["SET", "s1", "still none"]):
        r.call(*c)
        eq((c, waits()), (c, True))
    r.call("XADD", "s2", "4-4", "f", "v")
    eq(str(w.read()), wrong)
    for first, c in ((there, ["XGROUP", "DESTROY", "s2", "g"]), ((), ["XGROUP", "CREATE", "s2", "g", "$", "MKSTREAM"]), ((), ["XADD", "s2", "1-1", "f", "v"]), ((), ["EVAL", "redis.call('XGROUP', 'CREATE', KEYS[1], 'g', '$', 'MKSTREAM'); redis.call('EXPIRE', KEYS[1], 1000)", 1, "s2"])):
        wait(*first); r.call(*c)
        eq((c, str(w.read())), (c, wrong))
    # Without one that is no stream it goes on as ever.
    wait(*there); r.call("DEL", "s1"); r.call("XGROUP", "DESTROY", "s2", "g"); r.call("XADD", "s2", "4-4", "f", "w")
    eq(w.read(), [[b"s2", [[b"4-4", [b"f", b"w"]]]]])


def test_who_had_no_copies_hears_nothing_of_a_flush_in_the_same_transaction(r):
    r.call("HELLO", 3)
    inside(r, ["FLUSHDB"], ["CLIENT", "TRACKING", "ON"])
    eq(r.call("PING"), "PONG")
    inside(r, ["CLIENT", "TRACKING", "OFF"], ["CLIENT", "TRACKING", "ON"], ["FLUSHDB"], ["PING"])
    eq(heard(r, 1), [[b"invalidate", None]])
    r.call("CLIENT", "TRACKING", "OFF")


def test_the_first_list_named_is_served_first(r):
    w = beside(r)
    for a, b in (("one", "two"), ("two", "one")):
        w.send("BLPOP", a, b, 0)
        until(lambda: b" cmd=blpop" in r.call("CLIENT", "LIST"))
        inside(r, ["RPUSH", "two", 2], ["RPUSH", "one", 1])
        eq(w.read()[0], a.encode())
        r.call("DEL", "one", "two")


def test_waiting_to_move_is_waiting_for_the_source(r):
    """What happens at the other end does not matter until there is something to move."""
    w = beside(r)
    w.send("BLMOVE", "from", "to", "LEFT", "RIGHT", 0)
    until(lambda: b" cmd=blmove" in r.call("CLIENT", "LIST"))
    r.call("SET", "from", "text")
    r.call("RPUSH", "to", 1)
    r.call("DEL", "from")
    r.call("RPUSH", "from", 2)
    eq((w.read(), r.call("LRANGE", "to", 0, -1)), (b"2", [b"1", b"2"]))


def test_who_waited_hears_the_answer_first(r):
    """That it changed something it has a copy of comes after it, however long the wait was."""
    other = beside(r)
    r.call("HELLO", 3)
    r.call("CLIENT", "TRACKING", "ON")
    for safe in ("everysec", "always"):
        r.call("CONFIG", "SET", "appendfsync", safe)
        r.call("RPUSH", "to", 1)
        r.call("LRANGE", "to", 0, -1)
        r.send("BLMOVE", "from", "to", "LEFT", "LEFT", 0)
        until(lambda: b" cmd=blmove" in other.call("CLIENT", "LIST"))
        other.call("RPUSH", "from", "x")
        eq(heard(r, 2), [b"x", [b"invalidate", [b"to"]]])
    r.call("CLIENT", "TRACKING", "OFF")


def test_who_read_what_of_a_stream_makes_no_copy_stale(r):
    other = beside(r)
    other.call("XADD", "s", "1-1", "f", "v")
    r.call("WATCH", "s")
    other.call("XGROUP", "CREATE", "s", "g", 0)
    other.call("XREADGROUP", "GROUP", "g", "c", "STREAMS", "s", ">")
    other.call("XACK", "s", "g", "1-1")
    eq(inside(r, ["XLEN", "s"]), [1])
    r.call("WATCH", "s")
    other.call("XDEL", "s", "1-1")
    eq(inside(r, ["XLEN", "s"]), None)


def test_nothing_happened_nothing_is_told(r):
    ear = beside(r)
    r.call("CONFIG", "SET", "notify-keyspace-events", "EA")
    ear.call("PSUBSCRIBE", "__keyevent@0__:*")
    r.call("ZADD", "z", "-inf", "a")
    r.call("ZINCRBY", "z", 5, "a")
    r.call("HSETEX", "h", "EX", 100, "FIELDS", 1, "f", "v")
    r.call("SET", "end", 1)
    eq([m[2].split(b":")[1] for m in heard(ear, 4)], [b"zadd", b"hset", b"hexpire", b"set"])
    r.call("CONFIG", "SET", "notify-keyspace-events", "")


def test_one_that_waits_may_have_done_something(r):
    ear, w = beside(r), beside(r)
    r.call("XGROUP", "CREATE", "s", "g", 0, "MKSTREAM")
    r.call("CONFIG", "SET", "notify-keyspace-events", "EA")
    ear.call("PSUBSCRIBE", "__keyevent@0__:*")
    w.send("XREADGROUP", "GROUP", "g", "new", "BLOCK", 0, "STREAMS", "s", ">")
    eq(heard(ear, 1)[0][2:], [b"__keyevent@0__:xgroup-createconsumer", b"s"])
    r.call("CONFIG", "SET", "notify-keyspace-events", "")


main(globals(), lambda: Server("--threads", "4", "--enable-debug-command", "yes"))
