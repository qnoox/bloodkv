#!/usr/bin/env python3
"""HTTP on the same port: REST in Upstash's shape, streams of events, metrics, the dashboard's files, MCP."""
import base64, json, os, random, re, socket, tempfile, threading, time
from rig import Err, Server, eq, until, main, WINDOWS


class Web:
    """A bare HTTP client, so that tests decide what goes over the wire."""

    def __init__(self, port):
        self.port = port
        self.s = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buf = b""

    def raw(self, data):
        self.s.sendall(data)

    def send(self, verb, path, body=None, **head):
        h = {"Host": f"127.0.0.1:{self.port}"}
        h.update({k.replace("_", "-"): v for k, v in head.items()})
        if body is not None and "Transfer-Encoding" not in h: h["Content-Length"] = str(len(body))
        self.raw(f"{verb} {path} HTTP/1.1\r\n".encode() + b"".join(f"{k}: {v}\r\n".encode() for k, v in h.items() if v is not None) + b"\r\n" + (body or b""))

    def head(self):
        while b"\r\n\r\n" not in self.buf:
            x = self.s.recv(65536)
            if not x: raise EOFError(self.buf)
            self.buf += x
        h, self.buf = self.buf.split(b"\r\n\r\n", 1)
        lines = h.decode().split("\r\n")
        return int(lines[0].split(" ")[1]), {k.lower(): v for k, v in (l.split(": ", 1) for l in lines[1:])}

    def reply(self, verb="GET"):
        code, h = self.head()
        n = 0 if verb == "HEAD" else int(h.get("content-length", 0))
        while len(self.buf) < n:
            x = self.s.recv(1 << 20)
            if not x: raise EOFError
            self.buf += x
        body, self.buf = self.buf[:n], self.buf[n:]
        self.code, self.h = code, h
        return code, body

    def ask(self, verb, path, body=None, **head):
        self.send(verb, path, body, **head)
        return self.reply(verb)

    def get(self, path, **head):
        code, b = self.ask("GET", path, **head)
        return code, json.loads(b)

    def post(self, path, x, **head):
        code, b = self.ask("POST", path, x if isinstance(x, bytes) else json.dumps(x).encode(), **head)
        return code, json.loads(b)

    def closed(self):
        self.s.settimeout(5)
        try: return self.s.recv(1) == b""
        except ConnectionResetError: return True


def test_commands_as_paths_and_as_json():
    with Server() as s:
        w = Web(s.port)
        eq(w.get("/set/hello/world"), (200, {"result": "OK"}))
        eq(w.get("/get/hello"), (200, {"result": "world"}))
        eq(w.get("/get/none"), (200, {"result": None}))
        eq(w.get("/set/with%20space%2Fslash/%C3%A9?EX=100&NX"), (200, {"result": "OK"}))
        eq(w.get("/get/with%20space%2Fslash"), (200, {"result": "é"}))
        eq(w.get("/ttl/with%20space%2Fslash"), (200, {"result": 100}))
        eq(w.post("/", ["SET", "n", 41]), (200, {"result": "OK"}))
        eq(w.post("/", ["INCR", "n"]), (200, {"result": 42}))
        eq(w.post("/", ["MSET", "a", 1.5, "b", True, "c", {"x": [1, None]}]), (200, {"result": "OK"}))
        eq(w.post("/", ["MGET", "a", "b", "c", "d"]), (200, {"result": ["1.5", "true", '{"x":[1,null]}', None]}))
        eq(w.ask("POST", "/set/body?EX=50", b"any\x00bytes")[0], 200)
        eq(w.ask("GET", "/get/body", Accept="application/octet-stream"), (200, b"any\x00bytes"))
        eq(w.get("/ttl/body"), (200, {"result": 50}))
        eq(w.ask("PUT", "/set/put", b"v")[0], 200)
        eq(w.get("/get/put"), (200, {"result": "v"}))
        eq(w.post("/", ["ZADD", "z", 1, "a", 2.5, "b"]), (200, {"result": 2}))
        eq(w.get("/zrange/z/0/-1/withscores"), (200, {"result": ["a", "1", "b", "2.5"]}))
        eq(w.get("/zscore/z/b"), (200, {"result": "2.5"}))
        eq(w.post("/", ["JSON.SET", "doc", "$", {"a": [1, 2]}]), (200, {"result": "OK"}))
        eq(w.get("/json.get/doc/$.a%5B1%5D"), (200, {"result": "[2]"}))


def test_errors_have_a_status():
    with Server() as s:
        w = Web(s.port)
        eq(w.get("/nope")[0], 400)
        eq(w.get("/get"), (400, {"error": "ERR wrong number of arguments for 'get' command"}))
        w.get("/set/s/x")
        code, x = w.get("/lpush/s/1")
        assert code == 400 and x["error"].startswith("WRONGTYPE"), x
        for body in (b"", b"{", b"{}", b"[]", b"3", b'"GET"', b'["GET",null]', b'["GET","a"] x', b'[["GET","a"]', b"\xff"):
            c, x = Web(s.port).post("/", body)
            assert c == 400 and "error" in x, (body, c, x)
        for body in (b"[1]", b"{}", b'["GET","a"]'):
            eq(Web(s.port).post("/pipeline", body)[0], 400)
        eq(Web(s.port).post("/pipeline", [])[1], [])
        eq(w.ask("GET", "/get/none", Accept="text/plain"), (404, b""))
        eq(w.ask("GET", "/lpush/s/1", Accept="text/plain")[0], 400)
        eq(Web(s.port).ask("DELETE", "/s")[0], 405)
        eq(Web(s.port).ask("GET", "/pipeline")[0], 405)
        eq(Web(s.port).ask("GET", "/get/%zz")[0], 400)
        for c in (["HELLO", 3], ["AUTH", "x"], ["SELECT", 1], ["MULTI"], ["WATCH", "a"], ["SUBSCRIBE", "a"], ["MONITOR"], ["CLIENT", "REPLY", "OFF"], ["CLIENT", "TRACKING", "ON"], ["RESET"], ["QUIT"]):
            code, x = w.post("/", c)
            assert code == 400 and "over HTTP" in x["error"], (c, x)
        eq(w.get("/get/s"), (200, {"result": "x"}))


