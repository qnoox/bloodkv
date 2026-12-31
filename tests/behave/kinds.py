#!/usr/bin/env python3
"""The kinds of keys: from the names alone, with SQL, and as the page shows them of a copy. Needs node, and Playwright for the page; says so and passes when they are missing."""
import json, os, re, shutil, signal, subprocess, tempfile, threading, time

from rig import BIN, Conn, Server, free_port, main

HERE = os.path.dirname(os.path.abspath(__file__))


def node(*args, limit=110):
    r = subprocess.run(["node", *args], capture_output=True, text=True, timeout=limit)
    assert r.returncode == 0, r.stderr[-3000:] or r.stdout[-3000:]
    print("     " + r.stdout.strip().split("\n")[-1])


def test_names():
    if not shutil.which("node"): return print("left out: no node")
    with Server() as s: node(os.path.join(HERE, "kinds.js"), str(s.port))


REAL = shutil.which("redis-server") or shutil.which("valkey-server")


class Copy:
    """A Redis with something in it, and `bloodkv open` with a copy of it."""

    def __enter__(self):
        self.d, self.port, self.running = tempfile.mkdtemp(prefix="bloodkv-kinds-", dir=os.environ.get("TMPDIR")), free_port(), []
        self.start(REAL, "--port", str(self.port), "--save", "", "--repl-diskless-sync-delay", "0")
        for _ in range(100):
            try: c = Conn(self.port); break
            except OSError: time.sleep(0.05)
        for i in range(1, 301):
            c.call("HSET", "user:%d" % i, "name", "n%d" % i, "plan", "team" if i % 3 else "free", "age", 20 + i % 50)
            c.call("HSET", "user:%d:settings" % i, "theme", "dark")
        for i in range(200): c.call("SET", "session:%s%030x" % ("ab"[i % 2], (i + 7) * 0x9E3779B97F4A7C15F39CC0605CEDC835 % (1 << 120)), "x", "EX", 9000)
        for i in range(40):
            c.call("SET", "<img src=x onerror=alert(1)>:%d" % i, "x"); c.call("SET", "it's; DROP TABLE keys --:%d" % i, "x")
            c.call("SET", "half:%d" % i, "x", *(["EX", 9000] if i % 2 else []))
        for i in range(20): c.call("SET", "big:%d" % i, "x" * 20000)
        c.call("RPUSH", "queue", "a", "b", "c")
        # As it is meant to be called. A build that cannot do that yet has a replica in its place, and the page is told what of.
        self.fields = None
        link = self.open("redis://127.0.0.1:%d" % self.port)
        if not link:
            link = self.open("--replicaof", "127.0.0.1 %d" % self.port, "--appendonly", "yes")
            assert link, "bloodkv open says nothing about where the page is"
            time.sleep(2)
            self.fields = json.dumps({"copy_of": "redis://127.0.0.1:%d" % self.port, "copy_since": str(int(time.time() * 1000))})
        self.link = link
        return self

    def start(self, *args, **more):
        p = subprocess.Popen(args, cwd=self.d, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **more)
        self.running.append(p)
        return p

    def open(self, *args):
        p = self.start(BIN, "open", "--no-browser", *args)
        late = threading.Timer(30, p.kill); late.start()
        try:
            for line in p.stdout:
                if m := re.search(r"http://\S+", line):
                    threading.Thread(target=p.stdout.read, daemon=True).start()
                    return m[0]
        finally: late.cancel()

    def __exit__(self, *_):
        for p in self.running:
            if p.poll() is None: p.send_signal(signal.SIGINT)
        for p in self.running:
            try: p.wait(10)
            except subprocess.TimeoutExpired: p.kill()
        shutil.rmtree(self.d, ignore_errors=True)


def with_browser():
    if shutil.which("node") and not subprocess.run(["node", "-e", "require('playwright')"], cwd=HERE, capture_output=True).returncode: return True
    print("left out: no node with Playwright")


def test_first_look():
    if not REAL: return print("left out: neither redis-server nor valkey-server found")
    if not with_browser(): return
    with Copy() as c: node(os.path.join(HERE, "first_look.js"), c.link, str(c.port), *([c.fields] if c.fields else []))


if __name__ == "__main__":
    main(globals())
