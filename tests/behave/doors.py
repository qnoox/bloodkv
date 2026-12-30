#!/usr/bin/env python3
"""Where the server listens, and how that changes while it runs."""
import http.client, json, os, random, socket, subprocess, sys, threading, time
import rig
from rig import Conn, Err, eq, fails, free_port, main, until
from living import outside_address

DRIVER = ["--io-uring", "yes"]


def both(f):
    """The same test with both ways to wait for the network."""
    def ring(): DRIVER[1] = "yes"; f()
    def poll(): DRIVER[1] = "no"; f()
    globals()[f.__name__ + "_ring"], globals()[f.__name__ + "_poll"] = ring, poll


def Server(*args, **kw):
    return rig.Server(*DRIVER, *args, **kw)


def ping(port, host="127.0.0.1", password=None):
    """Whether somebody answers there."""
    try:
        c = Conn(port, host=host, timeout=3)
        if password: eq(c.call("auth", password), "OK")
        return c.call("ping") == "PONG"
    except (ConnectionRefusedError, ConnectionResetError, BrokenPipeError): return False


def gone(port, **kw): until(lambda: not ping(port, **kw))
def setting(c, name): return c.call("config", "get", name)[1]
def files(s): return len(os.listdir("/proc/%d/fd" % s.p.pid)) if os.path.exists("/proc/self/fd") else 0


# A second address of this machine. All of 127.* belongs to it, except on macOS, where only the first one does.
OTHER = "127.0.0.2"
try: socket.create_server((OTHER, 0)).close()
except OSError: OTHER = outside_address()


SIX = True
try: socket.create_server(("::1", 0), family=socket.AF_INET6).close()
except OSError: SIX = False


@both
def test_another_port():
    with Server() as s:
        c, a, b = s.client(), s.port, free_port()
        eq(c.call("config", "set", "port", b), "OK")
        assert ping(b); gone(a)
        eq((setting(c, "port"), b"tcp_port:%d\r\n" % b in c.call("info", "server")), (b"%d" % b, True))
        eq(c.call("set", "k", 1), "OK")  # who was there is still there
        eq(c.call("config", "set", "port", b), "OK"); assert ping(b)  # no change at all
        # Again and again: no socket stays behind, and a port is free for others at once.
        n = files(s)
        for i in range(60):
            eq(c.call("config", "set", "port", (a, b)[i % 2]), "OK")
            assert ping((a, b)[i % 2]), i
        until(lambda: files(s) <= n + 5)  # a thread that came late may have opened something of its own
        gone(a); socket.create_server(("127.0.0.1", a)).close()
        eq(Conn(b).call("get", "k"), b"1")


@both
def test_a_port_that_is_taken():
    with Server() as s, socket.create_server(("127.0.0.1", 0)) as other:
        c, taken = s.client(), other.getsockname()[1]
        for more in ([], ["maxmemory", "123456789"]):
            e = c.call("config", "set", *more, "port", taken)
            fails(e, "ERR CONFIG SET failed (possibly related to argument 'port') - Unable to listen on this port"); assert "in use" in e, e
            eq((setting(c, "port"), setting(c, "maxmemory"), ping(s.port)), (b"%d" % s.port, b"0", True))
        for bad in ("70000", "-1", "x"): fails(c.call("config", "set", "port", bad), "ERR CONFIG SET failed (possibly related to argument 'port')")
        fails(c.call("config", "set", "port", s.port, "tls-port", s.port), "ERR CONFIG SET failed")
        assert ping(s.port)


@both
def test_other_addresses():
    with Server("--protected-mode", "no") as s:
        c, p = s.client(), s.port
        for bad, say in (("999.999.999.999", "cannot understand"), ("nowhere", "cannot understand"), ("192.0.2.1", "no such address"), ("127.0.0.1 192.0.2.1", "no such address")):
            waiting = [socket.create_connection(("127.0.0.1", p)) for _ in range(5)]
            e = c.call("config", "set", "bind", bad)
            fails(e, "ERR CONFIG SET failed (possibly related to argument 'bind') - Failed to bind to specified addresses"); assert say in e, e
            for w in waiting: w.sendall(b"PING\r\n"); eq(w.recv(100), b"+PONG\r\n"); w.close()
            eq((setting(c, "bind"), ping(p)), (b"127.0.0.1", True))
        if not OTHER: return print("left out: only one address here")
        eq(c.call("config", "set", "bind", OTHER + " -192.0.2.1"), "OK")  # the second one may be missing
        assert ping(p, OTHER); gone(p)
        eq(c.call("config", "set", "bind", f"127.0.0.1 {OTHER} localhost"), "OK")
        assert ping(p) and ping(p, OTHER)
        eq(c.call("config", "set", "bind", ""), "OK")  # nobody else comes in
        gone(p); gone(p, host=OTHER); eq((c.call("ping"), setting(c, "bind")), ("PONG", b""))
        eq(c.call("config", "set", "bind", "127.0.0.1"), "OK"); assert ping(p)
        eq(c.call("config", "set", "port", 0), "OK"); gone(p)
        eq(c.call("config", "set", "port", p), "OK"); assert ping(p)


