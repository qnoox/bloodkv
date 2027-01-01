#!/usr/bin/env python3
"""Files on the web as tables: read in parts or as a whole, behind other addresses, encrypted, through a proxy, and only from hosts that are allowed."""
import base64, http.server, os, re, shutil, socket, sqlite3, ssl, subprocess, sys, tempfile, threading, time
from rig import P256, WINDOWS, Server, eq, fails, main, openssl
from sql import ask, tool

BIG = b"id,v\n" + b"".join(b"%d,%d\n" % (i, i * 3) for i in range(300000))
SUM = 3 * sum(range(300000))


class Web:
    """What a web server may do. The first part of a path says how it behaves."""
    def __init__(self, cert=None):
        me = self
        self.asked, self.sent, self.version = [], 0, 1
        self.files = {"a.csv": b"id,name\n1,Ana\n2,Bo\n", "big.csv": BIG, "empty.csv": b"", "x y.csv": b"n\n5\n"}

        class One(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a): pass

            def do_CONNECT(self):
                me.asked.append(("CONNECT", self.path, self.headers.get("proxy-authorization")))
                if self.headers.get("proxy-authorization") != "Basic " + base64.b64encode(b"me:p@w").decode(): return self.say(407)
                to = socket.create_connection(("127.0.0.1", int(self.path.split(":")[1])))
                self.send_response(200, "Go on"); self.end_headers()
                def pour(a, b):
                    try:
                        while d := a.recv(65536): b.sendall(d)
                    except OSError: pass
                    try: b.shutdown(socket.SHUT_WR)
                    except OSError: pass
                t = threading.Thread(target=pour, args=(to, self.connection)); t.start(); pour(self.connection, to); t.join(); to.close(); self.close_connection = True

            def say(self, code, body=b"", **heads):
                self.send_response(code)
                for k, v in heads.items(): self.send_header(k.replace("_", "-"), v)
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); me.sent += len(body)

            def do_GET(self):
                path = re.sub(r"^http://[^/]*", "", self.path)
                me.asked.append(("GET", self.path, self.headers.get("range")))
                _, how, *rest = path.split("?")[0].split("/")
                name = "/".join(rest).replace("%20", " ")
                if how == "to": return self.say(302, Location="/parts/" + name)
                if how == "near": return self.say(307, Location="../parts/" + name) if False else self.say(307, Location="b/" + name)
                if how == "round": return self.say(301, Location=path)
                if how == "clear": return self.say(302, Location="http://127.0.0.1:1/x.csv")
                if how == "signed":                                       # good for three requests
                    if "k=" not in path: return self.say(302, Location="/signed/%s?k=%d" % (name, len(me.asked)))
                    if len(me.asked) - int(path.split("k=")[1]) > 3: return self.say(403)
                if how == "busy" and len([x for x in me.asked if "/busy/" in x[1]]) < 3: return self.say(503)
                d = me.files.get(name)
                if d is None: return self.say(404, b"no such page")
                if how == "whole": return self.say(200, d)
                if how == "chunks":
                    self.send_response(200); self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
                    for i in range(0, len(d), 100000): p = d[i:i + 100000]; self.wfile.write(b"%x\r\n%s\r\n" % (len(p), p))
                    self.wfile.write(b"0\r\n\r\n"); return
                if how == "until":
                    self.send_response(200); self.send_header("Connection", "close"); self.end_headers(); self.wfile.write(d); self.close_connection = True; return
                if how == "changing": me.version += 1
                a, b = re.match(r"bytes=(\d+)-(\d+)", self.headers["range"]).groups()
                part = d[int(a):int(b) + 1]
                if not part: return self.say(416, Content_Range="bytes */%d" % len(d))
                self.say(206, part, Content_Range="bytes %s-%d/%d" % (a, int(a) + len(part) - 1, len(d)), ETag='"%d"' % me.version)

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), One); self.http.daemon_threads = True
        if cert:
            c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain(cert + ".crt", cert + ".key"); self.http.socket = c.wrap_socket(self.http.socket, server_side=True)
        self.port = self.http.server_port
        self.url = "%s://127.0.0.1:%d" % ("https" if cert else "http", self.port)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def __enter__(self): return self
    def __exit__(self, *a): self.http.shutdown(); self.http.server_close()


