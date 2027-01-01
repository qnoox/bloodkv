#!/usr/bin/env python3
"""How the server treats its clients and itself: large replies, limits, slow scripts, restarts. Everything here
runs twice, once with io_uring and once with plain polling."""
import itertools, json, math, os, random, re, shutil, signal, socket, subprocess, sys, threading, time, urllib.request
import rig
from rig import Err, eq, fails, main, until

DRIVER = ["--io-uring", "yes"]


def Server(*args, **kw):
    return rig.Server(*DRIVER, *args, **kw)


def resp(*args):
    return b"*%d\r\n" % len(args) + b"".join(b"$%d\r\n%s\r\n" % (len(a), a) for a in (x if isinstance(x, bytes) else str(x).encode() for x in args))


def fill(c, n, size):
    """Gives the server something to write down."""
    eq(c.call("eval", "local v = string.rep('x', tonumber(ARGV[2])) for i = 1, tonumber(ARGV[1]) do redis.call('set', 'key:' .. i, v) end return redis.call('dbsize')", 0, n, size), n)


def both(f):
    """The same test with both ways to wait for the network."""
    def ring(): DRIVER[1] = "yes"; f()
    def poll(): DRIVER[1] = "no"; f()
    names = f.__globals__
    names[f.__name__ + "_ring"], names[f.__name__ + "_poll"] = ring, poll
    return None


def test_driver_in_use():
    for want, name in (("yes", b"io_uring"), ("no", b"poll")):
        with rig.Server("--io-uring", want) as s:
            seen = s.client().call("info", "server")
            assert b"multiplexing_api:" + name in seen or want == "yes", seen


@both
def test_large_replies_arrive_whole():
    with Server() as s:
        c = s.client()
        big = os.urandom(1 << 20) * 30
        eq(c.call("set", "big", big), "OK")
        for wait in (0, 0.3):
            r = socket.create_connection(("127.0.0.1", s.port), 20)
            r.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 20000)
            r.sendall(resp("get", "big") + resp("ping") + resp("get", "big") + resp("echo", "end"))
            time.sleep(wait)
            want = b"$%d\r\n%s\r\n" % (len(big), big)
            want = want + b"+PONG\r\n" + want + b"$3\r\nend\r\n"
            got = bytearray()
            while len(got) < len(want):
                x = r.recv(1 << 20)
                assert x, "closed after %d of %d bytes" % (len(got), len(want))
                got += x
            assert bytes(got) == want, "the bytes differ"


@both
def test_commands_in_any_pieces():
    with Server() as s:
        msg = resp("set", "k", "a\r\nb") + b"PING\r\n" + resp("get", "k") + resp("mget", "k", "none")
        want = b"+OK\r\n+PONG\r\n$4\r\na\r\nb\r\n*2\r\n$4\r\na\r\nb\r\n$-1\r\n"
        r = socket.create_connection(("127.0.0.1", s.port), 5)
        r.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for i in range(1, len(msg)):
            r.sendall(msg[:i]); time.sleep(0.0005); r.sendall(msg[i:])
            got = b""
            while len(got) < len(want): got += r.recv(1000)
            eq(got, want)


@both
def test_many_clients_and_pipelines():
    with Server() as s:
        bad = []
        def go(k):
            try:
                r = socket.create_connection(("127.0.0.1", s.port), 20)
                f = r.makefile("rb")
                for n in range(40):
                    r.sendall(b"".join(resp("incr", "all") + resp("append", "l%d" % k, "x") for _ in range(100)))
                    for _ in range(200):
                        if not f.readline().startswith(b":"): bad.append(k)
            except Exception as e: bad.append(e)
        ts = [threading.Thread(target=go, args=(k,)) for k in range(50)]
        [t.start() for t in ts]; [t.join() for t in ts]
        eq(bad, [])
        c = s.client()
        eq(c.call("get", "all"), b"200000")
        eq({c.call("strlen", "l%d" % k) for k in range(50)}, {4000})
        until(lambda: b"connected_clients:1\r" in c.call("info", "clients"))


@both
def test_strangers_get_little():
    with Server("--requirepass", "pw") as s:
        def ask(data):
            r = socket.create_connection(("127.0.0.1", s.port), 5)
            got = b""
            try:
                try: r.sendall(data)
                except BrokenPipeError: return got, True  # shown the door before the end of the sentence
                while True:
                    x = r.recv(1000)
                    if not x: return got, True
                    got += x
                    if len(got) > 4: r.settimeout(0.3)
            except socket.timeout: return got, False
            except ConnectionResetError: return got, True
        got, closed = ask(resp("get", "a"))
        assert got.startswith(b"-NOAUTH") and not closed, got
        got, closed = ask(b"*100\r\n")
        assert b"unauthenticated multibulk length" in got and closed, got
        got, closed = ask(b"*2\r\n$3\r\nget\r\n$1000000\r\n")
        assert b"unauthenticated bulk length" in got and closed, got
        got, closed = ask(resp("ping") * 100000)
        assert closed, "a stranger was allowed to pile up replies"
        eq(s.client("pw").call("ping"), "PONG")


@both
def test_slow_scripts_hold_nobody_up():
    with Server("--busy-reply-threshold", "200") as s:
        a, b, c = s.client(), s.client(), s.client()
        a.send("eval", "while true do end", "0")
        until(lambda: isinstance(b.call("get", "x"), Err))
        fails(b.call("get", "x"), "BUSY")
        w = rig.Conn(s.port)  # a new client is still let in
        fails(w.call("set", "x", "1"), "BUSY")
        eq(b.call("script", "kill"), "OK")
        fails(a.read(), "ERR")
        eq(b.call("set", "x", "1"), "OK")
        # Once it has written, only ending the server helps.
        a.send("eval", "redis.call('set', 'y', '1'); while true do end", "0")
        until(lambda: isinstance(b.call("get", "x"), Err))
        fails(b.call("script", "kill"), "UNKILLABLE")
        b.send("shutdown", "nosave")
        s.p.wait(10)
        s.start()
        eq(s.client().call("ping"), "PONG")


@both
def test_scripts_among_everything():
    """Scripts, plain commands, blocked clients, watchers and people who leave, on every reactor at once."""
    with Server("--busy-reply-threshold", "20") as s:
        end, bad = time.time() + 2.5, []
        def go(k):
            r = random.Random(k)
            c, asked = s.client(), 0
            try:
                while time.time() < end:
                    n = r.randrange(9)
                    c.s.settimeout(5)
                    if n == 0: x = c.call("eval", "local t = 0 for i = 1, tonumber(ARGV[1]) do t = t + i end return redis.call('incr', 'n')", 0, r.choice((1, 1000, 1000000)))
                    elif n == 1:
                        c.call("multi"); c.call("eval", "return redis.call('incr', 'n')", 0); c.call("incr", "n"); x = c.call("exec")
                    elif n == 2: c.call("watch", "n"); c.close(); c = s.client()
                    elif n == 3: c.send("blpop", "never", 0); c.close(); c = s.client()
                    elif n == 4: c.send("eval", "return 1", 0); c.close(); c = s.client()
                    elif n == 5: x = c.call("script", "kill")
                    elif n == 6: x = c.call("blpop", "none", 0.01)
                    else: x = c.call("set", "k%d" % r.randrange(100), "v")
                    asked += 1
                if asked < 20: bad.append("only %d answers" % asked)
            except Exception as e: bad.append((k, n, repr(e)))
        ts = [threading.Thread(target=go, args=(k,)) for k in range(24)]
        [t.start() for t in ts]; [t.join() for t in ts]
        eq(bad, [])
        until(lambda: b"connected_clients:1\r" in s.client().call("info", "clients") or b"connected_clients:2\r" in s.client().call("info", "clients"))
        assert b"blocked_clients:0\r" in s.client().call("info", "clients")


@both
def test_readers_that_do_not_read():
    with Server("--client-output-buffer-limit", "normal 5mb 0 0") as s:
        c = s.client()
        c.call("set", "big", "x" * 1_000_000)
        r = socket.create_connection(("127.0.0.1", s.port), 5)
        r.sendall(resp("get", "big") * 40)
        until(lambda: b"client_output_buffer_limit_disconnections:1" in c.call("info", "stats"))
        c.call("config", "set", "client-output-buffer-limit", "normal 0 0 0 pubsub 1mb 0 0")
        sub = s.client(); sub.call("subscribe", "ch")
        for _ in range(60): c.call("publish", "ch", "x" * 100_000)
        until(lambda: c.call("pubsub", "numsub", "ch") == [b"ch", 0])


@both
def test_the_list_says_why_somebody_goes():
    """What a client is owed can be seen until it is cut off for it, and is not wiped a moment before."""
    with Server("--client-output-buffer-limit", "pubsub 1mb 0 0") as s:
        c, tops = s.client(), []
        for _ in range(8):
            sub = s.client(); sub.call("subscribe", "ch"); last = top = 0
            while m := re.search(rb"omem=(\d+)[^\n]* cmd=subscribe", c.call("client", "list")): last = int(m[1]); top = max(top, last); c.call("publish", "ch", "x" * 10_000)
            assert top < 500_000 or last > top - 100_000, (last, top) # on a busy machine many may come at once, and nothing is seen at all
            tops.append(top)
        assert max(tops) > 500_000, tops


