#!/usr/bin/env python3
"""Encryption of the files: what somebody with the disk can read and change, the main key and its change, on and off."""
import base64, glob, importlib.util, json, os, random, shutil, struct, subprocess, sys, tempfile, threading, time
import rig
from rig import BIN, WINDOWS, eq, fails, main, until

ROOT = tempfile.mkdtemp(prefix="bloodkv-encryption-")
rig.atexit.register(lambda: rig.FAILED or shutil.rmtree(ROOT, ignore_errors=True))
KEY, OTHER = "c0ffee00" * 8, "0123456789abcdef" * 4
ENV = "BLOODKV_ENCRYPTION_KEY"
os.environ.pop(ENV, None)
HIDDEN = b"SECRET"  # is in every name and every value


def new(name="x"): return tempfile.mkdtemp(prefix=name + "-", dir=ROOT)


def key_file(key, mode=0o600):
    p = os.path.join(new("key"), "main")
    with open(p, "wb") as f: f.write(key if isinstance(key, bytes) else key.encode() + b"\n")
    os.chmod(p, mode)
    return p


def run(*args, code=0, key=None, timeout=60):
    env = {**os.environ, **({ENV: key} if key else {})}
    p = subprocess.run([BIN, *map(str, args)], capture_output=True, timeout=timeout, env=env)
    out = (p.stdout + p.stderr).decode()
    assert p.returncode == code, (args, p.returncode, out[-1500:])
    return out


class Server(rig.Server):
    """`key` goes into the environment."""

    def __init__(self, *args, key=KEY, **kw):
        self.key = key
        super().__init__("--enable-debug-command", "yes", "--threads", "2", *args, **kw)

    def start(self, wait=True):
        if self.key: os.environ[ENV] = self.key
        try: super().start(wait)
        finally: os.environ.pop(ENV, None)

    def info(self, what="encryption"):
        return dict(l.split(":", 1) for l in self.conn().call("info", what).decode().split("\r\n") if ":" in l)

    def snapshot(self):
        # Switching encryption on or off makes one, too, and that may still be going on.
        def save(): r = self.conn(timeout=60).call("save"); return None if "already in progress" in str(r) else r
        eq(until(save, 20), "OK")


def cannot_start(*args, **kw):
    """What it says when it does not."""
    s = Server(*args, start=False, **kw)
    try: s.start()
    except RuntimeError as e: return str(e)
    s.kill()
    raise AssertionError("it starts: " + s.output())


def files(folder):
    """Everything in there that is about the data."""
    return [p for p in glob.glob(folder + "/**", recursive=True) if os.path.isfile(p) and not p.endswith("stderr.txt")]


def read(p):
    with open(p, "rb") as f: return f.read()


def readable(folder, word=HIDDEN):
    """Which files show something. When one gets its right name meanwhile, all are looked at again."""
    while True:
        try: return sorted(os.path.relpath(p, folder) for p in files(folder) if word in read(p))
        except FileNotFoundError: pass


def some(c, n, r=random.Random(1)):
    """A few hundred changes of all kinds. Each shows a word that is easy to find."""
    v = lambda: "SECRET-%d-%s" % (n, "x" * r.randrange(60))  # noqa: E731
    cmds = []
    for _ in range(300):
        k = "SECRET:%d" % r.randrange(500)
        cmds.append(r.choice([lambda: ("set", k, v()), lambda: ("rpush", "l" + k, v(), v()), lambda: ("hset", "h" + k, v(), v()), lambda: ("sadd", "s" + k, v()), lambda: ("del", k),
            lambda: ("zadd", "z" + k, 1, v()), lambda: ("xadd", "x" + k, "*", v(), v()), lambda: ("set", "e" + k, v(), "ex", 9999), lambda: ("json.set", "j" + k, "$", json.dumps({v(): v()}))])())
    for x in c.many(cmds): assert not isinstance(x, rig.Err), x