@both
def test_from_one_address_to_all():
    me = outside_address()
    if not me or me.startswith("127."): return
    with Server() as s:
        c, p = s.client(), s.port
        if rig.WINDOWS:  # The port has to change with it.
            e = c.call("config", "set", "requirepass", "pw", "bind", "*"); fails(e, "ERR CONFIG SET failed (possibly related to argument 'bind')"); assert "change the port, too" in e and ping(p), e
            q = free_port(); eq(c.call("config", "set", "requirepass", "pw", "bind", "*", "port", q), "OK")
            assert ping(q, password="pw") and ping(q, me, "pw"); gone(p); s.port = q
            return
        # Not without a password.
        e = c.call("config", "set", "bind", "*")
        fails(e, "ERR CONFIG SET failed (possibly related to argument 'bind')"); assert "without a password" in e, e
        assert ping(p) and not ping(p, me)
        eq(c.call("config", "set", "requirepass", "pw", "bind", "*"), "OK")
        assert ping(p, password="pw") and ping(p, me, "pw")
        for x in (("requirepass", ""), ("requirepass", "", "port", free_port())):
            e = c.call("config", "set", *x); fails(e, "ERR CONFIG SET failed"); assert "without a password" in e, e
        assert ping(p, me, "pw")
        eq(c.call("config", "set", "protected-mode", "no"), "OK"); eq(c.call("config", "set", "requirepass", ""), "OK")
        assert ping(p, me)
        fails(c.call("config", "set", "protected-mode", "yes"), "ERR CONFIG SET failed (possibly related to argument 'protected-mode')")
        eq(c.call("config", "set", "bind", "127.0.0.1", "protected-mode", "yes"), "OK")
        gone(p, host=me); assert ping(p)
        # All addresses are not to be had while somebody has one of them. Then the old one has to come back.
        # On macOS nobody minds that, but does if somebody has all of them already.
        with socket.create_server(("" if sys.platform == "darwin" else me, p)):
            for _ in range(5):
                e = c.call("config", "set", "bind", "*", "requirepass", "pw"); fails(e, "ERR CONFIG SET failed (possibly related to argument 'bind')"); assert "in use" in e, e
                assert ping(p)
        eq(c.call("config", "set", "bind", "*", "requirepass", "pw"), "OK"); assert ping(p, me, "pw")


@both
def test_as_in_the_config_file_of_redis():
    with Server("--bind", "* -::*", "--requirepass", "pw") as s:  # with or without IPv6
        c = s.client("pw"); assert ping(s.port, password="pw"); eq(setting(c, "bind"), b"* -::*")
        if rig.WINDOWS: return
        eq(c.call("config", "set", "bind", "127.0.0.1 -::1"), "OK"); assert ping(s.port, password="pw")
        eq(c.call("config", "set", "bind", "* -::*"), "OK"); assert ping(s.port, password="pw")
        if not SIX: e = c.call("config", "set", "bind", "::"); fails(e, "ERR CONFIG SET failed"); assert "no IPv6" in e and ping(s.port, password="pw"), e


@both
def test_both_protocols():
    if not SIX: return
    with Server("--bind", "* -::*", "--requirepass", "pw") as s:
        c, p = s.client("pw"), s.port
        assert ping(p, password="pw") and ping(p, "::1", "pw")
        if rig.WINDOWS: return
        eq(c.call("config", "set", "bind", "::"), "OK"); assert ping(p, "::1", "pw")
        for to in ("* ::*", "127.0.0.1 ::", "::1 127.0.0.1"):
            eq((to, c.call("config", "set", "bind", to)), (to, "OK"))
            assert ping(p, password="pw") and ping(p, "::1", "pw"), to
        eq(c.call("config", "set", "bind", "::1"), "OK"); gone(p); assert ping(p, "::1", "pw")


