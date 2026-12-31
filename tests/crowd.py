#!/usr/bin/env python3
"""Several clients at once: who is waiting, who is served first, who hears what. Compared with a real Valkey or Redis.

    crowd.py OURS THEIRS [SECONDS] [SEED] [-- options of theirs]

Starts both. In each round a few clients send random commands, one after the other: commands that wait, publish and
subscribe, client-side caching, transactions. After each one, all clients must have been sent the same on both sides,
and be in the same state. When they were not, it looks for the shortest way there and prints that.
"""
import atexit, os, random, re, socket, subprocess, sys, tempfile, time

from resp import Conn, Err

args = sys.argv[1:]
extra = args[args.index("--") + 1:] if "--" in args else []
args = args[:len(args) - len(extra) - 1] if "--" in args else args
BIN, REF = args[:2]
SECONDS = float(args[2]) if len(args) > 2 else 20
SEED = int(args[3]) if len(args) > 3 else int(time.time())
R = random.Random(SEED)
CLIENTS = 5


class Short(Exception): pass


class Ear(Conn):
    """A connection that takes what is there and does not wait for more."""

    def __init__(self, port):
        super().__init__(port)
        self.patient = True
        self.id = self.call("CLIENT", "ID")
        self.s.setblocking(False)
        self.got, self.gone, self.patient, self.stale = [], False, False, False

    def fill(self):
        if not self.patient: raise Short()
        super().fill()

    def one(self):
        l = self.line()
        t, r = l[:1], l[1:]
        if t in b"*~>%":
            if r == b"-1": return None
            v = [self.one() for _ in range(int(r) * (1 + (t == b"%")))]
            return ("push", *v) if t == b">" else sorted(zip(v[::2], v[1::2]), key=repr) if t == b"%" else sorted(v, key=repr) if t == b"~" else v
        if t == b"$": return None if r == b"-1" else self.exact(int(r))
        if t == b"_": return None
        if t == b"#": return r == b"t"
        return {b"+": lambda: r.decode(), b"-": lambda: Err(re.sub(", with args beginning with: | script: .*", "", r.decode())), b":": lambda: int(r), b",": lambda: float(r)}[t]()

    def listen(self):
        while not self.gone:
            try:
                d = self.s.recv(1 << 16)
                if not d: self.gone = True; break
                self.buf += d
            except BlockingIOError: break
            except OSError: self.gone = True
        while self.buf:
            was = self.buf
            try: m = self.one()
            except Short: self.buf = was; break
            # In the old protocol this comes to whoever has subscribed to anything, or to that channel.
            word = m[:2] if isinstance(m, list) else []
            if m == "RESET": self.stale = False
            if word in ([b"subscribe", b"__redis__:invalidate"], [b"unsubscribe", b"__redis__:invalidate"]): self.stale = word[0] == b"subscribe"
            if word != [b"message", b"__redis__:invalidate"] or self.stale: self.got.append(m)

    def tell(self, cmds):
        try: self.s.sendall(b"".join(self.pack(c) for c in cmds))
        except OSError: self.gone = True


class Side:
    def __init__(self, cmd):
        self.cmd = cmd
        self.start()

    def start(self):
        cmd = self.cmd
        with socket.socket() as s: s.bind(("127.0.0.1", 0)); self.port = s.getsockname()[1]
        d = tempfile.mkdtemp(prefix="crowd-")
        self.p = subprocess.Popen([*cmd, "--port", str(self.port), "--dir", d], stdin=subprocess.DEVNULL, stdout=open(d + "/said.txt", "wb"), stderr=subprocess.STDOUT)
        self.said = d + "/said.txt"
        atexit.register(self.p.kill)
        end = time.time() + 20
        while True:
            try: self.boss = Conn(self.port); self.boss.call("PING"); break
            except OSError:
                if time.time() > end: sys.exit("does not start: %s" % cmd)
                time.sleep(0.05)
        self.boss.call("CONFIG", "SET", "notify-keyspace-events", "KEA")
        self.ears = []

    def fresh(self):
        for e in self.ears: e.close()
        while len(self.boss.call("CLIENT", "LIST").splitlines()) > 1: time.sleep(0.0005)
        self.boss.call("FLUSHALL")
        self.ears = [Ear(self.port) for _ in range(CLIENTS)]

    def state(self):
        """What it says about each client."""
        all = {}
        for l in self.boss.call("CLIENT", "LIST").decode().splitlines():
            f = dict(x.split("=", 1) for x in l.split(" ") if "=" in x)
            all[int(f["id"])] = {k: f.get(k) for k in ("name", "db", "sub", "psub", "ssub", "resp", "flags")}
        r = []
        for e in self.ears:
            x = all.get(e.id)
            if x: x["flags"] = "".join(sorted(x["flags"].replace("N", "").replace("d", "").replace("R", "")))
            r.append(x)
        return r

    def put(self, i, cmds):
        """Clients are named by their number, and have other ids on each side."""
        self.ears[i].tell([[self.ears[int(a[1:])].id if isinstance(a, str) and a[:1] == "@" else a for a in c] for c in cmds])