def test_nothing_can_be_read():
    for key in (None, KEY):
        with Server("--auto-aof-rewrite-min-size", "100kb", "--auto-aof-rewrite-percentage", "20", key=key) as s:
            c = s.conn()
            eq(c.call("function", "load", "#!lua name=SECRETlib\nredis.register_function('f', function() return 'SECRET' end)"), b"SECRETlib")
            for i in range(20):
                some(c, i)
                if i % 5 == 4: s.snapshot()
                if i % 7 == 6: s.kill(); s.start(); c = s.conn()
            time.sleep(0.1)
            d = c.call("debug", "digest")
            seen = readable(s.dir)
            kinds = {os.path.basename(p)[:4] for p in files(s.dir)}
            assert {"log-", "snap"} <= kinds, kinds
            if not key: assert len(seen) > 5, seen; assert "keys" not in kinds; continue
            eq(seen, [])
            k = next(k for k in ("SECRET:%d" % i for i in range(500)) if len(c.call("history", k)) > 2)
            assert not isinstance(c.call("asof", "-0s", "exists", k), rig.Err)
            s.kill(); s.start()
            eq(s.conn().call("debug", "digest"), d)
            eq(s.conn().call("fcall", "f", 0), b"SECRET")
            eq(readable(s.dir), [])
            eq(readable(s.dir, bytes.fromhex(KEY)), []); eq(readable(s.dir, KEY.encode()), [])


def test_what_sql_writes():
    """It comes from other threads than the rest, and is hidden like that."""
    s = Server("--appendonly", "yes", "--appendfsync", "always")
    c = s.conn()
    rows = "SELECT i AS id, 'SECRET ' || i AS name FROM range(300) t(i)"
    eq(c.call("SQL", "COPY (%s) TO hashes('SECRET:{id}')" % rows)[-1], [[300]])
    assert "ERR" not in str(c.call("SQL", "CREATE TABLE secrets AS " + rows))
    s.kill()
    assert len(files(s.dir)) > 1
    eq(readable(s.dir), [])
    s.start()
    c = s.conn()
    eq((c.call("HGET", "SECRET:299", "name"), c.call("SQL", "SELECT count(*), max(name) FROM secrets")[-1]), (b"SECRET 299", [[300, b"SECRET 99"]]))
    s.stop()


def test_a_disk_that_is_full():
    from full_disk import Disk
    os.environ[ENV] = KEY
    try: disk = Disk("--appendfsync", "always", size="6m")
    except (AssertionError, FileNotFoundError): print("     left out: no small disk here"); return
    finally: os.environ.pop(ENV, None)
    with disk as k:
        k.s.key = KEY
        c, n = k.s.conn(timeout=2), 0
        try:
            while c.call("set", "k%d" % n, "SECRET" * 500) == "OK": n += 1
        except OSError: pass  # neither a yes nor a no
        assert n > 100, n
        fails(k.s.conn().call("set", "more", 1), "MISCONF")
        eq([p for p in glob.glob(k.seen + "/kv/*") if HIDDEN in read(p)], [])
        k.s.kill()
        os.environ[ENV] = KEY
        try: k.s.start()
        finally: os.environ.pop(ENV, None)
        k.all_there(n)
        eq([p for p in glob.glob(k.seen + "/kv/*") if HIDDEN in read(p)], [])


def test_the_wrong_key_or_none():
    s = Server(); some(s.conn(), 1); s.stop()
    said = cannot_start(dir=s.dir, key=None)
    assert "is encrypted. It takes the main key to read it: say with encryption-key-file or encryption-key-command" in said, said
    said = cannot_start(dir=s.dir, key=OTHER)
    assert "the main key does not fit" in said, said
    for key, why in ((KEY[:32], "half a key"), (KEY[:63], "is no key"), (KEY[:62], "is no key"), ("x" * 64, "not hexadecimal"), (base64.b64encode(bytes(31)).decode(), "31 bytes instead of 32")):
        said = cannot_start(dir=s.dir, key=key)
        assert why in said and key not in said, said
    for name in ("keys", "keys-copy"):  # one of them is enough, and gets mended
        with open(s.dir + "/" + name, "r+b") as f: f.seek(50); f.write(b"\0\0\0\0")
        s.start(); eq(s.conn().call("ping"), "PONG"); s.stop()
    for name in ("keys", "keys-copy"):
        with open(s.dir + "/" + name, "r+b") as f: f.seek(50); f.write(b"\0\0\0\0")
    said = cannot_start(dir=s.dir)
    assert "the file keys in %s is damaged" % s.dir in said, said
    os.remove(s.dir + "/keys"); os.remove(s.dir + "/keys-copy")
    said = cannot_start(dir=s.dir)
    assert "the file keys that belongs to it is not there" in said, said


