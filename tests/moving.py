#!/usr/bin/env python3
"""Moves from a running Redis or Valkey: BloodKV follows it while clients write to it whatever they like, the connection
breaks again and again, and BloodKV gets killed. In the end both must hold the same, and so must a replica of ours. Then
it goes on alone, and has to come back the same after a restart.
Usage: moving.py path/to/bloodkv path/to/redis-server [seconds] [seed] [--their-arg ...]"""
import atexit, json, os, random, signal, socket, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fuzz
from resp import Conn

args = sys.argv[1:]
extra = args[args.index("--"):][1:] if "--" in args else []
args = args[:args.index("--")] if "--" in args else args
BIN, THEIRS = os.path.abspath(args[0]), args[1]
SECONDS = float(args[2]) if len(args) > 2 else 20
SEED = int(args[3]) if len(args) > 3 else random.randrange(10**6)
R = random.Random(SEED)
ROOT = tempfile.mkdtemp(prefix="moving-")
DBS = 4


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


NODES = []


@atexit.register
def clean_up():
    for x in NODES:
        if x.p and x.p.poll() is None: x.p.kill(); x.p.wait()


signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))


class Node:
    def __init__(self, name, *args):
        NODES.append(self)
        self.name, self.port, self.dir, self.args, self.p = name, free_port(), "%s/%s" % (ROOT, name), args, None
        os.mkdir(self.dir)

    def start(self):
        self.p = subprocess.Popen([str(x) for x in self.args] + ["--port", str(self.port), "--dir", self.dir, "--enable-debug-command", "yes"],
                                  stdin=subprocess.DEVNULL, stdout=open(self.dir + "/out.txt", "ab"), stderr=subprocess.STDOUT)
        end = time.time() + 20
        while True:
            try:
                c = self.conn()
                if c.call("PING") == "PONG":
                    return c
            except (OSError, EOFError):
                pass
            if self.p.poll() is not None or time.time() > end:
                raise SystemExit("%s did not start, seed %d:\n%s" % (self.name, SEED, self.said()))
            time.sleep(0.02)

    def kill(self, how=signal.SIGKILL):
        self.p.send_signal(how)
        self.p.wait()

    def conn(self):
        return Conn(self.port, timeout=30)

    def said(self):
        return open(self.dir + "/out.txt", errors="replace").read()[-3000:]

    def info(self, name):
        for l in self.conn().call("INFO", "replication").decode().splitlines():
            if l.startswith(name + ":"):
                return l[len(name) + 1:]


def short():
    """What runs out soon, in every way there is to say that."""
    k, ms, now = R.choice("shlzx") + str(R.randint(0, 4)), R.choice([1, 2, 5, 20, 60, 200]), time.time() * 1000
    return R.choice([
        ["PEXPIRE", k, ms], ["PEXPIREAT", k, int(now) + ms], ["EXPIRE", k, 1], ["SET", "s1", R.randint(0, 99), "PX", ms], ["PSETEX", "s2", ms, "gone"],
        ["SET", "s3", 5, "PXAT", int(now) + ms], ["GETEX", "s4", "PX", ms], ["PERSIST", k], ["SETEX", "s0", 1, 7], ["INCR", "s1"], ["APPEND", "s2", "x"], ["RPUSH", "l0", "a"], ["LPUSH", "l1", "b"],
        ["PEXPIRE", k, ms, "GT"], ["PEXPIRE", k, 100, "NX"], ["SET", "s1", 1, "KEEPTTL"], ["RENAME", k, k[0] + "4"], ["COPY", k, k[0] + "3", "REPLACE"], ["INCRBYFLOAT", "s3", "1.5"]])


def fields():
    """Only for servers whose hash fields can run out."""
    h, ms, f = "h%d" % R.randint(0, 4), R.choice([1, 5, 40, 150, 5000]), "f%d" % R.randint(0, 5)
    return R.choice([
        ["HPEXPIRE", h, ms, "FIELDS", 1, f], ["HPEXPIREAT", h, int(time.time() * 1000) + ms, "FIELDS", 2, f, "f1"], ["HPERSIST", h, "FIELDS", 1, f], ["HSETEX", h, "PX", ms, "FIELDS", 1, f, "v"],
        ["HGETEX", h, "PX", ms, "FIELDS", 1, f], ["HSET", h, f, R.randint(0, 9)], ["HINCRBY", h, f, 1], ["HDEL", h, f], ["HGETDEL", h, "FIELDS", 1, f], ["HSETEX", h, "KEEPTTL", "FIELDS", 1, f, "w"]])


