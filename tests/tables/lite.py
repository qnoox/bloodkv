"""Database files of SQLite, read by desk and compared with what SQLite says about them:
python3 tests/tables/lite.py build/desk [part of a name]"""
import json, os, random, re, resource, shutil, sqlite3, struct, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor

DESK = os.path.abspath(sys.argv[1])
ONLY = sys.argv[2] if len(sys.argv) > 2 else ""
DIR = tempfile.mkdtemp(prefix="lite-")
bad = 0
random.seed(11)


def at(name): return os.path.join(DIR, name)
def few(): resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))  # nothing here needs more memory than that
def desk(*a, **k): return subprocess.run([DESK, *a], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60, preexec_fn=few, **k)
def result(name, ok, why=""):
    global bad
    print("ok  " if ok else "FAIL", name, "" if ok else str(why)[:600], flush=True)
    bad += not ok


def make(name, *steps, page=4096, text="UTF-8", before=(), reserve=0):
    if os.path.exists(at(name)): os.remove(at(name))
    c = sqlite3.connect(at(name), isolation_level=None)
    c.execute(f"pragma page_size={page}")
    c.execute(f"pragma encoding='{text}'")
    for s in before: c.execute(s)
    if reserve:
        # Some programs keep something of their own at the end of each page. SQLite goes by what the header says.
        c.execute("pragma user_version=1")
        c.close()
        d = bytearray(open(at(name), "rb").read())
        d[20] = reserve
        d[105:107] = struct.pack(">H", page - reserve)
        open(at(name), "wb").write(d)
        c = sqlite3.connect(at(name), isolation_level=None)
    for s in steps:
        if callable(s): s(c)
        elif isinstance(s, tuple): c.execute("begin"); c.executemany(*s); c.execute("commit")
        else: c.execute(s)
    return c


def quoted(n): return '"' + n.replace('"', '""') + '"'
def blob(t): return re.sub(rb"\\x([0-9A-F]{2})", lambda m: bytes([int(m[1], 16)]), t.encode("latin-1") if t.isascii() else t.encode())
def same(got, want, kind):
    if got is None or want is None: return got is want
    if kind == "BIGINT": return isinstance(want, int) and int(got) == want
    if kind == "DOUBLE": return not isinstance(want, (str, bytes)) and float(got) == float(want)
    if kind == "BLOB":
        if isinstance(want, float): return float(got) == want
        return blob(got) == (want if isinstance(want, bytes) else str(want).encode())
    if isinstance(want, float): return float(got) == want
    return got == str(want)


def differs(name, c, only=None, sort=False, opts=()):
    """What desk reads, against what SQLite says. Gives the first thing that differs."""
    r = desk("sheets", at(name), *opts)
    if r.returncode: return "sheets: " + r.stderr.decode(errors="replace").strip()
    said, t = {}, None
    for l in r.stdout.decode().split("\n"):
        m = re.match(r'  (?:"((?:[^"]|"")*)"|(\S+)) (.+)$', l)
        if m: said[t].append(((m[1] or "").replace('""', '"') if m[1] is not None else m[2], m[3]))
        elif l: t = l[:-2]; said[t] = []
    names = [x[0] for x in c.execute("select name from sqlite_schema where type='table' and name not like 'sqlite\\_%' escape '\\' and rootpage>0")]
    for t in only or names:
        # Hidden is 2 for a column that is only computed.
        cols = [x[1] for x in c.execute(f"pragma table_xinfo({quoted(t)})") if x[6] != 2]
        if t not in said: return f"{t} is not there, only {list(said)}"
        if cols != [x[0] for x in said[t]]: return f"{t}: columns {said[t]}, not {cols}"
        want = c.execute("select " + ",".join(map(quoted, cols)) + " from " + quoted(t) + ("" if sort else " not indexed")).fetchall()
        r = desk("dump", at(name), "sheet=" + t, *opts)
        if r.returncode: return f"{t}: {r.stderr.decode(errors='replace').strip()}"
        got = [json.loads(l) for l in r.stdout.decode().splitlines()]
        if len(got) != len(want): return f"{t}: {len(got)} rows, not {len(want)}"
        for i, (a, b) in enumerate(zip(got, want)):
            for j in range(len(cols)):
                if not same(a[j], b[j], said[t][j][1]): return f"{t} row {i} {cols[j]} {said[t][j][1]}: {str(a[j])[:80]!r} / {str(b[j])[:80]!r}"
    return ""