@both
def test_memory_of_all_clients():
    with Server("--maxmemory-clients", "3mb") as s:
        c = s.client()
        c.call("client", "no-evict", "on")
        c.call("set", "big", "x" * 500_000)
        rs = [socket.create_connection(("127.0.0.1", s.port), 5) for _ in range(20)]
        for r in rs: r.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 5000); r.sendall(resp("get", "big") * 5)
        until(lambda: int(c.call("info", "stats").split(b"evicted_clients:")[1].split(b"\r")[0]) > 0)
        eq(c.call("ping"), "PONG")


@both
def test_what_was_answered_survives():
    for sync, how in (("always", "kill"), ("everysec", "stop"), ("no", "stop")):
        s = Server("--appendfsync", sync)
        c = s.client()
        for i in range(3000): c.call("rpush", "l", i)
        c.call("json.set", "d", "$", '{"a":[1,{"b":null}]}')
        for i in range(300): c.call("vadd", "v", "values", 2, math.cos(i / 100), math.sin(i / 100), "e%d" % i, "noquant")
        c.call("hset", "h", "f", "v"); c.call("hpexpire", "h", 1_000_000, "fields", 1, "f")
        c.call("function", "load", "#!lua name=lib\nredis.register_function('f', function() return 7 end)")
        getattr(s, how)()
        for _ in range(2):  # from the log, then once more from the snapshot
            s.start()
            c = s.client()
            eq(c.call("llen", "l"), 3000)
            eq(c.call("json.get", "d"), b'{"a":[1,{"b":null}]}')
            eq(c.call("vcard", "v"), 300)
            eq(c.call("vsim", "v", "values", 2, math.cos(2.99), math.sin(2.99), "count", 1), [b"e299"])
            assert c.call("hpttl", "h", "fields", 1, "f")[0] > 900_000
            eq(c.call("fcall", "f", 0), 7)
            c.call("save")
            s.stop()


@both
def test_renamed_commands():
    with Server("--rename-command", "FLUSHALL", "", "--rename-command", "KEYS", "list-all") as s:
        c = s.client()
        c.call("set", "a", "1")
        fails(c.call("flushall"), "ERR unknown command")
        fails(c.call("keys", "*"), "ERR unknown command")
        eq(c.call("list-all", "*"), [b"a"])


def outside_address():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try: s.connect(("192.0.2.1", 9)); return s.getsockname()[0]  # sends nothing
    except OSError: return None
    finally: s.close()


def test_who_may_reach_it():
    me = outside_address()
    if not me or me.startswith("127."): return
    with Server() as s:  # only this machine, unless told otherwise
        try: socket.create_connection((me, s.port), 1); raise AssertionError("open to the network")
        except OSError: pass
    s = rig.Server("--bind", "0.0.0.0", start=False)
    s.start(wait=False)
    assert s.p.wait(5) != 0, "served the network without a password"
    assert "without a password" in s.output(), s.output()
    with Server("--bind", "0.0.0.0", "--requirepass", "pw", "--enable-debug-command", "local") as s:
        near, far = s.client("pw"), rig.Conn(s.port, host=me)
        eq(far.call("auth", "pw"), "OK")
        assert not isinstance(near.call("debug", "help"), Err)
        for c in (near, far): fails(c.call("config", "set", "dir", "/tmp"), "ERR CONFIG SET failed")
        fails(far.call("debug", "help"), "ERR DEBUG command not allowed")


def test_settings_in_any_form():
    path = os.path.join(rig.tempfile.mkdtemp(prefix="bloodkv-test-"), "a.conf")
    open(path, "w").write("# a comment\nmaxmemory 100mb\nsave 900 1 300 10\nsome-unknown-thing 5\nloglevel 'warning'\n")
    for args, want in (
        ([], {"maxmemory": b"104857600", "save": b"900 1 300 10", "loglevel": b"warning"}),
        (["--maxmemory 700mb"], {"maxmemory": b"734003200"}),
        (["--maxmemory=5mb", "--loglevel=debug"], {"maxmemory": b"5242880", "loglevel": b"debug"}),
        (["loglevel", "verbose", "--maxmemory '700mb'"], {"maxmemory": b"734003200", "loglevel": b"verbose"}),
        (["--save", "--loglevel", "verbose"], {"save": b"", "loglevel": b"verbose"}),
        (["--loglevel", "verbose", "--save"], {"save": b""}),
        (["--save", "", "--loglevel", "verbose"], {"save": b"", "loglevel": b"verbose"}),
        (["--save", "60", "5", "--save", "20", "7"], {"save": b"900 1 300 10 60 5 20 7"}),
        (["--requirepass", ""], {"requirepass": b""}), (["--logfile", "", "--bind", "127.0.0.1", "-::1"], {"logfile": b"", "bind": b"127.0.0.1 -::1"}),
    ):
        s = rig.Server(*args, conf=path)
        try:
            for k, v in want.items(): eq((args, s.client().call("config", "get", k)[1]), (args, v))
        finally: s.stop()
    for args, say in ((["--port"], "port"), (["--nonsense", "1"], "nonsense"), (["--maxmemory", "lots"], "maxmemory"), (["what"], "what"),
                      (["--max-memory", "1"], "did you mean 'maxmemory'?"), (["--unixsocketperm", "9"], "chmod"),
                      # A config file at the end would become part of what stands before it.
                      (["--dir", rig.tempfile.gettempdir(), path], "A config file goes before all settings"), (["--requirepass", "hush", path], "'requirepass' takes one value"), (["--logfile", "a", "b"], "'logfile' takes one value")):
        s = rig.Server(*args, start=False)
        s.start(wait=False)
        assert s.p.wait(5) != 0
        assert say in s.output() and "hush" not in s.output(), (args, s.output())


def said(conf, *args):
    """What a server says at the start about its config file."""
    s = rig.Server(*args, conf=conf)
    try: s.client(); return list(itertools.takewhile(lambda l: not l.startswith("bloodkv "), s.output().splitlines()))
    finally: s.stop()


def refused(conf, *args):
    """What a server says that does not start because of its config file."""
    s = rig.Server(*args, conf=conf, start=False)
    s.start(wait=False)
    eq(s.p.wait(10), 1)
    t = s.output(); assert t.startswith("bloodkv: "), t
    return t[9:].splitlines()


NONE = "there is no setting called '%s'"
EMPTY = "there is nothing after '%s'. To have none, write %s \"\""
DASHES = "a setting has no dashes in a config file. Write %s, then a space and its value"


def test_a_file_with_misspelt_settings():
    """Nothing starts with them, and all are told at once."""
    d = rig.tempfile.mkdtemp(prefix="bloodkv-test-")
    path, more = (os.path.join(d, x) for x in ("a.conf", "more.conf"))
    lines = ["# mine", "maxmmory 100mb", "", "jemalloc-bg-thread yes", "Apendfsync always", "hzz-of-nothing 5", "include " + more, "maxmemory=100mb", "loglevel: warning",
             "jemaloc-bg-thread no", "inclde " + more, "slaveoff 1.2.3.4 5", "[server]", "hash_max_listpack_value 5", "include a b", "--maxmemory=5mb"]
    open(path, "w").write("\n".join(lines) + "\n")
    open(more, "w").write("\nset-max-inset-entries 7\n")
    eq(refused(path), ["%s, line %d%s: %s" % x for x in (
        (path, 2, "", NONE % "maxmmory" + ", did you mean 'maxmemory'?"),
        (path, 5, "", NONE % "apendfsync" + ", did you mean 'appendfsync'?"),
        (path, 6, " does nothing", NONE % "hzz-of-nothing"),
        (more, 2, "", NONE % "set-max-inset-entries" + ", did you mean 'set-max-intset-entries'?"),
        (path, 8, "", "a space has to follow 'maxmemory'"),
        (path, 9, "", "a space has to follow 'loglevel'"),
        (path, 10, "", NONE % "jemaloc-bg-thread" + ", did you mean 'jemalloc-bg-thread'?"),
        (path, 11, "", NONE % "inclde" + ", did you mean 'include'?"),
        (path, 12, "", NONE % "slaveoff" + ", did you mean 'slaveof'?"),
        (path, 13, " does nothing", "it does not begin with the name of a setting"),
        (path, 14, "", NONE % "hash_max_listpack_value" + ", did you mean 'hash-max-listpack-value'?"),
        (path, 15, "", "wrong number of words after 'include'"),
        (path, 16, "", DASHES % "maxmemory"))])


def test_any_misspelt_setting():
    with rig.Server() as s: names = [x.decode() for x in s.client().call("CONFIG", "GET", "*")[::2]]
    path = os.path.join(rig.tempfile.mkdtemp(prefix="bloodkv-test-"), "a.conf")
    def typo(x):
        i, c = random.randrange(len(x)), random.choice("abcdefghijklmnopqrstuvwxyz-")
        return random.choice((x[:i] + x[i + 1:], x[:i] + c + x[i:], x[:i] + c + x[i + 1:], x[:i] + x[i + 1:i + 2] + x[i:i + 1] + x[i + 2:]))
    # Every wrong word has to be there on its own, or one of them could stop the server for all.
    for _ in range(80):
        x = random.choice(names)
        t = typo(x) if len(x) < 9 or random.random() < .5 else typo(typo(x))
        if t in names or len(t) < 2 or t.startswith("--"): continue
        open(path, "w").write(t + " 1\n")
        got = refused(path)
        assert len(got) == 1 and got[0].startswith("%s, line 1: %s, did you mean '" % (path, NONE % t)), (x, t, got)


