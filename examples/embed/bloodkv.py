"""BloodKV inside a Python program: no server, no packages, one shared library.

    from bloodkv import BloodKV
    db = BloodKV("data")              # a folder; BloodKV() lives in memory
    db("SET", "hello", "world")
    db("GET", "hello")                # b'world'
    db("HISTORY", "hello")            # everything it used to be
    db.sql("SELECT type, count(*) FROM keys() GROUP BY ALL")
"""
import ctypes, datetime, decimal, json, os, re, uuid


class Error(Exception):
    """What the database objects to."""


def _load():
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.environ.get("BLOODKV_LIB"), *(os.path.join(here, x) for x in ("libbloodkv.so", "libbloodkv.dylib", "bloodkv.dll"))):
        if p and os.path.exists(p): return ctypes.CDLL(os.path.abspath(p))
    raise ImportError("libbloodkv is not next to %s: build it, or say where it is with BLOODKV_LIB" % __file__)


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

    def sql(self, query, params=(), *, as_of=None, timeout=None, memory=None, readonly=False, files=True):
        """Asks a question in SQL about keys and files, and answers the rows: tuples that also know their columns by name.

        `params` are for `?` and `$1`, or with names, as a dict, for `$name`. `as_of` is a time or the id of a change: the
        keys as they were then. `timeout` is in seconds, `memory` in bytes. `readonly=True` writes neither keys nor files,
        `files=False` has no files at all.
        """
        if not self.db: raise Error("the database is closed")
        names = list(params) if isinstance(params, dict) else None
        values = [_given(x) for x in (params.values() if names is not None else params)]
        q = {"query": query, "params": dict(zip(names, (x for x, _ in values))) if names is not None else [x for x, _ in values], "types": [t for _, t in values], "readonly": readonly, "files": files}
        if as_of is not None: q["as_of"] = "%.6f" % as_of.timestamp() if isinstance(as_of, datetime.datetime) else as_of.decode() if isinstance(as_of, bytes) else str(as_of)
        if timeout is not None: q["timeout"] = max(1, round(timeout * 1000))
        if memory is not None: q["memory"] = memory
        return _rows(self._ask(json.dumps(q).encode()))

    def _ask(self, question):
        """Carries what the library with SQL needs from this one to it."""
        lib, u64 = _sql_next_to(self.lib._name), ctypes.c_uint64
        self.lib.bkv_serve.argtypes, self.lib.bkv_serve.restype = self.lib.bkv_run.argtypes, ctypes.c_int64
        n, rest, brake = u64(), u64(), u64()
        ask, brought, step = lib.bks_ask(question, len(question), brake), b"", 1
        try:
            while step == 1:
                step = lib.bks_step(ask, brought, len(brought), n)
                out = ctypes.create_string_buffer(max(n.value, 1))
                lib.bks_take(ask, out, n.value)
                out = out.raw[:n.value]
                if step == 1:
                    if self.lib.bkv_serve(self.db, out, len(out), None, 0, rest) < 0: raise Error("the database is closed")
                    brought = self._take(rest.value)
        finally: lib.bks_end(ask)
        if step != 2: raise Error("this question was too much: %s" % (lib.bks_last_trap_msg() or b"").decode())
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


# ---- SQL ----

def _sql_next_to(path, known={}):
    """The library with SQL is the larger one, so it is only loaded with the first question."""
    if path in known: return known[path]
    at = "-sql".join(os.path.splitext(path))
    if not os.path.exists(at): raise Error("SQL is in a library of its own, and there is no %s" % at)
    lib, u64, size, buf = ctypes.CDLL(at), ctypes.c_uint64, ctypes.c_size_t, ctypes.c_char_p
    lib.bks_ask.argtypes, lib.bks_ask.restype = [buf, size, ctypes.POINTER(u64)], u64
    lib.bks_step.argtypes = [u64, buf, size, ctypes.POINTER(u64)]
    lib.bks_take.argtypes, lib.bks_take.restype = [u64, buf, size], ctypes.c_int64
    lib.bks_end.argtypes, lib.bks_last_trap_msg.restype = [u64], buf
    known[path] = lib
    return lib


