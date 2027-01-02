"""Accounts that come and go while others log in."""
import base64, hashlib, os, socket, subprocess, tempfile, threading, time

import rig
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


def test_a_rule_is_one_word():
    """A pattern with a space in it could not be read back from a file. Redis and Valkey refuse the same in the same words."""
    with Server() as s:
        c = s.client(); eq(c.call("ACL", "SETUSER", "bob", "on", "nopass", "resetchannels", "~a", "+get"), "OK"); was = c.call("ACL", "LIST")
        for x in ("~a b", "&a b", "%R~a b", "%RW~a b", "~ ", "~a ", "~a\tb", "&a\tb", "%W~a\vb", "~a\fb", "~a\0b", "(~a\tb)", "(&a\tb)", "(%R~a\tb)", "(~a\nb)", "(~a\vb)", "(~a b)", "(+get|a\tb)", "(~x +get &a\tb)"):
            for name in ("bob", "new"): eq((x, c.call("ACL", "SETUSER", name, "+set", x, "~c")), (x, "ERR Error in ACL SETUSER modifier '%s': Syntax error" % x.replace("\n", " ")))
        fails(c.call("ACL", "SETUSER", "bob", "(~x", "&a\tb", "+get)"), "ERR Error in ACL SETUSER modifier '(~x &a\tb +get)': Syntax error")
        for x in ("~a\nb", "~a\rb"): fails(c.call("ACL", "SETUSER", "bob", x), "ERR Error in ACL SETUSER modifier '~a b': Syntax error")
        eq(c.call("ACL", "LIST"), was)
        # Between the rules of a selector may be what they like, and in a password, too.
        eq(c.call("ACL", "SETUSER", "bob", "(~x\t+get\n%R~y)", "(~z", "+set)", ">a b\tc"), "OK"); assert c.call("ACL", "LIST")[0].endswith(b" ~a resetchannels -@all +get (~x %R~y resetchannels -@all +get) (~z resetchannels -@all +set)"), c.call("ACL", "LIST")
        eq(s.client().call("AUTH", "bob", "a b\tc"), "OK")


def test_files_with_patterns_of_several_words():
    """In quotes they have always been taken from a config file. Nobody has to change one."""
    d = tempfile.mkdtemp(prefix="bloodkv-test-"); conf, acl = os.path.join(d, "a.conf"), os.path.join(d, "users.acl")
    open(conf, "w").write("""user bob on nopass "~a b" "%R~c d" "&e f" +@all "(~g\th +get)"\n""")
    with Server(conf=conf) as s:
        c = s.client(); eq(c.call("ACL", "GETUSER", "bob")[7:10:2], [b"~a b %R~c d", b"&e f"]); eq(c.call("AUTH", "bob", "x"), "OK")
        eq(c.call("SET", "a b", 1), "OK"); eq(c.call("GET", "c d"), None); eq(c.call("GET", "g\th"), None); fails(c.call("SET", "c d", 1), "NOPERM"); fails(c.call("GET", "a"), "NOPERM"); eq(c.call("PUBLISH", "e f", 1), 0)
    with Server("--user", "bob", "on", "nopass", "~a b", "+@all") as s: eq(s.client().call("ACL", "GETUSER", "bob")[7], b"~a b")
    open(acl, "w").write("user\tbob on\tnopass ~a\vb (~c\t+get) +set\r\n")
    with Server("--aclfile", acl) as s:
        c = s.client(); was = c.call("ACL", "LIST"); eq(was[0], b"user bob on nopass sanitize-payload ~a\vb resetchannels -@all +set (~c resetchannels -@all +get)")
        eq(c.call("ACL", "LOAD"), "OK"); eq(c.call("ACL", "SAVE"), "OK"); eq(c.call("ACL", "LOAD"), "OK"); eq(c.call("ACL", "LIST"), was)