def test_where_the_key_comes_from():
    raw = bytes.fromhex(KEY)
    want = None
    folder = new("where")
    for args, key in ((["--encryption-key-file", key_file(KEY)], None), (["--encryption-key-file", key_file(raw)], None), (["--encryption-key-file", key_file(base64.b64encode(raw))], None),
                      (["--encryption-key-file", key_file(KEY.upper(), 0o440)], None), (["--encryption-key-file", key_file(KEY)], OTHER), (["--encryption-key-command", "echo %s" % KEY], OTHER), ([], KEY)):
        with Server(*args, key=key, dir=folder) as s:
            c = s.conn()
            if want: eq(c.call("debug", "digest"), want)
            some(c, 2); want = c.call("debug", "digest")
            eq(s.info()["encryption_enabled"], "1")
    eq(readable(folder), [])
    if not WINDOWS:  # it has nothing like it
        for mode in (0o644, 0o602):
            said = cannot_start("--encryption-key-file", key_file(KEY, mode), key=None, dir=folder); assert "chmod 600" in said and KEY not in said, said
    for args, why in ((["--encryption-key-file", "/nowhere/at/all"], "No such file"),
                      (["--encryption-key-file", KEY], "not the key itself"), (["--encryption-key-file", folder], "is a folder"), (["--encryption-key-file", key_file(b"")], "is empty"),
                      (["--encryption-key-command", "echo %s%s exit 3" % (KEY, "&" if WINDOWS else ";")], "ended with code 3"), (["--encryption-key-command", "rem" if WINDOWS else "true"], "is empty"),
                      (["--encryption-key-file", key_file(KEY), "--encryption-key-command", "echo %s" % KEY], "not from both"), (["--encryption", "yes"], "there is no main key"),
                      (["--encryption-key", KEY], "there is no setting called 'encryption-key'")):
        said = cannot_start(*args, key=None, dir=folder)
        assert why in said and KEY not in said, said


def test_nothing_tells_the_key():
    f = key_file(OTHER)
    with Server("--encryption-key-command", "echo %s" % KEY, "--slowlog-log-slower-than", "0", key=None) as s:
        c, m = s.conn(), s.conn()
        eq(m.call("monitor"), "OK")
        eq(c.call("config", "get", "encryption-key-command"), [b"encryption-key-command", b"(hidden)"])
        assert KEY not in repr(c.call("config", "get", "*"))
        fails(c.call("config", "set", "encryption-key-command", "echo %s" % OTHER), "ERR")
        r = c.call("config", "set", "encryption-key-file", OTHER)
        fails(r, "ERR"); assert OTHER not in r, r
        fails(c.call("config", "set", "encryption-key-file", f), "ERR")  # the command goes on being the source
        assert OTHER.encode() not in repr(c.call("slowlog", "get", 100)).encode()
        assert KEY not in repr(c.call("info", "all")) + s.output()
        c.call("ping", "last")
        seen = b""
        while b"last" not in seen: seen += repr(m.read()).encode()
        assert OTHER.encode() not in seen and KEY.encode() not in seen, seen


def test_another_main_key():
    old, two = key_file(KEY), key_file(OTHER)
    s = Server("--encryption-key-file", old, key=None)
    c = s.conn(); some(c, 1)
    fails(c.call("rekey"), "ERR this is the main key already")
    first = until(lambda: s.info()["encryption_main_key_id"])
    eq(c.call("config", "set", "encryption-key-file", two), "OK")
    x = s.info(); eq(x["encryption_main_keys"], "2"); assert x["encryption_main_key_id"] != first
    some(c, 2); time.sleep(0.05); s.kill()
    d = None
    for f in (old, two, old):  # both open it until the change is over
        s.args[s.args.index("--encryption-key-file") + 1] = f; s.start(); c = s.conn()
        d = d or c.call("debug", "digest"); eq(c.call("debug", "digest"), d); s.kill()
    s.start(); c = s.conn()
    eq(c.call("config", "set", "encryption-key-file", two), "OK"); eq(c.call("rekey"), "OK"); s.kill()
    assert "does not fit" in cannot_start("--encryption-key-file", old, key=None, dir=s.dir)
    s.args[s.args.index("--encryption-key-file") + 1] = two; s.start(); c = s.conn()
    eq(c.call("debug", "digest"), d); eq(s.info()["encryption_main_keys"], "1")
    fails(c.call("rekey"), "ERR this is the main key already")
    # The same file with another key in it.
    with open(two, "w") as f: f.write(KEY)
    eq(c.call("rekey"), "OK"); eq(c.call("multi"), "OK"); fails(c.call("rekey"), "ERR Command not allowed inside a transaction"); fails(c.call("exec"), "EXECABORT")
    eq(s.stop(), 0); s.start(); eq(s.conn().call("debug", "digest"), d); s.stop()
    with Server(key=None) as s: fails(s.conn().call("rekey"), "ERR nothing is encrypted here"); eq(s.info(), {})


def opens(s, f):
    """Whether the server starts with the main key in `f`."""
    s.args[s.args.index("--encryption-key-file") + 1] = f
    try: s.start(); return True
    except RuntimeError as e: assert "does not fit" in str(e).splitlines()[-1], str(e)[-500:]; return False


