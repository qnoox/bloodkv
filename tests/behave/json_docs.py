"""JSON documents. Replies are those RedisJSON gives; a random run compares with a model in Python."""
import json, random
from rig import *


def j(x):
    return json.dumps(x, separators=(",", ":"))


def test_set_and_get(r):
    eq(r.call("JSON.SET", "d", "$", '{"a":1,"b":[1,2.5,"x",null,true],"c":{"d":"e"}}'), "OK")
    eq(r.call("JSON.GET", "d"), b'{"a":1,"b":[1,2.5,"x",null,true],"c":{"d":"e"}}')
    eq(r.call("JSON.GET", "d", "$.a"), b"[1]")
    eq(r.call("JSON.GET", "d", ".a"), b"1")
    eq(r.call("JSON.GET", "d", "a"), b"1")
    eq(r.call("JSON.GET", "d", "$.nope"), b"[]")
    fails(r.call("JSON.GET", "d", ".nope"), "ERR Path '$.nope' does not exist")
    eq(json.loads(r.call("JSON.GET", "d", "$.a", "$.c")), {"$.a": [1], "$.c": [{"d": "e"}]})
    eq(json.loads(r.call("JSON.GET", "d", ".a", ".c.d")), {".a": 1, ".c.d": "e"})
    eq(r.call("JSON.GET", "none"), None)
    eq(r.call("TYPE", "d"), "ReJSON-RL")
    eq(r.call("JSON.SET", "d", "$.c.f", "7"), "OK")
    eq(r.call("JSON.GET", "d", "$.c"), b'[{"d":"e","f":7}]')
    eq(r.call("JSON.SET", "d", "$.x.y", "7"), None)
    eq(r.call("JSON.SET", "d", "$.a", "2", "NX"), None)
    eq(r.call("JSON.SET", "d", "$.new", "2", "XX"), None)
    eq(r.call("JSON.SET", "d", "$.b[*]", "0", "XX"), "OK")
    eq(r.call("JSON.GET", "d", "$.b"), b"[[0,0,0,0,0]]")
    fails(r.call("JSON.SET", "fresh", "$.a", "1"), "ERR new objects must be created at the root")
    r.call("SET", "s", "x")
    fails(r.call("JSON.GET", "s"), "WRONGTYPE")
    fails(r.call("GET", "d"), "WRONGTYPE")


def test_layout(r):
    r.call("JSON.SET", "d", "$", '{"a":[1,2],"b":{},"c":[]}')
    eq(r.call("JSON.GET", "d", "INDENT", "  ", "NEWLINE", "\n", "SPACE", " ").decode(), json.dumps({"a": [1, 2], "b": {}, "c": []}, indent=2))


def test_what_is_not_json(r):
    for bad in ["", "{", "[1,]", "{a:1}", '{"a" 1}', "nul", "01", "1.", "-", '"abc', '"\\x"', "[1 2]", "1 2", "+1", ".5", "1e", '"\\ud800"', "'a'", '"a\nb"', "1e999", "\x00"]:
        fails(r.call("JSON.SET", "d", "$", bad), "ERR")
    fails(r.call("JSON.SET", "d", "$", b'"\xff"'), "ERR")
    fails(r.call("JSON.SET", "d", "$", "[" * 5000 + "]" * 5000), "ERR recursion limit")
    eq(r.call("EXISTS", "d"), 0)


def test_numbers_and_text_survive(r):
    for x in [0, -1, 2**63 - 1, -2**63, 1.5, 1e300, 1e-7, 0.1, 123456789.125, "", "é漢😀", 'q"\\/\b\f\n\r\t\x01']:
        r.call("JSON.SET", "d", "$", json.dumps(x))
        eq(json.loads(r.call("JSON.GET", "d")), x)
        r.call("JSON.SET", "d", "$", json.dumps(x, ensure_ascii=False))
        eq(json.loads(r.call("JSON.GET", "d")), x)
    r.call("JSON.SET", "d", "$", "3.0")
    eq(r.call("JSON.GET", "d"), b"3.0")
    eq(r.call("JSON.TYPE", "d"), b"number")