def test_pipelines_and_transactions():
    with Server() as s:
        w = Web(s.port)
        eq(w.post("/pipeline", [["SET", "x", 1], ["INCR", "x"], ["LPUSH", "x", 1], ["GET", "x"]])[1][1], {"result": 2})
        r = w.post("/pipeline", [["SET", "x", 1], ["LPUSH", "x", 1], ["GET", "x"]])[1]
        eq([list(y)[0] for y in r], ["result", "error", "result"])
        eq(w.post("/multi-exec", [["SET", "k", 5], ["INCR", "k"], ["GET", "k"]]), (200, [{"result": "OK"}, {"result": 6}, {"result": "6"}]))
        r = w.post("/multi-exec", [["SET", "k", 5], ["LPUSH", "k", 1], ["INCR", "k"]])
        eq((r[0], [list(y)[0] for y in r[1]]), (200, ["result", "error", "result"]))
        r = w.post("/multi-exec", [["SET", "k", 99], ["NOPE"]])
        assert r[0] == 400 and "EXECABORT" in r[1]["error"], r
        eq(w.get("/get/k"), (200, {"result": "6"}))
        eq(w.post("/multi-exec", [["SET", "k", 99], ["EXEC"], ["SET", "k", 100]])[0], 400)
        w = Web(s.port)
        eq(w.get("/get/k"), (200, {"result": "6"}))
        # Commands that wait, scripts, and questions about the past all fit in.
        r = w.post("/pipeline", [["EVAL", "return redis.call('incr', KEYS[1])", 1, "k"], ["BLPOP", "none", 0.05], ["GET", "k"], ["HISTORY", "k", "COUNT", 1], ["EVAL", "return {1,'a',{2}}", 0]])[1]
        eq(r[0:3], [{"result": 7}, {"result": None}, {"result": "7"}])
        eq(len(r[3]["result"]), 1)
        eq(r[4], {"result": [1, "a", [2]]})
        eq(w.post("/multi-exec", [["EVAL", "return redis.call('incr', KEYS[1])", 1, "k"], ["GET", "k"]]), (200, [{"result": 8}, {"result": "8"}]))
        big = [["SET", f"k{i}", "v" * (i % 100)] for i in range(5000)]
        eq(w.post("/pipeline", big)[1], [{"result": "OK"}] * 5000)
        eq(w.get("/dbsize")[1]["result"], 5002)


def test_waiting_for_something():
    with Server() as s:
        w, x = Web(s.port), Web(s.port)
        w.send("POST", "/", b'["BLPOP","q",5]')
        w.send("GET", "/get/after")  # comes in while the first one waits
        until(lambda: s.client().call("client", "list").decode().count("cmd=blpop") == 1)
        x.get("/set/after/1")
        eq(x.get("/rpush/q/job"), (200, {"result": 1}))
        eq(json.loads(w.reply()[1]), {"result": ["q", "job"]})
        eq(json.loads(w.reply()[1]), {"result": "1"})
        w.send("GET", "/blpop/q/0")
        until(lambda: b"blocked_clients:1" in s.client().call("info", "clients"))
        w.s.close()
        until(lambda: b"blocked_clients:0" in s.client().call("info", "clients"))
        x.get("/rpush/q/kept")
        eq(x.get("/llen/q"), (200, {"result": 1}))


def test_a_pause_holds_writes():
    with Server() as s:
        c, w, x = s.client(), Web(s.port), Web(s.port)
        eq(w.get("/set/a/1"), (200, {"result": "OK"}))
        for path, body, want in (("/", b'["INCR","a"]', {"result": 2}), ("/pipeline", b'[["GET","a"],["INCR","a"],["INCR","a"]]', [{"result": "2"}, {"result": 3}, {"result": 4}]),
                                 ("/multi-exec", b'[["INCR","a"],["GET","a"]]', [{"result": 5}, {"result": "5"}])):
            was = c.call("get", "a")
            eq(c.call("client", "pause", 60000, "write"), "OK")
            w.send("POST", path, body)
            time.sleep(0.05)
            eq(x.get("/get/a"), (200, {"result": was.decode()}))
            eq(c.call("client", "unpause"), "OK")
            eq(json.loads(w.reply()[1]), want)
        c.call("client", "pause", 60000)
        w.send("GET", "/get/a")
        w.s.settimeout(0.05)
        try: assert False, w.reply()
        except TimeoutError: pass
        w.s.settimeout(10)
        c.call("client", "unpause")
        eq(json.loads(w.reply()[1]), {"result": "5"})


def test_base64_answers():
    with Server() as s:
        w = Web(s.port)
        e = {"Upstash_Encoding": "base64"}
        eq(w.get("/set/a/OK", **e), (200, {"result": "OK"}))
        eq(w.get("/get/a", **e), (200, {"result": base64.b64encode(b"OK").decode()}))
        w.ask("POST", "/set/b", bytes(range(256)))
        eq(base64.b64decode(w.get("/get/b", **e)[1]["result"]), bytes(range(256)))
        eq(w.post("/", ["LRANGE", "none", 0, 1], **e), (200, {"result": []}))
        w.get("/rpush/l/x/OK")
        eq(w.get("/lrange/l/0/-1", **e)[1]["result"], ["eA==", "T0s="])


def test_bodies_in_pieces():
    with Server() as s:
        w = Web(s.port)
        msg = b'POST /set/k HTTP/1.1\r\nHost: localhost\r\nContent-Length: 5\r\n\r\nhelloGET /get/k HTTP/1.1\r\nHost: localhost\r\n\r\n'
        for cut in range(1, len(msg)):
            w.raw(msg[:cut]); time.sleep(0.0005); w.raw(msg[cut:])
            eq(w.reply()[0], 200)
            eq(w.reply()[1], b'{"result":"hello"}')
        chunk = b"POST / HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: chunked\r\n\r\n4;x=y\r\n[\"EC\r\nA\r\nHO\",\"hey\"]\r\n0\r\nTrailer: 1\r\n\r\nGET /ping HTTP/1.1\r\nHost: localhost\r\n\r\n"
        for cut in range(1, len(chunk)):
            w.raw(chunk[:cut]); time.sleep(0.0005); w.raw(chunk[cut:])
            eq(w.reply()[1], b'{"result":"hey"}')
            eq(w.reply()[1], b'{"result":"PONG"}')
        w.send("POST", "/set/big", None, Content_Length="3000000", Expect="100-continue")
        eq(w.head()[0], 100)
        w.raw(b"x" * 1_000_000); time.sleep(0.05); w.raw(b"y" * 2_000_000)
        eq(w.reply(), (200, b'{"result":"OK"}'))
        eq(len(w.ask("GET", "/get/big", Accept="application/octet-stream")[1]), 3_000_000)
        eq(w.ask("HEAD", "/get/big"), (200, b""))
        eq(w.h["content-length"], str(3_000_000 + len('{"result":""}')))


def in_chunks(body, r, most=0):
    """The same body in chunks of its own sizes, some with an extension."""
    out, i = [], 0
    while i < len(body):
        n = r.randint(1, most or len(body)); x = body[i:i + n]; i += len(x)
        out.append(b"%x%s\r\n%s\r\n" % (len(x), b";a=b" if r.randrange(3) == 0 else b"", x))
    return b"".join(out) + b"0\r\n" + (b"Trailer: 1\r\n" if r.randrange(3) == 0 else b"") + b"\r\n"


