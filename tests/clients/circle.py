#!/usr/bin/env python3
"""Three primaries and three replicas that share the data, for clients to try. Slots move between them until `still` lies
in the folder; then `stopped` appears there. Leaves when told to. circle.py path/to/bloodkv folder"""
import os, signal, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from fleet import Member, form, owners, slot, until

binary, folder = sys.argv[1:]
ms = [Member(binary) for _ in range(6)]
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))


def put(name, text):
    with open(os.path.join(folder, name + ".new"), "w") as f: f.write(text)
    os.rename(os.path.join(folder, name + ".new"), os.path.join(folder, name))


def move(j):
    by = {m.port: m for m in ms}
    a = by[owners(ms[0])[j]]
    b = ms[(ms.index(a) + 1) % 3]
    ok = lambda r: r == "OK" or sys.exit("a slot could not be moved: %r" % r)
    ok(b.call("CLUSTER", "SETSLOT", j, "IMPORTING", a.id())); ok(a.call("CLUSTER", "SETSLOT", j, "MIGRATING", b.id()))
    time.sleep(0.01)
    while keys := a.call("CLUSTER", "GETKEYSINSLOT", j, 10):
        r = a.call("MIGRATE", "127.0.0.1", b.port, "", 0, 5000, "KEYS", *keys)
        r == "NOKEY" or ok(r)
    for m in (b, a, *(m for m in ms[:3] if m not in (a, b))): ok(m.call("CLUSTER", "SETSLOT", j, "NODE", b.id()))


try:
    for m in ms: m.start(); put("%d.pid" % m.port, str(m.p.pid))
    form(ms[:3], ms[3:])
    # A replica is only shown to clients once the others know that it has the data.
    until("all are shown", 10, lambda: all(len(r) == 4 for m in ms for r in m.call("CLUSTER", "SLOTS")), ms)
    put("nodes", ",".join(str(m.port) for m in ms))
    n = 0
    while not os.path.exists(os.path.join(folder, "still")): move(slot("c%d" % (n % 20))); n += 1
    put("stopped", str(n))
    while True: time.sleep(1)
finally:
    for m in ms: m.close()
