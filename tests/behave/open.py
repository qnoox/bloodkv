#!/usr/bin/env python3
"""`bloodkv open`: a file in the browser. The browser is one of ours that writes down what it was given, and a real one where there is."""
import atexit, base64, json, os, random, re, shutil, signal, socket, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request

from rig import BIN, Conn, Err, eq, fails, free_port, main, openssl, until

HERE = os.path.dirname(os.path.abspath(__file__))


class Opened:
    """A `bloodkv open` in a folder of its own, with a file next to it."""
    def __init__(self, *args, browser=True):
        self.d = tempfile.mkdtemp(prefix="bloodkv-open-", dir=os.environ.get("TMPDIR"))
        os.makedirs(self.d + "/bin"); os.makedirs(self.d + "/data")
        with open(self.d + "/data/it's 100%.csv", "w") as f: f.write("land,n\nde,1\nfr,2\n")
        with open(self.d + "/data/notes.sql", "w") as f: f.write("-- %% [markdown]\n-- # Größe & Co\n\n-- %%\nSELECT 6 * 7 AS answer\n")
        with open(self.d + "/secret.txt", "w") as f: f.write("n\n1\n")
        if browser:
            opener = self.d + "/bin/" + ("open" if sys.platform == "darwin" else "xdg-open")
            with open(opener, "w") as f: f.write('#!/bin/sh\nprintf %%s "$1" > "%s/seen.new"; mv "%s/seen.new" "%s/seen"\n' % (self.d, self.d, self.d))
            os.chmod(opener, 0o755)
        for x in ("sh", "uname", "mv"): os.symlink(shutil.which(x), self.d + "/bin/" + x)
        self.before = set(os.listdir(self.d))
        self.p = subprocess.Popen([BIN, "open", *args], cwd=self.d, env={**os.environ, "PATH": self.d + "/bin"}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.said, self.link = [], None
        for line in self.p.stdout:
            self.said.append(line)
            if line.startswith("Open "): self.link = line[5:].strip(); break
        assert self.link, "".join(self.said)
        self.base, _, h = self.link.partition("#")
        self.has = {k: v[0] for k, v in urllib.parse.parse_qs(h).items()}

    def ask(self, query, key=None):
        r = urllib.request.Request(self.base + "sql", data=json.dumps({"query": query}).encode(), headers={"Authorization": "Basic " + base64.b64encode(("default:" + (self.has["key"] if key is None else key)).encode()).decode()})
        try: return json.load(urllib.request.urlopen(r, timeout=10))
        except urllib.error.HTTPError as e: return e.code

    def seen(self):
        for _ in range(100):
            if os.path.exists(self.d + "/seen"): return open(self.d + "/seen").read()
            time.sleep(0.05)

    def __enter__(self): return self

    def __exit__(self, *_):
        self.p.send_signal(signal.SIGINT)
        try: rest = self.p.communicate(timeout=20)[0]
        finally:
            if self.p.poll() is None: self.p.kill()
        left = set(os.listdir(self.d)) - self.before - {"seen"}
        assert not left, "left behind: %s\n%s" % (left, rest)
        shutil.rmtree(self.d, ignore_errors=True)


def test_a_file():
    with Opened("data/it's 100%.csv") as o:
        assert o.has["file"] == "it's 100%.csv", o.link
        assert re.fullmatch("[0-9a-f]{32}", o.has["key"]), o.link
        assert o.base.startswith("http://127.0.0.1:"), o.link
        assert o.seen() == o.link, o.seen()
        r = o.ask("SELECT * FROM 'it''s 100%.csv'")
        assert r["result"]["rows"] == [["de", 1], ["fr", 2]], r
        assert o.ask("SELECT 1", key="wrong") == 401
        # Nothing outside of its folder.
        assert "error" in str(o.ask("SELECT * FROM '../secret.txt'")).lower() or o.ask("SELECT * FROM '../secret.txt'") == 400


def test_a_folder_is_the_one_we_are_in():
    with Opened(browser=False) as o:
        assert set(o.has) == {"key"}, o.link
        r = o.ask("SELECT count(*) FROM 'data/*.csv'")
        assert r["result"]["rows"] == [[2]], r
    assert not o.p.returncode, o.p.returncode


def test_a_notebook():
    with Opened("data/notes.sql", "--no-browser") as o:
        assert o.has["as"] == "notes" and "Größe & Co" in o.has["ask"] and "%%" in o.has["ask"], o.link
        time.sleep(0.3); assert not os.path.exists(o.d + "/seen")


def test_what_is_not_there():
    r = subprocess.run([BIN, "open", "nothing.csv"], capture_output=True, text=True, timeout=20)
    assert r.returncode == 1 and "there is no nothing.csv" in r.stderr, r


def test_in_a_real_browser():
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], cwd=HERE, capture_output=True).returncode:
        print("left out: no node with Playwright")
        return
    with Opened("data/it's 100%.csv", "--no-browser") as o, Opened("data/notes.sql", "--no-browser") as n:
        r = subprocess.run(["node", "-e", """
const { chromium } = require("playwright"), [file, note] = process.argv.slice(1), want = (x, y) => { if (JSON.stringify(x) !== JSON.stringify(y)) throw new Error(JSON.stringify(x) + " is not " + JSON.stringify(y)); };
(async () => {
  const b = await chromium.launch(), c = await b.newContext(), p = await c.newPage(); p.setDefaultTimeout(8000);
  await p.goto(file); await p.locator("#b-state", { hasText: "2 rows" }).waitFor();
  want((await p.locator(".sheet .line").first().innerText()).split("\\n").slice(1), ["de", "1"]); want(new URL(p.url()).hash, "#sql");
  await p.evaluate(() => { Object.defineProperty(navigator, "clipboard", { value: { writeText: async (t) => { window.copied = t; } } }); });
  await p.selectOption("#b-copy", "link"); await p.locator("#b-state", { hasText: "copied" }).waitFor(); const link = await p.evaluate(() => window.copied); want(/#sql=[\\w-]+$/.test(link), true);
  const text = await p.inputValue("#b-text"); await p.evaluate(() => localStorage.clear()); await p.goto("about:blank"); await p.goto(link); await p.waitForFunction((t) => document.querySelector("#b-text").value === t, text);
  want(await p.locator(".sheet").count(), 0);                                   // shown, but not asked
  const q = await c.newPage(); await q.goto(note); await q.locator("#b-note h1", { hasText: "Größe & Co" }).waitFor(); await q.click("#note-all"); await q.locator("#b-note .figure", { hasText: "42" }).waitFor();
  await b.close();
})().catch((e) => { console.error(e.message); process.exit(1); });""", o.link, n.link], cwd=HERE, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-2000:]


