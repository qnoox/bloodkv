#!/usr/bin/env python3
"""Calls every function, operator and cast with the most awkward values there are: python3 sqltraps.py path/to/desk [seconds=20] [seed=1]

A question may fail, but it may never end the program, and none may take long. What the functions are called and take comes from the real DuckDB;
without it there is nothing to do."""
import os
import random
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sqlkit

LOW, HIGH = -(1 << 63), (1 << 63) - 1
VALUES = {
    "int": ["0", "1", "-1", "2147483647", "(-2147483648)::int", "7", "100", "NULL::int"],
    "big": [f"{HIGH}::bigint", f"({LOW + 1} - 1)::bigint", f"{LOW + 1}::bigint", "0::bigint", "-1::bigint", "NULL::bigint", "1000000::bigint"],
    "huge": ["170141183460469231731687303715884105727::hugeint", "(-170141183460469231731687303715884105728)::hugeint", "0::hugeint", "-1::hugeint"],
    "unsigned": ["255::utinyint", "18446744073709551615::ubigint", "0::ubigint", "340282366920938463463374607431768211455::uhugeint"],
    "real": ["0.0::double", "'nan'::double", "'inf'::double", "'-inf'::double", "1e308::double", "-1e308::double", "5e-324::double", "0.5::double", "-0.0::double", "3.4e38::float"],
    "dec": ["99999999999999999999999999999999999999::decimal(38,0)", "0.00000000000000000000000000000000000001::decimal(38,38)", "-12.345", "0.5", "9.99::decimal(3,2)"],
    "text": ["''", "'a'", "'é😀x'", "'%'", "'\\'", "'2020-01-01'", "'[1,2'", "'{\"a\": [1, null]}'", "'$.a'", "'9223372036854775808'", "NULL::varchar", "repeat('ab', 1000)", "'day'", "'%Y-%m-%d'", "'(a|b)*c'", "'i'"],
    "blob": ["''::blob", "'\\xFF\\x00'::blob", "'abc'::blob"],
    "bit": ["'0'::bit", "'10101'::bit", "repeat('1', 200)::bit"],
    "bool": ["true", "false", "NULL::boolean"],
    "date": ["'5881580-07-10'::date", "'5877642-06-25 (BC)'::date", "'infinity'::date", "'-infinity'::date", "'2024-02-29'::date", "'0001-01-01 (BC)'::date", "NULL::date"],
    "stamp": ["'294247-01-10 04:00:54.775806'::timestamp", "'290309-12-22 (BC) 00:00:00'::timestamp", "make_timestamp(-9223372036854775806)", "'infinity'::timestamp", "'-infinity'::timestamp", "'2024-02-29 12:34:56.789'::timestamp", "'2024-01-01 00:00:00+00'::timestamptz", "make_timestamp_ns(9223372036854775806)", "'1969-12-31 23:59:59.999999'::timestamp"],
    "time": ["'00:00:00'::time", "'24:00:00'::time", "'23:59:59.999999'::time", "'00:00:00+15:59:59'::timetz"],
    "span": ["interval 0 day", "interval 1 month", "interval '-2147483648' month", "interval 2147483647 day", "to_microseconds(9223372036854775807)", "interval '-1' microsecond", "interval 106751991 day", "interval '1 year 2 days 3 seconds'"],
    "list": ["[]", "[1, NULL, 3]", "['a', '', NULL]", "[[1], [], NULL]", "NULL::int[]", "[1.5::double, 'nan'::double]", f"[{HIGH}, {LOW + 1}]", "range(3000)", "['294247-01-10'::date, '290309-12-22 (BC)'::date]", "[1, 2, 3]::int[3]"],
    "map": ["map()", "map([1, 2], ['a', NULL])", "map {'k': 1}"],
    "struct": ["{'a': 1, 'b': NULL}", "row(1, 'x')", "union_value(k := 1)"],
    "enum": ["'b'::mood"],
    "uuid": ["'ffffffff-ffff-ffff-ffff-ffffffffffff'::uuid", "'00000000-0000-0000-0000-000000000000'::uuid"],
    "json": ["'[1, {\"a\": null}]'::json", "'null'::json", "'\"x\"'::json"],
    "lambda": ["lambda x: x", "lambda x: x > 1", "lambda x, y: x", "lambda x: [x]"],
}
KIND = [("LAMBDA", "lambda"), ("STRUCT", "struct"), ("MAP", "map"), ("[]", "list"), ("ARRAY", "list"), ("LIST", "list"), ("BOOLEAN", "bool"), ("HUGEINT", "huge"), ("INTERVAL", "span"), ("TIMESTAMP", "stamp"), ("TIME", "time"), ("DATE", "date"),
        ("BIGINT", "big"), ("INT", "int"), ("DOUBLE", "real"), ("FLOAT", "real"), ("DECIMAL", "dec"), ("VARCHAR", "text"), ("BLOB", "blob"), ("BIT", "bit"), ("UUID", "uuid"), ("JSON", "json"), ("ENUM", "enum")]
