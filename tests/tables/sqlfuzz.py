"""Random questions over random small tables, compared with DuckDB: python3 sqlfuzz.py path/to/desk [seconds=30] [seed] [threads=2]

What differs is shown with the statements that lead to it. With the same seed the same questions come.
"""
import os
import random
import re
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sqlkit

NUMBERS, TEXTS, DATES, BOOLS = "n", "t", "d", "b"
NOTHING = {NUMBERS: "NULL::INTEGER", TEXTS: "NULL::VARCHAR", DATES: "NULL::DATE", BOOLS: "NULL::BOOLEAN"}
KINDS = {"INTEGER": NUMBERS, "BIGINT": NUMBERS, "SMALLINT": NUMBERS, "DECIMAL(9,2)": NUMBERS, "DOUBLE": NUMBERS, "VARCHAR": TEXTS, "DATE": DATES, "BOOLEAN": BOOLS}


class Maker:
    def __init__(self, r):
        self.r = r
        self.tables = {}        # name: [(column, kind)]
        self.names = 0

    def new(self, p="x"):
        self.names += 1
        return f"{p}{self.names}"

    def value(self, k, null=0.15):
        r = self.r
        if r.random() < null:
            return "NULL"
        if k == NUMBERS:
            return r.choice([str(r.randint(-3, 9)), str(r.randint(-3, 9)), str(r.randint(-100, 1000)), "0", "1"])
        if k == TEXTS:
            return "'" + r.choice(["", "a", "b", "ab", "abc", "B", "zz", "a longer text than twelve", "a longer text than others", "é", "10", "_%"]) + "'"
        if k == DATES:
            return f"DATE '20{r.randint(10, 24)}-{r.randint(1, 12):02}-{r.randint(1, 28):02}'"
        return r.choice(["true", "false"])

    def table(self):
        r, name = self.r, f"t{len(self.tables)}"
        cols = [(f"c{i}", r.choice(list(KINDS))) for i in range(r.randint(1, 5))]
        n = r.choice([0, 1, 3, 10, 30, 200])
        out = [f"create table {name}({', '.join(f'{c} {t}' for c, t in cols)})"]
        if n > 30 and r.random() < 0.5:
            pick = {NUMBERS: "(i * 7 + {}) % 23 - 3", TEXTS: "'v' || (i * 5 + {}) % 17", DATES: "DATE '2020-01-01' + ((i * 3 + {}) % 50)::INTEGER", BOOLS: "(i + {}) % 3 = 0"}
            parts = [f"case when (i + {r.randint(0, 9)}) % 11 = 0 then null else " + pick[KINDS[t]].format(r.randint(0, 9)) + " end" for _, t in cols]
            out.append(f"insert into {name} select {', '.join(parts)} from range({r.choice([200, 200, 2100, 5000])}) r(i)")
        elif n:
            rows = ", ".join("(" + ", ".join(self.value(KINDS[t]) for _, t in cols) + ")" for _ in range(n))
            out.append(f"insert into {name} values {rows}")
        self.tables[name] = [(c, KINDS[t]) for c, t in cols]
        return out

    # An expression of a kind over columns [(text, kind)].
    def expr(self, cols, k, deep=2):
        r = self.r
        own = [c for c, t in cols if t == k]
        if deep <= 0 or r.random() < 0.35:
            x = r.choice(own) if own and r.random() < 0.85 else self.value(k, 0.05)
            return NOTHING[k] if x == "NULL" else x
        e = lambda kind: self.expr(cols, kind, deep - 1)
        any_kind = r.choice([NUMBERS, TEXTS, DATES, BOOLS])
        shared = [lambda: f"coalesce({e(k)}, {e(k)})", lambda: f"case when {e(BOOLS)} then {e(k)} else {e(k)} end", lambda: f"nullif({e(k)}, {e(k)})"]
        if k == NUMBERS:
            own = [lambda: f"({e(k)} + {e(k)})", lambda: f"({e(k)} - {e(k)})", lambda: f"abs({e(k)})", lambda: f"length({e(TEXTS)})", lambda: f"({e(k)} % 5)", lambda: f"year({e(DATES)})", lambda: f"({r.choice(['1', '2', '-1'])} * {e(k)})"]
        elif k == TEXTS:
            own = [lambda: f"({e(k)} || {e(k)})", lambda: f"upper({e(k)})", lambda: f"substr({e(k)}, 2, 3)", lambda: f"replace({e(k)}, 'a', 'xy')"]
        elif k == DATES:
            own = [lambda: f"({e(k)} + {r.randint(0, 40)})", lambda: f"greatest({e(k)}, {e(k)})"]
        else:
            own = [
                lambda: f"({e(any_kind)} {r.choice(['=', '<>', '<', '<=', '>', '>='])} {e(any_kind)})",
                lambda: f"({e(any_kind)} {r.choice(['=', '<>', '<', '<=', '>', '>='])} {e(any_kind)})",
                lambda: f"({e(k)} {r.choice(['and', 'or'])} {e(k)})", lambda: f"(not {e(k)})",
                lambda: f"({e(any_kind)} is {r.choice(['', 'not '])}null)",
                lambda: f"({e(any_kind)} {r.choice(['', 'not '])}in ({', '.join(self.value(any_kind) for _ in range(r.randint(1, 4)))}))",
                lambda: f"({e(any_kind)} is {r.choice(['', 'not '])}distinct from {e(any_kind)} and true)",
                lambda: f"({e(any_kind)} between {self.value(any_kind)} and {self.value(any_kind)})",
                lambda: f"({e(TEXTS)} {r.choice(['like', 'not like', 'ilike'])} {r.choice(['%a%', 'a%', '%b', '_', 'a_%', '%'])!r})",
                lambda: self.asked(cols, any_kind),
            ]
        return r.choice(own + own + shared)()

    # A condition or a value that asks another query, perhaps with columns from here.
    def asked(self, cols, k):
        r = self.r
        text, mine = self.source()
        where = lambda: self.expr(mine + r.sample(cols, min(len(cols), r.randint(0, 2))), BOOLS, 1)
        way = r.randint(0, 5)
        if way == 0:
            return f"({r.choice(['', 'not '])}exists (select 1 from {text} where {where()}))"
        if way in (1, 2):
            return f"({self.expr(cols, k, 1)} {r.choice(['in', 'not in'])} (select {self.expr(mine, k, 1)} from {text} where {where()}))"
        if way == 3:
            return f"({self.expr(cols, k, 1)} {r.choice(['=', '<', '>', '<>'])} (select {r.choice(['min', 'max'])}({self.expr(mine, k, 1)}) from {text} where {where()}))"
        if way == 4:
            return f"((select count(*) from {text} where {where()}) {r.choice(['=', '<', '>'])} {r.randint(0, 5)})"
        return f"({self.expr(cols, k, 1)} {r.choice(['=', '<', '>', '<>'])} {r.choice(['any', 'all'])} (select {self.expr(mine, k, 1)} from {text} where {where()}))"

    def source(self, deep=0):
        r = self.r
        a = self.new("a")
        if deep and r.random() < 0.3:
            q, cols = self.query(deep - 1)
            return f"({q}) {a}({', '.join(c for c, _ in cols)})", [(f"{a}.{c}", k) for c, k in cols]
        t = r.choice(list(self.tables))
        return f"{t} {a}", [(f"{a}.{c}", k) for c, k in self.tables[t]]

    def joined(self, deep):
        r = self.r
        text, cols = self.source(deep)
        for _ in range(r.choice([0, 0, 1, 1, 2, 3])):
            t, more = self.source(deep)
            how = r.choice(["join", "join", "left join", "left join", "right join", "full join", "cross join", "semi join", "anti join"])
            if how == "cross join":
                text, cols = f"{text} {how} {t}", cols + more
                continue
            pairs = [(x, y) for x, k in cols for y, q in more if k == q]
            on = [f"{x} = {y}" for x, y in r.sample(pairs, min(len(pairs), r.randint(0, 2)))]
            if not on or r.random() < 0.25:
                on.append(self.expr(cols + more, BOOLS, 1))
            if "(select" in " ".join(on):
                on = ["true"]
            text = f"{text} {how} {t} on {' and '.join(on)}"
            if how not in ("semi join", "anti join"):
                cols = cols + more
        return text, cols

    def total(self, cols):
        r = self.r
        k = r.choice([NUMBERS, TEXTS, DATES, BOOLS])
        f = r.choice([("count(*)", NUMBERS), (f"count({self.expr(cols, k, 1)})", NUMBERS), (f"min({self.expr(cols, k, 1)})", k), (f"max({self.expr(cols, k, 1)})", k),
                      (f"sum({self.expr(cols, NUMBERS, 1)})", NUMBERS), (f"avg({self.expr(cols, NUMBERS, 1)})", NUMBERS), (f"count(distinct {self.expr(cols, k, 1)})", NUMBERS),
                      (f"sum(distinct {self.expr(cols, NUMBERS, 1)})", NUMBERS), (f"bool_or({self.expr(cols, BOOLS, 1)})", BOOLS)])
        return (f"{f[0]} filter ({self.expr(cols, BOOLS, 1)})" if False else f"{f[0]} filter (where {self.expr(cols, BOOLS, 1)})", f[1]) if r.random() < 0.2 else f

    def window(self, cols):
        r = self.r
        part = f"partition by {self.expr(cols, r.choice([NUMBERS, TEXTS, BOOLS]), 1)} " if r.random() < 0.6 else ""
        # All columns decide the order, so that there is only one.
        order = "order by " + ", ".join([self.order(c) for c, _ in r.sample(cols, len(cols))])
        frame = r.choice(["", "", "rows between 2 preceding and current row", "rows between unbounded preceding and 1 following", "rows between 1 following and 3 following", "range between unbounded preceding and current row", "groups between 1 preceding and 1 following"])
        k = r.choice([NUMBERS, TEXTS, DATES])
        x = self.expr(cols, k, 1)
        return r.choice([(f"rank() over ({part}{order})", NUMBERS), (f"dense_rank() over ({part}{order})", NUMBERS), (f"lag({x}) over ({part}{order})", k), (f"lead({x}, 2) over ({part}{order})", k),
                         (f"sum({self.expr(cols, NUMBERS, 0)}) over ({part}{order} {frame})", NUMBERS), (f"count({x}) over ({part}{order} {frame})", NUMBERS), (f"min({x}) over ({part}{order} {frame})", k),
                         (f"first_value({x}) over ({part}{order} {frame})", k), (f"max({x}) over ({part.strip()})", k)])

    def order(self, x):
        return x + self.r.choice(["", "", " desc", " asc nulls first", " desc nulls last"])

    def query(self, deep=1):
        r = self.r
        if deep and r.random() < 0.12:
            a, x = self.query(deep - 1)
            b, y = self.query(deep - 1)
            if [k for _, k in x] == [k for _, k in y]:
                return f"({a}) {r.choice(['union', 'union all', 'except', 'intersect', 'except all', 'intersect all'])} ({b})", x
        text, cols = self.joined(deep)
        where = f" where {self.expr(cols, BOOLS, 2)}" if r.random() < 0.6 else ""
        n = r.randint(1, 4)
        if r.random() < 0.4:
            keys = [(self.expr(cols, k, 1), k) for k in [r.choice([NUMBERS, TEXTS, DATES, BOOLS]) for _ in range(r.randint(0, 2))]]
            keys = [k for k in keys if any(c in k[0] for c, _ in cols) and "(select" not in k[0]]
            items = keys + [self.total(cols) for _ in range(n)]
            group = ""
            if keys:
                group = " group by " + r.choice([", ".join(str(i + 1) for i in range(len(keys))), f"rollup ({', '.join(k for k, _ in keys)})"] if r.random() < 0.3 else ["all"])
            having = f" having {self.total(cols)[0]} is not null" if r.random() < 0.2 and keys else ""
            named = [(self.new("k"), k) for _, k in items]
            return f"select {', '.join(f'{x} as {c}' for (x, _), (c, _) in zip(items, named))} from {text}{where}{group}{having}", named
        kinds = [r.choice([NUMBERS, TEXTS, DATES, BOOLS]) for _ in range(n)]
        items = [(self.window(cols) if r.random() < 0.15 else (self.expr(cols, k, 2), k)) for k in kinds]
        named = [(self.new("k"), k) for _, k in items]
        return f"select {'distinct ' if r.random() < 0.15 else ''}{', '.join(f'{x} as {c}' for (x, _), (c, _) in zip(items, named))} from {text}{where}", named

    def ask(self):
        r = self.r
        q, cols = self.query()
        if r.random() < 0.15:
            c = self.new("w")
            q = f"with {c} as {r.choice(['', 'materialized '])}({q}) select * from {c} union all select * from {c}"
        if r.random() < 0.5:
            q += f" order by {', '.join(self.order(str(i + 1)) for i in range(len(cols)))}"
            return q + (f" limit {r.randint(0, 20)}" + (f" offset {r.randint(0, 5)}" if r.random() < 0.3 else "") if r.random() < 0.5 else ""), True
        return q, False


