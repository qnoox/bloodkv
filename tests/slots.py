#!/usr/bin/env python3
"""Random commands to two clusters, ours and one of real servers, and every reply compared: keys that are elsewhere, in
several slots or in one that is moving, transactions, scripts, replicas, channels, and CLUSTER itself.

Usage: slots.py path/to/bloodkv path/to/valkey-server [seconds] [seed]"""
import os, random, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fleet import *

BIN, REF = sys.argv[1], sys.argv[2]
SECONDS = float(sys.argv[3]) if len(sys.argv) > 3 else 20
SEED = int(sys.argv[4]) if len(sys.argv) > 4 else random.randrange(10**6)
R = random.Random(SEED)
random.seed(SEED)
NEW = "v=9" in subprocess.run([REF, "--version"], capture_output=True, text=True).stdout

# Two primaries and a replica of the first. Nobody has the last slot.
A, B, C = 0, 1, 2
HOLE = 16383
TAGS = {A: [], B: [], None: []}
i = 0
while len(TAGS[A]) < 3 or len(TAGS[B]) < 2 or not TAGS[None]:
    j = slot(str(i))
    w = None if j == HOLE else A if j < 8192 else B
    if len(TAGS[w]) < {A: 3, B: 2, None: 1}[w]: TAGS[w].append(str(i))
    i += 1
QUIET = next("{%d}quiet" % k for k in range(i, 10**6) if slot("{%d}" % k) < 8000)
ALL = TAGS[A] + TAGS[B] + TAGS[None]


class Side:
    def __init__(self, binary, real):
        self.m = [Member(binary, "--cluster-require-full-coverage", "no", "--save", "", "--cluster-allow-replica-migration", "no", "--repl-diskless-sync-delay", "0", real=real, timeout=30000) for _ in range(3)]
        for m in self.m: m.start()
        meet(self.m)
        for m, a, b in ((self.m[A], 0, 8191), (self.m[B], 8192, HOLE - 1)): assert m.call("CLUSTER", "ADDSLOTSRANGE", a, b) == "OK"
        until("known", 20, lambda: self.m[C].nodes()[self.m[A].id()]["slots"], self.m)
        assert self.m[C].call("CLUSTER", "REPLICATE", self.m[A].id()) == "OK"
        settled(self.m)
        until("in sync", 30, lambda: self.m[C].info("master_link_status", "replication") == "up", self.m)
        # Whoever has no data yet is not shown to clients.
        self.m[A].call("SET", "s{%s}a" % TAGS[A][0], 1)
        until("all see the replica", 30, lambda: all(len(x) > 3 for m in self.m for x in m.call("CLUSTER", "SLOTS") if x[0] == 0), self.m)
        self.ids = [m.id() for m in self.m]
        self.names = {}
        for i, m in enumerate(self.m):
            self.names[self.ids[i]] = "<id %s>" % "ABC"[i]
            self.names[m.text("CLUSTER", "MYSHARDID")] = "<shard %s>" % "ABA"[i]
            self.names["127.0.0.1:%d" % m.port] = "<%s>" % "ABC"[i]
        self.conns = [[m.conn() for _ in range(3)] for m in self.m]

    def wait(self):
        """Until the replica has everything. That only counts what the same connection has written."""
        self.m[A].call("SET", QUIET, 1)
        assert self.m[A].call("WAIT", 1, 5000) == 1

    def fill(self, a, who):
        """Names of members, in what is the same for both."""
        return [self.ids[x[1]] if isinstance(x, tuple) and x[0] == "id" else self.m[A if who == B else B].port if isinstance(x, tuple) else x for x in a]

    def plain(self, r):
        if isinstance(r, Err): return Err(self.plain(str(r)))
        if isinstance(r, (list, tuple)): return [self.plain(x) for x in r]
        if isinstance(r, dict): return {k: self.plain(v) for k, v in r.items()}
        if isinstance(r, bytes): r = r.decode(errors="replace")
        if isinstance(r, str):
            for k, v in self.names.items(): r = r.replace(k, v)
        if isinstance(r, int) and r in [m.port for m in self.m]: return "port %s" % "ABC"[[m.port for m in self.m].index(r)]
        return r