def test_another_main_key_and_kills():
    r = random.Random(3)
    a, b = key_file(KEY), key_file(OTHER)
    s = Server("--encryption-key-file", a, "--appendfsync", "always", key=None)
    n, told, only = 0, [0, 0], 0
    for i in range(25):
        c = s.conn(); n += 1; eq(c.call("rpush", "l", n), n)  # without any data there are no keys that could change
        done = []

        def change():
            try:
                x = s.conn()
                done.append(("set", x.call("config", "set", "encryption-key-file", b))); done.append(("rekey", x.call("rekey")))
            except (OSError, EOFError): pass
        t = threading.Thread(target=change); t.start()
        stop = time.time() + r.random() * 0.02
        while time.time() < stop: n += 1; eq(c.call("rpush", "l", n), n)
        s.kill(); t.join()
        for x in done: eq(x[1], "OK")
        both = opens(s, a)
        if both: s.kill()
        told[both] += 1
        # The old one works until the change is over, the new one from its beginning.
        if len(done) == 2: assert not both
        if len(done) == 0 and not opens(s, b): assert both; opens(s, a); only += 1
        elif len(done) > 0: assert opens(s, b)
        eq(s.conn().call("llen", "l"), n)
        x = s.conn().call("rekey") if s.info()["encryption_main_keys"] == "2" else "OK"
        eq(x, "OK")
        if s.args[s.args.index("--encryption-key-file") + 1] == b: a, b = b, a
    print("     the old key still opened %d of 25, and only the old one %d" % (told[1], only))
    s.kill()


def test_on_and_off():
    f = key_file(KEY)
    s = Server("--history-hours", "0", key=None)
    c = s.conn(); some(c, 1); s.snapshot(); some(c, 2); time.sleep(0.05)
    assert readable(s.dir); d = c.call("debug", "digest")
    s.stop()
    # On: a start with a key is all it takes.
    s.key = KEY; s.start(); c = s.conn()
    until(lambda: s.info()["encryption_complete"] == "1" and s.info()["encryption_encrypted_files"] != "0", 20)
    eq(readable(s.dir), []); eq(c.call("debug", "digest"), d)
    assert "still in the clear" in s.output() and "is in the clear any more" in s.output(), s.output()
    s.stop()
    # From now on nobody gets a file in the clear accepted.
    away = new("away"); shutil.rmtree(away); shutil.copytree(s.dir, away)
    forged = Server(key=None); forged.conn().call("set", "a", "forged"); forged.stop()
    for p in files(away):
        if os.path.basename(p).startswith(("log-", "snap-")): os.remove(p)
    shutil.copy(forged.dir + "/log-0000000000000001", away)
    said = cannot_start(dir=away); assert "in the clear" in said, said
    # Off, while it runs, and the key is needed until all is written anew.
    s.start(); c = s.conn()
    eq(c.call("config", "set", "encryption", "no"), "OK")
    until(lambda: s.info().get("encryption_encrypted_files") == "0" and not os.path.exists(s.dir + "/keys"), 20)
    assert readable(s.dir); eq(c.call("debug", "digest"), d); some(c, 3); d = c.call("debug", "digest")
    s.stop(); s.key = None; s.start(); c = s.conn(); eq(c.call("debug", "digest"), d)
    # On again, while it runs, with history that stays in the clear until it is no longer kept.
    c.call("config", "set", "history-hours", "24")
    fails(c.call("config", "set", "encryption", "yes"), "ERR CONFIG SET failed (possibly related to argument 'encryption') - encryption is set to yes, but there is no main key")
    eq(c.call("config", "set", "encryption-key-file", f), "OK")
    some(c, 4); until(lambda: s.info()["encryption_encrypted_files"] != "0" and s.info()["encryption_clear_files"] != "0", 20)
    eq(s.info()["encryption_complete"], "0"); assert readable(s.dir)
    # `aside-*` is something people forget.
    shutil.copy(forged.dir + "/log-0000000000000001", s.dir + "/aside-log-0000000000000001")
    c.call("config", "set", "history-hours", "0"); some(c, 5); s.snapshot()
    until(lambda: s.info()["encryption_clear_files"] == "1", 20); eq(s.info()["encryption_complete"], "0")
    os.remove(s.dir + "/aside-log-0000000000000001"); s.snapshot()
    until(lambda: s.info()["encryption_complete"] == "1", 20); eq(readable(s.dir), [])
    d = c.call("debug", "digest"); s.stop(); s.key = KEY; s.start(); eq(s.conn().call("debug", "digest"), d); s.stop()