def words(n): return "".join(random.choice("abcdefgh äöü€𝄞 xyz") for _ in range(n))
def rows(n, long=0):
    """Some of everything, and sometimes a text that needs pages of its own."""
    v = []
    for i in range(n):
        size = random.choice([0, 1, 5, 20, 60]) if not long or random.random() > 0.1 else random.randrange(long)
        v.append((i * 3 - 50, None if i % 7 == 0 else words(size), random.choice([None, 0, 1, -1, 127, -129, 40000, -9000000, 2**31, -2**40, 2**63 - 1, -2**63, i]),
                  random.choice([None, 0.0, -0.5, 1e300, 5.0, float("inf"), float("-inf"), i / 7]), None if i % 5 == 0 else random.randbytes(size)))
    return v
ALL = "(id integer primary key, a text, b bigint, c double precision, d blob)"
INTO = "insert into {} values (?,?,?,?,?)"
CASES = {}
def case(f): CASES[f.__name__] = f; return f


@case
def pages():
    """All sizes of pages, with and without a part that others use, small and large trees."""
    for page in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536):
        for reserve in (0, 32, 7):
            if page - reserve < 480: continue
            long = 3 * page if page < 16384 else 90000
            c = make(f"p{page}-{reserve}.sqlite", "create table t" + ALL, "create table few" + ALL, "create table none" + ALL, "create table k(id int, a text, b, c real, d blob, primary key(a, id)) without rowid",
                     (INTO.format("t"), rows(4000 if page < 4096 else 1500, long)), (INTO.format("few"), rows(3)), (INTO.format("k"), [(r[0], r[1] or "", *r[2:]) for r in rows(1500, 2 * page)]), page=page, reserve=reserve)
            assert c.execute("pragma integrity_check").fetchone() == ("ok",)
            assert open(at(f"p{page}-{reserve}.sqlite"), "rb").read()[20] == reserve
            result(f"pages of {page}, {reserve} of them not used", not (w := differs(f"p{page}-{reserve}.sqlite", c)), w)


@case
def texts():
    for text in ("UTF-16le", "UTF-16be", "UTF-8"):
        c = make(f"{text}.sqlite", 'create table "größe [x]"(id integer primary key, "né" text default \'ü€𝄞\', b)', ("insert into \"größe [x]\"(id, b) values (?,?)", [(i, None) for i in range(5)]),
                 "create table t" + ALL, (INTO.format("t"), rows(3000, 9000)), "alter table t add column e text default 'später €'", "alter table t add column f default x'00ff'", text=text, page=1024)
        result(f"text in {text}", not (w := differs(f"{text}.sqlite", c)), w)