def key(near=None):
    """Mostly one of a few in a few slots."""
    t = near if near is not None and R.random() < 0.85 else R.choice(ALL)
    return "{%s}%s" % (t, R.choice("abcdef"))


def args(n, near=None): return [key(near) for _ in range(n)]
def num(): return R.choice([0, 1, 5, -1, 100])


def plain(t):
    """An ordinary command."""
    k = lambda: key(t)
    s = lambda: "s" + k()
    l = lambda: "l" + k()
    h = lambda: "h" + k()
    z = lambda: "z" + k()
    x = lambda: "x" + k()
    # The letter goes in front of the tag, so that a key is always of the same kind.
    return R.choice([
        lambda: ["SET", s(), num()], lambda: ["SET", s(), num()], lambda: ["GET", s()], lambda: ["GET", s()], lambda: ["INCR", s()], lambda: ["APPEND", s(), "1"], lambda: ["DEL", s()], lambda: ["DEL", s(), s()],
        lambda: ["MGET", s(), s()], lambda: ["MGET", s(), s(), s()], lambda: ["MSET", s(), 1, s(), 2], lambda: ["MSETNX", s(), 1, s(), 2], lambda: ["EXISTS", s(), l(), h()], lambda: ["UNLINK", s(), l()], lambda: ["TOUCH", s(), s()],
        lambda: ["RENAME", s(), s()], lambda: ["RENAMENX", s(), s()], lambda: ["COPY", s(), s()], lambda: ["COPY", s(), s(), "REPLACE"], lambda: ["EXPIRE", s(), 1000], lambda: ["PERSIST", s()], lambda: ["TYPE", l()],
        lambda: ["RPUSH", l(), "a", "b"], lambda: ["LRANGE", l(), 0, -1], lambda: ["LPOP", l()], lambda: ["LMOVE", l(), l(), "LEFT", "RIGHT"], lambda: ["RPOPLPUSH", l(), l()], lambda: ["LMPOP", 2, l(), l(), "LEFT"], lambda: ["LMPOP", 1, l(), "LEFT", "COUNT", 2],
        lambda: ["HSET", h(), "f", num()], lambda: ["HGETALL", h()], lambda: ["HDEL", h(), "f"],
        lambda: ["SADD", "e" + k(), "a", "b"], lambda: ["SINTER", "e" + k(), "e" + k()], lambda: ["SUNIONSTORE", "e" + k(), "e" + k()], lambda: ["SMOVE", "e" + k(), "e" + k(), "a"], lambda: ["SINTERCARD", 2, "e" + k(), "e" + k()],
        lambda: ["ZADD", z(), 1, "a", 2, "b"], lambda: ["ZRANGE", z(), 0, -1], lambda: ["ZUNIONSTORE", z(), 2, z(), z()], lambda: ["ZRANGESTORE", z(), z(), 0, -1], lambda: ["ZMPOP", 1, z(), "MIN"], lambda: ["ZDIFF", 2, z(), z()],
        lambda: ["XADD", x(), "MAXLEN", 5, "*", "a", "b"][:0] or ["XLEN", x()], lambda: ["XREAD", "STREAMS", x(), x(), 0, 0], lambda: ["XRANGE", x(), "-", "+"],
        lambda: ["SORT", l(), "ALPHA"], lambda: ["SORT", l(), "ALPHA", "STORE", l()], lambda: ["SORT", l(), "BY", "nosort"], lambda: ["SORT", l(), "BY", "w_*"], lambda: ["SORT", l(), "BY", "{%s}w_*" % t], lambda: ["SORT", l(), "GET", "#", "ALPHA"], lambda: ["SORT", l(), "ALPHA", "GET", "w_*"],
        lambda: ["PFADD", "p" + k(), "a"], lambda: ["PFCOUNT", "p" + k(), "p" + k()], lambda: ["PFMERGE", "p" + k(), "p" + k()], lambda: ["SETBIT", "i" + k(), 7, 1], lambda: ["BITOP", "OR", "i" + k(), "i" + k(), "i" + k()],
        lambda: ["GEOADD", "g" + k(), 1, 1, "a"], lambda: ["GEOSEARCHSTORE", "g" + k(), "g" + k(), "FROMMEMBER", "a", "BYRADIUS", 1, "m"], lambda: ["OBJECT", "ENCODING", l()], lambda: ["LCS", s(), s()], lambda: ["GETEX", s(), "PERSIST"], lambda: ["GETDEL", s()],
        lambda: ["DBSIZE"], lambda: ["PING"], lambda: ["ECHO", "x"], lambda: ["GET"], lambda: ["NOSUCH", s()], lambda: ["MSET", s(), 1, s()], lambda: ["PUBLISH", "c", "x"][:0] or ["TIME"][:0] or ["PING", "x"],
    ])()