def test_chunks_however_they_arrive():
    """What comes of a body does not depend on how it is sent: whole, in chunks, and the chunks cut anywhere."""
    r = random.Random(int(os.environ.get("SEED", 1)))
    post = lambda path, more: b"POST %s HTTP/1.1\r\nHost: localhost\r\n%s\r\n\r\n" % (path, more)
    with Server("--client-query-buffer-limit", "4kb") as s:
        w = Web(s.port)
        for i in range(60):
            path, body = r.choice(((b"/", json.dumps(["ECHO", "x\r\n0\r\n\r\n" * r.randint(1, 9)]).encode()), (b"/pipeline", b'[["SET","a","1"],["GET","a"]]'), (b"/set/k", os.urandom(r.randint(1, 60))), (b"/", b"no json"), (b"/nope", b"x")))
            plain = Web(s.port); plain.raw(post(path, b"Content-Length: %d" % len(body)) + body)
            d = post(path, b"Transfer-Encoding: chunked") + in_chunks(body, r, 30); want = plain.reply()
            cuts = range(1, len(d)) if i < 6 else [sorted(r.sample(range(1, len(d)), min(len(d) - 1, r.randint(1, 8)))) for _ in range(6)]
            for c in cuts:
                c = [0, *([c] if isinstance(c, int) else c), len(d)]
                for a, b in zip(c, c[1:]): w.raw(d[a:b]); time.sleep(0.0005)
                eq((path, body, c, w.reply()), (path, body, c, want))
                if w.h.get("connection") == "close": assert w.closed(); w = Web(s.port)
        # Two after the other, the second one cut in the middle of a chunk. Then the last chunk alone, and its end byte by byte.
        d = post(b"/", b"Transfer-Encoding: chunked") + b'e\r\n["ECHO","one"]\r\n0\r\n\r\n'
        w.raw(d + d[:-20]); eq(w.reply()[1], b'{"result":"one"}'); time.sleep(0.01); w.raw(d[-20:-5]); time.sleep(0.01)
        for i in range(5): w.raw(d[len(d) - 5 + i:len(d) - 4 + i]); time.sleep(0.002)
        eq(w.reply()[1], b'{"result":"one"}'); eq(w.get("/ping"), (200, {"result": "PONG"}))
        # Refused half way: more than is allowed, a chunk that is none, one that is longer than it says, and one that says how long in too many digits.
        part = b"400\r\n" + b"x" * 1024 + b"\r\n"
        for more, code in ((part * 3 + b"401\r\n", 413), (part + b"fff\r\n", 413), (part + b"zz\r\n", 400), (part + b"2\r\nabc\r\n", 400), (part + b"0000000001\r\n", 400), (part + b"1" + b";" * 200, 400), (part + b"\r\n", 400)):
            w = Web(s.port); w.raw(post(b"/set/k", b"Transfer-Encoding: chunked")); time.sleep(0.005)
            for i in range(0, len(more), 700): w.raw(more[i:i + 700]); time.sleep(0.002)
            eq((more[-9:], w.reply()[0]), (more[-9:], code)); assert w.closed()
        w = Web(s.port); w.raw(post(b"/set/k", b"Transfer-Encoding: chunked") + part * 3 + b"300\r\n" + b"x" * 0x300 + b"\r\n0\r\n\r\n"); eq(w.reply(), (200, b'{"result":"OK"}')); eq(s.conn().call("STRLEN", "k"), 3 * 1024 + 0x300)


def test_long_bodies_in_chunks():
    """Four times as much takes about four times as long."""
    with Server() as s:
        def took(mb):
            x = os.urandom(1 << 16) * (16 * mb); d = b"".join(b"10000\r\n%s\r\n" % x[i:i + 65536] for i in range(0, len(x), 65536)) + b"0\r\n\r\n"; best = 99
            for _ in range(3):
                w = Web(s.port); at = time.time(); w.send("POST", "/set/long", d, Transfer_Encoding="chunked"); eq(w.reply(), (200, b'{"result":"OK"}')); best = min(best, time.time() - at)
            eq(w.ask("GET", "/get/long", Accept="application/octet-stream")[1] == x, True)
            return best
        little = took(8); assert took(32) < 12 * little + 0.5


def test_connections_stay_or_go():
    with Server() as s:
        w = Web(s.port)
        for i in range(100): eq(w.get(f"/incr/n")[1]["result"], i + 1)
        eq(w.get("/ping", Connection="close"), (200, {"result": "PONG"}))
        assert w.closed()
        w = Web(s.port)
        w.raw(b"GET /ping HTTP/1.0\r\n\r\n")
        eq(w.reply()[1], b'{"result":"PONG"}')
        assert w.closed()
        w = Web(s.port)
        w.raw(b"GET /ping HTTP/1.0\r\nConnection: keep-alive\r\nHost: localhost\r\n\r\n" * 2)
        eq(w.reply()[1], b'{"result":"PONG"}')
        eq(w.reply()[1], b'{"result":"PONG"}')
        # The Redis protocol, typed by hand, is still understood.
        r = socket.create_connection(("127.0.0.1", s.port)); r.sendall(b"GET n\r\nPOST x\r\n")
        until(lambda: r.recv(100).startswith(b"$3\r\n100\r\n"))


