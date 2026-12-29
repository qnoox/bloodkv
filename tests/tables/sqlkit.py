"""What the tests of SQL share: asking `desk sql`, and asking the real DuckDB the same."""
import json, os, re, resource, subprocess, tempfile


class Answer:
    """What came of one text: the columns, the rows as texts, how many rows were changed, or what went wrong."""

    def __init__(self):
        self.names, self.types, self.rows, self.count, self.bad = [], [], [], None, None

    def __repr__(self):
        return "! " + self.bad if self.bad is not None else f"{list(zip(self.names, self.types))} {self.rows[:8]} {self.count or ''}"


def lean():
    """A question that takes too much memory must not take the machine with it."""
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))


def ours(desk, texts, limit=60, threads=1):
    """Runs all texts in one database. A text that was never answered, because the program ended, is None."""
    pre = [f"set threads={threads}"] if threads != 1 else []
    said = "\n;;\n".join(pre + list(texts))
    with tempfile.TemporaryFile() as f:
        f.write(said.encode())
        f.seek(0)
        try:
            p = subprocess.run([desk, "sql"], stdin=f, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=limit, preexec_fn=lean)
            out, how = p.stdout, p.returncode
        except subprocess.TimeoutExpired as e:
            out, how = e.stdout or b"", "too long"
    answers = read(out.decode("utf-8", "replace"))[len(pre):]
    return answers + [None] * (len(texts) - len(answers)), how


def read(said):
    """The answers in what `desk sql` writes."""
    answers, a = [], Answer()
    for line in said.split("\n"):
        if line == ";;":
            answers.append(a)
            a = Answer()
        elif line.startswith("# "):
            if a.count is not None:
                a = Answer()
            m = re.match(r'# ("(?:[^"]|"")*"|\S+) (.*)', line) or re.match(r"# (.*)()", line)
            a.names.append(m.group(1)[1:-1].replace('""', '"') if m.group(1).startswith('"') else m.group(1))
            a.types.append(m.group(2))
        elif line.startswith("["):
            a.rows.append(tuple(json.loads(line)))
        elif line.startswith("= "):
            if a.count is not None:
                a = Answer()
            a.count = int(line[2:]) if line[2:] else -1
        elif line.startswith("! "):
            a.bad = line[2:].replace("\\n", "\n")
    return answers


ASKS = re.compile(r"\s*(\(|select|with|from|values|pivot|unpivot)\b", re.I)


def real(con, text):
    """The same from DuckDB."""
    a = Answer()
    try:
        if ASKS.match(text) and not re.search(r"\b(nextval|random|insert|update|delete)\b", text, re.I):
            d = con.execute("describe " + text).fetchall()
            a.names, a.types = [x[0] for x in d], [x[1] for x in d]
            cols = ", ".join(f"c{i}" for i in range(len(d)))
            a.rows = con.execute(f"select cast(columns(*) as varchar) from ({text}\n) t({cols})").fetchall()
            a.count = -1
        else:
            r = con.execute(text)
            d = r.description or []
            a.names, a.types = [x[0] for x in d], [str(x[1]) for x in d]
            a.rows = [tuple(None if x is None else str(x).lower() if isinstance(x, bool) else str(x) for x in y) for y in r.fetchall()] if d else []
            if a.names == ["Count"]:
                a.count = int(a.rows[0][0]) if a.rows else -1
                a.names, a.types, a.rows = [], [], []
    except Exception as e:
        a.bad = str(e)
    return a


def close(x, y):
    """The same value, or numbers that differ in the last digits only."""
    if x == y:
        return True
    if x is None or y is None:
        return False
    if any(c in x for c in "[{("):
        p, q = re.split(r"([\[\]{}(), ])", x), re.split(r"([\[\]{}(), ])", y)
        return len(p) == len(q) and all(a == b or close_number(a, b) for a, b in zip(p, q))
    return close_number(x, y)


def close_number(x, y):
    try:
        a, b = float(x), float(y)
    except ValueError:
        return False
    return a == b or (a != a and b != b) or abs(a - b) <= 1e-9 * max(abs(a), abs(b), 1e-3)


def same(a, b, ordered=True, names=True, errors=False):
    """What differs between two answers, or None."""
    if a is None:
        return "no answer: the program ended"
    if (a.bad is None) != (b.bad is None):
        return f"ours: {a!r}\n    DuckDB: {b!r}"
    if a.bad is not None:
        x, y = first(a.bad), first(b.bad)
        if x.startswith("Out of Memory Error"):
            errors = False      # the numbers in it are never the same
        return f"error\n    ours:   {x}\n    DuckDB: {y}" if (x != y if errors else x.split(":")[0] != y.split(":")[0]) else None
    if names and (a.names != b.names or a.types != b.types):
        return f"columns\n    ours:   {list(zip(a.names, a.types))}\n    DuckDB: {list(zip(b.names, b.types))}"
    p, q = a.rows, b.rows
    if not ordered:
        key = lambda r: tuple((x is None, x or "") for x in r)
        p, q = sorted(p, key=key), sorted(q, key=key)
    if len(p) != len(q):
        return f"{len(p)} rows and not {len(q)}\n    ours:   {p[:6]}\n    DuckDB: {q[:6]}"
    for i, (x, y) in enumerate(zip(p, q)):
        if len(x) != len(y) or not all(close(s, t) for s, t in zip(x, y)):
            return f"row {i}\n    ours:   {x}\n    DuckDB: {y}"
    if a.count != b.count and (a.count or -1) >= 0 and (b.count or -1) >= 0:
        return f"count {a.count} and not {b.count}"
    return None


def first(m):
    return m.split("\n")[0].strip()