STORE = {"store": {"book": [
    {"category": "reference", "author": "Nigel Rees", "title": "Sayings of the Century", "price": 8.95},
    {"category": "fiction", "author": "Evelyn Waugh", "title": "Sword of Honour", "price": 12.99},
    {"category": "fiction", "author": "Herman Melville", "title": "Moby Dick", "isbn": "0-553-21311-3", "price": 8.99},
    {"category": "fiction", "author": "J. R. R. Tolkien", "title": "The Lord of the Rings", "isbn": "0-395-19395-8", "price": 22.99}],
    "bicycle": {"color": "red", "price": 19.95}}, "expensive": 10}


def test_paths(r):
    r.call("JSON.SET", "d", "$", json.dumps(STORE))
    book = STORE["store"]["book"]
    def get(p):
        x = r.call("JSON.GET", "d", p)
        return x if isinstance(x, Err) else json.loads(x)
    eq(get("$.store.book[*].author"), [b["author"] for b in book])
    eq(get("$..author"), [b["author"] for b in book])
    eq(get("$.store.*"), [book, STORE["store"]["bicycle"]])
    eq(sorted(get("$.store..price")), sorted([b["price"] for b in book] + [19.95]))
    eq(get("$..book[2]"), [book[2]])
    eq(get("$..book[-1]"), [book[3]])
    eq(get("$..book[0,1]"), book[:2])
    eq(get("$..book[:2]"), book[:2])
    eq(get("$..book[1:3]"), book[1:3])
    eq(get("$..book[-2:]"), book[-2:])
    eq(get("$..book[::2]"), book[::2])
    eq(get("$..book[?(@.isbn)]"), [b for b in book if "isbn" in b])
    eq(get("$..book[?(@.price < 10)]"), [b for b in book if b["price"] < 10])
    eq(get("$..book[?(@.price<$.expensive)].title"), [b["title"] for b in book if b["price"] < 10])
    eq(get('$..book[?(@.category=="fiction" && @.price<20)].title'), ["Sword of Honour", "Moby Dick"])
    eq(get("$..book[?(@.category=='reference' || (@.price>20))].title"), ["Sayings of the Century", "The Lord of the Rings"])
    eq(get("$..book[?(!(@.isbn))].title"), ["Sayings of the Century", "Sword of Honour"])
    eq(get('$["store"]["bicycle"]["color","price"]'), ["red", 19.95])
    eq(get("$['store']['bicycle']['color']"), ["red"])
    eq(get('["store"].bicycle.color'), "red")
    eq(get("store.book[1].title"), "Sword of Honour")
    for bad in ["$.", "$[", "$[abc]", "$.a[", "$x", "$[1", "$[?(@.a==)]", "$[?@.a", "$[::0]", "$..", ""]:
        fails(get(bad), "ERR")
    fails(get("$" + "[?(" * 3000), "ERR")