def test_on_and_off_and_kills():
    r = random.Random(5)
    s = Server("--appendfsync", "always", "--history-hours", "0")
    n = 0
    for i in range(30):
        c = s.conn(); x = s.conn()
        for j in range(r.randrange(1, 4)):
            for _ in range(r.randrange(60)): n += 1; eq(c.call("rpush", "l", "SECRET%d" % n), n)
            x.send("config", "set", "encryption", r.choice(["yes", "no", "auto"]))
            if r.random() < 0.3: x.send("bgrewriteaof")
        time.sleep(r.random() * 0.02)
        s.kill(); s.start()
        c = s.conn(); eq(c.call("llen", "l"), n); eq(c.call("lrange", "l", 0, -1), [b"SECRET%d" % i for i in range(1, n + 1)])
    eq(c.call("config", "set", "encryption", "yes"), "OK"); s.snapshot()
    until(lambda: s.info()["encryption_complete"] == "1" and s.info()["encryption_encrypted_files"] != "0", 20); eq(readable(s.dir), [])
    s.stop()


def small_folder():
    """A folder with a snapshot and two logs, the second of which has ended well."""
    s = Server("--appendfsync", "always"); c = s.conn()
    for i in range(6): c.call("set", "k%d" % i, "SECRET%d" % i)
    s.snapshot()
    for i in range(6): c.call("rpush", "l", "SECRET%d" % i)
    d = c.call("debug", "digest"); eq(s.stop(), 0)
    os.remove(s.dir + "/stderr.txt")
    return s.dir, d


def test_every_change_is_noticed():
    base, d = small_folder()
    r = random.Random(7)
    sizes = {p: os.path.getsize(p) for p in sorted(files(base)) if os.path.getsize(p) and not p.endswith("keys-copy")}
    spots = [(p, i) for p, n in sizes.items() for i in range(n)]
    crc = lambda x: __import__("damage").crc32c(x)  # noqa: E731
    quiet = 0
    for p, i in r.sample(spots, 260):
        folder = new("flip"); shutil.rmtree(folder); shutil.copytree(base, folder)
        q = os.path.join(folder, os.path.basename(p)); b = bytearray(read(q)); b[i] ^= 1 << r.randrange(8)
        if r.random() < 0.5 and not q.endswith("keys"):
            # An attacker knows how to make a checksum.
            at = 0
            while at < len(b):
                n = struct.unpack_from("<Q", read(p), at + 8)[0] + 32
                if i < at + n: b[at + 4:at + 8] = struct.pack("<I", crc(bytes(b[at + 8:at + n]))); break
                at += n
        with open(q, "wb") as f: f.write(b)
        x = subprocess.run([BIN, "check", folder], capture_output=True, text=True, env={**os.environ, ENV: KEY})
        if bytes(b) == read(p): quiet += 1; eq(x.returncode, 0)  # the checksum was changed, and then it was right again
        elif os.path.basename(q) == "keys": quiet += 1; eq(x.returncode, 0)  # the other file of keys has them
        else: assert x.returncode == 1 and ("not good" in x.stdout or "damaged" in x.stdout + x.stderr) or "bytes were cut short" in x.stdout or "<-" in x.stdout, (q, i, x.stdout, x.stderr)
        shutil.rmtree(folder)
    print("     %d changes, %d of them without a meaning" % (260, quiet))


def frames(p):
    d, at, v = read(p), 0, []
    while at < len(d): n = struct.unpack_from("<Q", d, at + 8)[0] + 32; v.append(d[at:at + n]); at += n
    return v


def test_frames_and_files_in_other_places():
    base, d = small_folder()
    other, _ = small_folder()

    def told(change, why):
        folder = new("swap"); shutil.rmtree(folder); shutil.copytree(base, folder); change(folder)
        x = subprocess.run([BIN, "check", folder], capture_output=True, text=True, env={**os.environ, ENV: KEY})
        assert why in x.stdout + x.stderr and x.returncode == 1, (why, x.returncode, x.stdout, x.stderr)
        said = cannot_start(dir=folder); assert why in said, said

    log = sorted(f for f in os.listdir(base) if f.startswith("log-"))[-1]
    v = frames(base + "/" + log); assert len(v) >= 6

    def put(*order):
        def change(folder):
            with open(folder + "/" + log, "wb") as f: f.write(b"".join(v[i] for i in order))
        return change
    told(put(0, 1, 3, 4, 5), "not"); told(put(0, 2, 1, 3, 4, 5), "not"); told(put(0, 1, 1, 2, 3), "not")
    # Without its beginning a log looks as if it had been off for a while. That is no reason not to start, but it is said.
    folder = new("cut"); shutil.rmtree(folder); shutil.copytree(base, folder); put(1, 2, 3, 4, 5)(folder)
    assert "a file is missing" in run("check", folder, key=KEY, code=1)
    with Server(dir=folder) as s: assert "a file is missing" in s.output(), s.output()
    told(lambda folder: shutil.copy(other + "/" + log, folder), "encrypted with a key that is not in the file keys here")
    told(lambda folder: [shutil.copy(other + "/" + k, folder) for k in ("keys", "keys-copy")], "encrypted with a key that is not in the file keys here")


