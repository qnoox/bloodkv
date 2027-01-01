"""Questions about more than fits into the memory: with files for temporary data they give the same answer as with enough memory, row for row,
and the same as DuckDB.

    python3 sqlspill.py path/to/desk [seconds=30 [seed]]

First come fixed questions, then for so many seconds (only those if it is negative) random ones over small tables, with hardly any memory.
"""
import os, random, re, resource, shutil, signal, subprocess, sys, tempfile, time
import sqlfuzz, sqlkit

SMALL = "2MB"
TABLES = """
create view big as select range i, (range * 7919) % 60013 k, (range * 104729) % 1000003 * 0.37 f, 'text ' || ((range * 31) % 30011) s, case when range % 13 = 0 then null else (range * 17) % 997 end n, [range % 7, range] l from range(75000);
create view more as select range i, (range * 5167) % 70001 k, (range * 7) % 1009 * 1.1 f, 'text ' || ((range * 37) % 41011) s, case when range % 11 = 0 then null else range % 1013 end n, {'a': range, 'b': 'x' || range % 100} r from range(50000);
create view skew as select range i, case when range % 10 < 8 then 7 else range end k, range % 1000 v, repeat('z', 30) || range pad from range(40000);
create view few as select range i, case when range % 20000 = 0 then 7 else range end k, range % 1000 v from range(45000);
"""

# What comes out has its own order here, or that of the rows: both times it must be the same.
ASKS = """
select * from big order by k, i
select * from big order by s desc, f limit 20 offset 50000
select * from big order by n nulls first, k desc, i
select l, s from big order by l desc
select r, n from more order by r.b, i
select f, s from big order by k
select * from (select * from big order by k) limit 60000 offset 5000
select k, count(*), sum(f), min(s), max(i), avg(n) from big group by k
select s, sum(i) from big group by s order by s
select distinct s, n from big
select distinct k from big order by k
select i, list(n), first(s), string_agg(s, '-') from big group by i
select k, list(s order by i desc), count(*) from big group by k
select i % 5 g, count(distinct s), count(*), sum(f), count(distinct k) filter (where n > 3), sum(distinct n) from big group by g
select count(distinct s), count(distinct i), avg(f), sum(distinct f) from big
select n, list(distinct s order by s desc) from big where i % 3 = 0 group by n
select k, n, count(*), grouping(k), grouping(n) from big group by grouping sets ((k, n), (k), ())
select k, s, count(*) from big group by rollup (k, s)
select k, sum(f order by s), count(distinct n), list(i order by n, i), min(f) filter (where i % 2 = 0) from big group by k
select first(i order by s, k), last(s order by f, i) from big
select md5(string_agg(s, ',' order by k, i)) from big where i % 3 = 1
select a.i, b.i, a.s, b.f from big a join more b on a.k = b.k
select a.i, b.i, b.r from big a left join more b on a.k = b.k and b.i % 3 = 0
select a.i, b.i, a.s from big a right join more b on a.i = b.k
select a.i, b.i, a.f, b.s from big a full join more b on a.i = b.i * 2 and a.k > b.k
select a.i, a.s from big a where a.s in (select s from more where i % 2 = 0)
select a.i, a.s from big a where exists (select 1 from more b where b.s = a.s and b.k > a.k)
select a.i, a.s from big a where not exists (select 1 from more b where b.k = a.k)
select a.i, a.s not in (select s from more) q from big a
select a.i, a.i in (select n from more b where b.k = a.k) from big a where a.i % 4 = 0
select a.i, (select max(b.i) from more b where b.k = a.k) m from big a
select a.i, b.i, b.pad from skew a join (select * from skew where i % 2 = 0) b on a.i = b.k where a.k <> 7
select count(*), sum(a.v), min(b.pad) from few a join skew b on a.k = b.k
select a.i, b.i from few a join skew b on a.k = b.k and a.v > b.v
select a.i, b.i, b.pad from few a left join skew b on a.k = b.k and a.v + 500 = b.v
select a.i, b.i, a.v, b.pad from few a full join skew b on a.k = b.k and a.v + 500 = b.v
select a.i, b.i, b.pad from few a right join skew b on a.k = b.k and a.v < b.v and b.i % 100 = 0
select a.i, a.v from few a where a.k in (select k from skew b where b.pad > 'z' || a.v)
select a.i, a.v in (select b.v from skew b where b.k = a.k and b.pad > 'z' || a.i) from few a
select a.i, a.k in (select case when i % 1000 = 999 then null else i end from skew) from few a
select a.i, a.k + 1 in (select i from big) q from few a
select a.i, a.k from few a where a.k + 100000 not in (select i from big)
select a.i, b.i, b.pad from few a join skew b on a.i < b.i and a.v = 999 and a.i % 7 = 0 and b.v = a.i % 13
select a.i, b.i from (select * from few where i % 10000 = 9) a left join skew b on a.i * 2 between b.i and b.i + 1 and b.pad > 'z' || a.v
select a.i, b.i from (select * from few where i % 10000 = 9) a full join big b on a.i * 2 between b.i and b.i + 1 and b.s > 'text' || a.v
select a.i, b.i, b.f from big a asof join more b on a.k = b.k and a.i >= b.i
select count(*), min(b.s) from (select * from few where i % 1000 = 0) a, more b where a.i % 7 = b.i % 7
with c as (select k, s, f from big) select a.k, a.s, b.f from c a join c b on a.k = b.k and a.s = b.s where a.f <= b.f
select k, s from big union select k, s from more
select k from big intersect select k from more
select k, n from big except select k, n from more
select k, n from big except all select k, n from more
select k from big intersect all select k from more
select distinct on (k) k, i, s from big order by k, i desc
select distinct on (k, n) * from big order by n, s desc
select i, s, row_number() over (partition by k order by i desc), lag(f, 1) over (partition by k order by i) from big
select i, sum(f) over (partition by k, n order by i), rank() over (partition by k order by s desc), l from big
select i, count(*) over (partition by s) c, max(k) over (partition by s) from big where n > 100
select i, v, sum(i) over (partition by k % 1000 order by v, i rows 3 preceding) from few
with c as materialized (select k, s, f, i from big) select count(*), sum(f) from (select * from c union all select * from c)
select k, count(*) c from (select k from big union all select k from more) group by k order by c desc, k
select * from (select k, count(*) c from big group by k) a join (select k, count(*) d from more group by k) b using (k) order by k
""".strip().split("\n")

