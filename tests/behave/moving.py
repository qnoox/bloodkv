#!/usr/bin/env python3
"""Following a Redis or Valkey server, with one made up here that says just what a test needs, and with a real one
where there is one."""
import shutil, socket, struct, subprocess, tempfile, threading, time
from rig import DEBUG, Err, Server, digest, eq, fails, free_port, main, until

MARK = b"0123456789" * 4
REAL = shutil.which("valkey-server") or shutil.which("redis-server")


def text(b):
    b = b if isinstance(b, bytes) else str(b).encode()
    return (bytes([len(b)]) if len(b) < 64 else b"\x80" + struct.pack(">I", len(b))) + b


def value(k, v, end=None):
    return (b"\xfc" + struct.pack("<q", end) if end else b"") + b"\0" + text(k) + text(v)


def rdb(*parts, head=b"REDIS0011"):
    """A file without a checksum."""
    return head + b"\xfa" + text("redis-ver") + text("7.2.0") + b"\xfe\0" + b"".join(parts) + b"\xff" + b"\0" * 8


def pack(*a):
    return b"*%d\r\n" % len(a) + b"".join(b"$%d\r\n%s\r\n" % (len(x), x) for x in (y if isinstance(y, bytes) else str(y).encode() for y in a))


class Old:
    """A stand-in for Redis. `asked` holds all that BloodKV said, `history` what it is told from offset 100 on."""

    def __init__(self, copy=None, id="a" * 40, mark=True, bits=None, password=None, port=None):
        self.copy, self.id, self.mark, self.bits, self.password = copy or rdb(), id, mark, bits, password
        self.asked, self.history, self.conns, self.acks, self.refuse, self.renamed, self.silent = [], b"", [], [], None, None, False
        # What is said goes to a connection once: with the history when it joins, or after that.
        self.turn = threading.Lock()
        self.s = socket.socket()
        self.s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.s.bind(("127.0.0.1", port or 0)); self.s.listen(8)
        self.port = self.s.getsockname()[1]
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        while True:
            try: c, _ = self.s.accept()
            except OSError: return
            threading.Thread(target=self.serve, args=(c,), daemon=True).start()

    def serve(self, c):
        c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # as Redis does: the copy can be there within a millisecond
        f = c.makefile("rb")
        known = self.password is None
        try:
            while True:
                l = f.readline()
                if not l: return
                a = []
                for _ in range(int(l[1:])):
                    n = int(f.readline()[1:]); a.append(f.read(n)); f.read(2)
                if a[:2] == [b"REPLCONF", b"ACK"]:
                    self.acks.append(int(a[2]))
                    if c not in self.conns: self.join(c, 0)  # only now does it begin to say what changes
                    continue
                self.asked.append(a)
                if a[0] == b"AUTH": known = a[-1] == self.password; c.sendall(b"+OK\r\n" if known else b"-WRONGPASS no\r\n")
                elif a[0] == b"FOLLOW": c.sendall(b"-ERR unknown command 'FOLLOW', with args beginning with: '1' \r\n")
                elif not known: c.sendall(b"-NOAUTH Authentication required.\r\n")
                elif a[0] == b"REPLCONF": c.sendall(b"-ERR Unrecognized REPLCONF option: version\r\n" if a[1] == b"version" else b"+OK\r\n")
                elif a[0] == b"PSYNC" and self.refuse: c.sendall(self.refuse)
                elif a[0] == b"PSYNC" and a[1].decode() == self.id:
                    c.sendall(b"+CONTINUE%s\r\n" % (b" " + self.renamed.encode() if self.renamed else b""))
                    if self.renamed: self.id, self.renamed = self.renamed, None
                    self.join(c, int(a[2]) - 101)
                elif a[0] == b"PSYNC":
                    at = len(self.history)
                    self.put(c, b"\n+FULLRESYNC %s %d\r\n\n" % (self.id.encode(), 100 + at))
                    self.put(c, (b"$EOF:" + MARK + b"\r\n" + self.copy + MARK) if self.mark else b"$%d\r\n" % len(self.copy) + self.copy)
                    self.wait_ack(c, f, at)
        except (OSError, ValueError):
            pass

    def wait_ack(self, c, f, at):
        while True:
            l = f.readline()
            if not l: return
            a = []
            for _ in range(int(l[1:])):
                n = int(f.readline()[1:]); a.append(f.read(n)); f.read(2)
            if c not in self.conns: self.join(c, at)
            self.acks.append(int(a[2]))

    def put(self, c, d):
        if not self.bits: return c.sendall(d)
        c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for i in range(0, len(d), self.bits): c.sendall(d[i:i + self.bits])

    def join(self, c, at):
        """Tells a connection all there is from `at` on, and from now on all that comes."""
        with self.turn: self.conns.append(c); self.put(c, self.history[at:])

    def raw(self, d):
        with self.turn:
            self.history += d
            for c in self.conns:
                try: self.put(c, d)
                except OSError: pass

    def say(self, *cmds):
        for x in cmds: self.raw(pack(*x))

    def drop(self):
        old, self.conns = self.conns, []
        for c in old:
            try: c.shutdown(socket.SHUT_RDWR)
            except OSError: pass  # macOS minds when the other side was first
            c.close()

    def close(self):
        self.s.close(); self.drop()

    @property
    def end(self): return 100 + len(self.history)

    def psyncs(self): return [(a[1].decode(), int(a[2])) for a in self.asked if a[0] == b"PSYNC"]


