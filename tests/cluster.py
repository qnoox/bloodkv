#!/usr/bin/env python3
"""A real cluster, clients that write and read, slots that move all the time, and servers that die.

First nobody dies: then every reply has to be exactly what a single server would say, wherever a key is. Then servers
are killed or stopped for a while, one at a time, in the middle of whatever goes on. What may not happen: changes lost
that a replica had confirmed, half a transaction, a key that is in two places or in the wrong one, a slot that nobody
has. With real servers named, some of the members are those: slots move to and from them, and in the end ours take over
from them, as when somebody moves in node by node.

Usage: cluster.py path/to/bloodkv [seconds] [seed] [path/to/valkey-server ...]"""
import os, random, sys, threading, time, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fleet import *

BIN = sys.argv[1]
SECONDS = float(sys.argv[2]) if len(sys.argv) > 2 else 20
SEED = int(sys.argv[3]) if len(sys.argv) > 3 else random.randrange(10**6)
REAL = sys.argv[4:]
R = random.Random(SEED)
random.seed(SEED)
WRITERS, COUNTERS = 4, 12
STATE = {"members": [], "bad": [], "moved": 0, "kills": 0}


class Lost(Exception):
    """Nobody knows whether it was done."""


class Client:
    """The least that a client of a cluster has to do."""
    def __init__(self, seed):
        self.map, self.conns, self.seed = {}, {}, seed

    def conn(self, port):
        if port not in self.conns: self.conns[port] = Conn(port, timeout=3)
        return self.conns[port]

    def drop(self, port):
        c = self.conns.pop(port, None)
        if c: c.close()

    def somebody(self):
        return self.seed.choice([m.port for m in STATE["members"] if m.alive()])

    def run(self, key, *cmds, wait=0, once=False):
        """Commands for one key, in a transaction when there are several. Answers what they say, and with `wait`
        whether a replica has it."""
        j, end, ask, port = slot(key), time.time() + 40, False, None
        while True:
            if time.time() > end: raise AssertionError("slot %d is not served for 40 s: %s" % (j, port))
            port = port or self.map.get(j) or self.somebody()
            sent = False
            try:
                c = self.conn(port)
                q = [("ASKING",)] if ask else []
                q += [("MULTI",), *cmds, ("EXEC",)] if len(cmds) > 1 else [cmds[0]]
                if wait: q.append(("WAIT", 1, wait))
                sent = True
                c.s.sendall(b"".join(c.pack(x) for x in q))
                v = [c.read() for _ in q]
            except (OSError, EOFError):
                self.drop(port)
                self.map.pop(j, None)
                port, ask = None, False
                if sent and not once: raise Lost()
                time.sleep(0.02)
                continue
            r = v[-2] if wait else v[-1]
            why = next((str(x) for x in v if isinstance(x, Err)), "")
            if not isinstance(r, Err):
                if not ask: self.map[j] = port
                return (r, v[-1] if wait else 0)
            ask = False
            # EXEC says only that something was wrong; what, an earlier one did.
            if why.startswith("MOVED"): port = self.map[j] = int(why.split(":")[-1])
            elif why.startswith("ASK "): port, ask = int(why.split(":")[-1]), True
            elif why.startswith(("TRYAGAIN", "CLUSTERDOWN", "LOADING", "MASTERDOWN", "READONLY")): port = None if why.startswith("READ") else port; self.map.pop(j, None); time.sleep(0.01)
            else: raise AssertionError("%s to %s" % (why, cmds))


def writer(w, stop, calm, acked, sure, tried):
    seed = random.Random(SEED * 100 + w)
    c = Client(seed)
    try:
        while not stop.is_set():
            i = seed.randrange(COUNTERS)
            k = "{w%d:%d}" % (w, i)
            n = acked[k] + 1
            tried[k] = max(tried[k], n)
            confirm = seed.random() < 0.3
            try:
                r, copies = c.run(k, ("INCR", "n" + k), ("RPUSH", "l" + k, n), ("SET", "s" + k, "x" * seed.choice([1, 100, 5000]) + str(n)), wait=300 if confirm else 0)
            except Lost:
                # It may have happened or not. With a server dead, more may be gone, but nothing that was confirmed.
                while True:
                    try: r = int(c.run(k, ("GET", "n" + k), once=True)[0] or 0); break
                    except Lost: pass
                if r < sure[k] or r > tried[k] or (calm.is_set() and r not in (n - 1, n)): STATE["bad"].append("%s is %d, confirmed was %d, acknowledged %d, tried %d" % (k, r, sure[k], n - 1, tried[k]))
                acked[k] = r
                continue
            if r[0] != n or r[1] != n:
                if calm.is_set() or r[0] <= sure[k] or r[0] != r[1]: STATE["bad"].append("%s: %d and %d instead of %d, confirmed was %d" % (k, r[0], r[1], n, sure[k]))
                # Somebody took over who did not have all of it. The list shows what we thought.
                c.run(k, ("LSET", "l" + k, -1, r[0]), once=True)
                n = r[0]
            acked[k] = n
            # One that has just become a replica does not wait for others.
            if confirm and not isinstance(copies, Err) and copies >= 1: sure[k] = n
    except Exception as e:
        STATE["bad"].append("writer %d: %s: %s" % (w, type(e).__name__, traceback.format_exc()[-700:]))