# After these the two go different ways, and it is known why.
KNOWN = [
    # MULTI and WATCH in the middle of a transaction end it with Valkey and here, not with Redis.
    "ERR Command not allowed inside a transaction", "ERR Command 'multi' not allowed inside a transaction", "ERR Command 'watch' not allowed inside a transaction", "ERR MULTI calls can not be nested", "ERR WATCH inside MULTI is not allowed",
    # XREAD ... + on a stream without entries: a slip that Valkey 9 has corrected.
    "ERR the stream last element ID is 0-0",
]


def tidy(got):
    """What may come in another order, or in fewer pieces, without a difference to anybody."""
    out, news, keys, all, left = [], [], set(), False, False
    for m in got:
        m = plain(m)
        x = list(m[1:]) if isinstance(m, tuple) else m
        if isinstance(x, list) and len(x) == 4 and x[2] == b"__redis__:invalidate": x = [b"invalidate", x[3]]
        elif isinstance(x, list) and len(x) == 3 and x[:2] == [b"message", b"__redis__:invalidate"]: x = [b"invalidate", x[2]]
        if isinstance(x, list) and len(x) == 2 and x[0] == b"invalidate":
            if x[1] is None: all = True
            else: keys.update(x[1])
        elif isinstance(x, list) and len(x) == 2 and x[0] == b"tracking-redir-broken": left = True
        # These may come between any two replies.
        elif isinstance(x, list) and len(x) > 2 and x[0] in (b"message", b"pmessage", b"smessage"): news.append(m)
        else: out.append(m)
    out += alike(news, heard)
    if left: out.append("whoever should hear what is stale has left")
    if keys or all: out.append(("invalidate", sorted(keys), all))
    return out


def plain(m):
    """HELLO says which server it is. Leaving everything at once comes in any order."""
    if not isinstance(m, (list, tuple)): return m
    if b"proto" in m or [x for x in m if isinstance(x, tuple) and x[0] == b"proto"]: return "hello"
    if len(m) > 2 and isinstance(m[-3], bytes) and m[-3].endswith(b"unsubscribe"): return m[-3], m[-1]
    # Valkey 9 calls it expired when somebody sets a time that has passed.
    return type(m)(plain(b"del" if x == b"expired" else x.replace(b"__:expired", b"__:del") if isinstance(x, bytes) else x) for x in m)


def heard(m):
    """One message, for several reasons."""
    x = m[1:] if isinstance(m, tuple) else m
    return x[-2:] if isinstance(x, (list, tuple)) and len(x) > 2 and x[0] in (b"message", b"pmessage") else None


def alike(ms, kind):
    """Sorts what stands together and is of one kind."""
    out, i = [], 0
    while i < len(ms):
        j = i + 1
        while j < len(ms) and kind(ms[i]) is not None and kind(ms[j]) == kind(ms[i]): j += 1
        run = ms[i:j]
        if len(run) > 1: run.sort(key=repr)
        out += run
        i = j
    return out


OURS, THEIRS = Side([BIN]), Side([REF, "--save", "", *extra])
SIDES = OURS, THEIRS
ABOUT = THEIRS.boss.call("INFO", "server").decode()
NEW = {str(x[0]) for x in THEIRS.boss.call("COMMAND", "INFO", "xackdel", "blmovem", "lmovem", "bzmove") if x}


def play(steps):
    """The number of the first step after which the two differ, and how; or None."""
    at = [0]
    try: return act(steps, at)
    except (OSError, EOFError) as e:
        for s in SIDES:
            try: s.p.wait(3)
            except subprocess.TimeoutExpired: continue
            why = "%s is gone: see %s" % ("ours" if s is OURS else "theirs", s.said)
            s.start()
            return at[0], why
        raise e