@case
def keys():
    """Which column is the number of the row, and the order of values where there is none."""
    steps = []
    for i, s in enumerate(["(a integer primary key, b)", "(a integer primary key desc, b)", "(a INTEGER, b, primary key(a))", "(a integer, b, primary key(a desc))", "(a int primary key, b)", "(b, a integer, constraint x primary key(\"a\" collate nocase asc) on conflict replace)",
                           "(a integer primary key autoincrement, b)", "(b, a integer constraint y primary key not null)", "([a] \"INTEGER\" primary key, b)", "(a integer(5) primary key, b)", "(a integer, b, primary key(a, b))", "(a integer unique, b)",
                           "(b, a integer, primary key(a autoincrement))", "(a /* , c */ integer -- ) b\n primary key, b) strict".replace("b) strict", "b int) strict"),
                           "(a integer primary key, b) without rowid", "(b, a integer primary key desc) without rowid", "(b, a, primary key(b, a)) without rowid", "(x default 5, b, a, primary key(a collate nocase, b, a)) without rowid", "(x, b, a collate nocase, primary key(a, b, a collate nocase, b)) without rowid",
                           "(x int, a int, b int, y int, constraint q unique(x) primary key(b, a) check(a > 0)) strict, without rowid"]):
        steps += [f"create table t{i}{s}"] + [(f"insert into t{i}(a, b) values (?, ?)", [(x * 7 % 101 + 1, x) for x in range(100)])]
    c = make("keys.sqlite", *steps)
    result("keys", not (w := differs("keys.sqlite", c)), w)
    ids = [-2**63, -2**63 + 1, -2**47, -2**31, -129, -1, 0, 1, 127, 128, 16383, 2**21, 2**31, 2**56, 2**63 - 2, 2**63 - 1]
    c = make("ids.sqlite", "create table t(a integer primary key, b)", ("insert into t values (?, ?)", [(i, str(i)) for i in ids]), "create table u(b)", "insert into u values (null), (1)")
    result("numbers of rows", not (w := differs("ids.sqlite", c)), w)


@case
def changed():
    """Tables that were changed after they had rows, and files with holes."""
    some = [("insert into t values (?,?,?,?,?)", rows(300))]
    more = ["a1", "a2 int default 5", "a3 text default 5", "a4 text default 1.50", "a5 int default '12'", "a6 real default 3", "a7 int default 4.0", "a8 default -7", "a9 default +3.5", "b1 int default -9223372036854775808", "b2 default null", "b3 text default 'it''s'",
            'b4 text default "twice"', "b5 blob default x'0aFF'", "b6 boolean default true", "b7 text default true", "b8 default (5)", "b9 text default ('x')", "c1 numeric default '1e3'", "c2 real default '7'", "c3 default 0x1F", "c4 int references t(id) on delete set default on update cascade", "c5 text not null default ''",
            "c6 int default 9223372036854775807", "c7 numeric(10, 2) default 10.25 check(c7 > 0)", "c8 text collate nocase default 'Q' references t(id)", "c9 text default -0x10", "d1 real default -0.0", "d2 default (-(5))", "d3 int default ' 8 '", "d4 text default yes"]
    c = make("added.sqlite", "create table t" + ALL, *some, *[f"alter table t add column {m}" for m in more], "insert into t(id) values (100000)", "create table u(a) -- the end", "insert into u values (1)", "alter table u add column b int default 6")
    result("columns that were added", not (w := differs("added.sqlite", c)), w)
    make("one.sqlite", "create table t(a)", "insert into t values (1)", "alter table t add column b int default 'none'", "alter table t add column c int default 9223372036854775808").close()
    r = desk("dump", at("one.sqlite")).stderr
    q = desk("dump", at("one.sqlite"), "ignore_errors=true").stdout
    result("a default that does not fit", b"row 1 has 'none'" in r and q == b'["1",null,null]\n', (r, q))
    c = make("moved.sqlite", "create table t" + ALL, *some, "alter table t rename column b to \"b b\"", "alter table t drop column a", "alter table t rename to \"new, (name)\"", "alter table \"new, (name)\" add column z default 1")
    result("columns that were renamed and dropped", not (w := differs("moved.sqlite", c)), w)
    c = make("computed.sqlite", "create table t(a int, b int as (a * 2), c int generated always as (a + 1) stored, d text generated always as ('x' || a) virtual, e)", ("insert into t(a, e) values (?, ?)", [(i, i * i) for i in range(500)]),
             "create table k(z int as (a) , a int, b int as (a * 2) stored, c, primary key(c, a)) without rowid", ("insert into k(a, c) values (?, ?)", [(i, -i) for i in range(500)]))
    result("computed columns", not (w := differs("computed.sqlite", c)), w)
    for how in ("none", "full", "incremental"):
        c = make(f"holes-{how}.sqlite", "create table t" + ALL, "create table u" + ALL, (INTO.format("t"), rows(5000, 6000)), (INTO.format("u"), rows(5000, 6000)), "create index i on t(a)", "delete from t where id % 3 = 0", "drop table u", "create table w" + ALL,
                 (INTO.format("w"), rows(500, 9000)), "update t set a = a || a where id % 5 = 0", *(["pragma incremental_vacuum(20)"] if how == "incremental" else []), before=[f"pragma auto_vacuum={how}"], page=1024)
        result(f"holes, auto_vacuum={how}", not (w := differs(f"holes-{how}.sqlite", c)), w)
    order = rows(6000)
    random.shuffle(order)
    c = make("mixed.sqlite", "create table t" + ALL, (INTO.format("t"), order), "create table k(id, a, b, c, d, primary key(d, id)) without rowid", (INTO.format("k"), [(*r[:4], r[4] or b"") for r in order]))
    result("rows in any order", not (w := differs("mixed.sqlite", c)), w)


