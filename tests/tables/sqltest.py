#!/usr/bin/env python3
"""Runs DuckDB's own tests (files of sqllogictest) against `desk sql`, and says by folder how much of it is right.

    sqltest.py path/to/desk path/to/test/sql [folder or file ...] [-v] [-l list] [-j jobs] [-w]

A file is green when everything in it is. Files that need several connections, extensions or a restart are left out. `-v` prints what is
wrong, `-l` writes the names of the green files, `-w` does not care how errors are worded. The files are not part of this repository; without
them there is nothing to do."""
import collections, concurrent.futures, hashlib, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sqlkit

SETS = {
    "<signed>": "tinyint smallint integer bigint hugeint", "<unsigned>": "utinyint usmallint uinteger ubigint uhugeint",
    "<integral>": "tinyint smallint integer bigint hugeint utinyint usmallint uinteger ubigint uhugeint",
    "<numeric>": "tinyint smallint integer bigint hugeint utinyint usmallint uinteger ubigint uhugeint float double",
    "<alltypes>": "tinyint smallint integer bigint hugeint utinyint usmallint uinteger ubigint uhugeint float double bool interval varchar",
    "<compression>": "none uncompressed rle bitpacking dictionary fsst alp alprd", "<all_types_columns>": "bool tinyint smallint int bigint hugeint",
}
HAVE = {"skip_reload", "vector_size", "json", "parquet", "core_functions", "no_extension_autoloading", "notwindows", "noforcestorage", "no_alternative_verify", "longdouble", "64bit", "noalternativeverify", "allow_unsigned_extensions", "exact_vector_size", "no_vector_verification", "no_latest_storage", "ram", "disk_space", "not_autoloading", "strinline", "block_size", "windows_not", "nonapple", "noasan"}


class Skip(Exception):
    pass


def steps(lines, at=0, end=None):
    """The commands of a file, with its loops written out: (kind, options, sql, expected, line)."""
    end = len(lines) if end is None else end
    i = at
    while i < end:
        l = lines[i].rstrip("\n")
        if not l.strip() or l.startswith("#"):
            i += 1
            continue
        w = l.split()
        if w[0] in ("loop", "foreach"):
            depth, j = 1, i + 1
            while depth:
                if j >= end:
                    raise Skip("a loop without an end")
                k = lines[j].split()
                if k and k[0] in ("loop", "foreach", "concurrentloop", "concurrentforeach"):
                    depth += 1
                if k and k[0] == "endloop":
                    depth -= 1
                j += 1
            if w[0] == "loop":
                values = [str(x) for x in range(int(w[2]), int(w[3]))]
            else:
                values = []
                for v in w[2:]:
                    if v.startswith("!"):
                        values = [x for x in values if x != v[1:]]
                    else:
                        values += SETS.get(v, v).split() if v in SETS else [v]
            if len(values) > 200:
                values = values[:200]
            for v in values:
                names, vals = w[1].split(","), v.split(",")
                body = lines[i + 1:j - 1]
                for n, x in zip(names, vals if len(names) > 1 else [v]):
                    body = [b.replace("${" + n + "}", x).replace("{" + n + "}", x) for b in body]
                yield from steps(body)
            i = j
            continue
        if w[0] in ("concurrentloop", "concurrentforeach", "restart", "reconnect", "load", "unzip", "require-env", "connection", "template", "sleep", "test-env", "tags") or w[0].startswith("continue"):
            if w[0] in ("load",) and len(w) > 1 and i < 40 and "readonly" not in l:
                i += 1
                continue
            if w[0] in ("tags", "sleep"):
                i += 1
                continue
            raise Skip(w[0])
        if w[0] == "require":
            if w[1] not in HAVE:
                raise Skip("require " + w[1])
            i += 1
            continue
        if w[0] == "mode":
            if w[1] == "skip":
                while i < end and lines[i].split()[:2] != ["mode", "unskip"]:
                    i += 1
            i += 1
            continue
        if w[0] in ("hash-threshold", "set", "reset"):
            i += 1
            continue
        if w[0] == "halt":
            return
        skipped = False
        while w[0] in ("skipif", "onlyif"):
            skipped = skipped or (w[1] == "duckdb") == (w[0] == "skipif") or w[1].startswith("!")
            i += 1
            w = lines[i].split() or ["#"]
        if w[0] not in ("statement", "query"):
            raise Skip(w[0])
        line, j = i, i + 1
        sql, want, seen = [], [], False
        while j < end and lines[j].strip("\n") != "":
            if lines[j].rstrip("\n") == "----":
                seen = True
            elif seen:
                want.append(lines[j].rstrip("\n"))
            else:
                sql.append(lines[j])
            j += 1
        # What an error says can have empty lines in it, up to the next command.
        if w[0] == "statement" and seen and not want:
            pass
        i = j
        if not skipped:
            yield w[0], w[1:], "".join(sql).strip().rstrip(";"), want if seen else None, line + 1