def test_change_in_place(r):
    r.call("JSON.SET", "d", "$", '{"n":1,"f":1.5,"s":"ab","a":[1,2,3],"b":true,"in":{"n":10,"a":["x"]},"z":null}')
    eq(r.call("JSON.NUMINCRBY", "d", "$.n", 2), b"[3]")
    eq(r.call("JSON.NUMINCRBY", "d", ".n", 2), b"5")
    eq(r.call("JSON.NUMINCRBY", "d", "$..n", 1), b"[6,11]")
    eq(r.call("JSON.NUMINCRBY", "d", "$.s", 1), b"[null]")
    fails(r.call("JSON.NUMINCRBY", "d", ".s", 1), "WRONGTYPE")
    eq(r.call("JSON.NUMMULTBY", "d", "$.f", 2), b"[3.0]")
    eq(r.call("JSON.NUMINCRBY", "d", "$.f", "0.25"), b"[3.25]")
    fails(r.call("JSON.NUMMULTBY", "d", "$.f", "1e308\n1"), "ERR")
    eq(r.call("JSON.STRAPPEND", "d", "$.s", '"cd"'), [4])
    eq(r.call("JSON.STRLEN", "d", "$.s"), [4])
    eq(r.call("JSON.STRLEN", "d", ".s"), 4)
    eq(r.call("JSON.ARRAPPEND", "d", "$..a", '"y"', "[1]"), [5, 3])
    eq(r.call("JSON.ARRLEN", "d", "$..a"), [5, 3])
    eq(r.call("JSON.ARRINSERT", "d", "$.a", 1, "9", "8"), [7])
    eq(r.call("JSON.ARRINSERT", "d", "$.a", -1, "7"), [8])
    eq(r.call("JSON.GET", "d", ".a"), b'[1,9,8,2,3,"y",7,[1]]')
    fails(r.call("JSON.ARRINSERT", "d", "$.a", 99, "9"), "ERR index out of bounds")
    eq(r.call("JSON.ARRINDEX", "d", "$.a", "3"), [4])
    eq(r.call("JSON.ARRINDEX", "d", "$.a", "[1]"), [7])
    eq(r.call("JSON.ARRINDEX", "d", "$.a", "3", 5), [-1])
    eq(r.call("JSON.ARRINDEX", "d", "$.a", "3", 0, 4), [-1])
    eq(r.call("JSON.ARRPOP", "d", "$.a"), [b"[1]"])
    eq(r.call("JSON.ARRPOP", "d", "$.a", 0), [b"1"])
    eq(r.call("JSON.ARRPOP", "d", ".a", -2), b'"y"')
    eq(r.call("JSON.ARRTRIM", "d", "$.a", 1, 2), [2])
    eq(r.call("JSON.GET", "d", ".a"), b"[8,2]")
    eq(r.call("JSON.TOGGLE", "d", "$.b"), [0])
    eq(r.call("JSON.TOGGLE", "d", ".b"), b"true")
    eq(r.call("JSON.OBJKEYS", "d", "$.in"), [[b"n", b"a"]])
    eq(r.call("JSON.OBJLEN", "d", "."), 7)
    eq(r.call("JSON.TYPE", "d", "$.*"), [b"integer", b"number", b"string", b"array", b"boolean", b"object", b"null"])
    eq(r.call("JSON.TYPE", "d", ".n"), b"integer")
    eq(r.call("JSON.TYPE", "d", ".q"), None)
    eq(r.call("JSON.CLEAR", "d", "$.*"), 4)
    eq(r.call("JSON.GET", "d"), b'{"n":0,"f":0,"s":"abcd","a":[],"b":true,"in":{},"z":null}')
    fails(r.call("JSON.ARRAPPEND", "none", "$.a", "1"), "ERR could not perform this operation on a key that doesn't exist")
    fails(r.call("JSON.NUMINCRBY", "none", "$.a", "1"), "ERR could not perform this operation on a key that doesn't exist")


def test_delete(r):
    r.call("JSON.SET", "d", "$", '{"a":{"a":{"a":1}},"b":[1,2,3,4],"c":{"a":5}}')
    eq(r.call("JSON.DEL", "d", "$.b[1,3]"), 2)
    eq(r.call("JSON.GET", "d", ".b"), b"[1,3]")
    eq(r.call("JSON.DEL", "d", "$..a"), 2)
    eq(r.call("JSON.GET", "d"), b'{"b":[1,3],"c":{}}')
    eq(r.call("JSON.DEL", "d", "$.nope"), 0)
    eq(r.call("JSON.DEL", "d"), 1)
    eq(r.call("EXISTS", "d"), 0)
    eq(r.call("JSON.DEL", "d"), 0)


