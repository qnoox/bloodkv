"""Starts a server of its own for a test file, and runs every function in it called test_*."""
import atexit, calendar, os, random, re, shutil, signal, socket, subprocess, sys, tempfile, time, traceback  # noqa

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from resp import Conn, Err, Push  # noqa: F401  (tests take them from here)

BIN = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else None
# There, or on Linux under wine. File permissions, Unix sockets and signals are not for it.
WINDOWS = bool(BIN) and BIN.endswith(".exe")


STARTED, FAILED = [], []


@atexit.register
def clean_up():
    """No server outlives the tests. Files stay only when something failed."""
    for s in STARTED:
        if s.p.poll() is None:
            s.p.kill()
            s.p.wait()
        if not FAILED:
            shutil.rmtree(s.dir, ignore_errors=True)


# The same when somebody has had enough, as `timeout` does.
signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def ask_to_stop(p):
    """Ctrl+Break on Windows, for a process that leads a group of its own. Under wine only Ctrl+C can be had."""
    p.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT if WINDOWS else signal.SIGTERM)


class Server:
    """One bloodkv process. `Server("--maxmemory", "10mb")`"""

    def __init__(self, *args, dir=None, port=None, conf=None, start=True, within=(), data=None):
        self.within = list(within)  # a command that runs the server, like `nsenter ...`
        self.data = data
        self.port = port or free_port()
        self.dir = dir or tempfile.mkdtemp(prefix="bloodkv-test-")
        self.args, self.conf = list(args), [conf] if conf else []
        if start:
            self.start()

    def start(self, wait=True):
        if self not in STARTED:
            STARTED.append(self)
        with open(os.path.join(self.dir, "stderr.txt"), "ab") as log:  # closed here again: Windows removes no file that somebody has open
            self.p = subprocess.Popen([*self.within, BIN, *self.conf, *self.args, "--port", str(self.port), "--dir", self.data or self.dir], stdout=log, stderr=log, start_new_session=True,
                                      creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        for _ in range(200 if wait else 0):
            try:
                # A port can still belong to a server that was just killed, so ask for an answer.
                with socket.create_connection(("127.0.0.1", self.port), 1) as c:
                    c.sendall(b"PING\r\n")
                    if c.recv(100) and self.p.poll() is None:
                        return
                time.sleep(0.02)
            except OSError:
                if self.p.poll() is not None:
                    raise RuntimeError("server did not start: " + self.output())
                time.sleep(0.02)
        if wait:
            raise RuntimeError("server does not answer")

    def output(self):
        return open(os.path.join(self.dir, "stderr.txt"), errors="replace").read()

    def conn(self, resp3=False, timeout=10):
        c = Conn(self.port, timeout=timeout)
        if resp3:
            c.call("HELLO", 3)
        return c

    def client(self, password=None):
        c = self.conn()
        if password:
            assert c.call("AUTH", password) == "OK"
        return c

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        dead = self.p.poll()
        if kind is not None and issubclass(kind, TimeoutError) and dead is None: where(self.p)
        code = self.stop()
        if kind is None:
            assert dead is None and code == 0, "the server left with code %s:\n%s" % (code, self.output()[-3000:])

    def kill(self):
        self.p.kill()
        self.p.wait()

    def stop(self):
        if self.p.poll() is None:
            ask_to_stop(self.p)
            try:
                self.p.wait(10)
            except subprocess.TimeoutExpired:
                self.kill()
                raise AssertionError("server did not stop when asked")
        return self.p.returncode


def eq(got, want):
    assert got == want, "\n      got  %r\n      want %r" % (got, want)


def fails(got, start=""):
    assert isinstance(got, Err) and got.startswith(start), "wanted an error starting with %r, got %r" % (start, got)


# The curve of a key by its name. LibreSSL, which macOS has, writes out what the curve is made of otherwise, and nobody accepts that.
P256 = ("-pkeyopt", "ec_paramgen_curve:P-256", "-pkeyopt", "ec_param_enc:named_curve")


def openssl(folder, *args, input=None):
    """The `openssl` command, whichever there is. With settings of ours: those of the system name extensions too, and what is
    named twice ends up twice in a certificate with OpenSSL 1.1.1, which nobody accepts then."""
    conf = os.path.join(folder, "openssl.cnf")
    if not os.path.exists(conf):
        with open(conf, "w") as f: f.write("[req]\ndistinguished_name = who\n[who]\n")
    r = subprocess.run(["openssl", *args], cwd=folder, input=input, capture_output=True, env={**os.environ, "OPENSSL_CONF": conf})
    assert r.returncode == 0, r.stderr.decode()
    return r.stdout


def where(p):
    """Prints what the threads of a process that does not answer are doing."""
    if sys.platform == "darwin":
        r = subprocess.run(["sample", str(p.pid), "1", "-mayDie"], capture_output=True, text=True, timeout=60).stdout
        print("\n".join(r.partition("Call graph:")[2].partition("Total number in stack")[0].split("\n")[:150]))
    elif os.path.isdir("/proc/%d/task" % p.pid):
        for t in sorted(os.listdir("/proc/%d/task" % p.pid)):
            at = "/proc/%d/task/%s/" % (p.pid, t)
            try: print("     thread", t, *(open(at + x).read().strip()[:100] for x in ("wchan", "syscall")))
            except OSError: pass


def resident(p):
    """How much memory a process has, in bytes."""
    if os.path.exists("/proc/self/statm"):
        with open("/proc/%d/statm" % p.pid) as f: return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    if WINDOWS:
        # "bloodkv.exe","4864","Console","1","51,234 K", with whatever the language puts between the digits.
        said = subprocess.check_output(["tasklist", "/fi", "pid eq %d" % p.pid, "/fo", "csv", "/nh"], text=True, errors="replace")
        return int(re.sub(r"\D", "", said.strip().split('","')[4])) * 1024
    return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(p.pid)])) * 1024