def unsaid(got, before, changing):
    """Without notes about stale copies that are no news: two of them are as good as one, and the second may come while the
    next step is on already. Whoever changes its protocol or asks for them right behind something it waits for may be too late for them."""
    keys, all = next((m[1:] for m in before if isinstance(m, tuple) and m[0] == "invalidate"), ([], False))
    out = []
    for m in got:
        if isinstance(m, tuple) and m[0] == "invalidate":
            m = ("invalidate", [k for k in m[1] if k not in keys], m[2] and not all)
            if changing or not m[1] and not m[2]: continue
        out.append(m)
    return out


def forgotten(cmds):
    """Valkey wakes nobody when a list or a sorted set takes the place of something of another kind (SORT ... STORE over a
    stream). Then a client waits for what is there already. Redis 8 serves it, and so do we."""
    return "valkey_version" in ABOUT and any(str(THEIRS.boss.call("TYPE", k)).strip("b'") == ("zset" if c[0][:2] == "BZ" else "list") for c in cmds if c[0][0] == "B" for k in c[1:] if isinstance(k, str) and k[0] in "lzx" and len(k) == 2)


def act(steps, at):
    for s in SIDES: s.fresh()
    p, behind, asked, queued, changing = [None] * CLIENTS, [], {}, {}, set()
    a = b = [(False, [])] * CLIENTS
    for n, (i, cmds) in enumerate(steps):
        at[0] = n
        # A client with more to do behind something it waits for: when it gets that, it runs on next to the others,
        # and nobody can say who comes first. So the others only do one thing at a time, and do not wait themselves.
        waits = [k for k in range(CLIENTS) if p[k] and "b" in p[k]["flags"]]
        behind = [k for k in behind if k in waits]
        if i in waits and (len(waits) > 1 or cmds[0][:2] == ["CLIENT", "KILL"] or ["QUIT"] in cmds): continue
        # Whoever is thrown out in a transaction is still there for the rest of it.
        if cmds[0][:2] == ["CLIENT", "KILL"] and p[i] and "x" in p[i]["flags"]: continue
        blocks = [j for j, c in enumerate(cmds) if c[0][0] == "B" and c[0] != "BCAST" or "BLOCK" in c]
        if behind and i not in behind:
            if blocks and cmds[0] != ["MULTI"]: continue
            if cmds[0] != ["MULTI"]: cmds = cmds[:1]
        if waits and blocks and cmds[0] != ["MULTI"]: cmds = cmds[:blocks[0] + 1]
        if i in waits or blocks and blocks[0] < len(cmds) - 1: behind.append(i)
        if blocks and i not in waits: asked[i] = cmds
        # Who changes that behind something it waits for, and those it has its notes sent to.
        queued = {k: v for k, v in queued.items() if k in behind}
        if i in waits and any(c[0] in ("HELLO", "RESET", "EXEC") or c[:2] == ["CLIENT", "TRACKING"] for c in cmds):
            queued[i] = queued.get(i, {i}) | {int(x[1:]) for c in cmds if c[:2] == ["CLIENT", "TRACKING"] for x in c if x[:1] == "@"}
        just, changing = changing, set().union(*queued.values())
        # Valkey keeps news for those who track by prefix until it has read all that came in. Whether a HELLO or QUIT right behind
        # the change counts for it already is up to the network: the same commands lead to one answer or the other.
        if any(c[0] in ("HELLO", "QUIT") for c in cmds[1:]) and any("BCAST" in c for _, v in steps[:n + 1] for c in v): changing.add(i)
        before = a, b
        # One that gives up by itself: wait until it has.
        short = 0.02 in cmds[0] and not (p[i] and "b" in p[i]["flags"])
        for s in SIDES:
            for e in s.ears: e.got = []
            s.put(i, cmds)
        end, naps = time.time() + 1.5, 0
        while True:
            for s in SIDES:
                for e in s.ears: e.listen()
            a, b = ([(e.gone, tidy(e.got)) for e in s.ears] for s in SIDES)
            p, q = OURS.state(), THEIRS.state()
            if [k for k in KNOWN if k in repr(b)]: return None
            quiet = not a[i][0] and not a[i][1] and p[i] and "b" not in p[i]["flags"]
            if a == b and p == q and not quiet and not (short and p[i] and "b" in p[i]["flags"]): break
            if time.time() > end:
                if p == q and not quiet and all(x[0] == y[0] and unsaid(x[1], u[1], k in changing | just) == unsaid(y[1], v[1], k in changing | just) for k, (x, y, u, v) in enumerate(zip(a, b, *before))): break
                if any("b" in q[k]["flags"] and ("b" not in p[k]["flags"] or len(a[k][1]) > len(b[k][1])) and forgotten(asked.get(k, [])) for k in range(CLIENTS) if p[k] and q[k]): return None
                # SWAPDB brings several keys at once. Which of them is looked at first is a matter of luck, with Valkey as well, and
                # with it who gets what, when somebody waits for more than one.
                if len(waits) > 1 and ["SWAPDB", 0, 1] in cmds and any(len({x for c in asked.get(k, []) for x in c[1:] if isinstance(x, str) and len(x) == 2 and x[0] in "lzx"}) > 1 for k in waits): return None
                why = [] if not quiet else ["client %d hears nothing, and does not wait for anything" % i]
                for k in range(CLIENTS):
                    if a[k] != b[k]:
                        at = next((j for j, (x, y) in enumerate(zip(a[k][1], b[k][1])) if x != y), min(len(a[k][1]), len(b[k][1])))
                        why.append("client %d got\n      ours   %r\n      theirs %r" % (k, *("%s%s%r" % ("(gone) " if g else "", "%d more, then " % at if at else "", m[at:]) for g, m in (a[k], b[k]))))
                    if p[k] != q[k]: why.append("client %d is\n      ours   %r\n      theirs %r" % (k, p[k], q[k]))
                return n, "\n    ".join(why)
            naps += 1
            if naps > 3: time.sleep(0.0002 * min(naps, 50))
        for k in range(CLIENTS):
            if a[k][0]:
                for s in SIDES: s.ears[k].close(); s.ears[k] = Ear(s.port)
    return None