def test_merge(r):
    # The examples of RFC 7396, appendix A.
    for doc, patch, want in [
        ({"a": "b"}, {"a": "c"}, {"a": "c"}), ({"a": "b"}, {"b": "c"}, {"a": "b", "b": "c"}), ({"a": "b"}, {"a": None}, {}),
        ({"a": "b", "b": "c"}, {"a": None}, {"b": "c"}), ({"a": ["b"]}, {"a": "c"}, {"a": "c"}), ({"a": "c"}, {"a": ["b"]}, {"a": ["b"]}),
        ({"a": {"b": "c"}}, {"a": {"b": "d", "c": None}}, {"a": {"b": "d"}}), ({"a": [{"b": "c"}]}, {"a": [1]}, {"a": [1]}),
        (["a", "b"], ["c", "d"], ["c", "d"]), ({"a": "b"}, ["c"], ["c"]), ({"e": None}, {"a": 1}, {"e": None, "a": 1}),
        ([1, 2], {"a": "b", "c": None}, {"a": "b"}), ({}, {"a": {"bb": {"ccc": None}}}, {"a": {"bb": {}}})]:
        r.call("JSON.SET", "d", "$", j(doc))
        eq(r.call("JSON.MERGE", "d", "$", j(patch)), "OK")
        eq(json.loads(r.call("JSON.GET", "d")), want)


def test_many_keys(r):
    eq(r.call("JSON.MSET", "a", "$", '{"x":1}', "b", "$", '{"x":2}'), "OK")
    eq(r.call("JSON.MGET", "a", "b", "none", "$.x"), [b"[1]", b"[2]", None])
    fails(r.call("JSON.MSET", "a", "$.x", "5", "c", "$.x", "1"), "ERR new objects")
    eq(r.call("JSON.GET", "a", ".x"), b"1")


def test_resp3(r):
    r.call("HELLO", 3)
    r.call("JSON.SET", "d", "$", '{"a":1,"b":"x"}')
    eq(r.call("JSON.NUMINCRBY", "d", "$.*", 1), [2, None])
    eq(r.call("JSON.TYPE", "d", "$.a"), [[b"integer"]])
    # A path of the old style is answered with a list as well, and may lead to other things than numbers.
    eq(r.call("JSON.NUMINCRBY", "d", ".a", 1), [3])
    eq(r.call("JSON.NUMINCRBY", "d", ".b", 1), [None])
    eq(r.call("JSON.NUMINCRBY", "d", ".nope", 1), [])
    eq(r.call("JSON.NUMMULTBY", "d", ".nope", 1), [])


def test_what_resp3_allows_is_in_the_log():
    with Server("--appendonly", "yes") as s:
        c = s.conn()
        c.call("HELLO", 3)
        docs = ('{"a":1,"b":"x","c":[2,"y",3]}', ".*", b'{"a":6,"b":"x","c":[2,"y",3]}'), ('[1,"x",2]', "[*]", b'[6,"x",7]'), ('{"q":{"a":1},"a":"x"}', "..a", b'{"q":{"a":6},"a":"x"}')
        for i, (doc, path, want) in enumerate(docs):
            c.call("JSON.SET", "d%d" % i, "$", doc)
            c.call("JSON.NUMINCRBY", "d%d" % i, path, 5)
            eq(c.call("JSON.GET", "d%d" % i), want)
        s.stop(); s.start()
        for i, (doc, path, want) in enumerate(docs): eq(s.conn().call("JSON.GET", "d%d" % i), want)


def test_paths_that_lead_nowhere(r):
    r.call("JSON.SET", "d", "$", '{"a":1,"b":[1]}')
    for p in "$.b[1]", ".b[7]", "$.nope[0]": fails(r.call("JSON.SET", "d", p, 2), "ERR array index out of range")
    for p in "$..nope", "$.nope.*", "$.b[3:9]", "$.b[5,6]", "$.b[?(@>7)]": fails(r.call("JSON.SET", "d", p, 2), "ERR wrong static path")
    for p in "$.x.y", "$.a.b", "$.b[7].y": eq(r.call("JSON.SET", "d", p, 2), None)
    for p in "$.b[1]", "$..nope", "$.x.y": eq(r.call("JSON.SET", "d", p, 2, "XX"), None)
    fails(r.call("JSON.MERGE", "d", "$..nope", 2), "ERR wrong static path")
    fails(r.call("JSON.MSET", "d", "$.a", 2, "d", "$.b[1]", 2), "ERR array index out of range")
    eq(r.call("JSON.GET", "d"), b'{"a":1,"b":[1]}')