def script(t):
    s = lambda: "s" + key(t)
    n = R.choice([0, 1, 1, 2, 2, 3])
    keys = [s() for _ in range(n)]
    ks = "KEYS[1]" if n else "'%s'" % s()
    flags = R.choice(["", "", "#!lua\n", "#!lua flags=no-writes\n", "#!lua flags=no-cluster\n", "#!lua flags=allow-cross-slot-keys\n", "#!lua flags=no-writes,allow-cross-slot-keys\n"])
    body = R.choice([
        "return redis.call('GET', %s)" % ks, "return redis.pcall('GET', %s)" % ks, "return redis.call('INCR', %s)" % ks, "return #KEYS",
        "return redis.call('GET', '%s')" % s(), "return redis.call('SET', '%s', 1)" % s(), "return redis.pcall('SET', '%s', 1)" % s(),
        "redis.call('GET', '%s') return redis.call('GET', '%s')" % (s(), s()), "redis.pcall('GET', '%s') return redis.pcall('GET', '%s')" % (s(), s()),
        "return redis.call('MGET', '%s', '%s')" % (s(), s()), "return redis.pcall('MSET', '%s', 1, '%s', 2)" % (s(), s()),
        "local r = redis.pcall('INCR', '%s') if r.err then return r.err end return r" % s(), "return redis.call('PING')",
    ])
    return [R.choice(["EVAL", "EVAL", "EVAL_RO"]), flags + body, n, *keys, "x"]


def function(t):
    n = R.choice([0, 1, 1, 2])
    return [R.choice(["FCALL", "FCALL_RO"]), R.choice(["r1", "w1", "x1", "c1"]), n, *["s" + key(t) for _ in range(n)], "s" + key(t)]


LIB = """#!lua name=lib
local function get(k, a) return redis.pcall('GET', k[1] or a[1]) end
local function set(k, a) return redis.pcall('INCR', k[1] or a[1]) end
local function both(k, a) redis.call('SET', a[1], 1) return redis.pcall('MGET', a[1], k[1] or a[1]) end
redis.register_function{function_name='r1', callback=get, flags={'no-writes'}}
redis.register_function('w1', set)
redis.register_function{function_name='x1', callback=both, flags={'allow-cross-slot-keys'}}
redis.register_function{function_name='c1', callback=get, flags={'no-cluster'}}
"""


