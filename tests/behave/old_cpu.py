#!/usr/bin/env python3
"""What `make` builds runs on every 64-bit processor, however old. QEMU plays the old ones, and refuses instructions
that they did not have."""
import os, platform, shutil, signal, struct
import rig
from rig import Server, eq, main

ARM = platform.machine() in ("aarch64", "arm64")
QEMU = shutil.which("qemu-aarch64" if ARM else "qemu-x86_64")
CPUS = ["cortex-a53", "cortex-a72"] if ARM else ["qemu64", "kvm64", "core2duo", "Nehalem"]


def work(c):
    """A bit of everything that tends to be written with the newest instructions. The replies."""
    text = bytes(range(256)) * 300
    vector = lambda i: struct.pack("<24f", *(((i * 31 + j * 17) % 100) / 50 - 1 for j in range(24)))
    cmds = [("set", "a", text), ("bitcount", "a"), ("bitpos", "a", 1), ("bitop", "not", "b", "a"), ("get", "b"), ("incrbyfloat", "f", "1.5"),
            ("hset", "h", *range(40)), ("hgetall", "h"), ("zadd", "z", *range(80)), ("zrange", "z", 0, -1, "withscores"), ("sadd", "s", *range(700)), ("scard", "s"),
            ("rpush", "l", *range(300)), ("lpos", "l", 250), ("pfadd", "p", *range(3000)), ("pfcount", "p"), ("geoadd", "g", 13.36, 38.11, "here"), ("geohash", "g", "here"),
            ("json.set", "j", "$", '{"a":[1,2.5,{"b":"\\u00e9 and more of it, so that it is long"}],"c":null}'), ("json.get", "j", "$..b"),
            ("eval", "return {redis.sha1hex('x'), string.rep('ab', 3), 7 % 4}", 0), ("setrange", "r", 5000, "x"), ("dump", "a"), ("xadd", "x", "1-1", "k", "v"), ("xrange", "x", "-", "+")]
    for form in ("q8", "noquant", "bin"):
        cmds += [("vadd", "v" + form, "fp32", vector(i), "e%d" % i, form) for i in range(60)] + [("vsim", "v" + form, "fp32", vector(7), "count", 5)]
    return c.many(cmds)


def test_old_processors():
    kind = os.path.join(os.path.dirname(rig.BIN), "cpu")
    if not QEMU: return print("left out: no %s" % ("qemu-aarch64" if ARM else "qemu-x86_64"))
    if platform.system() != "Linux" or (os.path.exists(kind) and open(kind).read().strip() not in ("x86-64", "generic")): return print("left out: not built for every processor")
    with Server() as s: want = work(s.client())
    for cpu in CPUS:
        s = Server("--threads", "2", "--requirepass", "secret", within=[QEMU, "-cpu", cpu])
        c = s.client("secret")
        eq(work(c), want)
        eq(c.call("waitaof", 1, 0, 5000)[0], 1)
        s.kill()  # checksums, too, have a fast way and a slow one
        s.start()
        c = s.client("secret")
        eq(c.call("json.get", "j", "$..b"), want[19])
        eq(c.call("bgsave"), "Background saving started")
        eq(s.stop(), 0)


if __name__ == "__main__": main(globals())
