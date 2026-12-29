#!/usr/bin/env python3
"""CSV and JSON of the table engine next to DuckDB: the same columns, types, rows and written bytes.

    PYTHONPATH=... tests/tables/text.py path/to/desk [seed]
"""
import gzip, json, os, random, subprocess, sys, tempfile, time

try:
    import duckdb
except ImportError:
    print('skipped: there is no duckdb module (PYTHONPATH says where it is)')
    sys.exit(0)

DESK = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
DIR = tempfile.mkdtemp(prefix='text-')
con = duckdb.connect()
con.execute("set threads=1")
con.execute("set timezone='UTC'")
bad = 0


def say(ok, name, more=''):
    global bad
    bad += not ok
    print(('ok   ' if ok else 'FAIL ') + name + ('' if ok else '  ' + more))


def sql(v):
    if isinstance(v, bool): return str(v).lower()
    if isinstance(v, (int, float)): return str(v)
    if isinstance(v, str): return "'" + v.replace("'", "''") + "'"
    if isinstance(v, list): return '[' + ', '.join(map(sql, v)) + ']'
    return '{' + ', '.join(f'{sql(k)}: {sql(x)}' for k, x in v.items()) + '}'


def arg(v):
    if isinstance(v, bool): return str(v).lower()
    if isinstance(v, list): return '[' + ','.join(map(arg, v)) + ']'
    if isinstance(v, dict): return '(' + ','.join(f'{k}={arg(x)}' for k, x in v.items()) + ')'
    return str(v)


def path(name, data):
    p = os.path.join(DIR, name)
    with open(p, 'wb') as f: f.write(data.encode() if isinstance(data, str) else data)
    return p


def source(p, o):
    return ('read_json' if '.json' in p or '.ndjson' in p else 'read_csv') + f"({sql(p)}{''.join(f', {k}={sql(v)}' for k, v in o.items())})"


def duck(p, o):
    try:
        t = con.execute('from ' + source(p, o))
        names = [x[0] for x in t.description]
        con.execute('create or replace temp table t as from ' + source(p, o))
        types = [x[1] for x in con.execute('describe t').fetchall()]
        return list(zip(names, types)), [list(r) for r in con.execute('select columns(*)::varchar from t').fetchall()]
    except duckdb.Error as e:
        return 'error: ' + str(e).split('\n')[0]


def run(*a):
    p = subprocess.run([DESK, *a], capture_output=True, timeout=60)
    if p.returncode not in (0, 1) or b'trap' in p.stderr: say(False, 'no crash', f'{a}: {p.returncode} {p.stderr[-300:]}')
    return p.returncode, p.stdout, p.stderr.decode('utf8', 'replace').strip()


def desk(p, o):
    a = [f'{k}={arg(v)}' for k, v in o.items()]
    code, out, err = run('sheets', p, *a)
    if code: return 'error: ' + err
    cols = []
    for l in out.decode().split('\n  ')[1:]:
        l = l.rstrip('\n')
        if l[0] != '"': cols.append(tuple(l.split(' ', 1))); continue
        i = 1
        while l[i] != '"' or l[i + 1:i + 2] == '"': i += 2 if l[i] == '"' else 1
        cols.append((l[1:i].replace('""', '"'), l[i + 2:]))
    code, out, err = run('dump', p, *a)
    if code: return 'error: ' + err
    return cols, [json.loads(x) for x in out.decode().split('\n') if x]


def same(data, o={}, ext='csv'):
    """None when both say the same, and otherwise what differs. What DuckDB refuses is not compared."""
    p = path('t.' + ext, data)
    a, b = duck(p, o), desk(p, o)
    if isinstance(a, str) or a == b: return None
    return f'{data[:200]!r} {o}\n     duckdb {str(a)[:300]}\n     desk   {str(b)[:300]}'