@case
def wide():
    """Rows whose beginning alone is longer than a page, and very long values."""
    n = 1900
    c = make("wide.sqlite", "create table t(" + ",".join(f"c{i} {'text' if i % 3 else 'int'}" for i in range(n)) + ")", ("insert into t values (" + ",".join("?" * n) + ")", [[(words(3 if i % 50 else 300) if i % 3 else i * r) for i in range(n)] for r in range(5)]), page=512)
    result("1900 columns", not (w := differs("wide.sqlite", c)), w)
    c = make("long.sqlite", "create table t(id integer primary key, a, n int, b text)", ("insert into t values (?,?,?,?)", [(i, random.randbytes(3_000_000 + i), i, "x" * i * 300_000) for i in range(12)]))
    result("values of some megabytes", not (w := differs("long.sqlite", c)), w)


@case
def types():
    """Which type a column gets, and what becomes of values that do not fit."""
    want = {"INT": "BIGINT", "integer": "BIGINT", "TINYINT(1)": "BIGINT", "UNSIGNED BIG INT": "BIGINT", "boolean": "BIGINT", "BOOL": "BIGINT", "VARCHAR(20)": "VARCHAR", "NATIVE CHARACTER(70)": "VARCHAR", "CLOB": "VARCHAR", "Text": "VARCHAR", "BLOB": "BLOB", "": "BLOB",
            "REAL": "DOUBLE", "DOUBLE PRECISION": "DOUBLE", "float": "DOUBLE", "DECIMAL(10,2)": "DOUBLE", "numeric": "DOUBLE", "DATE": "DATE", "TIME": "TIME", "DATETIME": "TIMESTAMP", "TIMESTAMP": "TIMESTAMP", "uuid": "VARCHAR", "json": "VARCHAR", "[some thing]": "VARCHAR"}
    c = make("types.sqlite", "create table t(" + ",".join(f"c{i} {t}" for i, t in enumerate(want)) + ")")
    r = desk("sheets", at("types.sqlite")).stdout.decode()
    got = re.findall(r"^  c\d+ (\S+)$", r, re.M)
    result("types", got == list(want.values()), [x for x in zip(want, want.values(), got) if x[1] != x[2]])
    for name, type, value, text in [("text for a number", "int", "abc", None), ("a fraction for a whole number", "int", 1.5, None), ("bytes for text", "text", b"ab", None), ("a number for text", "uuid", 12, "12"), ("a fraction for text", "json", 0.1, "0.1"),
                                    ("text for a fraction", "real", "1,5", None), ("a number that a fraction cannot hold", "numeric", 2**53 + 1, None), ("a large one that it can", "numeric", 2**60, float(2**60)), ("NULL", "int", None, "NULL"),
                                    ("a day", "date", "2024-02-29", "2024-02-29"), ("a day that is none", "date", "2023-02-29", None), ("a day with a time", "date", "2024-02-29 10:00", None), ("a day at midnight", "date", "2024-02-29 00:00:00", "2024-02-29"), ("seconds that are a day", "date", 86400 * 366, "1971-01-02"),
                                    ("a day as a number", "date", 20240229, None), ("a moment", "datetime", "2024-02-29 10:20:30.5", "2024-02-29 10:20:30.5"), ("a moment elsewhere", "datetime", "2024-02-29T10:20:30+02:00", "2024-02-29 08:20:30"), ("seconds", "timestamp", 1700000000, "2023-11-14 22:13:20"),
                                    ("milliseconds", "timestamp", 1700000000000, None), ("seconds with a fraction", "timestamp", 1700000000.25, "2023-11-14 22:13:20.25"), ("days with a fraction", "timestamp", 2460310.5, None), ("a time", "time", "10:20:30", "10:20:30"), ("a time on the first day", "time", "2000-01-01 10:20:30.250", "10:20:30.25"), ("a time on another day", "time", "2001-01-01 10:20:30", None), ("a time as a number", "time", 1020, None),
                                    ("infinity", "real", float("inf"), "inf"), ("a word for true", "boolean", "true", None), ("bytes for nothing special", "", b"\x00a", "\\x00a")]:
        c = make("one.sqlite", f"create table t(v {type})", "insert into t values (null)", ("insert into t values (?)", [(value,)]))
        r, q, a = desk("dump", at("one.sqlite")), desk("dump", at("one.sqlite"), "ignore_errors=true"), desk("dump", at("one.sqlite"), "all_varchar=true")
        l = r.stdout.decode().splitlines()
        loose = [json.loads(x)[0] for x in q.stdout.decode().splitlines()]
        whole = [json.loads(x)[0] for x in a.stdout.decode().splitlines()]
        if text is None: ok = r.returncode == 1 and b"row 2 has" in r.stderr and loose == [None, None] and len(whole) == 2 and whole[1] == (value.decode() if isinstance(value, bytes) else str(value))
        else: ok = r.returncode == 0 and (json.loads(l[1])[0] == (None if text == "NULL" else text) or isinstance(text, float) and float(json.loads(l[1])[0]) == text) and len(whole) == 2
        result(f"{name}: {value!r} as {type or 'nothing'}", ok, (r, loose, whole))
    for sql in ("cast(x'ff41' as text)",):
        c = make("one.sqlite", "create table t(v text)", f"insert into t values ({sql})")
        r, a = desk("dump", at("one.sqlite")), desk("dump", at("one.sqlite"), "all_varchar=true")
        result("text that is not UTF-8", r.returncode == 1 and json.loads(a.stdout) == ["\\xFFA"], (r, a))