class Row(tuple):
    """row[0], row["name"], or dict(row)."""
    __slots__, _at = (), {}

    def __getitem__(self, i): return tuple.__getitem__(self, self._at[i] if isinstance(i, str) else i)
    def keys(self): return list(self._at)
    def __reduce__(self): return tuple, (tuple(self),)


class Rows(list):
    """The rows of an answer, with the names and the types of the `columns`."""


def _rows(d):
    if d[:1] == b"!":
        why = d[d.index(b"\n") + 1:-2].decode()
        raise Error(why[4:] if why.startswith("ERR ") else why)
    text, at, says = _one(bytes.decode), d.index(b"\n") + 1, {}
    for _ in range(3):
        what, at = text(d, at)
        n, at = _count(d, at)
        read = [text] * n if what != "rows" else None
        if read is None: break
        says[what] = []
        for f in read:
            x, at = f(d, at)
            says[what].append(x)
    out = Rows()
    out.columns, out.types, cells = says["columns"], says["types"], [_reader(t) for t in says["types"]]
    names = {}
    for i, k in enumerate(out.columns): names.setdefault(k, i)
    kind = type("Row", (Row,), {"__slots__": (), "_at": names})
    for _ in range(n):
        at, v = d.index(b"\n", at) + 1, []
        for f in cells:
            x, at = f(d, at)
            v.append(x)
        out.append(kind(v))
    return out


def _count(d, at):
    end = d.index(b"\r\n", at)
    return int(d[at + 1:end]), end + 2


def _one(make):
    """Reads one value: `make` gets what stands there."""
    def f(d, at):
        end = d.index(b"\r\n", at)
        if d[at] == 95: return None, end + 2  # _
        if d[at] != 36: return make(d[at + 1:end]), end + 2
        n = end + 2 + int(d[at + 1:end])
        return make(d[end + 2:n]), n + 2
    return f


def _many(kinds, make, pairs=False):
    """Reads several: `kinds` gives the reader for each of them."""
    def f(d, at):
        if d[at] == 95: return None, at + 3
        n, at = _count(d, at)
        out = []
        for i in range(2 * n if pairs else n):
            x, at = kinds(i)(d, at)
            out.append(x)
        return make(out), at
    return f