def test_users_come_back_the_same():
    """Whoever is taken is the same after saving and a new start, by a config file as by an ACL file."""
    d = tempfile.mkdtemp(prefix="bloodkv-test-"); conf, acl = os.path.join(d, "a.conf"), os.path.join(d, "users.acl")
    names = ["#bob", "\\bob", "bob\\", "bo'b", 'bob"', "(bob", "bob)", "~*", ">x", "user", "off"]
    rules = ["~'x", '~"x"', "~#x", "~\\x", "~x\\", "~x)", "~(x", "~", "&'x", "&", "%R~", "%W~x\x1f", "+get|'x", '+get|"x"', "+get|x)", "+get|#", "()", "(~'x +get)", '(~"x" +get)', "(~( +get)",
             "(~x) +get)", "(+get ~x))", "(&x) +get)", "(%R~x) ~y +get +set|y)", "(+set +get|x))", "(+get|x) ~y)"]
    no = [(x, "A rule can't contain spaces, tabs, line ends or null characters") for x in ("+get|a b", "-get|a b", "+select|0 1", "+get| ", "+get|a\tb", "+get|a\rb", "+get|a\nb", "+get|a\0b")]
    no += [(x, "In a selector only the last rule can end with ')'") for x in ("(~x) ~y) +get)", "(~x) &y))", "(+get|x) +set)", "(~x +get|x) -@write)")]
    with Server() as s:
        c = s.client(); eq(c.call("ACL", "SETUSER", "ann", "on", "nopass", "~a", "+get"), "OK"); was = c.call("ACL", "LIST")
        eq(c.call("ACL", "SETUSER", "", "on", "nopass"), "ERR Usernames can't be empty")
        for x, why in no:
            for name in ("ann", "new"): fails(c.call("ACL", "SETUSER", name, "+set", x, "~c"), "ERR Error in ACL SETUSER modifier '"); eq((x, c.call("ACL", "SETUSER", name, "+set", x, "~c").split("': ")[1]), (x, why))
        eq(c.call("ACL", "LIST"), was)
    def same(text, *users):
        """Starts, saves, and starts again. Answers what was written."""
        file = acl if "aclfile" in text else conf; open(conf, "wb").write(text.encode())
        with Server(conf=conf) as s:
            c = s.client()
            for name, *x in users: eq((name, x, c.call("ACL", "SETUSER", name, *x)), (name, x, "OK"))
            was = c.call("ACL", "LIST"); eq(c.call(*(("ACL", "SAVE") if file == acl else ("CONFIG", "REWRITE"))), "OK")
        with Server(conf=conf) as s: eq(s.client().call("ACL", "LIST"), was)
        return was, open(file, "rb").read().decode().splitlines()
    open(acl, "w").write("")
    for text in ("# mine\n", "aclfile '%s'\n" % acl):
        was, now = same(text, *[(x, "on", "nopass") for x in names], *[("u%d" % i, x) for i, x in enumerate(rules)], ("all", *[x for x in rules]))
        eq(len(was), len(names) + len(rules) + 2); assert all(x.decode() in now for x in was), now  # none of them needs quotes
        # Names that look like something in quotes.
        open(acl, "w").write(""); quotes = ["'bob", '"bob"', "'", '"', "''", '""', "'a'b", '"\\x41"']
        was, _ = same(text, *[(x, "on", "nopass", "~" + x, "+get") for x in quotes]); eq(sorted(x.decode().split()[1] for x in was), sorted([*quotes, "default"]))
    # What somebody wrote in quotes needs them, and the rest does without.
    was, now = same("""user "bob smith" on nopass "~a b" "%R~c\\td" "&e\\nf" "+get|a b" +set "(~g\th +get)" "(~x) ~y) +get)"\nuser "'ann" on nopass ~it's* +get\nuser "" on\nuser eve on nopass ~x +get (~y +set)\n""")
    eq(was[2].decode(), "user bob smith on nopass sanitize-payload ~a b %R~c\td resetchannels &e\nf -@all +get|a b +set (~g\th resetchannels -@all +get) (resetchannels -@all +get ~x) ~y))")
    eq([x for x in now if x.startswith("user ")][:4], ["""user "bob smith" on nopass sanitize-payload "~a b" "%R~c\\td" resetchannels "&e\\nf" -@all "+get|a b" +set "(~g\\th resetchannels -@all +get)" "(resetchannels -@all +get ~x) ~y))\"""", """user "'ann" on nopass sanitize-payload ~it's* resetchannels -@all +get""",
                 'user "" on sanitize-payload resetchannels -@all', "user eve on nopass sanitize-payload ~x resetchannels -@all +get (~y resetchannels -@all +set)"])
    # In an ACL file quotes are letters. A user who is there can be changed.
    open(acl, "w").write("user 'ann on nopass (+get ~x))\nuser \"bob\" on nopass ~\"x\" +get\n")
    was, now = same("aclfile '%s'\n" % acl, ("'ann", "+get"), ('"bob"', "+set"))
    eq(was[:2], [b'user "bob" on nopass sanitize-payload ~"x" resetchannels -@all +get +set', b"user 'ann on nopass sanitize-payload resetchannels -@all +get (resetchannels -@all +get ~x))"])
    # A Sentinel writes its config file by itself.
    open(conf, "w").write("protected-mode no\nsentinel monitor mine 127.0.0.1 %d 1\nuser bob on nopass \"~a b\" +get\n" % rig.free_port())
    with Server("--sentinel", conf=conf) as s: c = s.client(); was = c.call("ACL", "LIST"); eq(c.call("SENTINEL", "SET", "mine", "quorum", 2), "OK"); rig.until(lambda: "sentinel monitor mine 127.0.0.1" in open(conf).read() and "user default" in open(conf).read())
    with Server("--sentinel", conf=conf) as s: eq(s.client().call("ACL", "LIST"), was); assert b'user bob on nopass sanitize-payload ~a b resetchannels -@all +get' in was, was