def group(name, cases, ext):
    diffs = [d for d in (same(x[0], x[1] if len(x) > 1 else {}, ext) for x in cases) if d]
    say(not diffs, f'{name}, {len(cases)} files', diffs[0] if diffs else '')


def csv_files():
    group('CSV: what a file looks like', [(x,) for x in [
        'a,b,c\n1,x,2020-01-02\n2,"y,z",\n', 'a;b\n1;1.5\n2;-3e2\n', 'a\tb\r\ntrue\t12:30:00\r\nfalse\t\r\n', '1,2\n3,4\n', "x|y\n1|'a|b'\n2|c\n", 'a,a,\n1,2,3\n', 'a\n1\n\n2\n',
        'd\n31.12.2020\n01.02.2021\n', 'd\n12/31/2020\n01/02/2021\n', 'd,e\n01/02/2020,1\n', '\ufeffa,b\n1,2\n', 'a\n"line\nbreak"\n"say ""hi"""\n', 'when\n2020-01-02 03:04:05\n2021-01-02 03:04:05.5\n',
        'when\n2020-01-02T03:04:05Z\n', '', '\n', 'a', 'a\n', 'a,b\n', '"a","b"\n"1","2"\n', 'a,b\r1,2\r', 'x\n9223372036854775807\n9223372036854775808\n', 'x\n1\n1.5\n', 'x\n1\nabc\n', 'x\n00123\n', 'x\n+5\n', 'x\n0x1F\n',
        'x\n1_000\n', 'x\nnan\ninf\n', 'x\nt\nf\n', 'x\nyes\nno\n', 'x\n1e400\n', 'id,Id,ID\n1,2,3\n', 'a, b\n1, 2\n', 'a b,c\n1,2\n', "a,b\n'x,y',2\n", 'name,2020\nx,1\n', 'a,b\n,\n,\n', 'a\\,b,c\n1,2\n',
        'a,b\n1,"x"\n2,"y\\"z"\n', 'x\n1:02:03\n', 'x\n2020-01-02\ninfinity\n', '#a,b\n1,2\n', 'é,ü\nä,ö\n']], 'csv')
    group('CSV: options', [
        ('1,2\n3,4\n', {'header': True}), ('a,b\n1,2\n', {'header': False}), ('a,b\n1,2\n', {'all_varchar': True}), ('a,b\n1,2\n', {'types': {'b': 'DOUBLE'}}), ('a,b\n1,2\n', {'types': ['VARCHAR']}),
        ('x,y\n1,2\n', {'columns': {'p': 'INTEGER', 'q': 'DECIMAL(5,2)'}, 'header': True}), ('a,b\n1,NA\n-,2\n', {'nullstr': ['NA', '-']}), ('a|b\n1.000,5|x\n', {'thousands': '.', 'decimal_separator': ','}),
        ('# note\na,b\n1,2 # more\n', {'comment': '#'}), ('a,b\n1,2\nx,3\n4\n5,6\n', {'types': {'a': 'BIGINT'}, 'ignore_errors': True}), ('a,b\n1,2\n3\n', {'null_padding': True}), ('A b,1x,select,É\n1,2,3,4\n', {'normalize_names': True}),
        ('a\n20200102\n', {'dateformat': '%Y%m%d'}), ('a\n02.01.2020 03:04\n', {'timestampformat': '%d.%m.%Y %H:%M'}), ('top\n\na,b\n1,2\n', {'skip': 2}), ('a,b\n1,2\n', {'names': ['x', 'y']}), ('1,2\n', {'names': ['x']}),
        ('a,b\n1,""\n', {'force_not_null': ['b']}), ('a,b\n1,""\n"",x\n', {'allow_quoted_nulls': False}), ('a::b\n1::2\n', {'delim': '::'}), ("a,b\n'x''y',2\n", {'quote': "'"}), ('a,b\n"x\\"y",2\n', {'escape': '\\'}),
        ('a,b\n1,2\n', {'auto_detect': False, 'columns': {'a': 'VARCHAR', 'b': 'VARCHAR'}}), ('a,b\n1,2\n', {'delim': ';'}), ('a\n1\nx\n', {'sample_size': -1}), ('a\ntrue\n1\n', {'types': {'a': 'VARCHAR'}}),
        ('a,b\n1,2,3\n4,5\n', {'strict_mode': False}), ('a,b\n1\n2,3\n', {'null_padding': True, 'types': {'b': 'DOUBLE'}}), ('a,b\n1,2\n', {'normalize_names': True, 'header': True})], 'csv')
    group('CSV: encodings', [('a,b\nä,1\n'.encode('utf-16-le'), {'encoding': 'utf-16'}), ('a,b\nä,1\n'.encode('latin-1'), {'encoding': 'latin-1'})], 'csv')
    group('CSV: packed', [(gzip.compress(b'a,b\n1,x\n'), {}), (gzip.compress(b'a,b\n1,x\n') + gzip.compress(b'2,y\n'), {})], 'csv.gz')


