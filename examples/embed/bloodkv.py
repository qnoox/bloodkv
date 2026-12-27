"""BloodKV inside a Python program: no server, no packages, one shared library.

    from bloodkv import BloodKV
    db = BloodKV("data")              # a folder; BloodKV() lives in memory
    db("SET", "hello", "world")
    db("GET", "hello")                # b'world'
    db("HISTORY", "hello")            # everything it used to be
"""
import ctypes, os


class Error(Exception):
    """What the database objects to."""


def _load():
    names = [os.environ.get("BLOODKV_LIB"), "libbloodkv.so", "libbloodkv.dylib"]
    here = os.path.dirname(os.path.abspath(__file__))
    for n in filter(None, names):
        for p in (n, os.path.join(here, n)):
            if os.path.exists(p): return ctypes.CDLL(os.path.abspath(p))
    raise ImportError("libbloodkv is not here: build it, or say where it is with BLOODKV_LIB")


class BloodKV:
    def __init__(self, folder="", sync=False):
        """`sync=True` has every change on the disk before the call returns."""
        self.lib, self.db = _load(), 0
        u64, size, buf = ctypes.c_uint64, ctypes.c_size_t, ctypes.c_char_p
        self.lib.bkv_open.argtypes, self.lib.bkv_open.restype = [buf, size, ctypes.c_uint32, ctypes.POINTER(u64)], u64
        self.lib.bkv_run.argtypes, self.lib.bkv_run.restype = [u64, buf, size, ctypes.c_char_p, size, ctypes.POINTER(u64)], ctypes.c_int64
        self.lib.bkv_take.argtypes, self.lib.bkv_take.restype = [u64, ctypes.c_char_p, size], ctypes.c_int64
        self.lib.bkv_close.argtypes = self.lib.bkv_sync.argtypes = [u64]
        path, why = os.fsencode(folder), u64()
        self.db = self.lib.bkv_open(path, len(path), 1 if sync else 0, ctypes.byref(why))
        if not self.db: raise Error(self._take(why.value).decode())

    def _take(self, rest):
        n = self.lib.bkv_take(rest, None, 0)
        out = ctypes.create_string_buffer(max(n, 1))
        self.lib.bkv_take(rest, out, n)
        return out.raw[:n]

    def raw(self, request):
        """Sends bytes of the Redis protocol, answers bytes of the Redis protocol."""
        out, rest = ctypes.create_string_buffer(512), ctypes.c_uint64()
        n = self.lib.bkv_run(self.db, request, len(request), out, 512, ctypes.byref(rest))
        if n < 0: raise Error("the database is closed")
        return self._take(rest.value) if rest.value else out.raw[:n]

    def __call__(self, *command):
        r = self.all([command])[0]
        if isinstance(r, Error): raise r
        return r

    def all(self, commands):
        """Runs several commands in one go. Errors come back in their place."""
        b = bytearray()
        for c in commands:
            b += b"*%d\r\n" % len(c)
            for x in c:
                x = x if isinstance(x, (bytes, bytearray)) else str(x).encode()
                b += b"$%d\r\n%s\r\n" % (len(x), x)
        d, at, out = self.raw(bytes(b)), 0, []
        for _ in commands:
            r, at = _read(d, at)
            out.append(r)
        return out

    def sync(self):
        if self.lib.bkv_sync(self.db): raise Error("the files cannot be written")

    def close(self):
        if self.db: self.lib.bkv_close(self.db)
        self.db = 0

    __enter__ = lambda self: self
    __exit__ = lambda self, *_: self.close()


def _read(d, at):
    end = d.index(b"\r\n", at)
    kind, head, at = d[at:at + 1], d[at + 1:end], end + 2
    if kind == b"+": return head.decode(), at
    if kind == b"-": return Error(head.decode()), at
    if kind == b":": return int(head), at
    n = int(head)
    if n < 0: return None, at
    if kind == b"$": return d[at:at + n], at + n + 2
    out = []
    for _ in range(n):
        x, at = _read(d, at)
        out.append(x)
    return out, at
