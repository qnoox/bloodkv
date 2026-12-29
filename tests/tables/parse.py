#!/usr/bin/env python3
"""The SQL parser against DuckDB.

    PYTHONPATH=... python3 tests/tables/parse.py path/to/desk

Gives the same texts to both. A query has to come back as the same text (DuckDB writes one through json_serialize_sql), any other
statement has to be taken, and what DuckDB refuses has to be refused with the same words and the same place.
"""
import random, re, subprocess, sys

try:
    import duckdb
except ImportError:
    print("skipped: there is no duckdb for Python (see PYTHONPATH)")
    sys.exit(0)

DESK = sys.argv[1] if len(sys.argv) > 1 else "build/desk"
bad = 0


def shape(texts, *more):
    r = subprocess.run([DESK, "shape", *more], input="\n;;\n".join(texts).encode(), capture_output=True, timeout=60)
    if r.returncode:
        print("FAIL it ended with", r.returncode, r.stderr.decode()[:300])
        sys.exit(1)
    return r.stdout.decode().split(";;\n")[: len(texts)]


def told(name, wrong, all):
    global bad
    for w in wrong[:8]:
        print("FAIL " + name + ":\n    " + "\n    ".join(x.replace("\n", "\n        ") for x in w))
    bad += len(wrong)
    print("ok" if not wrong else "FAIL", name, "(%d of %d)" % (all - len(wrong), all))


con = duckdb.connect()


def text_of(q):
    """What DuckDB makes of a query, as text, or None."""
    j = con.execute("SELECT json_serialize_sql($q::VARCHAR)", {"q": q}).fetchone()[0]
    try:
        return con.execute("SELECT json_deserialize_sql($q::JSON)", {"q": j}).fetchone()[0]
    except duckdb.Error:
        return None


def trouble(q):
    """What DuckDB says about a text that it cannot read, or None."""
    try:
        con.extract_statements(q)
    except duckdb.Error as e:
        return re.sub("^[A-Z][a-zA-Z ]* Error: ", "", str(e))