def newest():
    """Only for servers of the latest kind."""
    ms, x, id = R.choice([1, 5, 40, 150]), "x%d" % R.randint(0, 4), "%d-0" % R.randint(1, 30)
    return R.choice([
        ["INCREX", "s1", "BYINT", 2, "UBOUND", 50, "PX", ms], ["INCREX", "s2", "PX", ms, "ENX"], ["INCREX", "s3", "BYFLOAT", "0.5", "SATURATE", "UBOUND", 9], ["MSETEX", 2, "s1", 1, "s4", 2, "PX", ms],
        ["XADD", x, "IDMP", "p1", "m%d" % R.randint(0, 9), "*", "f", 1], ["XADD", x, "IDMPAUTO", "p2", "*", "f", R.randint(0, 9)], ["XADD", x, "ACKED", "MAXLEN", "~", 20, "*", "f", 1],
        ["XREADGROUP", "GROUP", "g0", "c1", "COUNT", 2, "CLAIM", 0, "STREAMS", x, ">"], ["XNACK", x, "g0", "FAIL", "IDS", 2, id, "7-0", "FORCE"], ["XACKDEL", x, "g0", "DELREF", "IDS", 1, id]])


def suggestion():
    """Only for servers with the search module. There, a text that was deleted can have its payload back when it is added
    again without one, so each comes with one. And FT.SUGDEL is passed on even where the key is a string and it failed."""
    c = [x or "-" for x in fuzz.fuzz_suggest.change()]
    if c[0] == "SET": return ["DEL", c[1]]
    return c + ["PAYLOAD", "-"] if c[0] == "FT.SUGADD" and len(c) < 6 and "PAYLOAD" not in c else c


SCRIPTS = [
    ["redis.call('incr', KEYS[1]); return redis.call('rpush', KEYS[2], ARGV[1])", 2, "s0", "l2", "x"],
    ["for i = 1, 20 do redis.call('hset', KEYS[1], 'f' .. i % 7, i) end; redis.call('pexpire', KEYS[1], 30)", 1, "h2"],
    ["redis.call('set', KEYS[1], 'a'); redis.call('select', 1); redis.call('set', KEYS[1], 'b')", 1, "s1"],
    ["return redis.call('spop', KEYS[1], 2)", 1, "e1"],
    ["redis.call('set', KEYS[1], 1); return redis.call('incr', KEYS[2])", 2, "s1", "l1"],
]
GROUPS = [
    lambda: ["XGROUP", "CREATE", "x%d" % R.randint(0, 4), "g%d" % R.randint(0, 1), "0", "MKSTREAM"],
    lambda: ["XADD", "x%d" % R.randint(0, 4), "*", "f", R.randint(0, 99)],
    lambda: ["XADD", "x%d" % R.randint(0, 4), "MAXLEN", "~", 20, "*", "f", R.randint(0, 99)],
    lambda: ["XREADGROUP", "GROUP", "g%d" % R.randint(0, 1), "c%d" % R.randint(0, 2), "COUNT", 3, "STREAMS", "x%d" % R.randint(0, 4), ">"],
    lambda: ["XAUTOCLAIM", "x%d" % R.randint(0, 4), "g0", "c2", 0, "0"],
    lambda: ["XGROUP", "CREATECONSUMER", "x%d" % R.randint(0, 4), "g0", "c9"],
    lambda: ["XGROUP", "SETID", "x%d" % R.randint(0, 4), "g1", "$"],
    lambda: ["XTRIM", "x%d" % R.randint(0, 4), "MAXLEN", 5],
]
FAMILIES = [fuzz.STRINGS, fuzz.BITS, fuzz.LISTS, fuzz.HASHES, fuzz.SETS, fuzz.ZSETS, fuzz.GENERIC, fuzz.STREAMS, fuzz.GEO, fuzz.HLL, GROUPS, [short] * 3]