def test_a_log_cut_off_at_its_end():
    """That looks like a power cut, and nobody can tell it from one."""
    base, d = small_folder()
    log = sorted(p for p in files(base) if os.path.basename(p).startswith("log-"))[-1]
    v = frames(log)
    with open(log, "wb") as f: f.write(b"".join(v[:-1]) + v[-1][:-5])
    with Server(dir=base) as s:
        assert "ended in the middle of a write" in s.output(), s.output()
        assert s.conn().call("llen", "l") in (5, 6)


def test_replicas_may_differ():
    for lead_key, key in ((KEY, None), (None, KEY), (KEY, OTHER)):
        with Server(key=lead_key) as a:
            c = a.conn(); some(c, 1)
            with Server(key=key) as b:
                x = b.conn(); some(x, 9); time.sleep(0.05)
                eq(x.call("replicaof", "127.0.0.1", a.port), "OK")
                until(lambda: b"master_link_status:up" in x.call("info", "replication") and x.call("debug", "digest") == c.call("debug", "digest"), 20)
                some(c, 2); some(c, 3)
                until(lambda: x.call("debug", "digest") == c.call("debug", "digest"), 20)
                assert os.path.isdir(b.dir + "/aside"), os.listdir(b.dir)
                for s in (a, b): eq(bool(readable(s.dir)), not s.key)
                b.args += ["--replicaof", "127.0.0.1", str(a.port)]
                b.kill(); some(c, 4); b.start(); x = b.conn()
                until(lambda: x.call("debug", "digest") == c.call("debug", "digest"), 20)
                eq(x.call("replicaof", "no", "one"), "OK"); some(x, 5); d = x.call("debug", "digest")
                del b.args[-3:]; time.sleep(0.05); b.kill(); b.start(); eq(b.conn().call("debug", "digest"), d)
                for s in (a, b): eq(bool(readable(s.dir)), not s.key)