VALUES = """
1|1_000|.5|1.|1e3|1.5e-7|-5|- -5|+a|99999999999999999999|170141183460469231731687303715884105728|'it''s'|E'a\\nb\\x41'|$$a'b$$|$x$a$$b$x$|x'41FF'|NULL|true
a + b * c ^ d|a - b - c|2 ^ 3 ^ 2|2 ** 3|-a ^ 2|(-a) ^ 2|NOT a = b AND c|a OR b AND c OR d|a AND b AND c|a || b = c|a = b IS NULL|a + 1 IN (1, 2)|a NOT IN (SELECT 1)|a IN b|1 IS NULL::INT
a BETWEEN 1 AND 2 AND c|a NOT BETWEEN b + 1 AND c|a LIKE 'x'|a NOT LIKE 'x%' ESCAPE '!'|a ILIKE 'x'|a NOT ILIKE 'x'|a GLOB 'x*'|a SIMILAR TO 'x'|a NOT SIMILAR TO 'x'|a ~ 'x'|a !~ 'x'|a ~* 'x'|a ~~ 'x'|a !~~* 'x'|a ^@ 'x'
a IS DISTINCT FROM b + 1|a IS NOT DISTINCT FROM b|a ISNULL|a NOTNULL|a NOT NULL|a IS TRUE|a IS NOT FALSE|a IS UNKNOWN|a & b | c|a << 2 + 1|~a|@a|5!|a // b % c|a == b|a != b|a <> b
a::INT + 1|-1::INT|a::DECIMAL(10, 2)|a::INT[]|a::INT[3][]|a::VARCHAR(10)|CAST(a AS STRUCT(x INT, "y z" TEXT))|TRY_CAST(a AS MAP(TEXT, INT))|a::UNION(x INT, y TEXT)|a::ENUM('x', 'y')|a::TIMESTAMP WITH TIME ZONE|a::DOUBLE PRECISION|a::my.type|a::uhugeint|a::float4
DATE '2020-01-01'|TIMESTAMP '2020-01-01 10:00:00'|INTERVAL '1 day'|INTERVAL 1 DAY|INTERVAL (x + 1) MONTH|INTERVAL '3' HOURS|INTERVAL 1.5 YEAR|INTERVAL 2 WEEKS|d AT TIME ZONE 'UTC'|a COLLATE nocase|a COLLATE de.nocase
extract(year FROM d)|extract('month' FROM d)|extract(milliseconds FROM d)|substring(a FROM 2 FOR 3)|substring(a FROM 2)|substring(a, 2)|trim(a)|trim(BOTH FROM a)|trim(LEADING 'x' FROM a)|trim(TRAILING FROM a)|position('a' IN b)|overlay(a PLACING b FROM 2 FOR 1)
[1, 2]|[]|ARRAY[1, 2]|{'a': 1, b: 2, "c d": 3}|MAP {'a': 1, 'b': 2}|MAP {}|(1, 2)|ROW(1, 2)|ROW()|(a)|a[1]|a[1:2]|a[:]|a[1:]|a[:-1]|a[1:-:2]|a[1:5:2]|a.b.c|(a).b|(a.b).c|a[1].b|f(a).b|a['x']
[x + 1 FOR x IN l]|[x FOR x IN l IF x > 1]|[x + i FOR x, i IN l]|f(lambda x: x + 1)|list_apply(l, lambda x, i: x * i)|a -> 'b'|a ->> 'b' ->> 'c'|a -> 'b' = c
f()|f(a, b := 1)|f(b => 1)|s.f(a)|c.s.f(a)|a.f().g(1)|'x'.upper()|(a + 1).f()|[1].len()|count(*)|count()|COUNT(DISTINCT a)|count(* EXCLUDE (a))|sum(a ORDER BY b DESC NULLS LAST, c)|sum(a) FILTER (WHERE b)|sum(a) FILTER (b)|Lower('A')
mode() WITHIN GROUP (ORDER BY a)|percentile_cont(0.5) WITHIN GROUP (ORDER BY a DESC)|coalesce(a, b)|ifnull(a, b)|nullif(a, b)|if(a, b, c)|try(a)|grouping(a, b)|grouping_id(a)|exists(SELECT 1)|NOT EXISTS (FROM t)|date('2020-01-01')
row_number() OVER ()|sum(a) OVER (PARTITION BY b, c ORDER BY d)|first_value(a IGNORE NULLS) OVER (ORDER BY b)|lag(a RESPECT NULLS, 1) OVER (ORDER BY b)|sum(a) OVER (ORDER BY b ROWS 1 PRECEDING)|sum(DISTINCT a) FILTER (WHERE b) OVER (ORDER BY c)
sum(a) OVER (ORDER BY b RANGE BETWEEN INTERVAL 1 DAY PRECEDING AND UNBOUNDED FOLLOWING EXCLUDE CURRENT ROW)|sum(a) OVER (ORDER BY b GROUPS BETWEEN 1 FOLLOWING AND 2 FOLLOWING EXCLUDE TIES)
CASE WHEN a THEN b END|CASE a WHEN 1 THEN 'x' WHEN 2 THEN 'y' ELSE 'z' END|(SELECT 1)|((SELECT 1))|ARRAY(SELECT 1)|a = ANY (SELECT 1)|a > ALL (SELECT 1)|a = SOME (SELECT 1)|(SELECT 1) + 1|(SELECT 1 UNION SELECT 2)
*|* EXCLUDE a|* EXCLUDE (a)|* REPLACE (a + 1 AS a)|* RENAME (a AS b)|t.*|t.* EXCLUDE (a)|COLUMNS(*)|COLUMNS('a.*')|COLUMNS(t.*)|min(COLUMNS(* EXCLUDE (a)))|COLUMNS([a, b])|f(*COLUMNS(*))|COLUMNS(lambda c: c LIKE 'x%')|* LIKE 'a%'|* NOT ILIKE 'a%'
$1|?|$name|#1|"select"|"a b"|"A"|Abc|name|value|"value"|left(a, 1)|year(a)|date|timestamp|user|current_date|current_timestamp|"weird""name"|_a|"1a"
a AS b|a b|a "b c"|x: 42|a AS "select"|a AS 'b'|a year|a AS order
"""