def random_csv(r):
    day = lambda f: f % {'y': r.randrange(1900, 2100), 'm': r.randrange(1, 13), 'd': r.randrange(1, 29)}
    form = r.choice(['%(y)04d-%(m)02d-%(d)02d', '%(d)02d/%(m)02d/%(y)04d'])  # a file with both of them is another story
    clock = lambda: '%02d:%02d:%02d' % (r.randrange(24), r.randrange(60), r.randrange(60))
    kinds = [lambda: str(r.choice([0, 1, -1, r.randrange(1000), r.randrange(-10**6, 10**12)])), lambda: str(r.randrange(-10**20, 10**21)), lambda: r.choice(['%.2f' % r.uniform(-100, 100), '1e5', '.5', '0', '12']),
        lambda: r.choice(['x', 'hello', 'a b', 'ünï', "it's", '0a', 'None']), lambda: day(form), lambda: day(form), lambda: day('%(y)04d-%(m)02d-%(d)02d ') + clock(), clock, lambda: r.choice(['true', 'false']), lambda: '']
    delim, q, nl = r.choice(',,;|\t'), r.choice('""\''), r.choice(['\n', '\n', '\r\n'])
    ks = [r.choice(kinds) for _ in range(r.randrange(1, 6))]
    if len(ks) == 1: ks = [kinds[r.randrange(9)]]  # lines without anything are a story of their own
    share = r.choice([0, 0, 0.3, 1])
    cell = lambda v: q + v.replace(q, q + q) + q if v and (q in v or delim in v or '\n' in v or r.random() < share) else v
    rows = [[r.choice(['a', 'b', 'c d', 'id', 'name', 'B']) for _ in ks]] if r.random() < 0.8 else []
    for _ in range(r.choice([1, 2, 3, 5, 12])): rows.append([k() for k in ks])
    if len(ks) > 1 and r.random() < 0.3: rows[-1][r.randrange(len(ks))] = r.choice(['two\nlines', f'a{delim}b'])
    return nl.join(delim.join(map(cell, x)) for x in rows) + nl


