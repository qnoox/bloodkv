"""JSON documents. Replies are those RedisJSON gives; a random run compares with a model in Python."""
import json, random, time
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


def test_filters_look_at_every_value(r):
    r.call("JSON.SET", "d", "$", '{"a":[{"i":0,"s":["foo","zz"]},{"i":1,"s":[]},{"i":2,"s":"foo"},{"i":3},{"i":4,"s":null},{"i":5,"s":[false,3]}],"two":["zz",3]}')
    get = lambda test: json.loads(r.call("JSON.GET", "d", "$.a[?(%s)].i" % test))
    eq(get('@.s[*]=="zz"'), [0])
    eq(get('"zz"==@.s[*]'), [0])
    eq(get("@.s[*]==$.two[*]"), [0, 5])
    eq(get("@.s[*]>2"), [5])
    eq(get('@.s[*]!="zz"'), [1, 2, 3, 4, 5])
    eq(get("@.s!=null"), [0, 1, 2, 3, 5])
    eq(get("@.s<=null"), [4])
    eq(get("@.s[*]<true"), [5])
    eq(get("@.none!=@.nothing"), [0, 1, 2, 3, 4, 5])


def test_regular_expressions(r):
    r.call("JSON.SET", "d", "$", json.dumps({"a": [{"s": "foo"}, {"s": "Foobar"}, {"s": "x\ny"}, {"s": 5}, {"s": None}, {"t": 1}, {"s": "stra\u00dfe 42"}, {"s": ["foo", "zz"]}, {"s": ""}], "p": "^F", "ps": ["^f", "^x"]}))
    get = lambda test: json.loads(r.call("JSON.GET", "d", "$.a[?(%s)].s" % test))
    eq(get('@.s =~ "foo"'), ["foo"])
    eq(get("@.s=~'(?i)^foo'"), ["foo", "Foobar"])
    eq(get('@.s =~ ""'), ["foo", "Foobar", "x\ny", "stra\u00dfe 42", ""])
    eq(get('@.s =~ "\\\\d{2}$"'), ["stra\u00dfe 42"])
    eq(get('@.s =~ "(?i)STRA\u1e9eE\\\\b"'), ["stra\u00dfe 42"])
    eq(get('@.s[*] =~ "zz"'), [["foo", "zz"]])
    eq(get("@.s =~ $.p"), ["Foobar"])
    eq(get("@.s =~ $.ps"), [])
    eq(get("@.s =~ $.ps[*]"), ["foo", "x\ny"])
    eq(get('"foobar" =~ @.s'), ["foo", ""])
    eq(get('@.s =~ "o" && !(@.s =~ "bar$")'), ["foo"])
    eq(json.loads(r.call("JSON.GET", "d", '.a[?(@.s =~ "^x")].s')), "x\ny")
    # What is no regular expression, and what is no text, matches nothing.
    for x in ['"("', '"(?=f)"', '"(f)\\\\1"', "5", "null", '["foo"]', "$.none"]:
        eq(get("@.s =~ " + x), [])
    # `\\d` in a path is easily written where `\\\\d` is meant.
    for bad in ['"\\d"', "'\\d'", '"\\n"', "foo", "/foo/", '"foo', ""]:
        fails(r.call("JSON.GET", "d", "$.a[?(@.s =~ %s)]" % bad), "ERR Invalid JSONPath")
    fails(r.call("JSON.GET", "d", '$.a[?(@.s =~ "a{0,1000000}")]'), "ERR this regular expression is too large")
    eq(r.call("JSON.DEL", "d", '$.a[?(@.s =~ "(?i)foo")]'), 2)
    eq(r.call("JSON.SET", "d", '$.a[?(@.s =~ "^x")].s', '"y"'), "OK")
    eq(get('@.s =~ "^[xy]"'), ["y"])


