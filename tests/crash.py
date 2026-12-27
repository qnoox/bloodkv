#!/usr/bin/env python3
"""Kills the server with SIGKILL while clients write, starts it again, and checks that nothing that was
acknowledged is lost. Usage: crash.py path/to/bloodkv [rounds] [port]"""
import os, random, signal, socket, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from resp import Conn

BIN = os.path.abspath(sys.argv[1])
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 6
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 7391


def start(d, fsync):
    p = subprocess.Popen([BIN, "--port", str(PORT), "--dir", d, "--threads", "2", "--appendfsync", fsync], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for _ in range(400):
        try:
            socket.create_connection(("127.0.0.1", PORT), 1).close()
            return p
        except OSError:
            if p.poll() is not None:
                sys.exit("did not start: " + p.stdout.read())
            time.sleep(0.01)
    sys.exit("did not start")


def client(i, base, acked, stop):
    c = Conn(PORT)
    n = base
    try:
        while not stop.is_set():
            n += 1
            # One command that touches many shards, one counter, one list, in a transaction half of the time.
            if n % 2:
                c.call("MULTI"); c.call("INCR", f"n{i}"); c.call("RPUSH", f"l{i}", n); c.call("MSET", f"a{i}", n, f"b{i}", n)
                r = c.call("EXEC")
                assert r[0] == n, r
            else:
                assert c.call("INCR", f"n{i}") == n
                c.call("RPUSH", f"l{i}", n); c.call("MSET", f"a{i}", n, f"b{i}", n)
            acked[i] = n
    except (OSError, EOFError, ConnectionError):
        pass


def main():
    bad = 0
    for mode in ("always", "everysec"):
        d = tempfile.mkdtemp(prefix="crash-")
        acked = [0] * 8
        for r in range(ROUNDS):
            p = start(d, mode)
            c = Conn(PORT)
            for i in range(8):
                n = int(c.call("GET", f"n{i}") or 0)
                a, b = int(c.call("GET", f"a{i}") or 0), int(c.call("GET", f"b{i}") or 0)
                l = [int(x) for x in c.call("LRANGE", f"l{i}", 0, -1)]
                # What was acknowledged must be there. Without a power cut that holds for both modes, but
                # everysec hands the log to the system a few milliseconds after the reply.
                if mode == "always" and n < acked[i]:
                    print(f"{mode} round {r}: client {i} had {acked[i]}, found {n}"); bad += 1
                if a != b or l != list(range(1, len(l) + 1)) or not (len(l) in (n, n - 1)) or not a in (n, n - 1):
                    print(f"{mode} round {r}: torn state {n} {a} {b} {l[-3:]}"); bad += 1
                for _ in range(n - len(l)): c.call("RPUSH", f"l{i}", len(l) + 1)
                acked[i] = n
            if r % 2: c.call("BGSAVE")
            stop = threading.Event()
            ts = [threading.Thread(target=client, args=(i, acked[i], acked, stop)) for i in range(8)]
            for t in ts: t.start()
            time.sleep(0.2 + random.random() * 0.5)
            p.send_signal(signal.SIGKILL)
            p.wait()
            stop.set()
            for t in ts: t.join()
        print(f"{mode}: {ROUNDS} kills, {sum(acked)} rounds of writes, {bad} problems")
    sys.exit(1 if bad else 0)


main()