QUERIES = """
FROM t
FROM t SELECT a
FROM t SELECT DISTINCT a WHERE b
SELECT a, b, FROM t,
SELECT DISTINCT a FROM t
SELECT DISTINCT ON (a, b) c FROM t ORDER BY d
SELECT ALL a FROM t
TABLE t
SELECT * FROM a.b.c AS x(y, z)
SELECT * FROM t x
SELECT * FROM x: t
SELECT * FROM 'a.csv'
SELECT * FROM 'a.csv' AS t
SELECT * FROM read_csv('a.csv', header := true) AS t(a)
SELECT * FROM range(3) WITH ORDINALITY
SELECT * FROM a, b, c
SELECT * FROM a JOIN b ON a.x = b.x
SELECT * FROM a INNER JOIN b USING (x, y)
SELECT * FROM a LEFT OUTER JOIN b ON true RIGHT JOIN c ON false FULL JOIN d ON d.a
SELECT * FROM a JOIN b JOIN c ON b.x = c.x ON a.x = b.x
SELECT * FROM a NATURAL JOIN b
SELECT * FROM a NATURAL LEFT JOIN b
SELECT * FROM (a POSITIONAL JOIN b)
SELECT * FROM a ASOF JOIN b ON a.x >= b.x
SELECT * FROM a ASOF LEFT JOIN b USING (k, x)
SELECT * FROM a SEMI JOIN b USING (x)
SELECT * FROM a JOIN BY (TYPE left) b USING (x)
SELECT * FROM a ANTI JOIN b ON a.x = b.x
SELECT * FROM a, LATERAL (SELECT a.x + 1)
SELECT * FROM (SELECT 1) AS t(a)
SELECT * FROM (SELECT 1)
SELECT * FROM (VALUES (1, 2), (3, 4)) t(a, b)
SELECT * FROM VALUES (1), (2) t(a)
VALUES (1, 2), (3, 4)
VALUES (1, 2,), (3, 4,)
SELECT * FROM (a JOIN b USING (x)) AS c
SELECT * FROM t AT (VERSION => 3)
SELECT * FROM t WHERE a GROUP BY b HAVING c QUALIFY d
SELECT a FROM t GROUP BY ALL
SELECT a FROM t GROUP BY a, (b, c)
SELECT a FROM t GROUP BY ROLLUP (a, b)
SELECT a FROM t GROUP BY CUBE (a, (b, c))
SELECT a FROM t GROUP BY GROUPING SETS ((a, b), a, ())
SELECT a FROM t ORDER BY a DESC NULLS FIRST, b ASC
SELECT a FROM t ORDER BY ALL
SELECT a FROM t ORDER BY ALL DESC
SELECT a FROM t LIMIT 10 OFFSET 5
SELECT a FROM t OFFSET 5 LIMIT 10
SELECT a FROM t OFFSET 5 ROWS
SELECT a FROM t LIMIT 10%
SELECT a FROM t LIMIT 10 PERCENT
SELECT a FROM t LIMIT 10 % 3
SELECT a FROM t LIMIT (SELECT 5)
SELECT a FROM t FETCH FIRST 5 ROWS ONLY
SELECT a FROM t FETCH NEXT ROW ONLY
SELECT a FROM t USING SAMPLE 10%
SELECT a FROM t USING SAMPLE 10 ROWS
SELECT a FROM t USING SAMPLE reservoir(10 ROWS) REPEATABLE (42)
SELECT a FROM t USING SAMPLE 10 PERCENT (bernoulli, 377)
SELECT a FROM t TABLESAMPLE 10%
SELECT a FROM t TABLESAMPLE system(10%)
SELECT 1 UNION SELECT 2
SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3
SELECT 1 UNION ALL BY NAME SELECT 2
SELECT 1 UNION SELECT 2 UNION ALL SELECT 3
SELECT 1 EXCEPT SELECT 2 INTERSECT SELECT 3
SELECT 1 EXCEPT ALL SELECT 2
SELECT 1 UNION DISTINCT SELECT 2 ORDER BY 1 LIMIT 1
(SELECT 1) UNION (SELECT 2 ORDER BY 1)
(SELECT 1 LIMIT 2) LIMIT 1
(SELECT 1) ORDER BY 1
((SELECT 1))
WITH a AS (SELECT 1) SELECT * FROM a
WITH a(x, y) AS (SELECT 1, 2), b AS MATERIALIZED (FROM a), c AS NOT MATERIALIZED (FROM b) FROM c
WITH RECURSIVE a(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM a WHERE n < 5) FROM a
WITH RECURSIVE a(n, m) USING KEY (n) AS (SELECT 1, 2 UNION SELECT n, m FROM a) FROM a
WITH a AS (WITH b AS (SELECT 1) FROM b) FROM a
SELECT * FROM (WITH a AS (SELECT 1) FROM a)
SELECT sum(a) OVER w FROM t WINDOW w AS (PARTITION BY b ORDER BY c)
SELECT sum(a) OVER (w ORDER BY c) FROM t WINDOW w AS (PARTITION BY b)
SELECT sum(a) OVER w FROM t WINDOW v AS (ORDER BY b), w AS (v ROWS 1 PRECEDING)
SELECT * FROM t PIVOT (sum(a) AS s, count(*) FOR b IN (1 AS x, 2) c IN ('q') GROUP BY d) AS p
SELECT * FROM t UNPIVOT (v FOR n IN (a, b AS x))
SELECT * FROM t UNPIVOT INCLUDE NULLS ((v, w) FOR n IN ((a, b) AS x, (c, d)))
PIVOT t ON a IN (1, 2) USING sum(b) GROUP BY c
UNPIVOT t ON a, b INTO NAME n VALUE v
SELECT (WITH a AS (SELECT 1) FROM a)
SELECT 'a'
 'b' /* a /* b */ c */ -- d
"""