def test_settings_from_elsewhere():
    """Names that are not close to any may be those of another program or a newer version: these files start."""
    d = rig.tempfile.mkdtemp(prefix="bloodkv-test-")
    path, log = os.path.join(d, "a.conf"), os.path.join(d, "kv.log")
    # KeyDB has these.
    names = """active-client-balancing active-replica allow-rdb-resize-op allow-write-during-load db-s3-object delete-on-evict enable-async-commands enable-async-rehash
        enable-keydb-fastsync enable-motd enable-pro flash-disable-key-cache force-backlog-disk-reserve force-eviction-percent is-flash-enabled loading-process-events-interval-keys
        max-rand-count max-snapshot-slip maxstorage min-clients-per-thread multi-master multi-master-no-forward multithread-load-enabled overload-protect-percent
        prefetch-enabled rdbfuzz-mode repl-backlog-disk-reserve replica-quorum replica-weighting-factor scratch-file-path semi-ordered-set-bucket-size server-thread-affinity
        server-threads soft-shutdown storage-cache-mode storage-flush-period storage-provider storage-provider-options testmode time-thread-priority tls-allowlist
        tls-auditlog-blocklist tls-rotation use-fork version-override""".split()
    for i in range(0, len(names), 20):
        open(path, "w").write("".join(x + " 1\n" for x in names[i:i + 20]))
        eq([x.split(", did you")[0] for x in said(path)], ["%s, line %d does nothing: %s" % (path, n + 1, NONE % x) for n, x in enumerate(names[i:i + 20])])
    # Some have files with dashes.
    open(path, "w").write("--wombat=/x\n--log_dir=/x\n--nologtostderr\n--max_log_size=20\njemalloc-bg-thread yes\n")
    want = ["%s, line %d does nothing: " % (path, i) + NONE % x for i, x in ((1, "--wombat"), (2, "--log_dir"), (3, "--nologtostderr"), (4, "--max_log_size"))]
    got = said(path); eq((got[0], [x.split(", did you")[0] for x in got[1:]]), ("ignoring settings that do nothing here: jemalloc-bg-thread", want))
    # Once more in the log, for those who look there.
    eq(said(path, "--logfile", log), got); eq(rig.dated(log)[:4], got[1:])
    # Some other file altogether.
    open(path, "wb").write(b"\xff\0 \n" * 100_000 + b"a" * 1_000_000)
    eq((len(said(path)), said(path)[-1]), (21, "there are more lines like these"))


def test_a_value_on_a_line_of_its_own():
    """Nobody knows what it is, so nobody gets to read it in the log."""
    path = os.path.join(rig.tempfile.mkdtemp(prefix="bloodkv-test-"), "a.conf")
    lost = "%s, line %d does nothing: there is no setting of this name. A value goes on the same line as its setting"
    for text in ("masteruser \\\nV29tYmF0MTc=\n", "save\nwombat17\n", "wombat17\n"):
        open(path, "w").write(text)
        eq(said(path), [lost % (path, text.count("\n"))])
    for text in ("cluster-announce-hostname\nWombat17\n", "masteruser\n# here\n\nWombat17 and more\n", "masteruser\ndatabase\n"):
        open(path, "w").write(text)
        eq(refused(path), ["%s, line 1: " % path + EMPTY % ((text.split("\n")[0],) * 2), lost % (path, text.count("\n"))])
    open(path, "w").write("masterusr:\nWombat17\nmaxmmory=100mb\nmasteruser\nmaxmmory 5\n")
    eq(refused(path), ["%s, line 1: %s, did you mean 'masteruser'?" % (path, NONE % "masterusr"), lost % (path, 2), "%s, line 3: %s, did you mean 'maxmemory'?" % (path, NONE % "maxmmory"),
                       "%s, line 4: " % path + EMPTY % ("masteruser", "masteruser"), "%s, line 5: there is no setting of this name, did you mean 'maxmemory'?" % path])