ODD = "p\xe4ss".encode("latin1")  # what an old program sends for päss
SEEN = "p\ufffdss"                  # and how it would look as text


def test_passwords_are_text():
    """Settings are kept as text. A password in any other letters is refused, and not kept as another one."""
    with Server() as s:
        c = s.client()
        for name in ("requirepass", "masterauth", "primaryauth"):
            fails(c.call("CONFIG", "SET", "maxmemory", "5mb", name, ODD), "ERR CONFIG SET failed (possibly related to argument '%s') - the password is not UTF-8" % name)
        eq(c.call("CONFIG", "GET", "maxmemory", "requirepass", "masterauth"), [b"requirepass", b"", b"maxmemory", b"0", b"masterauth", b""]); eq(s.client().call("PING"), "PONG")
        eq(c.call("ACL", "SETUSER", "bob", "on", ">one", "~*", "+@all"), "OK"); was = c.call("ACL", "LIST")
        for x in (b">", b"<"): r = c.call("ACL", "SETUSER", "bob", "off", x + ODD); fails(r, "ERR Error in ACL SETUSER modifier '%s...': the password is not UTF-8" % x.decode()); assert "ss" not in r.split("modifier")[1].split("SHA")[0].replace("password", ""), r
        eq(c.call("ACL", "LIST"), was)
        # A hash is one of any bytes.
        eq(c.call("ACL", "SETUSER", "bob", "#" + hashlib.sha256(ODD).hexdigest()), "OK"); eq(c.call("ACL", "SETUSER", "ann", "on", ">" + SEEN, "~*", "+@all"), "OK")
        eq(s.client().call("AUTH", "bob", ODD), "OK"); eq(s.client().call("HELLO", 2, "AUTH", "bob", ODD)[1], b"redis")
        for user, p in (("bob", SEEN), ("ann", ODD)):
            fails(s.client().call("AUTH", user, p), "WRONGPASS"); fails(s.client().call("HELLO", 3, "AUTH", user, p), "WRONGPASS")
            for how in (b"Bearer " + user.encode() + b":" + (p if isinstance(p, bytes) else p.encode()), b"Basic " + base64.b64encode(user.encode() + b":" + (p if isinstance(p, bytes) else p.encode()))):
                h = socket.create_connection(("127.0.0.1", s.port), 10); h.sendall(b"GET /get/x HTTP/1.1\r\nHost: localhost\r\nAuthorization: " + how + b"\r\n\r\n"); assert b" 401 " in h.recv(100), how; h.close()
        eq(c.call("CONFIG", "SET", "requirepass", "p\u00e4ss"), "OK"); eq(s.client().call("AUTH", "p\u00e4ss"), "OK"); fails(s.client().call("AUTH", ODD), "WRONGPASS")
        eq(c.call("CONFIG", "SET", "requirepass", SEEN), "OK"); eq(s.client().call("AUTH", SEEN), "OK"); fails(s.client().call("AUTH", ODD), "WRONGPASS"); eq(c.call("CONFIG", "SET", "requirepass", ""), "OK")