def _reader(type_text):
    """What reads values of a type as it is written: `DECIMAL(9,2)[]`, `STRUCT(a DATE, "b c" BLOB)`."""
    words, at = re.findall(r""""(?:[^"]|"")*"|'(?:[^']|'')*'|\w+|\S""", type_text), 0

    def many(f):
        nonlocal at
        out = []
        while True:
            at += 1
            out.append(f())
            if words[at] != ",": break
        at += 1
        return out

    def skip():
        nonlocal at
        at += 1

    def field():
        skip()
        return one()

    def one():
        nonlocal at
        name, at = words[at], at + 1
        while words[at:at + 1] and words[at] in ("WITH", "TIME", "ZONE"): name, at = name + " " + words[at], at + 1
        f = _one(_BY_TYPE.get(name, bytes.decode))
        if words[at:at + 1] == ["("]:
            if name in ("STRUCT", "TUPLE"):
                v, key = many(field if name == "STRUCT" else one), _one(bytes.decode)
                f = _many(lambda i: v[i // 2] if i % 2 else key, (lambda x: dict(zip(x[::2], x[1::2]))) if name == "STRUCT" else lambda x: tuple(x[1::2]), True)
            elif name == "MAP":
                v = many(one)
                f = _many(lambda i: v[i % 2], _pairs, True)
            else: many(field if name == "UNION" else skip)
        while words[at:at + 1] == ["["]:
            at = words.index("]", at) + 1
            f = _many(lambda i, f=f: f, list)
        return f
    return one()


def _pairs(x):
    try: return dict(zip(x[::2], x[1::2]))
    except TypeError: return list(zip(x[::2], x[1::2]))  # a list or a dict cannot be a key


def _or_text(f):
    """What Python has no value for, like the date `infinity`, stays a text."""
    def g(d):
        try: return f(d.decode())
        except ValueError: return d.decode()
    return g


def _stamp(t):
    zone = t.endswith("+00")
    t, _, part = (t[:-3] if zone else t).partition(".")
    x = datetime.datetime.fromisoformat(t).replace(microsecond=int((part + "00000")[:6] or 0))
    return x.replace(tzinfo=datetime.timezone.utc) if zone else x


def _time(t):
    t, _, part = t.partition(".")
    return datetime.time.fromisoformat(t).replace(microsecond=int((part + "00000")[:6] or 0))


def _span(t):
    """A month has 30 days, as when DuckDB compares."""
    n = {k: int(x) for x, k in re.findall(r"(-?\d+) (year|month|day)", t)}
    s = re.search(r"(-?)(\d+):(\d\d):(\d\d(?:\.\d+)?)", t)
    x = datetime.timedelta(hours=int(s[2]), minutes=int(s[3]), seconds=float(s[4])) if s else datetime.timedelta()
    return datetime.timedelta(days=360 * n.get("year", 0) + 30 * n.get("month", 0) + n.get("day", 0)) + (-x if s and s[1] else x)


_BY_TYPE = {"BOOLEAN": lambda d: d == b"t", "FLOAT": float, "DOUBLE": float, "BLOB": bytes, "JSON": json.loads, "DECIMAL": lambda d: decimal.Decimal(d.decode()), "UUID": lambda d: uuid.UUID(d.decode()),
            "DATE": _or_text(lambda t: datetime.date.fromisoformat(t)), "TIME": _or_text(_time), "INTERVAL": _or_text(_span)}
_BY_TYPE.update({t: int for t in "TINYINT SMALLINT INTEGER BIGINT HUGEINT UTINYINT USMALLINT UINTEGER UBIGINT UHUGEINT".split()})
_BY_TYPE.update({t: _or_text(_stamp) for t in ("TIMESTAMP", "TIMESTAMP_S", "TIMESTAMP_MS", "TIMESTAMP_NS", "TIMESTAMP WITH TIME ZONE")})


def _given(x):
    """A value for `?`, and its type where JSON has none for it."""
    if x is None or isinstance(x, (bool, str)): return x, None
    if isinstance(x, int): return (x, None) if -1 << 63 <= x < 1 << 63 else (str(x), "HUGEINT")
    if isinstance(x, float): return (x, None) if x - x == 0 else (str(x), "DOUBLE")
    if isinstance(x, (bytes, bytearray)): return "".join("\\x%02x" % b for b in x), "BLOB"
    if isinstance(x, datetime.datetime): return str(x), "TIMESTAMP" if x.tzinfo is None else "TIMESTAMPTZ"
    if isinstance(x, datetime.date): return str(x), "DATE"
    if isinstance(x, datetime.time): return str(x), "TIME"
    if isinstance(x, datetime.timedelta): return "%d days %d seconds %d microseconds" % (x.days, x.seconds, x.microseconds), "INTERVAL"
    if isinstance(x, uuid.UUID): return str(x), "UUID"
    if isinstance(x, decimal.Decimal) and x.is_finite():
        _, digits, e = x.as_tuple()
        return format(x, "f"), "DECIMAL(%d,%d)" % (max(len(digits) + max(e, 0), -e, 1), max(-e, 0))
    if isinstance(x, (list, tuple)):
        v = [_given(y) for y in x]
        kinds = {t or {str: "VARCHAR", bool: "BOOLEAN", int: "BIGINT", float: "DOUBLE"}.get(type(y)) for y, t in v if y is not None}
        if kinds == {"BIGINT", "DOUBLE"}: kinds = {"DOUBLE"}
        if len(kinds) == 1 and None not in kinds: return [y for y, _ in v], kinds.pop() + "[]"
    return x, None  # as JSON
