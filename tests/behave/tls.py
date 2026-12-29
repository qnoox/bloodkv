#!/usr/bin/env python3
"""Encrypted connections: `tls-port` and everything around it. The certificates are made here, new for every run."""
import atexit, ctypes, ctypes.util, os, random, shutil, signal, socket, ssl, subprocess, sys, tempfile, threading, time
import rig
from rig import Conn, Err, eq, fails, free_port, main, until

if not shutil.which("openssl"):
    print("left out: no openssl command to make certificates with"); sys.exit(0)

DIR = tempfile.mkdtemp(prefix="bloodkv-tls-")
atexit.register(lambda: rig.FAILED or shutil.rmtree(DIR, ignore_errors=True))
DRIVER = ["--io-uring", "yes"]


def at(name):
    return os.path.join(DIR, name)


def openssl(*args, input=None):
    r = subprocess.run(["openssl", *args], cwd=DIR, input=input, capture_output=True)
    assert r.returncode == 0, r.stderr.decode()
    return r.stdout


def static():
    """The build that is all in one piece cannot load OpenSSL. It has to say so, and nothing else in here is for it."""
    r = subprocess.run([rig.BIN, "cli", "--tls", "ping"], capture_output=True, text=True, timeout=20)
    return "the static one" in r.stdout + r.stderr


if static():
    r = subprocess.run([rig.BIN, "--port", "0", "--tls-port", str(free_port()), "--dir", DIR, "--tls-cert-file", "x", "--tls-key-file", "x", "--tls-auth-clients", "no"], capture_output=True, text=True, timeout=20)
    assert r.returncode == 1 and "take the one for glibc" in r.stdout + r.stderr, r
    print("left out: a static build, it has no TLS and says so"); sys.exit(0)


def authority(name):
    openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", name + ".key", "-out", name + ".crt", "-days", "30", "-subj", "/CN=" + name,
            "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign")


def certificate(name, by="ca", names="DNS:localhost,IP:127.0.0.1", serial=None, days=30, password=None):
    how = ["-aes256", "-pass", "pass:" + password] if password else []
    openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", name + ".key", *how)
    with open(at(name + ".ext"), "w") as f:
        f.write("subjectAltName=%s\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n" % names)
    ask = openssl("req", "-new", "-key", name + ".key", "-subj", "/CN=" + name, *(["-passin", "pass:" + password] if password else []))
    openssl("x509", "-req", "-CA", by + ".crt", "-CAkey", by + ".key", "-set_serial", str(serial or random.getrandbits(60)), "-days", str(days), "-extfile", name + ".ext", "-out", name + ".crt", input=ask)


authority("ca"); authority("stranger")
certificate("server"); certificate("client"); certificate("fake", by="stranger")


class Server(rig.Server):
    """One that also listens on `tls`. Its clients need no certificate unless a test says so."""

    def __init__(self, *args, cert="server", ca=True, clients="no", tls_only=False, **kw):
        self.tls = free_port()
        more = ["--tls-port", str(self.tls), "--tls-cert-file", at(cert + ".crt"), "--tls-key-file", at(cert + ".key"), "--tls-auth-clients", clients]
        super().__init__(*DRIVER, *more, *(["--tls-ca-cert-file", at("ca.crt")] if ca else []), *args, **kw)

    def secure(self, **kw):
        return Secure(self.tls, **kw)

    def rss(self):
        with open("/proc/%d/statm" % self.p.pid) as f: return int(f.read().split()[1]) * 4096


def context(cert=None, ca="ca", low=None, high=None):
    c = ssl.create_default_context(cafile=at(ca + ".crt"))
    if cert:
        c.load_cert_chain(at(cert + ".crt"), at(cert + ".key"))
    if low: c.minimum_version = low
    if high: c.maximum_version = high
    return c


class Secure(Conn):
    def __init__(self, port, host="127.0.0.1", ctx=None, session=None, timeout=10, **kw):
        s = socket.create_connection((host, port), timeout=timeout)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.s = (ctx or context(**kw)).wrap_socket(s, server_hostname=host, session=session, suppress_ragged_eofs=False)
        self.buf = b""