def freeze(p):
    """Stops a process as if it hung. The signal alone is not enough: the other threads go on for some milliseconds."""
    p.send_signal(signal.SIGSTOP)
    if not os.path.isdir("/proc/%d/task" % p.pid): return time.sleep(0.2)
    def still(): return all(open("/proc/%d/task/%s/stat" % (p.pid, t)).read().rpartition(")")[2].split()[0] in "TtZX" for t in os.listdir("/proc/%d/task" % p.pid))
    until(still, 20)


DEBUG = ("--enable-debug-command", "yes")


def digest(c, *keys):
    """What `DEBUG DIGEST` says of all the data, or of some keys. Two errors would look like the same data: the server has to allow it."""
    d = c.call("DEBUG", "DIGEST-VALUE", *keys) if keys else c.call("DEBUG", "DIGEST")
    assert not isinstance(d, Err), d
    return d


def dated(path, since=0):
    """The lines of a log file without the time that each of them has to begin with: in UTC, none earlier than the one before."""
    t = open(path, errors="replace").read(); assert t == "" or t.endswith("\n"), t[-200:]
    last, out = since, []
    for x in t.split("\n")[:-1]:
        m = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\.(\d{3})Z (.*)", x); assert m, "no time in front: %r" % x
        at = calendar.timegm(time.strptime(m[1], "%Y-%m-%dT%H:%M:%S")) + int(m[2]) / 1000
        assert last <= at <= time.time(), (x, last, time.time())
        last = at; out.append(m[3])
    return out


def until(f, seconds=5):
    end = time.time() + seconds
    while True:
        r = f()
        if r:
            return r
        assert time.time() < end, "waited %ss in vain" % seconds
        time.sleep(0.01)


def main(names, server=None):
    """Runs the tests of a file. Those that take an argument share `server` and get a fresh connection."""
    if not BIN:
        sys.exit("usage: %s path/to/bloodkv [test ...]" % sys.argv[0])
    only, bad, n = sys.argv[2:], 0, 0
    random.seed(1)
    srv = server() if server else None
    for name, f in list(names.items()):
        if not name.startswith("test_") or not f or (only and name not in only):
            continue
        n += 1
        t = time.time()
        try:
            if f.__code__.co_argcount:
                r = srv.conn()
                r.call("FLUSHALL")
                f(r)
                r.close()
            else:
                f()
            print("ok   %-44s %5.2fs" % (name, time.time() - t), flush=True)
        except Exception:
            bad += 1
            FAILED.append(name)
            print("FAIL %s\n%s" % (name, traceback.format_exc()), flush=True)
            if srv and srv.p.poll() is not None:
                print("     the server stopped:\n" + srv.output()[-3000:])
                srv = server()
    if srv and srv.stop() != 0:
        bad += 1
        print("FAIL server left with code %s\n%s" % (srv.p.returncode, srv.output()[-3000:]))
    print("%s: %d passed, %d failed" % (os.path.basename(sys.argv[0]), n - min(bad, n), bad))
    sys.exit(1 if bad else 0)