def test_nonsense_is_turned_down():
    with Server() as s:
        bad = [b"GET /ping HTTP/1.1\r\n\r\n", b"GET ping HTTP/1.1\r\nHost: localhost\r\n\r\n", b"GET /ping HTTP/1.1\r\nHost: a\r\nHost: b\r\n\r\n",
               b"GET /ping HTTP/1.1\r\nHost : a\r\n\r\n", b"GET /ping HTTP/1.1\r\nHost: a\r\n folded\r\n\r\n",
               b"POST / HTTP/1.1\r\nHost: localhost\r\nContent-Length: -1\r\n\r\n", b"POST / HTTP/1.1\r\nHost: localhost\r\nContent-Length: +5\r\n\r\nhello",
               b"POST / HTTP/1.1\r\nHost: localhost\r\nContent-Length: 5\r\nContent-Length: 6\r\n\r\nhello",
               b"POST / HTTP/1.1\r\nHost: localhost\r\nContent-Length: 5\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
               b"POST / HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: gzip, chunked\r\n\r\n0\r\n\r\n",
               b"POST / HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\n\r\n",
               b"POST / HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: chunked\r\n\r\nfffffffffffffffff\r\n\r\n",
               b"POST / HTTP/1.1\r\nHost: localhost\r\nContent-Length: 99999999999999999999\r\n\r\n",
               b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n", b"GET /ping HTTP/1.1\r\nHost: localhost\r\n" + b"X: y\r\n" * 10000 + b"\r\n"]
        for b in bad:
            w = Web(s.port); w.raw(b)
            code, body = w.reply()
            assert 400 <= code <= 505, (b[:80], code, body)
            assert "error" in json.loads(body), body
            assert w.closed(), b[:80]
        r = random.Random(int(os.environ.get("SEED", 1)))
        good = b'POST /pipeline HTTP/1.1\r\nHost: localhost\r\nContent-Length: 36\r\nConnection: close\r\n\r\n[["SET","a",1],["GET","a"],["PING"]]'
        for _ in range(1500):
            b = bytearray(good)
            for _ in range(r.randint(1, 4)):
                i = r.randrange(len(b)); k = r.randrange(3)
                if k == 0: b[i] = r.randrange(256)
                elif k == 1: del b[i:i + r.randint(1, 9)]
                else: b[i:i] = bytes(b[r.randrange(len(b)):][:r.randint(1, 20)])
            w = Web(s.port); w.raw(bytes(b)); w.s.shutdown(socket.SHUT_WR); w.s.settimeout(5)
            while w.s.recv(65536): pass
        eq(Web(s.port).get("/ping")[1], {"result": "PONG"})


def test_no_commands_hidden_in_requests():
    """A web page can have a browser send almost anything to this server. None of it may be read as commands."""
    with Server() as s:
        c = s.conn(); hidden = b"SET stolen 1\r\n*3\r\n$3\r\nSET\r\n$6\r\nstolen\r\n$1\r\n1\r\n"
        for first in (b"POST / HTTP/1.1", b"POST / HTTP/1.12", b"POST / HTTP/3", b"POST /", b"PUT / HTTP/9.9", b"GET / HTTP/", b"BREW / http/1.1", b"POST /" + b"a" * 70000 + b" HTTP/1.1", b"post / x"):
            for head in (b"Host: x\r\n", b"HOST: x\r\nContent-Length: -1\r\n", b"Content-Length: 5\r\nHost: x\r\n"):
                w = Web(s.port); w.raw(first + b"\r\n" + head + b"\r\n" + hidden)
                w.s.settimeout(5); d = b""
                while x := w.s.recv(65536): d += x
                eq((first, head, c.call("exists", "stolen")), (first, head, 0))
                if b"HTTP" in first: assert d.startswith(b"HTTP/1.1 4") or d.startswith(b"HTTP/1.1 5"), d


def push(s, d, secs=8, slowly=False):
    """Sends until it is all gone, or nobody wants it. Answers how much went, and what ended it."""
    n = 0; s.settimeout(secs)
    try:
        while n < len(d):
            n += s.send(d[n:n + 65536])
            if slowly: time.sleep(0.0001)
    except OSError as e: return n, type(e).__name__
    return n, ""


def test_refused_while_still_sending():
    """Whoever sends far too much gets to read why it was refused, and nobody waits for a server that no longer listens."""
    for ring in ("yes", "no"):
        with Server("--io-uring", ring, "--client-query-buffer-limit", "1mb") as s:
            for d, code in ((b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 30000000\r\n\r\n" + b"x" * 30_000_000, 413), (b"GET / HTTP/1.1\r\nHost: " + b"y" * 20_000_000, 431), (b"GET /ping HTTP/1.1\r\nHost: x\r\nX: \x00\r\n\r\n" + b"z" * 9_000_000, 400)):
                w = Web(s.port); eq(push(w.s, d), (len(d), "")); eq(w.reply()[0], code); assert w.closed()
            # One that is silent then is not waited for much longer.
            w = Web(s.port); w.raw(b"GET / HTTP/1.1\r\nContent-Length: x\r\n\r\n"); eq(w.reply()[0], 400)
            c = s.conn(); until(lambda: c.call("client", "list").count(b"\n") == 2, 3); until(lambda: c.call("client", "list").count(b"\n") == 1, 9)
            # Cut off in the middle of it, too.
            c.call("config", "set", "client-query-buffer-limit", "512mb")
            for _ in range(8):
                x = socket.create_connection(("127.0.0.1", s.port)); who = []
                t = threading.Thread(target=lambda: who.append(push(x, b"*2\r\n$4\r\nECHO\r\n$400000000\r\n" + b"x" * 400_000_000, slowly=True))); t.start()
                until(lambda: c.call("client", "list").count(b"\n") == 2); time.sleep(random.random() / 20)
                eq(c.call("client", "kill", "type", "normal"), 1); t.join(3); assert not t.is_alive() and who[0][1], who; x.close()


def test_passwords():
    with Server("--requirepass", "s3cret") as s:
        w = Web(s.port)
        code, x = w.get("/get/a")
        assert code == 401 and "NOAUTH" in x["error"], x
        assert w.closed()
        for h in ("Bearer nope", "Bearer ", "Basic !!!", "Basic " + base64.b64encode(b"default:x").decode(), "s3cret", "Digest s3cret"):
            eq(Web(s.port).get("/get/a", Authorization=h)[0], 401)
        w = Web(s.port)
        ok = {"Authorization": "Bearer s3cret"}
        eq(w.get("/set/a/1", **ok)[0], 200)
        eq(w.get("/get/a", **ok), (200, {"result": "1"}))
        eq(w.get("/get/a", Authorization="Basic " + base64.b64encode(b"default:s3cret").decode()), (200, {"result": "1"}))
        eq(w.post("/", ["ACL", "SETUSER", "bob", "on", ">pw:1", "~b*", "+get", "+set"], **ok)[0], 200)
        bob = {"Authorization": "Basic " + base64.b64encode(b"bob:pw:1").decode()}
        eq(w.get("/set/b1/x", **bob)[0], 200)
        eq(w.get("/get/a", **bob)[0], 403)
        eq(w.get("/del/b1", **bob)[0], 403)
        eq(w.ask("GET", "/metrics", **bob)[0], 403)
        # For clients that know bearer tokens only, a token can name the user.
        eq(w.get("/get/b1", Authorization="Bearer bob:pw:1"), (200, {"result": "x"}))
        eq(w.get("/get/a", Authorization="Bearer bob:pw:1")[0], 403)
        for t in ("bob:nope", "eve:s3cret", "bob:", ":s3cret"): eq(Web(s.port).get("/get/b1", Authorization="Bearer " + t)[0], 401)
        # And a password can look like that by chance.
        eq(s.client("s3cret").call("config", "set", "requirepass", "bob:pw:2"), "OK")
        eq(Web(s.port).get("/get/a", Authorization="Bearer bob:pw:2"), (200, {"result": "1"}))
        eq(Web(s.port).get("/get/a", Authorization="Bearer bob:pw:1")[0], 403)
        eq(Web(s.port).get("/get/a", Authorization="Bearer bob:pw:3")[0], 401)
        eq(s.client("bob:pw:2").call("config", "set", "requirepass", "s3cret"), "OK")
        # What one request may do says nothing about the next.
        eq(w.get("/get/b1")[0], 401)
        w = Web(s.port)
        eq(w.get("/get/a", **ok)[0], 200)
        eq(s.client("s3cret").call("config", "set", "requirepass", "other"), "OK")
        eq(w.get("/get/a", **ok)[0], 401)
        eq(s.client("other").call("config", "set", "requirepass", "a:b"), "OK")
        eq(Web(s.port).get("/get/a", Authorization="Bearer a:b")[0], 200)
        # Where anybody may come in, naming a user with the wrong password still is no way in.
        eq(s.client("a:b").call("config", "set", "requirepass", ""), "OK")
        eq(Web(s.port).get("/get/b1", Authorization="Bearer bob:nope")[0], 401)
        eq(s.client().call("config", "set", "requirepass", "s3cret"), "OK")
        # The page itself is no secret, and its files are larger than what a stranger may be owed.
        for p in ("/", "/app.js", "/app.css", "/logo.svg", "/health"):
            eq(Web(s.port).ask("GET", p, Accept="text/html")[0], 200)
        # A stranger's body is not even waited for.
        w = Web(s.port); w.send("POST", "/", None, Content_Length="500000000")
        eq(w.reply()[0], 401)


def test_pages_of_other_sites():
    with Server() as s:
        me = f"127.0.0.1:{s.port}"
        eq(Web(s.port).get("/ping", Origin="http://evil.example")[0], 403)
        eq(Web(s.port).get("/ping", Origin="null")[0], 403)
        eq(Web(s.port).get("/ping", Origin=f"http://{me}")[0], 200)
        eq(Web(s.port).get("/ping", Sec_Fetch_Site="cross-site")[0], 403)
        eq(Web(s.port).get("/ping", Sec_Fetch_Site="same-origin")[0], 200)
        eq(Web(s.port).get("/ping", Host="evil.example")[0], 403)
        for h in ("localhost", "[::1]:80", "10.0.0.7:1", "bloodkv:6379", "db.internal", "nas.local"): eq(Web(s.port).get("/ping", Host=h)[0], 200)
        mozilla = {"User_Agent": "Mozilla/5.0"}
        eq(Web(s.port).get("/set/a/1", **mozilla)[0], 405)
        eq(Web(s.port).get("/eval/return%201/0", **mozilla)[0], 405)
        eq(Web(s.port).get("/get/a", **mozilla)[0], 200)
        eq(Web(s.port).post("/", ["SET", "a", 1], **mozilla)[0], 200)
        c = s.client()
        c.call("config", "set", "http-origins", "https://app.example")
        w = Web(s.port)
        eq(w.ask("OPTIONS", "/", Origin="https://app.example", Access_Control_Request_Headers="authorization, x-y")[0], 204)
        eq((w.h["access-control-allow-origin"], w.h["access-control-allow-headers"]), ("https://app.example", "authorization, x-y"))
        eq(w.get("/ping", Origin="https://app.example")[0], 200)
        eq(w.h["access-control-allow-origin"], "https://app.example")
        eq(Web(s.port).get("/ping", Origin="https://app.example.evil")[0], 403)
        c.call("config", "set", "http-hosts", "kv.example")
        eq(Web(s.port).get("/ping", Host="kv.example:443")[0], 200)
        c.call("config", "set", "http", "no")
        eq(Web(s.port).get("/ping")[0], 403)
        eq(c.call("ping"), "PONG")


def test_live_messages():
    with Server() as s:
        w = Web(s.port)
        w.send("GET", "/subscribe/news/more")
        eq(w.head()[0], 200)
        def lines(n):
            while w.buf.count(b"\n\n") < n: w.buf += w.s.recv(65536)
            *a, w.buf = w.buf.split(b"\n\n", n)
            return a
        eq(lines(2), [b"data: subscribe,news,1", b"data: subscribe,more,2"])
        c = s.client()
        eq(c.call("publish", "news", "hi"), 1)
        eq(c.call("publish", "more", "a\nb\r\nc"), 1)
        eq(lines(2), [b"data: message,news,hi", b"data: message,more,a\ndata: b\ndata: c"])
        p = Web(s.port)
        p.send("POST", "/", b'["PSUBSCRIBE","ne*"]', Accept="text/event-stream")
        eq(p.head()[1]["content-type"], "text/event-stream")
        eq(Web(s.port).get("/publish/news/x")[1], {"result": 2})
        until(lambda: b"pmessage,ne*,news,x" in p.s.recv(1000))
        eq(lines(2), [b"data: message,news,x", b":"]) # a sign of life after five quiet seconds
        w.s.close(); p.s.close()
        until(lambda: c.call("pubsub", "numsub", "news") == [b"news", 0] and c.call("pubsub", "numpat") == 0)
        eq(Web(s.port).get("/subscribe")[0], 400)
        c.call("acl", "setuser", "deaf", "on", ">p", "+@all", "~*", "resetchannels")
        eq(Web(s.port).ask("GET", "/subscribe/x", Authorization="Basic " + base64.b64encode(b"deaf:p").decode())[0], 403)


def test_databases():
    with Server() as s:
        w = Web(s.port)
        eq(w.get("/set/k/zero")[0], 200)
        eq(w.get("/set/k/three", X_DB="3")[0], 200)
        eq(w.get("/get/k"), (200, {"result": "zero"}))
        eq(w.get("/get/k", X_DB="3"), (200, {"result": "three"}))
        eq(Web(s.port).get("/get/k", X_DB="99")[0], 400)


def numbers(w):
    """What /metrics says, as Prometheus reads it: a family begins with its type, comes once, and names nothing twice."""
    code, b = w.ask("GET", "/metrics")
    eq((code, w.h["content-type"]), (200, "text/plain; version=0.0.4; charset=utf-8"))
    seen, kinds, now = {}, {}, None
    for l in b.decode().split("\n")[:-1]:
        if l.startswith("# HELP "): continue
        if l.startswith("# TYPE "):
            now, kind = l.split(" ")[2:]
            assert now not in kinds and kind in ("counter", "gauge", "summary"), l
            kinds[now] = kind
            continue
        m = re.fullmatch(r'([a-z_:][a-z0-9_:]*)(\{[a-z_]+="(?:[^"\\]|\\["\\n])*"(?:,[a-z_]+="(?:[^"\\]|\\["\\n])*")*\})? (-?[0-9.e+-]+)', l)
        assert m, l
        assert m[1] == now or kinds[now] == "summary" and m[1] in (now + "_sum", now + "_count"), (now, l)
        assert m[1] + (m[2] or "") not in seen, l
        seen[m[1] + (m[2] or "")] = float(m[3])
    return seen


def test_numbers_for_prometheus():
    with Server() as s, Server() as t:
        w = Web(s.port)
        w.get("/set/a/1"); w.get("/get/a"); w.get("/nope")
        seen = numbers(w)
        eq((seen["bloodkv_up"], seen['bloodkv_commands_total{command="set"}'], seen['bloodkv_db_keys{db="0"}'], seen['bloodkv_errors_total{kind="ERR"}']), (1, 1, 1, 1))
        assert seen["bloodkv_used_memory"] > 0
        # When the history begins is a moment, and nothing to draw a curve of. INFO has it.
        until(lambda: b"history_since:" in s.conn().call("INFO")); assert not [x for x in numbers(w) if "history" in x]
        w = Web(t.port)
        w.get("/replicaof/127.0.0.1/%d" % s.port)
        until(lambda: numbers(w).get("bloodkv_master_link_up") == 1)
        until(lambda: numbers(Web(s.port)).get('bloodkv_replica_up{replica="127.0.0.1:%d"}' % t.port) == 1)
        seen = numbers(Web(s.port))
        eq((seen["bloodkv_connected_slaves"], seen['bloodkv_replica_lag_seconds{replica="127.0.0.1:%d"}' % t.port], seen["bloodkv_sync_full"]), (1, 0, 1))


def test_the_state_in_numbers():
    with Server("--maxmemory-policy", "allkeys-lru") as s, Server() as t:
        w, c = Web(s.port), s.client()
        seen = numbers(w)
        eq([seen["bloodkv_" + x] for x in ("aof_last_write_ok", "aof_last_rewrite_ok", "rdb_last_save_ok")], [1, 1, 1])
        eq(seen['bloodkv_instance_info{maxmemory_policy="allkeys-lru",role="master"}'], 1)
        c.call("REPLICAOF", "127.0.0.1", t.port)
        eq({k: v for k, v in numbers(w).items() if "instance_info" in k}, {'bloodkv_instance_info{maxmemory_policy="allkeys-lru",role="slave"}': 1})


def test_how_long_commands_take_in_numbers():
    with Server("--enable-debug-command", "yes") as s:
        w, c = Web(s.port), s.client()
        def quantiles(cmd):
            """The numbers of one command by quantile, next to what INFO has in microseconds."""
            seen, info = numbers(w), c.call("INFO", "latencystats").decode()
            tag = '{command="%s"' % cmd
            for a, b in (("latency_seconds_count", "total"), ("latency_seconds_sum", "seconds_total")):
                eq(seen["bloodkv_commands_%s%s}" % (a, tag)], seen["bloodkv_commands_%s%s}" % (b, tag)])
            start = 'bloodkv_commands_latency_seconds%s,quantile="' % tag
            line = re.search(r"latency_percentiles_usec_%s:(.*)\r" % re.escape(cmd), info)[1]
            return {k[len(start):-2]: round(v * 1e6, 3) for k, v in seen.items() if k.startswith(start)}, {k: float(v) for k, v in (x.split("=") for x in line.split(","))}
        for i in range(100): c.call("SET", "k", i)
        c.call("CLIENT", "LIST")
        eq(c.call("DEBUG", "SLEEP", "0.02"), "OK")
        for cmd in ("set", "client|list", "debug"):
            ours, info = quantiles(cmd)
            eq(ours, {"0.5": info["p50"], "0.99": info["p99"], "0.999": info["p99.9"]})
        assert 0.02 <= numbers(w)['bloodkv_commands_latency_seconds{command="debug",quantile="0.5"}'] < 1
        # Whatever is asked for, and each once.
        eq(c.call("CONFIG", "SET", "latency-tracking-info-percentiles", "0 12.345678 100 100.0"), "OK")
        ours, info = quantiles("set")
        eq(ours, {"0": info["p0"], "0.12345678": info["p12.345678"], "1": info["p100"]})
        eq(c.call("CONFIG", "SET", "latency-tracking", "no"), "OK")
        eq([k for k in numbers(w) if "latency_seconds" in k], [])


def test_numbers_with_odd_names():
    """A line that Prometheus cannot read costs it all the others, too."""
    with tempfile.TemporaryDirectory(prefix="odd" if WINDOWS else 'od"d\\ {a="b"},\u00e9 ') as d, Server("--backup", d) as s:
        c = s.client()
        for e in ("MY:OWN x", "MY:OWN x", 'MY"ERR x', "MY\\ERR x", "MYERR x", "A=1,count=9 x", "\u00e9}{ x"):
            c.call("EVAL", "return redis.error_reply(ARGV[1])", 0, e)
        seen = numbers(Web(s.port))
        eq({k: v for k, v in seen.items() if k.startswith("bloodkv_errors_total")}, {'bloodkv_errors_total{kind="%s"}' % k: n for k, n in (("MY:OWN", 2), ("MYERR", 3), ("A=1,count=9", 1), ("\u00e9}{", 1))})
        k = next(k for k in seen if k.startswith("bloodkv_backup_info"))
        assert 'destination="%s"' % d.replace("\\", "\\\\").replace('"', '\\"') in k, k


def test_agents():
    with Server() as s:
        w = Web(s.port)
        n = [0]
        def rpc(method, **params):
            n[0] += 1
            code, x = w.post("/mcp", {"jsonrpc": "2.0", "id": n[0], "method": method, "params": params}, Accept="application/json, text/event-stream")
            eq((code, x["jsonrpc"], x["id"]), (200, "2.0", n[0]))
            return x
        def tool(name, **args):
            r = rpc("tools/call", name=name, arguments=args)["result"]
            return r["isError"], r["content"][0]["text"]
        r = rpc("initialize", protocolVersion="2025-03-26", capabilities={}, clientInfo={"name": "t", "version": "1"})["result"]
        eq((r["protocolVersion"], r["serverInfo"]["name"]), ("2025-03-26", "bloodkv"))
        eq(rpc("initialize", protocolVersion="1999-01-01")["result"]["protocolVersion"], "2025-06-18")
        eq(w.ask("POST", "/mcp", b'{"jsonrpc":"2.0","method":"notifications/initialized"}'), (202, b""))
        eq(rpc("ping")["result"], {})
        tools = {t["name"]: t for t in rpc("tools/list")["result"]["tools"]}
        eq(set(tools), {"get", "set", "delete", "find_keys", "key_history", "undo", "sql", "run_command"})
        for t in tools.values(): eq(t["inputSchema"]["type"], "object")
        eq(tool("set", key="note", value="first"), (False, "OK"))
        time.sleep(1.1)
        eq(tool("set", key="note", value={"a": 1}), (False, "OK"))
        eq(tool("get", key="note"), (False, '{"a":1}'))
        eq(len(json.loads(tool("key_history", key="note")[1])), 2)
        made = json.loads(tool("key_history", key="note", ids=True)[1])
        eq([(int(i.split("-")[0]), x) for i, x in made], [(t, x) for t, x in json.loads(tool("key_history", key="note")[1])])
        eq((tool("undo", key="note", when=made[1][0]), tool("get", key="note"), tool("undo", key="note", when=made[0][0])[0]), ((False, "OK"), (False, "first"), False))
        eq((tool("get", key="note"), tool("undo", key="note", when=made[0][0] + "9")[0]), ((False, '{"a":1}'), True))
        eq(tool("undo", key="note", when="-1s")[0], False)
        eq(tool("get", key="note"), (False, "first"))
        eq(tool("run_command", command=["HSET", "h", "f", "v"]), (False, "1"))
        eq(tool("run_command", command="HSET h g 'two words'"), (False, "1"))
        eq(tool("get", key="h"), (False, '{"f":"v","g":"two words"}'))
        tool("run_command", command=["FT.SUGADD", "words", "desk lamp", "5"])
        eq(json.loads(tool("get", key="words")[1])[0], "desk lamp")
        eq(tool("delete", keys=["words"]), (False, "1"))
        eq(tool("run_command", command=["EVAL", "return 'lua'", "0"]), (False, "lua"))
        for i in range(30): tool("set", key=f"many:{i}", value="x", ttl_seconds=100)
        eq(len(json.loads(tool("find_keys", pattern="many:*")[1])), 30)
        eq(len(json.loads(tool("find_keys", pattern="many:*", limit=7)[1])), 7)
        eq(tool("delete", keys=["note", "h", "none"]), (False, "2"))
        eq(tool("get")[0], True)
        eq(tool("run_command", command=["NOPE"])[0], True)
        eq(rpc("tools/call", name="nope", arguments={})["error"]["code"], -32602)
        eq(rpc("resources/list")["error"]["code"], -32601)
        eq(w.post("/mcp", b"{")[1]["error"]["code"], -32700)
        eq(w.post("/mcp", b"[]")[1]["error"]["code"], -32600)
        eq(Web(s.port).ask("GET", "/mcp")[0], 405)


def test_an_agent_with_a_user_of_its_own():
    """The user that docs/http.md suggests: every tool works, and nothing of others is read or lost."""
    line = next(l for l in open(os.path.join(os.path.dirname(__file__), "../../docs/http.md"), encoding="utf8") if l.startswith("ACL SETUSER agent "))
    with Server("--appendonly", "yes") as s:
        c, w = s.client(), Web(s.port); eq(c.call("SET", "other", "theirs"), "OK"); eq(c.call(*line.split()), "OK")
        def tool(name, **args):
            r = w.post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}, Authorization="Bearer agent:secret")[1]["result"]
            return r["isError"], r["content"][0]["text"]
        eq(tool("set", key="agent:a", value="first"), (False, "OK")); time.sleep(0.05); t = str(int(time.time() * 1000)); time.sleep(0.05); eq(tool("set", key="agent:a", value="second"), (False, "OK"))
        eq(tool("get", key="agent:a"), (False, "second")); eq(len(json.loads(tool("key_history", key="agent:a")[1])), 2); eq(tool("undo", key="agent:a", when=t)[0], False); eq(tool("get", key="agent:a"), (False, "first"))
        eq(json.loads(tool("sql", query="SELECT * FROM strings('*')")[1])["rows"], [["agent:a", "first"]]); eq(tool("run_command", command=["APPEND", "agent:a", "!"]), (False, "6")); eq(sorted(json.loads(tool("find_keys")[1])), ["agent:a", "other"])
        for x in (("get", dict(key="other")), ("set", dict(key="other", value="x")), ("delete", dict(keys=["other"])), ("key_history", dict(key="other")), ("undo", dict(key="other", when=t)), ("sql", dict(query="SELECT * FROM 'x.csv'"))): eq((x, tool(x[0], **x[1])[0]), (x, True))
        for x in ("FLUSHALL", "FLUSHDB", "SWAPDB 0 1", "KEYS *", "INFO", "CONFIG GET *", "ACL LIST", "CLIENT LIST", "SHUTDOWN", "SAVE", "RENAME agent:a other", "COPY other agent:b"): assert "NOPERM" in tool("run_command", command=x.split())[1], x
        # Functions belong to everybody: it calls what is there, for its own keys, and changes none.
        lib = "#!lua name=lib\nredis.register_function('put', function(k, a) return redis.call('SET', k[1], a[1]) end)\nredis.register_function('sly', function(k, a) return redis.call('SET', a[1], 'x') end)"
        eq(c.call("FUNCTION", "LOAD", lib), b"lib"); had = c.call("FUNCTION", "LIST", "WITHCODE")
        for x in (["LOAD", "REPLACE", lib + " "], ["DELETE", "lib"], ["FLUSH"], ["RESTORE", "x", "FLUSH"]): assert "NOPERM" in tool("run_command", command=["FUNCTION", *x])[1], x
        eq(tool("run_command", command=["FCALL", "put", "1", "agent:b", "1"]), (False, "OK")); eq(tool("run_command", command=["FCALL", "put", "1", "other", "x"])[0], True); eq(tool("run_command", command=["FCALL", "sly", "0", "other"])[0], True)
        eq(c.call("FUNCTION", "LIST", "WITHCODE"), had); eq(c.call("GET", "agent:b"), b"1")
        eq(tool("delete", keys=["agent:a"]), (False, "1")); eq(c.call("GET", "other"), b"theirs")


def test_agents_read_every_kind_of_key():
    """A hash is an object, a set a list. Of what is large they get a part, which says so, and how to get the rest."""
    with Server() as s:
        w, c = Web(s.port), s.conn()
        def tool(name, **args):
            r = w.post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})[1]["result"]; eq(r["isError"], False); return [x["text"] for x in r["content"]]
        get = lambda k: tool("get", key=k)
        c.call("HSET", "rug", "price", "74.9", "name", "rug"); c.call("HSET", "odd", 'a "b"', "", "", "ä\n", "1", "{}"); c.call("HSET", "one", "f", "v"); c.call("SADD", "set", "x", "y z"); c.call("SADD", "ints", 3, 1, 2)
        c.call("RPUSH", "list", "a", "b"); c.call("ZADD", "zset", 1, "ann", 2.5, "bob"); c.call("XADD", "log", "1-1", "f", "v"); c.call("TS.ADD", "ts", 1000, 1.5); c.call("FT.SUGADD", "words", "desk lamp", 4); c.call("JSON.SET", "doc", "$", '{"a":[1,2]}')
        c.call("SET", "text", "0"); c.call("BF.RESERVE", "bloom", 0.01, 100); c.call("TOPK.RESERVE", "top", 3); c.call("TOPK.ADD", "top", "a", "a", "b"); c.call("VADD", "vec", "VALUES", 2, 1, 2, "el"); c.call("GEOADD", "map", 13.4, 52.5, "berlin")
        eq(get("rug"), ['{"price":"74.9","name":"rug"}']); eq(get("odd"), ['{"a \\"b\\"":"","":"ä\\n","1":"{}"}']); eq(get("one"), ['{"f":"v"}']); eq(get("set"), ['["x","y z"]']); eq(get("ints"), ['["3","1","2"]'])
        eq(get("list"), ['["a","b"]']); eq(get("zset"), ['["ann","1","bob","2.5"]']); eq(get("log"), ['[["1-1",["f","v"]]]']); eq(get("ts"), ['[[1000,"1.5"]]']); eq(json.loads(get("words")[0])[0], "desk lamp"); eq(get("doc"), ['{"a":[1,2]}'])
        eq(get("text"), ["0"]); eq(get("none"), ["null"]); eq(json.loads(get("bloom")[0])[:2], ["Capacity", 100]); eq(get("top"), ['["a",2,"b",1]']); eq(json.loads(get("vec")[0])[:2], ["quant-type", "int8"]); eq(json.loads(get("map")[0])[0], "berlin")
        # Exactly as many as are shown, one more, and very many.
        for n in (199, 200, 201, 5000):
            k = f":{n}"; names = [f"m{i:05}" for i in range(n)]
            c.call("HSET", "h" + k, *[x for m in names for x in (m, "v" + m)]); c.call("SADD", "s" + k, *names); c.call("RPUSH", "l" + k, *names); c.call("ZADD", "z" + k, *[x for i, m in enumerate(names) for x in (i, m)])
            for i, m in enumerate(names[:900]): c.send("XADD", "x" + k, f"{i + 1}-1", "f", m); c.send("TS.ADD", "t" + k, 1000 + i, i); c.send("FT.SUGADD", "w" + k, m, i + 1)
            for _ in range(3 * min(n, 900)): c.read()
            total = min(n, 900)
            for t, all_of in (("h", {m: "v" + m for m in names}), ("s", names), ("l", names), ("z", [x for i, m in enumerate(names) for x in (m, str(i))]), ("x", [[f"{i + 1}-1", ["f", m]] for i, m in enumerate(names[:900])]), ("t", [[1000 + i, str(i)] for i in reversed(range(total))]), ("w", None)):
                r = get(t + k); got = json.loads(r[0]); each = 2 if t in "zw" else 1; whole = len(got) // each >= (total if t in "xtw" else n)
                eq((t, n, len(r)), (t, n, 1 if whole else 2)); assert not whole or len(got) // each == (total if t in "xtw" else n); assert n > 200 or whole
                if all_of and t in "hs": assert all(m in all_of and (t == "s" or all_of[m] == got[m]) for m in got) and (not whole or sorted(got) == names), (t, n)
                elif all_of: eq(got, all_of[:200 * each])
                if whole: continue
                # The remark is right: so many are shown, its first command counts them all, and the other one goes on.
                assert f"Only {'the newest ' if t == 't' else ''}{len(got) // each} of its items are shown" in r[1], r[1]
                count, more = [json.loads(x) for x in re.findall(r"\[.*?\]", r[1])]; eq(len(got) // each, 200); rest = c.call(*more)
                if t != "t": eq(c.call(*count), total if t in "xw" else n)
                else: eq(c.call(*count)[1], total)
                if t in "hs": rest = [x.decode() for x in rest[1]]; eq((len(rest), set(rest[::2] if t == "h" else rest) & set(got)), (min(n - 200, 200) * (2 if t == "h" else 1), set()))
                elif t in "lz": eq([x.decode() for x in rest], all_of[200 * each:400 * each])
                elif t == "x": eq([x[0].decode() for x in rest], [x[0] for x in all_of[200:400]])
                elif t == "t": eq([x[0] for x in rest], [x[0] for x in all_of[200:400]])
                else: eq([x.decode() for x in rest][:400:2], got[::2]); assert len(rest) == 2 * min(total, 1000)
        eq([len(get(t + ":5000")) for t in "hslzxtw"], [2] * 7)
        # Turned down as before.
        eq(w.post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get", "arguments": {"key": 1}}})[1]["result"]["content"][0]["text"], "null")


def test_agents_get_the_beginning_of_what_is_long():
    """An agent pays for every word. So long values come shortened in the history of a key, which says so, and there are ways to all of it."""
    with Server() as s:
        w, c = Web(s.port), s.conn(); long = "ä" * 700 + "z"  # 1401 bytes: one of the letters is cut in two
        for v in ("x" * 1000, long, "short"): c.call("SET", "page", v)
        c.call("HSET", "h", "f", long, "g", "y" * 1001)
        def ask(**args):
            r = w.post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "key_history", "arguments": args}})[1]["result"]; eq(r["isError"], False)
            eq({x["type"] for x in r["content"]}, {"text"}); return json.loads(r["content"][0]["text"]), [x["text"] for x in r["content"][1:]]
        plain = [[t, [x.decode() for x in a]] for t, a in c.call("HISTORY", "page")]
        # What is short looks as it always has, next to something long as well.
        got, more = ask(key="page"); eq((got[0], got[2]), (plain[0], plain[2])); eq(got[1], [plain[1][0], ["SET", "page", "ä" * 500], {"shortened": True, "bytes_in_full": [3, 4, 1401]}])
        eq(len(more), 1); assert "1000 bytes" in more[0] and '"full": true' in more[0] and "ASOF" in more[0], more
        eq(ask(key="page", limit=1), (plain[:1], [])); eq(ask(key="none"), ([], []))
        eq(ask(key="h")[0][0][1:], [["HSET", "h", "f", "ä" * 500, "g", "y" * 1000], {"shortened": True, "bytes_in_full": [4, 1, 1, 1401, 1, 1001]}])
        eq(ask(key="page", full=True), (plain, [])); eq(ask(key="page", full=False), (got, more))
        named = ask(key="page", ids=True)[0]; eq([x[1:] for x in named], [x[1:] for x in got]); eq(int(named[1][0].split("-")[0]), got[1][0])
        # As the remark says: this one change, whole.
        eq(c.call("ASOF", named[1][0], "GET", "page").decode(), long)
        r = w.post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})[1]["result"]["tools"]; t = {x["name"]: x for x in r}["key_history"]
        assert all(x in t["description"] for x in ("shortened", '["ASOF", id, "GET", key]', "ids", "full")) and t["inputSchema"]["properties"]["full"]["type"] == "boolean", t
        c.call("SETBIT", "bits", 20_000, 1); c.call("SET", "bits", b"\xff\x80" * 900); got, more = ask(key="bits"); eq((got[0][2], len(more)), ({"shortened": True, "bytes_in_full": [3, 4, 1800]}, 1))
        c.call("CONFIG", "SET", "appendonly", "no"); until(lambda: isinstance(c.call("HISTORY", "page"), Err))
        r = w.post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "key_history", "arguments": {"key": "page"}}})[1]["result"]; eq((r["isError"], "appendonly" in r["content"][0]["text"], len(r["content"])), (True, True, 1))


