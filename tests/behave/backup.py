#!/usr/bin/env python3
"""Backups: `backup` as a setting and as a program, `restore`, to a folder and to a stand-in for S3 (tests/s3.py)."""
import calendar, glob, json, os, random, re, shutil, signal, ssl, subprocess, tempfile, threading, time, urllib.request
import rig
from rig import BIN, eq, fails, main, until
from s3 import S3, EMPTY, signature

ROOT = tempfile.mkdtemp(prefix="bloodkv-backup-")
rig.atexit.register(lambda: rig.FAILED or shutil.rmtree(ROOT, ignore_errors=True))
for k in list(os.environ):
    if k.startswith("AWS_"): del os.environ[k]


def new(name="x"): return tempfile.mkdtemp(prefix=name + "-", dir=ROOT)
def read(path):
    with open(path, "rb") as f: return f.read()
def write(path, d):
    with open(path, "wb") as f: f.write(d)


def run(*args, code=0, env=None, timeout=60):
    p = subprocess.run([BIN, *map(str, args)], capture_output=True, timeout=timeout, env={**os.environ, **(env or {})})
    out = (p.stdout + p.stderr).decode()
    assert p.returncode == code, (args, p.returncode, out[-1500:])
    return out


class Server(rig.Server):
    def __init__(self, *args, env=None, **kw):
        self.env = env or {}
        super().__init__("--enable-debug-command", "yes", *args, **kw)

    def start(self, wait=True):
        had = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)
        try: super().start(wait)
        finally:
            for k, v in had.items():
                if v is None: del os.environ[k]
                else: os.environ[k] = v

    def info(self):
        return dict(l.split(":", 1) for l in self.conn().call("info", "backup").decode().split("\r\n") if ":" in l)

    def caught_up(self, seconds=30):
        """Waits until everything of now is in the backup."""
        now = time.time()
        until(lambda: float(self.info()["backup_covers_until"]) > now + 1 and self.info()["backup_status"] == "ok", seconds)


def digest(dir):
    """What a server makes of a folder."""
    s = Server(dir=dir)
    try:
        c = s.conn()
        return c.call("dbsize"), c.call("debug", "digest")
    finally:
        eq(s.stop(), 0)


class Writer(threading.Thread):
    """Changes all kinds of things all the time, and remembers what was there at some moments."""

    def __init__(self, s, seed=0, big=0):
        super().__init__(daemon=True)
        self.s, self.r, self.end, self.seen, self.n, self.big = s, random.Random(seed), False, [], 0, big
        self.start()

    def some(self):
        r, k = self.r, "k%d" % self.r.randrange(3000)
        self.n += 1
        return r.choice([
            lambda: ("set", k, "v%d" % self.n * r.randrange(1, 40)), lambda: ("set", k, r.randbytes(self.big or 100)), lambda: ("del", k),
            lambda: ("incr", "n"), lambda: ("rpush", "l:" + k, self.n, self.n), lambda: ("lpop", "l:" + k), lambda: ("hset", "h:" + k, self.n % 50, self.n),
            lambda: ("sadd", "s:" + k, self.n), lambda: ("zadd", "z:" + k, self.n, self.n % 99), lambda: ("xadd", "x", "maxlen", 100, "*", "a", self.n), lambda: ("set", "e:" + k, 1, "ex", 100_000)])()

    def run(self):
        c = None
        while not self.end:
            try:
                c = c or self.s.conn()
                if c.call("ping") != "PONG": raise OSError
                for x in c.many([self.some() for _ in range(self.r.randrange(1, 200))]): assert not isinstance(x, rig.Err), x
                if self.r.random() < 0.05:
                    time.sleep(0.03)
                    d = c.call("debug", "digest")
                    t = time.time_ns() // 1_000_000
                    # What is not on the disk yet when the server gets killed was never there.
                    if c.call("waitaof", 1, 0, 5000)[0] == 1: self.seen.append((t, d))
                    time.sleep(0.01)
            except (OSError, EOFError): c = None; time.sleep(0.02)
            time.sleep(0.003)

    def stop(self): self.end = True; self.join(20)


def compare(w, to, more=(), env=None, n=4, dirs=None):
    """Brings back moments that the writer remembers, and compares."""
    r = random.Random(1)
    for t, want in sorted(r.sample(w.seen, min(n, len(w.seen)))) + [w.seen[-1]]:
        d = new("back")
        run("restore", to, d + "/new", "--at", t, *more, env=env)
        eq((t, digest(d + "/new")[1]), (t, want))
        shutil.rmtree(d)


