"""Scripts that touch only the keys they were given run next to each other, and nobody can tell."""
import random, threading, time

from rig import Server, eq, fails, main, until

MOVE = """local a = tonumber(redis.call('GET', KEYS[1])) local n = tonumber(ARGV[1])
if a < n then return 0 end
redis.call('DECRBY', KEYS[1], n) redis.call('INCRBY', KEYS[2], n) redis.call('INCR', KEYS[3]) return 1"""
# The same for one that nobody can look through.
OTHER = "local function f() end " + MOVE
LOOK = "local t = {} for i, k in ipairs(KEYS) do t[i] = redis.call('GET', k) end return t"
NAMES = ["acct:%d" % i for i in range(12)]


def ran(c): return int(next(l for l in c.call("INFO", "stats").decode().splitlines() if l.startswith("concurrent_scripts:")).split(":")[1])


def test_which_ones():
    with Server("--threads", "1") as s:
        c = s.client()
        c.call("RPUSH", "l", *range(5)); c.call("SET", "n", 1)

        def aside(src, *a):
            """Whether it runs next to others once it is known, and what it answers."""
            first = c.call("EVAL", src, *a); n = ran(c); again = c.call("EVAL", src, *a)
            return ran(c) - n == 1, first, again

        for src, *a in [
            ("return redis.call('GET', KEYS[1])", 1, "n"),
            ("return redis.call('get', KEYS[1])", 2, "n", "m"),
            ("return ARGV[1]", 0, "x"),
            ("if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) else return 0 end", 1, "none", "x"),
            ("return redis.call('MGET', unpack(KEYS))", 2, "n", "m"),
            ("local t = redis.call('TIME') return #t", 0),
            ("local l = redis.call('LRANGE', KEYS[1], 0, -1) return cjson.encode(l)", 1, "l"),
            ("return redis.call('ZADD', KEYS[1], 'nx', 1, 'a')", 1, "z"),
            ("return redis.pcall('GET', KEYS[2])", 1, "n"),
            (LOOK, 3, "n", "m", "n"),
        ]: eq((src, aside(src, *a)[0]), (src, True))
        for src, *a in [
            ("return redis.call('GET', 'n')", 1, "n"),
            ("return redis.call('GET', ARGV[1])", 1, "n", "n"),
            ("return redis.call(ARGV[1], KEYS[1])", 1, "n", "GET"),
            ("return redis.call('MSET', KEYS[1], 1, 'other', 2)", 1, "n"),
            ("return redis.call('MSET', unpack(KEYS))", 2, "n", "m"),
            ("return redis.call('RENAME', KEYS[1], ARGV[1])", 1, "n", "n"),
            ("return redis.call('KEYS', KEYS[1])", 1, "*"),
            ("return redis.call('DBSIZE')", 0),
            ("return redis.call('SORT', KEYS[1], 'BY', 'nosort', 'GET', 'n*')", 1, "l"),
            ("return redis.call('BLPOP', KEYS[1], 0)", 1, "l"),
            ("return redis.call('SELECT', 1)", 0),
            ("local n = 0 while n < 10 do n = n + 1 end return n", 0),
            ("local function f() return 1 end return f()", 0),
            ("local n = 0 repeat n = n + 1 until n > 3 return n", 0),
            ("for i = 1, 3 do for j = 1, 3 do redis.call('GET', KEYS[1]) end end return 1", 1, "n"),
            ("return redis.call('PUBLISH', KEYS[1], 'x')", 1, "n"),
            ("return redis.call('SCAN', 0)", 0),
            ("return pcall(redis.call, 'GET', KEYS[1])", 1, "n"),
            ("return string.rep('x', 10)", 0),
            ("return string.gsub('abc', 'b', 'c')", 0),
        ]: eq((src, aside(src, *a)[0]), (src, False))
        # One with very many arguments could take long.
        eq(aside(LOOK, 990, *["n"] * 990)[0], True)
        eq(aside(LOOK, 1100, *["n"] * 1100)[0], False)
        # By name, read-only, and inside a transaction, where everything is held already.
        c.call("SET", "n", 1)
        sha = c.call("SCRIPT", "LOAD", "return redis.call('INCR', KEYS[1])").decode()
        c.call("EVALSHA", sha, 1, "n"); n = ran(c)
        c.call("EVALSHA", sha.upper(), 1, "n"); eq(ran(c), n + 1)
        fails(c.call("EVALSHA_RO", sha, 1, "n"), "ERR Write commands are not allowed from read-only scripts"); eq(ran(c), n + 2)
        c.call("MULTI"); c.call("EVALSHA", sha, 1, "n"); c.call("INCR", "n"); r = c.call("EXEC"); eq(r[1], r[0] + 1); eq(ran(c), n + 2)
        c.call("SCRIPT", "FLUSH")
        fails(c.call("EVALSHA", sha, 1, "n"), "NOSCRIPT")
        # What goes wrong is said as always.
        for _ in range(2):
            fails(c.call("EVAL", "return redis.call('GET', KEYS[2])", 1, "n"), "ERR")
            fails(c.call("EVAL", "return redis.call('LPUSH', KEYS[1], 1)", 1, "n"), "WRONGTYPE Operation against a key holding the wrong kind of value script: ")
            fails(c.call("EVAL", "return redis.call('GET', KEYS[1], 1)", 1, "n"), "ERR Wrong number of args")


