#!/usr/bin/env python3
"""Servers started with --sentinel: they watch over a primary and its replicas, and replace a primary that is gone."""
import os, shutil, signal, subprocess, threading, time
import rig
from rig import BIN, Conn, Err, Server, eq, fails, freeze, main, until
from copies import DEBUG, info, same
from full_disk import Disk, can_have_disks

LOCAL = "127.0.0.1"


class Sentinel(Server):
    """`Sentinel(primary's port, quorum)`: finds out by itself about the replicas and the other Sentinels."""

    def __init__(self, at, quorum=2, *args, name="mine", down=700, late=5000, lines=(), top=(), word=None, **more):
        super().__init__("--sentinel", *args, start=False, **more)
        self.name, self.word = name, word
        self.file = os.path.join(self.dir, "sentinel.conf")
        text = [*top, "sentinel monitor %s %s %s %d" % (name, LOCAL, at, quorum), "sentinel down-after-milliseconds %s %d" % (name, down), "sentinel failover-timeout %s %d" % (name, late), *lines]
        with open(self.file, "w") as f:
            f.write("\n".join(text) + "\n")
        self.conf = [self.file]
        self.start()

    def text(self):
        return open(self.file).read()

    def ask(self, *words):
        with self.client(self.word) as c:
            return c.call("SENTINEL", *words)

    def where(self):
        return int(self.ask("GET-PRIMARY-ADDR-BY-NAME", self.name)[1])

    def view(self):
        return table(self.ask("PRIMARY", self.name))


def table(v):
    assert not isinstance(v, Err), v
    return {v[i].decode(): v[i + 1].decode() for i in range(0, len(v), 2)}


def close(*all):
    for s in all:
        s.p.send_signal(signal.SIGCONT)
        if s.p.poll() is None:
            eq(s.stop(), 0)