TYPES = ["tinyint", "smallint", "int", "bigint", "hugeint", "utinyint", "ubigint", "uhugeint", "float", "double", "decimal(4,1)", "decimal(38,10)", "varchar", "blob", "bit", "date", "timestamp", "timestamptz", "timestamp_s",
         "timestamp_ns", "time", "timetz", "interval", "boolean", "uuid", "json", "int[]", "varchar[]", "int[3]", "map(int, varchar)", "mood", "struct(a int)", "double[][]"]
OPS = ["+", "-", "*", "/", "//", "%", "**", "<<", ">>", "&", "|", "||", "=", "<", "<=", "is distinct from", "->", "->>", "like", "ilike", "~", "glob", "similar to", "at time zone", "^@", "in", "<@", "&&"]
LEFT_OUT = re.compile(r"^(sleep.*|getvariable|nextval|currval|setseed|random|.*_ms$|pg_.*|getenv|read_.*|write_.*|add_parquet_key|variant.*|parse_duckdb.*|remap.*|.*geom.*|st_.*|enable_.*|error|create_sort_key|current_.*|txid_.*|in_search_path|query.*|.*__internal.*)$")


def picks(what, dice):
    for word, kind in KIND:
        if word in what:
            return dice.choice(VALUES[kind])
    return dice.choice(VALUES[dice.choice(list(VALUES)[:-1])])


def questions(dice, calls):
    """One question after the other, without an end."""
    every = [v for k, vs in VALUES.items() if k != "lambda" for v in vs]
    while True:
        for name, kind, args, more in calls:
            n = len(args) + (dice.randrange(3) if more else 0)
            v = [picks(args[i] if i < len(args) else more, dice) if dice.random() < 0.9 else dice.choice(every) for i in range(n)]
            call = f'"{name}"({", ".join(v)})'
            yield f"select {call}" if kind == "scalar" else f"select {call} from range({dice.choice([0, 1, 5, 3000])}) t(i)" + (" group by i % 3" if dice.random() < 0.3 else "")
            if dice.random() < 0.3:
                yield f"select {dice.choice(every)}::{dice.choice(TYPES)}"
                yield f"select try_cast({dice.choice(every)}::varchar as {dice.choice(TYPES)})"
            if dice.random() < 0.4:
                yield f"select {dice.choice(every)} {dice.choice(OPS)} {dice.choice(every)}"


def main():
    desk, limit = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 20
    dice = random.Random(int(sys.argv[3]) if len(sys.argv) > 3 else 1)
    try:
        import duckdb
    except ImportError:
        print("left out: awkward values, the real DuckDB is not installed")
        return 0
    calls = [(n, k, a, m or "") for n, k, a, m in duckdb.sql("select distinct function_name, function_type, parameter_types, varargs from duckdb_functions() where function_type in ('scalar', 'aggregate') and regexp_matches(function_name, '^[a-z]') order by all").fetchall()
             if not LEFT_OUT.match(n)]
    dice.shuffle(calls)
    source, end, asked, bad = questions(dice, calls), time.time() + limit, 0, []
    while time.time() < end and len(bad) < 40:
        batch = [next(source) for _ in range(400)]
        while batch and time.time() < end + 5:
            answers, how = sqlkit.ours(desk, ["create type mood as enum ('a', 'b')"] + batch, 8)
            done = next((i for i, a in enumerate(answers[1:]) if a is None), len(batch))
            asked += done
            if done == len(batch):
                break
            bad.append((batch[done], how))
            batch = batch[done + 1:]
    print(f"{'ok' if not bad else 'FAIL'} {asked} awkward questions, none of which may end the program")
    for q, how in bad:
        print(f"  {'takes too long' if how == 'too long' else f'ended the program ({how})'}: {q[:300]}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