def main():
    desk = sys.argv[1]
    limit = float(sys.argv[2]) if len(sys.argv) > 2 else 30
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else random.randrange(1 << 30)
    threads = int(sys.argv[4]) if len(sys.argv) > 4 else 2
    try:
        import duckdb
    except ImportError:
        print("skipped: there is no DuckDB here to compare with")
        return 0
    until, asked, bad, turn, failed = time.time() + limit, 0, 0, 0, 0
    while time.time() < until and bad < 10:
        r = random.Random(f"{seed} {turn}")
        m = Maker(r)
        make = [s for _ in range(r.randint(1, 3)) for s in m.table()]
        asks = [m.ask() for _ in range(40)]
        con = duckdb.connect()
        con.execute("set threads=1")
        for s in make:
            con.execute(s)
        kept, theirs = [], []
        for q in asks:      # what takes DuckDB long as well (three large tables without a condition) is left out
            t = threading.Timer(1, con.interrupt)
            t.start()
            a = sqlkit.real(con, q[0])
            t.cancel()
            if not (a.bad and "INTERRUPT" in a.bad):
                kept.append(q)
                theirs.append(a)
        asks = kept
        answers, how = sqlkit.ours(desk, make + [q for q, _ in asks], 60, threads)
        answers = answers[len(make):]
        for (q, ordered), a, b in zip(asks, answers, theirs):
            asked += 1
            failed += b.bad is not None
            d = sqlkit.same(a, b, ordered=ordered, names=True)
            if d and a is not None and re.search("Out of Range|Conversion Error", str(b.bad) + str(a.bad)):
                d = None        # which part is worked out first, and so fails first, is up to each
            if d:
                bad += 1
                print(f"FAIL seed {seed} turn {turn}\n{';'.join(make)[:1500]};\n{q};\n    {d[:600]}")
                if os.environ.get("SQLFUZZ_OUT"):
                    with open(f"{os.environ['SQLFUZZ_OUT']}/{seed}.{turn}.{bad}.sql", "w") as f:
                        f.write(";\n".join(make + [q]))
                if a is None:
                    break
        turn += 1
    print(f"{'FAIL' if bad else 'ok'} {asked - bad} of {asked} random questions as DuckDB answers them ({failed} errors in both), seed {seed}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