OTHERS = """
INSERT INTO t VALUES (1, 'a'), (2, DEFAULT)
INSERT INTO s.t AS x (a, b) SELECT 1, 2
INSERT OR REPLACE INTO t BY NAME SELECT 1 AS a
INSERT OR IGNORE INTO t DEFAULT VALUES
INSERT INTO t VALUES (1) ON CONFLICT (a) WHERE b DO UPDATE SET c = excluded.c, d = 1 WHERE e RETURNING a, b AS c
INSERT INTO t VALUES (1) ON CONFLICT DO NOTHING
UPDATE t SET a = 1, b = DEFAULT FROM u WHERE t.x = u.x RETURNING *
UPDATE t SET (a, b) = (1, 2)
DELETE FROM t AS x USING u, v WHERE x.a = u.a RETURNING *
TRUNCATE TABLE t
WITH a AS (SELECT 1) INSERT INTO t FROM a
MERGE INTO t AS a USING u ON a.x = u.x WHEN MATCHED AND u.y THEN DELETE WHEN MATCHED THEN UPDATE SET a = 1 WHEN NOT MATCHED THEN INSERT (a, b) VALUES (1, 2)
MERGE INTO t USING u USING (x) WHEN MATCHED THEN UPDATE WHEN NOT MATCHED BY TARGET THEN INSERT BY NAME WHEN NOT MATCHED BY SOURCE THEN ERROR 'x' RETURNING merge_action, *
CREATE TABLE t (a INT PRIMARY KEY, b VARCHAR NOT NULL DEFAULT 'x' UNIQUE, c INT CHECK (c > 0), d INT GENERATED ALWAYS AS (a + 1) VIRTUAL, e AS (a), PRIMARY KEY (a, b), CHECK (a < c))
CREATE TABLE t (a INT REFERENCES u (b), FOREIGN KEY (a) REFERENCES v)
CREATE OR REPLACE TEMP TABLE t AS SELECT 1 AS a
CREATE TABLE IF NOT EXISTS a.b.t (x, y) AS FROM u WITH NO DATA
CREATE VIEW v (a, b) AS SELECT 1, 2
CREATE OR REPLACE TEMPORARY VIEW v AS FROM t
CREATE RECURSIVE VIEW v (n) AS SELECT 1 UNION ALL SELECT n + 1 FROM v WHERE n < 3
CREATE SCHEMA IF NOT EXISTS a.s
CREATE SEQUENCE s START WITH 5 INCREMENT BY -1 MINVALUE 1 MAXVALUE 10 CYCLE
CREATE TYPE m AS ENUM ('a', 'b')
CREATE TYPE m AS ENUM (SELECT 'a')
CREATE TYPE m AS STRUCT(a INT)
CREATE MACRO f(a, b := 2) AS a + b
CREATE OR REPLACE FUNCTION f(a) AS TABLE SELECT a
CREATE MACRO f(a) AS a, (a, b) AS a + b
CREATE UNIQUE INDEX i ON t (a, (lower(b)))
CREATE PERSISTENT SECRET s (TYPE s3, KEY_ID 'a', SECRET 'b')
DROP TABLE IF EXISTS a.t CASCADE
DROP VIEW v
DROP MACRO TABLE f
DROP TYPE m
DROP SCHEMA s CASCADE
DROP SEQUENCE s
DROP INDEX i
ALTER TABLE t ADD COLUMN IF NOT EXISTS a INT DEFAULT 1
ALTER TABLE t ADD COLUMN s.a INT
ALTER TABLE IF EXISTS t DROP COLUMN IF EXISTS a CASCADE
ALTER TABLE t RENAME COLUMN a TO b
ALTER TABLE t RENAME TO u
ALTER TABLE t ALTER COLUMN a SET DATA TYPE TEXT USING a::TEXT
ALTER TABLE t ALTER a TYPE INT
ALTER TABLE t ALTER a SET DEFAULT 1
ALTER TABLE t ALTER a DROP DEFAULT
ALTER TABLE t ALTER a SET NOT NULL
ALTER TABLE t ADD PRIMARY KEY (a)
ALTER VIEW v RENAME TO w
ATTACH 'x.db'
ATTACH OR REPLACE 'x.db' AS x (READ_ONLY, TYPE duckdb, BLOCK_SIZE 16384)
DETACH DATABASE IF EXISTS x
USE a.b
COPY t FROM 'x.csv'
COPY t (a, b) FROM 'x.csv' (HEADER, DELIMITER '|', NULLSTR ['', 'x'], FORCE_NOT_NULL (a, b))
COPY t TO 'x.csv' WITH CSV HEADER DELIMITER ',' QUOTE '"'
COPY (SELECT 1 AS a) TO 'x' (FORMAT parquet, PARTITION_BY (a, b), ORDER_BY (a DESC), OVERWRITE_OR_IGNORE true, KV_METADATA {'a': 1})
COPY FROM DATABASE a TO b (SCHEMA)
EXPORT DATABASE 'x' (FORMAT parquet)
IMPORT DATABASE 'x'
EXPLAIN SELECT 1
EXPLAIN ANALYZE SELECT 1
EXPLAIN (FORMAT json) SELECT 1
DESCRIBE t
DESCRIBE SELECT 1
SUMMARIZE t
SHOW TABLES
SHOW ALL TABLES
SHOW DATABASES
SHOW t
PRAGMA table_info('t')
PRAGMA threads = 4
PRAGMA database_list
SET threads TO 4
SET GLOBAL threads = 4
SET search_path = 'a,b'
SET VARIABLE x = [1, 2]
SET TIME ZONE 'UTC'
RESET threads
RESET VARIABLE x
BEGIN
BEGIN TRANSACTION READ ONLY
COMMIT
ROLLBACK
ABORT
CHECKPOINT
FORCE CHECKPOINT x
COMMENT ON TABLE t IS 'x'
COMMENT ON COLUMN a.t.c IS NULL
PREPARE p AS SELECT $1
EXECUTE p(1, 2)
EXECUTE p(a := 1)
DEALLOCATE PREPARE p
VACUUM
VACUUM ANALYZE t
ANALYZE
INSTALL x FROM 'y'
LOAD x
CALL f(1)
"""

