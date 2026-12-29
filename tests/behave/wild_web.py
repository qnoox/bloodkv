#!/usr/bin/env python3
"""Random HTTP: requests that are fine, with others behind them that are cut off, bent, too long or doubled. Those that are
fine get their answers, in order; whatever comes back is HTTP; nothing hidden in a request runs; and the server lives."""
import json, os, random, re, socket
from rig import Server, eq, main
from web import Web

SEED, TIMES = int(os.environ.get("SEED", 1)), int(os.environ.get("TIMES", 1500))
HIDDEN = b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 28\r\n\r\n[\"SET\", \"smuggled\", \"yes\" ]"
KNOWN = {200, 202, 204, 400, 401, 403, 404, 405, 406, 408, 411, 413, 414, 415, 426, 431, 501, 505}


def lines(verb, path, head, body): return ("%s %s HTTP/1.1\r\n" % (verb, path)).encode() + b"".join(b"%s: %s\r\n" % h for h in head) + b"\r\n" + body


def in_chunks(rnd, body):
    out = b""
    while body:
        n = rnd.randrange(1, len(body) + 1); ext = rnd.choice([b"", b"", b";a=b"])
        out += (b"%x" % n if rnd.random() < 0.5 else b"%X" % n) + ext + b"\r\n" + body[:n] + b"\r\n"; body = body[n:]
    return out + b"0\r\n" + rnd.choice([b"", b"X-After: 1\r\n"]) + b"\r\n"


def fine(rnd, no):
    """A request that is as it should be, and what has to come back."""
    text = rnd.choice(["x", "", "é" * 40, "\r\n\r\n", HIDDEN.decode(), "a" * rnd.choice([10, 1000, 70000])]) + str(no)
    head = [(b"Host", b"localhost")] + rnd.choice([[], [(b"X-Something", b"v" * rnd.randrange(300))], [(b"accept", b"*/*"), (b"User-Agent", b"test")]])
    how = rnd.randrange(6)
    if how == 0: return lines("GET", "/echo/n%d" % no, head, b""), {"result": "n%d" % no}
    if how == 1: return lines("GET", "/get/none%d" % no, head, b""), {"result": None}
    one, want = ["ECHO", text], {"result": text}
    if how == 5: one, want, path = [one, ["ECHO", no], ["NOPE"]], None, "/pipeline"
    else: path = "/"
    body = json.dumps(one, ensure_ascii=rnd.random() < 0.5).encode()
    if rnd.random() < 0.3: d = lines("POST", path, head + [(b"Transfer-Encoding", b"chunked")], in_chunks(rnd, body))
    else: d = lines("POST", path, head + [(rnd.choice([b"Content-Length", b"content-length"]), b"%d" % len(body))], body)
    return d, want or [{"result": text}, {"result": str(no)}, "error"]


def bent(rnd, d):
    """The same, but no longer as it should be."""
    n = len(d); at = rnd.randrange(n); top = d.find(b"\r\n\r\n")
    how = rnd.randrange(16)
    if how == 0: return d[:at]
    if how == 1: return d[:at] + bytes([rnd.randrange(256)]) + d[at + 1:]
    if how == 2: return d[:at] + d[at + rnd.randrange(1, 30):]
    if how == 3: return d[:at] + os.urandom(rnd.randrange(1, 40)) + d[at:]
    if how == 4: return d.replace(b"\r\n", b"\n", rnd.choice([1, 2, -1]))
    if how == 5: return d[:top] + b"\r\nContent-Length: " + rnd.choice([b"0", b"5", b"-1", b"+3", b"99999999999999999999", b"18446744073709551615", b"4294967296", b"0x10", b"1,1", b"", b" 3 ", b"1e3", b"536870913"]) + d[top:]
    if how == 6: return d[:top] + b"\r\nTransfer-Encoding: " + rnd.choice([b"chunked", b"gzip", b"chunked, chunked", b"identity", b"\tchunked", b"xchunked", b"CHUNKED", b""]) + d[top:]
    if how == 7: return d[:top] + b"".join(b"\r\nX-%d: %s" % (i, b"y" * rnd.choice([1, 100, 9000])) for i in range(rnd.choice([10, 200, 3000]))) + d[top:]
    if how == 8: return lines("GET", "/" + "a" * rnd.choice([100, 9000, 300000]), [], b"")
    if how == 9: return lines("GET", rnd.choice(["/get/%", "/get/%f", "/get/%zz", "/%00/%00", "//", "/?", "/get//", "/../../etc/passwd", "*", "http://x/get/a", "/get/a?%", "/get/" + "/" * 5000, "\x01", ""]), [(b"Host", b"x")], b"")
    if how == 10: return rnd.choice([b"PUT", b"DELETE", b"OPTIONS", b"HEAD", b"CONNECT", b"TRACE", b"PATCH", b"get", b"PRI", b"G" * 50, b""]) + d[d.find(b" "):]
    if how == 11:
        x = rnd.choice([b"[" * 100000, b'["ECHO",' + b"1" * 5000 + b"]", b'["ECHO",1e999]', b'["ECHO","\\ud800"]', b'["ECHO","\\u12"]', b'["ECHO","a\x00b"]', b'{"a":1}', b"[]", b"[[]]", b"null", b'["ECHO"', b'["ECHO","a"] x', b"\xff\xfe", b'[["ECHO",1],2]', b'["ECHO",["a"],{"b":[{}]}]'])
        return lines("POST", rnd.choice(["/", "/pipeline", "/multi-exec", "/mcp"]), [(b"Content-Length", b"%d" % len(x))], x)
    if how == 12: return d[:-1] if n else d
    if how == 13: return d.replace(b"HTTP/1.1", rnd.choice([b"HTTP/1.0", b"HTTP/2.0", b"HTTP/9", b"HTTP/1.1 ", b"http/1.1", b"", b"HTTP/1.12"]), 1)
    if how == 14: return lines("POST", "/", [(b"Transfer-Encoding", b"chunked")], rnd.choice([b"g\r\n", b"-1\r\nabc\r\n", b"ffffffffffffffff\r\nx", b"5\r\nabc\r\n0\r\n\r\n", b"3\r\nabcd\r\n0\r\n\r\n", b"1" * 100 + b"\r\n", b"\r\n", b"0\r\n" + b"A: b\r\n" * 5000, b" 3\r\nabc\r\n0\r\n\r\n", b"1;" + b"x" * 100000]))
    return d[:top] + b"\r\n" + rnd.choice([b"NoColon", b": empty", b" folded: a", b"A b: c", b"Content-Length : 3", b"X:\x00", b"Host: a\r\nHost: b", b"Origin: http://evil.example", b"Connection: close", b"Connection: upgrade\r\nUpgrade: websocket", b"Expect: 100-continue", b"Range: bytes=0-", b"Authorization: Bearer x"]) + d[top:]


def all_of(w):
    """Everything that comes until the other side has no more to say."""
    w.s.settimeout(3)
    d = w.buf
    try:
        while x := w.s.recv(1 << 20): d += x
    except socket.timeout: return d, False
    except ConnectionResetError: pass
    return d, True


def answers(d):
    out = []
    while d:
        assert d.startswith(b"HTTP/1.1 "), d[:200]
        head, sep, d = d.partition(b"\r\n\r\n"); assert sep, head[:200]
        code, h = int(head[9:12]), dict((k.lower(), v) for k, _, v in (l.partition(b": ") for l in head.split(b"\r\n")[1:]))
        if code == 100: continue
        assert code in KNOWN, head
        n = int(h.get(b"content-length", 0))
        if len(d) < n: out.append((code, None)); break # HEAD, or cut off when it closed
        out.append((code, d[:n])); d = d[n:]
        if h.get(b"content-type", b"").startswith(b"text/event-stream"): break
    return out


def test_fine_and_bent():
    rnd = random.Random(SEED); last = None
    with Server() as s:
        eye = s.conn()
        for no in range(TIMES):
            good = [fine(rnd, no * 10 + i) for i in range(rnd.randrange(4))]
            last = bent(rnd, fine(rnd, no * 10 + 9)[0]) if rnd.random() < 0.8 else b""
            if last.startswith(b"HEAD"): last = b""
            d = b"".join(g[0] for g in good) + last
            w = Web(s.port)
            try:
                at = 0
                try:
                    while at < len(d): n = rnd.choice([len(d), 1 + rnd.randrange(200), 1 + rnd.randrange(20000)]); w.raw(d[at:at + n]); at += n
                    w.s.shutdown(socket.SHUT_WR)
                except OSError as e: assert not isinstance(e, TimeoutError), "it neither listens nor hangs up" # it has heard enough
                back, over = all_of(w)
                assert over, "it does not hang up"
                # Without a first line that looks like HTTP it is taken for the other protocol, and answered in that.
                other = not good and re.match(rb"[-+:$*]", back)
                assert not (other and re.match(rb"[A-Z][^\n]* HTTP/[^ \n]*\n", d)), back[:200]
                got = [] if other else answers(back)
                for (_, want), (code, body) in zip(good, got):
                    x = json.loads(body); eq(code, 200)
                    if isinstance(want, list): eq(x[:2], want[:2]); assert "error" in x[2]
                    else: eq(x, want)
                assert len(got) >= len(good) or len(d) - len(last) > 100000 and at < len(d), "%d requests were fine, and %d answers came" % (len(good), len(got))
                eq(eye.call("EXISTS", "smuggled"), 0)
            except Exception: print("no %d (SEED=%d): %r" % (no, SEED, last[:600] if last else d[:600])); raise
            finally: w.s.close()
        eq(Web(s.port).get("/echo/still"), (200, {"result": "still"}))
        eq(eye.call("DBSIZE"), 0)
        assert eye.call("CLIENT", "LIST").count(b"\n") <= 3


if __name__ == "__main__": main(globals())