@case
def others():
    """What is no table with rows, and files that are something else."""
    c = make("others.sqlite", "create table t(a)", "insert into t values (1)", "create view v as select a + 1 as b from t", "create virtual table f using fts5(x)", "insert into f values ('some words')", "create trigger g after insert on t begin select 1; end", "create index i on t(a)", "analyze",
             "create table s(id integer primary key autoincrement)", "insert into s values (5)")
    r = desk("sheets", at("others.sqlite")).stdout.decode()
    result("tables of SQLite itself are left out", "sqlite_" not in r and "\ns ?" in r, r)
    for name, says in (("v", b"v is a view"), ("f", b"f is a virtual table (fts5)")):
        r = desk("dump", at("others.sqlite"), "sheet=" + name)
        result(f"{name} says why it cannot be read", r.returncode == 1 and says in r.stderr, r)
    result("tables beside them", not (w := differs("others.sqlite", c, only=["t", "s", "f_content", "f_data", "f_docsize"])), w)
    for name in ("any.db", "any.bin", "any"):
        copy("others.sqlite", name); r = desk("dump", at(name), "sheet=s")
        result(f"known by its first bytes: {name}", r.stdout == b'["5"]\n', r)
    c.close()
    d = open(at("others.sqlite"), "rb").read()
    for name, data, says in (("empty", b"", b"there is no table"), ("text", b"id,name\n1,ann\n" * 20, b"not an SQLite file"), ("short", d[:5000], b"damaged"), ("half", d[:len(d) // 4096 // 2 * 4096], b"damaged"), ("new", d[:19] + b"\3" + d[20:], b"newer version"), ("odd", d[:16] + b"\x10\x01" + d[18:], b"damaged")):
        open(at(name + ".sqlite"), "wb").write(data)
        r = desk("dump", at(name + ".sqlite"))
        result(f"a file that is {name}", r.returncode == 1 and says in r.stderr, r)


def copy(name, to):
    for e in ("", "-wal", "-journal"):
        if os.path.exists(at(to) + e): os.remove(at(to) + e)
        if os.path.exists(at(name) + e): shutil.copy(at(name) + e, at(to) + e)


@case
def logs():
    """Changes that are not in the file yet."""
    for page, text in ((4096, "UTF-8"), (512, "UTF-16le"), (65536, "UTF-8")):
        c = make("w.sqlite", "create table t" + ALL, (INTO.format("t"), rows(500, 5000)), "pragma journal_mode=wal", "pragma wal_autocheckpoint=0", page=page, text=text)
        copy("w.sqlite", "x.sqlite")
        # Only in the log: new rows, changed ones, a new table, and one that is gone.
        c.execute("begin"); c.execute("insert into t(id, a) values (-1000, 'new')"); c.execute("commit")
        c.execute("create table u as select * from t limit 200"); c.execute("update t set a = 'other' where id % 2 = 0"); c.execute("delete from t where id > 900")
        def seen(what, of="w.sqlite"): copy(of, "x.sqlite"); w = differs("x.sqlite", c); result(f"{what}, pages of {page}", not w, w)
        seen("a log")
        c.execute("pragma wal_checkpoint(passive)"); seen("a log that was moved over but not begun anew")
        c.execute("insert into t(id, a) values (-1001, 'newer')"); seen("a log that began anew over an old one")
        c.execute("drop table u"); c.execute("vacuum"); seen("a file that has become shorter")
        c.execute("pragma wal_checkpoint(truncate)"); seen("an empty log")
        # A change that is not complete, large enough that a part of it is in the log already.
        n = c.execute("select count(*) from t").fetchone()[0]
        c.execute("pragma cache_size=5"); c.execute("begin"); c.executemany("insert into t(a) values (?)", [("x" * page,)] * 60)
        copy("w.sqlite", "x.sqlite"); r = desk("read", at("x.sqlite"))
        result(f"a change that is not complete, pages of {page}", os.path.getsize(at("x.sqlite-wal")) > 10 * page and r.stdout == b"%d rows\n" % n, r)
        c.execute("rollback"); c.execute("insert into t(id, a) values (-1002, 'last')"); seen("a log with a change that was taken back")
        # The end of the log is missing, as after a crash: what came before counts. Compared with SQLite, which mends its own copy.
        c.executemany("insert into t(a) values (?)", [("y" * 100,)] * 20)
        size, ok = os.path.getsize(at("w.sqlite-wal")), True
        for cut in [random.randrange(32, size) for _ in range(12)] + [0, 20, 32]:
            copy("w.sqlite", "x.sqlite"); os.truncate(at("x.sqlite-wal"), cut); copy("x.sqlite", "y.sqlite")
            q = sqlite3.connect(at("y.sqlite")); w = differs("x.sqlite", q); q.close()
            if w: ok = f"cut at {cut}: {w}"; break
        result(f"a log without its end, pages of {page}", ok is True, ok)
        for _ in range(12):
            copy("w.sqlite", "x.sqlite"); d = bytearray(open(at("x.sqlite-wal"), "rb").read()); i = random.randrange(len(d)); d[i] ^= 1 << random.randrange(8); open(at("x.sqlite-wal"), "wb").write(d); copy("x.sqlite", "y.sqlite")
            q = sqlite3.connect(at("y.sqlite"))
            try: w = differs("x.sqlite", q)
            except sqlite3.Error as e: w = "" if desk("read", at("x.sqlite")).returncode == 1 else str(e)
            q.close()
            if w: ok = f"byte {i}: {w}"; break
        result(f"a log with a wrong bit, pages of {page}", ok is True, ok)
        c.close()
        result(f"after closing, pages of {page}", not os.path.exists(at("w.sqlite-wal")) and not (w := differs("w.sqlite", sqlite3.connect(at("w.sqlite")))), w)
    # A link leads to a file whose log lies there.
    c = make("w.sqlite", "create table t(a)", "pragma journal_mode=wal", "insert into t values (1)")
    os.symlink(at("w.sqlite"), at("link.sqlite"))
    result("a link to a file with a log", not (w := differs("link.sqlite", c)), w)
    os.remove(at("link.sqlite")); c.close()


@case
def journals():
    """Half a change, which SQLite would undo."""
    for mode in ("delete", "truncate", "persist"):
        c = make("j.sqlite", "create table t" + ALL, (INTO.format("t"), rows(2000)), f"pragma journal_mode={mode}", "update t set a = 'y' where id = 1")
        result(f"no change under way, {mode}", not (w := differs("j.sqlite", c)), w)
        c.execute("pragma cache_size=5"); c.execute("begin immediate"); c.execute("update t set a = 'z' where id = 4")
        copy("j.sqlite", "x.sqlite"); r = desk("read", at("x.sqlite"))
        result(f"a change that has not touched the file yet, {mode}", r.stdout == b"2000 rows\n", r)
        c.execute("update t set a = a || 'half'")
        copy("j.sqlite", "x.sqlite"); r = desk("read", at("x.sqlite"))
        result(f"half a change, {mode}", r.returncode == 1 and b"is not complete" in r.stderr, r)
        q = sqlite3.connect(at("x.sqlite")); q.execute("select count(*) from t").fetchone(); q.close()
        c.execute("rollback")
        result(f"after SQLite has undone it, {mode}", not (w := differs("x.sqlite", c)), w)
        c.close()


@case
def busy():
    """Another program goes on writing. What is read is one state of the file, or an error."""
    n = 6000
    for mode in ("wal", "delete", "truncate", "persist"):
        c = make("busy.sqlite", "create table t(id integer primary key, v int, pad text)", ("insert into t values (?, 0, ?)", [(i, "x" * 300) for i in range(n)]), f"pragma journal_mode={mode}", "pragma synchronous=off", "pragma wal_autocheckpoint=300", "pragma cache_size=50")
        stop, wrote = threading.Event(), [0]
        def write():
            w, r = sqlite3.connect(at("busy.sqlite"), isolation_level=None, timeout=30), random.Random(3)
            w.execute("pragma synchronous=off"); w.execute("pragma cache_size=50"); w.execute("pragma wal_autocheckpoint=300")
            while not stop.is_set():
                # The sum of all stays the same, and the rows of one change lie far from each other.
                k = r.randrange(1, 9)
                w.execute("begin immediate"); w.execute("update t set v = v + ? where id % 97 = 5", (k,)); w.execute("update t set v = v - ? where id % 97 = 60", (k,)); w.execute("commit"); wrote[0] += 1
                time.sleep(r.choice([0, 0, 0.001, 0.02]))
            w.close()
        size = [len([i for i in range(n) if i % 97 == k]) for k in (5, 60)]; assert size[0] == size[1]
        t = threading.Thread(target=write); t.start()
        good, refused, wrong, seen, end = 0, 0, "", set(), time.time() + 4
        while time.time() < end and not wrong:
            r = desk("dump", at("busy.sqlite"))
            if r.returncode == 1:
                refused += 1
                if not re.search(b"has been changed while|is not complete", r.stderr): wrong = r.stderr
                continue
            v = [int(json.loads(l)[1]) for l in r.stdout.splitlines()]
            if len(v) != n or sum(v) or len({v[i] for i in range(n) if i % 97 == 5}) != 1: wrong = (len(v), sum(v), len(set(v)))
            good += 1; seen.add(max(v))
        stop.set(); t.join(); c.close()
        result(f"{wrote[0]} changes meanwhile, {mode}: {good} times one state, {refused} times an error", not wrong and good + refused > 5 and wrote[0] > 20, wrong)


@case
def damaged():
    """Bytes that are wrong: no crash, no end that never comes, and never other rows than SQLite would give."""
    c = make("d.sqlite", "create table t" + ALL, (INTO.format("t"), rows(120, 1500)), "create table k(id int, a text, b, c real, d blob, primary key(a, id)) without rowid", (INTO.format("k"), [(r[0], r[1] or "", *r[2:]) for r in rows(60, 900)]), "create index i on t(b)", page=512)
    c.close()
    good = open(at("d.sqlite"), "rb").read()
    n = int(os.environ.get("FLIPS", 1500))
    dice = [(i, random.Random(i)) for i in range(n)]
    def one(x):
        i, r = x
        d = bytearray(good)
        for _ in range(r.choice([1, 1, 2, 5])):
            # Half of them where a page begins: that is where the tree is.
            p = r.randrange(len(d) // 512) * 512 + r.choice([r.randrange(512), r.randrange(30)])
            if p >= 100 or p in range(16, 100): d[p] = r.choice([0, 1, 0xff, d[p] ^ (1 << r.randrange(8)), r.randrange(256)])
        name = f"d{i}.sqlite"
        open(at(name), "wb").write(d)
        said = []
        for t in ("t", "k"):
            try: o = desk("dump", at(name), "sheet=" + t)
            except subprocess.TimeoutExpired: return f"{i} {t}: no end", 0, 0
            if o.returncode not in (0, 1): return f"{i} {t}: {o.returncode} {o.stderr[-300:]}", 0, 0
            if o.returncode: said.append(None); continue
            got = [json.loads(l) for l in o.stdout.decode().splitlines()]
            q = sqlite3.connect(at(name)); q.text_factory = lambda b: b.decode(errors="replace")
            try: want = q.execute(f"select * from {t} not indexed").fetchall()
            except (sqlite3.Error, MemoryError): said.append(False); continue
            finally: q.close()
            kinds = ["BIGINT", "VARCHAR", "BIGINT" if t == "t" else "BLOB", "DOUBLE", "BLOB"]
            if len(got) != len(want) or not all(same(a, b, k) for g, w in zip(got, want) for a, b, k in zip(g, w, kinds)): return f"{i} {t}: {len(got)} rows that are not those of SQLite, {len(want)}", 0, 0
            said.append(True)
        os.remove(at(name))
        return "", said.count(True), said.count(None)
    with ThreadPoolExecutor(2) as e: v = list(e.map(one, dice))
    wrong = [x[0] for x in v if x[0]]
    result(f"{n} files with wrong bytes: {sum(x[1] for x in v)} tables like those of SQLite, {sum(x[2] for x in v)} refused", not wrong, wrong[:5])


for name, f in CASES.items():
    if ONLY in name:
        try: f()
        except Exception as e: result(name, False, repr(e)); raise
shutil.rmtree(DIR) if not bad else print("the files are in", DIR)
print("all the same as in SQLite" if not bad else f"{bad} wrong")
sys.exit(bad > 0)
