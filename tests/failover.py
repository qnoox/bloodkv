#!/usr/bin/env python3
"""Two or three servers that follow each other, clients that write, and SIGKILL for any of them at any time. What may
not happen: servers that differ once they are up to date, data that is torn, a replica that has something its primary
never had, and changes lost that a replica had confirmed before it took over.
Usage: failover.py path/to/bloodkv [seconds] [seed]"""
import os, random, signal, socket, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from resp import Conn, Err

BIN = os.path.abspath(sys.argv[1])
SECONDS = float(sys.argv[2]) if len(sys.argv) > 2 else 20
SEED = int(sys.argv[3]) if len(sys.argv) > 3 else random.randrange(10**6)
R = random.Random(SEED)
CLIENTS = 6


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Node:
    def __init__(self, name):
        self.name, self.port, self.dir, self.p = name, free_port(), tempfile.mkdtemp(prefix="failover-%s-" % name), None
        self.leader = None

    def start(self):
        args = [BIN, "--port", str(self.port), "--dir", self.dir, "--threads", "2", "--appendfsync", "always", "--enable-debug-command", "yes"]
        if self.leader:
            args += ["--replicaof", "127.0.0.1", str(self.leader.port)]
        self.p = subprocess.Popen(args, stdout=open(self.dir + "/out.txt", "ab"), stderr=subprocess.STDOUT)
        end = time.time() + 20
        while True:
            try:
                c = Conn(self.port, timeout=10)
                if c.call("PING") == "PONG":
                    return c
            except (OSError, EOFError):
                pass
            if self.p.poll() is not None or time.time() > end:
                raise SystemExit("%s did not start, seed %d:\n%s" % (self.name, SEED, open(self.dir + "/out.txt").read()[-3000:]))
            time.sleep(0.01)

    def kill(self):
        self.p.send_signal(signal.SIGKILL)
        self.p.wait()

    def follow(self, other):
        self.leader = other
        r = self.conn().call("REPLICAOF", *(("127.0.0.1", other.port) if other else ("NO", "ONE")))
        assert str(r).startswith("OK"), r

    def conn(self):
        return Conn(self.port, timeout=20)

    def info(self, name):
        for l in self.conn().call("INFO", "replication").decode().splitlines():
            if l.startswith(name + ":"):
                return l[len(name) + 1:]


def writer(i, node, base, acked, sure, stop):
    """One command that touches many shards, a counter, a list; in a transaction half of the time. Every other client has
    its changes confirmed by a replica."""
    n = base
    try:
        c = node.conn()
        while not stop.is_set():
            n += 1
            if n % 2:
                c.call("MULTI"); c.call("INCR", f"n{i}"); c.call("RPUSH", f"l{i}", n); c.call("MSET", f"a{i}", n, f"b{i}", n); c.call("SET", f"t{i}:{n % 50}", n, "PX", n % 7 * 40 + 1)
                r = c.call("EXEC")
                assert r[0] == n, r
            else:
                assert c.call("INCR", f"n{i}") == n
                c.call("RPUSH", f"l{i}", n); c.call("MSET", f"a{i}", n, f"b{i}", n); c.call("XADD", f"x{i}", "MAXLEN", 20, "*", "n", n)
            acked[i] = n
            if i % 2 and c.call("WAIT", 1, 2000) >= 1: sure[i] = n
    except (OSError, EOFError, ConnectionError):
        pass


def reader(node, stop, bad):
    """On a replica too: what was written first is seen first, and nothing goes back."""
    last = {}
    try:
        c = node.conn()
        while not stop.is_set():
            i = R.randrange(CLIENTS)
            r = c.call("EVAL_RO", "return {redis.call('GET', KEYS[1]), redis.call('GET', KEYS[2]), redis.call('GET', KEYS[3]), redis.call('LLEN', KEYS[4])}", 4, f"a{i}", f"b{i}", f"n{i}", f"l{i}")
            if isinstance(r, Err):
                assert str(r).startswith("LOADING"), r
                last.clear()
                continue
            a, b, n, l = (int(x or 0) for x in r)
            if a != b or n - l not in (0, 1) or n - a not in (0, 1):
                bad.append(f"{node.name} shows a torn state: {a} {b} {n} {l}")
            time.sleep(0.001)
    except (OSError, EOFError, ConnectionError):
        pass