def test_passwords_in_files_and_on_the_command_line_are_text():
    d = tempfile.mkdtemp(prefix="bloodkv-test-"); conf = os.path.join(d, "a.conf")
    def start(*a):
        p = subprocess.run([rig.BIN, *a, "--port", str(rig.free_port()), "--dir", d], capture_output=True, timeout=20)
        assert p.returncode == 1, p; return p.stderr.decode(errors="replace")
    for name in (b"requirepass", b"masterauth", b"PrimaryAuth"):
        for v in (ODD, b'"' + ODD + b'"', b'"p\\xe4ss"'):
            open(conf, "wb").write("# gr\u00fc\u00dfe\n".encode("latin1") + b"maxmemory 5mb\n  " + name + b" " + v + b"\r\n"); assert "line 3: what comes after '%s' is not UTF-8" % name.decode().lower() in start(conf), (name, v)
    if not rig.WINDOWS:
        for a in ((b"--requirepass", ODD), (b"--requirepass=" + ODD,), (b"--requirepass " + ODD,), (b"--masterauth", ODD)): assert "is not UTF-8" in start(*a), a
    # The same goes for every other setting, but not for remarks, nor for what does nothing here.
    for line in (b"dir /tmp/\xe4", b"user bob on >two ~\xe4* +@all", b"logfile \xe4.log"):
        open(conf, "wb").write(b"\n" + line); assert "line 2: what comes after '%s' is not UTF-8" % line.split()[0].decode() in start(conf), line
    open(conf, "wb").write(b"# gr\xfc\xdfe\nrequirepass p\xc3\xa4ss\nsyslog-ident \xe4\n\nuser bob on >two ~\xc3\xa4* +@all")
    with Server(conf=conf) as s: eq(s.client().call("AUTH", "p\u00e4ss"), "OK"); c = s.client(); eq(c.call("AUTH", "bob", "two"), "OK"); eq(c.call("SET", "\u00e41", 1), "OK"); fails(c.call("SET", "a", 1), "NOPERM")