def info(s, name, section="replication"):
    for l in s.conn().call("INFO", section).decode().splitlines():
        if l.startswith(name + ":"): return l[len(name) + 1:]


def heard(s, old):
    """Waits until everything the old server said has been done."""
    until(lambda: info(s, "slave_repl_offset") == str(old.end) and info(s, "master_link_status") == "up", 10)


def follow(old, *args):
    s = Server("--replicaof", "127.0.0.1", str(old.port), *args)
    heard(s, old)
    return s


def test_it_says_what_a_replica_of_redis_says():
    old = Old(rdb(value("a", 1), value("b", "x" * 100)))
    with follow(old, "--replica-announce-ip", "10.1.2.3") as s:
        said = [[x.decode() for x in a] for a in old.asked]
        eq(said[0][0], "FOLLOW")
        eq(said[1:4], [["REPLCONF", "listening-port", str(s.port)], ["REPLCONF", "ip-address", "10.1.2.3"], ["REPLCONF", "capa", "eof", "capa", "psync2"]])
        eq(said[5], ["PSYNC", "?", "-1"])
        c = s.client()
        eq((c.call("GET", "a"), c.call("GET", "b"), c.call("DBSIZE")), (b"1", b"x" * 100, 2))
        old.say(["SELECT", 0], ["SET", "a", 2], ["PING"])
        heard(s, old)
        eq(c.call("GET", "a"), b"2")
        eq(c.call("ROLE"), [b"slave", b"127.0.0.1", old.port, b"connected", old.end])
        fails(c.call("SET", "a", 3), "READONLY")
        # It asks how far things are, and wants to know at once.
        took = []
        for _ in range(5):
            old.acks.clear(); at = time.time()
            old.say(["REPLCONF", "GETACK", "*"])
            until(lambda: old.end in old.acks, 10); took.append(time.time() - at)
        assert min(took) < 0.5, took
        eq((info(s, "master_software"), info(s, "master_replid_followed"), info(s, "master_commands_left_out"), info(s, "slave_priority")), ("Redis 7.2.0", "a" * 40, "0", "0"))
        eq(c.call("CONFIG", "SET", "replica-priority", 50), "OK")
        until(lambda: info(s, "slave_priority") == "50")


def test_in_bits_and_pieces():
    parts = [value("k%d" % i, "v" * i) for i in range(50)]
    for mark in (True, False):
        for bits in (1, 7, 41):
            old = Old(rdb(*parts), mark=mark, bits=bits)
            with follow(old) as s:
                old.say(["SELECT", 0], ["SET", "n", 1], ["MULTI"], ["INCR", "n"], ["INCR", "n"], ["EXEC"])
                heard(s, old)
                eq((s.client().call("DBSIZE"), s.client().call("GET", "n"), s.client().call("GET", "k49")), (51, b"3", b"v" * 49))
            old.close()


def test_a_password():
    old = Old(password=b"secret")
    with Server("--replicaof", "127.0.0.1", str(old.port)) as s:
        until(lambda: "it wants a password: set masterauth" in s.output())
        eq(s.client().call("CONFIG", "SET", "masterauth", "secret"), "OK")
        heard(s, old)
        eq([a for a in old.asked if a[0] == b"AUTH"], [[b"AUTH", b"secret"]])