WRONG = """
SELECT
SELECT a FROM
SELECT FROM t
SELECT a FROM t WHERE
SELECT a FROM t WHERE x = = 1
SELECT (1
SELECT 1)
SELECT a b c
SELECT 'abc
SELECT "abc
SELECT ""
SELECT a = b = c
SELECT 1 LIKE 2 LIKE 3
SELECT a AND b LIKE c LIKE d
SELECT NOT a LIKE b LIKE c
SELECT * FROM t LIMIT 1 LIMIT 2
SELECT * FROM a JOIN b
SELECT * FROM a CROSS JOIN b ON true
SELECT * FROM (t)
SELECT 1 ORDER BY 1 UNION SELECT 2
SELECT CASE END
SELECT CAST(a INT)
SELECT a::
SELECT [1, 2
SELECT {'a' 1}
SELECT f(,)
SELECT count(DISTINCT)
SELECT sum(a) OVER w
SELECT sum(a) OVER (ORDER BY b ROWS BETWEEN UNBOUNDED FOLLOWING AND CURRENT ROW)
SELECT * EXCLUDE (a, a) FROM t
SELECT x'4'
SELECT x'4g'
SELECT lag(a) IGNORE NULLS OVER ()
SELECT a < b AND a < b < c
SELECT foo(a) WITHIN GROUP (ORDER BY a)
FOO
FOO BAR
SELECT 1; SELECT
WITH a AS SELECT 1 SELECT 2
WITH a AS (SELECT 1), a AS (SELECT 2) FROM a
WITH a AS (SELECT 1)
WITH RECURSIVE a AS (SELECT 1 UNION ALL FROM a LIMIT 1) FROM a
VALUES (1, 2), (3)
VALUES
INSERT t VALUES (1)
INSERT INTO t
INSERT OR REPLACE INTO t VALUES (1) ON CONFLICT DO NOTHING
UPDATE t a = 1
UPDATE t SET a.b = 1
DELETE t
CREATE TABLE t
CREATE TABLE t ()
CREATE TABLE t (a)
CREATE TABLE t (a INT, A INT)
CREATE OR REPLACE TABLE IF NOT EXISTS t (a INT)
CREATE TABLE select (a INT)
CREATE TABLE t (PRIMARY KEY (a))
CREATE SEQUENCE s INCREMENT 0
CREATE SEQUENCE s MAXVALUE 5 START WITH 6
CREATE MACRO f(a, a) AS a
CREATE MACRO f(a := 1, b) AS a
CREATE TEMP INDEX i ON t (a)
CREATE INDEX i ON t
DROP t
DROP TABLE
DROP TABLE a, b
ALTER TABLE t
ALTER TABLE t DROP
COPY t
COPY t TO
SET a
PRAGMA
EXPLAIN
SELECT a
 FROM t
  WHERE b c d
"""


