"""Files that somebody or something has ruined. Whatever it is, the server either has everything and says nothing,
or has lost the last few moments and says so, or does not start and says which file it is about."""
import os, random, re, shutil, struct, subprocess, tempfile  # noqa
import rig
from rig import *

SEED, CASES = int(os.environ.get("SEED", 1)), int(os.environ.get("CASES", 120))
TABLE = []
for i in range(256):
    for _ in range(8): i = i >> 1 ^ (0x82F63B78 if i & 1 else 0)
    TABLE.append(i)


def crc32c(d):
    x = 0xFFFFFFFF
    for b in d: x = x >> 8 ^ TABLE[(x ^ b) & 255]
    return x ^ 0xFFFFFFFF


def step(c, i):
    c.call("MULTI")
    for cmd in (["SET", "n", i], ["RPUSH", "l", i], ["LTRIM", "l", -20, -1], ["SET", "k%d" % (i % 40), "v%d" % i * (i % 7 + 1)], ["HSET", "h", i % 30, i], ["ZADD", "z", i, i % 25]): c.call(*cmd)
    c.call("EXEC")


def check_all(c, top):
    """That everything there is belongs to one moment, and which."""
    n = int(c.call("GET", "n") or 0)
    assert 0 <= n <= top, n
    eq(c.call("LRANGE", "l", 0, -1), [b"%d" % i for i in range(max(1, n - 19), n + 1)])
    last = lambda of, j: next((i for i in range(n, max(0, n - of), -1) if i % of == j), None)  # noqa: E731
    for j in range(40): i = last(40, j); eq(c.call("GET", "k%d" % j), i and b"v%d" % i * (i % 7 + 1))
    eq(dict(zip(*[iter(c.call("HGETALL", "h"))] * 2)), {b"%d" % j: b"%d" % last(30, j) for j in range(30) if last(30, j)})
    eq(c.call("ZRANGE", "z", 0, -1), [b"%d" % (i % 25) for i in range(max(1, n - 24), n + 1)])
    return n


def stretch(folder):
    """Makes it look as if a second had gone by between any two changes."""
    names, us = [f for f in sorted(os.listdir(folder), key=lambda f: (f[-16:], f[0] != "s")) if f.startswith(("log-", "snap-"))], None
    frames = {}
    for f in names:
        d, at = bytearray(open(os.path.join(folder, f), "rb").read()), 0
        while at < len(d):
            size, epoch, when = struct.unpack_from("<QQQ", d, at + 8)
            us = us or when - 10**12
            struct.pack_into("<Q", d, at + 24, us + epoch * 10**6)
            struct.pack_into("<I", d, at + 4, crc32c(d[at + 8:at + 32 + size]))
            frames.setdefault(f, []).append((at, epoch))
            at += 32 + size
        open(os.path.join(folder, f), "wb").write(d)
    return frames


def evidence(folder, snaps):
    """How far the changes go that a careful reader can still know of, from what is left: the number of the last frame.
    A log that ends between two frames, or a pair of files that is gone, leaves nothing to notice."""
    cuts, top = {s + i + 1 for i, s in enumerate(sorted(snaps))}, 0
    for f in os.listdir(folder):
        if not f.startswith(("log-", "snap-")): continue
        top = max(top, int(f[-16:], 16) - 2)
        d = open(os.path.join(folder, f), "rb").read()
        for m in re.finditer(b"BKF1", d):
            at = m.start()
            if at + 32 > len(d): continue
            size, epoch = struct.unpack_from("<QQ", d, at + 8)
            if at + 32 + size <= len(d) and crc32c(d[at + 8:at + 32 + size]) == struct.unpack_from("<I", d, at + 4)[0]: top = max(top, epoch - (epoch in cuts))
    return top