def cluster():
    j = R.choice([slot(x) for x in ALL] + [0, 16383, 16384, -1, "x", "", 99999999999])
    return ["CLUSTER"] + R.choice([
        lambda: ["KEYSLOT", key()], lambda: ["KEYSLOT", R.choice(["", "{}", "{}a", "a{b", "a}b{c}", "{{a}}", "a{b}{c}", "\xff"])], lambda: ["KEYSLOT"], lambda: ["COUNTKEYSINSLOT", j], lambda: ["GETKEYSINSLOT", j, R.choice([0, 1000, -1, "x"])],
        lambda: ["MYID"], lambda: ["MYSHARDID"], lambda: ["SLOTS"], lambda: ["REPLICAS", ("id", R.choice([A, B, C]))][:R.choice([1, 2, 2, 2])], lambda: ["REPLICAS", "x"], lambda: ["COUNT-FAILURE-REPORTS", R.choice([("id", A), "x"])],
        lambda: ["FORGET", "x"], lambda: ["ADDSLOTS", R.choice([0, 9000, "x", 16384, -1])], lambda: ["ADDSLOTS", 16383, 16383], lambda: ["ADDSLOTSRANGE", 5, 1], lambda: ["ADDSLOTSRANGE", 1, 2, 3], lambda: ["ADDSLOTSRANGE", 0, 16384], lambda: ["ADDSLOTSRANGE", 16383, "x"],
        lambda: ["DELSLOTS", 16383], lambda: ["DELSLOTS", "x"], lambda: ["DELSLOTSRANGE", 3, 2], lambda: ["DELSLOTSRANGE", 16383, 16383], lambda: ["SET-CONFIG-EPOCH", R.choice([1, "x", -1])], lambda: ["MEET", "nonsense", 1], lambda: ["MEET", "127.0.0.1", R.choice([0, "x", 99999])], lambda: ["MEET", "127.0.0.1", 7000, R.choice(["x", 0, 99999])],
        lambda: ["REPLICATE", "x"], lambda: ["REPLICATE", ("id", R.choice([A, B, C]))] if R.random() < 0 else ["REPLICATE"], lambda: ["FAILOVER", "x"], lambda: ["RESET", "x"], lambda: ["RESET", "HARD", "x"], lambda: ["NOSUCH"], lambda: [], lambda: ["SETSLOT", j], lambda: ["SETSLOT", j, "x"], lambda: ["SETSLOT", j, "NODE"],
        lambda: ["SETSLOT", j, "NODE", R.choice(["x", ("id", C)])], lambda: ["SETSLOT", j, R.choice(["MIGRATING", "IMPORTING"]), R.choice(["x", ("id", C)])], lambda: ["SAVECONFIG"], lambda: ["LINKS", "x"], lambda: ["INFO", "x"], lambda: ["SLOT-STATS"], lambda: ["SLOT-STATS", "SLOTSRANGE", 5, 1],
        lambda: ["SLOT-STATS", "SLOTSRANGE", 0, 2], lambda: ["SLOT-STATS", "ORDERBY", R.choice(["KEY-COUNT", "key-count", "x", "cpu-usec"]), "LIMIT", R.choice([1, 0, "x", 20000]), R.choice(["ASC", "DESC", "x"])], lambda: ["flushslots", "x"], lambda: ["bumpepoch", "x"],
    ])()


def other(t):
    return R.choice([
        lambda: ["READONLY"], lambda: ["READONLY"], lambda: ["READWRITE"], lambda: ["ASKING"], lambda: ["ASKING"], lambda: ["ASKING"], lambda: ["MULTI"], lambda: ["MULTI"], lambda: ["EXEC"], lambda: ["EXEC"], lambda: ["EXEC"], lambda: ["DISCARD"], lambda: ["WATCH", "s" + key(t)], lambda: ["WATCH", "s" + key(t), "s" + key(t)], lambda: ["UNWATCH"],
        lambda: ["SPUBLISH", key(t), "x"], lambda: ["SELECT", R.choice([0, 0, 0, "x"])], lambda: ["SWAPDB", 0, 1], lambda: ["REPLICAOF", "NO", "ONE"], lambda: ["REPLICAOF", "127.0.0.1", 1], lambda: ["FAILOVER"], lambda: ["PUBSUB", "SHARDCHANNELS"], lambda: ["PUBSUB", "SHARDNUMSUB", key(t)],
        lambda: ["MIGRATE", "127.0.0.1", ("port", None), "s" + key(t), 0, 1000], lambda: ["MIGRATE", "127.0.0.1", ("port", None), "", 0, 1000, *R.choice([[], ["COPY"], ["REPLACE"]]), "KEYS", *["s" + key(t) for _ in range(R.choice([1, 2, 3]))]],
        lambda: ["MIGRATE", "127.0.0.1", ("port", None), "", 0, 1000], lambda: ["MIGRATE", "127.0.0.1", ("port", None), "k", 0, 1000, "KEYS", "a"], lambda: ["COMMAND", "GETKEYS", "MIGRATE", "h", 1, "", 0, 1, "KEYS", "a", "b"], lambda: ["COMMAND", "GETKEYS", "MIGRATE", "h", 1, "k", 0, 1],
        lambda: ["SETNX", "s" + key(t), 1], lambda: ["FLUSHALL"] if R.random() < 0.1 else ["PING"], lambda: ["RESET"] if R.random() < 0.3 else ["PING"], lambda: ["HELLO", R.choice([2, 3])],
    ])()


