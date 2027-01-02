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

## Words and vectors together

Words find what is written, vectors what is meant. `FT.HYBRID` asks for both at once and makes one list of the two, which is what a program wants that looks up documents for a language model. Here `<9 1 1>` stands for the bytes of three numbers, as `numbers(9, 1, 1)` makes them above.

```
FT.CREATE notes PREFIX 1 n: SCHEMA text TEXT kind TAG look VECTOR HNSW 6 TYPE FLOAT32 DIM 3 DISTANCE_METRIC COSINE
HSET n:1 text "How to change a tyre"       kind car  look <9 1 1>
HSET n:2 text "Flat again: what to do now" kind car  look <8 2 1>
HSET n:3 text "Tyre prices"                kind shop look <1 2 9>

FT.HYBRID notes SEARCH tyre VSIM @look $like PARAMS 2 like <8 1 1>
  → total_results 3 results [n:1 0.0325] [n:3 0.0323] [n:2 0.0161]
FT.HYBRID notes SEARCH "tyre @kind:{car}" VSIM @look $like KNN 2 K 1 FILTER "@kind:{car}" LOAD 1 @text PARAMS 2 like <1 2 8>
  → total_results 2 results [text "How to change a tyre"] [text "Flat again: what to do now"]
```

A document gets points for its place in each list, `1 / (60 + place)`, so one that is in both comes first. The 60 is `CONSTANT`: `COMBINE RRF 2 CONSTANT 10`. `COMBINE LINEAR 4 ALPHA 0.3 BETA 0.7` adds up the scores themselves instead, 0.3 times that of the words and 0.7 times that of the vector. That of a vector is between 0 and 1, and the nearest has the most: `1 / (1 + distance)` with `L2`, `1 - distance / 2` with `COSINE` and, for vectors of length 1, just the same with `IP`. Longer ones have products of any size, which are divided by the largest that was found: then the order is right, but a score only says how one compares with the best of the same search, and a fixed limit on it means little. The distance of `FT.SEARCH` with `IP` is no better for that, `1 - product`, which goes far below 0. For a limit take `COSINE`, or make the vectors one long. Of each list the best 20 count, or as many as `WINDOW` says. After the vector, `KNN 2 K 10` takes the 10 nearest, which is also what happens without it, and `RANGE 2 RADIUS 0.2` all within a distance. `FILTER` is for the vectors only: words have it in their own query.