# These need the memory, whatever there is on the disk.
NEVER = ["select list(range) from range(1000000)", "select a.i, b.i from few a asof join skew b on a.k = b.k and a.i >= b.i"]
# What comes first is not defined with several threads, nor for DuckDB.
LOOSE = re.compile(r"first\(|list\(s\)|string_agg\(s, '-'\)|list\(n\)")

tries = fails = 0


def fail(*what):
    global fails
    fails += 1
    print("FAIL", *what, flush=True)


def both(desk, asks, room, threads=1, small=SMALL, tables=TABLES):
    """The answers with enough memory, with too little and the disk, and with too little and no disk."""
    pre = [f"set threads={threads}", tables]
    have, how = sqlkit.ours(desk, pre + asks, 900)
    less, how2 = sqlkit.ours(desk, pre + [f"set memory_limit='{small}'; set temp_directory='{room}'"] + asks, 900)
    none, _ = sqlkit.ours(desk, pre + [f"set memory_limit='{small}'"] + asks, 900)
    if how or how2:
        fail("the program ended", how, how2)
    return list(zip(asks, have[2:], less[3:], none[3:]))


def exact(a, b):
    if a is None or b is None:
        return "no answer"
    if a.bad != b.bad:
        return f"{a.bad} | {b.bad}"
    if a.names != b.names or a.types != b.types or len(a.rows) != len(b.rows):
        return f"{len(a.rows)} rows and {len(b.rows)}, {a.types} {b.types}"
    for i, (x, y) in enumerate(zip(a.rows, b.rows)):
        if x != y:
            return f"row {i}: {str(x)[:200]} | {str(y)[:200]}"
    return None