def shorter(steps):
    """Leaves out all that is not needed to get there."""
    size = max(1, len(steps) // 2)
    tries = 0
    while tries < 300:
        i, less = 0, False
        while i < len(steps) and tries < 300:
            rest = steps[:i] + steps[i + size:]
            tries += 1
            bad = play(rest) if rest else None
            if bad: steps, less = rest[:bad[0] + 1], True
            else: i += size
        if size == 1 and not less: break
        size = max(1, size // 2)
    for i, (c, cmds) in enumerate(steps):
        for j in range(len(cmds)):
            if len(steps[i][1]) > 1:
                rest = steps[:i] + [(c, [x for y, x in enumerate(steps[i][1]) if y != min(j, len(steps[i][1]) - 1)])] + steps[i + 1:]
                if play(rest): steps = rest
    return steps


# ---- what they send ----

P = lambda *xs: R.choice(xs)
L = lambda: "l%d" % R.randint(0, 2)
Z = lambda: "z%d" % R.randint(0, 1)
X = lambda: "x%d" % R.randint(0, 1)
K = lambda: P(L, L, Z, X, lambda: "s0", lambda: "s1")()
CH = lambda: "c%d" % R.randint(0, 2)
PAT = lambda: P("c*", "c[01]", "*", "c?", "nothing*", "__key*__:*", "__keyevent@0__:lpush")
WHO = lambda: "@%d" % R.randrange(CLIENTS)
SOON = lambda: 0 if R.random() < 0.95 else 0.02
opt = lambda *a, p=0.5: list(a) if R.random() < p else []
some = lambda f, n=3: [f() for _ in range(R.randint(1, n))]
nth = [0]


def fresh_id():
    nth[0] += 1
    return "%d-%d" % (nth[0] // 3 + 1, nth[0] % 3 + 1)


WAITING = [
    lambda: ["BLPOP", *some(L), SOON()], lambda: ["BLPOP", *some(L), SOON()], lambda: ["BRPOP", *some(L), SOON()],
    lambda: ["BLMOVE", L(), L(), P("LEFT", "RIGHT"), P("LEFT", "RIGHT"), SOON()], lambda: ["BRPOPLPUSH", L(), L(), SOON()],
    lambda: (lambda k: ["BLMPOP", SOON(), len(k), *k, P("LEFT", "RIGHT"), *opt("COUNT", R.randint(1, 3))])(some(L)),
    lambda: [P("BZPOPMIN", "BZPOPMAX"), *some(Z, 2), SOON()], lambda: (lambda k: ["BZMPOP", SOON(), len(k), *k, P("MIN", "MAX"), *opt("COUNT", 2)])(some(Z, 2)),
    lambda: ["XREAD", *opt("COUNT", 2), "BLOCK", 0, "STREAMS", X(), P("$", "$", "1-1", "+")], lambda: ["XREAD", "BLOCK", 0, "STREAMS", "x0", "x1", "$", "$"],
    lambda: ["XREADGROUP", "GROUP", "g", P("a", "b"), *opt("COUNT", 1), "BLOCK", 0, *opt("NOACK", p=0.2), "STREAMS", X(), ">"],
    lambda: ["XREADGROUP", "GROUP", "g", "a", "BLOCK", 0, "STREAMS", "x0", "x1", ">", ">"],
]
GIVING = [
    lambda: [P("LPUSH", "RPUSH"), L(), *some(lambda: R.randint(0, 9))], lambda: [P("LPUSH", "RPUSH"), L(), *some(lambda: R.randint(0, 9))],
    lambda: ["ZADD", Z(), *opt(P("NX", "XX", "GT"), p=0.2), *[y for _ in range(R.randint(1, 3)) for y in (R.randint(0, 5), P("a", "b", "c"))]],
    lambda: ["XADD", X(), fresh_id(), "f", R.randint(0, 9)], lambda: ["XADD", X(), fresh_id(), "f", R.randint(0, 9)],
    lambda: ["XGROUP", "CREATE", X(), "g", P("$", "0"), "MKSTREAM"], lambda: ["XGROUP", "DESTROY", X(), "g"],
    lambda: ["RENAME", P(L, Z, X)(), P(L, Z, X)()], lambda: ["RENAMENX", L(), L()], lambda: ["COPY", P(L, Z, X)(), P(L, Z, X)(), *opt("REPLACE")],
    lambda: ["DEL", *some(K, 2)], lambda: ["UNLINK", K()], lambda: ["SET", K(), R.randint(0, 9)], lambda: ["LMOVE", L(), L(), P("LEFT", "RIGHT"), P("LEFT", "RIGHT")],
    lambda: ["LINSERT", L(), "BEFORE", 1, 7], lambda: ["SORT", L(), "STORE", L()], lambda: ["ZUNIONSTORE", Z(), 2, "z0", "z1"], lambda: ["ZRANGESTORE", Z(), Z(), 0, -1],
    lambda: ["EVAL", "redis.call('rpush', KEYS[1], 1, 2); redis.call('lpush', KEYS[2], 3); return redis.call('llen', KEYS[1])", 2, L(), L()],
    lambda: ["EVAL", "redis.call('rpush', KEYS[1], 1); redis.call('del', KEYS[1]); return 1", 1, L()],
    lambda: ["EVAL", "redis.call('publish', KEYS[1], 'x'); redis.call('set', KEYS[2], 1); return redis.call('get', KEYS[2])", 2, CH(), "s0"],
    lambda: ["SWAPDB", 0, 1], lambda: ["FLUSHDB"], lambda: ["MOVE", K(), P(0, 1)], lambda: ["INCR", P("s0", "s1")], lambda: ["APPEND", P("s0", "s1"), "x"],
    lambda: ["MSET", "s0", 1, "s1", 2], lambda: ["PEXPIREAT", K(), 1], lambda: ["LPOP", L()], lambda: ["LTRIM", L(), 1, 0], lambda: ["PERSIST", K()], lambda: ["EXPIRE", K(), 1000],
]
READING = [lambda: ["GET", P("s0", "s1")], lambda: ["GET", P("s0", "s1")], lambda: ["MGET", "s0", "s1", K()], lambda: ["LRANGE", L(), 0, -1], lambda: ["ZRANGE", Z(), 0, -1], lambda: ["EXISTS", K(), K()], lambda: ["TYPE", K()], lambda: ["XLEN", X()],
           lambda: ["STRLEN", "s0"], lambda: ["EVAL_RO", "return redis.call('get', KEYS[1])", 1, "s0"]]
TALKING = [
    lambda: ["SUBSCRIBE", *some(CH, 2)], lambda: ["PSUBSCRIBE", *some(PAT, 2)], lambda: ["SSUBSCRIBE", *some(CH, 1)], lambda: ["UNSUBSCRIBE", *opt(CH())], lambda: ["PUNSUBSCRIBE", *opt(PAT())], lambda: ["SUNSUBSCRIBE", *opt(CH())],
    lambda: ["PUBLISH", CH(), "hello"], lambda: ["PUBLISH", CH(), "hello"], lambda: ["PUBLISH", CH(), "hello"], lambda: ["SPUBLISH", CH(), "shard"], lambda: ["PUBSUB", "NUMSUB", "c0", "c1", "c2"], lambda: ["PUBSUB", "NUMPAT"], lambda: ["PUBSUB", "SHARDNUMSUB", "c0", "c1"],
    lambda: ["PING"], lambda: ["PING", "x"],
]
CACHING = [
    lambda: ["CLIENT", "TRACKING", "ON", *opt("REDIRECT", WHO(), p=0.3), *P([], [], ["OPTIN"], ["OPTOUT"], ["BCAST"], ["BCAST", "PREFIX", "s"], ["BCAST", "PREFIX", "l", "PREFIX", "s1"], ["PREFIX", "s"], ["OPTIN", "BCAST"]), ],
    lambda: ["CLIENT", "TRACKING", "ON"], lambda: ["CLIENT", "TRACKING", "OFF"], lambda: ["CLIENT", "CACHING", P("YES", "NO")], lambda: ["SUBSCRIBE", "__redis__:invalidate"],
]
SELF = [
    lambda: ["HELLO", P(2, 3, 3)], lambda: ["RESET"], lambda: ["SELECT", P(0, 0, 1)], lambda: ["CLIENT", "SETNAME", P("ann", "bob", "")], lambda: ["CLIENT", "UNBLOCK", WHO(), *P([], ["TIMEOUT"], ["ERROR"])], lambda: ["CLIENT", "UNBLOCK", WHO()],
    lambda: ["MULTI"], lambda: ["EXEC"], lambda: ["EXEC"], lambda: ["DISCARD"], lambda: ["WATCH", K()], lambda: ["UNWATCH"], lambda: ["CLIENT", "KILL", "ID", WHO()], lambda: ["QUIT"], lambda: ["NOSUCH"], lambda: ["GET"],
]


def command(mood):
    return R.choice(R.choices((WAITING, GIVING, READING, TALKING, CACHING, SELF), mood)[0])()


def story():
    """A few steps with a taste for something."""
    nth[0] = 0
    mood = P((5, 5, 1, 0, 0, 1), (3, 4, 1, 2, 0, 1), (0, 2, 0, 6, 0, 1), (0, 4, 4, 0.5, 3, 1), (2, 3, 2, 2, 2, 2), (4, 4, 0, 1, 1, 2))
    steps = [(i, [["HELLO", 3]]) for i in range(CLIENTS) if R.random() < 0.5]
    for _ in range(R.randint(10, 60)):
        cmds = [command(mood)]
        x = R.random()
        if x < 0.08: cmds = [["MULTI"], *[command(mood) for _ in range(R.randint(1, 4))], ["EXEC"]]
        elif x < 0.18: cmds += [command(mood) for _ in range(R.randint(1, 3))]
        i = R.randrange(CLIENTS)
        # Whoever is thrown out stays for a moment, as another thread sees to it.
        # News for those who track by prefix goes out a little later, to those who still do, or do by then.
        alone = [c for c in cmds if c[:2] in (["CLIENT", "KILL"], ["CLIENT", "TRACKING"], ["SUBSCRIBE", "__redis__:invalidate"]) or c in (["RESET"], ["UNSUBSCRIBE"]) or 0.02 in c]
        if alone: cmds = alone[:1]
        steps.append((i, cmds))
    return steps


def main():
    end, rounds, steps, seen = time.time() + SECONDS, 0, 0, 0
    while time.time() < end and seen < 6:
        s = story()
        bad = play(s)
        rounds += 1
        steps += len(s)
        if bad:
            seen += 1
            whole = s[:bad[0] + 1]
            s = shorter(whole)
            again = play(s)
            if not again: s, note = whole, ", but not every time"
            else: bad, note = again, ""
            print("--- seed %d, round %d%s" % (SEED, rounds, note))
            for i, cmds in s: print("    client %d: %s" % (i, "  |  ".join(" ".join(map(str, c)) for c in cmds)))
            print("    " + bad[1], flush=True)
    print("seed %d: %d clients, %d rounds, %d steps, %d kinds of difference" % (SEED, CLIENTS, rounds, steps, seen))
    sys.exit(seen > 0)


if __name__ == "__main__":
    main()
