"""Asks what is in sql.txt and compares with the answers there, and those with the real DuckDB where it is installed.

    python3 tests/tables/sql.py build/desk [words of a title]
    python3 tests/tables/sql.py --learn [build/desk]   # writes the answers of the real DuckDB into sql.txt, and with a program its own for `-- ours`

sql.txt: `=== title` begins a new database; a question, a line `--`, its answer as `desk sql` writes it, a line `;;`.
A question that begins with `-- ours` is one where the answer differs from DuckDB's on purpose.
"""
import json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sqlkit

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sql.txt")


def load():
    """[(title, [(question, answer or None)])]"""
    parts = []
    for part in re.split(r"^=== ", open(FILE, encoding="utf-8").read(), flags=re.M)[1:]:
        title, _, rest = part.partition("\n")
        asks = []
        for t in re.split(r"^;;$", rest, flags=re.M):
            q, line, a = (t.strip("\n") + "\n").partition("\n--\n")
            if q.strip():
                asks.append((q, sqlkit.read(a + "\n;;\n")[0] if line else None))
        parts.append((title, asks))
    return parts


def write(parts):
    with open(FILE, "w", encoding="utf-8") as f:
        for title, asks in parts:
            f.write(f"=== {title}\n")
            for q, a in asks:
                f.write(q + "\n--\n")
                if a.bad is not None:
                    f.write("! " + sqlkit.first(a.bad) + "\n")
                else:
                    for n, t in zip(a.names, a.types):
                        f.write(f'# "{n.replace(chr(34), chr(34) * 2)}" {t}\n'.replace("\n", " ").rstrip() + "\n")
                    for r in a.rows:
                        f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
                    f.write("= " + (str(a.count) if (a.count or -1) >= 0 else "") + "\n")
                f.write(";;\n")


def duck():
    try:
        import duckdb
    except ImportError:
        return None
    con = duckdb.connect()
    con.execute("set threads=1")
    return con


def main():
    if "--learn" in sys.argv:
        parts = []
        for title, asks in load():
            con = duck()
            if con is None:
                sys.exit("the real DuckDB is not there")
            desk = [x for x in sys.argv[1:] if x != "--learn"]
            mine = sqlkit.ours(desk[0], [q for q, _ in asks])[0] if desk else [a for _, a in asks]
            parts.append((title, [(q, m if q.startswith("-- ours") else sqlkit.real(con, q)) for (q, _), m in zip(asks, mine)]))
        return write(parts)
    desk, words = sys.argv[1], " ".join(sys.argv[2:])
    bad = 0
    for title, asks in load():
        if words not in title:
            continue
        said = []
        for threads in (1, 4):
            got, how = sqlkit.ours(desk, [q for q, _ in asks], threads=threads)
            said += [f"{q[:200]}\n    {threads} threads: {d}" for (q, a), g in zip(asks, got) if (d := sqlkit.same(g, a, errors=True))]
        con = duck()
        if con:
            for q, a in asks:
                if not q.startswith("-- ours") and (d := sqlkit.same(sqlkit.real(con, q), a, errors=True)):
                    said.append(f"{q[:200]}\n    what is written down is not what DuckDB says now: {d}")
        print(f"{'FAIL' if said else 'ok'} {title}: {len(asks)} questions" + "".join("\n  " + s[:900] for s in said[:12]))
        bad += bool(said)
    sys.exit(bad > 0)


main()