def command():
    family = R.choice(FAMILIES)
    c = R.choice(family)()
    # What theirs sends to its replicas by itself is no command for its clients.
    if "_" in c[0]: return ["PING"]
    # What is broken afterwards need not be broken in the same way.
    if family in (fuzz.STRINGS, fuzz.BITS): c = [x for x in c if not (isinstance(x, str) and len(x) == 2 and x[0] == "p")] + (["s1"] if len(c) == 1 else [])
    # When this fails, Redis 7 creates the key all the same, and does not tell its replicas.
    if c[0] == "BITFIELD": c = [x for x in c if x not in ("OVERFLOW", "WRAP", "SAT", "FAIL", "X")]
    # Ours are in other places, and a server that is being written to all the time should not wait.
    return ["PING"] if str(c[0]).upper() in ("BLPOP", "BRPOP", "BLMOVE", "BLMPOP", "BZPOPMIN", "BZPOPMAX", "BZMPOP", "BRPOPLPUSH", "XREAD", "SELECT", "FLUSHALL", "DEBUG", "CONFIG") else c


def only_first(batch, db):
    """Rules between time series work in the first database only, there."""
    out = []
    for x in batch:
        if x[0] == "SELECT": db = int(x[1])
        if db == 0 or not str(x[0]).startswith("TS."): out.append(x)
    return out


def writer(a, stop, count):
    c = a.conn()
    db = 0
    while not stop.is_set():
        was = db
        batch = [command() for _ in range(R.randint(1, 30))]
        x = R.random()
        if x < 0.2: batch = [["MULTI"]] + batch[:9] + [["SELECT", (db + 1) % DBS]] + batch[9:12] + [["EXEC"]]; db = (db + 1) % DBS
        elif x < 0.35: batch.append(["EVAL"] + R.choice(SCRIPTS))
        elif x < 0.4: batch.append(["FUNCTION", "LOAD", "REPLACE", "#!lua name=lib%d\nredis.register_function('f%d', function(keys) return redis.call('incr', keys[1]) end)" % ((R.randint(0, 3),) * 2)])
        elif x < 0.45: batch.append(["FCALL", "f%d" % R.randint(0, 3), 1, "s4"])
        elif x < 0.55: db = R.randrange(DBS); batch.append(["SELECT", db])
        elif x < 0.57: batch.append(R.choice([["FLUSHDB"], ["PING"] if fuzz.SERIES in FAMILIES else ["SWAPDB", 0, 1], ["FLUSHALL"], ["SELECT", db]]))
        elif x < 0.6: batch.append(["SET", "big%d" % R.randint(0, 3), "z" * R.randint(1, 300000)])
        elif x < 0.65: batch.append(["PUBLISH", "news", count[0]])
        batch = only_first(batch, was)
        c.many(batch)
        count[0] += len(batch)
        if R.random() < 0.3: time.sleep(R.random() * 0.01)


ITEMS = ["i%d" % i for i in range(400)]
# What there is to ask. A t-digest says more or less the same: which of its points are merged when hangs on what is
# read, and theirs does not tell its replicas what is read.
ESTIMATES = {
    "MBbloom--": [["BF.DEBUG"], ["BF.MEXISTS", *ITEMS]], "MBbloomCF": [["CF.INFO"], ["CF.MEXISTS", *ITEMS]], "CMSk-TYPE": [["CMS.INFO"], ["CMS.QUERY", *ITEMS]],
    "TopK-TYPE": [["TOPK.INFO"], ["TOPK.LIST", "WITHCOUNT"], ["TOPK.COUNT", *ITEMS]], "TDIS-TYPE": [["TDIGEST.MIN"], ["TDIGEST.MAX"], ["TDIGEST.RANK", 1e308]],
    "trietype0": [["FT.SUGLEN"], ["FT.SUGGET", "", "MAX", 100000, "WITHSCORES", "WITHPAYLOADS"]], "TSDB-TYPE": [["TS.INFO"], ["TS.RANGE", "-", "+"]],
}


def look(c, k, kinds):
    try: return looked(c, k, kinds)
    except Exception:
        # Its time may have run out between two of the questions. Then it is a key that is not there, like any other.
        if c.call("EXISTS", k): raise
        return "none", -2, None


