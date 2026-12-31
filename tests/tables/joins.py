"""Joins over files, compared with DuckDB: python3 joins.py path/to/bloodkv [seconds=20] [seed]

The tables are those of TPC-H, small ones, in files that tell everything about their columns, a part of it, or nothing. The
order of joins is chosen from that, and no answer may depend on it. First come the 22 questions, then how much work those
over many tables are, and then random joins until the time is up. With the same seed the same ones come.
"""
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sqlkit
import sqlspeed

NAMES = "region nation supplier part partsupp customer orders lineitem".split()
# Questions over many tables, and how many rows may come out of all their joins together. In the order that follows from the
# number of rows alone it is 13069, 68919 and 138383.
MOST = {"h05": 6000, "h07": 10000, "h09": 40000}
KEYS = {"region": "r_regionkey", "nation": "n_nationkey", "supplier": "s_suppkey", "part": "p_partkey", "customer": "c_custkey", "orders": "o_orderkey"}
# What may be compared with what.
LINKS = [("nation.n_regionkey", "region.r_regionkey"), ("supplier.s_nationkey", "nation.n_nationkey"), ("customer.c_nationkey", "nation.n_nationkey"),
         ("customer.c_nationkey", "supplier.s_nationkey"), ("partsupp.ps_partkey", "part.p_partkey"), ("partsupp.ps_suppkey", "supplier.s_suppkey"),
         ("orders.o_custkey", "customer.c_custkey"), ("lineitem.l_orderkey", "orders.o_orderkey"), ("lineitem.l_partkey", "part.p_partkey"),
         ("lineitem.l_suppkey", "supplier.s_suppkey"), ("lineitem.l_partkey", "partsupp.ps_partkey"), ("lineitem.l_suppkey", "partsupp.ps_suppkey")]
FILTERS = {
    "region": ["r_name = 'ASIA'", "r_regionkey < 3", "r_name in ('EUROPE', 'AFRICA', 'nowhere')"],
    "nation": ["n_name = 'GERMANY'", "n_name like 'I%'", "n_nationkey between 3 and 17", "n_regionkey <> 1"],
    "supplier": ["s_acctbal > 5000", "s_suppkey <= 40", "s_name = 'Supplier#000000007'", "s_comment not like '%special%'"],
    "part": ["p_size = 15", "p_type like '%BRASS'", "p_brand = 'Brand#23'", "p_retailprice < 950", "p_size in (1, 2, 3, 49)", "p_name = 'nothing like that'"],
    "partsupp": ["ps_availqty > 8000", "ps_supplycost < 100.5", "ps_partkey = 7", "ps_comment is null"],
    "customer": ["c_mktsegment = 'BUILDING'", "c_acctbal < 0", "c_custkey > 1200", "c_phone < '15'"],
    "orders": ["o_orderdate >= date '1995-01-01' and o_orderdate < date '1995-04-01'", "o_orderstatus = 'F'", "o_totalprice > 300000", "o_orderkey < 500", "o_orderdate > date '2020-01-01'"],
    "lineitem": ["l_shipdate between date '1994-01-01' and date '1994-06-30'", "l_quantity < 5", "l_returnflag = 'R'", "l_commitdate < l_receiptdate", "l_shipmode in ('MAIL', 'SHIP')", "l_discount = 0.05"],
}


def col(of, called):
    t, c = of.split(".")
    return f"{called[t]}.{c}"


def alone(t, conds):
    """Whether no other table hangs on this one, so that it can be in a subquery."""
    return not any(t in (a.split(".")[0], b.split(".")[0]) for u, v in conds if u != t for a, b in v)