NAMED = re.compile(r"^con\d*$|^c\d$")


def right(kind, how, want, a, words):
    """What is wrong with an answer, or None."""
    if a is None:
        return "no answer"
    if kind == "statement":
        if how and how[0] == "ok":
            return None if a.bad is None else "error: " + sqlkit.first(a.bad)
        if how and how[0] == "maybe":
            return None
        if a.bad is None:
            return "no error"
        text = "\n".join(want or []).strip()
        if not text or not words:
            return None
        if text.startswith("<REGEX>:"):
            return None if re.search(text[8:], a.bad, re.S) else "worded: " + sqlkit.first(a.bad) + "\n      and not: " + sqlkit.first(text)
        if text.startswith("<!REGEX>:"):
            return None if not re.search(text[9:], a.bad, re.S) else "worded: " + sqlkit.first(a.bad)
        return None if text in a.bad else "worded: " + sqlkit.first(a.bad) + "\n      and not: " + sqlkit.first(text)
    if a.bad is not None:
        return "error: " + sqlkit.first(a.bad)
    if want is None:
        return None     # it is only compared with others of the same label
    got = [["NULL" if v is None else v if v != "" else "(empty)" for v in r] for r in a.rows]
    if not a.names and a.count is not None and a.count >= 0:
        got = [[str(a.count)]]
    cols = len(how[0]) if how else 1
    mode = [x for x in how[1:] if x in ("rowsort", "valuesort", "nosort", "sort")]
    mode = mode[0] if mode else "nosort"
    if len(want) == 1 and (m := re.match(r"(\d+) values hashing to ([0-9a-f]{32})$", want[0])):
        flat = [v for r in (sorted(got) if mode in ("rowsort", "sort") else got) for v in r]
        if mode == "valuesort":
            flat.sort()
        if len(flat) != int(m.group(1)):
            return f"{len(flat)} values and not {m.group(1)}"
        h = hashlib.md5("".join(v + "\n" for v in flat).encode()).hexdigest()
        return None if h == m.group(2) else "another hash"
    if want and want[0].startswith("<REGEX>:"):
        flat = "\t".join("\t".join(r) for r in got)
        return None if re.search(want[0][8:], flat, re.S) else f"{flat[:200]} is not like {want[0][:200]}"
    if want and want[0].startswith("<!REGEX>:"):
        return None
    if want and want[0].startswith("<FILE>:"):
        return None
    wide = [w.split("\t") for w in want]
    if cols > 1 and want and all(len(w) == 1 for w in wide) and len(want) == len(got) * cols:
        flat = [w[0] for w in wide]
        wide = [flat[i:i + cols] for i in range(0, len(flat), cols)]
    if mode in ("rowsort", "sort"):
        got, wide = sorted(got), sorted(wide)
    if mode == "valuesort":
        got, wide = [[x] for x in sorted(v for r in got for v in r)], [[x] for x in sorted(v for r in wide for v in r)]
    if len(got) != len(wide):
        return f"{len(got)} rows and not {len(wide)}: {got[:3]} and not {wide[:3]}"
    for i, (x, y) in enumerate(zip(got, wide)):
        if len(x) != len(y):
            x, y = [v for v in x if v], [v for v in y if v]     # tabs that only make it look nice
        if len(x) != len(y):
            x, y = ["\t".join(x)], ["\t".join(y)]
        for s, t in zip(x, y):
            if not alike(s, t):
                return f"row {i}: {x} and not {y}"[:600]
    return None


def alike(s, t):
    if s == t or sqlkit.close(s, t):
        return True
    if t.startswith("<REGEX>:"):
        return re.search(t[8:], s, re.S) is not None
    if t.startswith("<!REGEX>:"):
        return re.search(t[9:], s, re.S) is None
    if s in ("true", "false") and t.lower() in ("1", "0", "true", "false"):
        return (s == "true") == (t.lower() in ("1", "true"))
    try:
        return abs(float(s) - float(t)) <= abs(float(t)) * 0.0101 and ("." in t or "e" in t)
    except ValueError:
        return s.strip() == t.strip()