def test_a_key_of_another_rule():
    """Keys that a user may use with one command are not read with another, in an answer about many keys either."""
    with Server("--appendonly", "yes") as s:
        c = s.client(); q = "SELECT key FROM keys('*') ORDER BY key"
        for k in ("a:1", "secret:1"): c.call("SET", k, k)
        for k in ("a:t", "secret:t"): c.call("TS.CREATE", k, "LABELS", "room", 1, "only", k[0]); c.call("TS.ADD", k, 1, 1)
        c.call("MSET", "a:m", "1", "secret:m", "hidden")
        def user(*rules): c.call("ACL", "DELUSER", "u"); eq(c.call("ACL", "SETUSER", "u", "on", "nopass", *rules), "OK"); u = s.client(); eq(u.call("AUTH", "u", "x"), "OK"); return u
        def rows(r): return [x[0] for x in r] if isinstance(r, list) else r
        def sees(u):
            many = [u.call("TS.MGET", "FILTER", "only=s"), u.call("TS.MRANGE", "-", "+", "FILTER", "only=s"), u.call("TS.MREVRANGE", "-", "+", "FILTER", "only=s"), u.call("EVAL", "return redis.pcall('TS.MGET', 'FILTER', 'only=s')", 0)]
            u.call("MULTI"); u.call("TS.MGET", "FILTER", "only=s"); many += u.call("EXEC")
            assert len({str(x).startswith("NOPERM") for x in many}) == 1, many
            return not str(many[0]).startswith("NOPERM"), b"secret:1" in str(u.call("SQL", q)).encode(), b"secret:1" in str(u.call("ASOF", "-0s", "SQL", q)).encode(), b"hidden" in str(u.call("HISTORY", "a:m")).encode()
        # The commands of other servers: these see one key at a time.
        u = user("~a:*", "+@all", "(%R~secret:* +exists)"); fails(u.call("GET", "secret:1"), "NOPERM"); eq(u.call("EXISTS", "secret:1"), 1); eq(sees(u), (False,) * 4)
        eq(rows(u.call("TS.MGET", "FILTER", "only=a")), [b"a:t"]); assert "a:1" in str(u.call("SQL", q))
        # Each selector for what it allows.
        for rules, want in ((("(%R~secret:* +@all)",), (True,) * 4), (("(~* +exists)",), (False,) * 4), (("(%R~secret:* +ts.mget +ts.mrange +ts.mrevrange)",), (True, False, False, False)), (("(%R~secret:* +sql)",), (False, True, True, False)),
                            (("(%R~secret:* +history)",), (False, False, False, True)), (("(%W~secret:* +@all)",), (False,) * 4), (("%R~secret:*",), (True,) * 4), (("allkeys",), (True,) * 4), ((), (False,) * 4)):
            eq((rules, sees(user("~a:*", "+@all", *rules))), (rules, want))


def test_monitor_shows_no_passwords():
    """Line by line what Redis and Valkey print."""
    with Server() as s:
        m, c = s.conn(), s.client(); eq(m.call("MONITOR"), "OK"); at = ("MIGRATE", "127.0.0.1", "1", "k", "0", "100"); many = ("MIGRATE", "127.0.0.1", "1", "", "0", "100"); no = "(redacted)"
        want = []
        def do(*a, shown=None): c.call(*a); want.append(shown or a)
        do(*at, "AUTH", "pw", shown=(*at, "AUTH", no)); do(*at, "COPY", "auth2", "me", "pw", "REPLACE", shown=(*at, "COPY", "auth2", no, no, "REPLACE"))
        do(*many, "AUTH2", "me", "auth", "KEYS", "auth", "k", shown=(*many, "AUTH2", no, no, "KEYS", "auth", "k")); do(*many, "KEYS", "auth", "auth2", "k"); do(*at, "AUTH", "keys", "AUTH", "pw", shown=(*at, "AUTH", no, "AUTH", no))
        do(*at, "AUTH", "pw", "NOT", shown=(*at, "AUTH", no, "NOT")); do(*at, "AUTH"); do("migrate", *at[1:4], "x", "100", "AUTH", "pw", shown=("migrate", *at[1:4], "x", "100", "AUTH", no))
        do("SET", "auth", "pw"); do("GET", "auth")
        c.call("ACL", "SETUSER", "bob", ">pw"); c.call("CONFIG", "SET", "masterauth", "pw"); c.call("REPLICAOF", "NO", "ONE")  # never shown
        for x in ((*at, "AUTH", "pw"), ("AUTH", "default", "pw"), ("HELLO", "2", "AUTH", "default", "pw", "SETNAME", "me")):
            c.call("MULTI"); c.call(*x); c.call("EXEC"); want += [("MULTI",), x[:-1] + (no,) if x[-1] == "pw" and x[0] == "MIGRATE" else x[:1] + (no, no) if x[0] == "AUTH" else ("HELLO", "2", "AUTH", no, no, "SETNAME", "me"), ("EXEC",)]
        for w in want: eq(m.read().split("] ", 1)[1], " ".join('"%s"' % x for x in w))


main(globals())
