#!/usr/bin/env python3
"""What programs find that ask which modules there are: what is built in, with versions that promise no more than that."""
import os, re, subprocess, tempfile
from rig import Conn, Server, eq, fails, free_port, main, until
from sentinel import Sentinel, close


def shape(x):
    """An answer without what is different on every server: versions and paths, and the order, which Redis shuffles."""
    if isinstance(x, dict): return {k: type(v) if k in (b"ver", b"path") else shape(v) for k, v in x.items()}
    if isinstance(x, list) and x and isinstance(x[0], (list, dict)): return sorted(map(shape, x), key=repr)
    if isinstance(x, list): return [type(v) if i and x[i - 1] in (b"ver", b"path") else shape(v) for i, v in enumerate(x)]
    return x


def lines(c, *of): return sorted(x for x in c.call("INFO", *of).decode().splitlines() if x.startswith("module:"))


def answers(c):
    """All that names them, over both protocols, as (what was asked, shape)."""
    got = {}
    for proto in 2, 3:
        hello = c.call("HELLO", proto)
        hello = hello[b"modules"] if proto == 3 else hello[hello.index(b"modules") + 1]
        got.update({("list", proto): shape(c.call("MODULE", "LIST")), ("hello", proto): shape(hello)})
        for of in (), ("modules",), ("module_list",), ("all",): got["info", proto, of] = [re.sub("ver=[0-9]+", "ver", x) for x in lines(c, *of)]
    return got


def test_what_is_there():
    with Server() as s:
        c = s.conn()
        for proto in 2, 3:
            hello, got = c.call("HELLO", proto), c.call("MODULE", "LIST")
            if proto == 2: hello, got = dict(zip(*[iter(hello)] * 2)), [dict(zip(*[iter(m)] * 2)) for m in got]
            eq([list(m) for m in got], [[b"name", b"ver", b"path", b"args"]] * 5)
            eq({(m[b"path"], tuple(m[b"args"])) for m in got}, {(b"", ())})
            eq(shape(hello[b"modules"]), shape(c.call("MODULE", "LIST")))
        ver = {m[b"name"].decode(): m[b"ver"] for m in got}
        eq(sorted(ver), ["ReJSON", "bf", "search", "timeseries", "vectorset"])
        eq([re.sub(",api.*", "", x) for x in lines(c)], sorted("module:name=%s,ver=%d" % x for x in ver.items()))
        eq(lines(c, "server"), [])
        # LangChain wants a search from 2.6 on, redisvl one from 2.8.10 on, and RedisInsight offers small vectors from 2.10 on.
        assert 21000 <= ver["search"] < 80000, ver
        # Whoever finds 8 or higher may use these. Raise the versions when they are there, and look again who does what.
        eq(c.call("COMMAND", "INFO", "ft.hybrid"), [None])
        fails(c.call("FT.CREATE", "i", "SCHEMA", "v", "VECTOR", "SVS-VAMANA", 6, "TYPE", "FLOAT32", "DIM", 2, "DISTANCE_METRIC", "L2"))
        assert max(ver.values()) < 80000, ver
        for x in ("bf.add", "cf.add", "cms.incrby", "topk.add", "tdigest.add"), ("json.set", "json.merge"), ("ft.search", "ft.aggregate"), ("ts.add", "ts.mrange"), ("vadd", "vsim"):
            eq([bool(i) for i in c.call("COMMAND", "INFO", *x)], [True] * len(x))


def test_nothing_can_be_loaded():
    with Server() as s:
        c = s.conn()
        for a in ("LOAD", "x.so"), ("LOADEX", "x.so"), ("UNLOAD", "bf"): eq(str(c.call("MODULE", *a)), "ERR modules are not supported")
        eq(len(c.call("MODULE", "LIST")), 5)


def test_a_sentinel_has_none():
    with Server() as s:
        w = Sentinel(s.port, 1)
        c = w.conn()
        fails(c.call("MODULE", "LIST"), "ERR unknown command"); eq(c.call("HELLO", 3)[b"modules"], []); eq(lines(c), [])
        close(w)


def test_like_the_real_one():
    """MODULES and SEARCH say where a Redis 8 with its modules is, as for tests/run.sh."""
    given = [os.environ.get(x, "").split() for x in ("MODULES", "SEARCH")]
    files = {os.path.basename(f): f for g in given for f in g[1:]}
    if len(files) < 4: print("left out: MODULES and SEARCH do not say where a Redis 8 with all its modules is"); return
    port, d = free_port(), tempfile.mkdtemp(prefix="bloodkv-test-")
    p = subprocess.Popen([max(given, key=len)[0], "--port", str(port), "--dir", d, "--save", "", *(x for f in files.values() for x in ("--loadmodule", f))], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        def up():
            try: return Conn(port)
            except OSError: return None
        real = answers(until(up, 20))
        with Server() as s: ours = answers(s.conn())
        eq([len(real[k]) for k in real], [5] * len(real))
        for k in real: eq((k, ours[k]), (k, real[k]))
    finally: p.kill(); p.wait()


if __name__ == "__main__": main(globals())