def test_after_a_break_it_goes_on_where_it_was():
    old = Old()
    with follow(old) as s:
        c = s.client()
        old.say(["SELECT", 1], ["SET", "n", 1])
        heard(s, old)
        # Half a transaction, and half a command: neither counts yet.
        at = old.end
        old.say(["MULTI"], ["INCR", "n"])
        half = pack("INCR", "n")
        old.raw(half[:9])
        time.sleep(0.2)
        eq(info(s, "slave_repl_offset"), str(at))
        old.drop()
        until(lambda: len(old.psyncs()) == 2)
        eq(old.psyncs()[1], ("a" * 40, at + 1))
        old.raw(half[9:]); old.say(["EXEC"], ["INCR", "n"])
        heard(s, old)
        eq((c.call("SELECT", 1), c.call("GET", "n"), c.call("DBSIZE")), ("OK", b"4", 1))
        # Another replica of the old one took over there: its history has a new name.
        old.renamed = "b" * 40
        old.drop()
        until(lambda: info(s, "master_replid_followed") == "b" * 40)
        old.say(["INCR", "n"]); heard(s, old)
        # And one that knows nothing of it sends all it has.
        old.id, old.copy = "c" * 40, rdb(value("other", 1))
        old.drop()
        until(lambda: info(s, "master_replid_followed") == "c" * 40)
        eq(old.psyncs()[-1][0], "b" * 40)
        eq((c.call("DBSIZE"), c.call("SELECT", 0), c.call("GET", "other")), (0, "OK", b"1"))
        # That way it can also change over to another one with the same history.
        old.say(["SELECT", 0], ["SET", "a", 1]); heard(s, old)
        two = Old(id="c" * 40)
        two.history = old.history
        eq(c.call("REPLICAOF", "127.0.0.1", two.port), "OK")
        heard(s, two)
        eq(two.psyncs(), [("c" * 40, old.end + 1)])
        two.say(["INCR", "a"]); heard(s, two)
        eq(c.call("GET", "a"), b"2")
        # Once on its own, it is not what they had any more.
        eq(c.call("REPLICAOF", "NO", "ONE"), "OK")
        eq(c.call("SET", "mine", 1), "OK")
        eq(c.call("REPLICAOF", "127.0.0.1", two.port), "OK")
        until(lambda: len(two.psyncs()) == 2)
        eq(two.psyncs()[1], ("?", -1))


def test_the_old_server_says_when_a_key_has_run_out():
    """What it sends may come late. Until it says that a key is gone, everything that needs the key works."""
    now = int(time.time() * 1000)
    old = Old(rdb(value("gone", 5, now - 60_000), value("soon", 1, now + 4000), value("kept", 1, now + 4000)))  # two servers have to start in that time
    with follow(old, *DEBUG) as s, Server("--replicaof", "127.0.0.1", str(s.port), *DEBUG) as r:
        c = s.client()
        eq((c.call("GET", "gone"), c.call("EXISTS", "gone"), c.call("GET", "soon")), (None, 0, b"1"))
        time.sleep(max(0, now / 1000 + 4.1 - time.time()))
        eq((c.call("GET", "soon"), c.call("GET", "kept")), (None, None))
        old.say(["SELECT", 0], ["INCR", "gone"], ["PERSIST", "gone"], ["INCR", "kept"], ["INCR", "kept"], ["PERSIST", "kept"], ["DEL", "soon"])
        heard(s, old)
        eq((c.call("GET", "gone"), c.call("GET", "kept"), c.call("TTL", "kept"), c.call("GET", "soon")), (b"6", b"3", -1, None))
        # Times that have passed before they get here.
        old.say(["SET", "a", 1, "PXAT", now - 5000], ["INCR", "a"], ["RENAME", "a", "b"], ["PEXPIREAT", "b", now + 60_000], ["HSET", "h", "f", 1], ["PEXPIREAT", "h", now - 9000], ["HINCRBY", "h", "f", 4], ["PERSIST", "h"])
        old.say(["MULTI"], ["SET", "x", 1, "PXAT", now - 5000], ["INCR", "x"], ["SWAPDB", 0, 1], ["SELECT", 1], ["INCR", "x"], ["PERSIST", "x"], ["EXEC"])
        heard(s, old)
        eq((c.call("SELECT", 1), c.call("GET", "b"), c.call("HGET", "h", "f"), c.call("GET", "x"), info(s, "master_commands_left_out")), ("OK", b"2", b"5", b"3", "0"))
        # The same with a replica of this one, now and after a restart.
        until(lambda: digest(r.client()) == digest(s.client()))
        eq(r.client().call("INFO", "keyspace"), s.client().call("INFO", "keyspace"))
        # Alone, it looks at the clock itself.
        old.say(["SET", "late", 1, "PX", 1], ["SET", "late2", 1, "PXAT", now - 5]); heard(s, old)
        c.call("SELECT", 1)
        n = c.call("DBSIZE")
        eq(c.call("REPLICAOF", "NO", "ONE"), "OK")
        until(lambda: c.call("DBSIZE") == n - 2)
        until(lambda: r.client().call("INFO", "keyspace") == s.client().call("INFO", "keyspace"))