def random_json(r):
    texts = ['x', 'hello', '', 'ünï', 'a"b', '\\', 'line\nbreak', '😀', '1.5', 'true', 'null', '/']
    kinds = [lambda: r.choice([0, 1, -1, r.randrange(-1000, 1000), 10**15, 2**63, 2**64]), lambda: r.choice([1.5, -0.25, 1e20, 1e-7, 3.0, r.uniform(-1e3, 1e3)]), lambda: r.random() < .5, lambda: r.choice(texts),
        lambda: r.choice(['2020-01-02', '1999-12-31']), lambda: r.choice(['2020-01-02 03:04:05', '2021-01-02 03:04:05']), lambda: r.choice(['12:30', '12:30:01']), lambda: None]
    def shape(deep):
        x = r.random()
        if deep < 3 and x < .2: k = shape(deep + 1); return lambda: [k() for _ in range(r.randrange(4))] if r.random() < .9 else None
        if deep < 3 and x < .4: f = [(n, shape(deep + 1)) for n in r.sample(['a', 'b', 'c', 'x y', 'é', 'k"'], r.randrange(1, 4))]; return lambda: {n: k() for n, k in f if r.random() < .85}
        k = r.choice(kinds)
        return lambda: k() if r.random() < .9 else None
    top = [(n, shape(1)) for n in r.sample(['a', 'b', 'c', 'id', 'v 1', 'ä'], r.randrange(1, 5))]
    rows = [{n: k() for n, k in top if r.random() < .9} for _ in range(r.choice([1, 2, 3, 5, 12]))]
    way = r.randrange(4)
    if way == 0: return json.dumps(rows)
    if way == 1: return json.dumps(rows, indent=1, ensure_ascii=False)
    return '\n'.join(json.dumps(x, ensure_ascii=way == 2, separators=(',', ':') if way == 2 else None) for x in rows) + '\n'


def json_files():
    group('JSON: what a file looks like', [(x,) for x in [
        '{"a":1,"b":"x"}\n{"b":null,"c":[1.5,2]}\n', '[{"a":1},\n {"a":true}]', '{\n"a":{"x":1}\n}\n{"a":{"y":"2020-01-02"}}', '1\n2.5\nnull', '[1,2]\n[3]', '[1,2,3]', '', '[]', '{}', 'null', '"x"', '\ufeff{"a":1}',
        '{"a":"2020-01-02 03:04:05","b":"12:30","c":"00000000-0000-0000-0000-00000000abcd","d":"2020-01-02T03:04:05+02"}', '{"a":9223372036854775808}', '{"a":18446744073709551616}', '{"a":1}\n{"a":-1}', '{"a":-1}',
        '{"a":"\\ud83d\\ude00\\n\\u00e4"}', '{"a":1,"A":2}', '{"a":[],"b":{},"c":null,"d":[null]}', '{"a":[[1],[2.5,null]]}', '{"a":NaN,"b":-Infinity}', '{"a":[1,"x",{"b":1.50}]}', '{"":1}', '{"a":{"":1}}', '{"a":1e5,"b":1E400}',
        '{"a":"20-01-02"}', '{"a":"infinity"}', '\n\n{"a":1}\n\n\n{"a":2}', '{"a":1}\r\n{"a":2}\r\n', '{"a":"x\\u0000y"}', '\n'.join('{"m":{"k%d":%d,"j%d":1}}' % (i, i, i) for i in range(50)),
        '\n'.join(json.dumps({'m': {f'k{j}': j for j in range(i, i + 150)}}) for i in range(0, 300, 50))]], 'json')
    many = '\n'.join('{"m":{"k%d":1,"b":2}}' % i for i in range(20))
    group('JSON: options', [
        ('{"a":1}\n{"a":2}', {'records': False}), ('{"a":1,"b":2}\n{"b":"x"}', {'columns': {'b': 'VARCHAR', 'z': 'DATE'}}), ('{"a":{"b":[1, 2.50]}}', {'maximum_depth': 1}), ('{"a":{"b":[1, 2.50]}}', {'maximum_depth': 2}), ('{"a":1}', {'maximum_depth': 0}),
        ('{"a":1}\n{"a":}\n{"a":"x"}\n{"a":4}', {'columns': {'a': 'BIGINT'}, 'ignore_errors': True}), ('{"a":"02/01/2020"}', {'dateformat': '%d/%m/%Y'}), ('{"a":"02/01/2020 3:04"}', {'timestampformat': '%d/%m/%Y %H:%M'}), ('{"a":1}{"a":2}', {'format': 'unstructured'}),
        ('{"A":1}\n{"a":2}', {'case_insensitive_keys': True, 'columns': {'a': 'BIGINT'}}), ('{"a":{"x":1,"y":[{"z":"q"}]}}', {'columns': {'a': 'STRUCT(y STRUCT(z VARCHAR)[], x DECIMAL(4,1))'}}), ('[1,2]\n[3,4]', {'format': 'newline_delimited'}),
        (many, {'map_inference_threshold': 10}), (many, {'map_inference_threshold': -1}), (many, {'field_appearance_threshold': 0.01}), ('{"a":"5"}\n{"a":"7"}', {'convert_strings_to_integers': True}), ('{"a":1}\n{"a":2}', {'sample_size': 1}),
        ('{"a":1}\n{"a":2}', {'format': 'array'}), ('5\n6', {'columns': {'x': 'DOUBLE'}, 'records': False})], 'json')
    group('JSON: packed', [(gzip.compress(b'{"a":1}\n{"a":2}\n'), {})], 'json.gz')
    values = ['1', '0', '-1', '1.5', '2.5', '1e3', '300', '1e20', '-0', 'NaN', '9223372036854775808', '123456789012345678901234567890', '0.1234567890123456789', 'true', 'null', '"1"', '" 5 "', '"1.5"', '""', '"x"', '"t"', '"2020-01-02"', '"2020-1-2"',
        '"2020-01-02 03:04:05"', '"2020-01-02T03:04:05Z"', '"03:04:05.5"', '"infinity"', '"1e3"', '"00000000-0000-0000-0000-00000000abcd"', '"1 day 2 hours"', '[]', '[1]', '[1,2]', '["a",null]', '[[1],[2,3]]', '{}', '{"a":1}', '{"a":"x","b":2}', '{"b":[1,2],"a":null}', '{"1":2}', '[{"a":1},{}]']
    types = ['BIGINT', 'INTEGER', 'UTINYINT', 'HUGEINT', 'UBIGINT', 'DOUBLE', 'FLOAT', 'DECIMAL(5,1)', 'DECIMAL(38,0)', 'BOOLEAN', 'VARCHAR', 'JSON', 'DATE', 'TIME', 'TIMESTAMP', 'TIMESTAMPTZ', 'TIMESTAMP_NS', 'UUID', 'INTERVAL', 'BIGINT[]', 'VARCHAR[]', 'BIGINT[2]',
        'BIGINT[][]', 'STRUCT(a BIGINT)', 'STRUCT(a VARCHAR, b JSON)', 'MAP(VARCHAR, BIGINT)', 'MAP(INTEGER, VARCHAR)', 'STRUCT(a BIGINT)[]']
    skip = {'TIME': '"infinity"'}
    group(f'JSON: {len(values)} values as other types', [('\n'.join('{"v":%s}' % v for v in values if v != skip.get(t)), {'columns': {'v': t}, 'ignore_errors': True}) for t in types], 'json')