def move(sides):
    """Opens or closes a slot, or gives it to the other one."""
    t = R.choice(TAGS[A] + TAGS[B])
    j = slot(t)
    a, b = (A, B) if any(x <= j <= y for x, y in sides[0].m[A].nodes()[sides[0].ids[A]]["slots"]) else (B, A)
    r = R.random()
    if r < 0.4: return [(b, ["CLUSTER", "SETSLOT", j, "IMPORTING", ("id", a)]), (a, ["CLUSTER", "SETSLOT", j, "MIGRATING", ("id", b)])]
    if r < 0.7: return [(a, ["CLUSTER", "SETSLOT", j, "STABLE"]), (b, ["CLUSTER", "SETSLOT", j, "STABLE"])]
    if r < 0.8: return [(b, ["CLUSTER", "SETSLOT", j, "IMPORTING", ("id", a)]), (b, ["CLUSTER", "SETSLOT", j, "NODE", ("id", b)])]  # and the other one hears of it
    return [(b, ["CLUSTER", "SETSLOT", j, "IMPORTING", ("id", a)]), (a, ["CLUSTER", "SETSLOT", j, "MIGRATING", ("id", b)]), (b, ["CLUSTER", "SETSLOT", j, "NODE", ("id", b)]), (a, ["CLUSTER", "SETSLOT", j, "NODE", ("id", b)])]


def known(cmd, a, b):
    """Differences that are meant to be."""
    x, y = str(a) if isinstance(a, (str, Err)) else "", str(b) if isinstance(b, (str, Err)) else ""
    if cmd[0].upper() in ("MULTI", "FAILOVER", "WATCH") and "transaction" in y + x: return True  # refused in other words, or at once
    if x.replace("Script attempted", "Attempted") == y.replace("Script attempted", "Attempted") != "": return True
    if "a slot not served" in x and "Attempted to access a non local key" in y: return True
    if y.startswith("ERR Attempted to access a non local key") and x.startswith("ERR Write commands are not allowed from read-only"): return True
    if NEW: return False
    if x.startswith("ERR Script attempted to access") and y.startswith("READONLY"): return True
    # They look for a key of another slot than the declared ones in the wrong place, and miss it.
    if "non local key" in y and ("allow-cross-slot-keys" in str(cmd[1]) or cmd[1] == "x1"): return True
    # Older ones look for the first key's slot before they look at the others, and for keys when they only queue.
    return x.startswith("CROSSSLOT") and y == "CLUSTERDOWN Hash slot not served" or "hash to the same slot" in x and "a slot not served" in y or x == "QUEUED" and y.startswith(("ASK ", "TRYAGAIN")) or cmd[1:2] == ["MEET"] and y.startswith("ERR Invalid node address")


def same(a, b):
    if isinstance(a, Err) and isinstance(b, Err) and a != b:
        x, y = str(a), str(b)
        # What a script's error says about lines and names of scripts is compared elsewhere.
        for p in (" script: ", "user_script", "@user_"):
            if p in x and p in y: return x.split(p)[0].split(" ")[0] == y.split(p)[0].split(" ")[0]
    return a == b


def shape(cmd, r):
    """Without what no two servers say alike."""
    c = [str(x).upper() for x in cmd[:2]]
    if c[0] == "HELLO" and isinstance(r, (dict, list)):
        d = r if isinstance(r, dict) else {r[i]: r[i + 1] for i in range(0, len(r), 2)}
        return {k: v for k, v in d.items() if k in ("proto", "mode", "role")}
    if c == ["CLUSTER", "GETKEYSINSLOT"] and isinstance(r, list) or c[0] == "KEYS" or c[0] in ("SINTER", "SUNION", "SMEMBERS") and isinstance(r, list): return sorted(r)
    if c == ["CLUSTER", "REPLICAS"] and isinstance(r, list): return [re.sub("@[^ ]*(.*slave <id .>).*", r"\1", x) for x in r]
    if c[0] == "EXEC" and isinstance(r, list): return [sorted(x) if isinstance(x, list) and all(isinstance(y, str) for y in x) else x for x in r]
    return r


