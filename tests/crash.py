#!/usr/bin/env python3
"""Kills the server with SIGKILL while clients write, starts it again, and checks that nothing is lost that was
acknowledged or that somebody else has seen. Usage: crash.py path/to/bloodkv [rounds] [port]
MORE="--encryption no" has more arguments for the server; with BLOODKV_ENCRYPTION_KEY its files are encrypted."""
import os, random, shutil, socket, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from resp import Conn, Err

BIN = os.path.abspath(sys.argv[1])
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 6
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 7391
MORE = os.environ.get("MORE", "").split()


def slowly():
    """What makes the disk take its time in every other round: what is not on it yet is then easy to catch. Nothing without strace."""
    if not shutil.which("strace"): return []
    cmd = ["strace", "-D", "-f", "-qq", "-o", os.devnull, "-e", "trace=fsync,fdatasync", "-e", "inject=fsync,fdatasync:delay_exit=8000"]
    return cmd if subprocess.run([*cmd, "true"], capture_output=True).returncode == 0 else []


SLOWLY = slowly()


def start(d, fsync, within=()):
    p = subprocess.Popen([*within, BIN, "--port", str(PORT), "--dir", d, "--threads", "4", "--appendfsync", fsync, *MORE], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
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
            # A sample goes to a second key, too, which is in another shard most of the time.
            assert c.call("TS.ADD", f"s{i}", n, 1) == n
            acked[i] = n
    except (OSError, EOFError, ConnectionError):
        pass


def witness(i, seen, stop):
    """Looks at what the others write, each time another way."""
    c, k = Conn(PORT), i
    ways = [lambda j: c.call("GET", f"n{j}"), lambda j: c.call("MGET", "x", f"n{j}")[1], lambda j: c.call("EVAL", "return redis.call('GET', KEYS[1])", 1, f"n{j}"), lambda j: c.call("LINDEX", f"l{j}", -1)]
    try:
        while not stop.is_set():
            k += 1
            j = random.randrange(8)
            n = int(ways[k % 4](j) or 0)
            seen[i][j] = max(seen[i][j], n)
    except (OSError, EOFError, ConnectionError):
        pass


def steps():
    """What a clerk does with their table, one after the other: the statement, and what is then true of the table."""
    v, n = {}, 0
    while True:
        yield n, (len(v) * 50, sum(v) * 50, sum(v.values()) * 50)
        n += 1
        if n % 5 == 0: v = {k: x + (k % 2 == 0) for k, x in v.items()}
        elif n % 7 == 0: v = {k: x for k, x in v.items() if k >= n - 60}
        else: v[n] = n


def statement(i, n):
    if n % 5 == 0: return f"UPDATE t{i} SET v = v + 1 WHERE n % 2 = 0"
    if n % 7 == 0: return f"DELETE FROM t{i} WHERE n < {n - 60}"
    return f"INSERT INTO t{i} SELECT {n}, {n} FROM range(50)"


def clerk(i, base, acked, stop):
    """Changes a table of their own, and adds to one that all of them share."""
    c = Conn(PORT)
    n = base
    try:
        while not stop.is_set():
            n += 1
            for q in (statement(i, n), f"INSERT INTO everybody VALUES ({i}, {n})"):
                a = c.call("SQL", q)
                if isinstance(a, Err): raise AssertionError(f"{q}: {a}")
            acked[i] = n
    except (OSError, EOFError, ConnectionError):
        pass


def row(c, q): return [tuple(int(x or 0) for x in r) for r in c.call("SQL", q)[5]]


def tables(c, mode, r, done):
    """How many tables are not what they were made to be. `done` is what each clerk was told is there, and gets what is there."""
    bad = 0
    for i in range(len(done)):
        have, all = row(c, f"SELECT count(*), sum(n), sum(v) FROM t{i}")[0], row(c, f"SELECT count(*), max(n) FROM everybody WHERE c = {i}")[0]
        found = -1
        for n, want in steps():
            if want == have and n >= found: found = n
            if n > done[i]: break
        if found < 0 or all[0] != all[1] or not all[1] in (found, found - 1) or (mode == "always" and found < done[i]):
            print(f"{mode} round {r}: table {i} had {done[i]} changes, found {found}: {have}, and {all} in the shared one"); bad += 1
        if all[1] < found: c.call("SQL", f"INSERT INTO everybody VALUES ({i}, {found})")
        done[i] = max(found, 0)
    return bad


def names(c, mode, r, known):
    """How many ids do not mean the change they meant. `known` has what some counters were right after one, and gets more."""
    bad = 0
    for i in range(8):
        now, ids = int(c.call("GET", f"n{i}") or 0), [x for x, _ in c.call("HISTORY", f"n{i}", "COUNT", 200, "WITHIDS")]
        if len(set(ids)) != len(ids): print(f"{mode} round {r}: two changes of counter {i} have the same id"); bad += 1
        for j in random.sample(range(len(ids)), min(len(ids), 2)): known[i, ids[j]] = b"%d" % (now - j)
    for (i, x), n in known.items():
        got = c.call("ASOF", x, "GET", f"n{i}")
        if got != n: print(f"{mode} round {r}: counter {i} was {n} after {x}, and not {got}"); bad += 1
    return bad


def main():
    bad = 0
    for mode in ("always", "everysec"):
        d = tempfile.mkdtemp(prefix="crash-")
        acked, seen, looks, done, known = [0] * 8, [[0] * 8 for _ in range(3)], 0, [0] * 2, {}
        for r in range(ROUNDS):
            p = start(d, mode, SLOWLY if r % 2 else [])
            c = Conn(PORT)
            if r == 0:
                for i in range(8): c.call("TS.CREATE", f"s{i}"); c.call("TS.CREATE", f"s{i}:sum"); c.call("TS.CREATERULE", f"s{i}", f"s{i}:sum", "AGGREGATION", "sum", 3)
                for q in ["CREATE TABLE everybody (c INT, n INT)"] + [f"CREATE TABLE t{i} (n INT, v INT)" for i in range(len(done))]: c.call("SQL", q)
            bad += tables(c, mode, r, done) + names(c, mode, r, known)
            for i in range(8):
                n = int(c.call("GET", f"n{i}") or 0)
                a, b = int(c.call("GET", f"a{i}") or 0), int(c.call("GET", f"b{i}") or 0)
                l = [int(x) for x in c.call("LRANGE", f"l{i}", 0, -1)]
                # What was acknowledged must be there. Without a power cut that holds for both modes, but
                # everysec hands the log to the system a few milliseconds after the reply.
                if mode == "always" and n < acked[i]:
                    print(f"{mode} round {r}: client {i} had {acked[i]}, found {n}"); bad += 1
                most = max(s[i] for s in seen)
                looks += most > acked[i]
                if mode == "always" and n < most:
                    print(f"{mode} round {r}: somebody has seen {most} of client {i}, found {n}"); bad += 1
                if a != b or l != list(range(1, len(l) + 1)) or not (len(l) in (n, n - 1)) or not a in (n, n - 1):
                    print(f"{mode} round {r}: torn state {n} {a} {b} {l[-3:]}"); bad += 1
                t, sums = [x[0] for x in c.call("TS.RANGE", f"s{i}", "-", "+")], c.call("TS.RANGE", f"s{i}:sum", "-", "+", "LATEST")
                if t != list(range(1, len(t) + 1)) or not len(t) in (n, n - 1) or sums != c.call("TS.RANGE", f"s{i}", "-", "+", "AGGREGATION", "sum", 3):
                    print(f"{mode} round {r}: torn series {n} {t[-3:]} {sums[-3:]}"); bad += 1
                for _ in range(n - len(l)): c.call("RPUSH", f"l{i}", len(l) + 1)
                for _ in range(n - len(t)): c.call("TS.ADD", f"s{i}", len(t) + 1, 1)
                acked[i] = n
                for s in seen: s[i] = n
            if r % 2: c.call("BGSAVE")
            stop = threading.Event()
            # A thread that writes itself waits for the disk anyway. So there are rounds with two writers, and most only look.
            ts = [threading.Thread(target=client, args=(i, acked[i], acked, stop)) for i in (range(8) if r % 2 == 0 else [r // 2 % 8, (r // 2 + 1) % 8])]
            ts += [threading.Thread(target=witness, args=(i, seen, stop)) for i in range(3)]
            ts += [threading.Thread(target=clerk, args=(i, done[i], done, stop)) for i in range(len(done))]
            for t in ts: t.start()
            time.sleep(0.2 + random.random() * 0.5)
            p.kill()
            p.wait()
            stop.set()
            for t in ts: t.join()
        print(f"{mode}: {ROUNDS} kills, {sum(acked)} rounds of writes, {sum(done)} changes of tables, {looks} times somebody saw more than was acknowledged, {bad} problems")
    sys.exit(1 if bad else 0)


main()
