#!/usr/bin/env python3
"""The command line: cli, bench, check, rewind and export."""
import os, pty, random, re, select, shutil, signal, subprocess, sys, tempfile, time
import rig
from rig import BIN, Server, eq, main, until


def run(*args, data=None, code=0, env=None):
    p = subprocess.run([BIN, *map(str, args)], input=data, capture_output=True, timeout=60, env={**os.environ, **(env or {})})
    assert p.returncode == code, (args, p.returncode, p.stdout[-500:], p.stderr[-500:])
    return p.stdout


def test_help_and_version():
    assert run("--version").startswith(b"bloodkv ")
    for a in (["--help"], ["help"], ["check", "--help"]): assert b"usage:" in run(*a)
    for tool in ("cli", "sql", "open", "bench"): assert run(tool, "--help").startswith(b"bloodkv " + tool.encode()), tool


def test_help_in_its_order():
    """First what there is, then what the words in it mean, and that once."""
    t = run("--help").decode()
    tools = [t.index("\n  bloodkv " + x) for x in ("[config-file]", "sentinel", "cli", "sql", "open", "bench", "check", "rewind", "export", "backup DEST", "backup --list", "restore")]
    eq(tools, sorted(tools))
    for x in ("DIR is ", "A TIME is ", "A DESTINATION is ", "the main key"): eq(t.count(x), 1); assert t.index(x) > tools[-1], x


def wrong(*args):
    """What a tool complains about."""
    p = subprocess.run([BIN, *map(str, args)], input=b"", capture_output=True, timeout=60)
    assert p.returncode == 1 and p.stdout == b"" and p.stderr.startswith(b"bloodkv: "), (args, p)
    return p.stderr[9:].decode().rstrip("\n")


def test_wrong_options():
    """An option that does not exist is that, whatever stands behind it, and whichever tool it is."""
    for tool in ("cli", "sql", "bench", "check", "rewind", "export", "backup", "restore"):
        for a in (["--wombat"], ["--wombat", "1"], ["--wombat=secret"]): eq(wrong(tool, *a), "there is no option --wombat, see bloodkv %s --help" % tool)
        eq(wrong(tool, "-p" if tool in ("cli", "sql", "bench") else "--dir"), "%s needs a value" % ("-p" if tool in ("cli", "sql", "bench") else "--dir"))
    for tool, typed, meant in (("cli", "--scan", None), ("cli", "-z", None), ("cli", "--cacrt", "cacert"), ("cli", "-port", "port"), ("cli", "--port=7000", "port"), ("cli", "--aliv", "alive"),
                               ("sql", "--jsno", "json"), ("sql", "--opne", "open"), ("bench", "--thread", "threads"), ("bench", "--inscure", "insecure"), ("bench", "--tsl", "tls"), ("bench", "--alive", None),
                               ("check", "--dri", "dir"), ("check", "--at", None), ("rewind", "--too", "to"), ("export", "--module", "modules"), ("check", "--encryption-key-fil", "encryption-key-file"),
                               ("backup", "--onec", "once"), ("backup", "--intervall", "interval"), ("restore", "--att", "at"), ("restore", "--s3-regoin", "s3-region")):
        for a in ([typed], [typed, "1"]): eq(wrong(tool, *a), "there is no option %s, %s" % (typed.split("=")[0], "did you mean --%s?" % meant if meant else "see bloodkv %s --help" % tool))
    eq(wrong("backup", "--at"), "there is no option --at here: `bloodkv restore` has it")
    eq(wrong("restore", "x", "y", "--once"), "there is no option --once here: `bloodkv backup` has it")
    eq(wrong("bench", "nonsense"), "what is 'nonsense'?"); eq(wrong("bench", "-n", "x"), "-n takes a number above 0")
    eq(wrong("check", "x", "--help"), "--help comes first: bloodkv check --help")
    # Everything that the help names is there.
    for tool in ("cli", "sql", "bench"):
        for o in set(re.findall(r"(?<![\w-])--?[\w-]+", run(tool, "--help").decode())) - {"--help", "-"}:
            p = subprocess.run([BIN, tool, o], input=b"", capture_output=True, timeout=60)
            assert b"there is no option" not in p.stderr, (tool, o, p.stderr)
    # The server has settings, and no short names for them.
    eq(wrong("-p", 7000), "expected --setting, got '-p', did you mean --port?"); eq(wrong("-prot", 7000), "expected --setting, got '-prot', did you mean --port?"); eq(wrong("open", "-p", 7000), "expected --setting, got '-p', did you mean --port?")
    eq(wrong("-z"), "expected --setting, got '-z'")
    eq(wrong("-pass", "x"), "expected --setting, got '-pass', did you mean --requirepass?")
    # A config file is for the server alone, it would be written to otherwise.
    for what in ((), ("redis://127.0.0.1:1",), (__file__,)):
        for how in (["--config", "x.conf"], ["--config=x.conf"], ["--config x.conf"], ["--hz", "20", "--config", "x.conf"]): eq(wrong("open", *what, *how), "there is no setting called 'config'. `bloodkv cli config get '*'` lists them all")
    eq(wrong("open", tempfile.gettempdir(), "x.conf"), "expected --setting, got 'x.conf'")