def story(trail):
    """The last things on that connection, and what happened to slots."""
    me = trail[-1][:2]
    return "\n    ".join([x for x in trail if x[:2] == me or "SETSLOT" in x][-5:])


def main():
    print("seed %d" % SEED, flush=True)
    ours, theirs = Side(BIN, False), Side(REF, True)
    sides, trail, kinds, n = [ours, theirs], [], {}, 0
    late = False
    try:
        for s in sides:
            for m in s.m[:2]: assert m.call("FUNCTION", "LOAD", LIB) == b"lib"
        def both(who, i, cmd):
            v = []
            for s in sides:
                c = s.conns[who][i]
                v.append(shape(cmd, s.plain(c.call(*s.fill(cmd, who)))))
            trail.append("%s%d %s\n        ours   %.300r\n        theirs %.300r" % ("ABC"[who], i, cmd, v[0], v[1]))
            return v
        end = time.time() + SECONDS
        while time.time() < end:
            t = R.choice(ALL)
            r = R.random()
            if r < 0.01:
                for who, cmd in move(sides):
                    v = both(who, 2, cmd)
                    n += 1
                    # It may have heard from the other one already, and dropped them.
                    if not same(*v) and "still hold keys" not in "%s%s" % tuple(v): kinds.setdefault("CLUSTER SETSLOT", []).append(story(trail))
                # Until everybody has heard of it.
                for s in sides: settle(s)
                v = [[s.names[s.ids[[m.port for m in s.m].index(p)]] if p else None for p in owners(s.m[A])] for s in sides]
                assert v[0] == v[1], "slots are not where they are in the other cluster"
                continue
            who, i = R.choice([A, A, B, B, C]), R.choice([0, 1])
            burst = R.choice([1, 1, 2, 4])
            for _ in range(burst):
                r = R.random()
                # After some errors in scripts, 9.1.0 says that no key is here, to every later one.
                cmd = plain(t) if r < 0.6 or (NEW and r < 0.76) else script(t) if r < 0.72 else function(t) if r < 0.76 else cluster() if r < 0.84 else other(t)
                if who == C or late:
                    for s in sides: s.wait()
                v = both(who, i, cmd)
                n += 1
                late = who != C and cmd[0] == "FLUSHALL"
                if known(cmd, *v):
                    # What has or has not happened may differ now, so both start again.
                    both(who, i, ["RESET"])
                    for x in (A, B): both(x, 2, ["FLUSHALL"])
                    break
                if not same(*v):
                    name = "%s %s" % (cmd[0], cmd[1]) if cmd[0] == "CLUSTER" and len(cmd) > 1 else cmd[0]
                    if cmd[0] == "DBSIZE": both(who, i, ["KEYS", "*"])
                    kinds.setdefault(name, []).append(story(trail))
            del trail[:-60]
        # In the end both have the same.
        for who in (A, B):
            for i in (0, 1): both(who, i, ["RESET"])
            v = both(who, 0, ["KEYS", "*"])
            if v[0] != v[1]: kinds["what is there"] = [trail[-1]]
    except BaseException:
        print("\n    ".join(trail[-10:]))
        for s in sides:
            for m in s.m: m.kill()
            print("files in", *[m.dir for m in s.m])
        raise
    for s in sides:
        for m in s.m: m.close()
    for k, v in kinds.items(): print("%s, %d times, shortest:\n    %s" % (k, len(v), min(v, key=len)))
    if kinds: print("the very first:\n    %s" % next(iter(kinds.values()))[0])
    print("%d commands, %d kinds of replies that differ" % (n, len(kinds)))
    sys.exit(1 if kinds else 0)


def settle(s):
    def views():
        v = []
        for m in s.m: v.append(sorted((k, x["boss"], tuple(x["slots"])) for k, x in m.nodes().items()))
        return v[0] == v[1] == v[2]
    until("all agree", 30, views, s.m)
    # What the replica knows of open slots comes with the data.
    s.wait()


main()