def test_what_does_not_exist_here_is_left_out_and_counted():
    now = int(time.time() * 1000)
    arr = b"\x1c" + text("arr") + b"\x01\x00" + b"\x05\x00" + text("x")
    members = b"\x23" + text("run") + struct.pack("<q", now) + b"\x02" + b"\x00" + text("a") + b"\x05" + text("b")
    bitmap = b"\x21" + text("bits") + b"\x05" + text(struct.pack("<QIIIHHIHH", 1, 0, 12346, 1, 0, 1, 16, 9, 33))
    old = Old(rdb(b"\xf1" + value("a", 1), arr, members, bitmap, head=b"REDIS0017"))
    with follow(old) as s:
        c = s.client()
        eq((sorted(c.call("KEYS", "*")), sorted(c.call("SMEMBERS", "run")), c.call("GET", "bits")), ([b"a", b"bits", b"run"], [b"a", b"b"], b"\0\x40\0\0\x40"))
        eq(info(s, "master_values_left_out"), "1 of the kind array, 1 of the kind time for a member of a set")
        old.say(["SELECT", 0], ["ARSET", "arr", 1, "x"], ["ARSET", "arr", 1, "x"], ["LPUSH", "a", 1], ["MULTI"], ["INCR", "a"], ["LPUSH", "a", 1], ["NOSUCH"], ["INCR", "a"], ["EXEC"], ["SHUTDOWN"], ["DEBUG", "SLEEP", 9], ["CONFIG", "SET", "requirepass", "x"], ["INCR", "a"])
        heard(s, old)
        eq((c.call("GET", "a"), info(s, "master_commands_left_out")), (b"4", "8"))
        out = s.output()
        assert out.count("sent arset") == 1 and "left out here: it does not exist here" in out and "lpush: WRONGTYPE" in out, out


def test_what_cannot_be_read_is_said():
    for copy, why in ((rdb(value("a", 1))[:-20] + b"\x77" * 20, "the file is damaged"), (b"nonsense", "the file is damaged"), (b"NONSENSE" * 5, "this is no .rdb file"),
                      (rdb(value("a", 1), b"\xfe\x1e", value("b", 1)), "it has a database 30: start with more --databases"), (rdb(value("a", 1))[:-8] + b"\x01" * 8, "the checksum is wrong")):
        old = Old(copy)
        with Server("--replicaof", "127.0.0.1", str(old.port)) as s:
            until(lambda: "cannot take over the copy" in s.output())
            assert why in s.output(), s.output()
            eq((s.client().call("DBSIZE"), info(s, "master_link_status")), (0, "down"))
        old.close()
    old = Old(rdb(value("a", 1)))
    with follow(old) as s:
        # What came next would be about the wrong data.
        old.say(["SELECT", 30], ["SET", "a", 2])
        until(lambda: "it uses database 30: start with more --databases" in s.output())
        eq(s.client().call("GET", "a"), b"1")
    for said, why in ((b"-ERR unknown command 'PSYNC'\r\n", "it is no BloodKV server, and does not let us follow it"), (b"-NOPERM this user has no permissions\r\n", "NOPERM"), (b"+HELLO\r\n", "makes no sense"), (b"-NOMASTERLINK Can't SYNC\r\n", "NOMASTERLINK")):
        old = Old(); old.refuse = said
        with Server("--replicaof", "127.0.0.1", str(old.port)) as s:
            until(lambda: why in s.output())


def test_own_data_goes_and_can_be_looked_at_still():
    old = Old(rdb(value("theirs", 1)))
    with Server() as s:
        c = s.client()
        c.call("SET", "ours", 1); c.call("SET", "theirs", "no")
        time.sleep(0.3)  # Nothing happens for a while, and that is known, too.
        t = int(time.time() * 1000)
        time.sleep(0.05)
        eq(c.call("REPLICAOF", "127.0.0.1", old.port), "OK")
        heard(s, old)
        eq((c.call("GET", "ours"), c.call("GET", "theirs"), c.call("ASOF", t, "GET", "ours")), (None, b"1", b"1"))