def reader(w, stop, calm, acked):
    """While nobody dies, whoever reads sees everything that was acknowledged before."""
    seed = random.Random(SEED * 100 + 50 + w)
    c = Client(seed)
    try:
        while not stop.is_set():
            k = "{w%d:%d}" % (seed.randrange(WRITERS), seed.randrange(COUNTERS))
            low, quiet = acked[k], calm.is_set()
            try: r = c.run(k, ("GET", "n" + k), ("LLEN", "l" + k), ("LINDEX", "l" + k, -1), once=True)[0]
            except Lost: continue
            a, b, d = (int(x or 0) for x in r)
            if a != b or a != d and quiet: STATE["bad"].append("half a transaction at %s: %s" % (k, r))
            if quiet and calm.is_set() and a < low: STATE["bad"].append("%s went back from %d to %d" % (k, low, a))
    except Exception as e:
        STATE["bad"].append("reader %d: %s: %s" % (w, type(e).__name__, traceback.format_exc()[-700:]))


KINDS = [("SET", "a", "x"), ("SET", "big", "y" * 100_000), ("HSET", "h", "f", 1, "g", 2), ("RPUSH", "q", *range(300)), ("SADD", "s", *"abcdef"), ("ZADD", "z", 1.5, "a", 2, "b"),
         ("XADD", "x", "1-1", "a", "b"), ("XGROUP", "CREATE", "x", "g", 0), ("SET", "t", "later", "EX", 100000), ("PFADD", "p", *"abc")]
OURS = [("HPEXPIREAT", "h", 4102444800000, "FIELDS", 1, "f"), ("JSON.SET", "j", "$", '{"a":[1,2,{"b":null}]}'), ("BF.ADD", "b", "x"), ("CF.ADD", "c", "x"), ("TOPK.RESERVE", "k", 3), ("TOPK.ADD", "k", "a", "b", "a"),
        ("CMS.INITBYDIM", "m", 10, 4), ("CMS.INCRBY", "m", "a", 3), ("TDIGEST.CREATE", "d"), ("TDIGEST.ADD", "d", 1, 2, 3), ("TS.ADD", "e", 1000, 1.5, "LABELS", "a", "b"), ("VADD", "v", "VALUES", 3, 1, 2, 3, "one"),
        ("QPUSH", "w", "job"), ("LOCK", "o", "me", 100000000)]


def fill(n):
    """Keys that nobody changes, of all kinds. Answers how they look."""
    c, all = Client(R), {}
    for i in range(n):
        for x in KINDS + ([] if REAL else OURS):
            p = 2 if x[0] == "XGROUP" else 1
            k = "{%d}%s" % (i, x[p])
            r = c.run(k, x[:p] + (k,) + x[p + 1:])[0]
            assert not isinstance(r, Err), (x, r)
            all[k] = None
    for k in all: all[k] = c.run(k, ("DUMP", k))[0]
    return all


def primaries():
    m = next(x for x in STATE["members"] if x.alive())
    ports = {n["port"]: k for k, n in m.nodes().items() if "master" in n["flags"] and "fail" not in n["flags"]}
    return {x: ports[x.port] for x in STATE["members"] if x.port in ports and x.alive()}


def ok(r, *also):
    if r != "OK" and r not in also: raise RuntimeError(r)


def carry(j, a, b, bid, busy=()):
    """Brings all keys of a slot from one server to another."""
    while True:
        v = a.call("CLUSTER", "GETKEYSINSLOT", j, R.choice([1, 7, 100]))
        if isinstance(v, Err): raise RuntimeError(v)
        if not v: return
        ok(a.call("MIGRATE", "127.0.0.1", b.port, "", 0, 3000, *busy, "KEYS", *v), "NOKEY")


