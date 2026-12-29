"""Asks the functions of SQL (`desk call`) and DuckDB the same things and compares the answers.

    python3 tests/tables/calls.py path/to/desk [words ...]      only groups whose name has one of the words; -v shows every difference, -m also those in the words of errors
"""
import itertools, json, math, os, random, re, subprocess, sys

try:
    import duckdb
except ImportError:
    print("skipped: python has no duckdb"); sys.exit(0)

HERE = os.path.dirname(os.path.abspath(__file__))
DESK = sys.argv[1]
LOUD = "-v" in sys.argv
WORDS = [w for w in sys.argv[2:] if not w.startswith("-")]
def fresh():
    global db
    db = duckdb.connect()
    db.execute("set threads=1"); db.execute("set timezone='UTC'")
fresh()

# Interesting values of every type, as text.
WHOLE = {"TINYINT": 8, "SMALLINT": 16, "INTEGER": 32, "BIGINT": 64, "HUGEINT": 128}
V = {t: ["0", "1", "-1", "7", "-13", "100", str(2 ** (b - 1) - 1), str(-2 ** (b - 1))] for t, b in WHOLE.items()}
V |= {"U" + t: ["0", "1", "7", "200", str(2 ** b - 1)] for t, b in WHOLE.items()}
V |= {
    "BOOLEAN": ["true", "false"],
    "DOUBLE": ["0", "-0.0", "1.5", "-2.5", "1e300", "0.1", "nan", "inf", "-inf", "123456.789", "3", "2.5", "-1e-5"],
    "FLOAT": ["0", "1.5", "-2.5", "3e38", "0.1", "nan", "-inf", "12345.678", "3"],
    "DECIMAL(4,2)": ["0", "1.50", "-2.55", "99.99", "-99.99", "0.05"],
    "DECIMAL(18,3)": ["0", "1.500", "-2.555", "999999999999999.999", "123456.789"],
    "DECIMAL(38,10)": ["0", "1.5", "-2.555", "9999999999999999999999999999.9999999999", "123456.789"],
    "DECIMAL(9,0)": ["0", "15", "-25", "999999999"],
    "VARCHAR": ["", "a", "Hello World", "äöü ß", "🦆🦆 duck", "  x  ", "ABC abc", "a,b,c", "e\u0301te\u0301", "%_\\"],
    "BLOB": ["", "a", "\\x00\\xFF", "hello"],
    "BIT": ["0", "1", "0101", "1111111100000000", "10101010101010101"],
    "UUID": ["00000000-0000-0000-0000-000000000000", "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11", "ffffffff-ffff-ffff-ffff-ffffffffffff"],
    "DATE": ["1970-01-01", "2020-02-29", "2024-12-31", "1969-07-20", "0001-01-01", "infinity", "-infinity", "9999-12-31", "0044-03-15 (BC)", "2021-01-03"],
    "TIME": ["00:00:00", "12:34:56.789012", "23:59:59.999999", "01:02:03"],
    "TIME_NS": ["00:00:00", "12:34:56.789012345", "23:59:59.999999999"],
    "TIMETZ": ["00:00:00+00", "12:34:56.789012+02", "23:59:59-15:59", "01:02:03+05:30"],
    "TIMESTAMP": ["1970-01-01 00:00:00", "2020-02-29 12:34:56.789012", "1969-12-31 23:59:59.999999", "2024-12-31 23:59:59.5", "infinity", "-infinity", "0001-01-01 00:00:00", "2021-01-03 10:00:00"],
    "TIMESTAMP_S": ["1970-01-01 00:00:00", "2020-02-29 12:34:56", "1969-12-31 23:59:59", "infinity"],
    "TIMESTAMP_MS": ["1970-01-01 00:00:00", "2020-02-29 12:34:56.789", "1969-12-31 23:59:59.999", "-infinity"],
    "TIMESTAMP_NS": ["1970-01-01 00:00:00", "2020-02-29 12:34:56.789012345", "1969-12-31 23:59:59.999999999", "infinity"],
    "TIMESTAMPTZ": ["1970-01-01 00:00:00+00", "2020-02-29 12:34:56.789012+02", "infinity", "2024-06-30 23:30:00-05"],
    "INTERVAL": ["00:00:00", "1 year 2 months 3 days 04:05:06.789", "-1 months", "30 days", "-25:00:00", "1 day", "00:00:00.000001"],
    "INTEGER[]": ["[]", "[1, 2, 3]", "[NULL]", "[3, 1, NULL, 2]", "[-1]"],
    "VARCHAR[]": ["[]", "[a, b]", "[NULL, '']", "['x y', 'it''s', \"q\"]"],
    "DOUBLE[]": ["[]", "[1.5, 2.5]", "[NULL, nan]", "[0.1]"],
    "INTEGER[][]": ["[]", "[[1], [2, 3]]", "[[], NULL]"],
    "INTEGER[3]": ["[1, 2, 3]", "[NULL, 0, -5]"],
    "DOUBLE[3]": ["[1, 2, 3]", "[0.5, 0, -5]"],
    "STRUCT(a INTEGER, b VARCHAR)": ["{'a': 1, 'b': x}", "{'a': NULL, 'b': ''}", "{'a': -5, 'b': 'y z'}"],
    "MAP(VARCHAR, INTEGER)": ["{}", "{a=1}", "{b=2, a=NULL, 'c d'=3}"],
    "MAP(INTEGER, VARCHAR)": ["{}", "{1=a}", "{2=b, 1=NULL}"],
    "ENUM('a', 'B', 'x y')": ["a", "B", "x y"],
    "JSON": ["null", "1", "\"a\"", "{\"a\":1,\"b\":[1,2,{\"c\":null}]}", "[1,2,3]", "1.5", "true", "[]", "{}"],
}
NUMBERS = [t for t in V if t in WHOLE or t[1:] in WHOLE or t in ("DOUBLE", "FLOAT") or t.startswith("DEC")]
STAMPS = ["TIMESTAMP", "TIMESTAMP_S", "TIMESTAMP_MS", "TIMESTAMP_NS", "TIMESTAMPTZ"]

def q(s): return "NULL" if s is None else "'" + s.replace("'", "''") + "'"

OPS = {"+", "-", "*", "/", "//", "%", "**", "^", "&", "|", "<<", ">>", "||", "=", "<>", "<", "<=", ">", ">=", "->", "->>", "@>", "<@", "&&", "^@", "~~", "!~~", "~~*", "!~~*", "~~~", "~", "!~", "**", "is distinct from", "is not distinct from", "<=>", "<->"}

def sql_of(f, xs):
    if f in OPS and len(xs) == 2: return f"({xs[0]} {f} {xs[1]})"
    if f in ("-", "+", "~", "@") and len(xs) == 1: return f"({f} {xs[0]})"
    if f == "common": return f"CASE WHEN rowid IS NULL THEN {xs[0]} ELSE {xs[1]} END"
    return f"{f}({', '.join(xs)})" if re.fullmatch(r"\w+", f) else f'"{f}"({", ".join(xs)})'

class Case:
    """A function, its types, and rows of texts. A type that begins with `=` is a constant as it stands in SQL."""
    def __init__(s, group, f, types, rows, to=None, expr=None):
        s.names = [t.split(" := ")[0] + " := " if " := " in t else "" for t in types]
        types = [t.split(" := ")[-1] for t in types]
        s.group, s.f, s.types, s.rows, s.to = group, f, types, rows, to
        xs = [n + (t[1:] if t.startswith("=") else f"c{i}") for i, (t, n) in enumerate(zip(types, s.names))]
        s.expr = expr or (f"{f.upper()}({xs[0]} AS {to})" if to else sql_of(f, xs))
    def name(s): return f"{s.f}({', '.join(n + t for n, t in zip(s.names, s.types))})" + (f" -> {s.to}" if s.to else "")
    def ask_duck(s, rows, soft=False): return ask_all([s], rows, soft)[0]
    def for_desk(s, rows):
        args = []
        for i, t in enumerate(s.types):
            if t.startswith("="):
                x = t[1:]
                if x.startswith("'"): args.append({"t": "VARCHAR", "v": [x[1:-1].replace("''", "'")], "lit": True})
                elif x.upper() == "NULL": args.append({"t": '"NULL"', "v": [None], "lit": True})
                elif re.fullmatch(r"-?\d+", x): args.append({"t": "INTEGER" if abs(int(x)) < 2 ** 31 else "BIGINT", "v": [x], "lit": True})
                elif re.fullmatch(r"-?\d+\.\d+", x): a, b = x.lstrip("-").split("."); args.append({"t": f"DECIMAL({max(len(a.lstrip('0')) + len(b), 1)},{len(b)})", "v": [x], "lit": True})
                elif x.startswith("INTERVAL "): args.append({"t": "INTERVAL", "v": [x[10:-1]], "lit": False})
                elif x.startswith("['"): args.append({"t": "VARCHAR[]", "v": [x], "lit": False})
                else: m = re.fullmatch(r"'?(.*?)'?::(.*)", x) or re.fullmatch(r"()(true|false)", x); args.append({"t": m[2] if m[1] or "::" in x else "BOOLEAN", "v": [m[1] or m[2]], "lit": False})
            else: args.append({"t": t, "v": [r[i] for r in rows], "lit": False})
            args[-1]["t"] = s.names[i] + args[-1]["t"]
        return json.dumps({"f": s.f, "to": s.to or "", "args": args, "n": len(rows), "groups": [], "all": 0})

def ask_all(cases, rows, soft=False):
    """What the reference says to calls with the same arguments: in one query, or in smaller ones if that is an error."""
    s = cases[0]
    cols = [f"CAST(v{i} AS {t}) AS c{i}" for i, t in enumerate(s.types) if not t.startswith("=")]
    body = ", ".join("(" + ", ".join([str(k)] + [q(x) for x in r]) + ")" for k, r in enumerate(rows))
    names = ", ".join(["k"] + [f"v{i}" for i in range(len(s.types))])
    calls = ", ".join(f"TRY({c.expr}) AS x{i}" if soft else f"{c.expr} AS x{i}" for i, c in enumerate(cases))
    shown = ", ".join(f"typeof(x{i}), x{i}::VARCHAR" for i in range(len(cases)))
    try: got = db.execute(f"SELECT {shown} FROM (SELECT k, {calls} FROM (SELECT k{''.join(', ' + c for c in cols)} FROM (VALUES {body}) t({names}))) ORDER BY k").fetchall()
    except Exception as e:
        if "FATAL" in str(e): fresh()
        half = len(cases) // 2
        if half: return ask_all(cases[:half], rows, soft) + ask_all(cases[half:], rows, soft)
        return [(None, "FATAL" if "FATAL" in str(e) else [] if soft else str(e).split("\n")[0])]
    for i, c in enumerate(cases): c.duck_type = got[0][2 * i] if got else ""
    return [(c.duck_type, [r[2 * i + 1] for r in got]) for i, c in enumerate(cases)]

