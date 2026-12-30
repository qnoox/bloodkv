#!/usr/bin/env python3
"""Waits until a replica holds the same as its primary, and says which keys differ if it never does.
Usage: same.py PRIMARY REPLICA [seconds]"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from resp import Conn, Err

a, b = Conn(int(sys.argv[1]), timeout=60), Conn(int(sys.argv[2]), timeout=60)
end = time.time() + (float(sys.argv[3]) if len(sys.argv) > 3 else 30)


def spaces(c):
    return {int(l[2:].split(":")[0]) for l in c.call("INFO", "keyspace").decode().splitlines() if l.startswith("db")}


if isinstance(a.call("DEBUG", "DIGEST"), Err): sys.exit("both have to run with --enable-debug-command yes")
while a.call("DEBUG", "DIGEST") != b.call("DEBUG", "DIGEST"):
    if time.time() > end:
        break
    time.sleep(0.05)
else:
    print("the replica holds the same, up to frame %d" % b.call("ROLE")[4])
    sys.exit(0)

n = 0
for db in sorted(spaces(a) | spaces(b)):
    a.call("SELECT", db); b.call("SELECT", db)
    for k in sorted(set(a.call("KEYS", "*")) | set(b.call("KEYS", "*"))):
        if a.call("DEBUG", "DIGEST-VALUE", k) != b.call("DEBUG", "DIGEST-VALUE", k) or a.call("PEXPIRETIME", k) != b.call("PEXPIRETIME", k):
            n += 1
            if n <= 10:
                print("db %d key %r: %s, %s\n  primary %r\n  replica %r" % (db, k, a.call("TYPE", k), b.call("TYPE", k), a.call("DUMP", k), b.call("DUMP", k)))
                if a.call("TYPE", k) == b.call("TYPE", k) == "stream":
                    print("  primary %r\n  replica %r" % tuple(c.call("XINFO", "STREAM", k, "FULL")[-1] for c in (a, b)))
print("%d keys differ; ROLE says %s and %s" % (n, a.call("ROLE"), b.call("ROLE")))
sys.exit(1)