def fixed(desk, room):
    global tries
    try:
        import duckdb
        con = duckdb.connect()
        con.execute("set threads=2; set memory_limit='1GB'")
        for t in TABLES.strip().split(";\n"):
            con.execute(t.rstrip(";"))
    except ImportError:
        con = None
    n = 0
    for q, a, b, c in both(desk, ASKS, room):
        tries += 1
        bad = exact(a, b)
        if bad:
            fail(q, "\n   ", bad)
        if a is not None and a.bad is not None:
            fail(q, "\n   ", a.bad)
        n += c is not None and (c.bad or "").startswith("Out of Memory Error")
        if con and a is not None and a.bad is None and not LOOSE.search(q):
            no = sqlkit.same(b, sqlkit.real(con, q), ordered=False, names=False)
            if no:
                fail("DuckDB:", q, "\n   ", no[:500])
    print(n, "of", len(ASKS), "do not fit into", SMALL, flush=True)
    if n < len(ASKS) * 0.8:
        fail("too few questions need the disk")
    for q, a, b, c in both(desk, NEVER, room):
        tries += 1
        if b is None or not (b.bad or "").startswith("Out of Memory Error"):
            fail(q, "should not fit:", b)
    for q, a, b, _ in both(desk, ASKS, room, threads=3):
        tries += 1
        bad = None if LOOSE.search(q) else sqlkit.same(b, a, ordered=False)
        if bad:
            fail("three threads:", q, "\n   ", bad[:600])


def taken(desk, make):
    """How many bytes the tables themselves take: that is in the complaint when there is no room for anything else."""
    a, _ = sqlkit.ours(desk, make + ["set memory_limit='1KB'", "select list(i) from range(1000) t(i)"])
    n, unit = re.search(r"\(([\d.]+) (\w+)/", a[-1].bad).groups()
    return float(n) * {"bytes": 1, "KiB": 1 << 10, "MiB": 1 << 20, "GiB": 1 << 30}[unit]


def ask(desk, texts, limit, threads):
    """As `ours`, but nothing when that takes too long or has millions of rows."""
    def lean():
        sqlkit.lean()
        resource.setrlimit(resource.RLIMIT_FSIZE, (256 << 20, 256 << 20))
    with tempfile.TemporaryFile() as f, tempfile.TemporaryFile() as to:
        f.write("\n;;\n".join([f"set threads={threads}", *texts]).encode())
        f.seek(0)
        try:
            how = subprocess.run([desk, "sql"], stdin=f, stdout=to, stderr=subprocess.PIPE, timeout=limit, preexec_fn=lean).returncode
        except subprocess.TimeoutExpired:
            return None, "too long"
        if how == -signal.SIGXFSZ or to.tell() > 32 << 20:
            return None, "too much"
        to.seek(0)
        a = sqlkit.read(to.read().decode())[1:]
        return a + [None] * (len(texts) - len(a)), how