def looked(c, k, kinds):
    t = c.call("TYPE", k)
    if t == "stream":
        f = c.call("XINFO", "STREAM", k, "FULL", "COUNT", 0)
        f = dict(zip(f[::2], f[1::2]))
        gs = [dict(zip(g[::2], g[1::2])) for g in f[b"groups"]]
        body = {n: f[n] for n in (b"length", b"last-generated-id", b"max-deleted-entry-id", b"entries-added", b"entries")}
        # Their own replicas do not always learn how many entries a group has read, how often one was looked at again,
        # or of a consumer that got none. Times may be off by a moment.
        body.update({n: f[n] for n in (b"idmp-duration", b"idmp-maxsize", b"iids-added", b"iids-duplicates") if n in f and "xnack" in kinds})
        body["groups"] = [(g[b"name"], g[b"last-delivered-id"], [(p[0], p[1]) for p in g.get(b"pel", g.get(b"pending"))], [x[1] for x in sorted(g[b"consumers"]) if dict(zip(x[::2], x[1::2]))[b"pel-count"]]) for g in gs]
    elif t == "hash":
        r = c.call("HGETALL", k)
        names = sorted(r[::2])
        body = sorted(zip(r[::2], r[1::2]))
        if "hpexpiretime" in kinds: body = [body, c.call("HPEXPIRETIME", k, "FIELDS", len(names), *names)]
    elif t == "ReJSON-RL": body = json.loads(c.call("JSON.GET", k))
    elif t == "vectorset":
        # Theirs does not pass on what VADD does to an element that is there already, not even to its own replicas.
        body = sorted(c.call("VRANDMEMBER", k, 1000))
    elif t in ESTIMATES:
        body = [fuzz.norm(q, c.call(q[0], k, *q[1:])) for q in ESTIMATES[t]]
    else:
        q = {"string": ["GET", k], "list": ["LRANGE", k, 0, -1], "set": ["SMEMBERS", k], "zset": ["ZRANGE", k, 0, -1, "WITHSCORES"]}.get(t)
        body = c.call(*q) if q else None
        if t == "set": body = sorted(body)
        # How many there are is kept in there by theirs, so that it need not be counted again.
        if t == "string" and body[:4] == b"HYLL": body = body[:8] + body[16:]
        if t == "zset": body = [x if i % 2 == 0 else float(x) for i, x in enumerate(body)]
    return t, c.call("PEXPIRETIME", k), body


def same(a, b, kinds):
    bad = []
    n = 0
    for db in range(DBS):
        a.call("SELECT", db); b.call("SELECT", db)
        for k in sorted(set(a.call("KEYS", "*")) | set(b.call("KEYS", "*"))):
            x, y = look(a, k, kinds), look(b, k, kinds)
            n += 1
            if x != y:
                # It may just have run out.
                time.sleep(0.02)
                x, y = look(a, k, kinds), look(b, k, kinds)
            if x != y and x[0] == "TSDB-TYPE" and fuzz.spoilt(a, k): continue
            if x != y: bad.append("db %d %r:\n  theirs %.900r\n  ours   %.900r" % (db, k, x, y))
    x, y = sorted(str(l[1]) for l in a.call("FUNCTION", "LIST")), sorted(str(l[1]) for l in b.call("FUNCTION", "LIST"))
    if x != y: bad.append("functions: %s, %s" % (x, y))
    return n, bad


def settled(a, b, seconds=40):
    end = time.time() + seconds
    while True:
        x, y = a.info("master_repl_offset"), b.info("slave_repl_offset")
        if x == y and b.info("master_link_status") == "up": return
        if time.time() > end:
            fail("ours does not catch up: %s of %s" % (y, x))
        time.sleep(0.05)


def fail(why):
    print("seed %d: %s\n--- ours said\n%s\n--- the replica said\n%s\n--- theirs said\n%s\n(%s)" % (SEED, why, b.said(), c.said(), a.said(), ROOT))
    for x in (a, b, c):
        if x.p and x.p.poll() is None: x.kill()
    os._exit(1)


a = Node("theirs", THEIRS, "--save", "", "--repl-diskless-sync-delay", "0", "--repl-backlog-size", "32mb", *extra)
b = Node("ours", BIN, "--threads", "2", "--replicaof", "127.0.0.1", a.port)
c = Node("replica", BIN, "--threads", "2", "--replicaof", "127.0.0.1", b.port)
ca = a.start()
kinds = {x[0] for x in ca.call("COMMAND", "INFO", "HPEXPIRETIME", "HGETDEL", "XNACK") if x}
fuzz.grow(ca, ca)
for x in "json", "vectors":
    if x in fuzz.FAMILY: FAMILIES.append(fuzz.FAMILY[x])