def test_a_config_file_with_misspelt_settings():
    """The tools stop where the server would not start: the line may be the one that says where the data is."""
    with Server() as s: s.client().call("SET", "a", 1)
    d = os.path.realpath(tempfile.mkdtemp(prefix="bloodkv-test-"))
    conf = os.path.join(d, "kv.conf")
    os.mkdir(d + "/copy")
    where = {"backup": [d + "/copy", "--once"], "check": [], "rewind": ["--to", "-1s"], "export": [d + "/a.rdb"]}
    where["restore"] = [d + "/copy", d + "/back"]
    def call(tool): return subprocess.run([BIN, tool, *where[tool], "--config", conf], stdin=subprocess.DEVNULL, capture_output=True, timeout=60, cwd=d)
    files = lambda: {os.path.join(a, x): os.stat(os.path.join(a, x)).st_mtime_ns for a, _, b in os.walk(s.dir) for x in b}
    before = files()
    for line, why in (("maxmmory 1gb", "there is no setting called 'maxmmory', did you mean 'maxmemory'?"), ("dri '%s'" % s.dir, "there is no setting called 'dri', did you mean 'dir'?"),
                      ("requirepass", "there is no password after 'requirepass'. To have none, write requirepass \"\""), ("dir", "there is nothing after 'dir'"),
                      ("requirepass a b", "'requirepass' takes one password, and more came. Put quotes around one with spaces. A comment goes on a line of its own"),
                      ("masterauth a b", "'masterauth' takes one password, and more came. Put quotes around one with spaces. A comment goes on a line of its own"), ("--dir='%s'" % s.dir, "a setting has no dashes in a config file. Write dir, then a space and its value"), ("--dir '%s'" % s.dir, "a setting has no dashes in a config file. Write dir, then a space and its value"), ("password pw", "there is no setting called 'password', did you mean 'requirepass'?")):
        open(conf, "w").write("dir '%s'\nwombat 5\nbackup-kep 5\n%s\n" % (s.dir, line))
        want = ["bloodkv: %s, line 2 does nothing: there is no setting called 'wombat'" % conf, "%s, line 3: there is no setting called 'backup-kep', did you mean 'backup-keep'?" % conf, "%s, line 4: %s" % (conf, why)]
        for tool in where:
            p = call(tool); eq((tool, p.returncode, p.stdout, p.stderr.decode().splitlines()), (tool, 1, b"", want))
        # The same words from the server.
        p = subprocess.run([BIN, conf], stdin=subprocess.DEVNULL, capture_output=True, timeout=60, cwd=d); eq((p.returncode, p.stderr.decode().splitlines()), (1, want))
    eq(files(), before); eq((sorted(os.listdir(d)), os.listdir(d + "/copy")), (["copy", "kv.conf"], []))
    # A name that is not close to any may belong to another program.
    open(conf, "w").write("dir '%s'\njemalloc-bg-thread no\nwombat 5\nport 7000\n" % s.dir)
    for tool in where:
        p = call(tool); eq((tool, p.returncode, p.stderr.decode().splitlines()[:1]), (tool, 0, ["%s, line 3 does nothing: there is no setting called 'wombat'" % conf]))