CLEAN = {k: "" for k in ("http_proxy", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY", "no_proxy", "NO_PROXY")}
def go(q, **k): return tool("--csv", q, env={**CLEAN, **k.pop("env", {})}, **k)


def test_every_way_to_get_a_file():
    with Web() as w:
        for how in ("parts", "whole", "chunks", "until", "to", "signed"):
            eq((how, go(f"SELECT * FROM '{w.url}/{how}/a.csv'")), (how, "id,name\n1,Ana\n2,Bo\n"))
            eq((how, go(f"SELECT count(*) AS k, sum(v)::BIGINT AS s FROM '{w.url}/{how}/big.csv'")), (how, f"k,s\n300000,{SUM}\n"))
        eq(go(f"SELECT n FROM '{w.url}/parts/x y.csv?a=b/c.parquet&d=*#top'"), "n\n5\n")
        eq(go(f"SELECT * FROM read_csv('{w.url}/parts/empty.csv', columns = {{'a': 'INTEGER'}})"), "a\n")
        eq(go(f"SELECT count(*) AS k FROM read_csv(['{w.url}/parts/a.csv', '{w.url}/whole/a.csv'])"), "k\n4\n")
        eq(go(f"SELECT count(*) AS k FROM '{w.url}/busy/a.csv'"), "k\n2\n")


def test_only_what_is_needed():
    d = tempfile.mkdtemp(prefix="bloodkv-web-", dir=os.environ.get("TMPDIR"))
    with Web() as w:
        go("COPY (SELECT i AS id, hash(i) AS h, md5(i::VARCHAR) AS t FROM range(300000) r(i)) TO 'p.parquet' (ROW_GROUP_SIZE 100000)", cwd=d)
        w.files["p.parquet"] = open(d + "/p.parquet", "rb").read()
        eq(go(f"SELECT sum(id)::BIGINT AS s FROM '{w.url}/parts/p.parquet' WHERE id < 10"), "s\n45\n")
        assert w.sent < len(w.files["p.parquet"]) / 3, (w.sent, len(w.files["p.parquet"]))
        go("COPY (SELECT 7 AS n) TO 'x.xlsx'; COPY (SELECT 8 AS n) TO 'shop.duckdb'", cwd=d)
        for n in ("x.xlsx", "shop.duckdb"): w.files[n] = open(d + "/" + n, "rb").read()
        eq(go(f"SELECT n FROM '{w.url}/whole/x.xlsx'"), "n\n7\n")
        eq(go(f"ATTACH '{w.url}/parts/shop.duckdb' AS s; SELECT count(*) AS k FROM sheets('{w.url}/parts/shop.duckdb')"), "k\n1\n")


def test_sqlite_with_its_log():
    """An app writes to its database, and both files are put on the web as they are."""
    d = tempfile.mkdtemp(prefix="bloodkv-web-", dir=os.environ.get("TMPDIR"))
    c = sqlite3.connect(d + "/app.db", isolation_level=None)
    for q in ("create table t(id integer primary key, v text)", "insert into t values (1, 'old')", "pragma journal_mode=wal", "pragma wal_autocheckpoint=0", "update t set v = 'new'", "insert into t values (2, 'more')"): c.execute(q)
    with Web() as w:
        w.files["app.db"] = open(d + "/app.db", "rb").read()
        # Without its log nobody can know that there was one.
        eq(go(f"SELECT * FROM '{w.url}/parts/app.db'"), "id,v\n1,old\n")
        w.files["app.db-wal"] = open(d + "/app.db-wal", "rb").read()
        eq(go(f"SELECT * FROM '{w.url}/parts/app.db?a=b'"), "id,v\n1,new\n2,more\n")
        eq(go(f"ATTACH '{w.url}/whole/app.db' AS x; SELECT max(id) AS n FROM x.t"), "n\n2\n")
        c.close(); big = sqlite3.connect(d + "/big.sqlite")
        big.executescript("create table a(id integer primary key, v blob); create table b(id integer primary key, v blob); with recursive r(i) as (select 1 union all select i + 1 from r where i < 9000) insert into a select i, randomblob(1000) from r; insert into b select id, v from a where id < 20"); big.close()
        w.files["big.sqlite"] = open(d + "/big.sqlite", "rb").read(); w.sent = 0
        eq(go(f"SELECT count(*) AS n FROM read_sqlite('{w.url}/parts/big.sqlite', sheet = 'b')"), "n\n19\n")
        eq(go(f"SELECT id, octet_length(v) AS n FROM read_sqlite('{w.url}/parts/big.sqlite', sheet = 'a') WHERE id = 2000"), "id,n\n2000,1000\n")
        assert w.sent < len(w.files["big.sqlite"]) / 3, (w.sent, len(w.files["big.sqlite"]))


def test_nothing_stays_behind():
    d = tempfile.mkdtemp(prefix="bloodkv-web-", dir=os.environ.get("TMPDIR"))
    with Web() as w:
        go(f"SELECT count(*) FROM '{w.url}/whole/big.csv'", env={"TMPDIR": d}); eq(os.listdir(d), [])
        go(f"SELECT count(*) FROM '{w.url}/whole/none.csv'", env={"TMPDIR": d}, bad=True); eq(os.listdir(d), [])


def test_nobody_else_reads_them():
    """A file that is fetched as a whole lies among the temporary files for as long as the question takes."""
    if WINDOWS: return
    d = tempfile.mkdtemp(prefix="bloodkv-web-", dir=os.environ.get("TMPDIR")); seen = []
    class Files(dict):
        def get(self, name): seen.extend(oct(os.stat(os.path.join(d, n)).st_mode & 0o777) for n in os.listdir(d)); return dict.get(self, name)
    old = os.umask(0o022)
    try:
        with Web() as w:
            w.files = Files(w.files); eq(go(f"SELECT count(*) AS k FROM read_csv(['{w.url}/whole/a.csv', '{w.url}/whole/a.csv?2'])", env={"TMPDIR": d}), "k\n4\n")
        assert seen and set(seen) == {"0o600"}, seen; eq(os.listdir(d), [])
    finally: os.umask(old)


def test_what_goes_wrong():
    with Web() as w:
        def bad(path, *words, base=None):
            t = tool(f"SELECT * FROM '{base or w.url}{path}'", env=CLEAN, bad=True)
            for x in words: assert x in t, (path, x, t)
        bad("/parts/none.csv", "IO Error", "not found")
        bad("/changing/big.csv", "it has been changed while it was read")
        bad("/round/a.csv", "one address leads to the next")
        bad("/a.csv", "cannot reach 127.0.0.1:1:", base="http://127.0.0.1:1")
        bad("/parts/a", "its name does not tell the format")
        bad("/a.csv", "a name and a password in an address are not supported", base="http://me:pw@127.0.0.1")
        assert "can only be read" in tool(f"COPY (SELECT 1) TO '{w.url}/x.csv'", env=CLEAN, bad=True)


def test_encrypted_and_through_a_proxy():
    if not shutil.which("openssl"): print("left out: no openssl command to make certificates with"); return
    d = tempfile.mkdtemp(prefix="bloodkv-web-", dir=os.environ.get("TMPDIR"))
    openssl(d, "req", "-x509", "-newkey", "ec", *P256, "-nodes", "-keyout", d + "/s.key", "-out", d + "/s.crt", "-days", "30", "-subj", "/CN=here", "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost")
    with Web(d + "/s") as w, Web() as p:
        q = f"SELECT count(*) AS k, sum(v)::BIGINT AS s FROM '{w.url}/parts/big.csv'"
        trust = {"SSL_CERT_FILE": d + "/s.crt"}
        eq(go(q, env=trust), f"k,s\n300000,{SUM}\n")
        assert "cannot be trusted" in go(q, bad=True)
        assert "not encrypted" in go(f"SELECT * FROM '{w.url}/clear/a.csv'", env=trust, bad=True)
        assert not p.asked
        by = f"http://me:p%40w@127.0.0.1:{p.port}"
        eq(go(q, env={**trust, "https_proxy": by}), f"k,s\n300000,{SUM}\n")
        assert p.asked and {x[0] for x in p.asked} == {"CONNECT"}, p.asked[:3]
        assert "407" in go(q, env={**trust, "https_proxy": f"http://127.0.0.1:{p.port}"}, bad=True)
        n = len(p.asked)
        eq(go(q, env={**trust, "https_proxy": by, "no_proxy": "example.com,127.0.0.1"}), f"k,s\n300000,{SUM}\n"); eq(len(p.asked), n)
        eq(go("SELECT count(*) AS k FROM 'http://nowhere.example/parts/a.csv'", env={"http_proxy": by}), "k\n2\n")
        eq(p.asked[-1][1], "http://nowhere.example/parts/a.csv")


def test_what_a_server_allows():
    with Web() as w:
        q = f"SELECT count(*) FROM '{w.url}/parts/a.csv'"
        with Server() as s: fails(s.conn().call("SQL", q), "ERR Permission Error")
        with Server("--sql-web", "*") as s:
            r = s.conn().call("SQL", q); fails(r, "ERR Permission Error"); assert "in the network of the server" in str(r), r
            fails(s.conn().call("SQL", q.replace("127.0.0.1", "localhost")), "ERR Permission Error")
            fails(s.conn().call("SQL", "SELECT * FROM 's3://kv/a.csv'"), "ERR Permission Error")
            assert not w.asked
        with Server("--sql-web", "data.example.com 127.0.0.1", "--sql-write", "yes") as s:
            c = s.conn()
            eq(ask(c, q), [[2]])
            eq(ask(c, f"SELECT sum(v)::BIGINT FROM '{w.url}/whole/big.csv'"), [[SUM]])
            assert not [x for x in os.listdir(s.dir) if x.startswith("bloodkv-")], os.listdir(s.dir)
            fails(c.call("SQL", q.replace("127.0.0.1", "localhost")), "ERR Permission Error")
            fails(c.call("SQL", f"COPY (SELECT 1) TO '{w.url}/x.csv'"), "ERR Permission Error")
            eq(ask(c, q), [[2]])


if __name__ == "__main__":
    main(globals())