def lines(text):
    # A line that begins with a blank belongs to the one in front of it.
    all = []
    for l in text.strip("\n").split("\n"):
        if l[0] == " " and all:
            all[-1] += "\n" + l
        else:
            all.append(l)
    return all


def query_texts():
    q = []
    for l in VALUES.strip().split("\n"):
        row = l.split("|")
        # The signs that have a | themselves.
        while any(x == "" or x.endswith((" ", "'a ")) and i + 1 < len(row) for i, x in enumerate(row)):
            i = next(i for i, x in enumerate(row) if x == "" or x.endswith(" "))
            a = max(i - 1, 0) if row[i] == "" else i
            b = i + 2
            row[a:b] = ["|".join(row[a:b])]
        q += ["SELECT " + x for x in row]
    return q + lines(QUERIES)


# Read alike and written differently: DuckDB writes out all sets of a ROLLUP and a CUBE, and forgets the brackets of the last one. `user` is a function without brackets here.
OTHER_WORDS = {"SELECT user", "SELECT a FROM t GROUP BY ROLLUP (a, b)", "SELECT a FROM t GROUP BY CUBE (a, (b, c))", "(SELECT 1 LIMIT 2) LIMIT 1"}

q = query_texts()
wrong = []
for t, got in zip(q, shape(q)):
    want = text_of(t)
    if want is None or t in OTHER_WORDS:
        if (trouble(t) is None) == got.startswith("!"):
            wrong.append((t, "DuckDB: " + str(trouble(t)), "here:   " + got.strip()))
    elif got.strip() != want.strip():
        wrong.append((t, "DuckDB: " + want, "here:   " + got.strip()))