# ---- a copy of a server, or of an .rdb file ----

# Real servers to copy from: REFERENCES names several, one behind the other as in PATH.
REAL = [x for x in os.environ.get("REFERENCES", "").split(os.pathsep) if x] or [x for x in [os.environ.get("REFERENCE") or shutil.which("valkey-server") or shutil.which("redis-server")] if x]
POLITE = {"AUTH", "INFO", "REPLCONF", "SYNC", "PSYNC"}


class Copy:
    """A `bloodkv open` of a server or an .rdb file, in a folder of its own that has to be empty in the end."""
    def __init__(self, *args, env=None, wait="Ctrl and C", tty=None, seconds=30, dir=None, browser=False):
        self.mine = not dir
        self.d = dir or tempfile.mkdtemp(prefix="bloodkv-copy-")
        self.said, self.link, self.at = "", None, time.time()
        self.tty = None
        out = subprocess.PIPE
        if tty is not None:
            self.tty, theirs = os.openpty(); out = theirs
        self.p = subprocess.Popen([BIN, "open", *([] if browser else ["--no-browser"]), *args], stdin=subprocess.DEVNULL if tty is None else theirs, stdout=out, stderr=subprocess.STDOUT, start_new_session=True,
                                  env={**{k: v for k, v in os.environ.items() if k not in ("BLOODKV_PASSWORD", "REDISCLI_AUTH")}, "TMPDIR": self.d, **(env or {})})
        if tty is not None: os.close(theirs)
        self.out = threading.Thread(target=self.read, daemon=True); self.out.start()
        for ask, answer in tty or []:
            until(lambda: ask in self.said, 20); os.write(self.tty, answer.encode())
        if wait:
            until(lambda: wait in self.said or self.p.poll() is not None, seconds)
            if self.p.poll() is not None: self.out.join(5)
            assert wait in self.said, self.said
        for l in self.said.splitlines():
            if l.startswith("Open "): self.link = l[5:].strip()
        if self.link:
            self.base, _, h = self.link.partition("#")
            self.has = {k: v[0] for k, v in urllib.parse.parse_qs(h).items()}
            self.port = int(self.base.rsplit(":", 1)[1].strip("/"))

    def read(self):
        while True:
            try: d = os.read(self.tty if self.tty else self.p.stdout.fileno(), 65536)
            except OSError: return
            if not d: return
            self.said += d.decode(errors="replace")

    def c(self):
        c = Conn(self.port, timeout=30); assert c.call("AUTH", self.has["key"]) == "OK"; return c

    def info(self, name, section="replication"):
        with self.c() as c:
            for l in c.call("INFO", section).decode().splitlines():
                if l.startswith(name + ":"): return l[len(name) + 1:]

    def ask(self, query, **more):
        """A question in SQL as the page asks it: the rows, or what is wrong with it."""
        r = urllib.request.Request(self.base + "sql", data=json.dumps({"query": query, **more}).encode(), headers={"Authorization": "Basic " + base64.b64encode(("default:" + self.has["key"]).encode()).decode()})
        try: return json.load(urllib.request.urlopen(r, timeout=30))["result"]["rows"]
        except urllib.error.HTTPError as e: return e.read().decode()

    def left(self): return sorted(os.listdir(self.d))

    def code(self, seconds=20):
        """For one that ends by itself: what it says to the system. Nothing of it may be left."""
        self.p.wait(seconds); self.out.join(5)
        eq(self.left(), [])
        if self.mine: shutil.rmtree(self.d, ignore_errors=True)
        return self.p.returncode

    def __enter__(self): return self

    def __exit__(self, kind, *_):
        if self.p.poll() is None: self.p.send_signal(signal.SIGINT)
        try: self.p.wait(20)
        finally:
            if self.p.poll() is None: self.p.kill(); self.p.wait()
        if kind is None: eq((self.code(), "secret" in self.said), (0, False))