def bank(c, *more): c.call("MSET", *(x for n in NAMES for x in (n, 1000)), "done", 0, *more)


def total(r): return sum(map(int, r))


def crowd(s, seconds, whole):
    """Some move money, some look; what there is in total never changes."""
    stop, moved, wrong = time.time() + seconds, [0] * 6, []

    def move(i):
        r, c = random.Random(i), s.conn()
        while time.time() < stop and not wrong:
            a, b = r.sample(NAMES, 2)
            x = c.call("EVAL", MOVE if i % 3 else OTHER, 3, a, b, "done", r.randint(1, 400))
            if x not in (0, 1): wrong.append(x)
            else: moved[i] += x

    def look(i):
        c = s.conn(); n = 0
        while time.time() < stop and not wrong:
            n += 1
            if n % 3 == 0: r = c.call("EVAL_RO", LOOK, len(NAMES), *NAMES)
            elif n % 3 == 1: c.call("MULTI"); [c.call("GET", k) for k in NAMES]; r = c.call("EXEC")
            else: r = c.call("MGET", *NAMES)
            if not isinstance(r, list) or total(r) != whole: wrong.append(r)

    ts = [threading.Thread(target=f, args=(i,)) for f, k in ((move, 6), (look, 3)) for i in range(k)]
    for t in ts: t.start()
    for t in ts: t.join()
    eq(wrong[:1], [])
    return sum(moved)


def test_nobody_sees_one_half_done():
    with Server("--threads", "4") as s:
        c = s.client(); bank(c)
        n = crowd(s, 4, 12000)
        eq(int(c.call("GET", "done")), n)
        assert n > 100 and ran(c) > 100, (n, ran(c))


def test_nor_after_a_crash_or_on_a_replica():
    s = Server("--threads", "4", "--appendfsync", "always")
    with s, Server("--threads", "2", "--replicaof", "127.0.0.1", str(s.port)) as two:
        c = s.client(); bank(c)
        d = two.client(); until(lambda: d.call("GET", "acct:11") == b"1000")
        seen, stop = [], []

        def watch():
            e = two.conn()
            while not stop: seen.append(total(e.call("MGET", *NAMES)))

        t = threading.Thread(target=watch); t.start()
        try: crowd(s, 2, 12000)
        finally: stop.append(1); t.join()
        eq(set(seen), {12000})
        until(lambda: d.call("GET", "done") == c.call("GET", "done"))
        eq(d.call("MGET", *NAMES), c.call("MGET", *NAMES))

        def pour():
            try:
                e, r = s.conn(), random.Random()
                while True: e.call("EVAL", MOVE, 3, *r.sample(NAMES, 2), "done", 7)
            except (OSError, ConnectionError): pass

        ts = [threading.Thread(target=pour) for _ in range(4)]
        for t in ts: t.start()
        time.sleep(0.7); s.kill()
        for t in ts: t.join()
        s.start(); c = s.client()
        eq(total(c.call("MGET", *NAMES)), 12000)


def test_those_who_wait_hear_of_it():
    """A push inside such a script wakes who is blocked, notifications and invalidations go out."""
    with Server("--threads", "2", "--notify-keyspace-events", "KA") as s:
        c = s.client(); push = "return redis.call('RPUSH', KEYS[1], ARGV[1])"
        for i in range(4):
            b = s.conn(); b.send("BLPOP", "q", 5); until(lambda: b"blocked_clients:1" in c.call("INFO", "clients"))
            eq(c.call("EVAL", push, 1, "q", i), 1); eq(b.read(), [b"q", b"%d" % i]); b.close()
        t = s.conn(resp3=True); t.call("CLIENT", "TRACKING", "ON")
        t.call("GET", "k"); c.call("EVAL", "return redis.call('SET', KEYS[1], 1)", 1, "k"); eq(t.read()[0], b"invalidate")
        t.call("GET", "k"); c.call("EVAL", "return redis.call('SET', KEYS[1], 1)", 1, "k"); eq(t.read()[0], b"invalidate")
        c.call("WATCH", "k"); s.client().call("EVAL", "return redis.call('SET', KEYS[1], 1)", 1, "k"); c.call("MULTI"); c.call("PING"); eq(c.call("EXEC"), None)


def test_next_to_a_long_one():
    """One that holds everything still stops everybody, also those who would only need their keys."""
    with Server("--threads", "2", "--busy-reply-threshold", "200") as s:
        c, d = s.client(), s.client(); inc = "return redis.call('INCR', KEYS[1])"
        for x in (c, d): x.call("EVAL", inc, 1, "n"); x.call("EVAL", inc, 1, "n")
        c.send("EVAL", "while true do end", 0); time.sleep(0.05)
        t = time.time(); fails(d.call("EVAL", inc, 1, "n"), "BUSY"); assert time.time() - t < 2
        eq(d.call("SCRIPT", "KILL"), "OK"); fails(c.read(), "ERR")
        eq(d.call("EVAL", inc, 1, "n"), 5)
        fails(d.call("SCRIPT", "KILL"), "NOTBUSY")


if __name__ == "__main__":
    main(globals())