def wild(desk, room, seconds, seed):
    """Random questions. Those that cannot do with so little are left out, and counted."""
    global tries
    until, turn, tight, short, slow = time.time() + seconds, 0, 0, 0, 0
    while time.time() < until and fails < 10:
        r = random.Random(f"{seed} {turn}")
        m = sqlfuzz.Maker(r)
        make = [s for _ in range(r.randint(1, 3)) for s in m.table()]
        while not any("range(" in s for s in make):     # one that is not small
            m.tables.clear()
            make = [s for _ in range(r.randint(1, 3)) for s in m.table()]
        asks, sorts = zip(*[m.ask() for _ in range(12)])
        threads = r.choice([1, 1, 3])
        room_for = r.choice([5, 10, 20, 50, 100, 200]) << 10
        turn += 1
        have, how = ask(desk, ["set memory_limit='60MB'", *make, *asks], 5, threads)
        if have is None:
            slow += 1
            continue
        # Those that need a lot would take very long with next to nothing.
        fine = [i for i in range(len(asks)) if have[len(make) + 1 + i] is not None and not (have[len(make) + 1 + i].bad or "").startswith("Out of Memory Error")]
        asks, sorts, have = [asks[i] for i in fine], [sorts[i] for i in fine], [have[len(make) + 1 + i] for i in fine]
        small = f"{(taken(desk, make) + room_for) / 1000:.0f}KB"
        less, how = ask(desk, [*make, f"set memory_limit='{small}'; set temp_directory='{room}'", *asks], 120, threads)
        none, _ = ask(desk, [*make, f"set memory_limit='{small}'", *asks], 120, threads)
        if less is None and how == "too much":
            slow += 1
            continue
        if less is None or none is None:
            fail(f"seed {seed}, turn {turn - 1}, {small}, {threads} threads:", how)
            continue
        for q, by, a, b, c in zip(asks, sorts, have, less[len(make) + 1:], none[len(make) + 1:]):
            tries += 1
            if b is not None and (b.bad or "").startswith("Out of Memory Error"):
                short += 1
                continue
            tight += c is not None and (c.bad or "").startswith("Out of Memory Error")
            bad = exact(a, b) if threads == 1 else sqlkit.same(b, a, ordered=by)
            if bad:
                fail(f"seed {seed}, turn {turn - 1}, {small}, {threads} threads:", q, "\n   ", bad, *([how] if how else []))
    print(f"random, seed {seed}: {tight} went on with the disk, {short} could not, {slow} times 12 took too long")


def edges(desk, room):
    """No folder, a limit, and a disk that is full: an error that says so, and the next question is answered."""
    global tries
    asks = {"sort": "select i from big order by s, k limit 1 offset 74000", "group": "select count(*) from (select k, s, min(f) from big group by k, s)", "join": "select count(*), min(a.s), max(b.s) from big a join big b on a.i = b.i"}
    cases = [("''", "1TB", "Out of Memory Error: failed to allocate data of size "), (f"'{room}'", "1MB", "Out of Memory Error: failed to offload data of size "), (f"'{room}/not/there'", "1TB", "Out of Memory Error: this needs more memory than it may have, and there is no file for the rest: ")]
    small = tempfile.mkdtemp(prefix="full", dir=room)
    full = subprocess.run(["mount", "-t", "tmpfs", "-o", "size=1m", "tmpfs", small], capture_output=True).returncode == 0 if sys.platform == "linux" else False
    if full:
        cases.append((f"'{small}'", "1TB", "IO Error: temporary data cannot be written: there is no room left on the disk"))
    else:
        print("left out: a disk that is full, because nothing can be mounted here")
    try:
        for folder, most, why in cases:
            for name, q in asks.items():
                tries += 1
                got, how = sqlkit.ours(desk, [TABLES, f"set memory_limit='{SMALL}'; set temp_directory={folder}; set max_temp_directory_size='{most}'", q, "select 1", f"set temp_directory='{room}'; set max_temp_directory_size='1GB'", q])
                if not (got[2].bad or "").startswith(why) or got[3].rows != [("1",)] or got[5].bad is not None or how:
                    fail(name, folder, most, got[2:], how)
    finally:
        if full:
            subprocess.run(["umount", small])
        os.rmdir(small)


def main():
    desk = os.path.abspath(sys.argv[1])
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 30
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else random.randrange(1 << 30)
    room = tempfile.mkdtemp(prefix="spill")
    try:
        if seconds >= 0:
            fixed(desk, room)
            edges(desk, room)
        wild(desk, room, abs(seconds), seed)
        if os.listdir(room):
            fail("files are left:", os.listdir(room))
    finally:
        shutil.rmtree(room)
    print(f"{tries} questions, {fails} failures")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