def test_clients_and_replicas_hear_of_it():
    old = Old(rdb(value("a", 1)))
    with follow(old) as s, Server("--replicaof", "127.0.0.1", str(s.port)) as r:
        subs = []
        for x in (s, r):
            c = x.conn(); c.send("SUBSCRIBE", "news"); c.read(); subs.append(c)
        until(lambda: r.client().call("GET", "a") == b"1")
        watch, cached = s.client(), s.conn(resp3=True)
        cached.call("CLIENT", "TRACKING", "ON"); cached.call("GET", "a")
        watch.call("WATCH", "a")
        old.say(["SELECT", 0], ["PUBLISH", "news", "hello"], ["SET", "a", 2])
        for c in subs: eq(c.read(), [b"message", b"news", b"hello"])
        eq(cached.read(), [b"invalidate", [b"a"]])
        watch.call("MULTI"); watch.call("GET", "a")
        eq(watch.call("EXEC"), None)
        until(lambda: r.client().call("GET", "a") == b"2")


def test_a_busy_script_does_not_stop_it_for_good():
    old = Old(rdb(value("a", 1)))
    with follow(old, "--busy-reply-threshold", "50") as s:
        c = s.conn(timeout=30)
        c.send("EVAL_RO", "local n = 0 for i = 1, 60000000 do n = n + i end return redis.call('get', 'a')", 0)
        time.sleep(0.1)
        old.say(["SELECT", 0], ["SET", "a", 2], ["EVAL", "return redis.call('incr', KEYS[1])", 1, "a"], ["SCRIPT", "LOAD", "return 7"], ["FUNCTION", "LOAD", "#!lua name=l\nredis.register_function{function_name='f', callback=function() return 5 end, flags={'no-writes'}}"])
        eq(c.read(), b"1")
        heard(s, old)
        eq((c.call("GET", "a"), c.call("FCALL_RO", "f", 0), c.call("SCRIPT", "EXISTS", "56d9f8b1f1b1b3a4c7b2e1b8f4bdb3cc2f8d7e93")), (b"3", 5, [0]))


def test_from_a_bloodkv_server_to_redis_and_back():
    old = Old(rdb(value("a", "old")))
    with Server() as p, Server() as s:
        p.client().call("SET", "a", "new")
        c = s.client()
        for _ in range(2):
            eq(c.call("REPLICAOF", "127.0.0.1", p.port), "OK")
            until(lambda: c.call("GET", "a") == b"new")
            eq(info(s, "master_software"), None)
            eq(c.call("REPLICAOF", "127.0.0.1", old.port), "OK")
            until(lambda: c.call("GET", "a") == b"old")
        eq({x for x, _ in old.psyncs()}, {"?"})


def as_sentinel(s, host, port):
    """Does what a Sentinel does to make a server a replica."""
    c = s.conn()
    c.call("CLIENT", "SETNAME", "sentinel-0123abcd-cmd")
    c.call("MULTI")
    first = c.call("SLAVEOF", host, port)
    for x in (["CONFIG", "REWRITE"], ["CLIENT", "KILL", "TYPE", "normal"], ["CLIENT", "KILL", "TYPE", "pubsub"]): c.call(*x)
    return first, c.call("EXEC")