def desk(lines):
    out = subprocess.run([DESK, "call"], input="\n".join(lines).encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode().splitlines()
    if len(out) != len(lines):
        if len(lines) == 1: return [{"t": "", "v": [], "bad": "the program stopped"}]
        half = len(lines) // 2
        return desk(lines[:half]) + desk(lines[half:])
    return [json.loads(x) for x in out]

def same(t, a, b, near=1e-13):
    if a == b: return True
    if a is None or b is None: return False
    if len(a) > 100 and len(a) == len(b) and a[:18] == b[:18]: return True      # digits of 1e300 that are not in the number
    if "DOUBLE" in t or "FLOAT" in t or near > 1e-12 and "DECIMAL(38" in t:
        x, y = re.split(r"([-\w.+]+)", a), re.split(r"([-\w.+]+)", b)
        if len(x) != len(y): return False
        for u, v in zip(x, y):
            if u == v: continue
            try: u, v = float(u), float(v)
            except ValueError: return False
            if math.isnan(u) and math.isnan(v): continue
            if not math.isclose(u, v, rel_tol=1e-6 if "FLOAT" in t else near, abs_tol=1e-300): return False
        return True
    return False

def rows_of(types, most, extra=()):
    lists = [[None] if t.startswith("=") else [None] + V.get(t.split(" := ")[-1], []) for t in types]
    full = math.prod(len(l) for l in lists)
    if not most: rows = []
    elif full <= most: rows = [list(r) for r in itertools.product(*lists)]
    else:
        rnd = random.Random(full)
        rows = [[rnd.choice(l) for l in lists] for _ in range(most)]
    return rows + [list(r) + [None] * (len(types) - len(r)) for r in extra]

def bare(t): return re.sub(r'"(\w+)"', r'\1', t)  # the reference puts quotes around its many keywords

def run(cases):
    """All rows of a case at once; and, when that is an error, each row for itself."""
    lines, where = [], []
    alike = {}
    for c in cases:
        if isinstance(c, Total): c.duck = c.ask_duck(c.rows)
        else: alike.setdefault(str((c.types, c.rows)), []).append(c)
    for l in alike.values():
        for i in range(0, len(l), 16):
            for c, x in zip(l[i:i + 16], ask_all(l[i:i + 16], l[0].rows)): c.duck = x
    for c in cases:
        lines.append(c.for_desk(c.rows))
    ours = desk(lines)
    again, lines = [], []
    for c, o in zip(cases, ours):
        c.bad = []
        if c.duck[1] == "FATAL": print(f"    {c.name()}: the reference has stopped"); continue
        if isinstance(c, Total):
            if (c.duck[0] is None) != bool(o["bad"]): c.bad.append(f"{o['bad'] or o['v']} instead of {c.duck[1]}")
            elif c.duck[0] is not None:
                if c.duck[0] != o["t"]: c.bad.append(f"type {o['t']} instead of {c.duck[0]}")
                elif len(c.duck[1]) != len(o["v"]): c.bad.append(f"{len(o['v'])} groups")
                c.bad += [f"{a!r} instead of {b!r}" for a, b in zip(o["v"], c.duck[1]) if not same(c.duck[0], a, b, 1e-9)]
            continue
        if c.f == "common":
            if (c.duck[0] or "") != o["t"]: c.bad.append(f"{o['t'] or 'nothing'} instead of {c.duck[0] or 'nothing'}")
            continue
        if c.duck[0] is not None and not o["bad"]:
            if bare(c.duck[0]) != bare(o["t"]): c.bad.append(f"type {o['t']} instead of {c.duck[0]}")
            for r, a, b in zip(c.rows, o["v"] if len(o["v"]) == len(c.rows) else o["v"] * len(c.rows), c.duck[1]):
                if not same(c.duck[0], a, b) and not (c.f in ('list_distinct', 'map_from_entries') and a and b and sorted(a) == sorted(b)): c.bad.append(f"{r}: {a!r} instead of {b!r}")
        elif c.duck[0] is None and o["bad"] and message(c.duck[1]) == message(o["bad"]) and ("Binder" in o["bad"] or "Unimplemented" in o["bad"] and "Unimplemented" in c.duck[1]): pass
        else:
            for r in c.rows: again.append((c, r)); lines.append(c.for_desk([r]))
    if lines:
        last, all_ours = None, {}
        for (c, r), o in zip(again, ours := desk(lines)): all_ours.setdefault(id(c), []).append((r, bool(o["bad"])))
        for (c, r), o in zip(again, ours):
            # The rows without an error here must have none there: one question for all of them. The others must have one, which
            # TRY cannot tell from NULL; the first of them is asked for alone, and all rows with -a.
            if c is not last:
                last, left, known = c, 1, {}
                good, bad = [[x for x, b in all_ours[id(c)] if b == w] for w in (False, True)]
                if "-a" not in sys.argv:
                    t, v = c.ask_duck(good) if good else ("", [])
                    known = {tuple(x): y for x, y in zip(good, v)} if t is not None else {}
                    if t is None: left = len(c.rows)
                    if bad: known.update((tuple(x), y) for x, y in zip(bad, c.ask_duck(bad, True)[1]) if y is not None)
                else: left = len(c.rows)
            if tuple(r) in known: t, v = c.duck_type, [known[tuple(r)]]
            elif not left: continue
            else: left -= 1; t, v = c.ask_duck([r])
            if t is None:
                if not o["bad"]: c.bad.append(f"{r}: {o['v']} instead of error {v}")
                elif message(v) and message(v) != message(o["bad"]): c.bad.append(f"{r}: message {o['bad'][:150]!r} instead of {v[:150]!r}")
            elif o["bad"] and v[0] is None and None in [x for x, y in zip(r, c.types) if not y.startswith("=")] and "Conversion" in o["bad"]: pass  # it did not look at the other argument
            elif o["bad"]: c.bad.append(f"{r}: error {o['bad'][:150]!r} instead of {v[0]!r} {t}")
            elif bare(t) != bare(o["t"]): c.bad.append(f"type {o['t']} instead of {t}")
            elif not same(t, o["v"][0], v[0]): c.bad.append(f"{r}: {o['v'][0]!r} instead of {v[0]!r}")

def message(m):
    if "codec can't decode" in m: return ""
    if "-m" not in sys.argv: return m.split(":")[0]
    return re.sub(r"\s+", " ", m.split("\n")[0].split("when casting from source column")[0]).strip()

class Total(Case):
    """A function over many rows: once over all of them and once in groups."""
    def __init__(s, group, f, types, rows, groups=0, inner=None):
        super().__init__(group, f, types, rows)
        s.groups = groups
        rnd = random.Random(len(rows) + groups)
        s.of = [rnd.randrange(groups) if groups else 0 for _ in rows]
        if inner: s.expr = inner
    def name(s): return ("grouped " if s.groups else "") + super().name()
    def ask_duck(s, rows):
        if len(rows) != len(s.rows): return None, "nothing to say about one row"
        cols = [f"CAST(v{i} AS {t}) AS c{i}" for i, t in enumerate(s.types) if not t.startswith("=")]
        body = ", ".join("(" + ", ".join([str(k), str(s.of[k])] + [q(x) for x in r]) + ")" for k, r in enumerate(rows))
        names = ", ".join(["k", "g"] + [f"v{i}" for i in range(len(s.types))])
        text = f"SELECT typeof(x), x::VARCHAR FROM (SELECT g, {s.expr} AS x FROM (SELECT k, g{''.join(', ' + c for c in cols)} FROM (VALUES {body}) t({names})) GROUP BY g) ORDER BY g"
        try: got = db.execute(text).fetchall()
        except Exception as e:
            if "FATAL" in str(e): fresh(); return None, "FATAL"
            return None, str(e).split("\n")[0]
        return got[0][0] if got else "", [r[1] for r in got]
    def for_desk(s, rows):
        x = json.loads(super().for_desk(rows))
        there = sorted(set(s.of))
        x["groups"] = [there.index(g) for g in s.of]
        x["all"] = len(there)
        return json.dumps(x)

CASES = []
def total(spec, group="total"):
    names, takes = spec.split(": ", 1)
    for f in names.split():
        for w in takes.split(" | "):
            types = [t.strip() for t in re.split(r",\s*(?![^()]*\))(?![^\[\]]*\])(?=(?:[^']*'[^']*')*[^']*$)", w)] if w.strip() else []
            for ts in itertools.product(*[list(V) if t == "ANY" else NUMBERS if t == "NUM" else STAMPS if t == "STAMP" else list(V) if t == "ANY" else [t] for t in types]):
                rnd = random.Random(7)
                rows = [[None if t.startswith("=") else rnd.choice([None] + V[t]) for t in ts] for _ in range(30)]
                for g in (0, 6): CASES.append(Total(group, f, list(ts), rows, g))

def add(group, spec, most=60, rows=()):
    """`name name: TYPE, TYPE | TYPE` for a few functions with the same arguments. NUM and STAMP stand for all types of that kind."""
    names, takes = spec.split(": ", 1) if ": " in spec else (spec.rstrip(":"), "")
    for f in names.split():
        for w in takes.split(" | "):
            types = [t.strip() for t in re.split(r",\s*(?![^()]*\))(?![^\[\]]*\])(?=(?:[^']*'[^']*')*[^']*$)", w)] if w.strip() else []
            for ts in itertools.product(*[list(V) if t == "ANY" else NUMBERS if t == "NUM" else STAMPS if t == "STAMP" else [t] for t in types]):
                CASES.append(Case(group, f, list(ts), rows_of(ts, most, rows)))

# Casts: from every type to every other.
FROM_TEXT = {
    "BOOLEAN": ["true", "T", "yes", "no", "0", "1", "on", " true", "", "FALSE", "2"],
    "INTEGER": ["12", " 12 ", "1e3", "1e-1", "2.5", "-1.5", "0x1F", "0b101", "1_000", "1_", "abc", "", "2147483648", "+5", ".5", "5.", "-", "1e", "--1", "1 2", "9" * 60, "1e400"],
    "UTINYINT": ["-0", "255", "255.4", "255.5", "256", "-1"], "BIGINT": ["9223372036854775807", "9223372036854775808", "-9223372036854775808", "1e18", "1e19"],
    "HUGEINT": ["170141183460469231731687303715884105727", "170141183460469231731687303715884105728", "1e38", "-5.5"], "UHUGEINT": ["340282366920938463463374607431768211455", "-1"],
    "DOUBLE": ["1.5", "1e400", "-1e400", "nan", "-NaN", "inf", "Infinity", "-inf", "1_000.5", "0x10", "", " 3 ", ".5", "5.", "1e-400", "e5"], "FLOAT": ["0.1", "1e39", "16777217"],
    "DECIMAL(4,2)": ["1.005", "1.015", "99.994", "99.995", "1e1", "1e2", "-0.005", "abc", "", " 1.5 ", "1_0.5"], "DECIMAL(38,10)": ["1.00000000005", "1e27", "1e28", "-3"],
    "DATE": ["2020-01-01", "2020-1-1", "2020/01/02", "2020-02-30", "20200101", " 2020-01-01 ", "2020-01-01x", "2020-01-01 10:00:00", "epoch", "today", "-0044-03-15", "44-03-15 (BC)", "", "infinity", "99999-01-01", "5877642-06-25"],
    "TIME": ["10:00", "10", "10:00:00.1234567", "24:00:00", "23:60:00", "1:2:3", "", "2020-01-01 10:00:00", "10:00:00+02"], "TIMETZ": ["10:00", "10:00:00+02", "10:00:00-05:30", "10:00+24", "10:00Z"],
    "TIMESTAMP": ["2020-01-01", "2020-01-01 10:00", "2020-01-01T10:00:00Z", "2020-01-01 10:00:00.1234567", "2020-01-01 10:00:00+02", "2020-01-01 25:00:00", "2020-01-01 10:00:00 UTC", "", "x", "294247-01-10 04:00:54.775806", "294248-01-10", "2020-01-01 24:00:00", "epoch"],
    "TIMESTAMPTZ": ["2020-01-01 10:00:00+02", "2020-01-01 10:00:00-05:30", "2020-01-01", "2020-01-01 10:00:00 UTC", "2020-01-01 10:00:00Z"],
    "TIMESTAMP_S": ["2020-01-01 10:00:00.9"], "TIMESTAMP_MS": ["2020-01-01 10:00:00.0009"], "TIMESTAMP_NS": ["2020-01-01 10:00:00.123456789", "1500-01-01", "2262-04-11 23:47:16.854775806"],
    "INTERVAL": ["1 year", "1.5 months", "1.5 weeks", "1 day ago", "-1 day", "5", "10:00", "1 y 2 mons 3 d 4 h 5 m 6 s", "1 dayx", "P1Y", "1.0000005 seconds", "", "1 quarter 2 decades", "3 us", "@ 1 day", "99999999999 days", "1 day -02:30"],
    "BLOB": ["abc", "\\x41", "\\x4", "ä", "\\"], "BIT": ["101", "", "12", "0"], "UUID": ["a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11", "A0EEBC999C0B4EF8BB6D6BB9BD380A11", "{a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11}", "a0ee", ""],
    "INTEGER[]": ["[1,2]", "[ 1 , null ]", "[]", "[ ]", "1,2", "[1,", "[a]", "[1,2,]", "[[1]]", "", "[1.5]"], "VARCHAR[]": ["[a, 'b c', \"d\"]", "[a,,b]", "[ a b ]", "['a\\'b']", "[NULL, null, 'NULL']", "[{a:1}, [x]]", "[(]"], "INTEGER[2]": ["[1,2]", "[1]", "[1,2,3]"],
    "INTEGER[][]": ["[[1,2],[],NULL]", "[1]"], "STRUCT(a INTEGER, b VARCHAR)": ["{a: 1, b: x}", "{'b': y, \"a\": 2}", "{a: 1}", "{c: 1}", "{a: 1, a: 2}", "(1, x)", "{}", "()", "{a: x}", "", "{A: 1}"],
    "MAP(VARCHAR, INTEGER)": ["{a=1, b=2}", "{a=1,a=2}", "{a:1}", "{'x y'=NULL}", "{}", "{NULL=1}", "{a=x}"], "ENUM('a', 'B', 'x y')": ["a", "b", "x y", ""], "JSON": ["{\"a\": 1}", "{a:1}", "", " [1, 2 ] ", "nul", "1 2", "\"\\u00e4\""],
}
for t in V:
    if t in FROM_TEXT:
        for how in ("cast", "try_cast"): CASES.append(Case("cast text", how, ["VARCHAR"], [[x] for x in FROM_TEXT[t]] + [[x] for x in V[t][:3]], to=t))
    for to in V:
        CASES.append(Case("cast types", "cast", [t], [[x] for x in [None] + V[t]], to=to))
        CASES.append(Case("cast try", "try_cast", [t], [[x] for x in [None] + V[t]], to=to))
        CASES.append(Case("common", "common", [t, to], [[None, None]], expr=f"CASE WHEN k IS NULL THEN c1 ELSE c0 END"))

# Numbers.
INTS = " | ".join(f"{t}, {t}" for t in list(WHOLE) + ["U" + t for t in WHOLE])
DECS = "DECIMAL(4,2), DECIMAL(4,2) | DECIMAL(4,2), DECIMAL(18,3) | DECIMAL(9,0), DECIMAL(4,2) | DECIMAL(18,3), DECIMAL(18,3) | DECIMAL(38,10), DECIMAL(4,2)"
add("math signs", f"+ - * // %: {INTS} | {DECS} | DOUBLE, DOUBLE | FLOAT, FLOAT", 81)
add("math signs", "+ - * / //: NUM, NUM", 20)
add("math signs", "+ - * %: NUM, =2 | NUM, =1.5 | =3, NUM | =200, NUM")
add("math bits", f"& | xor << >>: {INTS}", 81)
add("math bits", "& | xor: BIT, BIT"); add("math bits", "<< >>: BIT, =2 | BIT, =0"); add("math bits", "~: BIT | " + " | ".join(t for t in NUMBERS if t[-3:] == "INT" or t[-7:] == "INTEGER"))
add("math bits", "bit_count: TINYINT | SMALLINT | INTEGER | BIGINT | HUGEINT | BIT")
add("math", "- + abs sign trunc round: NUM"); add("math", "ceil floor: DOUBLE | FLOAT | DECIMAL(4,2) | DECIMAL(18,3) | DECIMAL(38,10) | INTEGER")
add("math", "round trunc round_even: " + " | ".join(f"NUM, ={n}" for n in (0, 1, 2, -1, -2, 5)))
add("math", "sqrt cbrt exp ln log log10 log2 gamma lgamma even degrees radians sin cos tan cot asin acos atan sinh cosh tanh asinh acosh atanh: DOUBLE")
add("math", "pow atan2 log fdiv fmod nextafter /: DOUBLE, DOUBLE", 200); add("math", "nextafter fmod: FLOAT, FLOAT")
add("math", "factorial: INTEGER", rows=[["33"], ["34"], ["10"]]); add("math", "gcd lcm: BIGINT, BIGINT | HUGEINT, HUGEINT", 81); add("math", "binom: INTEGER, INTEGER", 81, [["60", "30"], ["200", "100"]])
add("math", "isnan isinf isfinite signbit: DOUBLE | FLOAT"); add("math", "isinf isfinite: DATE | TIMESTAMP | TIMESTAMPTZ"); add("math", "decimal_division: DECIMAL(4,2), DECIMAL(18,3) | DECIMAL(4,2), DECIMAL(4,2), =3")
# Comparisons.
for t in V: add("order", f"= <> < <= > >= greatest least nullif: {t}, {t}", 50); CASES.append(Case("order", "is_not_distinct_from", [t, t], rows_of([t, t], 50), expr="c0 IS NOT DISTINCT FROM c1"))
add("order", "= <: NUM, NUM", 20); add("order", "= < greatest coalesce: INTEGER, ='5' | VARCHAR, ='a' | DATE, ='2020-02-29' | DOUBLE, =1 | DECIMAL(4,2), =1.5")
# Dates and times.
SPANS = ["DATE", "TIME", "TIMETZ"] + STAMPS
add("time signs", "+ -: " + " | ".join(f"{t}, INTERVAL" for t in SPANS), 60); add("time signs", "+: " + " | ".join(f"INTERVAL, {t}" for t in SPANS), 30)
add("time signs", "+ -: INTERVAL, INTERVAL"); add("time signs", "-: DATE, DATE | TIMESTAMP, TIMESTAMP | TIMESTAMPTZ, TIMESTAMPTZ | INTERVAL"); add("time signs", "+ -: DATE, INTEGER | DATE, =5"); add("time signs", "+: DATE, TIME | TIME, DATE | DATE, TIMETZ")
add("time signs", "* /: INTERVAL, DOUBLE | INTERVAL, =2 | INTERVAL, =0.1 | INTERVAL, BIGINT", 60)
# Patterns.
LIKES = ["", "%", "a", "a%", "%a", "%a%", "_", "__", "%_", "_%", "A%c", "%b%c%", "%🦆%", "_🦆%", "%\\_%", "H%o W%d", "h%", "%D", "%%", "%o_W%", "ä%ß", "a_c", "%a_c", "a_b%c"]
GLOBS = ["", "*", "a", "a*", "*a*", "?", "[a-z]*", "[!a-z]*", "*[abc]", "H?llo*", "[A", "\\*", "*,*"]
REGEX = ["", "a", "^a", "a$", "[a-z]+", "\\w+", "\\s", "(a)(b)?", "l+", ".", "^.*$", "(?i)h", "b|c", "[^a]", "\\d*", "x*", "(\\w)(\\w)", "\\bW", "a{2}", "[[:upper:]]", "\\pL+", "$", "(", "a**", "[", "\\", "(?P<n>o)"]
def each_with(t, l): return [[a, b] for a in [None] + V[t] for b in [None] + l]
for f in ("~~", "!~~", "~~*", "!~~*"): CASES.append(Case("pattern like", f, ["VARCHAR", "VARCHAR"], each_with("VARCHAR", LIKES)))
for p in LIKES: add("pattern like", f"~~ ~~*: VARCHAR, ='{p}'")
for e in ("\\", "", "a"): CASES.append(Case("pattern like", "like_escape", ["VARCHAR", "VARCHAR", f"='{e}'"], [r + [None] for r in each_with("VARCHAR", LIKES)]))
CASES.append(Case("pattern glob", "~~~", ["VARCHAR", "VARCHAR"], each_with("VARCHAR", GLOBS)))
for f in ("starts_with", "ends_with", "prefix", "suffix", "contains"): CASES.append(Case("pattern like", f, ["VARCHAR", "VARCHAR"], each_with("VARCHAR", ["", "a", "Hello", "c", "ß", "🦆"])))
for p in REGEX:
    add("pattern regex", f"regexp_matches regexp_full_match regexp_extract regexp_extract_all regexp_split_to_array: VARCHAR, ='{p}'"); add("pattern regex", f"regexp_replace: VARCHAR, ='{p}', ='<\\0>' | VARCHAR, ='{p}', ='-', ='g'"); add("pattern regex", f"regexp_matches: VARCHAR, ='{p}', ='i' | VARCHAR, ='{p}', ='l'")
add("pattern regex", "regexp_extract regexp_extract_all: VARCHAR, ='(\\w)(\\w)', =1 | VARCHAR, ='(\\w)(\\w)', =2 | VARCHAR, ='(\\w)', =7"); add("pattern regex", "regexp_replace: VARCHAR, ='(\\w)(\\w)', ='\\2\\1', ='g' | VARCHAR, ='a', ='\\1' | VARCHAR, ='a', ='b', ='q'")
CASES.append(Case("pattern regex", "regexp_matches", ["VARCHAR", "VARCHAR"], each_with("VARCHAR", REGEX[:22]))); add("pattern regex", "regexp_escape: VARCHAR")

# Texts.
add("text", "lower upper length length_grapheme strlen bit_length ascii unicode reverse trim ltrim rtrim strip_accents nfc_normalize md5 sha1 sha256 md5_number md5_number_lower md5_number_upper hex bin encode url_encode base64: VARCHAR",
    rows=[["straße ÀÉÎ"], ["ǆ ŉ Σ ﬁ"], ["ệ ậ가각 が"], ["🤦🏼‍♂️🤦🏽‍♀️ x"], ["\t a \n"], ["\u3000a\u00a0"], ["a\r\nb"], ["e\u0323\u0302 q\u0307\u0323"], ["\u0915\u093c \u212b"]])
add("text", "length bit_length octet_length: BIT"); add("text", "length len: INTEGER[] | INTEGER[3]"); add("text", "octet_length base64 hex md5 sha256 decode: BLOB")
add("text", "chr: INTEGER", rows=[["128512"], ["1114112"], ["55296"], ["955"]]); add("text", "hex bin: BIGINT | HUGEINT | UBIGINT | UHUGEINT | INTEGER | DOUBLE")
TEXTS = [["héllo🦆", "6"], ["hello", "2"], ["hello", "-2"], ["🤦🏼‍♂️a🤦🏽‍♀️", "1"], ["🤦🏼‍♂️a🤦🏽‍♀️", "-1"], ["hello", "-10"], ["hello", "9223372036854775807"], ["hello", "-9223372036854775808"]]
add("text", "left right left_grapheme right_grapheme substring substring_grapheme: VARCHAR, BIGINT", 100, [r for r in TEXTS])
add("text", "substring substring_grapheme: VARCHAR, BIGINT, BIGINT", 40, [[a, b, c] for a, b in TEXTS[:7] for c in ("0", "3", "-1", "-2", "100", "9223372036854775807")] + [["hello", "0", "3"], ["hello", "0", "-3"], ["hello", "-10", "7"], ["hello", "3", "-10"]])
add("text", "replace translate: VARCHAR, VARCHAR, VARCHAR", 60, [["aabb", "aab", "xyz"], ["aaa", "aa", "b"], ["aaa", "", "b"], ["äbä", "ä", "🦆"], ["abc", "abc", ""], ["abcabc", "bc", "12345"]])
add("text", "contains instr strpos: VARCHAR, VARCHAR", 100, [["äbc", "c"], ["äbc", "bc"], ["", ""], ["abcabd", "abd"]]); add("text", "contains: VARCHAR, ='a' | VARCHAR, ='ö' | VARCHAR, =''")
add("text", "lpad rpad: VARCHAR, TINYINT, VARCHAR", 40, [["hi", "5", "xy"], ["hi", "5", ""], ["é", "3", "🦆"], ["hello", "2", "x"], ["", "4", "abc"], ["hello", "5", ""]])
add("text", "trim ltrim rtrim: VARCHAR, VARCHAR", 100, [["xyaéyx", "xyé"], ["🦆a🦆", "🦆"], ["aaa", "a"]])
add("text", "overlay: VARCHAR, VARCHAR, BIGINT | VARCHAR, VARCHAR, BIGINT, BIGINT", 40, [["abcdéf", "XX", a, b] for a in ("-1", "0", "2", "9") for b in ("-1", "0", "1", "20")])
add("text", "string_split split_part: VARCHAR, VARCHAR", 100, [["a,b,", ","], ["🦆é", ""], ["aXXbXX", "XX"], ["XX", "XX"], ["aaa", "aa"]])
add("text", "split_part: VARCHAR, VARCHAR, INTEGER", 60, [["a,b,c", ",", str(k)] for k in range(-5, 6)] + [["abc", "", str(k)] for k in range(-5, 6)])
add("text", "unhex unbin from_base64 url_decode parse_formatted_bytes: VARCHAR", rows=[[x] for x in ("a", "zz", "0a1", "FFff", "101", "111111111", "2", "YSBi", "YSB", "YSBiYw==", "YSBi====", "!!!!", "a%20b%2F%C3%A9+x", "%zz%4", "%FF", "%4", "1 KB", "1.5 MiB", "10", "-1 KB", " 1.5  gb ", "1 K", "1e3 KB", "1 PB", "99999999999999 TB", "1.7 bytes", ".5 KB", "1 byte")])
add("text", "to_base: BIGINT, INTEGER | BIGINT, INTEGER, INTEGER", 60, [["255", "16", "10"], ["9223372036854775807", "2", "64"], ["5", "1", "0"], ["5", "37", "0"], ["5", "36", "65"], ["5", "36", "-1"]])
add("text", "decode: BLOB, ='replace' | BLOB, ='ignore' | BLOB, ='strict'")
add("text", "levenshtein damerau_levenshtein hamming jaccard jaro_similarity jaro_winkler_similarity: VARCHAR, VARCHAR", 100, [["duck", "duckdb"], ["ab", "ba"], ["ca", "abc"], ["kitten", "sitting"], ["éa", "eb"], ["martha", "marhta"], ["dwayne", "duane"], ["abcdefgh", "abcdefhg"], ["aab", "ab"], ["dixon", "dicksonx"]])
add("text", "jaro_similarity jaro_winkler_similarity: VARCHAR, VARCHAR, DOUBLE", 30, [["duck", "duckdb", "0.9"], ["duck", "duckdb", "0.8"]])
add("text", "bar: DOUBLE, DOUBLE, DOUBLE", 60, [["5.3", "0", "10"], ["0.1", "0", "1"]]); add("text", "bar: DOUBLE, DOUBLE, DOUBLE, DOUBLE", 60, [[x, "0", "10", w] for x in ("0.1", "5", "5.3", "9.99", "-4", "11", "nan") for w in ("0", "1", "3", "10.5", "1001")])
add("text", "format_bytes formatReadableSize formatReadableDecimalSize pg_size_pretty: BIGINT", rows=[[x] for x in ("1023", "1024", "1536", "1000", "-1024", "-1", "1099511627775", "1999999", "1000000000000000")])
PATHS = ["/a/b/c.csv", "a/b/c.csv", "c.csv", "", "/", "/a", "/a/b/", "a\\b/c", "\\a\\b", "a//b/", ".bashrc", "a.b/c", "a.", "/a/b/c.tar.gz", "a/../b", "./a", "s3://b/x"]
add("text", "parse_dirname parse_dirpath parse_filename parse_path: VARCHAR", rows=[[p] for p in PATHS]); add("text", "parse_dirname parse_dirpath parse_filename parse_path: VARCHAR, VARCHAR", 5, [[p, h] for p in PATHS for h in ("system", "both_slash", "backslash", "forward_slash", "x")])
add("text", "parse_filename: VARCHAR, BOOLEAN", 5, [[p, "true"] for p in PATHS]); add("text", "path_join: VARCHAR", rows=[[p] for p in PATHS[:-1]]); add("text", "path_join: VARCHAR, VARCHAR", 5, [[a, b] for a in PATHS for b in ("b", "../b", "./b", "/a/b", "b/../c", "", "..")]); add("text", "path_join: VARCHAR, VARCHAR, VARCHAR", 5, [["a", "..", ".."], ["/a", "..", ".."]])
add("text join", "||: VARCHAR, ANYTHING".replace("ANYTHING", " | VARCHAR, ".join(V))); add("text join", "||: BLOB, BLOB | INTEGER, INTEGER | INTEGER[], INTEGER[] | INTEGER[], DOUBLE[] | INTEGER[], INTEGER | VARCHAR, =NULL | INTEGER[], =NULL | BIT, BIT | INTEGER[3], INTEGER[]", 40)
add("text join", "concat: VARCHAR, INTEGER, DATE | VARCHAR | =NULL | INTEGER | BLOB, BLOB | INTEGER[], INTEGER[] | INTEGER[], =NULL | INTEGER[], VARCHAR | INTEGER[3], INTEGER[], DOUBLE[]", 40)
add("text join", "concat_ws: VARCHAR, VARCHAR, VARCHAR | VARCHAR, INTEGER, DATE | VARCHAR, INTEGER[], VARCHAR | =',', VARCHAR[] | =',', =NULL | =NULL, VARCHAR", 40)
add("text join", "repeat: VARCHAR, TINYINT | INTEGER[], TINYINT | BLOB, TINYINT | INTEGER[3], TINYINT", 40)
FORMATS = ["{}", "{:d}", "{:5}|", "{:<5}|", "{:^7}|", "{:>7}|", "{:*^9}", "{:05d}", "{:+d}", "{: d}", "{:x}", "{:#X}", "{:#b}", "{:o}", "{:,}", "{:_}", "{:t.}", "{:.2f}", "{:10.3f}|", "{:e}", "{:E}", "{:g}", "{:.3g}", "{:#g}", "{:,.2f}", "{:+.1f}", "{:06.1f}", "{:.0f}", "{:a}", "{:s}", "{:.3}", "{:5.2}|", "{:q}", "{0} {0}", "{1}", "{{}} {}", "{", "}", "{ }", "{a}", "{:<08d}|", "{:.30f}", "{:.20e}", "{:n}", "{:f}", ""]
PRINTS = ["%d", "%5d|", "%-5d|", "%05d", "%+d", "% d", "%x", "%X", "%#x", "%#o", "%b", "%i", "%u", "%ld", "%.3d", "%s", "%5s|", "%-5s|", "%.2s|", "%05s|", "%f", "%.2f", "%8.1f|", "%e", "%E", "%g", "%G", "%a", "%,d", "%'d", "%_d", "%.d", "%'.2f", "%%", "%5%", "%", "abc%", "%z", "%1$s %1$s", "%2$s", "%.30f", "%.0f", "100%% %s"]
for f in FORMATS: add("text format", "format: ='" + f + "', INTEGER | ='" + f + "', DOUBLE | ='" + f + "', VARCHAR | ='" + f + "', BOOLEAN | ='" + f + "', HUGEINT | ='" + f + "', DECIMAL(4,2) | ='" + f + "', DATE", 13)
for f in PRINTS: add("text format", "printf: ='" + f.replace("'", "''") + "', INTEGER | ='" + f.replace("'", "''") + "', DOUBLE | ='" + f.replace("'", "''") + "', VARCHAR | ='" + f.replace("'", "''") + "', BOOLEAN", 13)
add("text format", "format: ='{:{}}|', INTEGER, =7 | ='{:.{}f}', DOUBLE, =3 | ='{} {}', INTEGER, VARCHAR | ='{1} {0}', INTEGER, VARCHAR | ='{0} {}', INTEGER, VARCHAR | VARCHAR, INTEGER | ='abc'", 13)
add("text format", "printf: ='%*d', =7, INTEGER | ='%s %d', VARCHAR, INTEGER | ='%2$s %1$s', VARCHAR, VARCHAR | ='%c', =65 | ='%c', =955", 13)

# Dates.
WHENS = ["DATE", "TIMESTAMP", "TIMESTAMP_NS", "TIMESTAMPTZ", "TIME", "TIMETZ", "INTERVAL"]
UNITS = "millennium century decade year quarter month isoyear yearweek week day dow isodow doy julian hour minute second epoch millisecond microsecond".split()
PARTS = "year month day decade century millennium quarter week isoyear yearweek dayofweek isodow dayofyear hour minute second millisecond microsecond nanosecond epoch era julian epoch_ms epoch_us epoch_ns"
for t in WHENS: add("dates part", PARTS + ": " + t); add("dates part", "date_part: " + " | ".join("='" + u + "', " + t for u in UNITS + ["era", "timezone", "timezone_hour", "nope"]))
add("dates part", "timezone timezone_hour timezone_minute: " + " | ".join(WHENS)); add("dates part", "date_part: =['year','month','epoch'], DATE | =['hour','us'], TIME | =['year','year'], DATE | =['day','hour'], INTERVAL | VARCHAR, DATE")
add("dates part", "dayname monthname last_day days_in_month: DATE | TIMESTAMP | TIMESTAMP_S | TIMESTAMPTZ | TIME | VARCHAR"); add("dates part", "epoch_ms: BIGINT | INTEGER"); add("dates part", "age: DATE, DATE | TIMESTAMP, TIMESTAMP | TIMESTAMPTZ, TIMESTAMPTZ")
for u in UNITS:
    add("dates cut", "date_trunc: " + " | ".join("='" + u + "', " + t for t in WHENS)); add("dates diff", "date_diff date_sub: " + " | ".join("='" + u + "', " + t + ", " + t for t in ["DATE", "TIMESTAMP", "TIMESTAMPTZ", "TIME"]), 50)
add("dates make", "make_date: BIGINT, TINYINT, TINYINT", 30, [["2020", "2", "29"], ["-44", "3", "15"], ["1", "1", "1"], ["9999", "12", "31"], ["2021", "2", "29"]]); add("dates make", "make_date: SMALLINT")
add("dates make", "make_time: TINYINT, TINYINT, DOUBLE", 40, [["10", "20", "30.5"], ["24", "0", "0"], ["23", "59", "60"], ["1", "2", "3.0000005"], ["1", "60", "3"]])
add("dates make", "make_timestamp make_timestamptz: SMALLINT, TINYINT, TINYINT, TINYINT, TINYINT, DOUBLE", 20, [["2020", "2", "29", "10", "20", "30.5"], ["1969", "12", "31", "23", "59", "59.999999"], ["1", "1", "1", "24", "0", "0"]])
add("dates make", "make_timestamp make_timestamp_ms make_timestamp_ns make_timestamptz: SMALLINT | BIGINT"); add("dates make", "to_timestamp to_seconds to_milliseconds: DOUBLE | SMALLINT")
add("dates make", "to_millennia to_centuries to_decades to_years to_quarters to_months to_weeks to_days to_hours to_minutes to_microseconds: SMALLINT | BIGINT"); add("dates make", "normalized_interval: INTERVAL")
WIDTHS = ["1 day", "1 week", "3 days", "7 minutes", "1 month", "5 months", "2 years", "36:00:00", "00:00:00.000007", "0 days", "-1 days", "1 month 1 day"]
for w in WIDTHS:
    for t in ["DATE", "TIMESTAMP", "TIMESTAMPTZ", "TIME"]: add("dates bucket", f"time_bucket: =INTERVAL '{w}', {t} | =INTERVAL '{w}', {t}, =INTERVAL '3 days 01:00:00' | =INTERVAL '{w}', {t}, =INTERVAL '1 month' | =INTERVAL '{w}', {t}, {t}", 40)
add("dates range", "range generate_series: TINYINT | TINYINT, TINYINT | TINYINT, TINYINT, TINYINT | BIGINT, BIGINT, =4611686018427387904", 90)
for w in ["1 day", "1 month", "-1 month", "40 days", "-36:00:00", "0 days", "1 month -1 day"]: add("dates range", f"range generate_series: TIMESTAMP, TIMESTAMP, =INTERVAL '{w}' | DATE, DATE, =INTERVAL '{w}' | TIMESTAMPTZ, TIMESTAMPTZ, =INTERVAL '{w}'", 9, [["2020-01-31 00:00:00", b] for b in ("2020-05-31 00:00:00", "2019-06-05 10:00:00", "2020-01-31 00:00:00")])
SHAPES = ["%a %A %w %u", "%d %-d %m %-m %b %h %B", "%y %Y", "%H %-H %I %-I %p", "%M %-M %S %-S", "%f %g %n", "%z|%Z", "%j %-j %U %W %V %G", "%c", "%x %X", "%%d", "abc", "%Q", "a%", "", "%-Y"]
for f in SHAPES: add("dates shape", f"strftime: DATE, ='{f}' | TIMESTAMP, ='{f}' | TIMESTAMP_NS, ='{f}' | ='{f}', TIMESTAMPTZ | TIME, ='{f}'")
add("dates shape", "strftime: DATE, VARCHAR", 9, [["2020-02-29", x] for x in SHAPES[:10]])
READS = {"%Y-%m-%d": "2020-01-02|2020-1-2|  2020-01-02  |2020-01-02x|2020-13-02|2020-02-30|2020-1|a||-5-1-1|0001-01-01|20-1-1", "%Y-%m-%d %H:%M:%S.%f": "2020-01-02 10:11:12.5|2020-01-02 24:11:12.5|2020-01-02 10:61:12.5|2020-01-02 10:11:62.5|2020-01-02 10:11:12.1234567|2020-01-02 10:11:12", "%Y-%m-%d %H:%M:%S.%n": "2020-01-02 10:11:12.123456789", "%g": "123|5",
    "%b %d %y": "Jan 2 20|jan 31 68|DEC 1 69|January 2 20|Foo 1 1", "%B %-d %Y": "January 2 2020|may 31 1999", "%I %p": "12 AM|12 PM|1 pm|13 AM|0 AM|1 XM", "%Y-%m-%d %z": "2020-01-02 +0230|2020-01-02 +02:30|2020-01-02 -11|2020-01-02", "%Y-%m-%d %Z": "2020-01-02 UTC|2020-01-02 ", "%a %d %A": "Mon 5 Tuesday|Mon 5 x",
    "%Y %j": "2020 366|2021 366|2020 0|2020 001|2020 33", "%G-W%V-%u": "2020-W53-7|2021-W01-1|2020-W54-1", "%Y %U %w": "2020 05 1|2020 00 6|2020 53 0", "%Y %W %u": "2020 05 1|2020 01 7|2020 53 7", "%c": "2020-01-02 10:11:12", "%x|%X": "2020-01-02|10:11:12", "%y%%": "99%|99", "%Q": "x", "": "", "%H%M": "1011|9999", "%Y": "2020|99999"}
for f, l in READS.items(): add("dates read", f"strptime try_strptime: VARCHAR, ='{f}'", 0, [[x] for x in l.split("|")])
add("dates read", "strptime try_strptime: VARCHAR, =['%Y-%m-%d','%d/%m/%Y']", 0, [["2020-01-02"], ["31/12/2020"], ["32/12/2020"], ["x"]]); add("dates read", "strptime: VARCHAR, VARCHAR", 0, [["2020", "%Y"], ["12", "%m"], ["x", "%m"]])
add("dates zone", "timezone: " + " | ".join("='" + z + "', " + t for z in ["UTC", "gmt", "Etc/GMT+2", "nope"] for t in ["DATE", "TIMESTAMP", "TIMESTAMPTZ", "TIMETZ", "INTERVAL"])); add("dates zone", "timezone: =INTERVAL '2 hours', TIMETZ | =INTERVAL '-90 minutes', TIMETZ")

# Lists.
LISTS = ["INTEGER[]", "VARCHAR[]", "DOUBLE[]", "INTEGER[][]", "INTEGER[3]"]
ELEMS = [("INTEGER[]", "INTEGER"), ("VARCHAR[]", "VARCHAR"), ("DOUBLE[]", "DOUBLE"), ("INTEGER[3]", "INTEGER")]
def lists(names, form, group="lists", most=40, rows=()): add(group, names + ": " + " | ".join(re.sub(r"\bL\b", l, re.sub(r"\bE\b", e, form)) for l, e in ELEMS), most, rows)
add("lists", "list_value array_value unpivot_list: ANY | INTEGER, SMALLINT | INTEGER, =NULL | VARCHAR, VARCHAR, VARCHAR | INTEGER[], INTEGER[] | DATE, DATE | INTEGER, DOUBLE", 20); add("lists", "list_value:")
lists("list_extract array_extract", "L, BIGINT", most=60, rows=[["[3, 1, NULL, 2]", str(i)] for i in range(-5, 6)]); add("lists", "list_extract array_extract: VARCHAR, TINYINT", 0, [[t, str(i)] for t in ("a\u00f6\U0001f986 d", "", "e\u0301") for i in range(-6, 7)])
lists("list_contains list_position list_append", "L, E"); lists("array_push_front", "L, E"); lists("list_prepend", "E, L"); lists("list_contains list_position list_append", "L, =NULL")
lists("list_has_all list_has_any list_intersect list_concat @> <@ &&", "L, L", most=40); add("lists", "list_has_all list_has_any list_intersect: INTEGER[], INTEGER[]", 0, [["[1, 2, 2, NULL, 3]", x] for x in ("[2, 2, 9]", "[1, 3, NULL]", "[NULL]", "[]", "[5]")])
add("lists", "list_contains list_position: INTEGER[][], INTEGER[] | INTEGER[], =1.5 | INTEGER[], ='1' | VARCHAR[], ='a' | DOUBLE[], =2.5"); lists("array_pop_back array_pop_front list_reverse list_distinct list_unique flatten array_length", "L"); add("lists", "flatten list_reverse list_distinct: INTEGER[][]")
lists("list_sort list_reverse_sort list_grade_up", "L"); lists("list_sort list_grade_up", "L, ='DESC' | L, ='asc', ='NULLS FIRST' | L, ='desc', ='nulls first' | L, ='x' | L, ='asc', ='x'"); lists("list_reverse_sort", "L, ='nulls first' | L, ='NULLS LAST'"); add("lists", "list_sort list_reverse_sort: INTEGER[][]")
BOUNDS = [str(i) for i in (-9, -5, -2, -1, 0, 1, 2, 4, 5, 9)]
add("lists slice", "list_slice: INTEGER[], TINYINT, TINYINT | VARCHAR, TINYINT, TINYINT | BLOB, TINYINT, TINYINT", 0, [["[1, 2, 3, 4, 5]" , a, b] for a in BOUNDS for b in BOUNDS]); add("lists slice", "list_slice: INTEGER[], BIGINT, BIGINT | VARCHAR[], INTEGER, INTEGER", 30)
add("lists slice", "list_slice: INTEGER[], TINYINT, TINYINT, TINYINT", 0, [["[1, 2, 3, 4, 5]", a, b, c] for a in BOUNDS for b in BOUNDS for c in ("1", "2", "-1", "-2", "0")])
add("lists total", "list_aggregate: " + " | ".join("INTEGER[], ='" + f + "'" for f in "sum min max avg count first last any_value string_agg mode median stddev approx_count_distinct histogram list product bit_or nope count_star".split()) + " | INTEGER[], ='quantile_cont', =0.5 | VARCHAR[], ='string_agg', ='-' | INTEGER[], ='min', =2 | INTEGER[][], ='max'")
add("lists total", "list_any_value list_avg list_count list_entropy list_first list_histogram list_kurtosis list_last list_mad list_max list_median list_min list_mode list_product list_sem list_skewness list_stddev_pop list_stddev_samp list_string_agg list_sum list_var_pop list_var_samp: INTEGER[] | DOUBLE[]")
add("lists total", "list_bit_and list_bit_or list_bit_xor list_approx_count_distinct: INTEGER[]"); add("lists total", "list_string_agg list_min list_max list_mode list_first list_count: VARCHAR[] | INTEGER[3]")
add("lists", "list_zip: INTEGER[], VARCHAR[] | INTEGER[] | INTEGER[], VARCHAR[], =true | INTEGER[], =NULL | DOUBLE[], INTEGER[], INTEGER[3]"); lists("list_resize", "L, TINYINT | L, TINYINT, E", rows=[["[1, 2, 3]", "5", "7"], ["[1, 2, 3]", "2", "7"]])
add("lists", "list_where: INTEGER[], BOOLEAN[]", 0, [["[1, 2, 3]", x] for x in ("[true, false, true]", "[true, NULL]", "[]", "[true, true, true, true]", None)]); add("lists", "list_select: INTEGER[], BIGINT[]", 0, [["[1, 2, 3]", x] for x in ("[3, 1, 3]", "[1, NULL]", "[]", "[-1, 0, 4]", None)])
FLOATS = [["[1, 2, 3]", "[4, 5, 6]"], ["[0, 0, 0]", "[1, 1, 1]"], ["[1.5, -2, 3]", "[1.5, -2, 3]"], ["[1, NULL, 3]", "[1, 2, 3]"], ["[1, 2]", "[1, 2, 3]"], ["[]", "[]"], [None, "[1]"]]
add("lists near", "list_distance list_cosine_distance list_cosine_similarity list_inner_product list_negative_inner_product <-> <=>: DOUBLE[], DOUBLE[] | FLOAT[], FLOAT[]", 0, FLOATS)
add("lists near", "array_distance array_cosine_distance array_cosine_similarity array_inner_product array_negative_inner_product array_cross_product: DOUBLE[3], DOUBLE[3] | FLOAT[3], FLOAT[3]", 0, FLOATS[:4]); add("lists near", "array_distance: DOUBLE[3], DOUBLE[] | FLOAT[3], FLOAT[2] | INTEGER[3], INTEGER[3]", 0, FLOATS[:2])
add("lists", "array_to_string: ANYLIST, ='-' | ANYLIST, =NULL | ANYLIST, VARCHAR".replace("ANYLIST", "INTEGER[]") + " | VARCHAR[], =',' | INTEGER[][], ='-'"); add("lists", "array_to_string_comma_default: INTEGER[] | VARCHAR[]")
for a, b in (("0", "10"), ("5", "5"), ("5", "1"), ("0", "100"), ("-7", "23"), ("1", "3"), ("0", "7"), ("17", "9931")): add("lists bins", "equi_width_bins: " + " | ".join(f"INTEGER, INTEGER, ={n}, ={y}" for n in (0, 1, 2, 3, 7) for y in ("true", "false")), 0, [[a, b]])
for a, b in (("0", "10"), ("0", "10.5"), ("-1.5", "2.25"), ("1", "nan"), ("0.001", "0.0123")): add("lists bins", "equi_width_bins: " + " | ".join(f"DOUBLE, DOUBLE, ={n}, ={y}" for n in (1, 2, 3, 7) for y in ("true", "false")), 0, [[a, b]])
add("lists bins", "equi_width_bins: DATE, DATE, =3, =false | TIMESTAMP, TIMESTAMP, =4, =false", 0, [["2020-01-01", "2020-02-01"]])

# Structs, maps, enums, unions.
PAIR, TWO, MAP1, MAP2, LETTERS = "STRUCT(a INTEGER, b VARCHAR)", "TUPLE(INTEGER, VARCHAR)", "MAP(VARCHAR, INTEGER)", "MAP(INTEGER, VARCHAR)", "ENUM('a', 'B', 'x y')"
V[TWO] = ["(1, x)", "(NULL, '')", "(7, y z)"]
add("nested", "struct_pack: a := INTEGER | a := INTEGER, b := VARCHAR | a := INTEGER[], b := " + PAIR + " | INTEGER | a := INTEGER, A := INTEGER"); add("nested", "row: ANY | INTEGER, VARCHAR | INTEGER[], " + PAIR); add("nested", "struct_pack row:")
add("nested", f"struct_extract array_extract: {PAIR}, ='a' | {PAIR}, ='B' | {PAIR}, ='c' | {PAIR}, =1 | {PAIR}, =NULL | {TWO}, =1 | {TWO}, =2 | {TWO}, =3 | {TWO}, =0 | {TWO}, ='a' | INTEGER, ='a'"); add("nested", f"struct_extract_at: {PAIR}, =1 | {PAIR}, =2 | {PAIR}, =3 | {TWO}, =2")
add("nested", f"struct_insert struct_update: {PAIR}, c := INTEGER | {PAIR}, a := DATE | {PAIR}, c := INTEGER, d := VARCHAR | {PAIR}, b := INTEGER, d := VARCHAR | {PAIR}, INTEGER | {PAIR} | {TWO}, a := INTEGER | INTEGER, a := INTEGER | {PAIR}, c := =NULL")
add("nested", f"struct_concat: {PAIR}, STRUCT(c INTEGER) | {PAIR}, {PAIR} | {PAIR} | {TWO}, {TWO} | {TWO}, {PAIR} | {PAIR}, INTEGER"); add("nested", f"struct_keys struct_values: {PAIR} | {TWO} | INTEGER")
add("nested", f"struct_contains struct_position struct_indexof: {TWO}, INTEGER | {TWO}, VARCHAR | {TWO}, DATE | {TWO}, =NULL | {PAIR}, INTEGER", rows=[["(1, x)", "1"], ["(1, 7)", "7"], ["(1, x)", "x"]])
add("nested map", "map: INTEGER[], VARCHAR[] | VARCHAR[], INTEGER[] | =NULL, INTEGER[]", rows=[["[1, 2]", "[x, y]"], ["[1, 1]", "[x, y]"], ["[7, NULL]", "[x, y]"]]); add("nested map", "map:")
add("nested map", f"map_entries map_keys map_values cardinality: {MAP1} | {MAP2} | =NULL"); add("nested map", "cardinality: INTEGER[] | INTEGER[3] | INTEGER"); add("nested map", f"map_from_entries: {TWO}[] | {PAIR}[] | INTEGER[]", 0, [["[(1, a), (2, b)]"], ["[(1, a), (1, b)]"], ["[(1, a), NULL]"], ["[(NULL, a)]"], ["[]"], [None]])
add("nested map", f"map_contains map_extract element_at map_extract_value: {MAP1}, VARCHAR | {MAP2}, INTEGER | {MAP2}, =NULL | {MAP2}, =1 | {MAP2}, =1.0 | {MAP1}, INTEGER"); add("nested map", f"map_contains_value: {MAP1}, INTEGER | {MAP2}, VARCHAR | {MAP2}, =NULL"); add("nested map", f"map_contains_entry: {MAP1}, VARCHAR, INTEGER | {MAP2}, INTEGER, VARCHAR", 60, [["{1=a}", "1", "a"], ["{2=b, 1=NULL}", "1", None]])
add("nested map", f"map_concat: {MAP1}, {MAP1} | {MAP2}, {MAP2}, {MAP2} | {MAP1}, {MAP2} | {MAP1} | {MAP1}, =NULL | {MAP1}, INTEGER", 60); add("nested map", "map_to_pg_oid: VARCHAR", 0, [[x] for x in "bool int16 int bigint date time datetime dec float double bpchar binary interval timestamptz timetz bit guid x".split()])
add("nested enum", f"enum_first enum_last enum_range enum_code: {LETTERS} | INTEGER | VARCHAR"); add("nested enum", f"enum_range_boundary: {LETTERS}, {LETTERS} | {LETTERS}, =NULL | =NULL, {LETTERS} | INTEGER, INTEGER")
add("nested enum", "union_value: k := INTEGER | k := VARCHAR | k := INTEGER, l := INTEGER | INTEGER"); add("nested enum", "union_extract: UNION(a INTEGER, b VARCHAR), ='a' | UNION(a INTEGER, b VARCHAR), ='b' | UNION(a INTEGER, b VARCHAR), ='c'", 0, [["1"], ["x"], [None]]); add("nested enum", "union_tag: UNION(a INTEGER, b VARCHAR)", 0, [["1"], ["x"], [None]])

# Totals. Sums that are too large, and infinite dates, are errors in both.
BASIC = "ANY"
total("count any_value first last min max list string_agg mode histogram entropy: ANY")
total("min max: ANY, =2", "total few"); total("arg_min arg_max arg_min_null arg_max_null arg_min_nulls_last arg_max_nulls_last: ANY, INTEGER | VARCHAR, ANY", "total arg"); total("arg_min arg_max: VARCHAR, INTEGER, =2 | INTEGER, DOUBLE, =3 | INTEGER, VARCHAR, =100", "total arg")
total("sum avg product: TINYINT | SMALLINT | INTEGER | UINTEGER | BIGINT | UBIGINT | DOUBLE | FLOAT | DECIMAL(4,2) | DECIMAL(18,3) | DECIMAL(38,10) | BOOLEAN | HUGEINT | VARCHAR", "total sum")
total("fsum favg geomean: DOUBLE | SMALLINT", "total sum"); total("weighted_avg: DOUBLE, UTINYINT | INTEGER, DOUBLE", "total sum"); total("avg: DATE | TIME | TIME_NS | TIMETZ | INTERVAL | STAMP", "total sum")
total("count_if bool_and bool_or: BOOLEAN", "total bits"); total("bit_and bit_or bit_xor: " + " | ".join(t for t in V if t[-3:] == "INT" or t[-7:] == "INTEGER"), "total bits"); total("bitstring_agg: TINYINT, =-128, =127 | SMALLINT, =0, =5", "total bits")
total("stddev stddev_pop var_samp var_pop sem skewness kurtosis kurtosis_pop: SMALLINT | TINYINT | DECIMAL(4,2)", "total spread"); total("corr covar_pop covar_samp regr_avgx regr_avgy regr_count regr_intercept regr_r2 regr_slope regr_sxx regr_sxy regr_syy: TINYINT, SMALLINT", "total spread")
total("median quantile_disc mad quantile_cont: ANY", "total quantile"); total("quantile_cont quantile_disc: NUM, =0.3 | DATE, =0.3 | TIMESTAMP, =0.75 | TIME, =0.5 | INTERVAL, =0.5 | VARCHAR, =0.5 | INTEGER, =-0.3 | DOUBLE, =1.0 | DOUBLE, =0.0", "total quantile"); total("histogram histogram_exact: INTEGER, =[0,5,100]::INTEGER[]", "total bins")
total("json_group_array: ANY"); total("json_group_object: DATE, INTEGER")

def main():
    todo = [c for c in CASES if not WORDS or any(w in c.group or w == c.f for w in WORDS)]
    groups, bad = {}, 0
    for i in range(0, len(todo), 500): run(todo[i:i + 500])
    for c in todo: groups.setdefault(c.group, []).append(c)
    for g, l in groups.items():
        for c in l: c.bad = [b for b in c.bad if not KNOWN.match(c.name() + ' ' + b)]
        wrong = [c for c in l if c.bad]
        bad += len(wrong)
        print(f"{'FAIL' if wrong else 'ok'} {g}: {sum(len(c.rows) for c in l)} rows in {len(l)} calls" + (f", {len(wrong)} differ" if wrong else ""))
        for c in wrong if LOUD else wrong[:5]:
            for b in c.bad[:2]: print(f"    {c.name()} {b}"[:300].replace("\n", " "))
    sys.exit(1 if bad else 0)

# What is different on purpose, or because the reference does not agree with itself.

# JSON: texts and columns, paths of all forms, once as constants and once as columns.
DOCS = ['{"a":1,"b":[1,2,{"c":null}]}', '{"a":{"b":{"c":[1,2,3]}},"a b":"x","é":-1.50}', '[[1,2],[3,{"a":"\\u00e9\\n\\"q\\""}],null]', '{"a":null,"a":2,"x":{"a":[{"a":1},{"a":2,"b":"z"}]}}', ' { "a" : [ 1 , "x" , true , 1e2 ] } ',
        '18446744073709551616', '-9223372036854775809', '"text"', 'null', '[]', '{}', '', '{"a":1', 'nul', '{"a/b":1,"m~n":2,"":3,"*":4}', '[1,-1,2.5]', '[{"a":1,"b":"x"},{"a":-2,"c":[1,"a"]},{}]', '{"b":1,"a":{"z":1,"y":[]}}', '1.0', '[true,false]']
PATHS = ["a", "b", "a b", "$", "", "/", "$.a", "$.a.b", "$.a.b.c[1]", "$.b[2].c", "$[0]", "$[0][1]", "$[-1]", "$[#-1]", "$[#-2]", "$[#]", "$[9]", "$.\"a b\"", "$.é", "/a/b/c/2", "/b/2/c", "/0/1", "/a~1b", "/m~0n", "/b/x", "/b/01", "$.\"*\"",
         "$[*]", "$.*", "$..a", "$..*", "$..[0]", "$.b[*]", "$[*].a", "$[*][*]", "$.x.a[*].b", "$..a[0]", "$..a.b", "$.a.*", "$..\"a\"", "$..[*]", "$..*.a",
         "$.", "$a", "$.a.", "$.a[", "$.a[x]", "$.a[1", "$.a[0:1]", "$[1,2]", "$..", "$...a", "$['a']", "$[*", "$.a[1]b", "$[-]", "$[#+1]", "$[99999999999999999999]", "$.\"a", "$ .a"]
lit = lambda p: "='" + p.replace("'", "''") + "'"
for path in PATHS: add("json path", "json_extract json_extract_string json_value json_type json_exists json_keys json_array_length: VARCHAR, " + lit(path), most=0, rows=[[d, path] for d in DOCS])
add("json path", "json_extract json_extract_string json_type json_exists: VARCHAR, VARCHAR", most=0, rows=[[d, path] for d in DOCS[:6] for path in PATHS] + [[None, "a"], ["{}", None]])
add("json path", "json_extract -> json_extract_string ->> json_value: JSON, BIGINT | VARCHAR, BIGINT | JSON, =1 | JSON, =-1 | JSON, =NULL", most=0, rows=[[d, i] for d in DOCS[:5] + DOCS[15:] for i in ("0", "1", "-1", "-4", None)])
add("json path", "json_extract json_extract_string json_value json_type json_exists json_keys json_array_length: JSON, =['a','/b/2','/a/b'] | JSON, =['$.a','$.*'] | JSON, =['a',NULL] | JSON, VARCHAR[]", most=0, rows=[[d, p] for d in DOCS[:5] for p in ("[a, b]", "[]", "['$.a', '/b/1']", "['$..a']")] + [["{}", None]])
add("json path", "json_extract_path json_extract_path_text: JSON, ='a'"); add("json path", "-> ->>: INTEGER, ='a' | JSON, DOUBLE")
add("json look", "json_valid json_structure json_type json_keys json_array_length json: VARCHAR | JSON", most=0, rows=[[d] for d in DOCS + ['{"a":1,}', '[1,]', "{'a':1}", 'NaN', '[1,1]x', '[1 2]', '"\\x"', '"\\ud83e\\udd86"', '"a\tb"', '01', '1.', '.5', '-', '+1', '1e5', 'true', 'True', '[[[[]]]]', '[[],[1],["a"]]', '[{"a":[1]},{"a":[-1.5]}]', '{"a":1,"a":"x"}', '[null,null]', '[{},{}]', '[{},null]']] + [[None]])
add("json look", "json_normalize json_pretty json_strip_nulls: JSON", most=0, rows=[[d] for d in DOCS if d not in ("", '{"a":1', "nul")] + [[None], ['{"b":1,"b":0,"a":null,"B":[null,{"x":null}]}'], ['[[],{},[{}],{"a":{}}]']])
SOME = ['{"a":1,"b":[1,2]}', '{"a":1}', '{"b":2}', '[1,2]', '[2,1,3]', '1', '2', '"a"', '{"a":null}', 'null', '{"a":{"x":1,"y":null}}', '{"a":{"x":2,"z":[1]}}', '[[1,2],[3]]', '{}', '[]', '{"b":[1,2],"a":1}', '1.0', None]
PAIRS = [[x, y] for x in SOME for y in SOME]
add("json pair", "json_contains json_merge_patch json_deep_merge json_merge_patch_diff: JSON, JSON", most=0, rows=PAIRS); add("json pair", "json_contains: VARCHAR, VARCHAR | VARCHAR, JSON", most=0, rows=PAIRS[:60] + [["{", "1"], ["1", "{"]])
add("json pair", "json_merge_patch json_deep_merge: JSON, JSON, JSON", most=0, rows=[[x, y, z] for x in SOME[:4] + [None] for y in SOME[1:3] + SOME[8:12] + [None] for z in SOME[1:3] + SOME[8:12] + [None]]); add("json pair", "json_merge_patch: JSON")
WAYS = ["a", "$.a", "$.b.c", "$.b[0]", "$.b[1]", "$.b[2]", "$.b[#]", "$.b[#-1]", "$.b[-1]", "$[0]", "$[2]", "$[#]", "$", "", "/a", "/b/1", "/b/2", "/b/-", "/c/d/0", "/c/0", "$.a.x", "$.a.y.z", "$.c[0].d", "$.c[1].d", "$.c[#].d", "$.\"x y\"", "$.*", "$[*]", "$..a", "$.a["]
for path in WAYS: add("json change", f"json_set json_insert json_replace: JSON, {lit(path)}, JSON", most=0, rows=[[d, path, v] for d in SOME if d for v in ("7", '{"n":[null]}')] + [[None, path, "1"], ["{}", path, None]]); add("json change", f"json_remove: JSON, {lit(path)}", most=0, rows=[[d, path] for d in SOME])
add("json change", "json_set json_insert json_replace: JSON, VARCHAR, JSON", most=0, rows=[[d, w, "7"] for d in SOME[:4] for w in WAYS + [None]]); add("json change", "json_remove: JSON, VARCHAR", most=0, rows=[[d, w] for d in SOME[:4] for w in WAYS + [None]])
add("json make", "to_json json_quote: ANY | " + PAIR + " | " + TWO + " | INTEGER[] | VARCHAR[][] | MAP(VARCHAR, INTEGER) | MAP(INTEGER, DATE) | ENUM('a', 'B', 'x y') | INTEGER[3] | INTEGER, INTEGER | =NULL | =1.50 | ='a'"); add("json make", "to_json:")
add("json make", f"array_to_json: INTEGER[] | {PAIR} | =NULL | INTEGER[3] | INTEGER[], INTEGER[] | VARCHAR"); add("json make", f"row_to_json: {PAIR} | {TWO} | =NULL | INTEGER[] | INTEGER | {PAIR}, {PAIR}")
add("json make", f"json_array: ANY | INTEGER, VARCHAR, =NULL | JSON, {PAIR}, INTEGER[]"); add("json make", "json_array json_object:")
add("json make", f"json_object: VARCHAR, INTEGER | ='a', ANY | ='a', =1, ='a', =NULL | =1, =2 | =NULL, =2 | VARCHAR | ='a', INTEGER, ='b' | VARCHAR, JSON, VARCHAR, {PAIR}")
FORMS = ['{"a":"INTEGER","b":["DOUBLE"]}', '"JSON"', '"VARCHAR"', '{"a":"JSON"}', '["INTEGER"]', '"INTEGER[]"', '"MAP(VARCHAR, INTEGER)"', '{"a":"DATE","A":"TIMESTAMP"}', '{"a":{"b":{"c":["TINYINT"]}}}', '[["VARCHAR"]]', '"DECIMAL(4,1)"', '"BOOLEAN"', '{"a":"STRUCT(b INTEGER)"}', '{}', '[]', '["INTEGER","INTEGER"]', '1', 'null', '{"a":1}', '{"a":"nope"}', 'x', '{"a":"INTEGER","a":"DATE"}']
for form in FORMS: add("json read", f"json_transform json_transform_strict from_json from_json_strict: JSON, {lit(form)}", most=0, rows=[[d, form] for d in DOCS if d not in ("", '{"a":1', "nul")] + [[None, form], ['{"a":"2020-01-01"}', form], ['{"a":true,"b":["1.5","x"]}', form], ["12.345", form], ['"0"', form]])
add("json read", "from_json: VARCHAR, ='{\"a\":\"INTEGER\"}' | JSON, =NULL | JSON, VARCHAR", most=0, rows=[['{"a":1}', '"JSON"'], ['{"a":1', '"JSON"'], ["", '"JSON"']])

# Bits, UUIDs, what a value is, and what programs ask a server. What chance gives is only looked at for its type.
add("others", "bit_position: BIT, BIT"); add("others", "bitstring: BIT, INTEGER | VARCHAR, INTEGER | ='101', INTEGER", most=0, rows=[[b, n] for b in ("101", "0", "", "1x1", None) for n in ("6", "3", "2", "0", "-1", None)])
add("others", "get_bit: BIT, INTEGER", most=0, rows=[["101", i] for i in ("0", "1", "2", "3", "-1", None)]); add("others", "set_bit: BIT, INTEGER, INTEGER", most=0, rows=[["101", i, x] for i in ("0", "1", "2", "3", "-1", None) for x in ("0", "1", "2", None)])
add("others", "uuid_extract_version: UUID"); add("others", "uuid_extract_timestamp: UUID", most=0, rows=[["019b6a3b-9c0b-7ef8-bb6d-6bb9bd380a11"], ["a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11"], ["00000000-0000-7000-0000-000000000000"], [None]])
add("others", f"typeof pg_typeof: ANY | =NULL | {PAIR} | {TWO} | INTEGER[] | INTEGER[3] | MAP(VARCHAR, INTEGER) | =1.5 | =1 | ='a' | ENUM('a', 'B', 'x y')"); add("others", "error: VARCHAR | =NULL"); add("others", "assert_true: BOOLEAN | =true | =false | BOOLEAN, VARCHAR")
add("others", f"constant_or_null: ANY, =2 | =1, ANY | ='a', INTEGER, DATE | =1, =NULL | =NULL, =1 | {PAIR}, =1 | INTEGER | INTEGER[], =2"); add("others", "can_cast_implicitly: ANY, BIGINT | ANY, VARCHAR | =NULL, INTEGER | ='a', INTEGER | =1, =2.5 | INTEGER[], BIGINT[] | INTEGER[], INTEGER")
add("others", "cast_to_type: VARCHAR, INTEGER | INTEGER, =NULL | INTEGER, VARCHAR | DOUBLE, INTEGER | ='12', =1", most=0, rows=[["12", "1"], ["7", None], [None, "3"], ["0", "0"]])
add("others", "is_histogram_other_bin: ANY | INTEGER[] | =NULL", most=0, rows=[["2147483647"], ["infinity"], [""], ["1"], [None]]); add("others", "switch: INTEGER, MAP(INTEGER, VARCHAR) | INTEGER, MAP(INTEGER, VARCHAR), VARCHAR", most=0, rows=[[k, m, "z"] for k in ("1", "2", "3", None) for m in ("{1=a, 2=NULL}", "{}", None)])
add("others", "switch: MAP(BOOLEAN, INTEGER) | MAP(BOOLEAN, INTEGER), INTEGER", most=0, rows=[[m, "7"] for m in ("{true=1}", "{false=1}", "{}", None)]); add("others", "json_copy_strftime_if_date json_copy_strftime_if_timestamp: ANY, ='%d.%m.%Y'")
add("others", "nullif: INTEGER, INTEGER | INTEGER, DOUBLE | VARCHAR, VARCHAR | INTEGER, =7 | DATE, TIMESTAMP | =1, =NULL | INTEGER[], INTEGER[]"); add("others", "coalesce ifnull: INTEGER, INTEGER | INTEGER, DOUBLE | VARCHAR, ='x' | DATE, TIMESTAMP | =NULL, =NULL | INTEGER[], INTEGER[] | DECIMAL(4,1), INTEGER"); add("others", "coalesce: INTEGER | INTEGER, BIGINT, DOUBLE | =NULL, VARCHAR, =NULL")
add("others", "current_schema:"); add("others", "in_search_path: ='memory', ='main'"); add("others", "has_table_privilege: ='a', ='b' | ='a', ='b', ='c'"); add("others", "pg_table_is_visible pg_type_is_visible: INTEGER"); add("others", "setseed: DOUBLE")

KNOWN = [
    r"is_histogram_other_bin\((BOOLEAN|BIT|INTERVAL|JSON)\) \[None\]",  # NULL alone gives NULL there, among other rows false
    r"switch\(.*constant map|constant_or_null\(.*must be a constant|constant_or_null\(=1, =NULL\)|json_copy_strftime_if_timestamp\(DATE",  # a column does as well here
    r"from_json(_strict)?\(JSON, (VARCHAR|=NULL)|.*strict\(JSON, ='\"BOOLEAN\"'\) \['\"0", r"uuid_extract_version\(.*54",  # structures from a column; '0' - '0' of a hex digit above 9
    r"json_\w+\(VARCHAR, VARCHAR\).*(wildcards if the path is not|message .*path error near)",  # one row is a constant for `desk call`
    r"(struct_\w+\(STRUCT|map_from_entries\(INTEGER).*message",  # rows that are no such values
    r"struct_pack\((INTEGER)?\)", r"row\(\)", r"union_tag\(.*\[None\]",
    r"(<=>|(list|array)_cosine_distance)\(FLOAT", r"array_distance\(FLOAT\[3\], FLOAT\[2\]",
    r"array_to_string\(.*must be a constant", r"list_slice\(.*'0'\]: error .*zero",
    r"date_part\(='timezone(_hour)?', DATE\) .*infinity", r"timezone(_hour|_minute)?\(DATE\) .*infinity", r"date_part\(VARCHAR, DATE\) .*infinity.*error", r"age\(TIMESTAMPTZ, .*infinity", r"strptime\(VARCHAR, VARCHAR\) .*must be a constant",
r"epoch_ms\(TIMESTAMP_NS\)", r"make_time\(.*1e300", r"make_timestamptz\(SMALLINT, ", r"date_diff\(='yearweek', TIMESTAMPTZ", r"time_bucket\(=INTERVAL '0 days', TIMESTAMPTZ", r"strftime\(='%z\|%Z', TIMESTAMPTZ", r"strftime\(DATE, VARCHAR\).*must be a constant",
    r"printf\(='%(''\.2f|05s\|)', (INTEGER|BOOLEAN)",
    r"(hex|bin)\(DOUBLE\)", r"(left|right)(_grapheme)?\(", r"parse_filename\(VARCHAR, BOOLEAN\)", r"format\(='\{:(\+| )d\}', HUGEINT\)", r"format\(='\{:#g",
    r"lcm\(HUGEINT", r"[=<]\(HUGEINT, DECIMAL",               # the largest numbers: an error there, a result here
    r"[*/]\(INTERVAL, DOUBLE\)",                             # the last microseconds of millions of days
    r"regexp_(split_to_array\(VARCHAR, ='\$?'|extract_all)",  # empty matches at the end; a wrong group is always an error
    r"(try_)?cast\((BIT\) -> FLOAT|VARCHAR\) -> BIT|BLOB\) -> UUID|STRUCT.* -> MAP|JSON\) -> BIT|VARCHAR\) -> (TIMETZ|MAP))",  # texts of errors, maps without a key, "Z"
    r"nextafter\(FLOAT",                                     # shows the smallest floats with more digits
    r"(greatest|least)\((.*, )?(BIT|TIMETZ)",                 # does not go by its own `<` there
    r"(grouped )?(min|max|median|quantile_disc|arg_\w+)\((.*, )?(BIT|TIMETZ)\b",
    r"(grouped )?(median|mad|quantile_cont)\((TIMETZ|DATE|TIMESTAMP)",         # an infinite date in a median stops the reference
    r"(grouped )?arg_(min|max)\(.*, =\d+\)",                  # which one of equal ones comes first
    r"(grouped )?avg\(INTERVAL\)",                           # it adds the rest of the microseconds without dividing it
]
KNOWN = re.compile("|".join(KNOWN))

main()