def life(to, args=(), env=None, trouble=None):
    """Writes, gets killed now and then, and has everything in the backup."""
    s = Server("--backup", to, "--backup-interval", "1", "--auto-aof-rewrite-min-size", "300kb", "--auto-aof-rewrite-percentage", "50", *args, env=env)
    try:
        w = Writer(s)
        for i in range(4):
            time.sleep(random.uniform(0.7, 2.5))
            if i == 1: s.conn().call("bgrewriteaof")
            if i > 1: s.kill(); s.start()
        if trouble: trouble()
        time.sleep(1)
        w.stop()
        time.sleep(0.05)
        c = s.conn()
        w.seen.append((time.time_ns() // 1_000_000, c.call("debug", "digest")))
        eq(s.stop(), 0)  # which copies the rest
        compare(w, to, args, env)
        d = new("last") + "/d"
        run("restore", to, d, *args, env=env)
        eq(digest(d)[1], w.seen[-1][1])
        assert len(w.seen) > 3
        return w
    finally: s.stop()


# ---- the setting ----

def test_a_folder_gets_everything():
    to = new("dest")
    w = life(to)
    one = os.listdir(to)
    eq(len(one), 1)
    names = sorted(os.listdir(os.path.join(to, one[0])))
    assert any(n.startswith("snap-") for n in names) and any(n.startswith("log-") for n in names), names
    eq([n for n in names if n.endswith(".tmp")], [])
    if not rig.WINDOWS: eq(os.stat(os.path.join(to, one[0], names[0])).st_mode & 0o777, 0o600)
    said = run("backup", "--list", to)
    assert "any moment from" in said and "%d files" % len(names) in said, said


def test_the_signature_as_published():
    """Or the stand-in and we could be wrong in the same way."""
    key, day, host = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "20130524T000000Z", "examplebucket.s3.amazonaws.com"
    h = {"host": host, "range": "bytes=0-9", "x-amz-content-sha256": EMPTY, "x-amz-date": day}
    eq(signature(key, "us-east-1", day, "GET", "/test.txt", [], h, sorted(h), EMPTY), "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")
    del h["range"]
    eq(signature(key, "us-east-1", day, "GET", "/", [("prefix", "J"), ("max-keys", "2")], h, sorted(h), EMPTY), "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7")


def test_s3_gets_everything_whatever_happens():
    dice = random.Random(5)
    ills = {"PUT": ["503", "500", "429", "reset", "cut", "half", "forget", "slow"], "GET": ["503", "reset", "cut", "500"], "DELETE": ["500", "cut"]}
    with S3(page=3) as s3:
        s3.trouble = lambda how, key: dice.choice(ills.get(how, ["cut"])) if dice.random() < 0.15 else None
        def calm(): s3.trouble = lambda how, key: dice.choice(["503", "reset", "half", "short"]) if dice.random() < 0.05 else None
        life("s3://kv/some/where", s3.args(), s3.env(), calm)
        eq([x for x in s3.refused if x[0] not in (500, 503, 429) and x[1] != "NoSuchKey"], [])  # to look for what may have arrived is fine
        assert all(n.startswith("some/where/") for n in s3.names())
        assert "any moment from" in run("backup", "--list", "s3://kv/some/where", *s3.args(), env=s3.env())


def test_when_the_destination_is_away():
    with S3() as s3:
        s3.close()
        with Server("--backup", "s3://kv", "--backup-interval", "1", "--history-hours", "0", *s3.args(), env=s3.env()) as s:
            c = s.conn()
            t = time.time()
            for i in range(300): eq(c.call("set", "a%d" % i, i), "OK")
            assert time.time() - t < 5
            until(lambda: s.info()["backup_status"] == "failing", 20)
            for i in range(3):  # what is not copied yet has to stay, whatever `history-hours` says
                c.many([("set", "b%d" % j, "x" * 1000 * i) for j in range(300)])
                eq(c.call("bgrewriteaof").split()[0], "Background")
                until(lambda: b"aof_rewrite_in_progress:0" in c.call("info", "persistence"), 10)
            x = until(lambda: s.info() if int(s.info()["backup_failures"]) > 1 else None, 40)
            assert "cannot reach 127.0.0.1:" in x["backup_last_error"], x
            eq((x["backup_failing"], x["backup_covers_until"]), ("1", "0")); assert int(x["backup_lag_seconds"]) >= 1, x
            eq(s.output().count("cannot copy to s3://kv at the moment"), 1)
            want = c.call("debug", "digest")
            s3.open()
            until(lambda: "copies to s3://kv work again" in s.output(), 60)
            s.caught_up()
            eq((s.info()["backup_failing"], s.info()["backup_lag_seconds"]), ("0", "0"))
        d = new() + "/d"
        run("restore", "s3://kv", d, *s3.args(), env=s3.env())
        eq(digest(d)[1], want)
        said = run("backup", "--list", "s3://kv", *s3.args(), env=s3.env())
        eq((said.count("any moment from"), said.count("moment")), (1, 1))  # there is no gap


def test_state_for_monitoring():
    to = new("dest")
    with Server("--backup", to, "--backup-interval", "1") as s:
        c = s.conn(); c.call("set", "a", 1); s.caught_up()
        x = s.info()
        assert re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{8}/log-.*", x["backup_last_file"]), x
        eq((x["backup_destination"], x["backup_last_error"], x["backup_failures"]), (to, "", "0"))
        assert int(x["backup_files_copied"]) >= 1 and int(x["backup_bytes_copied"]) > 0 and time.time() - int(x["backup_last_file_time"]) < 30
        t = urllib.request.urlopen("http://127.0.0.1:%d/metrics" % s.port).read().decode()
        for n in ("bloodkv_backup_lag_seconds 0", "bloodkv_backup_failing 0", "bloodkv_backup_covers_until 1", 'bloodkv_backup_info{destination="%s",status="ok",last_file="%s",last_error=""} 1' % (to, x["backup_last_file"])): assert n in t, (n, t)
        # A disk that is not there any more
        os.rename(to, to + ".away"); c.call("set", "a", 2)
        x = until(lambda: s.info() if s.info()["backup_failing"] == "1" else None, 10)
        assert "there is no folder %s (is its disk mounted?)" % to in x["backup_last_error"], x
        assert not os.path.exists(to)
        os.rename(to + ".away", to); s.caught_up()
        eq(s.output().count("work again"), 1)
    with Server() as s: assert "backup" not in s.conn().call("info").decode().lower()


def test_nobody_sees_the_keys():
    with S3(token="t0ken/==") as s3:
        conf = new() + "/kv.conf"
        write(conf, ("backup s3://kv/p\nbackup-interval 1\ns3-endpoint %s\ns3-access-key-id %s\ns3-secret-access-key %s\ns3-session-token wr0ng\n" % (s3.url, s3.key, s3.secret)).encode())
        os.chmod(conf, 0o600)
        with Server(conf=conf) as s:
            c, m = s.conn(), s.conn()
            m.call("monitor")
            until(lambda: s.info()["backup_failing"] == "1", 20)
            assert "InvalidToken" in s.info()["backup_last_error"], s.info()
            eq(c.call("config", "get", "s3-*")[1::2].count(b"(hidden)"), 3)
            c.call("config", "set", "slowlog-log-slower-than", 0)
            eq(c.call("config", "set", "s3-session-token", s3.token), "OK")  # new keys work without a restart
            s.caught_up()
            eq(c.call("config", "rewrite"), "OK")
            assert s3.token in open(conf).read() and s3.secret in open(conf).read()
            c.call("set", "last", "word")
            seen = repr(c.call("slowlog", "get", 100)) + repr(c.call("info", "everything")) + repr(c.call("config", "get", "*")) + s.output()
            time.sleep(0.1); m.s.settimeout(1)
            seen += m.s.recv(1 << 20).decode()
            assert "last" in seen
            for x in (s3.key, s3.secret, s3.token, "wr0ng", "do not show me"): assert x not in seen, x
            fails(c.call("config", "set", "backup", "/tmp"), "ERR")
        s3.secret += "x"
        said = run("backup", "--list", "s3://kv/p", "--config", conf, code=1)
        assert "the secret access key is wrong" in said and s3.secret[:-1] not in said and s3.key not in said, said
        said = run("restore", "s3://kv/p", new() + "/d", "--config", conf, "--s3-secret-access-key", s3.secret)
        assert "brought back" in said


def test_settings_that_make_no_sense():
    d = new()
    os.makedirs(d + "/in/it")
    for args, want in [
            (["--backup", "s3://kv"], "AWS_ACCESS_KEY_ID"), (["--backup", "gs://kv/x"], "s3://bucket/path"), (["--backup", "s3://"], "bucket"), (["--backup", "s3://me:s3cr3t@kv/x"], "an address with an @"), (["--backup", d], "would be lost together with it"), (["--backup", d + "/in/it"], "would be lost together with it"), (["--backup", d, "--backup-interval", "0"], "backup-interval"),
            (["--backup", "s3://kv", "--s3-access-key-id", "a", "--s3-secret-access-key", "b", "--s3-endpoint", "http://a:b"], "s3-endpoint")]:
        said = run("--port", rig.free_port(), "--dir", d, *args, code=1)
        assert want in said and "s3cr3t" not in said, (want, said)


# ---- S3 in its varieties ----

def test_ways_to_find_a_bucket():
    d = new("data")
    s = Server(dir=d); s.conn().call("set", "a", "b"); eq(s.stop(), 0)
    def there_and_back(s3, name, *more):
        run("backup", name, "--dir", d, "--once", *more, env=s3.env())
        to = new() + "/d"
        run("restore", name, to, *more, env=s3.env())
        eq(digest(to)[0], 1)
        eq(s3.refused, [])
    with S3() as s3:
        there_and_back(s3, "s3://kv", "--s3-endpoint", s3.url)
        there_and_back(s3, "s3://kv/ a&b/ü+%/", "--s3-endpoint", s3.url + "/")
        assert any(n.startswith(" a&b/ü+%/") for n in s3.names())
        said = run("backup", "s3://other", "--dir", d, "--once", *s3.args(), env=s3.env(), code=1)
        assert "there is no bucket called other" in said, said
    # The bucket as a part of the host name: 127 at the host 0.0.1
    with S3(bucket="127", by_host=True) as s3: there_and_back(s3, "s3://127/x", "--s3-path-style", "no", "--s3-endpoint", s3.url.replace("127.0.0.1", "0.0.1"))
    # Another region than we think. The answer says which.
    with S3(zone="eu-west-3") as s3:
        said = run("backup", "s3://kv", "--dir", d, "--once", "--s3-endpoint", s3.url, env=s3.env())
        eq({x[1] for x in s3.refused}, {"AuthorizationHeaderMalformed"})
        assert "everything up to" in said
    with S3(key="x") as s3:
        s3.trouble = lambda how, key: "page"
        assert "not as S3 does" in run("backup", "s3://kv", "--dir", d, "--once", *s3.args(), env=s3.env(), code=1)
    # As other programs have it
    with S3(token="abc") as s3: run("backup", "s3://kv", "--dir", d, "--once", env={**s3.env(), "AWS_ENDPOINT_URL_S3": s3.url, "AWS_REGION": "us-east-1"}); eq(s3.refused, [])


def test_encrypted_and_only_to_the_right_one():
    if not shutil.which("openssl"): print("left out: no openssl command to make certificates with"); return
    d = new("certs")
    def openssl(*a, input=None):
        p = subprocess.run(["openssl", *a], cwd=d, input=input, capture_output=True); assert p.returncode == 0, p.stderr
        return p.stdout
    def certificate(ca, name, names):
        if not os.path.exists("%s/%s.crt" % (d, ca)): openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", ca + ".key", "-out", ca + ".crt", "-days", "30", "-subj", "/CN=" + ca, "-addext", "basicConstraints=critical,CA:TRUE")
        write(d + "/ext", b"subjectAltName=" + names.encode())
        ask = openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", name + ".key", "-subj", "/CN=" + name)
        openssl("x509", "-req", "-CA", ca + ".crt", "-CAkey", ca + ".key", "-set_serial", "7", "-days", "30", "-extfile", "ext", "-out", name + ".crt", input=ask)
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain("%s/%s.crt" % (d, name), "%s/%s.key" % (d, name))
        return c
    good, other = certificate("ca", "good", "IP:127.0.0.1,DNS:localhost"), certificate("ca", "other", "DNS:elsewhere.example.com")
    with S3(tls=good) as s3:
        life("s3://kv/x", [*s3.args(), "--s3-ca-cert-file", d + "/ca.crt"], s3.env())
        eq(s3.refused, [])
        ask = ["backup", "--list", "s3://kv/x"]
        said = run(*ask, *s3.args(), env=s3.env(), code=1)  # the system does not know who that is
        assert "certificate" in said, said
        n = len(s3.asked)
        certificate("stranger", "fake", "IP:127.0.0.1")
        run(*ask, *s3.args(), "--s3-ca-cert-file", d + "/stranger.crt", env=s3.env(), code=1)
        eq(len(s3.asked), n)
    with S3(tls=other) as s3:
        said = run(*ask, *s3.args(), "--s3-ca-cert-file", d + "/ca.crt", env=s3.env(), code=1)
        assert "certificate" in said and s3.asked == [], said
    # A name without http:// means https
    with S3() as s3: run(*ask, "--s3-endpoint", "127.0.0.1:%d" % s3.port, env=s3.env(), code=1); eq(s3.asked, [])


# ---- the program ----

def test_the_program_next_to_a_server():
    to = new("dest")
    with Server() as s:
        w = Writer(s)
        p = subprocess.Popen([BIN, "backup", to, "--dir", s.dir, "--interval", "1"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            for _ in range(3): time.sleep(random.uniform(0.5, 1.5)); p.kill(); p.wait(); p = subprocess.Popen([BIN, "backup", to, "--dir", s.dir, "--interval", "1"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            eq(s.conn().call("bgrewriteaof").split()[0], "Background")
            time.sleep(2)
            w.stop(); time.sleep(2.5)
        finally: p.kill(); out = p.communicate()[0].decode()
        assert "copying %s to %s every 1 seconds" % (s.dir, to) in out and "everything up to" in out, out
        compare(w, to)
        assert "everything is there already" in run("backup", to, "--dir", s.dir, "--once")
        eq(len(os.listdir(to)), 1)


def test_a_tool_that_gets_wrong_words():
    d, data = new(), new("data")
    s = Server(dir=data); s.conn().call("set", "a", 1); eq(s.stop(), 0)
    run("backup", d, "--dir", data, "--once")
    for args, want in [(["backup"], "say where to"), (["restore", d], "say from where"), (["backup", d, "--at", "-5m"], "--at"), (["backup", d, "--dir", d + "/no"], "no"), (["restore", d, d + "/a", "--once"], "--once"),
                       (["backup", d, "--port", "1"], "no option --port"), (["backup", d, "--interval", "x", "--dir", data], "interval"), (["restore", d, d + "/a", "--at", "soon"], "a time is"), (["restore", d + "/no", d + "/a"], "there is no folder"),
                       (["restore", data, new() + "/a"], "there is no backup in"), (["backup", "--list", new()], "there is nothing in"), (["restore", d, d + "/a", "--at", int(time.time()) + 1000], "yet to come"), (["restore", d, d + "/a", "--at", "2001-01-01T00:00:00Z"], "the backup begins at")]:
        said = run(*args, code=1)
        assert want in said, (args, said)
    assert "bloodkv restore DESTINATION DIR" in run("backup", "--help") and "bloodkv backup" in run("--help")


def test_a_folder_with_something_in_it_is_left_alone():
    d, data = new(), new("data")
    s = Server(dir=data); s.conn().call("set", "a", 1); eq(s.stop(), 0)
    run("backup", d, "--dir", data, "--once")
    to = new()
    write(to + "/mine", b"x")
    assert "not empty" in run("restore", d, to, code=1)
    eq(os.listdir(to), ["mine"])
    assert "not empty" in run("restore", d, data, code=1)
    os.remove(to + "/mine"); os.mkdir(to + "/lost+found")  # a disk of its own
    os.mkdir(to + "/restoring"); write(to + "/restoring/log-0000000000000001", b"x")  # and one that was cut off
    run("restore", d, to)
    assert not os.path.exists(to + "/restoring")
    eq(digest(to)[0], 1)


# ---- what may be wrong there ----

def pieces(to):
    one, = os.listdir(to)
    return [os.path.join(to, one, n) for n in sorted(os.listdir(os.path.join(to, one)))]


def test_damage_is_noticed():
    to = new("dest")
    with Server("--backup", to, "--backup-interval", "1") as s:
        c = s.conn()
        c.many([("set", "a%d" % i, os.urandom(3000)) for i in range(1000)]); time.sleep(0.05)
        first = c.call("debug", "digest"); t1 = time.time_ns() // 1_000_000; time.sleep(0.05); s.caught_up()
        c.call("bgrewriteaof"); until(lambda: len([p for p in pieces(to) if "/snap-" in p]) == 1, 20); s.caught_up()
        c.many([("set", "b%d" % i, os.urandom(3000)) for i in range(1000)]); time.sleep(0.05)
        want = c.call("debug", "digest"); s.caught_up()
    good = {p: read(p) for p in pieces(to)}
    logs, snap = [p for p in good if "/log-" in p], [p for p in good if "/snap-" in p][0]
    def restored(code, *more):
        d = new() + "/d"
        said = run("restore", to, d, *more, code=code)
        return said, None if code else digest(d)[1]
    eq(restored(0)[1], want)
    # One bit of a snapshot: there is another way, along the log.
    x = bytearray(good[snap]); x[len(x) // 3] ^= 4; write(snap, x)
    said, got = restored(0)
    eq(got, want); assert "the snapshot from" in said and "is damaged in the backup" in said, said
    write(snap, good[snap])
    # The last log has it, and the snapshot helps with everything before.
    last = logs[-1]
    for how in ("bit", "cut", "gone"):
        x = bytearray(good[last])
        if how == "bit": x[len(x) // 2] ^= 1; write(last, x)
        elif how == "cut": write(last, x[:-1])
        else: os.remove(last)
        said, _ = restored(1 if how != "gone" else 0)
        if how != "gone":
            assert os.path.basename(last) in said and "damaged" in said, said
            t = re.search(r"--at (\S+Z)`", said).group(1)
            restored(0, "--at", t)
        eq(restored(0, "--at", t1)[1], first)
        write(last, good[last])
    # Snapshot and the log before it: nothing is left to begin with.
    for p in (snap, logs[0]): x = bytearray(good[p]); x[-1] ^= 1; write(p, x)
    said, _ = restored(1)
    assert "2 files in the backup are missing or damaged" in said, said
    for p in (snap, logs[0]): write(p, good[p])
    eq(restored(0)[1], want)


def test_a_hole_is_named():
    """Without the history and with a server that went on alone, there is a time nobody knows about."""
    to, data = new("dest"), new("data")
    s = Server("--history-hours", "0", dir=data)
    c = s.conn(); c.call("set", "a", 1); time.sleep(0.05); run("backup", to, "--dir", data, "--once"); time.sleep(0.05)
    for i in range(3):
        c.call("set", "b", i); c.call("bgrewriteaof"); until(lambda: b"aof_rewrite_in_progress:0" in c.call("info", "persistence"), 10); time.sleep(0.3)
    lost = time.time_ns() // 1_000_000
    c.call("set", "b", 9); c.call("bgrewriteaof"); until(lambda: b"aof_rewrite_in_progress:0" in c.call("info", "persistence"), 10)
    until(lambda: not os.path.exists(data + "/log-0000000000000001"), 10)
    time.sleep(0.05); run("backup", to, "--dir", data, "--once"); eq(s.stop(), 0)
    eq(len(os.listdir(to)), 1)
    said = run("backup", "--list", to); assert said.count("moment") == 2, said
    said = run("restore", to, new() + "/d", "--at", lost, code=1)
    assert "does not know what happened between" in said, said
    a, b = re.search(r"between (\S+Z) and (\S+Z)\.", said).groups()
    for t, n in ((a, 1), (b, 2)): d = new() + "/d"; run("restore", to, d, "--at", t); eq(digest(d)[0], n)


def test_two_that_write_to_the_same_place():
    """Somebody copies a data folder, settings and all, and starts it a second time."""
    to = new("dest")
    a = Server("--backup", to, "--backup-interval", "1"); a.conn().call("set", "x", 0); a.caught_up(); eq(a.stop(), 0)
    b = Server("--backup", to, "--backup-interval", "1", start=False, dir=new("copy")); shutil.rmtree(b.dir); shutil.copytree(a.dir, b.dir)
    a.start(); b.start()
    for i in range(4):
        for n, s in enumerate((a, b)): s.conn().many([("set", "k%d" % (i * 100 + j), "%d" % n) for j in range(100)])
        time.sleep(0.7)
    a.caught_up(); b.caught_up(); time.sleep(0.05)
    da, db = (s.conn().call("debug", "digest") for s in (a, b))
    a.kill(); b.kill()
    d = new() + "/d"; run("restore", to, d)
    assert digest(d)[1] in (da, db)


def test_old_ones_go():
    to = new("dest")
    with Server("--backup", to, "--backup-interval", "1") as s:
        c = s.conn()
        for i in range(4):
            c.many([("set", "a%d" % (j % 300), os.urandom(1000)) for j in range(700)]); s.caught_up()
            c.call("bgrewriteaof"); until(lambda: len([p for p in pieces(to) if "/snap-" in p]) == i + 1, 20)
        c.call("set", "z", 1); s.caught_up()
        want = c.call("debug", "digest")
    old = pieces(to); one = os.path.dirname(old[0])
    snaps = [p for p in old if "/snap-" in p]
    # As if all of it up to the third snapshot was 40 days older. What is before the second is needed by no one then.
    def older(p, days=40):
        back = lambda m: time.strftime("%Y%m%dT%H%M%S", time.gmtime(calendar.timegm(time.strptime(m.group(1), "%Y%m%dT%H%M%S")) - days * 86400)) + m.group(2)
        return os.path.join(os.path.dirname(p), re.sub(r"(\d{8}T\d{6})(\.\d{6}Z)", back, os.path.basename(p)))
    third = int(os.path.basename(snaps[2]).split("-")[1], 16)
    for p in old:
        if int(os.path.basename(p).split("-")[1], 16) < third: os.rename(p, older(p))
    second = older(snaps[1])
    mine = [to + "/README", one + "/notes.txt", one + "/log-x", to + "/20260101T000000Z-zz"]
    for p in mine[:3]: write(p, b"mine")
    os.mkdir(mine[3])
    # Another series that ended long ago
    gone = to + "/20200101T000000Z-0000000a"; os.mkdir(gone)
    for p in pieces_in(one): shutil.copy(p, older(os.path.join(gone, os.path.basename(p)), 100))
    before = len(pieces_in(one))
    run("backup", to, "--dir", s.dir, "--once")
    eq(len(pieces_in(one)), before)  # nobody has asked for it
    said = run("backup", to, "--dir", s.dir, "--once", "--keep", "30")
    assert re.search(r"deleted \d+ files in", said), said
    left = pieces_in(one)
    assert second in left and older(snaps[0]) not in left and len(left) < before, left
    eq(min(int(os.path.basename(p).split("-")[1], 16) for p in left if "/snap-" in p), int(os.path.basename(snaps[1]).split("-")[1], 16))
    assert not os.path.exists(gone) and all(os.path.exists(p) for p in mine)
    d = new() + "/d"; run("restore", to, d); eq(digest(d)[1], want)


def test_between_one_server_and_the_next():
    to = new("dest"); at = []
    for i in range(2):
        with Server("--backup", to, "--backup-interval", "1") as s:
            s.conn().call("set", "a", i); s.caught_up()
        at.append(int(time.time()) + 1); time.sleep(2.1)
    between = "does not know what happened between"
    for t, want, says in ((at[0], "0", True), (at[1], "1", False)):
        d = new() + "/d"; said = run("restore", to, d, "--at", t)
        eq(between in said, says)
        with Server(dir=d) as s: eq(s.conn().call("get", "a"), want.encode())


def pieces_in(d): return sorted(p for p in glob.glob(d + "/*") if re.search(r"/(log|snap)-[0-9a-f]{16}-", p))


def test_keys_that_may_not_delete():
    with S3() as s3:
        s3.keep = True
        with Server("--backup", "s3://kv", "--backup-interval", "1", *s3.args(), env=s3.env()) as s:
            c = s.conn()
            for i in range(4): c.call("set", "k%d" % i, i); s.caught_up()
            eq(s.info()["backup_failures"], "0")
            want = c.call("debug", "digest")
        # Something old that has to stay as well is no reason to stop copying.
        for n in s3.names():
            for y in ("2020", "2021"): s3.files[re.sub(r"\b20\d{6}T", y + "0101T", n)] = s3.files[n]
        s.args += ["--backup-keep", "1"]; n = len(s3.files)
        s.start()
        until(lambda: "cannot delete what is too old in s3://kv: AccessDenied" in s.output(), 10)
        s.conn().call("set", "more", 1); s.caught_up(); eq(s.info()["backup_failures"], "0"); want = s.conn().call("debug", "digest")
        eq(s.stop(), 0); assert len(s3.files) > n; eq(s.output().count("cannot delete"), 1)
        d = new() + "/d"; run("restore", "s3://kv", d, *s3.args(), env=s3.env()); eq(digest(d)[1], want)


def test_a_large_one_goes_in_parts():
    data = new("data")
    with Server(dir=data) as s:
        c = s.conn()
        for i in range(160): c.call("set", "k%d" % (i % 100), os.urandom(1_000_000))
        c.call("bgrewriteaof"); until(lambda: b"aof_rewrite_in_progress:0" in c.call("info", "persistence") and glob.glob(data + "/snap-*[0-9a-f]"), 30)
        c.call("set", "more", 1); want = c.call("debug", "digest")
    to = new("dest")
    run("backup", to, "--dir", data, "--once")
    eq([p[-13:] for p in pieces_in(os.path.dirname(pieces(to)[0])) if "/snap-" in p], ["000001-000002", "000002-000002"])
    d = new() + "/d"; run("restore", to, d); eq(digest(d)[1], want)
    with S3() as s3:
        ill = ["half", "reset", "503", "forget"]
        s3.trouble = lambda how, key: ill.pop() if how == "PUT" and ill else None
        run("backup", "s3://kv", "--dir", data, "--once", *s3.args(), env=s3.env())
        ill[:] = ["half", "short", "reset"]
        s3.trouble = lambda how, key: ill.pop() if key.endswith("000002-000002") and ill else None
        d = new() + "/d"; run("restore", "s3://kv", d, *s3.args(), env=s3.env()); eq(digest(d)[1], want)
        # What was half done goes on where it was.
        name = [n for n in s3.names() if n.endswith("000002-000002")][0]
        del s3.files[name], s3.asked[:]
        run("backup", "s3://kv", "--dir", data, "--once", *s3.args(), env=s3.env())
        eq([k for how, k, _ in s3.asked if how == "PUT"], [name])
        # Nor does it matter if nobody can finish it any more, or take it away.
        del s3.files[name]; s3.keep = True
        for f in glob.glob(data + "/snap-*"): os.remove(f)
        assert "everything" in run("backup", "s3://kv", "--dir", data, "--once", *s3.args(), env=s3.env())
        d = new() + "/d"; run("restore", "s3://kv", d, *s3.args(), env=s3.env()); eq(digest(d)[1], want)


# ---- other ways to live ----

def test_without_a_log():
    to = new("dest")
    with Server("--appendonly", "no", "--save", "", "--backup", to, "--backup-interval", "1") as s:
        c = s.conn(); c.call("set", "a", 1)
        until(lambda: "only snapshots are copied" in s.output(), 10)
        for i in range(3):
            c.call("set", "a", i); want = c.call("debug", "digest"); eq(c.call("save"), "OK"); time.sleep(1.2)
        until(lambda: s.info()["backup_status"] == "ok", 10)
    said = run("backup", "--list", to); assert "that moment only" in said, said
    d = new() + "/d"; run("restore", to, d); eq(digest(d)[1], want)


def test_the_copy_of_a_replica():
    to = new("dest")
    with Server() as a:
        c = a.conn(); c.many([("set", "k%d" % i, i) for i in range(500)])
        with Server("--replicaof", "127.0.0.1 %d" % a.port, "--backup", to, "--backup-interval", "1") as b:
            until(lambda: b.conn().call("dbsize") == 500, 20)
            c.many([("incr", "n") for i in range(100)]); until(lambda: b.conn().call("get", "n") == b"100", 10); b.caught_up()
            c.call("set", "more", 1); until(lambda: b.conn().call("get", "more") == b"1", 10); b.caught_up()
        want = c.call("debug", "digest")
    d = new() + "/d"; run("restore", to, d); eq(digest(d)[1], want)


def test_going_back_and_starting_over():
    """After `rewind` or with a new folder the old backup stays as it is."""
    to = new("dest")
    s = Server("--backup", to, "--backup-interval", "1")
    c = s.conn(); c.call("set", "a", "old"); time.sleep(0.05); t = time.time_ns() // 1_000_000; time.sleep(0.05); c.call("set", "a", "new"); s.caught_up(); d1 = c.call("debug", "digest"); t2 = time.time_ns() // 1_000_000
    eq(s.stop(), 0)
    run("rewind", "--to", t, "--dir", s.dir)
    s.start(); time.sleep(0.1)
    c = s.conn(); eq(c.call("get", "a"), b"old"); c.call("set", "b", 1); s.caught_up(); d2 = c.call("debug", "digest"); eq(s.stop(), 0)
    d = new() + "/d"; run("restore", to, d); eq(digest(d)[1], d2)
    # Between the last change and the way back nobody had a look, so it wants to know which one is meant.
    said = run("restore", to, new() + "/d", "--at", t2, code=1); assert "does not know what happened" in said, said
    t2 = re.search(r"between (\S+Z) and", said).group(1)
    d = new() + "/d"; run("restore", to, d, "--at", t2); eq(digest(d)[1], d1)
    # An empty folder begins anew, and what was there before can still be had.
    s = Server("--backup", to, "--backup-interval", "1"); s.conn().call("set", "c", 1); s.caught_up(); eq(s.stop(), 0)
    assert len(os.listdir(to)) >= 2
    d = new() + "/d"; run("restore", to, d); eq(digest(d)[0], 1)
    d = new() + "/d"; run("restore", to, d, "--at", t2); eq(digest(d)[1], d1)


def test_stopping_does_not_wait_for_ever():
    with S3() as s3:
        s = Server("--backup", "s3://kv", "--backup-interval", "1", "--shutdown-timeout", "2", *s3.args(), env=s3.env())
        c = s.conn(); c.call("set", "a", 1); s.caught_up()
        s3.trouble = lambda how, key: "dead"
        c.call("set", "a", 2); t = time.time(); eq(s.stop(), 0); assert time.time() - t < 6, time.time() - t
        assert "are not in the backup yet" in s.output()
        s3.trouble = lambda how, key: None
        s.start(); s.caught_up(); eq(s.stop(), 0)
        d = new() + "/d"; run("restore", "s3://kv", d, *s3.args(), env=s3.env()); eq(digest(d)[0], 1)


main(globals())