def test_sentinels_of_the_old_server_cannot_fetch_it_back():
    """They take it for a replica that has lost its way. What was written since would be gone."""
    old = Old(rdb(value("a", 1)))
    with follow(old) as s:
        c = s.client()
        # As long as it follows, they may tell it whom.
        two = Old(rdb(value("a", 1)), id=old.id); two.history = old.history
        eq(as_sentinel(s, "127.0.0.1", two.port)[0], "QUEUED")
        until(two.psyncs)  # until then, INFO still speaks of the first one, which is just as far
        heard(s, two)
        c = s.client()
        eq(c.call("REPLICAOF", "NO", "ONE"), "OK")
        eq(c.call("SET", "precious", 1), "OK")
        # Nothing happens at all, and nobody is cut off.
        for _ in range(2):
            first, done = as_sentinel(s, "127.0.0.1", two.port)
            fails(first, "ERR this server has moved away"); fails(done, "EXECABORT")
        until(lambda: "a Sentinel wants this server to follow 127.0.0.1 %d, which is Redis" % two.port in s.output())
        eq(s.output().count("a Sentinel wants"), 1)
        eq((c.call("GET", "precious"), c.call("SET", "precious", 2), info(s, "role")), (b"1", "OK", "master"))
        # One it has not heard of: it has to look first who that is. The same after a restart.
        eq(as_sentinel(s, "127.0.0.1", old.port)[0], "QUEUED")
        until(lambda: s.output().count("a Sentinel wants") == 2)
        until(lambda: info(s, "role") == "master")
        eq((s.client().call("GET", "precious"), s.client().call("SET", "precious", 3), s.client().call("CONFIG", "GET", "replicaof")), (b"2", "OK", [b"replicaof", b""]))
        s.stop(); s.args = []; s.start()
        eq(as_sentinel(s, "127.0.0.1", two.port)[0], "QUEUED")
        until(lambda: s.output().count("a Sentinel wants") == 3 and info(s, "role") == "master")
        eq(s.client().call("GET", "precious"), b"3")
        eq(len(two.psyncs()), 1)
        # Another BloodKV server is fine: that is how one comes back after a failover.
        with Server() as p:
            p.client().call("SET", "theirs", 1)
            eq(as_sentinel(s, "127.0.0.1", p.port)[0], "QUEUED")
            until(lambda: s.client().call("GET", "theirs") == b"1")
        # And whoever really wants it can have it.
        c = s.client()
        eq(c.call("REPLICAOF", "NO", "ONE"), "OK")
        eq(c.call("REPLICAOF", "127.0.0.1", two.port), "OK")
        until(lambda: c.call("EXISTS", "theirs") == 0 and c.call("GET", "a") == b"1")


def test_without_files_of_its_own():
    old = Old(rdb(value("a", 1)))
    with follow(old, "--appendonly", "no", "--save", "") as s:
        old.say(["SELECT", 0], ["INCR", "a"]); heard(s, old)
        c = s.client()
        eq(c.call("GET", "a"), b"2")
        eq((c.call("REPLICAOF", "NO", "ONE"), c.call("CONFIG", "SET", "appendonly", "yes")), ("OK", "OK"))
        until(lambda: info(s, "aof_enabled", "persistence") == "1")
        c.call("SET", "b", 1); c.call("WAITAOF", 1, 0, 3000)
        s.kill(); s.args = ["--appendonly", "yes"]; s.start()
        eq((s.client().call("GET", "a"), s.client().call("GET", "b")), (b"2", b"1"))


def real(*args):
    port, d = free_port(), tempfile.mkdtemp(prefix="bloodkv-test-")
    p = subprocess.Popen([REAL, "--port", str(port), "--dir", d, "--save", "", "--repl-diskless-sync-delay", "0", *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    s = Server.__new__(Server)
    s.port = port
    def ready():
        try: return s.conn().call("PING") is not None
        except OSError: return False
    until(ready)
    return p, d, s


def test_with_a_real_one():
    if not REAL: return print("     left out: neither valkey-server nor redis-server found")
    p, d, them = real("--requirepass", "p w", "--masterauth", "p w")
    try:
        t = them.client("p w")
        t.call("ACL", "SETUSER", "mover", "on", ">x", "+psync", "+replconf", "+ping")
        t.call("SET", "a", 1); t.call("RPUSH", "l", *range(1000)); t.call("SELECT", 5); t.call("HSET", "h", "f", 1); t.call("PEXPIRE", "h", 100000)
        with Server("--replicaof", "127.0.0.1", str(them.port), "--masteruser", "mover", "--masterauth", "x") as s:
            until(lambda: info(s, "master_link_status") == "up", 10)
            c = s.client(); c.call("SELECT", 5)
            eq((c.call("PEXPIRETIME", "h"), c.call("SELECT", 0), c.call("LLEN", "l")), (t.call("PEXPIRETIME", "h"), "OK", 1000))
            t.call("MULTI"); t.call("HSET", "h", "g", 2); t.call("SELECT", 0); t.call("INCR", "a"); t.call("EXEC")
            t.call("EVAL", "redis.call('incr', 'a') redis.call('incr', 'b')", 0)
            eq(t.call("WAIT", 1, 5000), 1)
            eq((c.call("GET", "a"), c.call("GET", "b")), (b"3", b"1"))
            # Everybody moves over: first nothing new comes in there, then it is done here.
            eq(c.call("REPLICAOF", "NO", "ONE"), "OK")
            eq((c.call("INCR", "a"), t.call("GET", "a")), (4, b"3"))
    finally:
        p.terminate(); p.wait(); shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    main(globals())