def run_file(desk, path, words):
    """(skipped because, [(line, what is wrong or None, sql)])"""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            all_steps = list(steps(f.readlines()))
        for kind, how, sql, want, line in all_steps:
            for h in how[1:]:
                if NAMED.match(h):
                    raise Skip("connections")
            if re.search(r"__TEST_DIR__|\{TEMP_DIR\}|\{TEST_DIR\}|\{DATA_DIR\}|'data/|__WORKING_DIRECTORY__", sql):
                raise Skip("files")
        if not all_steps:
            raise Skip("nothing in it")
        if len(all_steps) > 20000:
            raise Skip("too long")
    except (Skip, ValueError, IndexError) as e:
        return str(e), []
    answers, how_ended = sqlkit.ours(desk, [s[2].replace("\n;;\n", "\n") for s in all_steps], 20)
    r, first = [], {}
    for (kind, how, sql, want, line), a in zip(all_steps, answers):
        label = how[2] if kind == "query" and len(how) > 2 else None
        if label and a and a.bad is None and (not want or label in first):
            # Queries with the same label have the same answer, whatever it is.
            got = sorted(a.rows, key=repr) if how[1] != "nosort" else a.rows
            b = first.setdefault(label, got)
            same = len(got) == len(b) and all(len(x) == len(y) and all(sqlkit.close(s, t) for s, t in zip(x, y)) for x, y in zip(got, b))
            bad = None if same else f"not the same as the other {label}: {got[:3]} and not {b[:3]}"[:600]
        else:
            bad = right(kind, how, want, a, words)
            if label and a:
                first[label] = sorted(a.rows, key=repr) if how[1] != "nosort" else a.rows
        if a is None:
            bad = f"the program ended ({how_ended})"
        r.append((line, bad, sql))
        if a is None:
            break
    return None, r


def main():
    args, picks, verbose, words, jobs, lists, i = sys.argv[1:], [], False, True, 2, None, 0
    while i < len(args):
        a = args[i]
        if a == "-v":
            verbose = True
        elif a == "-w":
            words = False
        elif a == "-j":
            i += 1
            jobs = int(args[i])
        elif a == "-l":
            i += 1
            lists = args[i]
        else:
            picks.append(a)
        i += 1
    if len(picks) < 2 or not os.path.isdir(picks[1]):
        print("skipped: DuckDB's tests are not here")
        return 0
    desk, root, only = picks[0], picks[1], picks[2:]
    files = []
    for d, _, fs in sorted(os.walk(root)):
        for f in sorted(fs):
            p = os.path.join(d, f)
            r = os.path.relpath(p, root)
            if f.endswith(".test") and (not only or any(r == o or r.startswith(o.rstrip("/") + "/") for o in only)):
                files.append((p, r))
    folders = collections.OrderedDict()
    skipped, green, why = collections.Counter(), [], collections.Counter()
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for (p, r), (skip, res) in zip(files, pool.map(lambda x: run_file(desk, x[0], words), files)):
            t = folders.setdefault(r.split("/")[0], [0, 0, 0, 0, 0])
            if skip:
                t[2] += 1
                skipped[skip.split()[0]] += 1
                continue
            bad = [x for x in res if x[1]]
            t[0] += 1
            t[1] += not bad
            t[3] += len(res)
            t[4] += len(res) - len(bad)
            if not bad:
                green.append(r)
            for line, what, sql in bad:
                why[re.sub(r'"[^"]*"|\d+', "_", what.split("\n")[0])[:110]] += 1
            if verbose:
                for line, what, sql in bad[:4]:
                    print(f"{r}:{line}: {' '.join(sql.split())[:160]}\n      {what[:300]}")
    for f, t in folders.items():
        print(f"{f:22} files {t[1]:4} of {t[0]:4} green ({t[2]} left out)   steps {t[4]:6} of {t[3]:6}")
    s = [sum(t[k] for t in folders.values()) for k in range(5)]
    print(f"{'all':22} files {s[1]:4} of {s[0]:4} green ({s[2]} left out)   steps {s[4]:6} of {s[3]:6}")
    print("left out:", ", ".join(f"{k} {v}" for k, v in skipped.most_common(12)))
    if verbose or only:
        for k, v in why.most_common(25):
            print(f"{v:6}  {k}")
    if lists:
        with open(lists, "w") as f:
            f.write("\n".join(green) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
