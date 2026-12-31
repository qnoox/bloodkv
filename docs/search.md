# Search

Find documents by what is in them. An index says which fields of which hashes or JSON documents can be searched; from then on it follows them by itself, whatever changes them. The commands are those of RediSearch, so its client libraries work: `ft()` in redis-py, `client.ft` in node-redis, `FTSearch` in go-redis, `ftSearch` in Jedis.

```
FT.CREATE articles ON HASH PREFIX 1 article: SCHEMA name TEXT WEIGHT 3 about TEXT price NUMERIC SORTABLE tags TAG

HSET article:1 name "Desk lamp"  about "A small lamp with a warm light" price 30  tags "light,small"
HSET article:2 name "Floor lamp" about "Stands next to your desk"       price 90  tags "light"
HSET article:3 name "Oak desk"   about "Room for two screens"           price 250 tags "wood,big"

FT.SEARCH articles lamps RETURN 1 name
  → 2 article:1 [name "Desk lamp"] article:2 [name "Floor lamp"]
FT.SEARCH articles "desk @price:[0 100]" NOCONTENT
  → 2 article:1 article:2
FT.SEARCH articles "@tags:{light | wood} -small" SORTBY price DESC LIMIT 0 10 NOCONTENT
  → 2 article:3 article:2
```

Take `PARAMS` for whatever a user typed, then no sign in it has a meaning:

```
FT.SEARCH articles "@name:$word @price:[-inf $most]" PARAMS 4 word lamp most 50
```

## What a query can say

| | |
|---|---|
| `desk lamp` | Both words, in any text field, in any form: `lamps`, `Lamp` |
| `"desk lamp"` | These words, one after the other |
| `desk \| lamp`, `-lamp`, `~lamp` | Either; without; better with |
| `la*`, `*amp`, `*am*`, `w'l?mp'`, `%lamb%` | Beginnings, ends, parts, patterns, and one letter off |
| `@name:lamp`, `@name\|about:lamp` | Only in these fields |
| `@tags:{light \| wood}` | One of these tags. Unlike a word, a tag is a whole: `{warm\ white}` |
| `@price:[10 50]`, `@price:[10 (50]`, `@price>=10` | Numbers; `(` leaves the border out |
| `@place:[13.4 52.5 5 km]` | A GEO field within 5 km of there |
| `(desk \| table) => { $weight: 2 }` | Counts twice |
| `*` | Everything |

The best ones come first (BM25, with the weights of the fields), or in the order of `SORTBY`. For JSON documents, a field is a path: `SCHEMA $.name AS name TEXT $.tags[*] AS tags TAG`.

## Sums and groups

`FT.AGGREGATE` takes what a query finds through a row of steps: `LOAD` a field, `APPLY` a formula, `FILTER`, `GROUPBY`, `SORTBY`, `LIMIT`, in any order and as often as you like.

```
FT.AGGREGATE articles * LOAD 1 @tags APPLY split(@tags) AS tag GROUPBY 1 @tag REDUCE COUNT 0 AS n REDUCE AVG 1 @price AS price SORTBY 4 @n DESC @tag ASC
  → 4 [tag light n 2 price 60] [tag big n 1 price 250] [tag small n 1 price 30] [tag wood n 1 price 250]
```

`COUNT`, `COUNT_DISTINCT`, `SUM`, `AVG`, `MIN`, `MAX`, `STDDEV`, `QUANTILE`, `TOLIST`, `FIRST_VALUE`, `RANDOM_SAMPLE` and `COLLECT` make one value of a group. Formulas have `+ - * / % ^`, comparisons, `&& || !`, `case(...)`, and functions for numbers, texts and dates. With `WITHCURSOR COUNT 100` the rows come in pieces of 100, the next one with `FT.CURSOR READ articles <cursor>`.

## What is alike

A `VECTOR` field holds what a model made of a text or a picture: a row of numbers. Alike is what is near.

```python
import redis, struct
from redis.commands.search.query import Query
db = redis.Redis()
numbers = lambda *x: struct.pack("<%df" % len(x), *x)

db.execute_command(*"FT.CREATE pictures SCHEMA look VECTOR HNSW 6 TYPE FLOAT32 DIM 3 DISTANCE_METRIC COSINE price NUMERIC".split())
db.hset("sunset", mapping={"look": numbers(9, 3, 1), "price": 20})
db.hset("forest", mapping={"look": numbers(1, 8, 2), "price": 30})
db.hset("ocean",  mapping={"look": numbers(1, 3, 9), "price": 60})

near = Query("(@price:[0 50])=>[KNN 2 @look $like AS far]").sort_by("far")
found = db.ft("pictures").search(near, {"like": numbers(1, 4, 8)})
print([(d.id, round(float(d.far), 2)) for d in found.docs])  # [('forest', 0.34), ('sunset', 0.66)]
```

Whatever stands before `=>` filters first, so there are always as many as asked for if there are as many that match. `@look:[VECTOR_RANGE 0.3 $like]` finds all within a distance and can be a part of any query. `FLAT` compares with every vector, `HNSW` has a graph for when there are many. In a JSON document, a vector is a list of numbers.

## While somebody types

A list of texts to suggest is a key of its own and needs no index. Each text has a score; the best of those that begin with what was typed come first, whatever is large or small, in any language.

```
FT.SUGADD words "desk lamp" 5
FT.SUGADD words desktop 3 PAYLOAD article:7
FT.SUGADD words "floor lamp" 2
FT.SUGADD words desktop 1 INCR            one more bought it: 4 now

FT.SUGGET words de
  → "desk lamp" desktop
FT.SUGGET words dekt FUZZY MAX 1 WITHPAYLOADS
  → desktop article:7
```

A short text counts more than a long one with the same score, and one that was typed to the end the most. With `FUZZY` one letter may be missing, wrong or too many. `MAX` is 5 unless you say otherwise. `WITHPAYLOADS` returns what was put next to a text, such as the ID of what it stands for. `FT.SUGDEL` takes one away, `FT.SUGLEN` counts them. In redis-py: `ft().sugadd("words", Suggestion("desk lamp", 5))` and `ft().sugget("words", "de")`.

## Good to know

- **It is always up to date.** When `HSET` has answered, the next search knows. A document that is found matches at the moment it is handed over, also while others write, and what has run out is not found.
- **Making one stops nobody.** `FT.CREATE` answers at once and takes in what is there in the background, some 70,000 small documents a second. `FT.INFO` says how far it is.
- **It costs memory and some speed of writing.** About 280 bytes for a document with eight words, a tag and a number, on top of the document. It counts towards `maxmemory`.
- **After a restart it is made again** from the documents; only its definition is on the disk. Replicas have it as well.
- **Suggestions are small and quick.** A text takes some 25 bytes more than its letters. Among a million, the best five for what was typed take between 0.02 and 0.2 ms to find, with `FUZZY` up to 0.3 ms.
- **A search ends.** After 500 ms, or `TIMEOUT`, it hands over what it has by then.
- **Rights.** Who may not read all of an index's prefixes cannot search it.

[What is different from RediSearch](compatibility.md#search)