def test_an_empty_folder():
    """A name that is empty is no name, above all not the one of the folder that is taken without any."""
    d = os.path.realpath(tempfile.mkdtemp(prefix="bloodkv-test-"))
    s = Server(dir=d + "/bloodkv-data", start=False); os.mkdir(s.dir); s.start(); s.client().call("SET", "a", 1); s.stop()
    conf = d + "/kv.conf"; open(conf, "w").write("dir ''\n"); os.mkdir(d + "/copy")
    files = lambda: {os.path.join(a, x): os.stat(os.path.join(a, x)).st_mtime_ns for a, _, b in os.walk(d) for x in b}
    before = files()
    def call(*args): return subprocess.run([BIN, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=60, cwd=d)
    for tool in (["check"], ["rewind", "--to", "-1s"], ["export", d + "/a.rdb"], ["backup", d + "/copy", "--once"]):
        for how, name in ((["--dir", ""], "--dir"), (["--dir="], "--dir"), (["--config", conf], "dir"), ([""], "the folder")):
            p = call(*tool, *how); eq((tool, how, p.returncode, p.stdout, p.stderr.decode()), (tool, how, 1, b"", "bloodkv: %s cannot be '': it takes the name of a folder\n" % name))
    eq(files(), before)
    p = call("check"); eq(p.returncode, 0); assert b"all good: 1 keys" in p.stdout, p
    eq(call("backup", d + "/copy", "--once").returncode, 0)
    eq(wrong("restore", d + "/copy", ""), "the folder cannot be '': it takes the name of a new folder")


def test_right_options():
    with Server() as s:
        c = s.client(); c.call("SET", "k", "v")
        for a in (["-p", s.port], ["--port", s.port, "-h", "127.0.0.1"], ["--url", "redis://127.0.0.1:%d/0" % s.port], ["-u", "redis://127.0.0.1:%d" % s.port, "-2", "--raw"], ["-3", "--host", "127.0.0.1", "-p", s.port]):
            eq(run("cli", *a, "GET", "k"), b"v\n"); eq(run("cli", *a, "-n", 1, "DBSIZE"), b"0\n")
            eq(run("sql", *a, "--csv", "SELECT key FROM keys()"), b"key\nk\n")
            assert b"/s " in run("bench", *a, "-n", 200, "-c", 2, "-r", 10, "-t", "ping")
        eq(run("sql", "SELECT $1 AS x", "--csv", "--nothing", "-p", s.port).split(b"\n")[1], b"--nothing")  # behind the question, everything else is a value
        d = tempfile.mkdtemp(prefix="bloodkv-test-"); os.mkdir(d + "/b")
        for a in (["check", "--dir", s.dir], ["check", "--dir=" + s.dir], ["export", "--modules", d + "/x.rdb", "--dir", s.dir], ["backup", d + "/b", "--dir", s.dir, "--once", "--keep", "3", "--interval=5"], ["backup", "--list", d + "/b"], ["restore", d + "/b", d + "/r"]): run(*a)
        shutil.rmtree(d)


def test_where_what_it_says_goes():
    s = Server("--logfile", "logs/kv.log", "--pidfile", "kv.pid")
    try:
        file, pid = os.path.join(s.dir, "logs/kv.log"), os.path.join(s.dir, "kv.pid")
        eq(open(pid).read(), "%d\n" % s.p.pid)
        assert "Ready to accept connections" in open(file).read()
        eq(os.stat(file).st_mode & 0o777, 0o600)
        # As logrotate does it.
        os.rename(file, file + ".1")
        until(lambda: os.path.exists(file), 5)
        eq(s.client().call("CONFIG", "GET", "logfile"), [b"logfile", b"logs/kv.log"])
        eq(s.stop(), 0)
        assert "bye" in open(file).read() and "bye" not in open(file + ".1").read()
        assert not os.path.exists(pid)
        # The next one goes on in the same file.
        s.start()
        eq(rig.dated(file).count("Ready to accept connections"), 1)
    finally:
        s.stop()
    s = Server("--logfile", "/proc/no/such.log", start=False)
    p = subprocess.run([BIN, "--port", str(s.port), "--dir", s.dir, "--logfile", "/proc/no/such.log"], capture_output=True, timeout=20)
    assert p.returncode != 0 and b"cannot write the log to /proc/no/such.log" in p.stdout + p.stderr, p


def test_each_line_of_a_log_file_begins_with_the_time():
    """In UTC, wherever the server stands. What goes to a terminal, systemd or Docker stays as it is."""
    since, zone = time.time() - 0.001, os.environ.get("TZ")
    os.environ["TZ"] = "Asia/Kathmandu"
    a, b, c = Server("--logfile", "kv.log"), Server(), Server("--logfile", "/dev/stdout") if not rig.WINDOWS else None
    gone, file = rig.free_port(), os.path.join(a.dir, "kv.log")
    same = lambda v: [re.sub(r"\d+", "#", x) for x in v]
    try:
        for s in (a, b, c):
            if not s: continue
            s.client().call("REPLICAOF", "127.0.0.1", gone)
            # Two lines: that it follows, and a moment later, by another thread, that nobody is there.
            until(lambda: "cannot follow 127.0.0.1:%d" % gone in (open(file).read() if s is a else s.output()))
            s.client().call("REPLICAOF", "NO", "ONE")
            eq(s.stop(), 0)
        v = rig.dated(file, since)
        eq(a.output(), "")
        assert v[0].startswith("bloodkv ") and v[1] == "Ready to accept connections" and "bye" in v[-1], v
        for s in (b, c):
            if s: eq(sorted(set(same(s.output().split("\n")[:-1]))), sorted(set(same(v))))
        # What it says when it cannot start, here in two lines, and after the log has begun.
        open(os.path.join(a.dir, "two\nlines"), "w").write("nonsense\n")
        p = subprocess.run([BIN, "--port", str(a.port), "--dir", a.dir, "--logfile", "kv.log", "--aclfile", "two\nlines"], capture_output=True, timeout=20)
        eq((p.returncode, p.stdout + p.stderr), (1, b""))
        more = rig.dated(file, since)[len(v):]
        assert len(more) == 2 and more[0].startswith("bloodkv: ") and more[1].startswith("lines"), more
    finally:
        for s in (a, b, c):
            if s: s.stop()
        if zone is None: del os.environ["TZ"]
        else: os.environ["TZ"] = zone


def test_one_command():
    with Server("--requirepass", "p w") as s:
        cli = ["cli", "-p", s.port, "-a", "p w"]
        eq(run(*cli, "set", "k", "two words"), b"OK\n")
        eq(run(*cli, "get", "k"), b"two words\n")
        eq(run(*cli, "-n", 3, "get", "k"), b"\n")
        eq(run(*cli, "rpush", "l", 1, 2, 3), b"3\n")
        eq(run(*cli, "lrange", "l", 0, -1), b"1\n2\n3\n")
        eq(run(*cli, "hset", "h", "a", 1), b"1\n")
        for v in ([], ["-2"]): eq(run(*cli, *v, "hgetall", "h"), b"a\n1\n")
        blob = os.urandom(300_000)
        eq(run(*cli, "-x", "set", "blob", data=blob), b"OK\n")
        eq(run(*cli, "get", "blob"), blob + b"\n")
        assert b"WRONGTYPE" in run(*cli, "incr", "l", code=1)
        eq(run("cli", "-u", "redis://default:p%%20w@localhost:%d/3" % s.port, "dbsize"), b"0\n")
        eq(run("cli", "-p", s.port, "ping", env={"BLOODKV_PASSWORD": "p w"}), b"PONG\n")
        assert b"NOAUTH" in run("cli", "-p", s.port, "ping", code=1)
        assert b"redis_version" in run(*cli, "info", "server")
        run("cli", "-p", s.port, "-a", "wrong", "ping", code=1)
        run("cli", "-p", 1, "ping", code=1)
        run("cli", "-h", "no.such.host.invalid", "ping", code=1)
        run("cli", "--bogus", "1", code=1)
        # A key whose time is over comes back without an end, and whoever typed it reads that.
        run(*cli, "set", "late", "v", "px", 60); time.sleep(0.02); t = int(time.time() * 1000); until(lambda: run(*cli, "exists", "late") == b"0\n")
        eq((run(*cli, "revert", "late", t), run(*cli, "ttl", "late")), (b"OK, without an expiry: the old one has passed\n", b"-1\n"))


def test_is_it_alive():
    """What a health check asks. Any answer will do, that a password is missing, too."""
    for args in ([], ["--requirepass", "secret"]):
        with Server(*args) as s:
            eq(run("cli", "-p", s.port, "--alive"), b"")
            eq(run("cli", "-p", s.port, "-a", "wrong", "--alive"), b"")
            os.kill(s.p.pid, signal.SIGSTOP)
            try:
                subprocess.run([BIN, "cli", "-p", str(s.port), "--alive"], capture_output=True, timeout=1)
                raise AssertionError("it stands still, and was said to be alive")
            except subprocess.TimeoutExpired: pass
            finally: os.kill(s.p.pid, signal.SIGCONT)
        assert b"cannot reach" in subprocess.run([BIN, "cli", "-p", str(s.port), "--alive"], capture_output=True, timeout=20).stderr
        run("cli", "-p", s.port, "--alive", code=1)


def test_commands_from_a_pipe():
    with Server() as s:
        n = 50_000
        lines = b"# a comment\n\n" + b"".join(b"set k%d 'v %d'\n" % (i, i) for i in range(n))
        eq(run("cli", "-p", s.port, data=lines), b"OK\n" * n)
        c = s.client()
        eq(c.call("dbsize"), n)
        eq(c.call("get", "k777"), b"v 777")
        eq(run("cli", "-p", s.port, data=b'set q "a\\x00\\n\\"b"'), b"OK\n")
        eq(c.call("get", "q"), b'a\0\n"b')
        eq(run("cli", "-p", s.port, data=b"get k1\nincr k1\nget k2\n", code=1).split(b"\n")[2], b"v 2")
        run("cli", "-p", s.port, data=b"set a 'open\n", code=1)


class Terminal:
    def __init__(self, *args):
        self.pid, self.fd = pty.fork()
        if not self.pid:
            os.environ["TERM"] = "xterm"
            os.execv(BIN, [BIN, *map(str, args)])
        self.seen = ""

    def until(self, text):
        end = time.time() + 5
        while text not in self.seen:
            assert time.time() < end and select.select([self.fd], [], [], 5)[0], "no %r in %r" % (text, self.seen)
            self.seen += re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", os.read(self.fd, 65536).decode("utf-8", "replace"))
        self.gone, self.seen = self.seen.split(text, 1)

    def type(self, text): os.write(self.fd, text.encode())

    def end(self):
        while True:
            try:
                if not os.read(self.fd, 65536): break
            except OSError: break
        return os.waitpid(self.pid, 0)[1]


def test_shutdown():
    """The server goes away instead of answering, and that is no error. When it stays, or is not there, that is one."""
    with Server("--appendfsync", "always") as s:
        eq(run("cli", "-p", s.port, "set", "a", 1), b"OK\n")
        eq(run("cli", "-p", s.port, "shutdown"), b""); eq(s.p.wait(10), 0)
        run("cli", "-p", s.port, "shutdown", code=1)
        s.start(); eq(run("cli", "-p", s.port, data=b"get a\nshutdown\n"), b"1\n"); eq(s.p.wait(10), 0)
        s.start(); assert b"ERR" in run("cli", "-p", s.port, "shutdown", "nonsense", code=1)
        eq(run("cli", "-p", s.port, "get", "a"), b"1\n")


def test_the_prompt():
    with Server() as s:
        ps = "127.0.0.1:%d> " % s.port
        t = Terminal("cli", "-p", s.port)
        t.until(ps)
        t.type("set naïve \"schön ✓\"\r"); t.until("OK"); t.until(ps)
        t.type("get naïve\r"); t.until('"schön ✓"'); t.until(ps)
        t.type("\x1b[A\x1b[A\x7f\x7f!\"\r"); t.until("OK")  # history twice, erase two, type again
        t.type("get naïve\r"); t.until('"schön !"')
        t.type("hs\t h a 1 b 2\r"); t.until("hset"); t.type("\r")
        t.type("\x15hset h a 1 b 2\r"); t.until("(integer) 2")
        t.type("hgetall h\r"); t.until('"a" => "1"'); t.until('"b" => "2"')
        t.type("lpush l\x01\x1b[C\x1b[C\x1b[Cx\x7f\x05 1 2 3\r"); t.until("(integer) 3")
        t.type("lrange l 0 -1\r"); t.until('1) "3"'); t.until('3) "1"')
        t.type("get nothing\r"); t.until("(nil)")
        t.type("incr l\r"); t.until("(error) WRONGTYPE")
        t.type("help zadd\r"); t.until("ZADD key"); t.until("sorted set")
        t.type("help client id\r"); t.until("CLIENT ID")
        t.type("help\r"); t.until("asof"); all = t.gone; t.until(ps); all += t.gone; assert "tdigest.add" in all and not re.search("_seeded|_read_add|ts._with|table._", all), all
        t.type("json.\t\t"); t.until("json.arrappend"); t.type("\x15")
        t.type("table.\t\tx\r"); t.until("ERR unknown command 'table.x'")  # nothing to suggest
        t.type("help tdigest._read_add\r"); t.until("The log says it this way")  # but whoever has met it can ask
        t.type("select 2\r"); t.until("127.0.0.1:%d[2]> " % s.port)
        t.type("dbsize\r"); t.until("(integer) 0")
        t.type("set 'open\r"); t.until("quote stays open")
        time.sleep(0.05); s.kill(); s.start()  # it comes back by itself, in the same database
        t.type("set here 1\r"); t.until("OK")
        eq(s.client().call("dbsize"), 3); c = s.client(); c.call("select", 2); eq(c.call("get", "here"), b"1")
        t.type("exit\r"); eq(t.end(), 0)
        t = Terminal("cli", "-p", s.port); t.until(ps); t.type("\x04"); eq(t.end(), 0)
        t = Terminal("cli", "-p", s.port, "subscribe", "news"); t.until('"subscribe"'); s.client().call("publish", "news", "hello"); t.until('"hello"')
        os.close(t.fd); os.kill(t.pid, 9); os.waitpid(t.pid, 0)


def test_commands_only_for_the_log():
    """No list has them, but who asks for one by its name gets an answer."""
    inner = [b"topk._add_seeded", b"topk._incrby_seeded", b"tdigest._read_add", b"ts._with", b"table._make", b"table._change"]
    with Server() as s:
        c = s.client(); names = [n for n in c.call("COMMAND", "LIST") if b"|" not in n]
        eq(set(names) & set(inner), set()); eq(len(names), len(set(names)))
        eq(c.call("COMMAND", "COUNT"), len(names)); eq([x[0] for x in c.call("COMMAND")], names); eq([x[0] for x in c.call("COMMAND", "INFO")], names); eq(c.call("COMMAND", "DOCS")[::2], names)
        eq(c.call("COMMAND", "LIST", "FILTERBY", "PATTERN", "table.*"), []); assert b"ft._list" in names
        eq([x[0] for x in c.call("COMMAND", "INFO", *inner)], inner); eq(c.call("COMMAND", "DOCS", *inner)[::2], inner)
        # Whoever writes rules for users has to see them all.
        assert set(inner[4:]) <= set(c.call("ACL", "CAT", "write"))
        c.call("TDIGEST.CREATE", "d"); c.call("TDIGEST.ADD", "d", 1, 2)
        for a in (("TDIGEST._READ_ADD", "d", 3), ("TS._WITH", "", 1, "k", "TS.ADD", "k", 1, 1)): rig.fails(c.call(*a), "ERR this command is only for the log")
        eq(c.call("TDIGEST.MAX", "d"), b"2")


def test_bench():
    with Server() as s:
        out = run("bench", "-p", s.port, "-n", 20_000, "-c", 8, "-P", 4)
        eq(len(re.findall(rb"^\w+ +[\d,]+/s   p50 +[\d.]+ ms", out, re.M)), 9)
        run("bench", "-p", s.port, "-t", "nonsense", code=1)
        s.client().call("config", "set", "requirepass", "x")
        assert b"" == run("bench", "-p", 1, code=1).split(b"\n\n")[-1]


def filled(c, n=300):
    r = random.Random(4)
    for i in range(n):
        c.call("set", "s%d" % i, os.urandom(r.randrange(200)))
        c.call("rpush", "l%d" % (i % 20), r.random()); c.call("sadd", "u%d" % (i % 20), r.randrange(1 << 40))
        c.call("zadd", "z%d" % (i % 20), r.random(), i); c.call("hset", "h%d" % (i % 20), i, "x" * r.randrange(100))
        c.call("xadd", "x%d" % (i % 5), "%d-1" % (i + 1), "f", i)
    c.call("set", "ttl", "1", "px", 100_000_000); c.call("set", "gone", "1", "px", 1); time.sleep(0.01)
    c.call("select", 5); c.call("set", "five", "5"); c.call("select", 0)


def told(c):
    """All keys with their values, whatever the order of what has none."""
    out = {}
    for db in (0, 5):
        c.call("select", db)
        for k in c.call("keys", "*"):
            t = str(c.call("type", k))
            v = {"string": lambda: c.call("get", k), "list": lambda: c.call("lrange", k, 0, -1), "set": lambda: sorted(c.call("smembers", k)),
                 "zset": lambda: (lambda x: list(zip(x[::2], map(float, x[1::2]))))(c.call("zrange", k, 0, -1, "withscores")), "hash": lambda: (lambda x: sorted(zip(x[::2], x[1::2])))(c.call("hgetall", k)),
                 "stream": lambda: c.call("xrange", k, "-", "+")}[t]()
            out[db, k] = t, v, c.call("pexpiretime", k)
    return out


def test_check_and_export_and_import():
    s = Server(); c = s.client()
    filled(c)
    want = told(c)
    c.call("select", 0); c.call("json.set", "doc", "$", "[1]")
    assert b"all good: " in run("check", s.dir)  # while it runs
    eq(s.stop(), 0)
    assert b"all good: " in run("check", s.dir)
    out = tempfile.mkdtemp(prefix="bloodkv-test-") + "/dump.rdb"
    assert b"left out" not in run("export", "--modules", out, s.dir)
    with Server("--import", out) as b: eq(b.client().call("json.get", "doc"), b"[1]")
    assert b"left out 1 keys with JSON" in run("export", out, s.dir)
    # The folder with or without --dir, before or after the rest, but only one, and nothing passes in silence.
    for a in (["check", "--dir", s.dir], ["export", "--dir", s.dir, out], ["export", out, "--dir", s.dir]): run(*a)
    for a in (["check", "--dir"], ["check", s.dir, "more"], ["check", "--dir", s.dir, s.dir], ["check", "--to", "-1m", s.dir], ["export", "--dir", s.dir], ["export", out, s.dir, "more"]): run(*a, code=1)
    assert b"cannot read /nonexistent" in subprocess.run([BIN, "check", "--dir", "/nonexistent"], capture_output=True).stderr
    with Server("--import", out) as b: eq(told(b.client()), want)
    real = os.environ.get("VALKEY_SERVER") or shutil.which("valkey-server") or shutil.which("redis-server")
    if real and re.search(r"v=(7\.[2-9]|[89])", subprocess.run([real, "--version"], capture_output=True, text=True).stdout): # older ones cannot read the file
        p, port = os.path.dirname(out), rig.free_port()
        v = subprocess.Popen([real, "--port", str(port), "--dir", p, "--save", ""], stdout=subprocess.DEVNULL)
        try:
            r = rig.until(lambda: connected(port))
            rig.until(lambda: b"loading:0" in r.call("info", "persistence"))
            eq(told(r), want)
            r.call("function", "load", "#!lua name=lib\nredis.register_function('seven', function() return 7 end)")
            r.call("rpush", "more", *range(1000)); r.call("select", 0); r.call("save")
            want = told(r)
        finally: v.kill(); v.wait()
        with Server("--import", out) as b:
            eq(told(b.client()), want)
            eq(b.client().call("fcall", "seven", 0), 7)


def connected(port):
    try: return rig.Conn(port)
    except OSError: return None


def test_check_finds_damage():
    s = Server("--appendfsync", "always"); c = s.client()
    for i in range(500): c.call("set", "k%d" % i, "v" * 100)
    s.kill()
    log = [f for f in sorted(os.listdir(s.dir)) if f.startswith("log-")][-1]
    p = os.path.join(s.dir, log)
    good = open(p, "rb").read()
    open(p, "wb").write(good[:-7])
    assert b"cut short" in run("check", s.dir)
    bad = bytearray(good); bad[len(bad) // 3] ^= 1
    open(p, "wb").write(bad)
    assert b"unreadable from byte" in run("check", s.dir, code=1)
    s.start()  # the damage is as recent as a power cut would leave it, so it starts, but keeps everything
    assert 100 < s.client().call("dbsize") < 250; s.stop()
    eq(open(os.path.join(s.dir, "aside-" + log), "rb").read(), bytes(bad))
    for f in os.listdir(s.dir):
        if f.startswith(("log-", "snap-")): os.remove(os.path.join(s.dir, f))
    open(p, "wb").write(good)
    s.start(); eq(s.client().call("dbsize"), 500); s.stop()
    run("check", "/nonexistent", code=1); run("check", tempfile.mkdtemp(prefix="bloodkv-test-"), code=1)


def test_rewind():
    s = Server("--appendfsync", "always"); c = s.client()
    c.call("set", "a", "old"); c.call("rpush", "l", 1, 2)
    time.sleep(1.1); then = int(time.time() * 1000); time.sleep(0.05)
    c.call("set", "a", "new"); c.call("del", "l"); c.call("set", "b", "1")
    out = os.path.join(s.dir, "..", os.path.basename(s.dir) + ".rdb")
    run("rewind", "--to", then, s.dir, code=1)  # not while it runs
    s.stop()
    later = int(time.time() * 1000); time.sleep(0.05)
    run("export", "--at", then, out, s.dir)
    with Server("--import", out) as b: eq((b.client().call("get", "a"), b.client().call("exists", "b")), (b"old", 0))
    assert b"2 keys" in run("rewind", "--to", then, s.dir)
    s.start(); c = s.client()
    eq((c.call("get", "a"), c.call("lrange", "l", 0, -1), c.call("get", "b")), (b"old", [b"1", b"2"], None))
    c.call("set", "after", "1"); s.stop()
    assert b"2 keys" in run("rewind", "--dir", s.dir, "--to", later)  # and forward again
    s.start(); c = s.client()
    eq((c.call("get", "a"), c.call("exists", "l"), c.call("get", "b")), (b"new", 0, b"1")); s.stop()
    run("rewind", s.dir, code=1); run("rewind", "--to", "yesterday", s.dir, code=1)


def test_who_may_read_what_they_write():
    """What rewind writes is for the server, and so for its owner alone. Files that people ask for are as they want files to be."""
    if rig.WINDOWS: return
    old = os.umask(0o022)
    try:
        s = Server("--appendfsync", "always"); c = s.client(); c.call("set", "a", "old"); time.sleep(1.1); then = int(time.time() * 1000); time.sleep(0.05); c.call("set", "a", "new"); s.stop()
        def rights(d): return {n: oct(os.stat(os.path.join(d, n)).st_mode & 0o777) for n in os.listdir(d)}
        was = rights(s.dir); run("rewind", "--to", then, s.dir); now = rights(s.dir); new = set(now) - set(was)
        assert len(new) >= 2, now; eq({now[n] for n in new}, {"0o600"}); eq({n: now[n] for n in was if n in now}, {n: was[n] for n in was if n in now})
        s.start(); eq(s.client().call("get", "a"), b"old"); s.stop()
        with tempfile.TemporaryDirectory() as d:
            run("sql", "COPY (SELECT 1 AS n) TO '%s/x.csv'" % d); run("sql", "COPY (SELECT 1 AS n) TO '%s/x.parquet'" % d); eq(set(rights(d).values()), {"0o644"})
    finally: os.umask(old)


if __name__ == "__main__": main(globals())
