"""Servers that form a cluster, for tests: ours, and real ones among them."""
import os, random, shutil, signal, socket, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from resp import Conn, Err

SLOTS = 16384
TABLE = []
for i in range(256):
    c = i << 8
    for _ in range(8): c = ((c << 1) ^ 0x1021 if c & 0x8000 else c << 1) & 0xffff
    TABLE.append(c)


def slot(key):
    """The slot of a key, by the rules of Redis Cluster."""
    if isinstance(key, str): key = key.encode()
    a = key.find(b"{")
    if a >= 0:
        b = key.find(b"}", a + 1)
        if b > a + 1: key = key[a + 1:b]
    c = 0
    for x in key: c = ((c << 8) ^ TABLE[(c >> 8) ^ x]) & 0xffff
    return c % SLOTS


TAKEN = set()


def free_port():
    """One where the port for the other members, 10000 above, is free as well. Whatever the seed is: two runs side by side
    must not take the same ones. And both are below 32768: from there on, any connection that somebody makes may get them."""
    while True:
        p = random.SystemRandom().randrange(10300, 20200)
        if p in TAKEN: continue
        try:
            for x in (p, p + 10000):
                with socket.socket() as s: s.bind(("127.0.0.1", x))
        except OSError: continue
        TAKEN.add(p)
        return p


class Member:
    """One server. `real` when it is not ours."""
    def __init__(self, binary, *args, timeout=2000, real=False):
        self.bin, self.args, self.timeout, self.real = os.path.abspath(binary), [str(x) for x in args], timeout, real
        self.port, self.dir, self.p, self.c = free_port(), tempfile.mkdtemp(prefix="cluster-"), None, {}

    def start(self):
        a = [self.bin, "--port", str(self.port), "--dir", self.dir, "--cluster-enabled", "yes", "--cluster-node-timeout", str(self.timeout), "--enable-debug-command", "yes", "--appendonly", "yes"]
        a += [] if self.real else ["--threads", "2"]
        with open(self.dir + "/out.txt", "ab") as out: self.p = subprocess.Popen(a + self.args, stdout=out, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        end = time.time() + 20
        while True:
            try:
                if Conn(self.port, timeout=10).call("PING") == "PONG": break
            except (OSError, EOFError): pass
            if self.p.poll() is not None or time.time() > end: raise SystemExit("a server did not start:\n" + self.log()[-3000:])
            time.sleep(0.01)
        self.c = {}
        return self

    def log(self): return open(self.dir + "/out.txt", errors="replace").read()

    def kill(self, sig=None):
        if self.p and self.p.poll() is None:
            if os.name == "nt": self.p.kill(); self.p.wait(); return
            sig = sig or signal.SIGKILL
            self.p.send_signal(signal.SIGCONT)
            self.p.send_signal(sig)
            self.p.wait()

    def freeze(self): self.p.send_signal(signal.SIGSTOP)
    def thaw(self): self.p.send_signal(signal.SIGCONT)
    def alive(self): return self.p is not None and self.p.poll() is None

    def conn(self, timeout=20, **more): return Conn(self.port, timeout=timeout, **more)

    def call(self, *a):
        """On a connection kept for this, one for each thread."""
        me = threading.get_ident()
        for again in (True, False):
            try:
                if me not in self.c: self.c[me] = self.conn()
                return self.c[me].call(*a)
            except (OSError, EOFError):
                self.c.pop(me, None)
                if not again: raise

    def text(self, *a):
        r = self.call(*a)
        return r.decode() if isinstance(r, bytes) else str(r)

    def id(self): return self.text("CLUSTER", "MYID")

    def info(self, name, *section):
        t = self.text("CLUSTER", "INFO") if name.startswith("cluster_") and name != "cluster_enabled" else self.text("INFO", *section)
        for l in t.splitlines():
            if l.startswith(name + ":"): return l[len(name) + 1:]

    def nodes(self):
        """What it knows of the cluster: name to a line's parts."""
        d = {}
        for l in self.text("CLUSTER", "NODES").splitlines():
            w = l.split()
            d[w[0]] = {"at": w[1], "port": int(w[1].split("@")[0].rsplit(":", 1)[1]), "flags": w[2].split(","), "boss": w[3], "epoch": int(w[6]), "link": w[7],
                       "slots": [tuple(int(y) for y in (x.split("-") * 2)[:2]) for x in w[8:] if not x.startswith("[")], "open": [x for x in w[8:] if x.startswith("[")]}
        return d

    def close(self, keep=False):
        self.kill()
        if not keep: shutil.rmtree(self.dir, ignore_errors=True)


def until(what, seconds, f, members=()):
    """Waits until `f` is true, and says what it waited for if that takes too long."""
    end = time.time() + seconds
    while True:
        try:
            r = f()
            if r: return r
        except (OSError, EOFError): pass
        if time.time() > end:
            t = "\n".join("--- %d (%s)\n%s\n%s" % (m.port, m.dir, m.text("CLUSTER", "NODES") if m.alive() else "gone", m.log()[-1500:]) for m in members)
            raise AssertionError("this did not happen in %d s: %s\n%s" % (seconds, what, t))
        time.sleep(0.02)


def meet(members):
    for i, m in enumerate(members):
        r = m.call("CLUSTER", "SET-CONFIG-EPOCH", i + 1)
        assert r == "OK", r
    for m in members[1:]: assert m.call("CLUSTER", "MEET", "127.0.0.1", members[0].port) == "OK"
    until("all know each other", 20, lambda: all(len(m.nodes()) == len(members) and not any("handshake" in n["flags"] for n in m.nodes().values()) for m in members), members)


def form(leads, replicas=()):
    """Makes a cluster of these. `replicas[i]` follows `leads[i % len(leads)]`."""
    everybody = list(leads) + list(replicas)
    meet(everybody)
    n = len(leads)
    for i, m in enumerate(leads): assert m.call("CLUSTER", "ADDSLOTSRANGE", SLOTS * i // n, SLOTS * (i + 1) // n - 1) == "OK"
    for i, m in enumerate(replicas):
        r = m.call("CLUSTER", "REPLICATE", leads[i % n].id())
        assert r == "OK", r
    settled(everybody)
    until("the replicas are up to date", 20, lambda: all(m.info("master_link_status", "replication") == "up" for m in replicas), everybody)


def owners(m):
    """Who has each slot, as this member sees it: ports."""
    v = [None] * SLOTS
    for n in m.nodes().values():
        for a, b in n["slots"]:
            for j in range(a, b + 1): v[j] = n["port"]
    return v


def settled(members, seconds=30):
    """Waits until all say that the cluster is fine, and see the same."""
    def same():
        if any(m.info("cluster_state") != "ok" for m in members): return False
        views = [{(k, n["boss"], tuple(n["slots"])) for k, n in m.nodes().items()} for m in members]
        return all(v == views[0] for v in views)
    until("all agree", seconds, same, members)
