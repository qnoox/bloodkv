"""A stand-in for S3: as much of it as backups need, in memory, and strict about what it is asked.

It works out every signature by itself, as Amazon describes it, and refuses what does not fit. What goes wrong with
real ones can be had on purpose: `s3.trouble = lambda how, key: "503"`, and so on, see `Handler.trouble`."""
import calendar, hashlib, hmac, http.server, os, re, socket, struct, threading, time, urllib.parse
from xml.sax.saxutils import escape

EMPTY = hashlib.sha256(b"").hexdigest()


def quote(t, slash=False):
    return urllib.parse.quote(t, safe="-._~/" if slash else "-._~")


def signature(secret, zone, when, method, path, query, heads, names, sum):
    """Signature version 4. `path` is not encoded yet, `query` are pairs, `heads` has names in lower case."""
    pairs = "&".join(sorted("%s=%s" % (quote(k), quote(v)) for k, v in query))
    lines = "".join("%s:%s\n" % (n, " ".join(heads[n].split())) for n in names)
    ask = "\n".join([method, quote(path, True), pairs, lines, ";".join(names), sum])
    k = ("AWS4" + secret).encode()
    for x in (when[:8], zone, "s3", "aws4_request"):
        k = hmac.new(k, x.encode(), hashlib.sha256).digest()
    text = "AWS4-HMAC-SHA256\n%s\n%s/%s/s3/aws4_request\n%s" % (when, when[:8], zone, hashlib.sha256(ask.encode()).hexdigest())
    return hmac.new(k, text.encode(), hashlib.sha256).hexdigest()


