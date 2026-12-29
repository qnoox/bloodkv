#!/usr/bin/env python3
"""Uses BloodKV the way people do, so that the compiler can see which code runs all the time and which hardly ever.

    tools/train.py path/to/bloodkv FOLDER

`make tuned` builds a program that counts, runs this with it, and builds the real one with FOLDER/bloodkv.profdata.
"""
import json, os, random, shutil, signal, socket, subprocess, sys, tempfile, threading, time, urllib.request

BIN = os.path.realpath(sys.argv[1])
PROFDATA = os.environ.get("PROFDATA", "llvm-profdata")
R = random.Random(1)
SECONDS = 1.2        # for each kind of work
WORDS = "the of a red green blue shoe shoes running runner lamp garden house water light old new fast slow".split()


def pack(*args):
    args = [a if isinstance(a, bytes) else str(a).encode() for a in args]
    return b"*%d\r\n" % len(args) + b"".join(b"$%d\r\n%s\r\n" % (len(a), a) for a in args)


class Conn:
    def __init__(self, port):
        self.s = socket.create_connection(("127.0.0.1", port)); self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.f = self.s.makefile("rb")

    def read(self):
        l = self.f.readline(); t, r = l[:1], l[1:-2]
        if t in b"+-:_,#(": return r
        if t in b"$=": return None if r == b"-1" else self.f.read(int(r) + 2)[:-2]
        return [self.read() for _ in range(int(r) * (2 if t == b"%" else 1))] if r != b"-1" else None

    def many(self, cmds):
        self.s.sendall(b"".join(pack(*c) for c in cmds)); return [self.read() for _ in cmds]

    def call(self, *cmd): return self.many([cmd])[0]


def work(port, make, batch, seconds=SECONDS, conns=4):
    """Sends what `make` makes, `batch` at a time, on several connections."""
    ready = [b"".join(pack(*make()) for _ in range(batch)) for _ in range(200)]
    def one():
        c = Conn(port); end = time.time() + seconds; i = R.randrange(200)
        while time.time() < end:
            i = (i + 1) % 200; c.s.sendall(ready[i])
            for _ in range(batch): c.read()
    ts = [threading.Thread(target=one) for _ in range(conns)]
    for t in ts: t.start()
    for t in ts: t.join()


def key(kind, n=20000): return "%s:%d" % (kind, R.randrange(n))
def text(n=6): return " ".join(R.choices(WORDS, k=n))
def doc(): return json.dumps({"name": text(2), "price": R.randrange(9999) / 100, "tags": R.sample(WORDS, 3), "stock": {"here": R.randrange(9), "there": None}})