def written(name, sources, options, to):
    """Writes the same with both of them and compares the bytes."""
    diffs, n = [], 0
    for src, o in sources:
        for w in options:
            a, b = os.path.join(DIR, 'a.' + to), os.path.join(DIR, 'b.' + to)
            for x in (a, b):
                if os.path.exists(x): os.unlink(x)
            word = lambda v: '(' + ', '.join(v) + ')' if isinstance(v, list) else sql(v)
            try: con.execute(f"copy (from {source(src, o)}) to {sql(a)} (format {to}{''.join(f', {k} {word(v)}' for k, v in w.items())})")
            except duckdb.Error: continue
            code, _, err = run('convert', src, b, *[f'{k}={arg(v)}' for k, v in o.items()], *[f'to.{k}={arg(v)}' for k, v in w.items()])
            n += 1
            x, y = open(a, 'rb').read(), open(b, 'rb').read() if code == 0 else err.encode()
            if x != y:
                at = next((i for i, (p, q) in enumerate(zip(x, y)) if p != q), min(len(x), len(y)))
                diffs.append(f'{o} {w}\n     duckdb ...{x[max(0, at - 60):at + 60]!r}\n     desk   ...{y[max(0, at - 60):at + 60]!r}')
    say(not diffs, f'{name}, {n} files', diffs[0] if diffs else '')


