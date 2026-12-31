"""Shapes of SQL that can be nested as deep as one likes: a text for each depth, and what comes out."""
import random


def chain(n, sel, first="SELECT 1 AS x", last="SELECT * FROM a%d", how="AS"):
    """WITH a0 AS (...), a1 AS (... FROM a0), ..."""
    return "WITH a0 %s (%s)" % (how, first) + "".join(", a%d %s (%s)" % (k, how, sel.replace("{k}", str(k)).replace("{}", str(k - 1))) for k in range(1, n)) + " " + last % (n - 1)


def rep(a, m, z, n): return a * n + m + z * n


def each(n, f, by=", ", start=0): return by.join(f % ((k,) * f.count("%d")) for k in range(start, n))


def made(n, head, sel, last):
    """CREATE ... 0, and then each with the one before in it."""
    return head[0] + "".join(sel.replace("{k}", str(k)).replace("{}", str(k - 1)) for k in range(1, n)) + last % (n - 1)


T = " FROM range(3) t(i)"
THREE = lambda n: [[0], [1], [2]]

SHAPES = {
    # WITH
    "with": (lambda n: chain(n, "SELECT x + 1 AS x FROM a{}"), lambda n: [[n]]),
    "with materialized": (lambda n: chain(n, "SELECT x + 1 AS x FROM a{}", how="AS MATERIALIZED"), lambda n: [[n]]),
    "with not materialized": (lambda n: chain(n, "SELECT x + 1 AS x FROM a{}", how="AS NOT MATERIALIZED"), lambda n: [[n]]),
    "with star": (lambda n: chain(n, "SELECT * FROM a{}"), lambda n: [[1]]),
    "with columns": (lambda n: chain(n, "SELECT COLUMNS(*) + 1 FROM a{}"), lambda n: [[n]]),
    "with group": (lambda n: chain(n, "SELECT x + 1 AS x, count(*) AS c FROM a{} GROUP BY x HAVING count(*) > 0 ORDER BY x LIMIT 5", last="SELECT x FROM a%d"), lambda n: [[n]]),
    "with join": (lambda n: chain(n, "SELECT a.x + 1 AS x FROM a{} a JOIN a{} b USING (x)"), lambda n: [[n]]),
    "with union": (lambda n: chain(n, "SELECT x FROM a{} UNION SELECT x + 1 FROM a{} WHERE x < 0"), lambda n: [[1]]),
    "with where": (lambda n: chain(n, "SELECT x + 1 AS x FROM a{} WHERE x <> -{k}"), lambda n: [[n]]),
    "with distinct": (lambda n: chain(n, "SELECT DISTINCT x + 1 AS x FROM a{}"), lambda n: [[n]]),
    "with window": (lambda n: chain(n, "SELECT x + 1 AS x FROM a{} QUALIFY row_number() OVER (ORDER BY x) = 1"), lambda n: [[n]]),
    "with in row": (lambda n: chain(n, "SELECT {k} AS x"), lambda n: [[n - 1 or 1]]),
    "with pivot": (lambda n: chain(n, "SELECT * FROM (PIVOT (SELECT 1 AS x, 'x' AS k, 2 AS v) ON k USING sum(v))"), None),
    "recursive": (lambda n: rep("SELECT * FROM (WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM r WHERE x < 2) SELECT q.x FROM r, (", "SELECT 1 AS x", ") q WHERE r.x = 2)", n), lambda n: [[1]]),
    "recursive long": (lambda n: "WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM r WHERE x < %d) SELECT max(x) FROM r" % n, lambda n: [[n]]),
    "parts": (lambda n: chain(n, "SELECT x + 1 AS x FROM a{} WHERE x <> -1", "SELECT i AS x FROM range(150000) t(i)", "SELECT max(x) FROM a%d"), lambda n: [[149998 + n]]),
    # Joins and their like
    "join using": (lambda n: "SELECT count(*) FROM range(1) a(i)" + " JOIN range(1) b(i) USING (i)" * n, lambda n: [[1]]),
    "left join": (lambda n: "SELECT count(*) FROM range(2) a(i)" + " LEFT JOIN range(1) b(i) USING (i)" * n, lambda n: [[2]]),
    "join on": (lambda n: "SELECT count(*) FROM range(1) a0(i)" + each(n, " JOIN range(1) a%d(i) ON a%d.i = a0.i", "", 1), lambda n: [[1]]),
    "comma": (lambda n: "SELECT count(*) FROM " + each(n, "range(1) a%d(i)"), lambda n: [[1]]),
    "lateral": (lambda n: "SELECT max(a%d.i) FROM range(2) a0(i)" % (n - 1) + "".join(", LATERAL (SELECT a%d.i + 1) a%d(i)" % (k - 1, k) for k in range(1, n)), lambda n: [[n]]),
    "join in brackets": (lambda n: "SELECT count(*) FROM " + rep("(", "range(1) t(i)", " CROSS JOIN range(1))", n), lambda n: [[1]]),
    "join parts": (lambda n: "SELECT count(*) FROM range(150000) a(i)" + " LEFT JOIN range(3) b(i) USING (i)" * n, lambda n: [[150000]]),
    "union all": (lambda n: "SELECT 1" + " UNION ALL SELECT 1" * n, lambda n: [[1]] * (n + 1)),
    "union": (lambda n: "SELECT 1" + " UNION SELECT 1" * n, lambda n: [[1]]),
    "except": (lambda n: "SELECT 1" + " EXCEPT SELECT 2" * n, lambda n: [[1]]),
    "intersect": (lambda n: "SELECT 1" + " INTERSECT SELECT 1" * n, lambda n: [[1]]),
    "union in brackets": (lambda n: rep("(SELECT 1 UNION ", "SELECT 1", ")", n), lambda n: [[1]]),
    # Queries in queries
    "from select": (lambda n: rep("SELECT * FROM (", "SELECT 1", ")", n), lambda n: [[1]]),
    "from only": (lambda n: rep("FROM (", "FROM range(1)", ")", n), lambda n: [[0]]),
    "where in": (lambda n: "SELECT 1 " + rep("WHERE 1 IN (SELECT 1 ", "", ")", n), lambda n: [[1]]),
    "exists": (lambda n: "SELECT " + rep("EXISTS(SELECT ", "1", ")", n), lambda n: [[True]]),
    "scalar": (lambda n: "SELECT " + rep("(SELECT ", "1", ")", n), lambda n: [[1]]),
    "side by side": (lambda n: "SELECT i, " + each(n, "(SELECT max(j) FROM range(3) u(j) WHERE j <= i + %d)") + T, lambda n: [[i] + [min(2, i + k) for k in range(n)] for i in range(3)]),
    "exists side by side": (lambda n: "SELECT count(*)" + T + " WHERE " + each(n, "EXISTS(SELECT 1 FROM range(9999) u(j) WHERE j = i + %d)", " AND "), lambda n: [[3]]),
    "in side by side": (lambda n: "SELECT count(*)" + T + " WHERE " + each(n, "i IN (SELECT %d)", " OR "), lambda n: [[3]]),
    # Expressions
    "plus": (lambda n: "SELECT 0" + " + 1" * n, lambda n: [[n]]),
    "plus in parts": (lambda n: "SELECT max(i" + " + 1" * n + ") FROM range(300000) t(i)", lambda n: [[299999 + n]]),
    "not": (lambda n: "SELECT " + "NOT " * n + "true", lambda n: [[n % 2 == 0]]),
    "minus": (lambda n: "SELECT " + "- " * n + "1", lambda n: [[1 - n % 2 * 2]]),
    "concat": (lambda n: "SELECT ''" + " || 'a'" * n, lambda n: [["a" * n]]),
    "brackets": (lambda n: "SELECT " + rep("(", "1", ")", n), lambda n: [[1]]),
    "case": (lambda n: "SELECT " + rep("CASE WHEN i >= 0 THEN ", "i", " END", n) + T, THREE),
    "list": (lambda n: "SELECT len(" + rep("[", "1", "]", n) + ")", lambda n: [[1]]),
    "struct": (lambda n: "SELECT " + rep("{'a': ", "1", "}", n) + " IS NULL", lambda n: [[False]]),
    "calls": (lambda n: "SELECT " + rep("abs(", "i", ")", n) + T, THREE),
    "coalesce": (lambda n: "SELECT " + rep("coalesce(NULL, ", "i", ")", n) + T, THREE),
    "lambda": (lambda n: "SELECT len(" + rep("list_transform([1], x -> ", "1", ")", n) + ")", lambda n: [[1]]),
    "and": (lambda n: "SELECT count(*)" + T + " WHERE " + each(n, "i <> %d + 5", " AND "), lambda n: [[3]]),
    "or": (lambda n: "SELECT count(*)" + T + " WHERE " + each(n, "i = %d", " OR "), lambda n: [[3]]),
    "and or": (lambda n: "SELECT count(*)" + T + " WHERE " + rep("(i > 5 OR (i < 9 AND ", "true", "))", n), lambda n: [[3]]),
    "in list": (lambda n: "SELECT 1 IN (" + each(n, "%d") + ")", lambda n: [[True]]),
    "in columns": (lambda n: "SELECT count(*)" + T + " WHERE i IN (" + each(n, "i + %d") + ")", lambda n: [[3]]),
    "casts": (lambda n: "SELECT i" + "::INT::BIGINT" * (n // 2) + T, THREE),
    "cast": (lambda n: "SELECT " + rep("CAST(", "i", " AS INT)", n) + T, THREE),
    "arrow": (lambda n: "SELECT '{}'::JSON" + " -> 'a'" * n, lambda n: [[None]]),
    "slices": (lambda n: "SELECT len([1]" + "[1:1]" * n + ")", lambda n: [[1]]),
    "between": (lambda n: "SELECT " + rep("1 BETWEEN 0 AND (", "1", ")::INT", n), None),
    "type": (lambda n: "SELECT NULL::INT" + "[]" * n + " IS NULL", lambda n: [[True]]),
    "type of structs": (lambda n: "SELECT NULL::" + rep("STRUCT(a ", "INT", ")", n) + " IS NULL", lambda n: [[True]]),
    "values": (lambda n: "SELECT count(*) FROM (VALUES " + each(n, "(%d)") + ")", lambda n: [[n]]),
    "columns": (lambda n: "SELECT " + each(n, "sum(i) OVER (ORDER BY i + %d) + (SELECT %d)") + T, None),
    "statements": (lambda n: "SELECT 1; " * n, lambda n: [[1]]),
    "grouping sets": (lambda n: "SELECT count(*) FROM (SELECT 1 AS a) GROUP BY GROUPING SETS (" + ", ".join(["(a)"] * n) + ")", lambda n: [[1]] * n),
    # What is short, and becomes deep
    "macro in itself": (lambda n: "CREATE TEMP MACRO f(x) AS x + 1; SELECT " + rep("f(", "0", ")", n), lambda n: [[n]]),
    "macros": (lambda n: made(n, ["CREATE TEMP MACRO f0(x) AS x + 1; "], "CREATE TEMP MACRO f{k}(x) AS f{}(x) + 1; ", "SELECT f%d(0)"), lambda n: [[n]]),
    "long macros": (lambda n: "CREATE TEMP MACRO f(x) AS x" + " + 1" * 400 + "; SELECT " + rep("f(", "0", ")", n // 20), lambda n: [[n // 20 * 400]]),
    "table macros": (lambda n: made(n, ["CREATE TEMP MACRO t0() AS TABLE SELECT 1 AS x; "], "CREATE TEMP MACRO t{k}() AS TABLE SELECT x + 1 AS x FROM t{}(); ", "SELECT * FROM t%d()"), lambda n: [[n]]),
    "views": (lambda n: made(n, ["CREATE TEMP VIEW v0 AS SELECT 1 AS x; "], "CREATE TEMP VIEW v{k} AS SELECT x + 1 AS x FROM v{}; ", "SELECT * FROM v%d"), lambda n: [[n]]),
    "views with chains": (lambda n: made(8, ["CREATE TEMP VIEW v0 AS " + SHAPES["with"][0](n) + "; "], "CREATE TEMP VIEW v{k} AS SELECT x + 1 AS x FROM v{}; ", "SELECT * FROM v%d"), lambda n: [[n + 7]]),
    # Statements around a query
    "create table": (lambda n: "CREATE TEMP TABLE t AS " + SHAPES["with"][0](n) + "; SELECT * FROM t", lambda n: [[n]]),
    "insert": (lambda n: "CREATE TEMP TABLE t(x INT); INSERT INTO t " + SHAPES["with"][0](n) + "; SELECT * FROM t", lambda n: [[n]]),
    "update": (lambda n: "CREATE TEMP TABLE t(x INT); INSERT INTO t VALUES (1); UPDATE t SET x = x" + " + 1" * n + " WHERE x IN (" + chain(n, "SELECT x FROM a{}") + "); SELECT * FROM t", lambda n: [[n + 1]]),
    "explain": (lambda n: "EXPLAIN " + SHAPES["with"][0](n), None),
}

# Each step doubles what the one before has.
DOUBLING = {
    "conditions": chain(28, "SELECT x + x AS x FROM a{}", "SELECT i AS x" + T, "SELECT * FROM a%d WHERE x > 0"),
    "macros": made(25, ["CREATE TEMP MACRO f0(x) AS x + x; "], "CREATE TEMP MACRO f{k}(x) AS f{}(x) + f{}(x); ", "SELECT f%d(1)"),
    "macros in macros": made(40, ["CREATE TEMP MACRO f0(x) AS x + 1; "], "CREATE TEMP MACRO f{k}(x) AS f{}(f{}(x)); ", "SELECT f%d(i)" + T),
    "views": made(22, ["CREATE TEMP VIEW v0 AS SELECT 1 AS x; "], "CREATE TEMP VIEW v{k} AS SELECT a.x FROM v{} a JOIN v{} b USING (x); ", "SELECT count(*) FROM v%d"),
}


def mix(r):
    """A query of many shapes in each other, by chance."""
    def x(n):
        if n <= 0: return r.choice(["1", "i", "NULL", "2.5", "(SELECT max(j) FROM range(3) u(j) WHERE j <= i)"])
        m = r.choice([1, 1, 2, r.randint(1, 60)])
        a, z = r.choice([("(", ")"), ("-(", ")"), ("abs(", ")"), ("(1 + ", ")"), ("coalesce(NULL, ", ")"), ("CASE WHEN i > 0 THEN ", " END"), ("CAST(", " AS INT)"), ("len([", "])"), ("(SELECT ", ")"), ("greatest(i, ", ", 1)"), ("(i IN (", "))::INT"), ("list_sum(list_transform([1], y -> y + ", "))"), ("(NOT ", " IS NULL)::INT")])
        return rep(a, x(n - m), z, m)
    def q(n):
        k = r.randint(0, 9)
        if n <= 0 or k == 0: return "SELECT %s AS i%s" % (x(r.randint(0, 80)), T)
        m = r.choice([1, 2, r.randint(1, 60)])
        if k == 1: return "WITH a0 AS (%s)" % q(n - m) + "".join(", a%d AS (SELECT i + 1 AS i FROM a%d WHERE i <> %d)" % (j, j - 1, j) for j in range(1, m)) + " SELECT * FROM a%d" % (m - 1)
        if k == 2: return rep("SELECT i FROM (", q(n - m), ") t WHERE i > -5", m)
        if k == 3: return "SELECT t.i FROM (%s) t" % q(n - m) + "".join(" %sJOIN range(4) j%d(i) USING (i)" % (r.choice(["", "LEFT "]), j) for j in range(m))
        if k == 4: return "SELECT i FROM (%s) t" % q(n - m) + r.choice([" UNION ALL", " EXCEPT", " UNION", " INTERSECT"]) * 1 + " SELECT 1" + " UNION ALL SELECT 2" * m
        if k == 5: return "SELECT %s AS i FROM (%s) t" % (x(r.randint(0, 40)), q(n - m))
        if k == 6: return "SELECT max(i) AS i FROM (%s) t GROUP BY i + 1 HAVING max(%s) > 0" % (q(n - m), x(r.randint(0, 9)))
        if k == 7: return "SELECT i FROM (%s) t WHERE i IN (%s)" % (q(n - m), q(n // 3))
        if k == 8: return "SELECT DISTINCT i FROM (%s) t WHERE EXISTS (SELECT 1 FROM range(3) u(j) WHERE j = t.i) ORDER BY i LIMIT 7" % q(n - m)
        return "SELECT sum(i) OVER (ORDER BY i) AS i FROM (%s) t" % q(n - m)
    return r.choice(["", "", "", "EXPLAIN "]) + q(r.choice([2, 8, 30, 90, 300]))