def heard(a, b, ids):
    """One of theirs gives a slot back that it has just got when the old owner says that it has it, in a higher epoch than
    the new one has heard of, before it is told to let go. Then nobody has it. Ours keep it."""
    end = time.time() + 5
    while b.real and b.nodes()[ids[a]]["epoch"] < a.nodes()[ids[a]]["epoch"]:
        if time.time() > end: raise RuntimeError("it hears nothing")
        time.sleep(0.002)


def move(j, a, b):
    ids = primaries()
    ok(b.call("CLUSTER", "SETSLOT", j, "IMPORTING", ids[a]))
    ok(a.call("CLUSTER", "SETSLOT", j, "MIGRATING", ids[b]))
    carry(j, a, b, ids[b], R.choice([(), ("REPLACE",)]))
    heard(a, b, ids)
    ok(b.call("CLUSTER", "SETSLOT", j, "NODE", ids[b]))
    ok(a.call("CLUSTER", "SETSLOT", j, "NODE", ids[b]))
    STATE["moved"] += 1


def mend(j):
    """Ends a move that got stuck, the way `valkey-cli --cluster fix` does: forward, because clients are being sent to
    where the slot goes. As long as the old owner has a key it is the one that counts."""
    ids = primaries()
    # With one missing, nobody can say whether it has some of the keys.
    if len(ids) != STATE["shards"]: raise RuntimeError("%d primaries are there" % len(ids))
    view = {m: m.nodes()[ids[m]] for m in ids}
    mine = [m for m in ids if any(a <= j <= b for a, b in view[m]["slots"])]
    if len(mine) != 1: raise RuntimeError("slot %d belongs to %d servers" % (j, len(mine)))
    a = mine[0]
    has = [b for b in ids if b is not a and (int(b.call("CLUSTER", "COUNTKEYSINSLOT", j)) or any(x.startswith("[%d-<-" % j) for x in view[b]["open"]))]
    if len(has) > 1: raise RuntimeError("%d servers think that they are to get slot %d" % (len(has), j))
    for b in has:
        ok(b.call("CLUSTER", "SETSLOT", j, "IMPORTING", ids[a]))
        ok(a.call("CLUSTER", "SETSLOT", j, "MIGRATING", ids[b]))
        carry(j, a, b, ids[b], ("REPLACE",))
        heard(a, b, ids)
        ok(b.call("CLUSTER", "SETSLOT", j, "NODE", ids[b]))
        ok(a.call("CLUSTER", "SETSLOT", j, "NODE", ids[b]))
        return
    ok(a.call("CLUSTER", "SETSLOT", j, "STABLE"))


def mover(stop, calm, hold):
    """Moves slots that are in use, one after the other."""
    used = sorted({slot("{w%d:%d}" % (w, i)) for w in range(WRITERS) for i in range(COUNTERS)} | {slot("{%d}" % i) for i in range(40)})
    open_, why = set(), ""
    try:
        while not stop.is_set():
            with hold:
                try:
                    for j in list(open_): mend(j); open_.discard(j)
                    j = R.choice(used)
                    ids = primaries()
                    a = next((m for m in ids if any(x <= j <= y for x, y in m.nodes()[ids[m]]["slots"])), None)
                    if a is None or len(ids) < 2: time.sleep(0.05); continue
                    # What a newer one of theirs writes an older one cannot read, so between those nothing moves.
                    b = R.choice([m for m in ids if m is not a and not (a.real and m.real)])
                    open_.add(j)
                    move(j, a, b)
                    open_.discard(j)
                except (RuntimeError, OSError, EOFError, KeyError, StopIteration) as e:
                    if calm.is_set(): STATE["bad"].append("slot %d could not be moved from %s to %s: %s %r" % (j, a.bin, b.bin, type(e).__name__, e)); return
                    why = "%s %r" % (type(e).__name__, e)
                    time.sleep(0.1)
        end = time.time() + 60
        while open_:
            try:
                for j in list(open_): mend(j); open_.discard(j)
            except (RuntimeError, OSError, EOFError, KeyError, StopIteration) as e:
                if time.time() > end: STATE["bad"].append("slots %s cannot be mended: %r, first %s" % (open_, e, why)); return
                time.sleep(0.2)
    except Exception as e:
        STATE["bad"].append("mover: %s" % traceback.format_exc()[-900:])


def sound(members):
    """Everybody is there and up to date."""
    settled(members, 60)
    until("the replicas are up to date", 60, lambda: all("slave" not in m.nodes()[m.id()]["flags"] or m.info("master_link_status", "replication") == "up" for m in members), members)