def writers():
    table = path('w.csv', '''a,b,c,d,e,f,g,h
1,1.5,2020-01-02,2020-01-02 03:04:05.12,"x,y",true,12:13:14,2020-01-02T00:00:00Z
,1e30,1066-01-02,2020-01-02 03:04:05,"say ""hi""",false,12:13:14.5,2020-01-02T00:00:00+02
-5,nan,9999-12-31,1999-12-31 23:59:59.999999,"line
break",true,00:00:00,1900-01-02T00:00:00Z
7,-0.0,,,  blank  ,,,
8,inf,0044-01-01,,"NULL",,,
9,0.1,2020-01-01,2020-01-01 00:00:00,tab\tin,t,1:02:03,
10,123456789012345678,2020-01-01,2020-01-01 00:00:00,it's,t,1:02:03,
11,1e15,2020-01-01,2020-01-01 00:00:00,semi;colon|pipe #,t,1:02:03,
12,1e-7,2020-01-01,2020-01-01 00:00:00,back\\slash,t,1:02:03,
''')
    typed = []
    for i, (t, v) in enumerate({'DECIMAL(5,2)': ['1.5', '-0.01', 'null', '999.99'], 'DECIMAL(18,3)': ['1.5', '123456789012345.678'], 'DECIMAL(38,10)': ['1.5', 'null'], 'HUGEINT': ['1', '-170141183460469231731687303715884105727'], 'UBIGINT': ['18446744073709551615'],
            'FLOAT': ['1.1', '1e10', '1e-7', '16777217'], 'DOUBLE': ['1.1', '1e300', '1e21', '1e20', '123456789012345678', '-0.0', 'NaN', '1e-6', '5e-324'], 'BOOLEAN': ['true'], 'DATE': ['"2020-01-02"', '"infinity"', '"0044-01-02"'], 'TIME': ['"12:30:00.5"'],
            'TIMESTAMP': ['"2020-01-02 03:04:05.12"', '"-infinity"'], 'TIMESTAMPTZ': ['"2020-01-02 03:04:05.12+02"'], 'TIMESTAMP_NS': ['"2020-01-02 03:04:05.123456789"'], 'TIMESTAMP_S': ['"2020-01-02 03:04:05"'], 'UUID': ['"00000000-0000-0000-0000-00000000abcd"'],
            'BLOB': ['"abc\\"\\u0001"'], 'INTERVAL': ['"1 year 2 days 3 hours"'], 'VARCHAR': ['"a\\"b\\\\ \\n\\t\\u0001\\u007f/ü😀"', '1', '{"a": 1}', '""'], 'JSON': ['{"a": 1.50, "b": [1e2, "x\\/"]}', 'null', '"null"'], 'INTEGER[]': ['[1,null,2]', '[]', 'null'], 'DOUBLE[2]': ['[1,null]'],
            'STRUCT(a INTEGER, "b""c" DATE)': ['{"a":1}', '{"b\\"c":"2020-01-02"}', '{}', 'null'], 'MAP(VARCHAR, INTEGER)': ['{"a":1,"":2}', '{}'], 'MAP(DATE, TIMESTAMP)': ['{"2020-01-02":"2020-01-02 03:04:05"}'],
            'STRUCT(a JSON, b DECIMAL(5,1)[], c TIMESTAMP)[]': ['[{"a":{"x":[1.0]},"b":[1.55,2],"c":"2020-01-02 03:04:05"},null]']}.items()):
        typed.append((path(f'v{i}.json', '\n'.join('{"v":%s,"w x":1}' % x for x in v)), {'columns': {'v': t, 'w x': 'INTEGER'}}))
    forms = {'dateformat': '%d.%m.%Y', 'timestampformat': '%H:%M %d/%m/%y'}
    written('CSV is written', [(table, {'strict_mode': False})], [{}, {'header': False}, {'delim': ';'}, {'delim': '|'}, {'delim': '\t'}, {'quote': "'"}, {'escape': '\\'}, {'nullstr': 'NULL'}, {'force_quote': ['a', 'e']}, {'dateformat': '%d.%m.%Y'}, {'timestampformat': '%d.%m.%Y %H:%M'},
        {'dateformat': '%A, %d', 'timestampformat': '%x'}, {'delim': 'xy'}, {'quote': ''}, {'prefix': '<<', 'suffix': '>>', 'header': False}, {'sep': '|', 'quote': '"', 'escape': "'"}, {'delim': '1'}, {'header': True, 'delim': ' '}, {'delim': '-'}], 'csv')
    written('CSV is written, other types', typed, [{}, {'delim': '|', **forms}], 'csv')
    written('JSON is written', typed + [(table, {'strict_mode': False}), (path('empty.json', '[]'), {})], [{}, {'array': True}, forms], 'json')


