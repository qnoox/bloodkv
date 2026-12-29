#!/usr/bin/env python3
"""Three servers that follow each other, clients that write, and SIGKILL for any of them at any time, also while two of
them swap roles with FAILOVER. What may not happen: servers that differ once they are up to date, data that is torn, a
replica that has something its primary never had, changes lost that a replica had confirmed before it took over, and any
change at all lost when the roles were swapped on purpose.
Usage: failover.py path/to/bloodkv [seconds] [seed]
MORE has more arguments for the servers, MORE_b those for server b; with BLOODKV_ENCRYPTION_KEY their files are encrypted."""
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
        args += os.environ.get("MORE_" + self.name, os.environ.get("MORE", "")).split()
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
                if isinstance(r, Err) and ("READONLY" in r or "previous errors" in r): return
                assert r[0] == n, r
            else:
                r = c.call("INCR", f"n{i}")
                if isinstance(r, Err) and "READONLY" in r: return
                assert r == n, r
                c.call("RPUSH", f"l{i}", n); c.call("MSET", f"a{i}", n, f"b{i}", n); c.call("XADD", f"x{i}", "MAXLEN", 20, "*", "n", n)
            acked[i] = n
            if i % 2:
                r = c.call("WAIT", 1, 2000)
                if isinstance(r, Err): return  # a replica by now
                if r >= 1: sure[i] = n
    except (OSError, EOFError, ConnectionError):
        pass


def rows(c):
    """How many rows the table has, the largest of them, and how many of them were changed once more."""
    r = c.call("SQL", "SELECT count(*), max(n), sum(v) FROM rows")
    return r if isinstance(r, Err) else [int(x or 0) for x in r[5][0]]


def clerk(node, stop, bad):
    """Adds to a table, one row or many, and changes what is in it."""
    try:
        c = node.conn()
        r = c.call("SQL", "CREATE TABLE IF NOT EXISTS rows (n INT, v INT)")
        if isinstance(r, Err): return
        n, m = rows(c)[1], 0
        while not stop.is_set():
            # The first time, it only ends what the last one was killed in the middle of.
            for q in ([f"INSERT INTO rows SELECT {n} + i, 0 FROM range(1, {m + 1}) t(i)"] if m else []) + ["UPDATE rows SET v = 1 WHERE v = 0 AND n % 10 = 0"]:
                r = c.call("SQL", q)
                if isinstance(r, Err):
                    if not any(x in r for x in ("READONLY", "read-only", "LOADING")): bad.append(f"{q}: {r}")
                    return
            n += m
            m = R.choice((1, 1, 1, 100))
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


def swap(lead, new, rest, bad, tally):
    """Swaps roles on purpose, while clients write, and maybe one of the two dies in the middle. Answers who leads then,
    and whether that one must have everything."""
    c = lead.conn()
    r = c.call("FAILOVER", "TO", "127.0.0.1", new.port, "TIMEOUT", 10000)
    if r != "OK":
        # It is still being copied.
        assert str(r).startswith("ERR FAILOVER"), r
        return lead, True
    victim = R.choice([None, None, lead, new])
    if victim:
        time.sleep(R.random() * R.choice([0.002, 0.02]))
        victim.kill()
        tally["killed"] += 1
    now = lead
    if victim is lead:
        if new.info("role") == "master": now = new
        else:
            new.follow(None)
            tally["cut short"] += 1
            for x in (lead, rest): x.leader = new
            rest.follow(new)
            lead.start()
            return new, False
    else:
        end = time.time() + (0.3 if victim else 15)
        while lead.info("master_failover_state") != "no-failover" and time.time() < end: time.sleep(0.002)
        if lead.info("master_failover_state") != "no-failover":
            if not victim: bad.append("the roles are not swapped after 15 seconds")
            r = c.call("FAILOVER", "ABORT")
            if r != "OK": bad.append("cannot be aborted: %s" % r)
            tally["aborted"] += 1
        if lead.info("role") == "slave": now = new
        elif not victim: bad.append("the roles were not swapped")
    if now is new: tally["swapped"] += 1
    new.leader = lead.leader = rest.leader = now
    now.leader = None
    if victim: victim.start()
    if now is new: rest.follow(new)
    if now.conn().call("ROLE")[0] != b"master": bad.append("nobody leads")
    return now, True


def main():
    nodes = [Node("a"), Node("b"), Node("c")]
    for x in nodes[1:]:
        x.leader = nodes[0]
    for x in nodes:
        x.start()
    lead, end, rounds, kills, took, bad, acked, sure, held = nodes[0], time.time() + SECONDS, 0, 0, 0, [], [0] * CLIENTS, [0] * CLIENTS, 0
    tally = {"swapped": 0, "killed": 0, "aborted": 0, "cut short": 0}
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
        t = rows(c)
        if not isinstance(t, Err) and (t[0] != t[1] or t[2] not in [(t[1] - m) // 10 for m in (0, 1, 100)]): bad.append(f"torn table: {t}")
        if R.random() < 0.3: c.call("BGSAVE")
        stop = threading.Event()
        ts = [threading.Thread(target=writer, args=(i, lead, acked[i], acked, sure, stop)) for i in range(CLIENTS)] + [threading.Thread(target=reader, args=(x, stop, bad)) for x in nodes if x is not lead] + [threading.Thread(target=clerk, args=(lead, stop, bad))]
        for t in ts: t.start()
        time.sleep(R.random() * 0.5)
        if R.random() < 0.4:
            others = [x for x in nodes if x is not lead]
            R.shuffle(others)
            lead, whole = swap(lead, *others, bad, tally)
            stop.set()
            for t in ts: t.join()
            c = lead.conn()
            for i in range(CLIENTS if whole else 0):
                n = int(c.call("GET", f"n{i}") or 0)
                if n < acked[i]: bad.append(f"lost although the roles were swapped on purpose: client {i} had {acked[i]}, found {n}")
            level(nodes, "round %d, after a swap" % rounds)
            continue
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
    held_rows = {str(rows(x.conn())) for x in nodes}
    if len(held_rows) != 1: bad.append(f"the tables differ: {held_rows}")
    for x in nodes:
        if "makes no sense" in open(x.dir + "/out.txt").read(): bad.append(x.name + " got something that made no sense: " + x.dir)
    copies = sum(open(x.dir + "/out.txt").read().count("getting a copy") for x in nodes)
    for x in nodes:
        x.p.terminate()
        if x.p.wait() != 0: bad.append("%s left with code %s, see %s" % (x.name, x.p.returncode, x.dir))
    for b in bad: print(b)
    print(f"{rounds} rounds, {kills} kills, {took} takeovers, {copies} copies, {sum(acked)} rounds of writes, a table of {held_rows.pop().split(',')[0][1:]} rows, {held} times what WAIT confirmed was looked for after a takeover, {', '.join(f'{v} {k}' for k, v in tally.items())} of the swaps on purpose, {len(bad)} problems (seed {SEED})")
    sys.exit(1 if bad else 0)


main()