def test_regular_expressions_are_quick(r):
    text = "a" * 1000000
    r.call("JSON.SET", "d", "$", json.dumps([text]))
    t = time.time()
    for p in ["(a*)*b", "(a|aa)+$b", "(.*)(.*)(.*)(.*)b", "(a?){50}a{50}b"]:
        eq(r.call("JSON.GET", "d", '$[?(@ =~ "%s")]' % p), b"[]")
    # A pattern that would need a million states gives up instead of keeping a thread busy.
    rnd = random.Random(3)
    r.call("JSON.SET", "d", "$", json.dumps(["".join(rnd.choice("ab") for _ in range(1000000))] * 3))
    fails(r.call("JSON.GET", "d", '$[?(@ =~ "(a|b)*a(a|b){40}c")]'), "ERR this path looks at too many values")
    assert time.time() - t < 10, time.time() - t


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


def test_whole_numbers_keep_their_digits(r):
    for x in 2**63, 2**63 + 7, 2**64 - 1:
        r.call("JSON.SET", "u", "$", "[%d]" % x)
        eq(r.call("JSON.GET", "u", "$[0]"), b"[%d]" % x)
        eq(r.call("JSON.TYPE", "u", "$[0]"), [b"integer"])
        eq(r.call("JSON.ARRINDEX", "u", "$", str(x)), [0])
        eq(r.call("JSON.ARRINDEX", "u", "$", str(x - 1)), [-1])
        eq(r.call("RESTORE", "v", 0, r.call("DUMP", "u"), "REPLACE"), "OK")
        eq(r.call("JSON.GET", "v"), b"[%d]" % x)
    # Where the sum does not fit, nothing is lost in silence.
    r.call("JSON.SET", "u", "$", str(2**63 - 1))
    for c in ["JSON.NUMINCRBY", "u", "$", 1], ["JSON.NUMMULTBY", "u", "$", 2], ["JSON.NUMPOWBY", "u", "$", 2]: fails(r.call(*c), "ERR numeric overflow")
    eq(r.call("JSON.GET", "u"), b"%d" % (2**63 - 1))


def test_floats_as_redis_shows_them(r):
    for x, t in ("0.00001", "0.00001"), ("0.000001", "1e-6"), ("0.00053", "0.00053"), ("1e15", "1000000000000000.0"), ("1e16", "1e16"), ("123456789012345.6", "123456789012345.6"), ("-0.0", "-0.0"), ("1.5e17", "1.5e17"), ("-1.25e-9", "-1.25e-9"):
        r.call("JSON.SET", "f", "$", x)
        eq(r.call("JSON.GET", "f"), t.encode())


def test_no_deeper_than_can_be_read_again(r):
    nest = lambda n: "[" * n + "1" + "]" * n
    r.call("JSON.SET", "n", "$", nest(127))
    at = lambda n: "$" + "[0]" * n
    for c in ["JSON.SET", "n", at(127), nest(9)], ["JSON.ARRAPPEND", "n", at(100), nest(50)], ["JSON.ARRINSERT", "n", at(100), 0, nest(50)], ["JSON.MERGE", "n", at(100), nest(50)], ["JSON.MSET", "n", at(100), nest(50)]:
        fails(r.call(*c), "ERR recursion limit exceeded")
        eq(r.call("JSON.GET", "n"), nest(127).encode())
    r.call("JSON.SET", "n", at(100), '{"a":1}')
    fails(r.call("JSON.SET", "n", at(100) + ".b", nest(50)), "ERR recursion limit exceeded")
    eq(r.call("JSON.SET", "n", at(100) + ".b", nest(20)), "OK")
    eq(r.call("RESTORE", "n2", 0, r.call("DUMP", "n"), "REPLACE"), "OK")
    eq(r.call("JSON.GET", "n2"), r.call("JSON.GET", "n"))