def large():
    r = random.Random(SEED)
    words = ['alpha', 'be"ta', 'gam,ma', 'del\nta', 'epsilon and some more', '', 'ünï']
    n = 420_000
    rows = [(i, r.randrange(10**9), round(r.uniform(-1e4, 1e4), 2), r.choice(words), '20%02d-%02d-%02d' % (r.randrange(100), r.randrange(1, 13), r.randrange(1, 29))) for i in range(n)]
    q = lambda t: '"' + t.replace('"', '""') + '"' if t else ''
    c = 'id,n,x,w,d\n' + ''.join(f'{a},{b},{x},{q(w)},{d}\n' for a, b, x, w, d in rows)
    j = ''.join(f'{{"id":{a},"n":{b},"x":{x},"w":{json.dumps(w)},"d":"{d}"}}\n' for a, b, x, w, d in rows)
    for name, text in (('large.csv', c), ('large.ndjson', j)):
        p = path(name, text)
        path(name + '.gz', gzip.compress(text.encode(), 1))
        for q in ('', '.gz'):
            out = os.path.join(DIR, 'large.out.json')
            t = time.time()
            code, _, err = run('convert', p + q, out)
            t = time.time() - t
            a = con.execute(f"select count(*), sum(hash(t)) from {source(p, {'parallel': False} if name == 'large.csv' else {})} t".replace('sum(hash(t))', 'sum(hash(id, n, x, coalesce(w, \'\'), d))')).fetchone()
            b = con.execute(f"select count(*), sum(hash(id, n, x, coalesce(w, ''), d)) from read_json({sql(out)}) t").fetchone() if code == 0 else err
            say(a == b, f'{name + q}: {n} rows of {os.path.getsize(p + q) >> 20} MB', f'{a} {b}')
    # What does not fit far behind the sample is told with its place.
    p = path('late.csv', c + 'x7,1,1,a,2020-01-02\n')
    code, _, err = run('dump', p)
    line = c.count('\n') + 1
    say(code == 1 and f'line {line}' in err and 'x7' in err and 'id' in err and 'sample_size' in err, 'CSV: a late value that does not fit', err[-300:])
    p = path('late.ndjson', j + '{"id":"x7"}\n')
    code, _, err = run('dump', p)
    say(code == 1 and f'line {n + 1}' in err and 'x7' in err and 'sample_size' in err, 'JSON: a late value that does not fit', err[-300:])


def main():
    r = random.Random(SEED)
    csv_files()
    group('CSV: made up at random', [(random_csv(r),) for _ in range(300)], 'csv')
    json_files()
    group('JSON: made up at random', [(random_json(r),) for _ in range(300)], 'json')
    writers()
    large()
    say(True, 'all of it') if not bad else print(f'{bad} failed')


try: main()
finally: subprocess.run(['rm', '-rf', DIR])
sys.exit(1 if bad else 0)