def test_a_setting_with_nothing_after_it():
    """As in Redis and Valkey: an error, and an empty value takes quotes. Only `save` may stand alone."""
    d = os.path.realpath(rig.tempfile.mkdtemp(prefix="bloodkv-test-"))
    path = os.path.join(d, "a.conf")
    def typed(*args): p = subprocess.run([rig.BIN, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=10, cwd=d); return p.returncode, p.stdout, p.stderr.decode().strip()
    with rig.Server() as s: table = dict(zip(*[iter(x.decode() for x in s.client().call("CONFIG", "GET", "*"))] * 2))
    # All of them, those of Redis and Valkey that do nothing here, and what else a line may begin with.
    names = sorted({*table, "slaveof", "lua-time-limit", "primaryuser", "syslog-ident", "jemalloc-bg-thread", "search-timeout", "user", "rename-command", "loadmodule"} - {"save", "bind", "latency-tracking-info-percentiles"})
    for i in range(0, len(names), 30):
        part = names[i:i + 30]
        open(path, "w").write("".join(x + " \n" for x in part))
        got = refused(path)
        eq([x.split(". To have none")[0] for x in got], ["%s, line %d: there is no%s after '%s'" % (path, n + 1, " password" if x in ("requirepass", "masterauth", "primaryauth") else "thing", x) for n, x in enumerate(part)])
        # What can be empty says how that is written.
        for x, y in zip(part, got): eq((x, y.endswith("write %s \"\"" % x)), (x, x in table and (table[x] == "" or x in ("dbfilename", "unixsocket", "proc-title-template"))))
    for x in ("port", "maxmemory", "appendonly", "logfile", "DIR", "user", "replicaof", "latency-tracking-info-percentiles"):
        for args in (["--" + x], ["--hz", "20", "--" + x], ["--" + x + " "]):
            code, out, err = typed(*args); eq((args, code, out, err.split(". To have")[0]), (args, 1, b"", "bloodkv: there is nothing after '--%s'" % x.lower()))
    eq(typed("--nonsense")[2], "bloodkv: " + NONE % "nonsense" + ". `bloodkv cli config get '*'` lists them all")
    # With quotes it is a value, and an empty folder is none.
    empty = "logfile pidfile masteruser requirepass http-hosts replicaof notify-keyspace-events latency-tracking-info-percentiles syslog-ident".split()
    typed_in = [y for x in empty[:-1] for y in ("--" + x, "")]
    for text, args, names in (("".join("%s \"\"\n" % x for x in empty), [], empty[:-1]), ("".join("%s ''\n" % x for x in empty), [], empty[:-1]), ("", typed_in, empty[:-1]),
                              ("save\n", [], ["save"]), ("save 60 1\nsave ''\n", [], ["save"]), ("save 60 1\n", ["--save"], ["save"])):
        open(path, "w").write(text)
        s = rig.Server(*args, conf=path)
        try: eq([(x, s.client().call("CONFIG", "GET", x)[1]) for x in names], [(x, b"") for x in names])
        finally: s.stop()
    open(path, "w").write("dir ''\n")
    for args in (["--dir", ""], ["--dir="], [path]): eq((args, *typed(*args)), (args, 1, b"", "bloodkv: dir cannot be '': it takes the name of a folder"))
    eq(sorted(os.listdir(d)), ["a.conf"])


def test_empty_settings_written_by_the_server():
    """`config rewrite` puts quotes there. In older files two settings have nothing after them, and these go on working."""
    d = rig.tempfile.mkdtemp(prefix="bloodkv-test-")
    path, door = os.path.join(d, "a.conf"), [] if rig.WINDOWS else ["--unixsocket", os.path.join(d, "s")]
    open(path, "w").write("# mine\nlatency-tracking-info-percentiles \nbind \n")
    for _ in range(2):
        s = rig.Server(*door, *([] if door else ["--bind", "127.0.0.1"]), conf=path, start=False)
        s.start(wait=False)
        try:
            c = until(lambda: os.path.exists(door[1]) and rig.Conn(door[1]), 10) if door else until(lambda: s.p.poll() is None and "Ready" in s.output() and s.client(), 10)  # noqa: B023
            eq([c.call("CONFIG", "GET", x)[1] for x in ("latency-tracking-info-percentiles", "bind")], [b"", b"" if door else b"127.0.0.1"])
            eq(c.call("CONFIG", "REWRITE"), "OK")
        finally: s.stop()
        t = open(path).read(); assert t.startswith('# mine\nlatency-tracking-info-percentiles ""\n' + ('bind ""\n' if door else "bind 127.0.0.1\n")), t


def test_dashes_in_a_config_file():
    """`--requirepass secret` is how the command line has it. Nothing starts with that in a file."""
    path = os.path.join(rig.tempfile.mkdtemp(prefix="bloodkv-test-"), "a.conf")
    dashes = DASHES
    lines = [("--requirepass Wombat17", dashes % "requirepass"), ("--REQUIREPASS=Wombat17", dashes % "requirepass"), ("--masterauth=Wombat17", dashes % "masterauth"), ("--primaryauth Wombat17", dashes % "primaryauth"), ("--requirepass", dashes % "requirepass"),
             ("--port 7000", dashes % "port"), ("--dir /x", dashes % "dir"), ("--save 60 1", dashes % "save"), ("--include b.conf", dashes % "include"), ("--user a on", dashes % "user"), ("--slaveof 1.2.3.4 5", dashes % "slaveof"), ("--syslog-enabled no", dashes % "syslog-enabled"),
             # Files of other programs have it like this, and nothing in them would count.
             ("--dir=/x", dashes % "dir"), ("--PORT=7000", dashes % "port"), ("--maxmemory=", dashes % "maxmemory"), ("--dir = /x", dashes % "dir"), ("--logfile='/a b'", dashes % "logfile"), ("--include=b.conf", dashes % "include"), ("--syslog-enabled=no", dashes % "syslog-enabled"),
             # As bad as without them.
             ("--maxmmory 5mb", NONE % "--maxmmory" + ", did you mean 'maxmemory'?"), ("--password Wombat17", NONE % "--password" + ", did you mean 'requirepass'?"), ("--maxmmory=5mb", NONE % "--maxmmory" + ", did you mean 'maxmemory'?"),
             ("--tls_cert_file=/x", NONE % "--tls_cert_file" + ", did you mean 'tls-cert-file'?"), ("--password=Wombat17", NONE % "--password" + ", did you mean 'requirepass'?")]
    for line, why in lines:
        open(path, "w").write("port 0\n%s\n" % line); eq((line, refused(path)), (line, ["%s, line 2: " % path + why]))
    open(path, "w").write("".join(x + "\n" for x, _ in lines)); eq(refused(path), ["%s, line %d: " % (path, i + 1) + why for i, (_, why) in enumerate(lines)])
    # These may belong to another program.
    others = ["--wombat 5", "--wombat=5", "--tls_replication", "--nologtostderr"]
    open(path, "w").write("\n".join(others) + "\n")
    eq([x.split(", did you")[0] for x in said(path)], ["%s, line %d does nothing: " % (path, i + 1) + NONE % re.split("[ =]", x)[0] for i, x in enumerate(others)])


def test_a_password_with_spaces():
    """It takes quotes, as in Redis and Valkey."""
    path = os.path.join(rig.tempfile.mkdtemp(prefix="bloodkv-test-"), "a.conf")
    for name in ("requirepass", "masterauth", "masteruser", "primaryauth", "primaryuser"):
        word = "name" if name.endswith("user") else "password"
        for line in ("%s Wombat17 two", "%s 'Wombat17' two", "%s Wombat17 # mine", "%s '' Wombat17"):
            line = line % random.choice((name, name.upper()))
            open(path, "w").write("hz 20\n%s\n" % line)
            eq((line, refused(path)), (line, ["%s, line 2: '%s' takes one %s, and more came. Put quotes around one with spaces. A comment goes on a line of its own" % (path, name, word)]))
        open(path, "w").write("hz 20\n")
        for args in (["--" + name, "Wombat17", "two"], ["--%s Wombat17 two" % name], ["--%s Wombat17" % name, "two"], ["--hz", "30", "--%s 'Wombat17' two" % name]):
            got = refused(path, *args); assert len(got) == 1 and got[0].startswith("'%s' takes one " % name) and "Wombat17" not in got[0], (args, got)
    for line, args in (('requirepass "a b"', []), ("requirepass 'a b'", []), ("", ["--requirepass", "a b"]), ("", ["--requirepass 'a b'"])):
        open(path, "w").write(line + "\n")
        s = rig.Server(*args, conf=path)
        try: fails(s.client().call("GET", "a"), "NOAUTH"); eq(s.client("a b").call("CONFIG", "GET", "requirepass"), [b"requirepass", b"a b"])
        finally: s.stop()
    for lines, args in ((["masterauth 'a b'", 'masteruser "c d"'], []), ([], ["--masterauth", "a b", "--masteruser 'c d'"])):
        open(path, "w").write("\n".join(lines) + "\n")
        s = rig.Server(*args, conf=path)
        try:
            c = s.client(); eq(c.call("CONFIG", "GET", "master*"), [b"masterauth", b"a b", b"masteruser", b"c d"])
            fails(c.call("CONFIG", "SET", "masterauth", "e", "f"), "ERR"); eq(c.call("CONFIG", "SET", "masterauth", "e f", "masteruser", "g h"), "OK")
            eq(c.call("CONFIG", "GET", "master*"), [b"masterauth", b"e f", b"masteruser", b"g h"])
        finally: s.stop()


# A line of a config file, and the word that Redis and Valkey read there.
QUOTED = [(rb'"Br\xc3\xbccke"', "Brücke"), (rb'"\xC3\xA9\xf0\x9f\x98\x80"', "é😀"), ('"é"'.encode(), "é"), ("é".encode(), "é"), ("'é'".encode(), "é"), (rb'"\a\b\n\r\t\"\\\q"', '\a\b\n\r\t"\\q'), (rb'"a\x00b"', "a\0b"),
          # Two digits belong to it, no more and no less.
          (rb'"\x414"', "A4"), (rb'"\x4"', "x4"), (rb'"\x4g"', "x4g"), (rb'"\xg4"', "xg4"), (rb'"\x"', "x"), (rb'"\x+4"', "x+4"), (rb'"\X41"', "X41"), (rb'"\\x41"', "\\x41"), (rb'"\x5cx41"', "\\x41"), (rb'"\x22"', '"'),
          # Nothing of that without quotes or with the others, which have only one thing of their own.
          (rb"\xc3\xa9", r"\xc3\xa9"), (rb"'\xc3\xa9\n'", r"\xc3\xa9\n"), (rb"'it\'s'", "it's"), (rb"'a\' b'", "a' b"), (rb"' \' '", " ' "), (b"' '\t", " "), (b'" a "  \r', " a ")]


def test_words_in_quotes():
    """They are read as Redis reads them."""
    path = os.path.join(rig.tempfile.mkdtemp(prefix="bloodkv-test-"), "a.conf")
    for raw, want in QUOTED:
        open(path, "wb").write(b"masterauth %s\nuser bob on ~* +@all %s\n" % (raw, b">x"))
        s = rig.Server(conf=path)
        try: eq((raw, s.client().call("CONFIG", "GET", "masterauth")[1]), (raw, want.encode()))
        finally: s.stop()
    # As a password, in both places, and on the command line in the form that has quotes there as well.
    for text, args in ((rb'requirepass "\xc3\xa9 1"', []), (b"", ['--requirepass "\\xc3\\xa9 1"'])):
        open(path, "wb").write(text + b'\nuser bob on "~*" +@all ">\\xc3\\xa9 2"\n')
        s = rig.Server(*args, conf=path)
        try:
            c = s.client("é 1"); eq(c.call("ACL", "WHOAMI"), b"default"); eq(c.call("AUTH", "bob", "é 2"), "OK")
            fails(c.call("AUTH", "xc3xa9 1"), "WRONGPASS"); eq(c.call("AUTH", "é 1"), "OK")
            # And back again, for as long as anybody likes.
            for p in ("é 1", "\\xc3\\xa9", "a\0\x01\x7f", "it's \"é\"\\", "\t\r\n\a\b ", "'", "\\"):
                eq(c.call("CONFIG", "SET", "requirepass", p, "masterauth", p), "OK"); eq(c.call("CONFIG", "REWRITE"), "OK")
                s.stop(); s = rig.Server(conf=path)
                fails(s.client().call("PING"), "NOAUTH"); c = s.client(p); eq(c.call("CONFIG", "GET", "masterauth"), [b"masterauth", p.encode()])
                eq(c.call("AUTH", "bob", "é 2"), "OK"); eq(c.call("AUTH", p), "OK")
        finally: s.stop()
    # A setting is text. What is none, and would be another password, stops the start.
    none = "what comes after '%s' is not UTF-8, and nothing else is taken here"
    open(path, "wb").write(b'requirepass "a\\xe9"\nhz 20\nuser bob on ">\\xff"\nsyslog-ident "\\xe9"\nmaxmmory 5\nwombat "\\xe9"\n')
    eq(refused(path), ["%s, line 1: " % path + none % "requirepass", "%s, line 3: " % path + none % "user", "%s, line 5: %s, did you mean 'maxmemory'?" % (path, NONE % "maxmmory"), "%s, line 6 does nothing: " % path + NONE % "wombat"])
    open(path, "w").write("hz 20\n"); eq(refused(path, '--requirepass "a\\xe9"'), [none % "--requirepass"])


def test_quotes_that_redis_would_not_take():
    """These lines do here what they always did."""
    path = os.path.join(rig.tempfile.mkdtemp(prefix="bloodkv-test-"), "a.conf")
    for raw, want in ((b'"abc', b"abc"), (b"'abc", b"abc"), (b"it's", b"it's"), (b'5"', b'5"'), (b'a"b"', b'a"b"'), (b"a'b'c", b"a'b'c"), (rb"'C:\a b" + b"\\'", rb"C:\a b" + b"\\"), (rb"'\\'", rb"\\"), (rb'"\xc3\xa9', b"xc3xa9")):
        open(path, "wb").write(b"masterauth %s\n" % raw)
        s = rig.Server(conf=path)
        try: eq((raw, s.client().call("CONFIG", "GET", "masterauth")[1]), (raw, want))
        finally: s.stop()
    # A rule is written down as it is, so the next start has to read it like this.
    s = rig.Server(conf=path)
    try:
        c = s.client(); eq(c.call("ACL", "SETUSER", "bob", "on", "nopass", "~it's*", '~a"b"', "+@all"), "OK"); eq(c.call("CONFIG", "REWRITE"), "OK")
        was = c.call("ACL", "LIST"); s.stop(); s = rig.Server(conf=path); eq(s.client().call("ACL", "LIST"), was)
    finally: s.stop()


def test_a_password_that_is_missing():
    """`requirepass` alone is a mistake, as for Redis and Valkey. Whoever wants none writes two quotes, as there."""
    path = os.path.join(rig.tempfile.mkdtemp(prefix="bloodkv-test-"), "a.conf")
    gone = "there is no password after '%s'. To have none, write %s \"\""
    for name in ("requirepass", "masterauth", "primaryauth"):
        for line in (name, name + "  ", name.upper() + "\t", "'%s'" % name):
            open(path, "w").write("# mine\n%s\n" % line)
            eq(refused(path), ["%s, line 2: " % path + gone % (name, name)])
        for args in (["--" + name], ["--port", "0", "--" + name], ["--" + name + "="], ["--" + name + "=", "--port", "0"], ["--%s " % name]):
            p = subprocess.run([rig.BIN, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=10, cwd=os.path.dirname(path))
            eq((args, p.returncode, p.stderr.decode().strip()), (args, 1, "bloodkv: " + gone % ("--" + name, "--" + name)))
        # And with the quotes.
        for text, args in (('%s ""' % name, []), ("%s ''" % name, []), ("", ["--" + name, ""]), ("", ["--%s ''" % name]), ("%s one" % name, ["--" + name, ""])):
            open(path, "w").write(text + "\n")
            s = rig.Server(*args, conf=path)
            try: eq(s.client().call("CONFIG", "GET", name), [name.encode(), b""])
            finally: s.stop()
    # A password on the next line is not shown to anybody.
    open(path, "w").write("requirepass\nWombat17\n")
    eq(refused(path), ["%s, line 1: " % path + gone % ("requirepass", "requirepass"), "%s, line 2 does nothing: there is no setting of this name. A value goes on the same line as its setting" % path])
    # One that is taken away while the server runs is written in a way that the next start understands.
    open(path, "w").write("requirepass pw\nmasterauth pw\n")
    for want in (b"pw", b""):
        s = rig.Server(conf=path)
        try:
            c = s.client("pw" if want else None)
            eq([c.call("CONFIG", "GET", x)[1] for x in ("requirepass", "masterauth")], [want, want])
            eq([c.call("CONFIG", "SET", "requirepass", "", "masterauth", ""), c.call("CONFIG", "REWRITE")], ["OK", "OK"])
        finally: s.stop()
    assert 'requirepass ""\n' in open(path).read(), open(path).read()


def test_other_words_for_a_password():
    """The setting is called requirepass. Nothing starts when somebody tried to set a password and called it something else."""
    path = os.path.join(rig.tempfile.mkdtemp(prefix="bloodkv-test-"), "a.conf")
    for name in ("password", "pass", "auth", "passwd", "requirepassword", "require-password", "require_password"):
        want = NONE % name + ", did you mean 'requirepass'?"
        for line in (name + " Wombat17", name.upper() + " 'Wombat17'", name + "=Wombat17", name + ": Wombat17", name):
            open(path, "w").write("port 0\n%s\n" % line)
            eq(refused(path), ["%s, line 2: " % path + want])
        open(path, "w").write("port 0\n")
        for args in (["--" + name, "Wombat17"], ["--%s=Wombat17" % name], ["--%s Wombat17" % name.upper()]): eq(refused(path, *args), [want])
    # No others, and none where it may be a value.
    others = ["authors 5", "password-file /x", "auth-mode 5", "passwords 5", "pass-through yes"]
    open(path, "w").write("\n".join(others) + "\n")
    eq([x.split(", did you")[0] for x in said(path)], ["%s, line %d does nothing: " % (path, i + 1) + NONE % x.split()[0] for i, x in enumerate(others)])
    open(path, "w").write("masteruser\npassword\n")
    eq(refused(path), ["%s, line 1: " % path + EMPTY % ("masteruser", "masteruser"), "%s, line 2 does nothing: there is no setting of this name. A value goes on the same line as its setting" % path])


def test_a_config_file_by_name():
    """`--config FILE` may stand anywhere, as behind `--bind 0.0.0.0 --dir /data`, which is how the image for Docker begins."""
    d = os.path.realpath(rig.tempfile.mkdtemp(prefix="bloodkv-test-"))
    path, other = os.path.join(d, "a.conf"), os.path.join(d, "b.conf")
    def write(): open(path, "w").write("# mine\nmaxmemory 100mb\nrequirepass pw\ndir %s\nbind 127.0.0.9\nhz 20\n" % os.path.join(d, "nowhere").replace("\\", "/"))
    for before, after in (([], []), (["--bind", "0.0.0.0"], []), (["--maxmemory", "5mb"], ["--hz", "30"]), ([], ["--maxmemory", "5mb"])):
        for how in (["--config", path], ["--config=" + path], ["--config '%s'" % path]):
            write()
            s = rig.Server("--bind", "127.0.0.1", *before, *how, *after)  # and then --port and --dir
            try:
                c, small = s.client("pw"), "5mb" in before + after
                get = lambda x: c.call("CONFIG", "GET", x)[1]  # noqa: B023
                # The command line wins, whatever stands first.
                eq([get(x) for x in ("maxmemory", "hz", "bind")], [b"5242880" if small else b"104857600", b"30" if "30" in after else b"20", b"0.0.0.0" if before[:1] == ["--bind"] else b"127.0.0.1"])
                assert os.path.samefile(get("dir").decode(), s.dir) and not os.path.exists(os.path.join(d, "nowhere"))
                eq([c.call("CONFIG", "SET", "maxmemory", "7mb"), c.call("CONFIG", "REWRITE")], ["OK", "OK"])
            finally: s.stop()
            t = open(path).read(); assert t.startswith("# mine\nmaxmemory 7340032\nrequirepass pw\n"), t
    # The same rule as for a file that comes first.
    write(); got = []
    for conf, how in ((path, []), (None, ["--config", path])):
        s = rig.Server("--hz", "30", "--bind", "127.0.0.1", *how, conf=conf)
        try: x = s.client("pw").call("CONFIG", "GET", "*"); got.append({k: v for k, v in zip(x[::2], x[1::2]) if k not in (b"port", b"dir")})
        finally: s.stop()
    eq(*got)
    # A Sentinel keeps what it finds out in there.
    open(other, "w").write("sentinel monitor one 127.0.0.1 1 2\n")
    s = rig.Server("--sentinel", "--config", other)
    try: until(lambda: b"sentinel myid" in open(other, "rb").read(), 5)
    finally: s.stop()
    write(); open(other, "w").write("maxmmory 5\n")
    two = "there are two config files, %s and %s. Take one of them, and let it include the other"
    for args, want in ((["--config"], "--config needs a file after it, like --config bloodkv.conf"), (["--config", "--port", "0"], "--config needs a file after it, like --config bloodkv.conf"),
                       (["--config="], "--config needs a file after it, like --config bloodkv.conf"), (["--config", ""], "--config needs a file after it, like --config bloodkv.conf"),
                       (["--config", path, other], "--config takes one file, and more came. Put quotes around a name with spaces"), (["--config", path, "--config", other], two % (path, other)), ([path, "--config", other], two % (path, other)),
                       (["--config", d + "/none.conf"], d + "/none.conf: No such file or directory"), (["--config", other], "%s, line 1: " % other + NONE % "maxmmory" + ", did you mean 'maxmemory'?"),
                       (["--bind", "0.0.0.0", "--dir", d, path], "'dir' takes one value, and more came. Put quotes around one with spaces. A config file goes before all settings, or after --config: bloodkv --dir ... --config FILE")):
        p = subprocess.run([rig.BIN, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=10, cwd=d)
        eq((args, p.returncode, p.stdout, p.stderr.decode().strip()), (args, 1, b"", "bloodkv: " + want))


def test_files_of_others():
    """What Redis and Valkey know is never called a mistake."""
    d = rig.tempfile.mkdtemp(prefix="bloodkv-test-")
    path = os.path.join(d, "a.conf")
    open(path, "w").write("slaveof no one\nlist-max-ziplist-value 64\nsearch-timeout 5\nsupervised no\nbio_cpulist 1\ngopher-enabled no\nactiverehashing yes\n")
    eq(said(path), ["ignoring settings that do nothing here: list-max-ziplist-value search-timeout supervised bio_cpulist gopher-enabled"])
    real = os.environ.get("REFERENCE") or shutil.which("valkey-server") or shutil.which("redis-server")
    if not real: print("left out: neither valkey-server nor redis-server found"); return
    port = rig.free_port()
    p = subprocess.Popen([real, "--port", str(port), "--dir", d, "--save", ""], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    def reach():
        try: return rig.Conn(port)
        except OSError: return None
    try:
        c = until(reach)
        got = c.call("CONFIG", "GET", "*")[::2]
        assert len(got) > 150, got
        ours = rig.Server("--maxmemory", "0")
        try: rest = [x for x in got if ours.client().call("CONFIG", "GET", x) == []]
        finally: ours.stop()
        open(path, "wb").write(b"".join(b"%s 1\n" % x for x in rest))
        eq(said(path), ["ignoring settings that do nothing here: " + b" ".join(rest).decode()])
    finally: p.terminate(); p.wait()


@both
def test_a_socket_in_the_file_system():
    at = os.path.join(rig.tempfile.mkdtemp(prefix="bloodkv-test-"), "kv.sock")
    if rig.WINDOWS:
        s = Server("--unixsocket", at, start=False); s.start(wait=False)
        assert s.p.wait(5) == 1 and "no Unix sockets on Windows" in s.output(), s.output()
        return
    s = Server("--unixsocket", at, "--unixsocketperm", "770")
    eq(os.stat(at).st_mode & 0o777, 0o770)
    c = rig.Conn(at)
    eq(c.many([("set", "k", "x" * 500_000), ("get", "k"), ("dbsize",)]), ["OK", b"x" * 500_000, 1])
    assert b"addr=%s:0 " % at.encode() in c.call("client", "info")
    eq(s.client().call("get", "k"), b"x" * 500_000)
    cli = [rig.BIN, "cli", "-s", at, "dbsize"]
    eq(rig.subprocess.run(cli, capture_output=True).stdout, b"1\n")
    t = rig.Server("--unixsocket", at, start=False)
    t.start(wait=False)
    try: assert t.p.wait(5) != 0 and "another server" in t.output(), t.output()
    except rig.subprocess.TimeoutExpired: raise AssertionError("a second server on the same socket goes on:\n" + t.output())
    eq(rig.Conn(at).call("get", "k"), b"x" * 500_000)  # it still belongs to the first one
    s.kill()
    assert os.path.exists(at)
    s.start(); eq(rig.Conn(at).call("ping"), "PONG")  # in place of the one left behind
    eq(s.stop(), 0)
    assert not os.path.exists(at)
    assert b"cannot reach" in rig.subprocess.run(cli, capture_output=True).stderr
    s.port = 0; s.start(wait=False)  # and without any port
    rig.until(lambda: os.path.exists(at)); eq(rig.Conn(at).call("get", "k"), b"x" * 500_000)
    s.stop()
    at = os.path.join(os.path.dirname(at), "s" * (103 if sys.platform == "darwin" else 107))[:103 if sys.platform == "darwin" else 107]  # as long as the system allows
    s = Server("--unixsocket", at); eq((rig.Conn(at).call("ping"), os.stat(at).st_mode & 0o777), ("PONG", 0o700)); s.stop()
    eq(s.stop(), 0)


def test_the_newer_internet_protocol():
    try: rig.socket.create_server(("::1", 0), family=rig.socket.AF_INET6).close()
    except OSError: return  # this machine has none
    with Server("--bind", "127.0.0.1 ::1") as s:
        c = rig.Conn(s.port, host="::1")
        assert re.search(rb" addr=\[::1\]:\d+ laddr=\[::1\]:%d " % s.port, c.call("client", "info")), c.call("client", "info")
        eq(rig.subprocess.run([rig.BIN, "cli", "-h", "::1", "-p", str(s.port), "ping"], capture_output=True).stdout, b"PONG\n")


def test_a_log_file_goes_on():
    """After a restart, when several servers write to it, and when somebody has put it away, as logrotate does. Nothing in it gets lost."""
    d, since = os.path.realpath(rig.tempfile.mkdtemp(prefix="bloodkv-test-")), time.time() - 0.001
    log = os.path.join(d, "kv.log")
    def told(path):
        """Who started, by its port, and who was ready and left."""
        return [int(x.split("port ")[1].split(",")[0]) if x.endswith("Server initialized") else x.split()[-1] for x in rig.dated(path, since)]
    a = rig.Server("--logfile", log); eq(a.stop(), 0); first = open(log).read()
    eq(told(log), [a.port, "connections", "bye..."])
    a.start(); b = rig.Server("--logfile", log)
    # The first writes again after the second has: each has to see where the end is by now.
    eq((a.stop(), b.stop()), (0, 0)); both = open(log).read()
    assert both.startswith(first), (first, both)
    eq(told(log), [a.port, "connections", "bye...", a.port, "connections", b.port, "connections", "bye...", "bye..."])
    a.start(); os.rename(log, log + ".1"); until(lambda: os.path.exists(log), 10); eq(a.stop(), 0)
    assert open(log + ".1").read().startswith(both)
    eq((told(log + ".1")[9:], told(log)), ([a.port, "connections"], ["bye..."]))
    a.start(); eq(a.stop(), 0)
    eq(told(log), ["bye...", a.port, "connections", "bye..."])
    shutil.rmtree(d)


def test_files_are_private():
    if rig.WINDOWS: return  # there a file belongs to whom the folder belongs to
    with Server("--appendfsync", "always") as s:
        s.client().call("set", "a", 1)
        for f in os.listdir(s.dir):
            if f != "stderr.txt": eq((f, os.stat(os.path.join(s.dir, f)).st_mode & 0o077), (f, 0))
        soft = [l.split()[3] for l in open("/proc/%d/limits" % s.p.pid) if l.startswith("Max open files")] if os.path.exists("/proc/self/limits") else ["99999"]
        assert int(soft[0]) >= 10_000 or "files may be open" in s.output()


@both
def test_clients_come_and_go_until_the_server_stops():
    """Everybody gets an answer until it stops, none of the connections stays open, and nothing that was confirmed is lost."""
    first, said, wrong, stopping = Server("--threads", "2", "--appendonly", "yes"), [0], [], threading.Event()
    # Under wine these would be the files of wine.
    def files(): return len(os.listdir("/proc/%d/fd" % first.p.pid)) if os.path.isdir("/proc/self/fd") and not rig.WINDOWS else 0
    def come_and_go(s, times):
        for _ in range(times):
            try:
                with socket.create_connection(("127.0.0.1", s.port), 5) as c:
                    c.sendall(b"INCR n\r\n")
                    d = c.recv(100)
                    if d.startswith(b":"): said.append(int(d[1:])); continue
            except OSError as e: d = e
            if not stopping.wait(1): wrong.append(d)
            return
    def crowd(s, times): all = [threading.Thread(target=come_and_go, args=(s, times)) for _ in range(8)]; [t.start() for t in all]; return all
    c = first.client()
    eq(c.call("PING"), "PONG")
    # By the second half every thread has started and has its own files.
    for t in crowd(first, 125): t.join()
    time.sleep(0.5); before = files()
    for t in crowd(first, 125): t.join()
    until(lambda: files() <= before, 10)
    eq((wrong, max(said)), ([], 2000))
    eq(first.stop(), 0)
    for _ in range(8):
        # They keep coming while it stops.
        s = Server("--threads", "2", "--appendonly", "yes", dir=first.dir)
        assert int(s.client().call("GET", "n")) >= max(said), "changes are lost"
        stopping.clear()
        all, many = crowd(s, 1 << 30), len(said)
        until(lambda: len(said) > many + 200, 20)
        stopping.set()
        eq(s.stop(), 0)
        for t in all: t.join()
        eq(wrong, [])


@both
def test_a_script_is_all_or_nothing():
    """Scripts change keys in several shards, some never announced, while snapshots are taken and the server is killed."""
    s = Server("--appendfsync", "always"); done = [0] * 6
    script = "for _, k in ipairs({'a', 'b', KEYS[1], 'd', 'e'}) do redis.call('incr', k) end redis.call('rpush', 'l', ARGV[1]) return redis.call('incr', 'f')"

    def run(i):
        try:
            c = s.conn()
            while True: c.call("eval", script, 1, "c", i); done[i] += 1
        except (OSError, ConnectionError): pass

    for _ in range(3):
        ts = [threading.Thread(target=run, args=(i,)) for i in range(5)]
        for t in ts: t.start()
        c = s.client()
        for _ in range(6): c.call("bgrewriteaof"); time.sleep(0.05)
        s.kill()
        for t in ts: t.join()
        s.start(); c = s.client()
        got = c.call("mget", *"abcdef") + [b"%d" % c.call("llen", "l")]
        eq(len(set(got)), 1)
        assert sum(done) <= int(got[0]) <= sum(done) + 5 * 3, (done, got)
    s.stop()


def test_whether_a_snapshot_is_being_made_is_told_right():
    """Whoever waits as INFO says, or for the answer to SAVE, can ask for the next one at once."""
    def busy(c):
        t = c.call("info", "persistence").decode()
        return "rdb_bgsave_in_progress:1" in t, "aof_rewrite_in_progress:1" in t

    with Server("--appendonly", "no", "--save", "") as s:
        c = s.client()
        fill(c, 100_000, 100)
        for i in range(150):
            word = ("bgsave", "bgrewriteaof")[i % 2]
            c.call(word)
            if i < 10: eq(busy(c), (True, word == "bgrewriteaof"))
            while any(busy(c)): time.sleep(0.0002)
            if i == 10: c.call("flushall"); c.call("set", "a", 1)
            eq((c.call("save"), c.call("save")), ("OK", "OK"))


def test_the_log_is_switched_on_later():
    """What was there before is in no log. It counts as safe once a snapshot of it is done, and until then the files from before do."""
    def fill(c, n):
        for i in range(n): c.call("MSET", *sum(([f"{i}:{j}", "x" * 100] for j in range(100)), []))
    snaps = lambda s: [f for f in os.listdir(s.dir) if f.startswith("snap-") and not f.endswith(".tmp")]
    with Server("--appendonly", "no", "--save", "3600 100000000") as s:
        c = s.conn()
        c.call("SET", "k", "old"); eq(c.call("SAVE"), "OK"); c.call("SET", "k", "new"); fill(c, 50)
        n = len(snaps(s))
        eq(c.call("CONFIG", "SET", "appendonly", "yes"), "OK"); c.call("SET", "last", 1)
        until(lambda: len(snaps(s)) > n)
        eq(c.call("WAITAOF", 1, 0, 0), [1, 0])
        s.kill(); s.start(); c = s.conn()
        eq(c.call("DBSIZE"), 5002); eq(c.call("GET", "k"), b"new"); eq(c.call("GET", "last"), b"1")
    # Killed in the middle, off and on again while a snapshot is being made: it always starts, and with something that once was.
    for wait in (0, 0.005, 0.02, 0.05):
        for saved in (False, True):
            s = Server("--appendonly", "no", "--save", ""); c = s.conn()
            if saved: c.call("SET", "k", "old"); eq(c.call("SAVE"), "OK")
            c.call("SET", "k", "new"); fill(c, 1000)
            for x in ("yes", "no", "yes"): eq(c.call("CONFIG", "SET", "appendonly", x), "OK"); time.sleep(0.01)
            c.call("SET", "last", 1); time.sleep(wait)
            s.kill()
            s.args = ["--appendonly", "yes"]
            s.start(); c = s.conn()
            n = c.call("DBSIZE")
            if n > 1: assert n in (100_001, 100_002) and c.call("GET", "k") == b"new", n
            else: eq(c.call("GET", "k"), b"old" if saved else None); eq(n, int(saved))
            c.call("SET", "again", 1); eq(c.call("WAITAOF", 1, 0, 0), [1, 0]); s.kill(); s.start(); c = s.conn()
            eq(c.call("GET", "again"), b"1"); eq(c.call("DBSIZE"), n + 1)
            s.stop()


def test_nothing_is_confirmed_too_early():
    """A log that was only just begun is of no use without the snapshot for it. Until that is done, nothing is said to be safe."""
    def fill(c, n):
        for i in range(n): c.call("MSET", *sum(([f"{i}:{j}", "x" * 1000] for j in range(100)), []))
    for how in ("ask", "always"):
        s = Server("--appendonly", "no", "--save", ""); c = s.conn(timeout=60); fill(c, 1500)
        if how == "always": c.call("CONFIG", "SET", "appendfsync", "always")
        begun = time.time(); eq(c.call("CONFIG", "SET", "appendonly", "yes"), "OK")
        c.call("SET", "sure", 1)
        if how == "ask": eq(c.call("WAITAOF", 1, 0, 0), [1, 0])
        s.kill(); s.args = ["--appendonly", "yes"]; s.start(); c = s.conn(timeout=60)
        eq((c.call("GET", "sure"), c.call("DBSIZE")), (b"1", 150_001))
        # And right after it is on, a wait that is too short says so.
        s.kill(); s.args = ["--appendonly", "no", "--save", ""]; s.start(); c = s.conn(timeout=60); c.call("SET", "x", 1); c.call("CONFIG", "SET", "appendonly", "yes"); c.call("SET", "x", 2)
        n = c.call("WAITAOF", 1, 0, 1)[0]
        if n == 0: until(lambda: c.call("WAITAOF", 1, 0, 100)[0] == 1)
        s.stop()


def test_a_setting_of_the_log_is_in_force_when_it_is_answered():
    """What is written right after `CONFIG SET appendonly yes` is in the log, and with `always` it is safe."""
    for how in range(6):
        with Server("--appendonly", "no", "--save", "", "--appendfsync", "always" if how % 2 else "everysec") as s:
            c = s.conn(); c.call("SET", "a", 1)
            if how < 4: eq(c.call("CONFIG", "SET", "appendonly", "yes"), "OK")
            else: eq(json.load(urllib.request.urlopen("http://127.0.0.1:%d/config/set/appendonly/yes" % s.port, timeout=9)), {"result": "OK"})
            c.call("SET", "b", 2)
            if how % 2 == 0: eq(c.call("WAITAOF", 1, 0, 0), [1, 0])
            s.kill(); s.args = ["--appendonly", "yes"]; s.start(); c = s.conn()
            eq((c.call("GET", "a"), c.call("GET", "b")), (b"1", b"2"))
            # Several at once, from several clients, while the log goes on and off.
            cs = [s.conn() for _ in range(8)]
            for i in range(4):
                for n, x in enumerate(cs): x.send("CONFIG", "SET", "appendonly", "yes" if (n + i) % 2 else "no")
                eq([x.read() for x in cs], ["OK"] * 8)
            eq(c.call("MULTI"), "OK"); c.call("CONFIG", "SET", "appendonly", "yes"); eq(c.call("EXEC"), ["OK"])


def test_save_covers_everything_before_it():
    """Also when another snapshot has just begun: that one does not have what was written last."""
    s = Server("--appendonly", "no", "--save", "")
    c = s.client(); fill(c, 100_000, 50); hits = 0
    for i in range(100):  # on a busy machine there is almost always one going on
        stop = False

        def others():
            d = s.conn()
            while not stop: d.call("bgsave", "schedule"); time.sleep(random.random() * 0.03 * (1 + i / 10))  # where the disk is slow, too, there has to be a gap some time

        ts = [threading.Thread(target=others)]
        for t in ts: t.start()
        c, n, end = s.client(), 0, time.time() + 0.5
        while time.time() < end:
            n += 1
            c.call("set", "n", "%d.%d" % (i, n))
            if c.call("save") == "OK": break
        else: n = 0  # there was always one going on
        stop = True
        for t in ts: t.join()
        s.kill(); s.start()
        if n: eq(s.client().call("get", "n"), b"%d.%d" % (i, n)); hits += 1
        if i >= 19 and hits > 3: break
    s.stop()
    assert hits > 3, hits


@both
def test_the_last_word_counts():
    """Whoever says that nothing more will come gets all answers, also those of scripts, and also while one runs."""
    script, slow = ("eval", "return 7", 0), ("eval", "local n = 0 for i = 1, 3000000 do n = n + 1 end return n", 0)

    def ask(*parts):
        with socket.create_connection(("127.0.0.1", s.port), 5) as c:
            for i, p in enumerate(parts):
                if i: time.sleep(0.03)
                c.sendall(b"".join(resp(*x) for x in p))
            c.shutdown(socket.SHUT_WR); got = b""
            while d := c.recv(65536): got += d
        return got

    with Server() as s:
        for i in range(20):
            eq(ask([("set", "a", 1), ("get", "a")]), b"+OK\r\n$1\r\n1\r\n")
            eq(ask([script]), b":7\r\n")
            eq(ask([script, ("get", "a"), script, script, ("incr", "n")]), b":7\r\n$1\r\n1\r\n:7\r\n:7\r\n:%d\r\n" % (i + 1))
        for _ in range(3): eq(ask([slow], [("set", "b", 2), script, ("get", "b")]), b":3000000\r\n+OK\r\n:7\r\n$1\r\n2\r\n")
        eq(s.client().call("get", "n"), b"20")


def test_several_keys_are_read_at_one_moment():
    """Reading many keys must never show a mixture, although nobody holds all of them meanwhile."""
    many = ["m%d" % i for i in range(10)]
    if not hasattr(os, "fork"): return
    with Server() as s:
        stop = time.time() + 2.5

        def write(kind):
            c, n = s.conn(), 0
            while time.time() < stop:
                cmds = []
                for _ in range(40):
                    n += 1
                    if kind == 0: cmds += [("set", "first", n), ("set", "second", n)]  # one after the other
                    elif kind == 1: cmds += [("mset", *(x for k in many for x in (k, n)))]
                    else:
                        t = int(time.time() * 1000) + n % 5  # both end in the same millisecond
                        cmds += [("multi",), ("set", "p", 1, "pxat", t), ("set", "q", 1, "pxat", t), ("exec",)]
                assert not [x for x in c.many(cmds) if isinstance(x, Err)]

        def read(way):
            c = s.conn(); torn = 0
            ask = [("mget", *(("first", "second") if way else ("second", "first"))), ("mget", *(many if way else many[::-1])), ("exists", "p", "q")] * 40
            while time.time() < stop:
                got = c.many(ask)
                for pair, all_ten, both_there in zip(got[0::3], got[1::3], got[2::3]):
                    x, y = (int(v or 0) for v in (pair if way else pair[::-1]))
                    torn += not (y <= x <= y + 1) or len(set(all_ten)) != 1 or both_there not in (0, 2)
            os._exit(3 if torn else 0)

        def fork(f, x):
            pid = os.fork()
            if pid == 0:
                try: f(x)
                except BaseException as e: print(repr(e)); os._exit(4)
                os._exit(0)
            return pid

        pids = [fork(write, i) for i in range(3)] + [fork(read, i % 2) for i in range(4)]
        eq([os.waitstatus_to_exitcode(os.waitpid(p, 0)[1]) for p in pids], [0] * 7)
        assert int(s.client().call("get", "first")) > 1000


def test_who_has_quit_counts_no_more():
    with Server("--threads", "4") as s:
        r, w = s.conn(resp3=True), s.conn()
        for i in range(400):
            hears = s.conn(resp3=True)
            eq(hears.call("SUBSCRIBE", "news"), [b"subscribe", b"news", 1])
            eq(r.call("CLIENT", "TRACKING", "ON", "REDIRECT", hears.call("CLIENT", "ID")), "OK")
            r.call("GET", "k")
            eq(hears.call("QUIT"), "OK")
            eq(w.call("PUBLISH", "news", i), 0)
            w.call("SET", "k", i)
            eq(r.read()[0], b"tracking-redir-broken")
            eq(r.call("CLIENT", "TRACKING", "OFF"), "OK")
            hears.close()


def test_sorting_shows_only_what_one_may_read():
    with Server() as s:
        c = s.client()
        c.call("acl", "setuser", "eve", "on", ">p", "~mine:*", "+@all")
        c.call("rpush", "mine:l", 1, 2); c.call("set", "secret_1", "x"); c.call("set", "secret_2", "y")
        e = s.client(); eq(e.call("auth", "eve", "p"), "OK")
        eq(e.call("sort", "mine:l", "desc"), [b"2", b"1"])
        for w in (("by", "secret_*"), ("get", "secret_*")): fails(e.call("sort", "mine:l", *w), "ERR %s option of SORT denied" % w[0].upper())
        fails(e.call("eval", "return redis.call('sort', 'mine:l', 'get', 'secret_*')", 0), "ERR")


def test_unblock_right_after_a_pause():
    with Server("--threads", "4") as s:
        c, others = s.client(), [s.client() for _ in range(8)]
        ids = [x.call("client", "id") for x in others]
        for n in range(150):
            c.call("client", "pause", 60000, "write")
            for x in others: x.send("blpop", "nothing", 0)
            until(lambda: b"blocked_clients:8" in c.call("info", "clients"))
            eq(c.call("client", "unblock", ids[0]), 0)
            got = c.many([("client", "unpause")] + [("client", "unblock", i, "error" if n % 2 else "timeout") for i in ids])
            eq(got, ["OK"] + [1] * 8)
            for x in others:
                r = x.read()
                assert (str(r).startswith("UNBLOCKED") if n % 2 else r is None), r
        eq(c.call("client", "unblock", ids[0]), 0)


def test_rules_know_subcommands():
    """A category goes for single subcommands, not for all of a command or none. `tests/fuzz.py --only acl` compares all of it with Valkey."""
    with Server() as s:
        c = s.client()
        c.call("acl", "setuser", "app", "on", "nopass", "~*", "&*", "+@all", "-@dangerous")
        c.call("acl", "setuser", "reader", "on", "nopass", "~*", "+@read", "-object|freq", "+config|get")
        c.call("set", "k", "v")
        def may(user, *cmds):
            u = s.client(); u.call("auth", user, "x")
            return [x for x in cmds if "NOPERM" not in str(u.call(*x.split()))]
        eq(may("app", "client kill id 0", "client list", "client pause 0", "client id", "client info", "config get port", "function flush", "acl whoami", "acl list", "role"), ["client id", "client info", "function flush", "acl whoami"])
        eq(may("reader", "object encoding k", "object freq k", "object help", "memory usage k", "memory doctor", "config get port", "config set port 1", "get k", "set k v", "client id"), ["object encoding k", "memory usage k", "config get port", "get k"])
        info = c.call("command", "info", "client|kill", "xgroup|create", "nope|kill", "object")
        eq([x and x[0] for x in info], [b"client|kill", b"xgroup|create", None, b"object"])
        eq((info[1][1], sorted(map(str, info[1][2])), info[1][3:6]), (-5, ["denyoom", "write"], [2, 2, 1]))
        eq(sorted(x[0] for x in info[3][9]), [b"object|encoding", b"object|freq", b"object|help", b"object|idletime", b"object|refcount"])
        eq(c.call("client", "capa", "redirect", "whatever"), "OK")


def test_random_numbers_in_scripts():
    """Not the same ones on every thread, nor after every start."""
    seen = []
    for _ in range(2):
        with Server("--threads", "4", "--save", "") as s:
            seen += [s.conn().call("EVAL", "return tostring(math.random())", 0) for _ in range(40)]
            c = s.conn(); c.call("FUNCTION", "LOAD", "#!lua name=l\nredis.register_function('f', function() return tostring(math.random()) end)")
            seen += [s.conn().call("FCALL", "f", 0) for _ in range(40)]
    eq(len(set(seen)), 160)
    with Server("--save", "") as s:
        eq(len({s.conn().call("EVAL", "math.randomseed(5) return tostring(math.random())", 0) for _ in range(20)}), 1)


def test_scripts_free_what_they_no_longer_use():
    """Each loop makes more than a script may hold at once, but holds little at any time."""
    with Server("--threads", "2", "--save", "") as s:
        c = s.client(); c.call("rpush", "l", *range(100)); c.call("set", "k", "v")
        eq(c.call("eval", "local t for i = 1, 3000000 do t = {i} end return t[1]", 0), 3000000)
        eq(c.call("eval", "local n = 0 for i = 1, 200000 do n = n + #redis.call('LRANGE', KEYS[1], 0, -1) end return n", 1, "l"), 20000000)
        eq(c.call("eval", "return select(2, pcall(function() local t for i = 1, 200000 do t = redis.call('LRANGE', KEYS[1], 0, -1) end return t[100] end))", 1, "l"), b"99")
        eq(c.call("eval", "local t for i = 1, 200000 do t = cjson.decode(ARGV[1]) end return t.a[3] .. t.b.c", 0, '{"a":[1,2,3],"b":{"c":"d"}}'), b"3d")
        if os.path.exists("/proc/self/status"):
            peak = [int(l.split()[1]) for l in open(f"/proc/{s.p.pid}/status") if l.startswith("VmHWM")][0] // 1024
            assert peak < 150, f"{peak} MB"
        # What a script does hold still has a limit, and the next one starts afresh.
        fails(c.call("eval", "local t = {} for i = 1, 10000000 do t[i] = {i} end return 1", 0), "ERR")
        eq(c.call("eval", "local t = {} for i = 1, 100000 do t[i] = {i} end return #t", 0), 100000)


def test_coroutines_in_scripts():
    with Server("--threads", "2", "--save", "", "--busy-reply-threshold", "100") as s:
        c, d = s.client(), s.client()
        # Commands inside them, and what they give out.
        eq(c.call("eval", """
            local pages = coroutine.wrap(function() for i = 1, 3 do redis.call('rpush', KEYS[1], i) coroutine.yield(redis.call('lrange', KEYS[1], 0, -1)) end end)
            local n = 0 for p in pages do n = n * 10 + #p end return n""", 1, "l"), 123)
        eq(c.call("eval", "local ok, e = coroutine.resume(coroutine.create(function() redis.call('incr', KEYS[1]) end)) return {type(e), string.sub(e.err, 1, 9)}", 1, "l"), [b"table", b"WRONGTYPE"])
        fails(c.call("eval", "coroutine.wrap(function() redis.call('incr', KEYS[1]) end)()", 1, "l"), "WRONGTYPE")
        fails(c.call("eval", "return coroutine.yield(1)", 0), "ERR attempt to yield across metamethod/C-call boundary")
        eq(c.call("eval", "return {1, coroutine.create(function() end), 3}", 0), [1, None, 3])
        fails(c.call("eval", "return cjson.encode({coroutine.create(function() end)})", 0), "ERR user_script:1: Cannot serialise thread")
        for x in ("coroutine.wrap = 1", "coroutine = 1", "coroutine.wrap(function() coroutine.x = 1 end)()", "loadstring('string.sub = 1')()", "loadstring('x = 1')()"):
            fails(c.call("eval", x, 0), "ERR"); assert "readonly table" in str(c.call("eval", x, 0)), x
        fails(c.call("eval", "return loadstring('return x', 'mine')()", 0), "ERR [string \"mine\"]:1: Script attempted to access")
        eq(c.call("eval", "return loadstring('return redis.call(...)')('llen', KEYS[1])", 1, "l"), 3)
        c.call("function", "load", "#!lua name=co\nlocal f = coroutine.wrap(function(k) while true do k = coroutine.yield(redis.call('llen', k[1])) end end) redis.register_function('len', function(k) return f(k) end)")
        eq([c.call("fcall", "len", 1, "l") for _ in range(3)], [3, 3, 3])
        # They can be stopped like anything else, and leave nothing behind.
        for x in ("local f = coroutine.wrap(function() while true do coroutine.yield() end end) while true do f() end", "coroutine.wrap(function() pcall(function() while true do end end) end)()", "load(function() return ' ' end)", "while true do loadstring('return 1')() end"):
            for _ in range(2):
                c.send("eval", x, 0)
                until(lambda: isinstance(d.call("get", "x"), Err)); fails(d.call("get", "x"), "BUSY")
                eq(d.call("script", "kill"), "OK"); fails(c.read(), "ERR")
                eq(c.call("eval", "return coroutine.wrap(function() return coroutine.running() == nil and 0 or 1 end)()", 0), 1)
        # What nobody can resume any more does not count, however much there was; what somebody can has a limit.
        eq(c.call("eval", "local n = 0 for i = 1, 300000 do local f = coroutine.wrap(function() local t = {i, i, i} coroutine.yield(#t) return t end) n = n + f() end return n", 0), 900000)
        fails(c.call("eval", "local t = {} for i = 1, 10000000 do t[i] = coroutine.create(function() end) end", 0), "ERR")
        eq(c.call("eval", "local n = 0 local function f() n = n + 1 return select(2, coroutine.resume(coroutine.create(f))) end f() return n", 0), 200)
        fails(c.call("eval", "local function f() return 1 + f() end coroutine.wrap(f)()", 0), "ERR")


if __name__ == "__main__": main(globals())