def folder_of(top, snaps, slow):
    """A folder with a few snapshots and all of the log."""
    s = Server("--appendfsync", "always", "--history-hours", "1000"); c = s.conn()
    for i in range(1, top + 1):
        step(c, i)
        if i in snaps: eq(c.call("SAVE"), "OK")
    s.kill()
    for f in os.listdir(s.dir):
        if not f.startswith(("log-", "snap-")): os.remove(os.path.join(s.dir, f))
    return s.dir, stretch(s.dir) if slow else {}


def ruin(rnd, folder):
    """Does something to one or two files, and says what."""
    done = []
    for _ in range(rnd.choice([1, 1, 1, 2])):
        name = rnd.choice(sorted(os.listdir(folder))); p = os.path.join(folder, name)
        d = bytearray(open(p, "rb").read()); size = len(d)
        how = rnd.choice(["flip", "flip", "zero", "cut", "gone", "empty", "more", "lost piece", "twice"])
        at = rnd.randrange(size) if size else 0
        if rnd.random() < 0.3: at = max(0, size - 1 - rnd.randrange(400))
        if how == "flip" and size: d[at] ^= 1 << rnd.randrange(8)
        elif how == "zero": n = min(rnd.choice([1, 8, 512, 4096]), size - at); d[at:at + n] = bytes(n)
        elif how == "cut": del d[at:]
        elif how == "empty": d = b""
        elif how == "more": d += rnd.choice([bytes(100), os.urandom(50), d[:200]])
        elif how == "lost piece": del d[at:at + rnd.randrange(1, 2000)]
        elif how == "twice": d[at:at] = d[max(0, at - 300):at]
        if how == "gone": os.remove(p)
        else: open(p, "wb").write(d)
        done.append((how, name, at, size))
    return done


def try_all(top, snaps, slow):
    rnd = random.Random(SEED * 2 + slow); base, frames = folder_of(top, snaps, slow); seen = {}
    for case in range(CASES):
        folder = tempfile.mkdtemp(prefix="bloodkv-test-"); shutil.rmtree(folder); shutil.copytree(base, folder)
        what = ruin(rnd, folder); known = evidence(folder, snaps)
        told = subprocess.run([BIN, "check", folder], capture_output=True, text=True, timeout=30)
        s = Server("--appendfsync", "always", dir=folder, start=False)
        try:
            try: s.start(); up = True
            except RuntimeError: up = False
            said = s.output()
            if up:
                c = s.conn(); n = check_all(c, top)
                step(c, n + 1); eq(check_all(c, n + 1), n + 1)
                if known > n + sum(x < n for x in snaps):
                    assert re.search(r"log-[0-9a-f]{16}|snap-[0-9a-f]{16}|bytes", said), "%d of %d are there, and it says nothing: %s" % (n, top, said)
                    if slow and "missing" not in said: assert n >= top - 12, "%d of %d, although it is long ago" % (n, top)
                s.kill(); s.start(); eq(check_all(s.conn(), n + 1), n + 1); s.stop()
            else:
                n = -1
                assert re.search(r"log-[0-9a-f]{16}|snap-[0-9a-f]{16}|oldest files|no snapshot", said), "it does not say where: " + said
                assert told.returncode == 1, "and `check` finds nothing: " + told.stdout
            kind = "refused" if n < 0 else "whole" if n == top else "shorter"
            seen[kind] = seen.get(kind, 0) + 1
        except Exception:
            print("case %d (%s): %r\nsaid: %s\ncheck: %s" % (case, "slow" if slow else "fast", what, s.output()[-1500:], told.stdout + told.stderr)); raise
        finally:
            if s.p.poll() is None: s.kill()
        shutil.rmtree(folder)
    print("      %r" % seen)
    assert seen.get("refused") and seen.get("whole") and seen.get("shorter"), seen


def test_ruined_right_away(): try_all(300, (60, 150, 151, 240), False)
def test_ruined_long_ago(): try_all(120, (30, 70, 100), True)


if __name__ == "__main__":
    rig.main(globals())