class Real:
    """A Redis or Valkey server."""
    def __init__(self, path, *args, port=None):
        self.path, self.args, self.port, self.d = path, args, port or free_port(), tempfile.mkdtemp(prefix="bloodkv-real-")
        self.start()

    def start(self):
        self.p = subprocess.Popen([self.path, "--port", str(self.port), "--dir", self.d, "--save", "", "--bind", "127.0.0.1", "--repl-diskless-sync-delay", "0", *self.args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        def there():
            assert self.p.poll() is None, "it does not start"
            try: Conn(self.port).close(); return True
            except OSError: return False
        until(there, 20)

    def c(self): return Conn(self.port, timeout=30)
    def info(self, name):
        with self.c() as c:
            for l in c.call("INFO", "everything").decode().splitlines():
                if l.startswith(name + ":"): return l[len(name) + 1:]
    def __enter__(self): return self
    def __exit__(self, *_): self.p.kill(); self.p.wait(); shutil.rmtree(self.d, ignore_errors=True)
    def __str__(self): return "redis://127.0.0.1:%d" % self.port


class Tap:
    """Stands between a copy and its source and writes down everything that is said to the source. `cut`: breaks off after so
    many bytes of an answer."""
    def __init__(self, to, cut=None):
        self.to, self.cut, self.asked, self.pairs, self.away = to, cut, [], [], False
        self.s = socket.create_server(("127.0.0.1", 0)); self.port = self.s.getsockname()[1]
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        while True:
            try: c, _ = self.s.accept()
            except OSError: return
            if self.away: c.close(); continue
            try: s = socket.create_connection(("127.0.0.1", self.to))
            except OSError: c.close(); continue
            self.pairs.append((c, s))
            threading.Thread(target=self.up, args=(c, s), daemon=True).start(); threading.Thread(target=self.down, args=(c, s), daemon=True).start()

    def up(self, c, s):
        buf = b""
        try:
            while d := c.recv(65536):
                s.sendall(d); buf += d
                while buf:
                    n, _, rest = buf.partition(b"\r\n"); a = []
                    assert n[:1] == b"*", buf[:100]
                    for _ in range(int(n[1:])):
                        l, sep, rest = rest.partition(b"\r\n")
                        if not sep or len(rest) < int(l[1:]) + 2: a = None; break
                        a.append(rest[:int(l[1:])]); rest = rest[int(l[1:]) + 2:]
                    if a is None: break
                    self.asked.append(a); buf = rest
        except OSError: pass
        self.shut(c, s)

    def down(self, c, s):
        n = 0
        try:
            while d := s.recv(65536):
                n += len(d)
                if self.cut and n > self.cut: c.sendall(d[:self.cut - n]); break
                c.sendall(d)
        except OSError: pass
        self.shut(c, s)

    def shut(self, *all):
        for x in all:
            try: x.shutdown(socket.SHUT_RDWR)
            except OSError: pass

    def drop(self):
        for x in self.pairs: self.shut(*x)
        self.pairs = []

    def names(self): return [a[0].decode() for a in self.asked]
    def __enter__(self): return self
    def __exit__(self, *_): self.s.close(); self.drop()
    def __str__(self): return "redis://127.0.0.1:%d" % self.port


class Fake:
    """Says what it is told to say: `says` has the answers by the name of the command."""
    def __init__(self, **says):
        self.says, self.asked = says, []
        self.s = socket.create_server(("127.0.0.1", 0)); self.port = self.s.getsockname()[1]
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        while True:
            try: c, _ = self.s.accept()
            except OSError: return
            threading.Thread(target=self.serve, args=(c,), daemon=True).start()

    def serve(self, c):
        f = c.makefile("rb")
        try:
            while l := f.readline():
                a = []
                for _ in range(int(l[1:])): n = int(f.readline()[1:]); a.append(f.read(n + 2)[:-2])
                self.asked.append(a)
                x = self.says.get(a[0].decode(), b"-ERR unknown command '%s'\r\n" % a[0])
                if isinstance(x, dict): x = b"$%d\r\n%s\r\n" % (len(t := "".join("%s:%s\r\n" % y for y in x.items()).encode()), t)
                if x is None: c.close(); return
                c.sendall(x)
        except (OSError, ValueError): pass

    def __enter__(self): return self
    def __exit__(self, *_): self.s.close()
    def __str__(self): return "redis://127.0.0.1:%d" % self.port


def fill(c, n=300, seed=1):
    """Some of everything that all of them know."""
    r = random.Random(seed)
    for i in range(n):
        c.call("SET", "user:%d" % i, "name %d " % i * r.randint(1, 20)); c.call("HSET", "order:%d" % i, *(y for j in range(r.randint(1, 30)) for y in ("f%d" % j, "v%d" % r.randint(0, 9999))))
        c.call("RPUSH", "list:%d" % i, *(r.randint(0, 99999) for _ in range(r.randint(1, 50)))); c.call("SADD", "set:%d" % i, *(r.randint(0, 99999) for _ in range(r.randint(1, 50))))
        c.call("ZADD", "zset:%d" % i, *(y for j in range(r.randint(1, 30)) for y in (r.random(), "m%d" % j))); c.call("XADD", "stream:%d" % (i % 20), "*", "n", i)
        if i % 7 == 0: c.call("EXPIRE", "user:%d" % i, 5000)


def everything(c, dbs=(0,)):
    """All keys with their values, as texts and numbers that can be compared."""
    out = {}
    for db in dbs:
        eq(c.call("SELECT", db), "OK")
        at = b"0"
        while True:
            got = c.call("SCAN", at, "COUNT", 1000); assert isinstance(got, list), got
            at, some = got
            for k in some:
                t = c.call("TYPE", k)
                v = {"string": lambda: c.call("GET", k), "hash": lambda: sorted(pairs(c.call("HGETALL", k))), "list": lambda: c.call("LRANGE", k, 0, -1), "set": lambda: sorted(c.call("SMEMBERS", k)),
                     "zset": lambda: [(m, float(n)) for m, n in pairs(c.call("ZRANGE", k, 0, -1, "WITHSCORES"))], "stream": lambda: c.call("XRANGE", k, "-", "+")}[str(t)]()
                out[db, k] = (str(t), v, c.call("PEXPIRETIME", k))
            if at in (b"0", 0): break
    return out


def same(here, there): eq([(k, here.get(k), there.get(k)) for k in {**there, **here} if here.get(k) != there.get(k)][:3], [])


def pairs(v): return list(zip(v[::2], v[1::2]))


def of_real(f):
    """Runs a test with each real server there is."""
    def test():
        if not REAL: return print("     left out: neither valkey-server nor redis-server found")
        for path in REAL: f(path)
    return test


@of_real
def test_a_copy_has_every_key_while_somebody_writes(path):
    with Real(path, "--databases", "300") as s, Tap(s.port) as tap, s.c() as c:
        fill(c); c.call("SELECT", 200); c.call("SET", "far", 1); c.call("SELECT", 0)
        settings = c.call("CONFIG", "GET", "*")
        stop, n = threading.Event(), [0]
        def write():
            with s.c() as w:
                while not stop.is_set(): n[0] += 1; w.call("SET", "live:%d" % (n[0] % 500), n[0]); w.call("INCR", "count"); w.call("DEL", "live:%d" % ((n[0] * 7) % 500))
        t = threading.Thread(target=write); t.start()
        with Copy(str(tap)) as o:
            with o.c() as x: until(lambda: int(x.call("GET", "count") or 0) > 0)
            time.sleep(0.5); stop.set(); t.join()
            with o.c() as x:
                until(lambda: x.call("GET", "count") == c.call("GET", "count"))
                # One that begins later.
                c.call("SELECT", 77); c.call("SET", "later", 1); c.call("SELECT", 0)
                until(lambda: x.call("SELECT", 77) == "OK" and x.call("GET", "later") == b"1")
                there, here = everything(c, (0, 77, 200)), everything(x, (0, 77, 200))
                same(here, there)
                eq((x.call("CONFIG", "GET", "databases"), x.call("CONFIG", "GET", "masterauth")), ([b"databases", b"201"], [b"masterauth", b""]))
            eq((o.info("role"), o.info("copy_of"), o.info("master_link_status"), o.info("master_host"), o.info("master_port")), ("slave", str(tap), "up", "127.0.0.1", str(tap.port)))
            assert abs(int(o.info("copy_since")) / 1000 - time.time()) < 60 and o.info("copy_ended") is None and o.info("master_software").split()[0] in ("Redis", "Valkey"), o.c().call("INFO", "replication")
        # Nothing has changed there, and nobody has asked for anything but these.
        eq(set(tap.names()), {"INFO", "REPLCONF", "SYNC"})
        eq(c.call("CONFIG", "GET", "*"), settings)
        same(everything(c, (0, 77, 200)), there)


@of_real
def test_the_browser_opens_when_the_copy_is_there(path):
    d = tempfile.mkdtemp(prefix="bloodkv-bin-")
    with open(d + "/" + ("open" if sys.platform == "darwin" else "xdg-open"), "w") as f: f.write('#!/bin/sh\nprintf "%%s\\n" "$1" >> "%s/seen"\n' % d); os.chmod(f.name, 0o755)
    for x in "sh", "uname": os.symlink(shutil.which(x), d + "/" + x)
    with Real(path, "--repl-diskless-sync-delay", "2") as s, s.c() as c:
        fill(c, 5)
        with Copy(str(s), wait="Waiting for the copy", env={"PATH": d}, browser=True) as o:
            time.sleep(1); eq((os.path.exists(d + "/seen"), "Open " in o.said), (False, False))
            until(lambda: "Ctrl and C" in o.said, 20); until(lambda: os.path.exists(d + "/seen")); time.sleep(0.3)
            eq(open(d + "/seen").read(), re.search("Open (.*\n)", o.said)[1])
    shutil.rmtree(d)


@of_real
def test_the_source_does_not_count_a_copy(path):
    with Real(path, "--min-replicas-max-lag", "1") as s, Tap(s.port) as tap, s.c() as c:
        fill(c, 20)
        with Copy(str(tap)) as o:
            c.call("SET", "a", 1)
            eq(c.call("WAIT", 1, 300), 0)
            eq(c.call("CONFIG", "SET", "min-replicas-to-write", 1), "OK")
            time.sleep(3)
            for _ in range(20): fails(c.call("SET", "a", 2), "NOREPLICAS"); time.sleep(0.2)
            # A link that breaks: now it may only ask in the way that does not count.
            time.sleep(1); tap.asked.clear(); tap.drop()
            until(lambda: "SYNC" in tap.names() and o.info("master_link_status") == "up", 20)
            assert "PSYNC" not in tap.names(), tap.names()
            time.sleep(3); fails(c.call("SET", "a", 2), "NOREPLICAS")
            c.call("CONFIG", "SET", "min-replicas-to-write", 0)
            c.call("SET", "a", 3); eq(c.call("WAIT", 1, 300), 0)
            until(lambda: o.c().call("GET", "a") == b"3")
        # To whoever looks after that server it says what it is, and a Sentinel can do nothing with it.
        eq([a[2] for a in tap.asked if a[1:2] == [b"ip-address"]][:1], [b"bloodkv-open"])


@of_real
def test_a_link_that_breaks(path):
    with Real(path) as s, Tap(s.port) as tap, s.c() as c:
        fill(c, 50)
        with Copy(str(tap)) as o:
            since = o.info("copy_since")
            tap.away = True; tap.drop()
            until(lambda: o.info("master_link_status") == "down" and "is gone" in o.said)
            c.call("SET", "missed", 1); eq(o.c().call("GET", "user:3"), c.call("GET", "user:3"))
            tap.away = False; tap.asked.clear()
            until(lambda: o.c().call("GET", "missed") == b"1", 20)
            until(lambda: "is back" in o.said)
            # Only what was missing.
            eq((o.info("copy_since"), "SYNC" in tap.names(), "PSYNC" in tap.names(), o.info("copy_ended")), (since, False, True, None))
            same(everything(o.c()), everything(c))
            eq(c.call("WAIT", 1, 300), 0)
        eq(set(tap.names()), {"INFO", "REPLCONF", "PSYNC"})


@of_real
def test_a_source_that_ends_is_not_held_up(path):
    s = Real(path)
    with s, s.c() as c:
        fill(c, 20)
        with Copy(str(s)) as o:
            at = time.time(); s.p.terminate(); s.p.wait(20); took = time.time() - at
            assert took < 4, "it took %.1f s" % took
            until(lambda: o.info("master_link_status") == "down")
            eq(o.c().call("DBSIZE"), 20 * 5 + 20)
            # It comes back with nothing, and that is what a copy shows then.
            s.start()
            until(lambda: o.info("master_link_status") == "up", 30); eq(o.c().call("DBSIZE"), 0)


@of_real
def test_a_copy_that_breaks_off_twice(path):
    with Real(path) as s, s.c() as c:
        fill(c, 300)
        with Tap(s.port, cut=30_000) as tap:
            o = Copy(str(tap), wait="broke off twice", seconds=40)
            eq((o.code(), tap.names().count("SYNC"), "PSYNC" in tap.names()), (1, 2, False))
        assert "Open " not in o.said, o.said


@of_real
def test_passwords_and_rights(path):
    with Real(path, "--requirepass", "secret pass") as s, s.c() as c:
        eq(c.call("AUTH", "secret pass"), "OK"); fill(c, 20); c.call("SELECT", 5); c.call("SET", "five", 5)
        at = time.time(); o = Copy(str(s), wait="BLOODKV_PASSWORD"); eq(o.code(), 1); assert time.time() - at < 5
        o = Copy(str(s), wait="does not take the password", env={"BLOODKV_PASSWORD": "secret wrong"}); eq((o.code(), "secret" in o.said), (1, False))
        with Copy("%s/5" % s, env={"BLOODKV_PASSWORD": "secret pass"}) as o:
            eq((o.has["db"], o.info("copy_of")), ("5", "%s/5" % s))
            with o.c() as x: x.call("SELECT", 5); eq((x.call("GET", "five"), [v for v in x.call("CONFIG", "GET", "*") if b"secret pass" in v]), (b"5", []))
            assert "secret pass" not in x_all(o), "the password shows"
        with Copy("redis://:secret%%20pass@127.0.0.1:%d" % s.port) as o: assert "part of the command" in o.said, o.said
        # At a terminal it is asked for, and does not show.
        with Copy(str(s), tty=[("Password", "secret wrong\r"), ("That is not the password", "secret pass\r")]) as o: eq(o.c().call("DBSIZE"), 20 * 5 + 20)
        def user(name, *rights): eq(c.call("ACL", "SETUSER", name, "on", ">secret", *rights), "OK"); return Copy("redis://%s@127.0.0.1:%d" % (name, s.port), env={"BLOODKV_PASSWORD": "secret"}, wait=None)
        with user("guest", "+sync", "+psync", "+replconf", "+info") as o: until(lambda: "Ctrl and C" in o.said, 20); assert "has 121 keys" in o.said, o.said
        o = user("shy", "+sync", "+replconf"); eq(o.code(), 1); assert "--yes" in o.said and "does not say how much" in o.said, o.said
        for name, right in ("shy", "+sync"), ("two", "+psync"):
            eq(c.call("ACL", "SETUSER", name, "on", ">secret", right, "+replconf"), "OK")
            with Copy("redis://%s@127.0.0.1:%d" % (name, s.port), "--yes", env={"BLOODKV_PASSWORD": "secret"}) as o: eq(o.c().call("DBSIZE"), 20 * 5 + 20); eq(o.c().call("CONFIG", "GET", "databases")[1], b"16")
        o = user("none", "+info"); eq(o.code(), 1); assert "ACL SETUSER none +sync" in o.said, o.said


def x_all(o):
    """Everything that a page could read about this server, and that others can about the program."""
    with o.c() as c: t = repr([c.call("INFO", "everything"), c.call("CONFIG", "GET", "*"), c.call("CLIENT", "LIST"), c.call("ROLE")])
    if os.path.isdir("/proc/self"): t += open("/proc/%d/cmdline" % o.p.pid).read()
    return t + o.said


@of_real
def test_encrypted(path):
    d = tempfile.mkdtemp(prefix="bloodkv-tls-")
    openssl(d, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.crt", "-subj", "/CN=an authority", "-days", "2", "-addext", "basicConstraints=critical,CA:TRUE")
    with open(d + "/ext", "w") as f: f.write("subjectAltName=DNS:localhost\n")
    openssl(d, "req", "-newkey", "rsa:2048", "-nodes", "-keyout", "s.key", "-out", "s.csr", "-subj", "/CN=localhost")
    openssl(d, "x509", "-req", "-in", "s.csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-CAcreateserial", "-out", "s.crt", "-days", "2", "-extfile", "ext")
    port = free_port()
    try: s = Real(path, "--tls-port", str(port), "--tls-cert-file", d + "/s.crt", "--tls-key-file", d + "/s.key", "--tls-ca-cert-file", d + "/ca.crt", "--tls-auth-clients", "no")
    except AssertionError: shutil.rmtree(d); return print("     left out: %s has no TLS" % path)
    with s, s.c() as c:
        fill(c, 20)
        o = Copy("rediss://localhost:%d" % port, wait="cannot be trusted"); eq(o.code(), 1); assert "--tls-ca-cert-file FILE" in o.said and "--insecure" not in o.said, o.said
        with Copy("rediss://localhost:%d" % port, "--tls-ca-cert-file", d + "/ca.crt") as o:
            c.call("SET", "a", 1); until(lambda: o.c().call("GET", "a") == b"1"); eq(o.info("copy_of"), "rediss://localhost:%d" % port)
        # One that the system trusts.
        with Copy("valkeys://localhost:%d" % port, env={"SSL_CERT_FILE": d + "/ca.crt"}) as o: eq(o.c().call("DBSIZE"), 20 * 5 + 21)
        o = Copy("rediss://127.0.0.1:%d" % port, "--tls-ca-cert-file", d + "/ca.crt", wait="another name"); eq(o.code(), 1)
        o = Copy("redis://localhost:%d" % port, wait="bloodkv:"); eq(o.code(), 1)
        o = Copy("redis://localhost:%d" % s.port, "--tls-ca-cert-file", d + "/ca.crt", wait="rediss://"); eq(o.code(), 1)
    shutil.rmtree(d)


@of_real
def test_nobody_can_write_into_a_copy(path):
    with Real(path) as s, Tap(s.port) as tap, s.c() as c:
        fill(c, 5); was = everything(c)
        with Copy(str(tap)) as o, o.c() as x:
            for a in [("SET", "a", 1), ("DEL", "user:1"), ("FLUSHALL",), ("EVAL", "return redis.call('set', KEYS[1], 1)", 1, "a"), ("EXPIRE", "user:1", 1), ("SQL", "INSERT INTO keys VALUES ('a', 'b')"), ("GETDEL", "user:1"), ("SWAPDB", 0, 1), ("FUNCTION", "FLUSH"),
                      ("REPLICAOF", "NO", "ONE"), ("REPLICAOF", "127.0.0.1", 1), ("FAILOVER",), ("CONFIG", "SET", "dir", "/tmp"), ("CONFIG", "SET", "encryption", "no"), ("CONFIG", "SET", "replicaof", "no one"), ("CONFIG", "SET", "maxmemory", "10mb"), ("MIGRATE", "127.0.0.1", s.port, "user:1", 0, 100)]:
                got = x.call(*a)
                if a[1:3] == ("SET", "maxmemory"): continue
                fails(got)
            names = [r[0].decode() for r in x.call("COMMAND") if "write" in [str(f) if isinstance(f, str) else f.decode() for f in r[2]]]
            assert len(names) > 100, names
            for n in names:
                got = x.call(n, *["user:1"] * 1); assert isinstance(got, Err), (n, got)
            same(everything(x), was)
        same(everything(c), was); eq(set(tap.names()) - POLITE, set())


def in_the_past(o, key, value, n):
    """All ways into the past, at `copy_since`, before it, and a moment later. `n` strings begin like `key`."""
    since, like = int(o.info("copy_since")), key.split(":")[0] + ":*"
    count, dark = "SELECT count(*) FROM strings('%s')" % like, "not known: this copy began at " + time.strftime("%Y-%m-%dT%H:%M:%S.", time.gmtime(since / 1000)) + "%03dZ" % (since % 1000)
    with o.c() as x:
        # As soon as the beginning is on the disk. Until then nobody gets a wrong answer.
        def there():
            got = x.call("ASOF", since, "GET", key); assert not isinstance(got, Err) or "not known yet" in got, got
            return not isinstance(got, Err)
        until(there, 10)
        for at in since - 1, "-1h", "-1d", 1000000000, "2020-01-31T12:00:00Z", dark.split(" at ")[1][:-5] + "Z" if since % 1000 else since - 1:
            for a in ("ASOF", at, "GET", key), ("ASOF", at, "SQL", count), ("SQL", count[:-1] + ", as_of = '%s')" % at), ("HISTORY", key, "SINCE", at), ("HISTORY", key, "WITHIDS", "COUNT", 5, "SINCE", at):
                got = x.call(*a); assert isinstance(got, Err) and dark in got, (a, got)
            for got in o.ask(count, as_of=str(at)), o.ask(count[:-1] + ", as_of = '%s')" % at), o.ask("SELECT * FROM (%s), (SELECT count(*) FROM strings('%s'))" % (count[:-1] + ", as_of = '%s')" % at, like)): assert dark in got, (at, got)
        for at in since, "%d.%03d" % (since // 1000, since % 1000), dark.split(" at ")[1]:
            eq((x.call("ASOF", at, "GET", key), o.ask(count, as_of=str(at)), o.ask(count[:-1] + ", as_of = '%s')" % at), x.call("HISTORY", key, "SINCE", at)), (value, [[n]], [[n]], []))
        eq(o.ask(count, as_of="%d" % (time.time() * 1000)), [[n]])
        # What is wrong for other reasons stays what it was.
        fails(x.call("ASOF", "+1h", "GET", key), "ERR a time is"); fails(x.call("ASOF", int(time.time() * 1000) + 100_000, "GET", key), "ERR that time is still to come"); fails(x.call("REVERT", key, since), "READONLY"); fails(x.call("HISTORY", key, "SINCE"), "ERR syntax")
    return since


@of_real
def test_nobody_knows_what_was_before_a_copy(path):
    with Real(path) as s, Tap(s.port) as tap, s.c() as c:
        fill(c, 30); c.call("SET", "user:1", "first")
        with Copy(str(tap)) as o, o.c() as x:
            since = in_the_past(o, "user:1", b"first", 30)
            time.sleep(0.01); c.call("SET", "user:1", "second"); c.call("SET", "user:new", 1); until(lambda: x.call("GET", "user:new") == b"1")
            (at, what), = x.call("HISTORY", "user:1"); eq((at > since, what), (True, [b"SET", b"user:1", b"second"]))
            eq((x.call("ASOF", since, "GET", "user:1"), x.call("ASOF", at, "GET", "user:1"), x.call("ASOF", at + 1, "GET", "user:1"), x.call("ASOF", x.call("HISTORY", "user:1", "WITHIDS")[0][0], "GET", "user:1")), (b"first", b"first", b"second", b"second"))
            eq((o.ask("SELECT count(*) FROM strings('user:*', as_of = '%d')" % since), o.ask("SELECT count(*) FROM strings('user:*')")), ([[30]], [[31]]))
            # It begins again with other data, and so does what is known.
            tap.away = True; s.p.kill(); s.p.wait(); s.start()
            with s.c() as d: d.call("SET", "user:1", "third")
            tap.away = False
            until(lambda: x.call("GET", "user:1") == b"third" and int(o.info("copy_since")) > since, 30)
            assert in_the_past(o, "user:1", b"third", 1) > since
            assert "not known" in x.call("ASOF", since, "GET", "user:1")
    with Copy(rdb_of(path, 50)) as o: in_the_past(o, "user:1", b"first", 50)


def rdb_of(path, n):
    """A file that a real server wrote."""
    with Real(path) as s, s.c() as c:
        fill(c, n); c.call("SET", "user:1", "first"); eq(c.call("SAVE"), "OK")
        f = tempfile.NamedTemporaryFile(prefix="bloodkv-", suffix=".rdb", delete=False); f.write(open(s.d + "/dump.rdb", "rb").read()); f.close(); atexit.register(os.remove, f.name); return f.name


@of_real
def test_too_much(path):
    with Real(path) as s, s.c() as c:
        for i in range(200): c.call("SET", "k%d" % i, "x%d" % i * 20_000)
        o = Copy(str(s), "--maxmemory", "2mb", wait="--maxmemory allows"); eq(o.code(), 1)
        # Nobody has said how much it is, and it turns out to be too much.
        eq(c.call("ACL", "SETUSER", "shy", "on", "nopass", "+sync", "+replconf"), "OK")
        o = Copy("redis://shy:x@127.0.0.1:%d" % s.port, "--yes", "--maxmemory", "2mb", wait="it needs more than"); eq(o.code(), 1)
        # It grows while somebody looks.
        c.call("FLUSHALL")
        with Copy(str(s), "--maxmemory", "20mb") as o:
            for i in range(400): c.call("SET", "k%d" % i, "x%d" % i * 20_000)
            until(lambda: "What is here stays" in o.said, 20); assert "it needs more than the 20 MB" in o.info("copy_ended") and "and uses" not in o.info("copy_ended"), o.said
            assert o.c().call("DBSIZE") > 0


@of_real
def test_a_full_disk(path):
    d = tempfile.mkdtemp(prefix="bloodkv-small-")
    if not sys.platform.startswith("linux") or subprocess.run(["mount", "-t", "tmpfs", "-o", "size=8m", "none", d], capture_output=True).returncode: os.rmdir(d); return print("     left out: no right to make a small disk")
    try:
        with Real(path) as s, Tap(s.port) as tap, s.c() as c:
            for i in range(20): c.call("SET", "k%d" % i, random.randbytes(100_000))
            # It takes the copy, but not what comes later.
            with Copy(str(tap), dir=d) as o:
                for i in range(200): c.call("SET", "k%d" % (i % 20), random.randbytes(100_000))
                until(lambda: o.info("copy_ended"), 20); until(lambda: "What is here stays" in o.said)
                assert "TMPDIR" in o.info("copy_ended"), o.said
                eq((o.info("master_link_status"), o.c().call("DBSIZE")), ("down", 20))
            # Not even the copy.
            for i in range(200): c.call("SET", "k%d" % i, random.randbytes(100_000))
            tap.asked.clear(); o = Copy(str(tap), dir=d, wait="TMPDIR"); eq((o.code(), tap.names().count("SYNC")), (1, 1))
    finally: subprocess.run(["umount", d]); os.rmdir(d)


def state(used, **more): return {"redis_version": "7.0.15", "used_memory": used, **more, "db0": "keys=5,expires=0,avg_ttl=0"}


def test_it_asks_when_there_is_much():
    with Fake(INFO=state(3 << 30)) as f:
        o = Copy(str(f), wait="--yes"); eq(o.code(), 1); assert "uses 3.0 GB" in o.said and "more than 1 GB" in o.said, o.said
        for answer in "n\n", "\n":
            o = Copy(str(f), wait="Nothing was copied", tty=[("[y/N]", answer)]); eq(o.code(), 1)
        eq({a[0] for a in f.asked}, {b"INFO"})
    if not os.path.exists("/proc/meminfo"): return print("     left out: this system does not say how much memory is free")
    with Fake(INFO=state(1 << 50)) as f:
        o = Copy(str(f), "--yes", wait="--any-size"); eq(o.code(), 1); assert "more than fits" in o.said, o.said


def test_sources_that_do_not_let_us():
    for says, words in [
        (dict(INFO=state(1000)), "download that .rdb file"),
        (dict(INFO=state(1000), REPLCONF=b"+OK\r\n", SYNC=b"-ERR unknown command 'sync'\r\n", PSYNC=b"-ERR command is not allowed\r\n"), "hosted servers"),
        (dict(INFO=state(1000, min_slaves_good_slaves=0), REPLCONF=b"+OK\r\n", SYNC=b"-NOPERM no\r\n"), "would count as one: allow it +sync"),
        (dict(INFO=state(1000, bloodkv_version="0.1.1")), "is a BloodKV server"),
        (dict(INFO=state(1000, loading=1)), "still loading"),
        (dict(INFO=state(1000, db300="keys=1,expires=0")), "database 300"),
        (dict(INFO=b"-DENIED Redis is running in protected mode\r\n"), "ssh -L"),
        (dict(INFO=None), "closed the connection"),
    ]:
        with Fake(**says) as f: o = Copy(str(f), wait=words); eq(o.code(), 1)
        assert "Open " not in o.said, o.said
    # Nothing of an address that makes no sense is repeated: any part may be the password.
    for a in "redis://user:secret", "redis://:secret:6379", "redis://a:b:secret", "http://secret", "redis://:x@127.0.0.1:1/secret", "redis://:x@127.0.0.1:secret":
        o = Copy(a, wait="an address looks like"); eq((o.code(), "secret" in o.said), (1, False))
    o = Copy("redis://127.0.0.1:%d" % free_port(), wait="cannot reach"); eq(o.code(), 1)
    for a in ("--dir", "/tmp"), ("--appendonly", "yes"), ("--replicaof", "a 1"), ("--encryption", "no"): o = Copy("redis://127.0.0.1", *a, wait="is not for a copy"); eq(o.code(), 1)


@of_real
def test_nothing_stays_behind(path):
    signal.signal(signal.SIGHUP, signal.SIG_DFL)  # started with nohup, a copy stays when the terminal goes, as it should
    with Real(path) as s, s.c() as c:
        fill(c, 50); c.call("SET", "mark", "find-me-" * 1000); c.call("SET", "large", random.randbytes(200_000))
        for sig in signal.SIGINT, signal.SIGTERM, signal.SIGHUP:
            o = Copy(str(s))
            eq(len(o.left()), 1); eq(os.stat(o.d + "/" + o.left()[0]).st_mode & 0o7777, 0o700)
            o.p.send_signal(sig); o.p.send_signal(sig); eq(o.code(), 0)
        # A terminal that is closed.
        o = Copy(str(s), tty=[]); os.close(o.tty); o.p.send_signal(signal.SIGHUP); o.p.wait(20); eq(o.left(), []); shutil.rmtree(o.d)
        # In the middle of the copy.
        with Tap(s.port) as tap:
            real = tap.shut; tap.cut = 20_000; tap.shut = lambda *_: None
            o = Copy(str(tap), wait="Getting the copy"); o.p.send_signal(signal.SIGINT); eq(o.code(), 0); tap.shut = real
        # After a hard stop nobody can read what is left, and the next one removes it.
        d = tempfile.mkdtemp(prefix="bloodkv-copy-"); one = Copy(str(s), dir=d); time.sleep(1.5)
        two = Copy(str(s), dir=d); eq(len(one.left()), 2)  # each leaves the other alone
        one.p.kill(); one.p.wait(); two.p.send_signal(signal.SIGINT); two.p.wait(20)
        eq(len(one.left()), 1); left = d + "/" + one.left()[0]; size = 0
        for at, _, names in os.walk(left):
            for n in names: x = open(at + "/" + n, "rb").read(); size += len(x); assert b"find-me" not in x and b"user:" not in x and b"order" not in x, n
        assert size > 1000
        # Only what is certainly ours.
        name = os.path.basename(left)
        others = {"bloodkv-open-" + "a" * 32: 0o700, "bloodkv-open-" + "b" * 32: 0o755, "bloodkv-open-xyz": 0o700}
        for n, mode in others.items(): os.mkdir(d + "/" + n); os.chmod(d + "/" + n, mode); open(d + "/%s/owner" % n, "w").write("mine" if "aaa" in n else open(left + "/owner").read())
        os.symlink(left, d + "/bloodkv-open-" + "c" * 32)
        o = Copy(str(s), dir=d); o.p.send_signal(signal.SIGINT); o.p.wait(20)
        eq(sorted(os.listdir(d)), sorted([*others, "bloodkv-open-" + "c" * 32])); shutil.rmtree(d)


@of_real
def test_a_file_of_theirs(path):
    d = tempfile.mkdtemp(prefix="bloodkv-rdb-"); f = d + "/yester day.rdb"
    with Real(path, "--enable-debug-command", "yes") as s, s.c() as c:
        fill(c, 100); c.call("SELECT", 3); c.call("SET", "three", 3); c.call("SET", "short", 1, "PX", 1); c.call("DEBUG", "SET-ACTIVE-EXPIRE", 0); c.call("SET", "soon", 1, "PX", 300); c.call("SELECT", 0)
        was = everything(c); eq(c.call("SAVE"), "OK"); shutil.copy(s.d + "/dump.rdb", f)
    time.sleep(0.5); data = open(f, "rb").read(); stamp = os.stat(f).st_mtime_ns
    with Copy(f) as o, o.c() as x:
        eq({k: v for k, v in everything(x).items() if was.get(k) != v}, {}); eq(x.call("DBSIZE"), len(was)); x.call("SELECT", 3); eq((x.call("GET", "three"), x.call("GET", "soon")), (b"3", None))
        eq((o.info("role"), o.info("copy_of"), o.info("master_host"), o.info("master_link_status"), o.info("copy_ended")), ("slave", f, "", "up", None))
        assert "written by" in o.said and "more had run out" in o.said, o.said
        fails(x.call("SET", "a", 1), "READONLY")
        eq(x.call("CONFIG", "GET", "databases")[1], b"16")
    with open(d + "/plain", "wb") as g: g.write(data)
    with Copy(d + "/plain") as o: pass  # known by how it begins
    eq((open(f, "rb").read() == data, os.stat(f).st_mtime_ns), (True, stamp))
    for name, bad, words in [("cut.rdb", data[:len(data) // 2], "bloodkv:"), ("byte.rdb", data[:len(data) // 2] + bytes([data[len(data) // 2] ^ 1]) + data[len(data) // 2 + 1:], "bloodkv:"), ("empty.rdb", b"", "is empty"), ("other.rdb", b"land,n\nde,1\n" * 100, "is no .rdb file")]:
        with open(d + "/" + name, "wb") as g: g.write(bad)
        o = Copy(d + "/" + name, wait=words); eq((o.code(), "Open " in o.said), (1, False))
    o = Copy(d + "/nothing.rdb", wait="there is no"); eq(o.code(), 1)
    shutil.rmtree(d)


if __name__ == "__main__":
    main(globals())