def ask(r):
    """A random question: tables that hang together, some of them outside or in a subquery, and only a few rows to answer with."""
    for _ in range(100):
        first = r.choice(NAMES)
        joined, conds, rest = [first], [], []
        for _ in range(r.choice([1, 2, 2, 3, 3, 4, 5, 6])):
            ways = [(a, b) for a, b in LINKS if (a.split(".")[0] in joined) != (b.split(".")[0] in joined)]
            if not ways:
                break
            a, b = r.choice(ways)
            new = a.split(".")[0] if a.split(".")[0] not in joined else b.split(".")[0]
            joined.append(new)
            conds.append((new, [(a, b)]))
            for x, y in LINKS:      # the other ways to the same table, sometimes
                if (x, y) != (a, b) and {x.split(".")[0], y.split(".")[0]} <= set(joined) and new in (x.split(".")[0], y.split(".")[0]) and r.random() < 0.5:
                    conds[-1][1].append((x, y))
        if len(joined) > 1:
            break
    called = {t: t[0] + str(i) for i, t in enumerate(joined)}
    says = lambda t: [re.sub(r"\b[a-z]+_[a-z]+\b", lambda m: f"{called[t]}.{m.group(0)}", r.choice(FILTERS[t]))] if r.random() < 0.4 else []
    eq = lambda v: [f"{col(a, called)} = {col(b, called)}" if r.random() < 0.5 else f"{col(b, called)} = {col(a, called)}" for a, b in v]
    where, text, shown = says(first), f"{first} {called[first]}", [first]
    style = r.random()
    for t, on in conds:
        how = r.random()
        on = eq(on)
        # `a, b left join c` joins c to b alone, so there is one way or the other, not both.
        if style < 0.5 and (how < 0.75 or not alone(t, conds)):
            text += f", {t} {called[t]}"
            where += on + says(t)
            shown.append(t)
        elif style >= 0.5 and how < 0.55:
            text += f" join {t} {called[t]} on {' and '.join(on + says(t))}"
            shown.append(t)
        elif style >= 0.5 and how < 0.8:
            text += f" {r.choice(['left', 'left', 'right', 'full'])} join {t} {called[t]} on {' and '.join(on + (says(t) if r.random() < 0.5 else []))}"
            shown.append(t)
        elif alone(t, conds):
            rest.append(f"{r.choice(['exists', 'exists', 'not exists'])} (select * from {t} {called[t]} where {' and '.join(on + says(t))})")
        else:
            text += f" join {t} {called[t]} on {' and '.join(on)}"
            shown.append(t)
    if r.random() < 0.1:
        text += ", region far"
    if r.random() < 0.1 and len(shown) > 1:
        a, b = r.sample(shown, 2)
        if a in KEYS and b in KEYS:
            where.append(f"({called[a]}.{KEYS[a]} < {called[b]}.{KEYS[b]} or {called[a]}.{KEYS[a]} = 3)")
    keys = [f"{called[t]}.{KEYS[t]}" for t in shown if t in KEYS] or [f"{called[shown[0]]}.{'ps_partkey' if shown[0] == 'partsupp' else 'l_orderkey'}"]
    said = " and ".join(where + rest)
    sums = ", ".join(["count(*) n"] + [f"sum({k}) s{i}, count({k}) c{i}, min({k}) l{i}" for i, k in enumerate(keys)])
    by = r.choice(keys)
    if r.random() < 0.3:
        return f"select {by} % 7 g, {sums} from {text}{' where ' + said if said else ''} group by 1 order by 1 nulls last"
    return f"select {sums} from {text}{' where ' + said if said else ''}"