def test_back_to_a_key_whose_time_is_over():
    """It comes back without its old end. Programs and agents are told."""
    with Server() as s:
        w, c, said = Web(s.port), s.conn(), "OK, without an expiry: the old one has passed"
        for k in "abcdef": c.call("SET", k, "v", "PX", 100)
        c.call("SET", "far", "v", "EX", 600); time.sleep(0.03); t = int(time.time() * 1000); until(lambda: c.call("EXISTS", *"abcdef") == 0)
        undo = lambda k: w.post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "undo", "arguments": {"key": k, "when": str(t)}}})[1]["result"]
        eq(w.get("/revert/a/%d" % t), (200, {"result": said})); eq(w.post("/", ["REVERT", "b", t]), (200, {"result": said})); eq(w.ask("GET", "/revert/c/%d" % t, Accept="text/plain"), (200, said.encode()))
        eq(w.post("/pipeline", [["REVERT", "d", t], ["TTL", "d"], ["REVERT", "far", t]]), (200, [{"result": said}, {"result": -1}, {"result": "OK"}]))
        eq(w.get("/revert/e/%d" % t, Upstash_Encoding="base64"), (200, {"result": base64.b64encode(said.encode()).decode()}))
        eq([(x["isError"], [y["text"] for y in x["content"]]) for x in map(undo, ("f", "far", "none"))], [(False, [said]), (False, ["OK"]), (False, ["OK"])])
        eq((c.call("MGET", *"abcdef"), {c.call("TTL", k) for k in "abcdef"}), ([b"v"] * 6, {-1}))
        # So do fields of a hash. A lock does not come back.
        c.call("HSET", "h", "f", 1, "g", 2); c.call("HPEXPIRE", "h", 60, "FIELDS", 1, "f"); c.call("LOCK", "l", "ann", 60); time.sleep(0.02); t = int(time.time() * 1000); time.sleep(0.08)
        some, none = "OK, 1 field without an expiry: the old one has passed", "OK, but the lock is not back: its time has passed"
        eq([w.get("/revert/%s/%d" % (k, t)) for k in "hl"], [(200, {"result": some}), (200, {"result": none})]); eq(w.get("/hgetall/h")[1], {"result": ["f", "1", "g", "2"]} if c.call("HKEYS", "h")[0] == b"f" else {"result": ["g", "2", "f", "1"]})
        eq([(x["isError"], [y["text"] for y in x["content"]]) for x in map(undo, "hl")], [(False, [some]), (False, [none])]); eq(c.call("EXISTS", "l"), 0)
        # Nor does it leave somebody who has it now. That is an error.
        c.call("LOCK", "l", "ann", 600_000); time.sleep(0.02); t = int(time.time() * 1000); c.call("UNLOCK", "l", "ann"); mine = c.call("LOCK", "l", "ben", 600_000)
        held = "ERR somebody holds this lock now, and REVERT does not take it from them: wait until they release it or its time is over"
        eq((w.get("/revert/l/%d" % t), w.post("/pipeline", [["REVERT", "l", t]])), ((400, {"error": held}), (200, [{"error": held}]))); x = undo("l"); eq((x["isError"], json.loads(x["content"][0]["text"])), (True, {"error": held})); eq(c.call("LOCKINFO", "l")[3], mine)


def test_many_at_once():
    with Server() as s:
        bad = []
        def go(k):
            try:
                w = Web(s.port)
                for i in range(200):
                    if w.post("/pipeline", [["INCR", "all"], ["SET", f"k{k}", i], ["EVAL", "return redis.call('get', KEYS[1])", 1, f"k{k}"]])[1][2] != {"result": str(i)}: bad.append(k)
            except Exception as e: bad.append(e)
        ts = [threading.Thread(target=go, args=(k,)) for k in range(16)]
        [t.start() for t in ts]; [t.join() for t in ts]
        eq(bad, [])
        eq(Web(s.port).get("/get/all"), (200, {"result": "3200"}))


if __name__ == "__main__": main(globals(), Server)