What was found goes through the same steps as in [`FT.AGGREGATE`](#sums-and-groups): `LOAD`, `APPLY`, `FILTER`, `GROUPBY`, `SORTBY` and `LIMIT`, which is 10 unless you say otherwise. `YIELD_SCORE_AS name` behind the query, behind the vector and in `COMBINE` shows the score of each. In redis-py it is `ft().hybrid_search`, in redisvl `HybridQuery`.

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

## The nearest vectors sooner

All keys are spread over 64 shards, so that threads seldom wait for each other. Each shard has an index of its own, and a search for the nearest vectors goes through all 64. If such searches are most of what a server does, over tens of thousands of vectors or more, start it with `--shards 4`. It can be another number at every start, the data stay as they are.

| `--shards` | `FT.SEARCH`, 10 nearest | `FT.HYBRID` | The true nearest among them | New documents from 4 clients | A `SET` while 2 clients add documents |
|---|---|---|---|---|---|
| 64 | 10.0 ms | 10.5 ms | 99 % | 6,000 a second | 0.05 ms |
| 16 | 2.7 ms | 2.9 ms | 99 % | 3,100 a second | 0.2 ms |
| 8 | 1.5 ms | 1.7 ms | 98 % | 2,500 a second | 0.4 ms |
| 4 | 0.9 ms | 1.2 ms | 97 % | 1,300 a second | 0.9 ms |
| 1 | 0.4 ms | 0.6 ms | 87 % | 530 a second | 3.7 ms |
| Redis 8.12.2 | 0.4 ms | 1.9 ms | 86 % | 4,000 a second | 0.4 ms |

The documents are made up, 100,000 with 768 numbers, eight words and a number each. They lie in a thousand groups of about a hundred; two of the same group are alike to 0.67 as `COSINE` counts it, and two of different ones not at all. New documents are counted from the first to the last, `EF_RUNTIME` is 10.

This table had other documents up to version 0.1.1, whose vectors went in only 32 independent directions. They are easier to search, so more was found in them: 99.8 % with 64 shards, 99.1 % with 4 and 94.5 % with one. Both versions find the same in the same documents.

**It costs speed of writing.** A new vector takes longer to get into a larger index, and whoever wants a key of the same shard waits for that. Without any vectors, `SET` and `GET` are as fast as ever one at a time, but 32 at a time `SET` went from 3.0 to 2.1 million a second with 4 shards, and to 1 million with one. So where much is written, leave it at 64.

**It finds a little less,** as fewer vectors are looked at. A higher `EF_RUNTIME`, which is 10 unless you say otherwise, makes up for that: with 4 shards and 20, it was 99.8 % in 1.3 ms. How much is missing depends on the vectors. The worst case is pure noise, where all are about as far: of 100,000 with 128 numbers each, 64 shards found 65 % in 3.0 ms, 4 shards only 15 %, and 78 % in 2.7 ms with `EF_RUNTIME 160`.

**A high `EF_RUNTIME` costs time, but no more than looking at all.** From where the way through the graph would take longer than that, every vector is looked at, and none is missed. With 40,000 vectors of 128 numbers each, pure noise, in 4 shards, 10 took 0.3 ms, 100 took 1.3 ms, 250 took 2.4 ms, and everything from 300 on 2.5 ms. With as many of 768 numbers each, which lay in groups, 10 took 0.8 ms, 200 took 5.2 ms, and everything from 400 on about 10 ms. So with `M 16` the turn comes at some 30 vectors in a shard for each one of `EF_RUNTIME`, and earlier with a filter, which leaves fewer. Only when a filter leaves none but vectors far away from the one asked for can it take up to three times as long, as both ways are tried.

**Redis is faster at plain vector search,** as long as there is more than one shard. The last row of the table is Redis 8.12.2 with its own search module, asked in turn with BloodKV on the same machine, with the same documents and the same index. Four clients added them and one asked, each one thing at a time, and neither server wrote to the disk. With `EF_RUNTIME 20`, Redis found 98 % in 0.7 ms; here it was 99.8 % in 1.3 ms with 4 shards, and 97 % in 0.5 ms with one, which takes new documents seven times as slowly as Redis. Redis puts vectors into its graph in the background, so the time until the last one was in counts. Words and vectors together, `FT.HYBRID`, are faster here with up to 8 shards. All this was measured on a virtual machine with 4 cores, which others used as well.

## Good to know

- **It is always up to date.** When `HSET` has answered, the next search knows. A document that is found matches at the moment it is handed over, also while others write, and what has run out is not found.
- **Making one stops nobody.** `FT.CREATE` answers at once and takes in what is there in the background, some 70,000 small documents a second. `FT.INFO` says how far it is.
- **It costs memory and some speed of writing.** About 280 bytes for a document with eight words, a tag and a number, on top of the document. It counts towards `maxmemory`.
- **After a restart it is made again** from the documents; only its definition is on the disk. Replicas have it as well.
- **Suggestions are small and quick.** A text takes some 25 bytes more than its letters. Among a million, the best five for what was typed take between 0.02 and 0.2 ms to find, with `FUZZY` up to 0.3 ms.
- **A search ends.** After 500 ms, or as many as `TIMEOUT` says, it hands over what it has by then. `TIMEOUT 0` is no limit. Whether anything may be missing is in the answer to a RESP3 client, as `Timeout limit was reached` under `warning`, and for `FT.HYBRID` under `warnings` with both protocols. RESP2 has no place for it in `FT.SEARCH` and `FT.AGGREGATE`.
- **Large shards are searched in turns.** A search keeps others from a shard for about 30 ms at most. `KNN` then lets them in and goes on, so it looks at all vectors while there is time. Everything else has one such turn in each shard, and says so as above when that was not enough. It is enough for any words and numbers in millions of documents, but a phrase, `SLOP` or `INORDER` gets through some 30,000 to 50,000 documents that have its words, and `VECTOR_RANGE` through nearly 70,000 vectors of 768 numbers, in each of the 64 shards. In `MULTI` and in scripts that is so for `KNN` as well, as nobody else can be let in.
- **Rights.** Who may not read all of an index's prefixes cannot search it.

[What is different from RediSearch](compatibility.md#search)