told("queries are read as DuckDB reads them", wrong, len(q))

texts = [x.strip() for x in shape(q)]
texts = [x for x in texts if not x.startswith("!")]
again = [x.strip() for x in shape(texts)]
told("what is written is read as the same", [(a, b) for a, b in zip(texts, again) if a != b], len(texts))

o = lines(OTHERS)
wrong = [(t, "DuckDB: " + str(trouble(t)), "here:   " + got.strip()) for t, got in zip(o, shape(o)) if got.startswith("!") or trouble(t)]
told("statements are taken", wrong, len(o))

w = lines(WRONG)
wrong = []
for t, got in zip(w, shape(w)):
    want = trouble(t)
    if want is None or got.strip() != ("! " + want).strip().replace("\n", "\\n"):
        wrong.append((t, "DuckDB: " + repr(want), "here:   " + got.strip()))
told("complaints have the same words and the same place", wrong, len(w))

# Laid out, each text still means the same.
nice = [x.rstrip("\n") for x in shape(q + o, "nice")]
wrong = [(a, b) for a, b, c, d in zip(q + o, nice, shape(q + o), shape(nice)) if c != d]
told("a text means the same when it is laid out", wrong, len(nice))
told("and stays as it is the second time", [(a, b) for a, b in zip(nice, shape(nice, "nice")) if a != b.rstrip("\n")], len(nice))

# Broken texts: both say no, or both say yes.
random.seed(5)
broken = []
for t in q + o:
    for _ in range(4):
        i = random.randrange(len(t))
        broken.append(random.choice([t[:i], t[:i] + t[i + 1 :], t[:i] + random.choice("()[],.;'\"=") + t[i:], t[:i] + " " + t[i:]]))
broken = [b for b in broken if "\n;;" not in b]
wrong = [(t, "DuckDB: " + str(trouble(t)), "here:   " + got.strip()) for t, got in zip(broken, shape(broken)) if (trouble(t) is None) == got.startswith("!")]
print("ok broken texts: the same yes or no for %d of %d" % (len(broken) - len(wrong), len(broken)))
if len(wrong) > len(broken) * 0.03:
    told("broken texts", wrong, len(broken))
elif "-v" in sys.argv:
    for x in wrong:
        print(*x, sep="\n    ")

sys.exit(1 if bad else 0)