# DUMPs of RedisJSON 8.12, where documents are CBOR and rows of numbers of one kind are packed.
PACKED = [
    ('{"a":[1,2,300],"b":{"c":null,"d":true,"e":false},"f":"☃ x","g":2.0,"h":-5,"i":0.1,"j":[]}', "078145e25238df912c040536a76161d84d46010002002c016162a36163f66164f56165f4616665e2988320786167f940006168246169fb3fb999999999999a616a80001100ff91823ec7646e18"),
    ('[1,2,255]', "078145e25238df912c040509d84d4601000200ff00001100888df55c9d941706"),
    ('[-1,2,100]', "078145e25238df912c040506d84843ff0264001100baa45619c7d16937"),
    ('[-300,2]', "078145e25238df912c040507d84d44d4fe02000011001242467d9c484d82"),
    ('[1,40000]', "078145e25238df912c04050bd84e4801000000409c0000001100ba4b34b42b9306ad"),
    ('[1,70000]', "078145e25238df912c04050bd84e480100000070110100001100a6dec1ba16667906"),
    ('[-1,70000]', "078145e25238df912c04050bd84e48ffffffff70110100001100953c5f1d44dc67ff"),
    ('[1,5000000000]', "078145e25238df912c040513d84f50010000000000000000f2052a01000000001100e25f865d91411f60"),
    ('[-1,5000000000]', "078145e25238df912c040513d84f50ffffffffffffffff00f2052a010000000011003cfa30ad0318b831"),
    ('[18446744073709551615]', "078145e25238df912c04050bd84748ffffffffffffffff00110092f84ec2a4b81be3"),
    ('[1.5,-2.25]', "078145e25238df912c040507d85444003e80c00011003c9f1cc7ad693cff"),
    ('[0.1,1e-9]', "078145e25238df912c040513d856509a9999999999b93f95d626e80b2e113e0011002627154918cf1fa0"),
    ('[3.14,-0.001]', "078145e25238df912c040507d8544448421994001100461acbfa3c743858"),
    ('[3.14,-0.001]', "078145e25238df912c04050ada0001000044494083ba001100b5eaf6392426d706"),
    ('[3.14,-0.001]', "078145e25238df912c04050bd85548c3f548406f1283ba00110032df57fb6f36520f"),
    ('[3.14,-0.001]', "078145e25238df912c040513d856501f85eb51b81e0940fca9f1d24d6250bf0011005d95b06b37f81f32"),
    ('[[1,2],"s",9223372036854775808]', "078145e25238df912c04051183d84842010261731b800000000000000000110028e95d790b470209"),
]


def test_dumps_of_redis(r):
    for text, d in PACKED:
        eq(r.call("RESTORE", "d", 0, bytes.fromhex(d), "REPLACE"), "OK")
        eq(r.call("JSON.GET", "d"), text.encode())
    # Damaged ones, without the checksum that would tell.
    R, taken = random.Random(7), 0
    for _ in range(2000):
        d = bytearray(bytes.fromhex(R.choice(PACKED)[1]))
        d[R.randrange(10, len(d) - 10)] = R.randrange(256)
        d[-8:] = bytes(8)
        if r.call("RESTORE", "d", 0, bytes(d), "REPLACE") == "OK": taken += 1; json.loads(r.call("JSON.GET", "d"))
    assert 100 < taken < 1900, taken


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


def test_filters_within_filters(r):
    """As deep as in Redis, and an error beyond that instead of the end of the stack."""
    r.call("JSON.SET", "deep", "$", '[1,[2]]')
    for a, b, most in ("(", ")", 126), ("!(", ")", 126), ("!", "", 126), ("@[?(", ")]", 63):
        for how in ["JSON.GET", "deep"], ["EVAL", "return redis.call('JSON.GET', 'deep', ARGV[1])", 0]:
            path = lambda n: "$[?(%s@%s)]" % (a * n, b * n)
            assert isinstance(r.call(*how, path(most)), bytes), (a, how)
            assert "Invalid JSONPath" in r.call(*how, path(most + 1)), (a, how)
            assert "Invalid JSONPath" in r.call(*how, path(100_000)), (a, how)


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