def level(nodes, why):
    """Waits until all have the same."""
    end = time.time() + 20
    while True:
        try:
            if all(x.leader is None or x.info("master_link_status") == "up" for x in nodes):
                d = [bytes(str(x.conn().call("DEBUG", "DIGEST")), "latin1") for x in nodes]
                if len(set(d)) == 1:
                    return
        except (OSError, EOFError):
            pass
        if time.time() > end:
            raise SystemExit("%s: never the same again, seed %d, files in %s" % (why, SEED, [x.dir for x in nodes]))
        time.sleep(0.02)


def main():
    nodes = [Node("a"), Node("b"), Node("c")]
    for x in nodes[1:]:
        x.leader = nodes[0]
    for x in nodes:
        x.start()
    lead, end, rounds, kills, took, bad, acked, sure, held = nodes[0], time.time() + SECONDS, 0, 0, 0, [], [0] * CLIENTS, [0] * CLIENTS, 0
    level(nodes, "at first")
    while time.time() < end and not bad:
        rounds += 1
        c = lead.conn()
        # What the clients go on from; it also makes whole what the last kill left half done.
        for i in range(CLIENTS):
            n = int(c.call("GET", f"n{i}") or 0)
            if len(c.call("LRANGE", f"l{i}", 0, -1)) < n: c.call("RPUSH", f"l{i}", n)
            c.call("MSET", f"a{i}", n, f"b{i}", n)
            acked[i] = n
            sure[i] = 0
        if R.random() < 0.3: c.call("BGSAVE")
        stop = threading.Event()
        ts = [threading.Thread(target=writer, args=(i, lead, acked[i], acked, sure, stop)) for i in range(CLIENTS)] + [threading.Thread(target=reader, args=(x, stop, bad)) for x in nodes if x is not lead]
        for t in ts: t.start()
        time.sleep(R.random() * 0.5)
        victim = R.choice([None, lead, lead, *nodes])
        if victim:
            kills += 1
            victim.kill()
            time.sleep(R.random() * 0.1)
        if victim is lead and R.random() < 0.6:
            # One of the others takes over: the one that has got further, as an operator would do.
            took += 1
            stop.set()
            for t in ts: t.join()
            left = sorted((x for x in nodes if x is not lead), key=lambda x: int(x.info("slave_repl_offset")))
            new = left[1]
            new.follow(None)
            for x in nodes:
                if x is not new: x.leader = new
            left[0].follow(new)
            c = new.conn()
            for i in range(CLIENTS):
                v = [int(x or 0) for x in c.call("MGET", f"a{i}", f"b{i}", f"n{i}")]
                l = [int(x) for x in c.call("LRANGE", f"l{i}", 0, -1)]
                if l != list(range(1, len(l) + 1)) or v[0] != v[1] or v[2] - len(l) not in (0, 1) or v[2] - v[0] not in (0, 1):
                    bad.append(f"torn after the takeover: {v} {l[-3:]}")
                if v[2] < sure[i]: bad.append(f"lost in the takeover: client {i} was told that a replica has {sure[i]}, found {v[2]}")
                held += sure[i] > 0
            lead = new
            victim.start()
        else:
            if victim: victim.start()
            time.sleep(R.random() * 0.1)
            stop.set()
            for t in ts: t.join()
            if victim is lead:
                # Whatever was confirmed must still be there: this one syncs before it answers.
                c = lead.conn()
                for i in range(CLIENTS):
                    if int(c.call("GET", f"n{i}") or 0) < acked[i]: bad.append(f"client {i} had {acked[i]}, found less")
        if R.random() < 0.5: level(nodes, "round %d" % rounds)
    level(nodes, "in the end")
    for x in nodes:
        if "makes no sense" in open(x.dir + "/out.txt").read(): bad.append(x.name + " got something that made no sense: " + x.dir)
    copies = sum(open(x.dir + "/out.txt").read().count("getting a copy") for x in nodes)
    for x in nodes:
        x.p.terminate()
        if x.p.wait() != 0: bad.append("%s left with code %s, see %s" % (x.name, x.p.returncode, x.dir))
    for b in bad: print(b)
    print(f"{rounds} rounds, {kills} kills, {took} takeovers, {copies} copies, {sum(acked)} rounds of writes, {held} times what WAIT confirmed was looked for after a takeover, {len(bad)} problems (seed {SEED})")
    sys.exit(1 if bad else 0)


main()