def test_copy_dump_expire(r):
    r.call("JSON.SET", "d", "$", j(STORE), )
    eq(r.call("COPY", "d", "e"), 1)
    eq(r.call("RESTORE", "f", 0, r.call("DUMP", "d")), "OK")
    r.call("JSON.DEL", "d", "$.store.book[0]")
    eq(json.loads(r.call("JSON.GET", "e")), STORE)
    eq(json.loads(r.call("JSON.GET", "f")), STORE)
    r.call("PEXPIRE", "e", 20)
    until(lambda: r.call("JSON.GET", "e") is None)


def test_random_changes_match_a_model(r):
    rnd = random.Random(5)
    def value(d=0):
        k = rnd.randrange(9 if d < 3 else 6)
        if k == 0: return None
        if k == 1: return rnd.choice([True, False])
        if k == 2: return rnd.randrange(-100, 100)
        if k == 3: return rnd.randrange(-100, 100) / 4 + 0.125
        if k < 6: return "".join(rnd.choice('ab"\\é\n') for _ in range(rnd.randrange(5)))
        if k < 7: return [value(d + 1) for _ in range(rnd.randrange(4))]
        return {rnd.choice("abcde"): value(d + 1) for _ in range(rnd.randrange(4))}
    def places(v, p="$", up=None, at=None):
        yield p, up, at, v
        if isinstance(v, dict):
            for k, x in v.items(): yield from places(x, p + rnd.choice(['["%s"]' % k, "." + k]), v, k)
        if isinstance(v, list):
            for i, x in enumerate(v): yield from places(x, "%s[%d]" % (p, rnd.choice([i, i - len(v)])), v, i)
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    for round in range(150):
        m = {"a": value(), "b": value(), "l": [value() for _ in range(3)]}
        r.call("JSON.SET", "m", "$", json.dumps(m))
        for _ in range(12):
            p, up, at, v = rnd.choice(list(places(m)))
            op = rnd.randrange(9)
            if op == 0 and up is not None:
                x = value(); up[at] = x; eq(r.call("JSON.SET", "m", p, j(x)), "OK")
            elif op == 1 and up is not None:
                del up[at]; eq(r.call("JSON.DEL", "m", p), 1)
            elif op == 2 and isinstance(v, dict):
                x = value(); v["n"] = x; eq(r.call("JSON.SET", "m", p + ".n", j(x)), "OK")
            elif op == 3 and isinstance(v, list):
                x = value(); i = rnd.randrange(len(v) + 1); v.insert(i, x); eq(r.call("JSON.ARRINSERT", "m", p, i, j(x)), [len(v)])
            elif op == 4 and isinstance(v, list) and v:
                i = rnd.randrange(-len(v), len(v)); eq(json.loads(r.call("JSON.ARRPOP", "m", p, i)[0]), v.pop(i))
            elif op == 5 and num(v) and up is not None:
                up[at] = v + 3; eq(json.loads(r.call("JSON.NUMINCRBY", "m", p, 3)), [v + 3])
            elif op == 6 and isinstance(v, str) and up is not None:
                up[at] = v + 'x"'; eq(r.call("JSON.STRAPPEND", "m", p, '"x\\""'), [len((v + 'x"').encode())])
            elif op == 7 and isinstance(v, list):
                a, b = sorted([rnd.randrange(5), rnd.randrange(5)]); v[:] = v[a:b + 1]; eq(r.call("JSON.ARRTRIM", "m", p, a, b), [len(v)])
            elif op == 8:
                eq(json.loads(r.call("JSON.GET", "m", p)), [v])
        eq(json.loads(r.call("JSON.GET", "m")), m)
    eq(r.call("JSON.DEL", "m"), 1)


main(globals(), Server)