def test_a_copy_from_redis():
    ref = os.environ.get("REFERENCE") or shutil.which("valkey-server") or shutil.which("redis-server")
    if not ref: print("     left out: no Redis or Valkey here"); return
    port, d = rig.free_port(), new("redis")
    p = subprocess.Popen([ref, "--port", str(port), "--save", "", "--dir", d, "--rdb-key-save-delay", "300"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        def up():
            try: return rig.Conn(port).call("ping") == "PONG"
            except OSError: return False
        until(up)
        c = rig.Conn(port)
        c.many([("set", "SECRET%d" % i, "SECRET" * 100) for i in range(6000)])
        with Server("--replicaof", "127.0.0.1", str(port)) as s:
            x, seen = s.conn(), 0
            def there():
                nonlocal seen
                try: seen += len(read(s.dir + "/copy.tmp")) > 0
                except FileNotFoundError: return x.call("dbsize") == 6000
                eq(readable(s.dir), [])
                return x.call("dbsize") == 6000
            until(there, 40)
            assert seen > 0
            eq(x.call("get", "SECRET77"), b"SECRET" * 100); eq(readable(s.dir), [])
    finally: p.kill(); p.wait()


def test_backups():
    to, f = new("to"), key_file(KEY)
    s = Server("--backup", to, "--backup-interval", "1", "--encryption-key-file", f, key=None)
    c = s.conn()
    def caught_up():
        now = time.time()
        until(lambda: float(s.info("backup")["backup_covers_until"]) > now + 1 and s.info("backup")["backup_status"] == "ok", 30)
    some(c, 1); s.snapshot(); some(c, 2); time.sleep(0.05); t, d = time.time_ns() // 1_000_000, c.call("debug", "digest"); time.sleep(0.05); some(c, 3); caught_up()
    lines = lambda: len({p[-16:] for p in glob.glob(to + "/*/keys-*")})  # noqa: E731
    eq(readable(to), []); eq(lines(), 1)
    said = run("backup", "--list", to); assert "takes the main key" in said, said
    for args, key, why in (([], None, "It takes the main key that was in use since"), ([], OTHER, "the main key does not open this backup")):
        said = run("restore", to, new("no") + "/x", *args, key=key, code=1); assert why in said, said

    def back(at=None, key=KEY, clear=False):
        x = new("back") + "/x"; run("restore", to, x, *(["--at", at] if at else []), key=key)
        assert clear or not readable(x), readable(x)
        with Server(dir=x, key=key) as b: return b.conn().call("debug", "digest")
    eq(back(), c.call("debug", "digest")); eq(back(t), d)
    # A change of the main key gets there without any other change.
    two = key_file(OTHER)
    eq(c.call("config", "set", "encryption-key-file", two), "OK"); eq(c.call("rekey"), "OK"); time.sleep(0.1); caught_up()
    said = run("restore", to, new("no") + "/x", key=KEY, code=1); assert "does not open this backup" in said, said
    eq(back(t, OTHER), d)
    # Damage there comes out, whoever did it.
    p = max((p for p in files(to) if "/log-" in p.replace("\\", "/")), key=os.path.getsize)
    keep = read(p)
    with open(p, "r+b") as x: x.seek(100); x.write(b"\0\1\2\3")
    said = run("restore", to, new("no") + "/x", key=OTHER, code=1); assert "is damaged in the backup" in said, said
    with open(p, "wb") as x: x.write(keep)
    first, second = sorted(glob.glob(to + "/*/keys-*"), key=lambda p: "copy" in p); keep = read(first)
    with open(first, "r+b") as x: x.seek(40); x.write(b"\0\1\2\3")
    eq(back(t, OTHER), d)
    with open(second, "wb") as x: x.write(b"")
    said = run("restore", to, new("no") + "/x", key=OTHER, code=1); assert "Without them nothing there can be read" in said, said
    for p in (first, second):
        with open(p, "wb") as x: x.write(keep)
    # Off, and on again: what comes then has other keys, and goes to a place of its own.
    c.call("config", "set", "history-hours", "0"); eq(c.call("config", "set", "encryption", "no"), "OK")
    until(lambda: not os.path.exists(s.dir + "/keys"), 40); some(c, 4); caught_up()
    eq(lines(), 1)
    eq(c.call("config", "set", "encryption", "yes"), "OK"); some(c, 5)
    until(lambda: lines() == 2, 30); caught_up()
    until(lambda: s.info()["encryption_complete"] == "1", 40); d2 = c.call("debug", "digest"); eq(s.stop(), 0)
    eq(back(None, OTHER, clear=True), d2); eq(back(t, OTHER), d)
    # The program does not need the key.
    to2 = new("to2"); run("backup", to2, "--dir", s.dir, "--once"); eq(readable(to2), [])
    x = new("back") + "/x"; run("restore", to2, x, key=OTHER)
    with Server(dir=x, key=OTHER) as b: eq(b.conn().call("debug", "digest"), d2)


def test_backups_that_began_in_the_clear():
    to = new("to")
    s = Server("--backup", to, "--backup-interval", "1", key=None); c = s.conn()
    def caught_up():
        now = time.time()
        until(lambda: float(s.info("backup")["backup_covers_until"]) > now + 1 and s.info("backup")["backup_status"] == "ok", 30)
    some(c, 1); time.sleep(0.05); t, d = time.time_ns() // 1_000_000, c.call("debug", "digest"); time.sleep(0.05); some(c, 2); caught_up(); s.stop()
    s.key = KEY; s.start(); c = s.conn(); some(c, 3); s.snapshot(); some(c, 4); caught_up(); d2 = c.call("debug", "digest"); s.stop()
    x = new("back") + "/x"; said = run("restore", to, x, "--at", t, key=KEY)
    assert "from before the encryption began" in said, said
    with Server(dir=x) as b: eq(b.conn().call("debug", "digest"), d); until(lambda: b.info()["encryption_encrypted_files"] != "0", 20)
    x = new("back") + "/x"; run("restore", to, x, key=KEY)
    with Server(dir=x) as b: eq(b.conn().call("debug", "digest"), d2)


def test_backups_in_s3():
    from s3 import S3
    with S3() as s3:
        env = {**s3.env()}; os.environ.update(env)
        try:
            with Server("--backup", "s3://kv/deep/down", "--backup-interval", "1", *s3.args()) as s:
                c = s.conn(); some(c, 1); s.snapshot(); some(c, 2)
                now = time.time(); until(lambda: float(s.info("backup")["backup_covers_until"]) > now + 1, 30)
                d = c.call("debug", "digest")
            x = new("back") + "/x"
            said = run("restore", "s3://kv/deep/down", x, *s3.args(), code=1); assert "takes the main key" in said, said
            run("restore", "s3://kv/deep/down", x, *s3.args(), key=KEY)
            with Server(dir=x) as b: eq(b.conn().call("debug", "digest"), d)
        finally:
            for k in env: os.environ.pop(k, None)


def test_tools():
    f = key_file(KEY)
    s = Server("--encryption-key-file", f, key=None); c = s.conn()
    c.call("set", "SECRETa", "SECRET1"); time.sleep(1.1); t = str(int(time.time() * 1000)); time.sleep(0.05); c.call("set", "SECRETa", "SECRET2"); time.sleep(0.1)
    conf = os.path.join(new("conf"), "kv.conf")
    with open(conf, "w") as x: x.write("dir %s\nport 1234\nencryption-key-file %s\n" % (s.dir, f))
    for how in (["--config", conf], ["--dir", s.dir, "--encryption-key-file=" + f], [s.dir, "--encryption-key-command", "type " + f.replace("/", "\\") if WINDOWS else "cat " + f]):  # next to the server
        said = run("check", *how); assert "all good: 1 keys" in said and ", encrypted" in said, said
    for tool in (["check"], ["export", ROOT + "/no.rdb"]): assert "takes the main key" in run(*tool, "--dir", s.dir, code=1)
    s.stop()
    out = ROOT + "/x.rdb"
    run("export", "--at", t, out, "--config", conf); d = read(out); assert b"SECRET1" in d and b"SECRET2" not in d
    assert "takes the main key" in run("rewind", "--to", t, "--dir", s.dir, code=1)
    run("rewind", "--to", t, "--config", conf); eq(readable(s.dir), [])
    said = run("check", "--config", conf); assert "all good: 1 keys" in said, said
    s.start(); eq(s.conn().call("get", "SECRETa"), b"SECRET1"); assert "missing" not in s.output(), s.output(); s.stop()


def test_somebody_else_can_read_it():
    """The files as docs/encryption.md describes them, read with another program for AES-GCM."""
    if not importlib.util.find_spec("cryptography"): print("     left out: no `cryptography` for Python here"); return
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    base, _ = small_folder()
    d = read(base + "/keys")
    magic, crc, size, n, line = struct.unpack_from("<4sIQQQ", d); eq((magic, size, n), (b"BKK1", len(d) - 16, 1))
    id, us, nonce = struct.unpack_from("<QQ12s", d, 32)
    folder = AESGCM(bytes.fromhex(KEY)).decrypt(nonce, d[60:108], b"BKK1" + d[32:48])
    inner = AESGCM(folder).decrypt(d[108:120], d[120:], d[:4] + bytes(4) + d[8:120])
    keys = {struct.unpack_from("<Q", inner, i)[0]: inner[i + 8:i + 40] for i in range(16, len(inner), 40)}
    seen, nonces = 0, set()
    for p in files(base):
        if not os.path.basename(p).startswith(("log-", "snap-")): continue
        before = bytes(16)
        for x in frames(p):
            magic, crc, size, epoch, us, key, count = struct.unpack_from("<4sIQQQQQ", x)
            eq(magic, b"BKE1" if "log-" in p else b"BKT1")
            assert (key, count) not in nonces; nonces.add((key, count))
            if before != bytes(16): eq(x[48:64], before)
            body = AESGCM(keys[key]).decrypt(bytes(4) + struct.pack("<Q", count), x[64:], x[:4] + bytes(4) + x[8:64])
            eq(len(body), size - 48); seen += body.count(HIDDEN); before = x[-16:]
    assert seen >= 12, seen


def static():
    """The build that is all in one piece cannot load OpenSSL. It has to say so, and to do nothing to the data."""
    s = Server(start=False)
    try: s.start()
    except RuntimeError as e:
        if "the static one" not in str(e): raise
        assert "encryption needs OpenSSL" in str(e) and KEY not in str(e), str(e)
        eq(sorted(os.listdir(s.dir)), ["stderr.txt"])
        s.key = None; s.start()  # without a key it is like any other
        fails(s.conn().call("config", "set", "encryption-key-file", key_file(KEY)), "ERR CONFIG SET failed (possibly related to argument 'encryption-key-file') - encryption needs OpenSSL")
        eq(s.stop(), 0)
        return True
    s.kill()
    return False


if __name__ == "__main__":
    if BIN and static(): print("left out: a static build, it has no encryption and says so"); sys.exit(0)
    main(globals())