def group(n=3, sentinels=3, node=(), **more):
    """Servers of which the first is the primary, and Sentinels that all know each other."""
    nodes = [Server(*DEBUG, *node) for _ in range(n)]
    for x in nodes[1:]:
        eq(x.conn().call("REPLICAOF", LOCAL, nodes[0].port), "OK")
    guards = [Sentinel(nodes[0].port, sentinels // 2 + 1, **more) for _ in range(sentinels)]
    settle(nodes, guards)
    return nodes, guards


def quick(guards):
    """They look and talk more often than usual, so that a test takes less long."""
    for g in guards:
        eq(g.ask("DEBUG", "INFO-PERIOD", 1000, "PUBLISH-PERIOD", 400), "OK")


def settle(nodes, guards, seconds=25):
    def calm():
        for g in guards:
            v = g.view()
            if v["num-slaves"] != str(len(nodes) - 1) or v["num-other-sentinels"] != str(len(guards) - 1) or v["flags"] != "master":
                return False
            if any(table(r)["master-link-status"] != "ok" for r in g.ask("REPLICAS", g.name)):
                return False
        return True
    until(calm, seconds)


def moved(guards, old, seconds=20):
    """Waits until all Sentinels name another primary, the same one."""
    def one():
        now = {g.where() for g in guards}
        return now.pop() if len(now) == 1 and old not in now else None
    return until(one, seconds)


def follows(node, port, seconds=20):
    def there():
        try:
            with node.conn() as c:
                r = c.call("ROLE")
                return r[0] == b"slave" and r[2] == port and r[3] == b"connected"
        except (OSError, EOFError):
            return False
    until(there, seconds)


def test_a_primary_that_is_gone_is_replaced_and_nothing_promised_is_lost():
    nodes, guards = group(late=2000)
    try:
        quick(guards)
        ports, sure, over, bad = [n.port for n in nodes], [0] * 4, [], []

        def work(n):
            # What two replicas have confirmed has to be there whoever takes over.
            i, c = 0, None
            while not over:
                try:
                    if not c:
                        c = Conn(guards[0].where(), timeout=2)
                    i += 1
                    r = c.call("SET", "w%d" % n, i)
                    if isinstance(r, Err):
                        c = None
                        time.sleep(0.02)
                    elif c.call("WAIT", 2, 500) == 2:
                        # The one it was confirmed by was still in office.
                        sure[n] = i
                except (OSError, EOFError):
                    c = None
                    time.sleep(0.02)
        ts = [threading.Thread(target=work, args=(n,)) for n in range(4)]
        for t in ts:
            t.start()
        try:
            for how in ("killed", "hangs"):
                until(lambda: min(sure) > 0)
                old = guards[0].where()
                was = nodes[ports.index(old)]
                if how == "killed":
                    was.kill()
                else:
                    freeze(was.p)
                new = moved(guards, old)
                with Conn(new) as c:
                    for n in range(4):
                        got = int(c.call("GET", "w%d" % n) or 0)
                        assert got >= sure[n], "%s: confirmed %d, found %d" % (how, sure[n], got)
                if how == "killed":
                    was.start()
                else:
                    was.p.send_signal(signal.SIGCONT)
                for x in nodes:
                    if x.port != new:
                        follows(x, new)
                settle(nodes, guards)
                for n in range(4):
                    sure[n] = 0
        finally:
            over.append(1)
            for t in ts:
                t.join()
        same(*[n.conn() for n in nodes])
        eq(len({g.view()["config-epoch"] for g in guards}), 1)
    finally:
        close(*guards, *nodes)


def test_by_hand_and_events():
    nodes, guards = group(n=2, sentinels=2)
    try:
        c = guards[1].conn()
        c.call("SUBSCRIBE", "+switch-master")
        with nodes[0].conn() as n:
            n.call("SET", "a", 1)
            same(n, nodes[1].conn())
        eq(guards[0].ask("FAILOVER", "mine"), "OK")
        fails(guards[0].ask("FAILOVER", "mine"), "INPROG")
        eq(c.read(), [b"message", b"+switch-master", b"mine %s %d %s %d" % (LOCAL.encode(), nodes[0].port, LOCAL.encode(), nodes[1].port)])
        eq(moved(guards, nodes[0].port), nodes[1].port)
        follows(nodes[0], nodes[1].port)
        eq(nodes[0].conn().call("GET", "a"), b"1")
    finally:
        close(*guards, *nodes)


def test_a_minority_only_watches():
    nodes, guards = group(n=2)
    try:
        for g in guards[1:]:
            g.kill()
        until(lambda: isinstance(guards[0].ask("CKQUORUM", "mine"), Err))
        fails(guards[0].ask("CKQUORUM", "mine"), "NOQUORUM 1 usable Sentinels.")
        nodes[0].kill()
        until(lambda: "s_down" in guards[0].view()["flags"])
        time.sleep(4)
        eq(guards[0].where(), nodes[0].port)
        eq(nodes[1].conn().call("ROLE")[0], b"slave")
        # As soon as a second one is back they act.
        guards[1].start()
        eq(moved(guards[:2], nodes[0].port, 30), nodes[1].port)
    finally:
        close(*guards, *nodes)


def test_what_it_finds_out_is_in_the_file():
    nodes = [Server(*DEBUG) for _ in range(2)]
    nodes[1].conn().call("REPLICAOF", LOCAL, nodes[0].port)
    top = ["# my own words", "sentinel resolve-hostnames no", "maxclients 500", ""]
    guards = [Sentinel(nodes[0].port, 1, top=top, lines=["", "# at the end"]) for _ in range(2)]
    try:
        settle(nodes, guards)
        g = guards[0]
        me, other = g.ask("MYID").decode(), guards[1].ask("MYID").decode()
        eq(len(me), 40)
        t = until(lambda: g.text() if "known-replica" in g.text() and "known-sentinel" in g.text() else None).split("\n")
        eq(t[:4], [*top[:3], ""])
        assert t.index("# at the end") > t.index("sentinel failover-timeout mine 5000"), t
        for want in ("sentinel myid " + me, "sentinel monitor mine %s %d 1" % (LOCAL, nodes[0].port), "sentinel known-replica mine %s %d" % (LOCAL, nodes[1].port),
                     "sentinel known-sentinel mine %s %d %s" % (LOCAL, guards[1].port, other), "sentinel current-epoch 0", "sentinel config-epoch mine 0", "sentinel leader-epoch mine 0"):
            eq(t.count(want), 1)
        eq(g.ask("SET", "mine", "quorum", 2, "auth-pass", "with \"quotes\" and more"), "OK")
        assert 'sentinel auth-pass mine "with \\"quotes\\" and more"' in g.text().split("\n"), g.text()
        eq(g.ask("SET", "mine", "auth-pass", ""), "OK")
        assert "auth-pass" not in g.text()
        lines = g.text().split("\n")
        eq(lines[:4], [*top[:3], ""])
        # It goes on from there after a crash, also without the others.
        close(guards[1])
        g.kill()
        g.start()
        eq(g.ask("MYID").decode(), me)
        v = g.view()
        eq((v["num-slaves"], v["num-other-sentinels"], v["quorum"]), ("1", "1", "2"))
        eq(g.ask("FLUSHCONFIG"), "OK")
        eq(g.text().split("\n"), lines)
        eq(g.ask("REMOVE", "mine"), "OK")
        assert " mine" not in g.text() and "# my own words" in g.text() and "maxclients 500" in g.text(), g.text()
        # Nothing may be promised that is not in the file.
        os.rename(g.dir, g.dir + "-away")
        try:
            fails(g.ask("FLUSHCONFIG"), "ERR Failed to save config file")
            fails(g.ask("MONITOR", "mine", LOCAL, nodes[0].port, 1), "ERR Failed to save config file")
        finally:
            os.rename(g.dir + "-away", g.dir)
        until(lambda: "sentinel monitor mine" in g.text())
        eq(g.ask("FLUSHCONFIG"), "OK")
    finally:
        close(*guards, *nodes)


def test_commands_of_a_sentinel():
    with Server() as node:
        g = Sentinel(node.port, 1)
        try:
            with g.conn() as c:
                eq(c.call("PING"), "PONG")
                eq(c.call("ROLE"), [b"sentinel", [b"mine"]])
                for x in ("GET", "SAVE", "REPLICAOF", "EVAL", "CONFIG", "MULTI"):
                    fails(c.call(x, "a"), "ERR unknown command")
                fails(c.call("CLIENT", "NO-TOUCH", "on"), "ERR unknown subcommand")
                names = c.call("COMMAND", "LIST")
                eq(c.call("COMMAND", "COUNT"), len([n for n in names if b"|" not in n]))
                assert b"sentinel|monitor" in names and b"client|setinfo" in names and b"get" not in names and b"client|no-touch" not in names and b"config|get" not in names
                eq(c.call("COMMAND", "DOCS", "get"), [])
                eq(c.call("COMMAND", "DOCS", "client|setinfo")[0], b"client|setinfo")
                eq(c.call("COMMAND", "INFO", "get"), [None])
                h = c.call("HELLO", 3)
                eq((h[b"mode"], b"role" in h), (b"sentinel", False))
                t = c.call("INFO").decode()
                assert "redis_mode:sentinel" in t and "\nmaster0:name=mine,status=ok,address=%s:%d,slaves=0,sentinels=1" % (LOCAL, node.port) in t, t
                assert "SENTINEL <subcommand>" in str(c.call("SENTINEL", "HELP")[0])
                fails(c.call("SENTINEL", "PRIMARY", "nobody"), "ERR No such master with that name")
                fails(c.call("SENTINEL", "PRIMARY"), "ERR wrong number of arguments for 'sentinel|primary' command")
                fails(c.call("SENTINEL", "NONSENSE"), "ERR unknown subcommand 'NONSENSE'")
                fails(c.call("SENTINEL", "MONITOR", "two", LOCAL, node.port, 0), "ERR Quorum must be 1 or greater")
                fails(c.call("SENTINEL", "MONITOR", "mine", LOCAL, node.port, 1), "ERR Duplicate master name")
                fails(c.call("SENTINEL", "MONITOR", "two", "localhost", node.port, 1), "ERR Invalid IP address or hostname specified")
                fails(c.call("SENTINEL", "SET", "mine", "notification-script", "/bin/true"), "ERR Reconfiguration of scripts path is denied")
                fails(c.call("SENTINEL", "SET", "mine", "quorum", "no"), "ERR Invalid argument 'no' for SENTINEL SET 'quorum'")
                eq(c.call("SENTINEL", "GET-MASTER-ADDR-BY-NAME", "nobody"), None)
                fails(c.call("PUBLISH", "news", "x"), "ERR Only HELLO messages are accepted by Sentinel instances.")
                # Many questions in one go come back in order.
                me = c.call("SENTINEL", "MYID")
                got = c.many([("SENTINEL", "MYID"), ("PING",), ("SENTINEL", "PRIMARY", "nobody")] * 50)
                eq([str(x) for x in got], [str(x) for x in [me, "PONG", Err("ERR No such master with that name")] * 50])
            assert not os.path.exists(os.path.join(g.dir, "log-1")), os.listdir(g.dir)
        finally:
            close(g)
        with node.conn() as c:
            fails(c.call("SENTINEL", "MYID"), "ERR unknown command")
            assert b"sentinel" not in c.call("COMMAND", "LIST") and b"sentinel|myid" not in c.call("COMMAND", "LIST")
            assert b"sentinel" not in c.call("ACL", "CAT", "admin")
            eq(c.call("COMMAND", "INFO", "sentinel"), [None])


def run(*args):
    p = subprocess.run([BIN, *args], capture_output=True, text=True, timeout=20)
    return p.returncode, p.stdout + p.stderr


def test_what_does_not_start():
    s = Server(start=False)
    file = os.path.join(s.dir, "s.conf")

    def says(text, *args):
        with open(file, "w") as f:
            f.write(text)
        code, out = run(*args)
        eq(code, 1)
        return out
    port = str(s.port)
    assert "it needs one" in says("", "--sentinel", "--port", port)
    assert "start it with --sentinel" in says("sentinel monitor a 127.0.0.1 1 1\n", file, "--port", port)
    for line, why in (("sentinel monitor a 127.0.0.1 1", "it takes a name, an address"), ("sentinel monitor a 127.0.0.1 1 0", "more than 0"), ("sentinel down-after-milliseconds b 5", "no primary with that name"), ("sentinel nonsense a", "no such setting"), ("--dir=/x\nsentinel monitor a 127.0.0.1 1 1", "line 1: a setting has no dashes in a config file. write dir,"),
                      ("sentinel monitor a no.such.host.invalid 1 1", "is no IP address"), ("bind 0.0.0.0\nsentinel monitor a 127.0.0.1 1 1", "without a password")):
        out = says(line + "\n", file, "--sentinel", "--port", port)
        assert why.lower() in out.lower(), (line, out)
    os.makedirs(os.path.join(s.dir, "s.conf.new"))
    assert "has to write to its config file" in says("sentinel monitor a 127.0.0.1 1 1\n", file, "--sentinel", "--port", port)


def script(dir, name, text):
    path = os.path.join(dir, name)
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + text)
    os.chmod(path, 0o755)
    return path


def test_programs_are_told():
    if rig.WINDOWS: return  # these are shell scripts, and there it takes an .exe
    nodes = [Server(*DEBUG) for _ in range(2)]
    nodes[1].conn().call("REPLICAOF", LOCAL, nodes[0].port)
    d = nodes[0].dir
    # The first try fails with the code that asks for another one.
    tell = script(d, "tell.sh", 'echo "$@" >> %s/told.txt\n' % d)
    swap = script(d, "swap.sh", 'echo "$@" >> %s/swap.txt\n[ -e %s/once ] || { touch %s/once; exit 1; }\n' % (d, d, d))
    guards = [Sentinel(nodes[0].port, 1, lines=["sentinel notification-script mine " + tell, "sentinel client-reconfig-script mine " + swap])]
    try:
        settle(nodes, guards)
        eq(guards[0].ask("DEBUG", "SCRIPT-RETRY-DELAY", 3000), "OK")
        nodes[0].kill()
        eq(moved(guards, nodes[0].port), nodes[1].port)
        want = "mine leader start %s %d %s %d" % (LOCAL, nodes[0].port, LOCAL, nodes[1].port)
        read = lambda n: open(os.path.join(d, n)).read() if os.path.exists(os.path.join(d, n)) else ""
        until(lambda: want in read("swap.txt"))
        until(lambda: "+sdown master mine %s %d" % (LOCAL, nodes[0].port) in read("told.txt") and "+odown" in read("told.txt"))
        until(lambda: [(j[1][0], j[3]) for j in guards[0].ask("PENDING-SCRIPTS")] == [(swap.encode(), b"scheduled")])
        until(lambda: read("swap.txt").count(want) == 2)
        until(lambda: guards[0].ask("PENDING-SCRIPTS") == [])
        # One that takes too long is ended.
        script(d, "tell.sh", "exec sleep 60\n")
        eq(guards[0].ask("DEBUG", "SCRIPT-MAX-RUNTIME", 300), "OK")
        nodes[1].kill()
        until(lambda: "-script-timeout %s" % tell in guards[0].output())
    finally:
        close(*guards, *nodes)


def test_the_log_file_of_a_sentinel():
    """Each line begins with the time, once, also when many threads have something to say: eight that run programs, and the one that decides."""
    since, d, n = time.time() - 0.001, rig.tempfile.mkdtemp(prefix="bloodkv-test-"), 0 if rig.WINDOWS else 60
    tell = script(d, "tell.sh", "")
    with open(tell, "w") as f: f.write("#!/no/such/shell\n")
    more = [x for i in range(n) for x in ("sentinel monitor m%d %s %d 1" % (i, LOCAL, rig.free_port()), "sentinel down-after-milliseconds m%d 100" % i, "sentinel notification-script m%d %s" % (i, tell))]
    g = Sentinel(rig.free_port(), 1, "--logfile", "watch.log", down=100, lines=more)
    log = os.path.join(g.dir, "watch.log")
    try:
        until(lambda: open(log).read().count("+sdown master m") > n and open(log).read().count("cannot run") >= n, 20)
        eq(g.stop(), 0)
        v = rig.dated(log, since)
        eq(len([x for x in v if x.startswith("+sdown master m")]), n + 1)
        for x in v: assert x.startswith(("bloodkv ", "other Sentinels ", "Ready ", "+", "-", "master mine ", "cannot run %s: " % tell)) and x.count("cannot run") < 2, x
    finally:
        close(g); shutil.rmtree(d)


def test_passwords():
    node = ["--requirepass", "sesame", "--masterauth", "sesame"]
    nodes = [Server(*DEBUG, *node) for _ in range(2)]
    lead = nodes[0].client("sesame")
    eq(nodes[1].client("sesame").call("REPLICAOF", LOCAL, nodes[0].port), "OK")
    guards = [Sentinel(nodes[0].port, 2, "--requirepass", "guard", lines=["sentinel auth-pass mine sesame"], word="guard") for _ in range(2)]
    try:
        settle(nodes, guards)
        with guards[0].conn() as c:
            fails(c.call("SENTINEL", "MYID"), "NOAUTH")
        lead.call("SET", "a", 1)
        same(lead, nodes[1].client("sesame"))
        nodes[0].kill()
        eq(moved(guards, nodes[0].port), nodes[1].port)
    finally:
        close(*guards, *nodes)


def test_names_instead_of_addresses():
    nodes = [Server(*DEBUG, "--replica-announce-ip", "localhost") for _ in range(2)]
    eq(nodes[1].conn().call("REPLICAOF", "localhost", nodes[0].port), "OK")
    names = ["sentinel resolve-hostnames yes", "sentinel announce-hostnames yes", "sentinel announce-ip localhost"]
    guards = [Sentinel(nodes[0].port, 1, top=names) for _ in range(2)]
    try:
        for g in guards:
            eq(g.ask("REMOVE", "mine"), "OK")
            fails(g.ask("MONITOR", "mine", "no.such.host.invalid", nodes[0].port, 1), "ERR Invalid IP address or hostname specified")
            eq(g.ask("MONITOR", "mine", "localhost", nodes[0].port, 1), "OK")
            eq(g.ask("SET", "mine", "down-after-milliseconds", 700, "failover-timeout", 5000), "OK")
        quick(guards)
        settle(nodes, guards)
        eq(guards[0].ask("GET-PRIMARY-ADDR-BY-NAME", "mine"), [b"localhost", b"%d" % nodes[0].port])
        assert "sentinel monitor mine localhost %d 1" % nodes[0].port in guards[0].text()
        nodes[0].kill()
        eq(moved(guards, nodes[0].port), nodes[1].port)
        eq(guards[0].ask("GET-PRIMARY-ADDR-BY-NAME", "mine")[0], b"localhost")
        # The names of all are looked up again at the start.
        close(guards[0])
        guards[0].start()
        nodes[0].start()
        follows(nodes[0], nodes[1].port)
        eq(info(nodes[0].conn(), "master_host"), "localhost")
    finally:
        close(*guards, *nodes)


def test_a_command_with_another_name():
    n = Server(*DEBUG)
    g = Sentinel(n.port, 1, lines=["sentinel rename-command mine CONFIG strange"])
    try:
        g.ask("DEBUG", "PING-PERIOD", 100)
        until(lambda: g.view()["flags"] == "master" and g.view()["last-ping-sent"] == "0")
        # Nobody there knows it by this name, so there is no answer that counts.
        eq(g.ask("SET", "mine", "rename-command", "PING", "Other"), "OK")
        until(lambda: "s_down" in g.view()["flags"], 5)
        with n.client() as c:
            assert b"cmdstat_ping" in c.call("INFO", "commandstats")
        assert "sentinel rename-command mine PING Other" in g.text()
        eq(g.ask("SET", "mine", "rename-command", "ping", "PING"), "OK")
        until(lambda: g.view()["flags"] == "master", 5)
        assert "PING" not in g.text() and "sentinel rename-command mine CONFIG strange" in g.text()
    finally:
        close(g, n)


def test_a_primary_whose_disk_is_full_is_replaced():
    if not can_have_disks():
        print("     no small disks here")
        return
    with Disk(*DEBUG) as d:
        r = Server(*DEBUG)
        eq(r.conn().call("REPLICAOF", LOCAL, d.s.port), "OK")
        g = Sentinel(d.s.port, 1)
        try:
            quick([g])
            settle([d.s, r], [g])
            c = d.s.client()
            d.fill(200_000)
            n = d.write_until_refused(c)
            eq(moved([g], d.s.port), r.port)
            # Everything it had said yes to is there, and goes on where there is room.
            with r.conn() as c:
                eq(c.call("DBSIZE"), n)
                eq(c.call("SET", "more", 1), "OK")
            d.make_room()
            follows(d.s, r.port)
            until(lambda: d.s.client().call("GET", "more") == b"1")
        finally:
            close(g, r)


def test_who_may_take_over():
    nodes = [Server(*DEBUG), Server(*DEBUG, "--replica-priority", "0"), Server(*DEBUG, "--replica-announced", "no", "--replica-priority", "0"), Server(*DEBUG, "--replica-priority", "50")]
    for x in nodes[1:]:
        x.conn().call("REPLICAOF", LOCAL, nodes[0].port)
    guards = [Sentinel(nodes[0].port, 1)]
    try:
        quick(guards)
        until(lambda: {table(r)["port"] for r in guards[0].ask("REPLICAS", "mine")} == {str(nodes[1].port), str(nodes[3].port)}, 25)
        nodes[3].kill()
        until(lambda: any("s_down" in table(r)["flags"] for r in guards[0].ask("REPLICAS", "mine")), 10)
        fails(guards[0].ask("FAILOVER", "mine"), "NOGOODSLAVE")
        nodes[3].start()
        nodes[3].conn().call("REPLICAOF", LOCAL, nodes[0].port)
        follows(nodes[3], nodes[0].port)
        until(lambda: guards[0].ask("FAILOVER", "mine") == "OK", 15)
        eq(moved(guards, nodes[0].port), nodes[3].port)
        for x in nodes[:3]:
            follows(x, nodes[3].port)
    finally:
        close(*guards, *nodes)


if __name__ == "__main__":
    main(globals())