if "xnack" in kinds: FAMILIES.append([newest] * 3)
if "hpexpiretime" in kinds: FAMILIES.append([fields] * 3)
if [x for x in ca.call("COMMAND", "INFO", "BF.ADD") if x]: FAMILIES += [fuzz.FILTERS, fuzz.SKETCHES, fuzz.DIGESTS]
if [x for x in ca.call("COMMAND", "INFO", "TS.ADD") if x]: FAMILIES += [fuzz.SERIES]
if [x for x in ca.call("COMMAND", "INFO", "FT.SUGADD") if x]: FAMILIES.append([suggestion] * 3)
stop, count = threading.Event(), [0]
ws = [threading.Thread(target=writer, args=(a, stop, count), daemon=True) for _ in range(3)]
for w in ws: w.start()
time.sleep(0.5)
b.start(); c.start()
end = time.time() + SECONDS
rounds = kills = cuts = 0
while time.time() < end:
    time.sleep(R.random() * 1.5)
    if not all(w.is_alive() for w in ws): fail("a client of theirs gave up")
    x = R.random()
    if x < 0.45: ca.call("CLIENT", "KILL", "TYPE", "replica"); cuts += 1
    elif x < 0.6: b.kill(); kills += 1; b.start()
    elif x < 0.7: b.conn().call("REPLICAOF", "127.0.0.1", a.port)
    elif x < 0.8: ca.call("DEBUG", "SLEEP", 0.3)
    elif x < 0.9: b.kill(signal.SIGTERM); kills += 1; b.start()
    if R.random() < 0.3:
        # All of them hold still for a moment.
        stop.set()
        for w in ws: w.join()
        settled(a, b)
        n, bad = same(a.conn(), b.conn(), kinds)
        if bad: fail("%d of %d keys differ\n%s" % (len(bad), n, "\n".join(bad[:5])))
        rounds += 1
        stop.clear()
        ws = [threading.Thread(target=writer, args=(a, stop, count), daemon=True) for _ in range(3)]
        for w in ws: w.start()
stop.set()
for w in ws: w.join()
settled(a, b)
time.sleep(0.3)
n, bad = same(a.conn(), b.conn(), kinds)
if bad: fail("%d of %d keys differ\n%s" % (len(bad), n, "\n".join(bad[:5])))
if b.info("master_commands_left_out") != "0": fail("left out: %s" % b.info("master_last_left_out"))
end = time.time() + 20
while b.conn().call("DEBUG", "DIGEST") != c.conn().call("DEBUG", "DIGEST"):
    if time.time() > end:
        n, bad = same(b.conn(), c.conn(), kinds)
        fail("our replica differs in %d of %d keys\n%s" % (len(bad), n, "\n".join(bad[:5])))
    time.sleep(0.1)
# Everybody moves over.
cb = b.conn()
assert cb.call("REPLICAOF", "NO", "ONE") == "OK"
assert cb.call("SET", "ours", 1) == "OK"
cb.call("SELECT", 0); cb.call("DEL", "ours")
time.sleep(0.3)
for db in range(DBS):
    cb.call("SELECT", db)
    for k in cb.call("KEYS", "*"): cb.call("PERSIST", k)
if "hpexpiretime" in kinds: time.sleep(5.2)
was = cb.call("DEBUG", "DIGEST")
time.sleep(1.2)
b.kill()
b.args = b.args[:-3]
cb = b.start()
if cb.call("DEBUG", "DIGEST") != was: fail("not the same after a restart")
v = ca.call("INFO", "server").decode()
who = [l.split(":")[1] for l in v.split("\r\n") if l.startswith("redis_version") or l.startswith("valkey_version")][-1]
for x in (a, b, c): x.kill()
subprocess.run(["rm", "-rf", ROOT])
print("seed %d: %d commands from %s %s, %d broken connections, %d restarts, compared %d times, %d keys at the end, all the same" % (SEED, count[0], "Valkey" if "valkey_version" in v else "Redis", who, cuts, kills, rounds + 1, n))