def trouble(members, end):
    """Kills or stops one server after the other, each time in the middle of something."""
    while time.time() < end:
        m = R.choice(members)
        time.sleep(R.random() * 2)
        STATE["kills"] += 1
        if R.random() < 0.3:
            m.freeze(); time.sleep(R.choice([0.3, 4])); m.thaw()
        else:
            m.kill(); time.sleep(R.choice([0, 0.5, 4])); m.start()
        sound(members)
        time.sleep(2.5)


def check(members, still, acked, sure, tried):
    sound(members)
    ids = primaries()
    where = {}
    for m, name in ids.items():
        own = {j for a, b in m.nodes()[name]["slots"] for j in range(a, b + 1)}
        for k in m.call("KEYS", "*"):
            if slot(k) not in own: STATE["bad"].append("%s is on a server that does not have its slot" % k)
            if k in where: STATE["bad"].append("%s is on two servers" % k)
            where[k] = m
    c = Client(R)
    for k, was in still.items():
        if k.encode() not in where: STATE["bad"].append("%s is gone" % k); continue
        if not REAL and c.run(k, ("DUMP", k))[0] != was: STATE["bad"].append("%s is not what it was" % k)
    for k in acked:
        n, l, s = c.run(k, ("GET", "n" + k), ("LRANGE", "l" + k, 0, -1), ("GET", "s" + k))[0]
        n = int(n or 0)
        if not (sure[k] <= n <= tried[k]): STATE["bad"].append("%s is %d at the end, confirmed was %d, tried %d" % (k, n, sure[k], tried[k]))
        if [int(x) for x in l or []] != list(range(1, n + 1)): STATE["bad"].append("the list of %s does not go from 1 to %d: %s" % (k, n, [int(x) for x in l][-20:]))
        if n and not s.lstrip(b"x") == b"%d" % n: STATE["bad"].append("the text of %s ends in %s, not %d" % (k, s[-10:], n))


def main():
    print("seed %d" % SEED, flush=True)
    if REAL:
        leads = [Member(BIN), Member(BIN)] + [Member(x, real=True) for x in REAL]
        copies = [Member(BIN) for _ in leads]
    else:
        leads, copies = [Member(BIN) for _ in range(3)], [Member(BIN) for _ in range(3)]
    members = leads + copies
    STATE["members"], STATE["shards"] = list(members), len(leads)
    try:
        for m in members: m.start()
        form(leads, copies)
        still = fill(40)
        keys = ["{w%d:%d}" % (w, i) for w in range(WRITERS) for i in range(COUNTERS)]
        acked, sure, tried = ({k: 0 for k in keys} for _ in range(3))
        stop, calm, hold = threading.Event(), threading.Event(), threading.Lock()
        calm.set()
        ts = [threading.Thread(target=writer, args=(w, stop, calm, acked, sure, tried)) for w in range(WRITERS)] + [threading.Thread(target=reader, args=(w, stop, calm, acked)) for w in range(2)]
        ts.append(threading.Thread(target=mover, args=(stop, calm, hold)))
        for t in ts: t.start()
        try:
            time.sleep(SECONDS / 2)
            n, moved = sum(acked.values()), STATE["moved"]
            assert not STATE["bad"], "\n".join(STATE["bad"][:10])
            calm.clear()
            if REAL:
                # Ours take over from the others for good, one by one.
                for m in leads[2:]:
                    with hold:
                        name = m.id()
                        m.kill()
                        STATE["members"].remove(m)
                        members.remove(m)
                        until("somebody took over", 60, lambda: all(x.info("cluster_state") == "ok" and not x.nodes()[name]["slots"] for x in members), members)
                        for x in members: ok(x.call("CLUSTER", "FORGET", name))
                        STATE["kills"] += 1
                    time.sleep(2)
                until("only we are left", 60, lambda: all(len(x.nodes()) == len(members) for x in members), members)
            else: trouble(members, time.time() + SECONDS / 2)
        finally:
            stop.set()
            for t in ts: t.join()
        assert not STATE["bad"], "\n".join(STATE["bad"][:10])
        check(members, still, acked, sure, tried)
        assert not STATE["bad"], "\n".join(STATE["bad"][:10])
        assert n > 100 and moved > 5, "too little happened: %d changes, %d slots moved" % (n, moved)
        print("%d transactions while %d slots moved, and %d more with %d servers lost on the way: nothing is missing" % (n, moved, sum(acked.values()) - n, STATE["kills"]))
    except BaseException:
        print("seed %d, files in %s" % (SEED, " ".join(m.dir for m in leads + copies)))
        for m in leads + copies: m.kill()
        raise
    for m in leads + copies: m.close()


main()