class Ours:
    """`bloodkv sql` over the tables in one kind of file."""

    def __init__(self, bin, begin, args=()):
        self.bin, self.begin, self.args = bin, begin, list(args)

    def ask(self, texts, limit=120):
        said = ";\n".join(self.begin + [x for t in texts for x in (t, "select '<end>' as mark")]) + ";\n"
        p = subprocess.run([self.bin, "sql", "--ndjson", *self.args], input=said.encode(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limit, preexec_fn=sqlkit.lean)
        parts = p.stdout.decode("utf-8", "replace").split('{"mark":"<end>"}\n')
        # What comes after a question that ended the program was not asked.
        return (parts[:-1] + [parts[-1] + " " + str(p.returncode)] + [None] * len(texts))[: len(texts)]


def plain(x):
    """A value so that both sides have the same one, but for the last digits of sums."""
    if x is None or isinstance(x, (bool, str)):
        return x
    if isinstance(x, (int, float)) or type(x).__name__ == "Decimal":
        return float(f"{float(x):.9g}")
    return str(x)


def differ(said, want):
    """What is wrong with an answer, if anything is."""
    if said is None:
        return None
    try:
        rows = [tuple(plain(v) for v in json.loads(line).values()) for line in said.splitlines()]
    except ValueError:
        return said[-300:]
    want = [tuple(plain(v) for v in row) for row in want]
    return None if rows == want else f"{len(rows)} rows, DuckDB has {len(want)}; the first of them {rows[:2]} and {want[:2]}"


def theirs(con, q, error):
    """What DuckDB answers. Once in many thousand questions DuckDB 2.0 refuses one with an error of its own, "Type INT128 with value 16823 can't be
    cast because the value is out of range for the destination type INT8", as it packs numbers tighter than they are. So it is asked again, then
    without that. Nothing if it stays with it."""
    for how in ("", "", "compressed_materialization,statistics_propagation"):
        con.execute(f"set disabled_optimizers='{how}'")
        try:
            return con.execute(q).fetchall()
        except error as e:
            print(f"     DuckDB refuses: {q}\n     {e}", flush=True)
        finally:
            con.execute("reset disabled_optimizers")
    return None


def work(plan):
    """How many rows came out of all joins."""
    rows = [int(n) for how, n in re.findall(r"(\w+_JOIN|CROSS_PRODUCT)  \((\d+) rows", plan)]
    return sum(rows)


def kinds(con, dir):
    """The same tables in files of several kinds: a name for each, what to say first, and what to call the program with."""
    yield "DuckDB", [], ["--open", f"{dir}/all.duckdb"]
    views = lambda sub: [f"create view {n} as select * from '{dir}/{sub}/{n}.parquet'" for n in NAMES]
    os.mkdir(f"{dir}/duck")
    for n in NAMES:
        con.execute(f"copy {n} to '{dir}/duck/{n}.parquet' (row_group_size 2048)")
    yield "Parquet", views("duck"), []
    try:
        import pyarrow.parquet as pq
    except ImportError:
        return
    # This one never says how many different values there are, and the other nothing at all.
    for name, sub, more in [("Parquet of Arrow", "arrow", {}), ("Parquet without statistics", "bare", {"write_statistics": False, "use_dictionary": False})]:
        os.mkdir(f"{dir}/{sub}")
        for n in NAMES:
            pq.write_table(pq.read_table(f"{dir}/duck/{n}.parquet"), f"{dir}/{sub}/{n}.parquet", **more)
        yield name, views(sub), []


def long(n):
    """A question over `n` tables, each of them held by the one before it."""
    tables = ", ".join(f"nation t{i}" for i in range(n))
    links = " and ".join(f"t{i}.n_nationkey = t{i + 1}.{'n_nationkey' if i % 9 else 'n_regionkey'}" for i in range(n - 1))
    return f"select count(*) n, sum(t0.n_nationkey) a, max(t{n - 1}.n_name) b from {tables} where {links} and t{n - 1}.n_nationkey < 9"


def main():
    bin, seconds = os.path.abspath(sys.argv[1]), float(sys.argv[2]) if len(sys.argv) > 2 else 20
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else random.randrange(1 << 30)
    try:
        import duckdb
    except ImportError:
        print("left out: joins over files, there is no DuckDB for Python to compare with")
        return 0
    bad = 0
    with tempfile.TemporaryDirectory() as dir:
        con = duckdb.connect(f"{dir}/all.duckdb")
        con.execute("set threads=2")
        for t in sqlspeed.make(0.01).strip().rstrip(";").split(";\n"):
            if not t.startswith("create table hits"):
                con.execute(t)
        con.execute("checkpoint")
        con.close()
        con = duckdb.connect(f"{dir}/all.duckdb", read_only=True)
        files = [(name, Ours(bin, ["set threads=2", "set memory_limit='1500MB'"] + begin, args)) for name, begin, args in kinds(con, dir)]
        want = {k: con.execute(q).fetchall() for k, q in sqlspeed.TPC.items()}
        for name, ours in files:
            wrong = [f"{k}: {why}" for (k, w), said in zip(want.items(), ours.ask(sqlspeed.TPC.values())) if (why := differ(said, w))]
            bad += len(wrong)
            print(f"FAIL {name}, the questions of TPC-H: " + "\n  ".join(wrong) if wrong else f"ok   {name}, the questions of TPC-H", flush=True)
        for name, ours in files:
            done = {k: work(said or "") for k, said in zip(MOST, ours.ask(["explain analyze " + sqlspeed.TPC[k] for k in MOST]))}
            over = [k for k, n in done.items() if not 0 < n <= MOST[k]]
            bad += len(over)
            print(f"{'FAIL' if over else 'ok  '} {name}, rows out of all joins: " + ", ".join(f"{k} {n} of {MOST[k]}" for k, n in done.items()), flush=True)
        texts = [long(n) for n in (10, 11, 40, 64, 65, 70, 130)]
        for name, ours in files:
            wrong = [f"{q}\n  {why}" for q, said in zip(texts, ours.ask(texts)) if (why := differ(said, con.execute(q).fetchall()))]
            bad += len(wrong)
            print(f"FAIL {name}, up to 130 tables: " + "\n  ".join(wrong) if wrong else f"ok   {name}, up to 130 tables", flush=True)
        r, end, n, before, large, refused = random.Random(seed), time.time() + seconds, 0, bad, 0, 0
        while time.time() < end and bad - before < 5:
            texts = [ask(r) for _ in range(40)]
            want = [theirs(con, q, duckdb.ConversionException) for q in texts]
            refused += want.count(None)
            # Millions of pairs tell no more than some, and take long.
            texts, want = zip(*((q, w) for q, w in zip(texts, want) if w is None or sum(row[" g, " in q] for row in w) < 500_000))
            alone = {}
            for name, ours in files:
                for q, w, said in zip(texts, want, ours.ask(texts)):
                    if "Out of Memory Error" in (said or ""):
                        # Some have millions of pairs on the way to a short answer, in any order. That is no wrong answer, as long as it is rare.
                        large += 1
                    elif w is None:
                        # Then all kinds of files have to say the same, at least.
                        if said is not None and alone.setdefault(q, said) != said:
                            bad += 1
                            print(f"FAIL {name}: {q}\n  {said[:300]}, but before {alone[q][:300]}", flush=True)
                    elif why := differ(said, w):
                        bad += 1
                        print(f"FAIL {name}: {q}\n  {why}", flush=True)
            n += len(texts)
        if large > 4 + n * len(files) // 100 or refused > 3:
            bad += 1
        print(f"{'ok  ' if bad == before else 'FAIL'} {n} random joins over {len(files)} kinds of files, seed {seed}" + (f", {large} took too much memory" if large else "") + (f", {refused} without an answer of DuckDB" if refused else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