@both
def test_the_socket_file_stays():
    if rig.WINDOWS: return
    at = os.path.join(rig.tempfile.mkdtemp(prefix="bloodkv-test-"), "kv.sock")
    with Server("--unixsocket", at) as s:
        eq(s.client().call("config", "set", "port", 0), "OK"); gone(s.port)
        c = Conn(at); eq(c.call("ping"), "PONG")
        eq(c.call("config", "set", "port", s.port), "OK"); assert ping(s.port); eq(Conn(at).call("ping"), "PONG")


@both
def test_it_is_written_down():
    path = os.path.join(rig.tempfile.mkdtemp(prefix="bloodkv-test-"), "kv.conf")
    a, b = free_port(), free_port()
    if not OTHER: return print("left out: only one address here")
    both = "127.0.0.1 " + OTHER
    open(path, "w").write("port %d\nbind 127.0.0.1\nprotected-mode no\n" % a)
    def start():
        p = subprocess.Popen([rig.BIN, path, *DRIVER, "--dir", os.path.dirname(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        return p
    p = start()
    try:
        until(lambda: ping(a)); c = Conn(a)
        eq([c.call("config", "set", "port", b, "bind", both), c.call("config", "rewrite")], ["OK", "OK"])
        eq(open(path).read().split("\n")[:2], ["port %d" % b, "bind " + both])
        rig.ask_to_stop(p); eq(p.wait(10), 0)
        p = start(); until(lambda: ping(b)); assert ping(b, OTHER) and not ping(a)
    finally: p.terminate(); p.wait(10)


@both
def test_from_a_transaction_and_a_script():
    with Server() as s:
        c, b, d = s.client(), free_port(), free_port()
        eq(c.many([("multi",), ("config", "set", "port", b), ("set", "k", 1), ("exec",)])[-1], ["OK", "OK"]); assert ping(b)
        r = c.call("eval", "return redis.call('config', 'set', 'port', ARGV[1])", 0, d)
        eq(ping(d), not isinstance(r, Err)); eq(ping(b), isinstance(r, Err))


@both
def test_over_http():
    with Server() as s:
        b = free_port(); h = http.client.HTTPConnection("127.0.0.1", s.port, timeout=5)
        for port, want in ((b, True), (s.port, False)):  # the same connection both times
            h.request("POST", "/", json.dumps(["CONFIG", "SET", "port", str(port)])); r = h.getresponse(); r.read(); eq(r.status, 200)
            eq((ping(b), ping(s.port)), (want, not want))


@both
def test_with_a_crowd():
    """Moves back and forth while others come, work and go."""
    with Server("--threads", "4") as s:
        c, ports, stop, bad, met = s.client(), [s.port, free_port(), free_port()], threading.Event(), [], [0, 0]
        def visit():
            while not stop.is_set():
                try: v = Conn(random.choice(ports), timeout=5)
                except (ConnectionRefusedError, ConnectionResetError): met[1] += 1; continue
                try:
                    for _ in range(3): v.call("incr", "n")
                    met[0] += 1
                except (ConnectionResetError, BrokenPipeError): met[1] += 1  # came just when the port closed
                except Exception as e: bad.append(repr(e))
                finally: v.s.close()
        def stay():
            v, n = Conn(s.port), 0
            try:
                while not stop.is_set(): n += 1; eq(v.call("incr", "own"), n)
            except Exception as e: bad.append("stayed: " + repr(e))
        ts = [threading.Thread(target=f) for f in (stay, visit, visit, visit)]
        for t in ts: t.start()
        time.sleep(0.1); end = time.time() + 3; moves = 0
        # Windows tries for two seconds before it says that nobody listens: there, meeting them takes longer.
        while time.time() < end or (met[0] <= 50 and time.time() < end + 90):
            moves += 1
            eq(c.call("config", "set", "port", ports[moves % 3]), "OK")
            time.sleep(random.random() * 0.01)
        stop.set()
        for t in ts: t.join()
        eq(bad, []); assert met[0] > 50 and moves > 50, (met, moves)
        until(lambda: c.call("info", "clients").split(b"connected_clients:")[1].split(b"\r")[0] == b"1")


if __name__ == "__main__": main(globals())