SIMPLE = [
    lambda: ("GET", key("key")), lambda: ("SET", key("key"), "x" * 32), lambda: ("INCR", key("n")), lambda: ("HSET", key("hash"), "f%d" % R.randrange(20), "y" * 16),
    lambda: ("LPUSH", key("list"), "z" * 16), lambda: ("ZADD", key("zset", 200), R.random() * 1000, "m%d" % R.randrange(500)), lambda: ("SADD", key("set", 500), R.randrange(1000)),
    lambda: ("MGET", *(key("key") for _ in range(10))), lambda: ("MSET", *(x for _ in range(10) for x in (key("key"), "v" * 16))),
    lambda: ("EVAL", "return redis.call('incr', KEYS[1])", 1, key("n")),
]
MIXED = [
    lambda: ("HGETALL", key("hash")), lambda: ("HGET", key("hash"), "f3"), lambda: ("HINCRBY", key("hash"), "n", 1), lambda: ("LRANGE", key("list"), 0, 20), lambda: ("RPOP", key("list")),
    lambda: ("ZRANGE", key("zset", 200), 0, 20, "WITHSCORES"), lambda: ("ZRANGEBYSCORE", key("zset", 200), 100, 300, "LIMIT", 0, 10), lambda: ("ZRANK", key("zset", 200), "m7"),
    lambda: ("ZINCRBY", key("zset", 200), 1, "m%d" % R.randrange(500)), lambda: ("SISMEMBER", key("set", 500), R.randrange(1000)), lambda: ("SINTER", key("set", 500), key("set", 500)),
    lambda: ("SET", key("key"), "x" * R.choice((3, 50, 700)), "EX", 100), lambda: ("DEL", key("key")), lambda: ("EXPIRE", key("key"), 50), lambda: ("TTL", key("key")), lambda: ("EXISTS", key("key")),
    lambda: ("APPEND", key("text"), "more"), lambda: ("SETBIT", key("bits", 50), R.randrange(9999), 1), lambda: ("PFADD", key("pf", 50), R.random()), lambda: ("XADD", key("stream", 50), "*", "k", text()),
    lambda: ("XREAD", "COUNT", 5, "STREAMS", key("stream", 50), 0), lambda: ("PUBLISH", "news", text()), lambda: ("SCAN", 0, "COUNT", 50), lambda: ("GEOADD", "places", R.random() * 90, R.random() * 80, R.randrange(999)),
    lambda: ("JSON.SET", key("doc", 2000), "$", doc()), lambda: ("JSON.GET", key("doc", 2000), "$.tags[0]"), lambda: ("QPUSH", "jobs", text()), lambda: ("QPOP", "jobs"), lambda: ("THROTTLE", key("user"), 10, 60),
    lambda: ("FT.SEARCH", "docs", "%s @price:[10 50]" % R.choice(WORDS), "LIMIT", 0, 5), lambda: ("HSET", key("shop", 3000), "name", text(4), "price", R.randrange(100)), lambda: ("TYPE", key("key")),
    lambda: ("VADD", "vec", "VALUES", 8, *("%.3f" % R.random() for _ in range(8)), R.randrange(500)), lambda: ("VSIM", "vec", "VALUES", 8, *("%.3f" % R.random() for _ in range(8)), "COUNT", 5),
]
SCRIPTS = [
    "local s = 0 for i = 1, 300 do s = s + i % 7 end return s",
    "local v = redis.call('hgetall', KEYS[1]) local t = {} for i = 1, #v, 2 do t[v[i]] = v[i + 1] end return cjson.encode(t)",
    "local n = tonumber(redis.call('get', KEYS[1]) or '0') if n > 5 then redis.call('set', KEYS[1], 0) return 'back' end redis.call('incr', KEYS[1]) return tostring(n) .. '!'",
    "local t = {} for w in string.gmatch(ARGV[1], '%a+') do t[#t + 1] = string.upper(w) end table.sort(t) return table.concat(t, ' ')",
]
def server(d, notes, do):
    """Starts a server that counts into the file `notes`, and has it work."""
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    p = subprocess.Popen([BIN, "--port", str(port), "--dir", d + "/data", "--threads", "3"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, "LLVM_PROFILE_FILE": notes})
    try:
        for _ in range(600):
            try: c = Conn(port); break
            except OSError: time.sleep(0.05)
        do(port, c)
    finally:
        p.send_signal(signal.SIGTERM); code = p.wait(120)
    if code != 0: sys.exit("the server ended with %d" % code)


def keys(port, c):
    c.call("FT.CREATE", "docs", "ON", "HASH", "PREFIX", 1, "shop:", "SCHEMA", "name", "TEXT", "price", "NUMERIC", "SORTABLE")
    for f in SIMPLE: work(port, f, 32); work(port, f, 1, SECONDS / 2, 8)
    work(port, lambda: R.choice(MIXED)(), 16, 6); work(port, lambda: R.choice(SIMPLE + MIXED)(), 1, 3, 12)
    for x in SCRIPTS: work(port, lambda: ("EVAL", x, 1, key("hash") if "hgetall" in x else key("n"), text(12)), 8)
    c.many([("MULTI",), *(R.choice(SIMPLE)() for _ in range(9)), ("EXEC",)]); c.call("BGSAVE")
    for _ in range(200): urllib.request.urlopen("http://127.0.0.1:%d/get/%s" % (port, key("key"))).read()
    c.call("DEBUG", "RELOAD"); c.call("INFO")


def often(notes):
    """Only what ran often. The compiler makes small what it is told hardly runs, and that can be three times slower. So it is not told
    about what is missing in this training, like SQL and rare commands: all of that is built as always."""
    head, *all = notes.split("\n\n")
    first, name = head.split("\n:ir\n"); all.insert(0, name)
    most = []
    for x in all:
        l = [y for y in x.split("\n") if y and y[0] != "#"]
        most.append(max(map(int, l[3:3 + int(l[2])]), default=0) if len(l) > 3 else 0)
    keep = [x for x, m in zip(all, most) if m > max(most) / 100000]
    print("%d of %d functions run often" % (len(keep), len(all)))
    return first + "\n:ir\n" + "\n\n".join(keep) + "\n"


def main():
    out = os.path.realpath(sys.argv[2]); os.makedirs(out, exist_ok=True)
    d = tempfile.mkdtemp(prefix="bloodkv-train-")
    try: server(d, out + "/keys.profraw", keys)
    finally: shutil.rmtree(d, ignore_errors=True)
    subprocess.run([PROFDATA, "merge", "--text", "-o", out + "/all.txt", out + "/keys.profraw"], check=True)
    with open(out + "/all.txt") as f, open(out + "/often.txt", "w") as g: g.write(often(f.read()))
    subprocess.run([PROFDATA, "merge", "-o", out + "/bloodkv.profdata", out + "/often.txt"], check=True)


main()
