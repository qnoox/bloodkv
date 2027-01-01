"""Accounts that come and go while others log in."""
import os, tempfile, threading, time

from rig import Server, eq, fails, main


def test_logging_in_while_accounts_change():
    """Each thread creates an account, uses it and deletes it again. Nobody may be thrown out because of what the others do."""
    with Server("--threads", "4") as s:
        wrong, rounds, stop = [], [0], time.time() + 4

        def one(i):
            u = f"u{i}"
            while time.time() < stop and not wrong:
                step = "set up"
                try:
                    c = s.client()
                    eq(c.call("ACL", "SETUSER", u, "on", ">p", "allchannels", "allkeys", "+@all"), "OK")
                    step = "log in"; eq(c.call("AUTH", u, "p"), "OK")
                    step = "ask"; eq(c.call("ACL", "WHOAMI"), u.encode())
                    step = "delete itself"; eq(c.call("ACL", "DELUSER", u), 1)
                    c.close(); rounds[0] += 1
                except Exception as e:
                    wrong.append((step, repr(e)))

        ts = [threading.Thread(target=one, args=(i,)) for i in range(6)]
        [t.start() for t in ts]; [t.join() for t in ts]
        eq(wrong, []); assert rounds[0] > 100, rounds


# As Valkey 9.1 writes it, in its config file after `user` and in an ACL file.
FROM_VALKEY = """user ann on sanitize-payload #c8020e0294e7bf8a919eca79306c4af8e738ce0dadd843a8cb495997fbed4656 ~it's* &* alldbs -@all +ping
user bob on nopass sanitize-payload ~a* %R~b* resetchannels &c alldbs -@all +get +select (~x* resetchannels alldbs -@all +set)
user default on nopass sanitize-payload ~* &* alldbs +@all
"""


def test_users_from_a_file_of_valkey():
    """Each of its lines says which databases a user may use. Here that is all of them, so a file that says so can be read."""
    d = tempfile.mkdtemp(prefix="bloodkv-test-")
    conf, acl = os.path.join(d, "a.conf"), os.path.join(d, "users.acl")
    want = [x.replace("alldbs ", "").encode() for x in FROM_VALKEY.splitlines()]
    for text, users in ((FROM_VALKEY, None), ("aclfile '%s'\n" % acl, FROM_VALKEY)):
        open(conf, "w").write(text)
        if users: open(acl, "w").write(users)
        for _ in range(2):
            with Server(conf=conf) as s:
                c = s.client(); eq(sorted(c.call("ACL", "LIST")), want)
                assert b"databases" not in c.call("ACL", "GETUSER", "bob")
                b = s.client(); eq(b.call("AUTH", "bob", "x"), "OK"); eq(b.call("SELECT", 3), "OK"); eq(b.call("SET", "x1", "v"), "OK"); eq(b.call("GET", "a1"), None); fails(b.call("SET", "a1", "v"), "NOPERM")
                eq(c.call(*(("ACL", "SAVE") if users else ("CONFIG", "REWRITE"))), "OK")
        # Written by us, it is for everybody else, too.
        assert "alldbs" not in open(acl if users else conf).read()
    with Server() as s:
        c = s.client()
        eq(c.call("ACL", "SETUSER", "eve", "on", "nopass", "allkeys", "+@all", "ALLDBS", "(alldbs ~x +get)"), "OK"); eq(c.call("ACL", "LIST")[1], b"user eve on nopass sanitize-payload ~* resetchannels +@all (~x resetchannels -@all +get)")
        # Nobody would keep these promises.
        for x in ("db=0", "DB=0,1", "db=", "resetdbs", "alldb", "alldbs=0", "+alldbs"):
            fails(c.call("ACL", "SETUSER", "eve", x), "ERR Error in ACL SETUSER modifier '%s': " % x); fails(c.call("ACL", "SETUSER", "new", "(%s +get)" % x), "ERR Error in ACL SETUSER modifier '(%s +get)': " % x)
        eq(len(c.call("ACL", "LIST")), 2)
    for x in ("db=0", "resetdbs", "resetdbs alldbs"):
        line = "user eve on nopass ~* %s +@all\n" % x
        for text in (line, "aclfile '%s'\n" % acl):
            open(conf, "w").write(text); open(acl, "w").write(line)
            s = Server(conf=conf, start=False); s.start(wait=False); eq(s.p.wait(10), 1); assert "Error in applying operation '%s': Syntax error" % x.split()[0] in s.output(), s.output()


main(globals())