class S3:
    """Listens on 127.0.0.1. With `tls` (an ssl.SSLContext) it talks https."""

    def __init__(self, bucket="kv", key="AKIDTEST", secret="s3cr3t/+key", token=None, zone="us-east-1", by_host=False, tls=None, page=1000, port=0):
        self.bucket, self.key, self.secret, self.token, self.zone, self.by_host, self.tls, self.page = bucket, key, secret, token, zone, by_host, tls, page
        self.files, self.asked, self.refused, self.trouble = {}, [], [], lambda how, key: None
        self.keep = False  # nothing may be deleted
        self.whole = False # ranges are ignored, as some do
        self.sent = 0      # bytes of files
        self.lock = threading.Lock()
        self.port = port
        self.open()

    def open(self):
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), type("H", (Handler,), {"s3": self}), bind_and_activate=False)
        self.srv.handle_error = lambda *_: None  # somebody who hangs up during the handshake
        self.srv.request_queue_size = 64
        self.srv.live = set()
        self.srv.server_bind(); self.srv.server_activate()
        self.port = self.srv.server_address[1]
        self.url = "%s://127.0.0.1:%d" % ("https" if self.tls else "http", self.port)
        threading.Thread(target=self.srv.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        """Nobody is there any more, and who is in the middle of something gets cut off."""
        self.srv.shutdown(); self.srv.server_close()
        for s in list(self.srv.live):
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass

    def __enter__(self): return self
    def __exit__(self, *_): self.close()

    def args(self): return ["--s3-endpoint", self.url, "--s3-region", self.zone]
    def env(self): return {"AWS_ACCESS_KEY_ID": self.key, "AWS_SECRET_ACCESS_KEY": self.secret, **({"AWS_SESSION_TOKEN": self.token} if self.token else {})}
    def names(self):
        with self.lock: return sorted(self.files)


class Cut(Exception): pass


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60

    def setup(self):
        if self.s3.tls: self.request = self.s3.tls.wrap_socket(self.request, server_side=True)
        self.server.live.add(self.request)
        super().setup()

    def finish(self):
        self.server.live.discard(self.request)
        try: super().finish()
        except OSError: pass

    def handle(self):
        try: super().handle()
        except (OSError, Cut): self.close_connection = True

    def log_message(self, *_): pass

    def answer(self, code, body=b"", kind="application/xml", **heads):
        self.send_response(code)
        for k, v in heads.items(): self.send_header(k.replace("_", "-"), v)
        self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD": self.wfile.write(body)

    def refuse(self, code, name, what="", more="", **heads):
        self.s3.refused.append((code, name, what))
        self.answer(code, ('<?xml version="1.0" encoding="UTF-8"?>\n<Error><Code>%s</Code><Message>%s</Message>%s<RequestId>R1</RequestId></Error>' % (name, escape(what), more)).encode(), **heads)

    def cut(self, hard=False):
        """Ends the connection in the middle, politely or with a reset."""
        s = self.request
        if hard: s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)); s.close()
        else:
            self.wfile.flush(); s.shutdown(socket.SHUT_RDWR)
        raise Cut

    def handle_one_request(self):
        s3 = self.s3
        self.raw_requestline = self.rfile.readline(65537)
        if not self.raw_requestline: self.close_connection = True; return
        if not self.parse_request(): return
        how, heads = self.command, {k.lower(): v for k, v in self.headers.items()}
        path, _, query = self.path.partition("?")
        query = urllib.parse.parse_qsl(query, keep_blank_values=True)
        name = urllib.parse.unquote(path)
        size = heads.get("content-length")
        host = heads.get("host", "")
        plain = name[1:] if s3.by_host else name[1:].partition("/")[2]
        ill = s3.trouble(how, plain) or ""
        with s3.lock: s3.asked.append((how, plain, ill))
        if ill == "reset": self.cut(True)
        if ill == "cut": self.cut()
        if ill == "dead": time.sleep(40); self.cut()
        body = b""
        if how == "PUT":
            if size is None: return self.refuse(411, "MissingContentLength", "You must provide the Content-Length HTTP header.")
            if ill == "half": self.rfile.read(int(size) // 2); self.cut(True)
            left, got = int(size), []
            while left:
                x = self.rfile.read(min(left, 1 << 20))
                if not x: raise Cut
                left -= len(x); got.append(x)
                if ill == "slow": time.sleep(0.05)
            body = b"".join(got)
        elif size not in (None, "0"): return self.refuse(400, "InvalidRequest", "a body with %s" % how)
        if ill.isdigit(): return self.refuse(int(ill), {"503": "SlowDown", "500": "InternalError", "429": "TooManyRequests", "403": "AccessDenied"}.get(ill, "Bad"), "as you wished", Connection="close" if ill == "500" else "keep-alive")
        if ill == "page": return self.answer(200, b"<html>Please log in to this hotel's network</html>", "text/html")
        # Who is it?
        m = re.fullmatch(r"AWS4-HMAC-SHA256 Credential=([^/,]+)/(\d{8})/([^/,]+)/s3/aws4_request,\s*SignedHeaders=([a-z0-9;-]+),\s*Signature=([0-9a-f]{64})", heads.get("authorization", ""))
        if not m: return self.refuse(403, "AccessDenied", "Access Denied")
        key, day, zone, names, proof = m.groups()
        names = names.split(";")
        when, sum = heads.get("x-amz-date", ""), heads.get("x-amz-content-sha256", "")
        if key != s3.key: return self.refuse(403, "InvalidAccessKeyId", "The AWS Access Key Id you provided does not exist in our records.", "<AWSAccessKeyId>%s</AWSAccessKeyId>" % key)
        if names != sorted(names) or "host" not in names or any(k.startswith("x-amz-") and k not in names for k in heads) or any(n not in heads for n in names):
            return self.refuse(403, "AccessDenied", "There were headers present in the request which were not signed")
        if not re.fullmatch(r"\d{8}T\d{6}Z", when) or when[:8] != day: return self.refuse(403, "AccessDenied", "AWS authentication requires a valid Date or x-amz-date header")
        if abs(calendar.timegm(time.strptime(when, "%Y%m%dT%H%M%SZ")) - time.time()) > 900: return self.refuse(403, "RequestTimeTooSkewed", "The difference between the request time and the current time is too large.")
        if signature(s3.secret, zone, when, how, name, query, heads, names, sum) != proof:
            return self.refuse(403, "SignatureDoesNotMatch", "The request signature we calculated does not match the signature you provided.", "<StringToSign>do not show me</StringToSign>")
        if heads.get("x-amz-security-token") != s3.token: return self.refuse(400, "InvalidToken", "The provided token is malformed or otherwise invalid.")
        if zone != s3.zone: return self.refuse(400, "AuthorizationHeaderMalformed", "The authorization header is malformed; the region '%s' is wrong; expecting '%s'" % (zone, s3.zone), "<Region>%s</Region>" % s3.zone)
        if sum != hashlib.sha256(body).hexdigest(): return self.refuse(400, "XAmzContentSHA256Mismatch", "The provided 'x-amz-content-sha256' header does not match what was computed.")
        if quote(name, True) != path: return self.refuse(400, "InvalidURI", "Couldn't parse the specified URI.")
        if s3.by_host: bucket, key = host.split(".")[0], name[1:]
        else: bucket, _, key = name[1:].partition("/")
        if bucket != s3.bucket: return self.refuse(404, "NoSuchBucket", "The specified bucket does not exist", "<BucketName>%s</BucketName>" % escape(bucket))
        if not key: return self.list(dict(query)) if how == "GET" else self.refuse(405, "MethodNotAllowed", "no")
        if query: return self.refuse(501, "NotImplemented", "with a query")
        if how == "PUT":
            with s3.lock: s3.files[key] = body
            if ill == "forget": self.cut()  # it is there, but nobody hears of it
            return self.answer(200, ETag='"%s"' % hashlib.md5(body).hexdigest())
        if how == "DELETE":
            if s3.keep: return self.refuse(403, "AccessDenied", "Access Denied")
            with s3.lock: s3.files.pop(key, None)
            self.send_response(204); self.end_headers(); return
        if how not in ("GET", "HEAD"): return self.refuse(405, "MethodNotAllowed", "no")
        with s3.lock: d = s3.files.get(key)
        if d is None: return self.refuse(404, "NoSuchKey", "The specified key does not exist.", "<Key>%s</Key>" % escape(key))
        if ill in ("half", "short", "slow", "bits"):
            if ill == "bits": d = d[:len(d) // 2] + bytes([d[len(d) // 2] ^ 1]) + d[len(d) // 2 + 1:]
            self.send_response(200); self.send_header("Content-Length", str(len(d))); self.end_headers()
            if ill == "half": self.wfile.write(d[:len(d) // 2]); self.cut(True)
            if ill == "short": self.wfile.write(d[:len(d) // 2]); self.cut()
            for i in range(0, len(d), 1 << 18):
                self.wfile.write(d[i:i + (1 << 18)])
                if ill == "slow": time.sleep(0.02)
            return
        tag = '"%s"' % hashlib.md5(d).hexdigest()
        if heads.get("if-match", tag) != tag: return self.refuse(412, "PreconditionFailed", "At least one of the pre-conditions you specified did not hold")
        m = re.fullmatch(r"bytes=(\d+)-(\d+)", heads.get("range", ""))
        if m and how == "GET" and not s3.whole:
            a, b = int(m[1]), min(int(m[2]), len(d) - 1)
            if a > b: return self.refuse(416, "InvalidRange", "The requested range is not satisfiable")
            with s3.lock: s3.sent += b + 1 - a
            return self.answer(206, d[a:b + 1], "application/octet-stream", ETag=tag, Content_Range="bytes %d-%d/%d" % (a, b, len(d)))
        with s3.lock: s3.sent += len(d) if how == "GET" else 0
        self.answer(200, d, "application/octet-stream", ETag=tag)

    def list(self, q):
        """ListObjectsV2."""
        if q.get("list-type") != "2" or set(q) - {"list-type", "prefix", "delimiter", "continuation-token", "max-keys"}: return self.refuse(501, "NotImplemented", "this kind of list")
        prefix, slash, n = q.get("prefix", ""), q.get("delimiter", ""), min(int(q.get("max-keys", 1000)), self.s3.page)
        after = q.get("continuation-token", "")
        if after:
            if not after.startswith("1ueGcxLPRx1Tr/"): return self.refuse(400, "InvalidArgument", "The continuation token provided is incorrect")
            after = bytes.fromhex(after[14:]).decode()
        with self.s3.lock: files = {k: len(v) for k, v in self.s3.files.items()}
        found = {}
        for k in sorted(files):
            if not k.startswith(prefix): continue
            cut = k.find(slash, len(prefix)) if slash else -1
            x = k[:cut + 1] if cut >= 0 else k
            if x > after: found[x] = cut >= 0
        page = list(found)[:n]
        more = len(found) > len(page)
        t = '<?xml version="1.0" encoding="UTF-8"?>\n<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Name>%s</Name><Prefix>%s</Prefix><KeyCount>%d</KeyCount><MaxKeys>%d</MaxKeys><IsTruncated>%s</IsTruncated>' % (self.s3.bucket, escape(prefix), len(page), n, "true" if more else "false")
        if more: t += "<NextContinuationToken>1ueGcxLPRx1Tr/%s</NextContinuationToken>" % page[-1].encode().hex()
        for k in page:
            if found[k]: t += "<CommonPrefixes><Prefix>%s</Prefix></CommonPrefixes>" % escape(k)
            else: t += "<Contents><Key>%s</Key><LastModified>2026-01-31T12:00:00.000Z</LastModified><ETag>&quot;x&quot;</ETag><Size>%d</Size><StorageClass>STANDARD</StorageClass></Contents>" % (escape(k), files[k])
        self.answer(200, (t + "</ListBucketResult>").encode())