def refused(f):
    """A client learns that it is not let in at the latest when it says something."""
    try:
        c = f()
        c.call("ping")
    except (ssl.SSLError, ConnectionError) as e:
        return str(e)
    raise AssertionError("let in")


def both(f):
    """The same test with both ways to wait for the network."""
    def ring(): DRIVER[1] = "yes"; f()
    def poll(): DRIVER[1] = "no"; f()
    f.__globals__[f.__name__ + "_ring"], f.__globals__[f.__name__ + "_poll"] = ring, poll


# ---- the server ----

@both
def test_everything_works_as_without():
    v12, v13 = ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3
    with Server("--requirepass", "secret") as s:
        for v in (v12, v13):
            c = s.secure(low=v, high=v)
            eq(c.s.version(), "TLSv1.2" if v == v12 else "TLSv1.3")
            fails(c.call("get", "a"), "NOAUTH"); eq(c.call("auth", "secret"), "OK")
            eq((c.call("set", "a", "b"), c.call("get", "a")), ("OK", b"b"))
            # many small ones at once, and replies of all sizes, around those a record can have
            n = 5000
            eq(c.many([("set", "k%d" % i, i) for i in range(n)]), ["OK"] * n)
            eq(c.many([("get", "k%d" % i) for i in range(n)]), [b"%d" % i for i in range(n)])
            for size in (1, 16_383, 16_384, 16_385, 65_536, 131_071, 131_072, 131_073, 1_000_000, 30_000_000):
                d = os.urandom(1024) * (size // 1024 + 1)
                eq(c.call("set", "big", d[:size]), "OK")
                assert c.call("get", "big") == d[:size], size
            assert c.many([("get", "big")] * 3 + [("ping",)]) == [d[:size]] * 3 + ["PONG"]
            # one byte per record
            for b in Conn.pack(("echo", "slowly")): c.s.sendall(bytes([b]))
            eq(c.read(), b"slowly")
            c.close()


@both
def test_news_and_waiting():
    with Server() as s:
        a, b, plain = s.secure(), s.secure(), s.conn()
        a.call("subscribe", "news")
        for i in range(200): (b if i % 2 else plain).call("publish", "news", i)
        eq([a.read() for _ in range(200)], [[b"message", b"news", b"%d" % i] for i in range(200)])
        c = s.secure(); c.send("blpop", "q", 0); until(lambda: plain.call("info", "clients").decode().count("blocked_clients:1"))
        plain.call("rpush", "q", "x"); eq(c.read(), [b"q", b"x"])
        eq(c.many([("multi",), ("incr", "n"), ("incr", "n"), ("exec",)])[-1], [1, 2])
        eq(sum(b"laddr=127.0.0.1:%d" % s.tls in l for l in plain.call("client", "list").splitlines()), 3)


@both
def test_who_may_come_in():
    with Server(clients="yes") as s:
        eq(s.secure(cert="client").call("ping"), "PONG")
        for ctx in (context(), context(cert="fake")): refused(lambda: s.secure(ctx=ctx))
        t = s.client().call("info", "stats").decode()
        assert "tls_handshake_failures:2" in t, t
        eq(s.client().call("config", "set", "tls-auth-clients", "optional"), "OK")
        eq(s.secure(cert="client").call("ping"), "PONG"); eq(s.secure().call("ping"), "PONG")
        refused(lambda: s.secure(cert="fake"))
        eq(s.client().call("config", "set", "tls-auth-clients", "no"), "OK")
        for ctx in (context(), context(cert="fake")): eq(s.secure(ctx=ctx).call("ping"), "PONG")
        # And the client can tell that it is us.
        for ctx in (context(ca="stranger"), context(cert="client", ca="stranger")): refused(lambda: s.secure(ctx=ctx))


@both
def test_who_speaks_plainly_is_told():
    with Server() as s:
        for said, answer in ((b"PING\r\n", b""), (b"*1\r\n$4\r\nPING\r\n", b""), (b"\x00" * 100, b""), (b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n", b"HTTP/1.1 400")):
            with socket.create_connection(("127.0.0.1", s.tls), 5) as c:
                c.sendall(said); got = b""
                try:
                    while d := c.recv(4096): got += d
                except ConnectionResetError: pass
                assert got.startswith(answer) and b"PONG" not in got, got
        eq(s.secure().call("ping"), "PONG")


@both
def test_nothing_is_lost_at_the_end():
    """What was asked for before QUIT comes, all of it, and then the news that it was all."""
    with Server() as s:
        c = s.secure(); c.call("set", "big", "x" * 5_000_000)
        c.s.sendall(Conn.pack(("get", "big")) * 5 + Conn.pack(("quit",)))
        for _ in range(5): eq(len(c.read()), 5_000_000)
        eq(c.read(), "OK"); eq(c.s.recv(100), b"")  # without a goodbye this would raise
        c = s.secure(); me = c.call("client", "id")
        eq(s.client().call("client", "kill", "id", me), 1)
        try: eq(c.s.recv(100), b"")
        except ssl.SSLEOFError: pass  # no goodbye for those thrown out
        # The other way around: whoever hangs up without a word does no harm, nor does a goodbye.
        for polite in (True, False) * 20:
            c = s.secure(); c.send("get", "big")
            if polite:
                eq(len(c.read()), 5_000_000); c.s.unwrap().close()
            else: c.s.close()
        until(lambda: "connected_clients:1\r" in s.client().call("info", "clients").decode())


@both
def test_web():
    with Server() as s:
        def ask(what, body=b""):
            c = s.secure()
            c.s.sendall(b"%s HTTP/1.1\r\nHost: localhost\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s" % (what, len(body), body)); got = b""
            while d := c.s.recv(65536): got += d
            return got
        s.client().call("set", "a", "b" * 300_000)
        assert b"200 OK" in ask(b"GET /").split(b"\r\n")[0]
        got = ask(b"GET /get/a"); assert b"200 OK" in got.split(b"\r\n")[0] and got.count(b"b") >= 300_000, got[:300]


@both
def test_garbage_does_no_harm():
    with Server() as s:
        c = s.client(); c.call("config", "set", "timeout", 1)
        # a real first message, to spoil
        wire = ssl.MemoryBIO(); h = context().wrap_bio(ssl.MemoryBIO(), wire, server_hostname="localhost")
        try: h.do_handshake()
        except ssl.SSLWantReadError: pass
        hello = wire.read(); rnd = random.Random(7); socks = []
        for i in range(400):
            d = bytearray(hello)
            for _ in range(rnd.choice((1, 1, 2, 10))): d[rnd.randrange(len(d))] = rnd.randrange(256)
            if i % 3 == 0: d = d[:rnd.randrange(len(d))]
            if i % 7 == 0: d = bytearray(rnd.randbytes(rnd.randrange(1, 40_000)))
            x = socket.create_connection(("127.0.0.1", s.tls), 5); x.sendall(d); socks.append(x)
            if len(socks) > 50: socks.pop(0).close()
        # in the middle of a good connection, too
        for i in range(60):
            x = s.secure(); raw = socket.socket(fileno=os.dup(x.s.fileno()))
            raw.sendall(bytes([rnd.choice((20, 21, 22, 23, 99)), 3, 3]) + rnd.randbytes(rnd.randrange(1, 3000)))
            raw.close(); x.s.close()
        for x in socks: x.close()
        eq(s.secure().call("ping"), "PONG")
        def left(): x = s.client(); n = x.call("info", "clients").decode(); x.close(); return "connected_clients:1\r" in n
        until(left, 8)  # not even `c`, which has had nothing to do for longer than allowed


def test_no_memory_is_lost():
    with Server(clients="optional") as s:
        c = s.client()
        def round(n):
            good, bad = context(cert="client"), context(cert="fake")
            for i in range(n):
                if i % 5 == 0: refused(lambda: s.secure(ctx=bad)); continue
                x = s.secure(ctx=good); x.call("get", "a"); x.close()
                if i % 50 == 0: eq(c.call("config", "set", "tls-session-cache-timeout", 300 + i), "OK")

        eq(c.call("config", "set", "tls-session-caching", "no"), "OK")
        round(300); was = s.rss(); round(1500); more = s.rss() - was
        assert more < 6_000_000, "%d bytes more after 1500 connections" % more


@both
def test_many_at_once():
    """From several threads, while a slow script runs now and then and connections come and go."""
    with Server("--busy-reply-threshold", "50") as s:
        stop, bad = time.time() + 2.5, []

        def work(i):
            ctx = context()
            try:
                while time.time() < stop:
                    c = s.secure(ctx=ctx)
                    for j in range(30):
                        k, v = "k%d" % i, "%d:" % j * random.randrange(1, 9000)
                        for got, want in zip(c.many([("set", k, v), ("get", k), ("strlen", k)]), ("OK", v.encode(), len(v))):
                            if got != want and not (isinstance(got, Err) and got.startswith("BUSY")): raise AssertionError((got[:80], want[:80]))
                            if isinstance(got, Err): time.sleep(0.01); break
                    c.close()
            except Exception as e: bad.append(repr(e))

        def slow():
            c = s.secure()
            # several at once, so that there is something to send when the next one begins
            while time.time() < stop: c.many([("get", "k0")] * 20 + [("eval", "local n = 0 for i = 1, 3000000 do n = n + 1 end return n", 0)] + [("get", "k0")] * 20); time.sleep(0.2)

        def told(f):
            try: f()
            except Exception as e: bad.append(repr(e))

        ts = [threading.Thread(target=work, args=(i,)) for i in range(12)] + [threading.Thread(target=told, args=(slow,))]
        for t in ts: t.start()
        for t in ts: t.join()
        eq(bad, [])


@both
def test_a_script_while_replies_are_on_their_way():
    """While a script runs, something else stands in for its connection. Nothing may get lost or come twice."""
    with Server() as s:
        c, d = s.secure(), s.client()
        c.call("hello", 3); c.call("subscribe", "news")
        big = os.urandom(1 << 20) * 5; d.call("set", "big", big)
        news = [bytes([65 + i]) * 200_000 for i in range(6)]
        for _ in range(3):
            c.send("get", "big"); time.sleep(0.05)  # not read yet, so most of it waits in the server
            c.send("eval", "local n = 0 for i = 1, 8000000 do n = n + 1 end return n", 0); time.sleep(0.05)
            for x in news: d.call("publish", "news", x)
            c.send("echo", "after"); time.sleep(0.05)
            got = [c.read() for _ in range(3 + len(news))]
            assert got[0] == big
            eq([x[2][:1] + b"%d" % len(x[2]) for x in got if isinstance(x, rig.Push)], [x[:1] + b"200000" for x in news])
            eq([x for x in got[1:] if not isinstance(x, rig.Push)], [8_000_000, b"after"])


@both
def test_the_last_word_counts():
    """What comes together with a goodbye is done, and answered."""
    script, slow = ("eval", "return 7", 0), ("eval", "local n = 0 for i = 1, 3000000 do n = n + 1 end return n", 0)
    with Server() as s:
        for first, then, want in (([("set", "a", 1), ("get", "a")], [], b"+OK\r\n$1\r\n1\r\n"), ([script, script], [], b":7\r\n:7\r\n"), ([slow], [("get", "a"), script], b":3000000\r\n$1\r\n1\r\n:7\r\n")) * 5:
            inn, out = ssl.MemoryBIO(), ssl.MemoryBIO(); t = context().wrap_bio(inn, out, server_hostname="localhost")
            with socket.create_connection(("127.0.0.1", s.tls), 5) as c:
                def go(f):
                    while True:
                        try: return f()
                        except ssl.SSLWantReadError:
                            c.sendall(out.read()); inn.write(c.recv(65536))
                go(t.do_handshake); t.write(b"".join(Conn.pack(x) for x in first))
                if then: c.sendall(out.read()); time.sleep(0.03); t.write(b"".join(Conn.pack(x) for x in then))
                try: t.unwrap()
                except ssl.SSLWantReadError: pass
                c.sendall(out.read()); raw = b""
                while d := c.recv(65536): raw += d
                inn.write(raw); got = b""
                try:
                    while d := t.read(65536): got += d
                except ssl.SSLZeroReturnError: pass
                eq(got, want)


@both
def test_a_long_chain_of_certificates():
    """Some authorities send a lot. That is no reason to cut off somebody who has not logged in yet."""
    with open(at("long.crt"), "w") as f:
        for name in ["server.crt"] + ["ca.crt"] * 60: f.write(open(at(name)).read())
    shutil.copy(at("server.key"), at("long.key"))
    with Server("--requirepass", "secret", cert="long") as s:
        for v in (ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3):
            for _ in range(20):
                c = socket.socket(); c.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096); c.connect(("127.0.0.1", s.tls)); c.settimeout(10)
                x = Secure.__new__(Secure); x.s = context(low=v, high=v).wrap_socket(c, server_hostname="localhost"); x.buf = b""
                eq(x.call("auth", "secret"), "OK"); eq(x.call("ping"), "PONG"); x.close()


@both
def test_somebody_who_wants_new_keys_forever():
    """Each request for new keys has an answer. Nobody can fill the memory by not reading them."""
    lib = ctypes.CDLL(ctypes.util.find_library("ssl") or "libssl.so.3"); P, I = ctypes.c_void_p, ctypes.c_int
    def fn(name, res, *args): f = getattr(lib, name); f.restype, f.argtypes = res, args; return f
    connect, update, go = fn("SSL_connect", I, P), fn("SSL_key_update", I, P, I), fn("SSL_do_handshake", I, P)
    ctx = fn("SSL_CTX_new", P, P)(fn("TLS_client_method", P)())
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    with Server() as s, socket.socket() as c:
        c.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096); c.connect(("127.0.0.1", s.tls)); c.settimeout(10)
        before = s.rss()
        ssl_ = fn("SSL_new", P, P)(ctx); fn("SSL_set_fd", I, P, I)(ssl_, c.fileno()); c.setblocking(True); eq(connect(ssl_), 1)
        n, end = 0, time.time() + 20
        while time.time() < end and update(ssl_, 1) == 1 and go(ssl_) == 1: n += 1
        assert time.time() < end, "still connected after %d" % n
        assert n > 1000, n
        assert s.rss() - before < 40 << 20, (before, s.rss())
        eq(s.client().call("ping"), "PONG")
        fn("SSL_free", None, P)(ssl_)


# ---- settings and certificates ----

def test_what_is_missing_is_said():
    def why(*args, **kw):
        try: rig.Server("--tls-port", str(free_port()), *args).stop()
        except RuntimeError as e: return str(e)
        raise AssertionError("it started")

    pair = ["--tls-cert-file", at("server.crt"), "--tls-key-file", at("server.key")]
    for args, word in (([], "tls-cert-file is not set"), (pair[:2], "tls-key-file is not set"), (pair, "tls-ca-cert-file"), ([*pair, "--tls-auth-clients", "no", "--tls-protocols", "TLSv1.1"], "Older versions are not safe"),
                       ([*pair[:2], "--tls-key-file", at("client.key"), "--tls-auth-clients", "no"], "does not belong to"), (["--tls-cert-file", at("none.crt"), *pair[2:], "--tls-auth-clients", "no"], "none.crt"),
                       ([*pair, "--tls-ca-cert-file", at("server.key")], "server.key"), ([*pair, "--tls-auth-clients", "no", "--tls-ciphers", "nonsense"], "tls-ciphers"),
                       ([*pair, "--tls-auth-clients", "maybe"], "maybe"), ([*pair, "--tls-auth-clients", "no", "--bind", "0.0.0.0"], "refusing to listen")):
        t = why(*args); assert word in t, (word, t)


def test_a_key_with_a_password():
    certificate("locked", password="open sesame")
    with Server("--tls-key-file-pass", "open sesame", cert="locked") as s: eq(s.secure().call("ping"), "PONG")
    for args in ([], ["--tls-key-file-pass", "wrong"]):
        try: Server(*args, cert="locked").stop(); raise AssertionError("it started")
        except RuntimeError as e: assert "locked.key" in str(e), e


@both
def test_settings_while_it_runs():
    with Server(clients="yes") as s:
        c = s.client(); old = s.secure(cert="client")
        for args in (("tls-cert-file", at("none.crt")), ("tls-key-file", at("client.key")), ("tls-ca-cert-file", ""), ("tls-ciphers", "nonsense"), ("tls-cert-file", "")):
            fails(c.call("config", "set", *args), "ERR CONFIG SET failed")
            eq(s.secure(cert="client").call("ping"), "PONG")
        eq(c.call("config", "get", "tls-cert-file"), [b"tls-cert-file", at("server.crt").encode()])
        # both at once, as they only fit together
        eq(c.call("config", "set", "tls-cert-file", at("client.crt"), "tls-key-file", at("client.key")), "OK")
        x = s.secure(cert="client"); eq(x.s.getpeercert()["subject"], ((("commonName", "client"),),))
        eq(c.call("config", "set", "tls-protocols", "TLSv1.2"), "OK"); eq(s.secure(cert="client").s.version(), "TLSv1.2")
        eq(c.call("config", "set", "tls-protocols", "TLSv1.3"), "OK"); eq(s.secure(cert="client").s.version(), "TLSv1.3")
        refused(lambda: s.secure(cert="client", high=ssl.TLSVersion.TLSv1_2))
        eq(c.call("config", "set", "tls-protocols", "", "tls-ciphers", "ECDHE-ECDSA-AES256-GCM-SHA384", "tls-prefer-server-ciphers", "yes"), "OK")
        eq(s.secure(cert="client", high=ssl.TLSVersion.TLSv1_2).s.cipher()[0], "ECDHE-ECDSA-AES256-GCM-SHA384")
        eq(c.call("config", "set", "tls-ciphersuites", "TLS_CHACHA20_POLY1305_SHA256"), "OK"); eq(s.secure(cert="client").s.cipher()[0], "TLS_CHACHA20_POLY1305_SHA256")
        eq(old.call("ping"), "PONG")  # nothing of this touches those that are open


def test_renewed_certificates():
    certificate("live", serial=1)
    with Server("--tls-auto-reload-interval", "1", cert="live") as s:
        number = lambda: int(s.secure().s.getpeercert()["serialNumber"], 16)
        old = s.secure(); eq(number(), 1)
        certificate("next", serial=2)
        # First the one, then the other, as tools do it. In between they do not fit together.
        os.replace(at("next.crt"), at("live.crt")); time.sleep(1.6); eq(number(), 1)
        assert "the old ones stay" in s.output(), s.output()
        os.replace(at("next.key"), at("live.key")); until(lambda: number() == 2, 4)
        eq(old.call("ping"), "PONG")
        # A link that points somewhere else now
        certificate("third", serial=3); certificate("fourth", serial=4)
        for x in ("crt", "key"): os.replace(at("third." + x), at("live." + x))
        until(lambda: number() == 3, 4)
        for x in ("crt", "key"): os.symlink(at("fourth." + x), at("link")); os.replace(at("link"), at("live." + x))
        until(lambda: number() == 4, 4)


@both
def test_coming_back_is_faster():
    with Server() as s:
        ctx = context(high=ssl.TLSVersion.TLSv1_2)
        a = s.secure(ctx=ctx); a.call("ping"); b = s.secure(ctx=ctx, session=a.s.session); assert b.s.session_reused
        eq(s.client().call("config", "set", "tls-session-caching", "no"), "OK")
        a = s.secure(ctx=ctx); a.call("ping"); b = s.secure(ctx=ctx, session=a.s.session); assert not b.s.session_reused


def test_only_tls():
    """`port 0` leaves nothing that is not encrypted."""
    s = Server(start=False); s.port = 0
    s.start(wait=False)

    def there():
        try: return s.secure().call("ping") == "PONG"
        except OSError: return False
    until(there); c = s.secure()
    t = c.call("info", "server").decode(); assert "tcp_port:0\r" in t and "tls_port:%d\r" % s.tls in t, t
    eq(s.stop(), 0)


# ---- the other side: our tools, and replicas ----

def tool(s, *args, code=0, input=None, name="cli"):
    r = subprocess.run([rig.BIN, name, "-p", str(s.tls), *args], capture_output=True, input=input, timeout=30)
    assert r.returncode == code, (r.returncode, r.stdout[-300:], r.stderr[-300:])
    return (r.stdout + r.stderr).decode()


def test_the_command_line():
    ca = ("--cacert", at("ca.crt"))
    with Server() as s:
        eq(tool(s, *ca, "set", "a", "b"), "OK\n"); eq(tool(s, *ca, "get", "a"), "b\n")
        eq(tool(s, *ca, "-h", "localhost", "get", "a"), "b\n")
        eq(subprocess.run([rig.BIN, "cli", *ca, "-u", "rediss://127.0.0.1:%d/0" % s.tls, "get", "a"], capture_output=True).stdout, b"b\n")
        eq(tool(s, "--insecure", "get", "a"), "b\n")
        # large ones, and many lines from standard input
        eq(tool(s, *ca, "-x", "set", "big", input=b"x" * 5_000_000), "OK\n"); eq(len(tool(s, *ca, "get", "big")), 5_000_001)
        eq(tool(s, *ca, input=b"".join(b"set k%d %d\n" % (i, i) for i in range(20_000)) + b"dbsize\n").split("\n")[-2], "20002")
        assert "/s " in tool(s, *ca, "-n", "2000", "-t", "set,get", "-P", "10", name="bench")
        # What goes wrong is said so that one can do something about it.
        assert "--cacert" in tool(s, "--tls", "ping", code=1)
        assert "--cacert" in tool(s, "--cacert", at("stranger.crt"), "ping", code=1)
        assert "--sni" in tool(s, *ca, "--sni", "example.com", "ping", code=1); eq(tool(s, *ca, "--sni", "localhost", "ping"), "PONG\n")
        assert "--cert" not in tool(s, "--insecure", "-h", "127.0.0.1", "nonsense", code=1)
        assert "belong together" in tool(s, *ca, "--cert", at("client.crt"), "ping", code=1)
        assert "none.crt" in tool(s, "--cacert", at("none.crt"), "ping", code=1)
        s.tls = s.port; assert "does not speak TLS" in tool(s, *ca, "ping", code=1)
    with Server(clients="yes") as s:
        assert "--cert" in tool(s, *ca, "ping", code=1)
        eq(tool(s, *ca, "--cert", at("client.crt"), "--key", at("client.key"), "ping"), "PONG\n")


def linked(s):
    return "master_link_status:up" in s.client().call("info", "replication").decode()


@both
def test_replicas():
    with Server(clients="yes") as a:
        c = a.client(); c.many([("set", "key:%d" % i, "v" * 200) for i in range(50_000)])
        with Server("--tls-replication", "yes", "--replicaof", "127.0.0.1", str(a.tls), clients="yes") as b:
            until(lambda: linked(b))
            for i in range(2000): c.call("incr", "n")
            eq(c.call("wait", 1, 5000), 1); eq(b.client().call("get", "n"), b"2000"); eq(b.client().call("dbsize"), 50_001)
            t = c.call("info", "replication").decode(); assert "port=%d" % b.tls in t, t  # where it can be reached the same way
            # Cut off, it comes back by itself, and gets the rest.
            c.call("client", "kill", "type", "replica"); c.call("set", "later", 1)
            until(lambda: b.client().call("get", "later") == b"1")
            # A copy of everything, larger than what fits into one go
            c.call("set", "big", os.urandom(1 << 20) * 30); eq(c.call("wait", 1, 10_000), 1)
            eq(b.client().call("get", "big"), c.call("get", "big"))
            # They swap roles: from then on it is the other one that connects
            eq(c.call("config", "set", "tls-replication", "yes", "tls-client-cert-file", at("client.crt"), "tls-client-key-file", at("client.key")), "OK")
            eq(c.call("failover", "to", "127.0.0.1", b.tls, "timeout", 10_000), "OK")
            until(lambda: linked(a))
            eq(b.client().call("incr", "n"), 2001); until(lambda: c.call("get", "n") == b"2001")
            eq(b.client().call("role")[0], b"master"); assert a.output().count("getting a copy") == 0, a.output()


@both
def test_a_replica_without_a_certificate():
    with Server() as a, rig.Server(*DRIVER, "--tls-replication", "yes", "--tls-ca-cert-file", at("ca.crt"), "--replicaof", "127.0.0.1", str(a.tls)) as b:
        a.client().call("set", "a", 1); until(lambda: b.client().call("get", "a") == b"1")


@both
def test_a_replica_checks_whom_it_follows():
    with Server(cert="fake", ca=False) as wrong, Server(clients="yes") as right:
        wrong.client().call("set", "a", "bad")
        with Server("--tls-replication", "yes", "--replicaof", "127.0.0.1", str(wrong.tls)) as b:
            until(lambda: "no encrypted connection" in b.output())
            assert not linked(b); eq(b.client().call("get", "a"), None)
            # and is checked itself
            eq(b.client().call("config", "set", "tls-client-cert-file", at("fake.crt"), "tls-client-key-file", at("fake.key")), "OK")
            b.client().call("replicaof", "127.0.0.1", right.tls); time.sleep(1.5); assert not linked(b)
            eq(b.client().call("config", "set", "tls-client-cert-file", at("client.crt"), "tls-client-key-file", at("client.key")), "OK")
            until(lambda: linked(b))


def speaks(port, tls):
    """Whether somebody answers there in this way, and not in the other one."""
    def ask(tls):
        try:
            c = Secure(port, timeout=3) if tls else Conn(port, timeout=3)
            return c.call("ping") == "PONG"
        except (OSError, EOFError, ConnectionError): return False
    return ask(tls) and not ask(not tls)


@both
def test_from_plain_to_encrypted_and_back():
    with Server() as s:
        c, p = s.client(), s.port
        old = s.secure()
        # The same port, in one step and in two. Whoever is there goes on the way they came.
        for _ in range(5):
            eq(c.call("config", "set", "port", 0, "tls-port", p), "OK"); assert speaks(p, True)
            eq(c.call("config", "set", "tls-port", 0, "port", p), "OK"); assert speaks(p, False)
        eq(c.call("config", "set", "port", 0), "OK"); eq(c.call("config", "set", "tls-port", p), "OK"); assert speaks(p, True)
        assert b"tcp_port:0\r\n" in c.call("info", "server") and b"tls_port:%d\r\n" % p in c.call("info", "server")
        eq(c.call("config", "set", "tls-port", 0), "OK"); eq(c.call("config", "set", "port", p), "OK"); assert speaks(p, False)
        eq((c.call("ping"), old.call("ping")), ("PONG", "PONG"))
        eq(c.call("config", "set", "port", s.tls, "tls-port", p), "OK"); assert speaks(p, True) and speaks(s.tls, False)  # they trade places


@both
def test_encrypted_only_from_now_on():
    """A server that knew nothing of TLS when it started."""
    with rig.Server(*DRIVER) as s:
        c, p = s.client(), free_port()
        fails(c.call("config", "set", "tls-port", p), "ERR CONFIG SET failed (possibly related to argument 'tls-port') - Unable to update TLS configuration")
        eq((c.call("config", "get", "tls-port")[1], c.call("ping")), (b"0", "PONG"))
        eq(c.call("config", "set", "tls-cert-file", at("server.crt"), "tls-key-file", at("server.key"), "tls-auth-clients", "no", "tls-port", p), "OK")
        assert speaks(p, True) and speaks(s.port, False)


@both
def test_no_half_changes():
    certificate("one", serial=11); certificate("two", serial=12)
    with Server(cert="one") as s, socket.create_server(("127.0.0.1", 0)) as other:
        c, number = s.client(), lambda: int(s.secure().s.getpeercert()["serialNumber"], 16)
        new = ["tls-cert-file", at("two.crt"), "tls-key-file", at("two.key")]
        e = c.call("config", "set", *new, "tls-port", other.getsockname()[1])
        fails(e, "ERR CONFIG SET failed (possibly related to argument 'tls-port') - Unable to listen on this port")
        eq((number(), c.call("config", "get", "tls-cert-file")[1]), (11, at("one.crt").encode()))
        fails(c.call("config", "set", *new[:2], "port", free_port()), "ERR CONFIG SET failed"); assert speaks(s.port, False); eq(number(), 11)
        eq(c.call("config", "set", *new, "port", 0), "OK"); eq(number(), 12)


if __name__ == "__main__":
    main(globals())
