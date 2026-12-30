"""A small RESP client, so the tests need nothing but Python."""
import errno, socket, time


class Err(str):
    def __repr__(self):
        return "Err(%s)" % str.__repr__(self)


class Push(list):
    pass


class Conn:
    def __init__(self, port, host="127.0.0.1", timeout=10):
        """`port` may also be the path of a unix socket."""
        if isinstance(port, str):
            self.s = socket.socket(socket.AF_UNIX)
            self.s.settimeout(timeout)
            self.s.connect(port)
        else:
            self.s = self.reach((host, port), timeout)
            self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buf = b""

    @staticmethod
    def reach(at, timeout):
        # A port stays taken for a while after a connection. macOS has only 16,000 of them, and tests are quick.
        for _ in range(350):
            try: return socket.create_connection(at, timeout=timeout)
            except OSError as e:
                if e.errno != errno.EADDRNOTAVAIL or at[0] != "127.0.0.1": raise
            time.sleep(0.1)
        return socket.create_connection(at, timeout=timeout)

    def close(self):
        self.s.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @staticmethod
    def pack(args):
        out = [b"*%d\r\n" % len(args)]
        for a in args:
            if not isinstance(a, bytes):
                a = str(a).encode()
            out.append(b"$%d\r\n%s\r\n" % (len(a), a))
        return b"".join(out)

    def send(self, *args):
        self.s.sendall(self.pack(args))

    def fill(self):
        d = self.s.recv(65536)
        if not d:
            raise ConnectionError("closed")
        self.buf += d

    def line(self):
        while True:
            i = self.buf.find(b"\r\n")
            if i >= 0:
                r, self.buf = self.buf[:i], self.buf[i + 2:]
                return r
            self.fill()

    def exact(self, n):
        if n > 1 << 20 and len(self.buf) < n + 2:
            parts, have = [self.buf], len(self.buf)
            while have < n + 2:
                d = self.s.recv(1 << 20)
                if not d:
                    raise ConnectionError("closed")
                parts.append(d)
                have += len(d)
            self.buf = b"".join(parts)
        while len(self.buf) < n + 2:
            self.fill()
        r, self.buf = self.buf[:n], self.buf[n + 2:]
        return r

    def read(self):
        l = self.line()
        t, r = l[:1], l[1:]
        if t == b"+":
            return r.decode("latin1")
        if t == b"-":
            return Err(r.decode("latin1"))
        if t == b":":
            return int(r)
        if t == b"$":
            return None if r == b"-1" else self.exact(int(r))
        if t == b"*":
            return None if r == b"-1" else [self.read() for _ in range(int(r))]
        if t == b"~":
            return [self.read() for _ in range(int(r))]
        if t == b">":
            return Push(self.read() for _ in range(int(r)))
        if t == b"%":
            return {_key(self.read()): self.read() for _ in range(int(r))}
        if t == b"_":
            return None
        if t == b",":
            return float(r)
        if t == b"#":
            return r == b"t"
        if t == b"=":
            return self.exact(int(r))[4:]
        if t == b"(":
            return int(r)
        raise ValueError("bad reply %r" % l)

    def call(self, *args):
        self.send(*args)
        return self.read()

    def many(self, cmds):
        self.s.sendall(b"".join(self.pack(c) for c in cmds))
        return [self.read() for _ in cmds]


def _key(k):
    return tuple(k) if isinstance(k, list) else k
