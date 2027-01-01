# How compatible is it?

Compatible with Redis 7.2 and Valkey 8 as clients see them, and with [most of what Redis 8 and Valkey 9 added](#what-redis-8-and-valkey-9-added). This is how that is tested, all of it by `tests/run.sh`, which leaves out what needs a program you do not have:

- **Valkey's own test suite.** 54 units of the suite of Valkey 8.0.6, about 2,900 tests, run against BloodKV. [`tests/valkey/skip.txt`](../tests/valkey/skip.txt) lists what is left out, with the reason: mostly the insides of Valkey, such as its hash tables and buffers. The tests that need a replica get one.
- **Side by side.** [`tests/fuzz.py`](../tests/fuzz.py) sends the same random commands to BloodKV and to a real Valkey or Redis and compares every reply, in more than a dozen families of commands and in random Lua programs, and in seven more next to a Redis with its modules, search included. The newer commands are compared when the other one has them: with Redis 8.12 and Valkey 9.1 beside it there are no differences either, but for the few below. A run counts as passed at zero differences, and if a replica holds the same data in the end. It also listens to every event and to which keys a client's own copy went stale for. [`tests/crowd.py`](../tests/crowd.py) has five clients wait, subscribe, keep copies, run scripts and transactions at once, on both servers, and compares what each of them gets.
- **Client libraries.** Each goes through a checklist: types, pipelines, transactions, pub/sub, scripts, blocking calls, errors, reconnecting.

| Language | Libraries |
|---|---|
| JavaScript | ioredis, redis (node-redis), @upstash/redis, BullMQ, Bun's built-in client |
| Python | redis-py, RQ, Celery |
| Python, vectors and agents | langchain-redis, langchain-community, langgraph-checkpoint-redis, llama-index-vector-stores-redis, redisvl, redis-om |
| Go | go-redis |
| Ruby | redis-rb, Sidekiq |
| PHP | phpredis, Predis |
| Java | Jedis, Lettuce |
| Rust | redis-rs |
| C | hiredis |
| Agents | the official MCP SDK |
| Shell | curl, `redis-cli`, `valkey-cli` |

## Coming from Redis or Valkey

```sh
bloodkv --replicaof "old-server 6379"      # follow a running one, and switch when you like
bloodkv --import dump.rdb                  # or start with its file
bloodkv export dump.rdb                    # and take it back: Redis 7.2 and later, Valkey 7.2 and later
bloodkv export dump.rdb --modules          # with JSON and filters, for a Redis that has RedisJSON and RedisBloom
```

[How to move without stopping anything](moving.md), and [what an export leaves out](moving.md#going-back).

`DUMP` and `RESTORE` use the same bytes, too. Config files are read as they are: settings that do nothing here are accepted, and the server says at the start which ones it ignores.

## What Redis 8 and Valkey 9 added

With the same arguments, replies and error texts as Redis 8.12 or, where only that has them, Valkey 9.1:

| | |
|---|---|
| **Strings** | `SET` with `IFEQ`, `IFNE`, `IFDEQ` and `IFDNE`, `DELEX`, `DIGEST`, `DELIFEQ`, `MSETEX`, `INCREX`, `BITOP` with `DIFF`, `DIFF1`, `ANDOR` and `ONE`, `BITRANGEINTARRAY` |
| **Hashes** | `HGETEX`, `HSETEX` and `HGETDEL`, with the options of both |
| **Lists, sets, sorted sets** | `LMOVEM` and `BLMOVEM`, `SDIFFCARD`, `SUNIONCARD`, `ZMOVE`, `BZMOVE` and `ZMOVEMEMBER`, `AGGREGATE COUNT` |
| **Streams** | `XDELEX`, `XACKDEL` and `XNACK`, `KEEPREF`, `DELREF` and `ACKED` for `XADD` and `XTRIM`, `XREADGROUP ... CLAIM`, `XREAD` with `MAXCOUNT` and `MAXSIZE`, and `XADD` with `IDMP` and `IDMPAUTO`, which takes a message only once however often it is sent, with `XCFGSET` and `XIDMPRECORD` |
| **Geo, JSON, vectors** | `GEOSEARCH ... BYPOLYGON`, `JSON.RESP`, `JSON.DEBUG MEMORY`, `JSON.NUMPOWBY`, vector sets |
| **The server** | `COMMANDLOG` with its settings, the filters of `CLIENT LIST` and `CLIENT KILL` with `NOT-...` and all |

Not there: arrays (`ARSET` and the others), times for members of sets (`SADDEX`, `SEXPIRE` and the others), `HIMPORT`, `BLESS`, `BACKUP`, `HOTKEYS`, `CLIENT IMPORT-SOURCE`, `LOLWUT`, and `FORMAT BSON` and `FPHA` in `JSON.SET`.

Where the two differ from each other, BloodKV does as Redis does. Where it differs from both:

- `XREADGROUP ... CLAIM` hands out entries that have waited equally long by their ID.
- `JSON.NUMPOWBY`, like the other JSON commands with numbers, changes all the places a path finds or none.
- `JSON.DEBUG MEMORY` says how much memory it takes here.
- `JSON.MERGE` with `null` deletes what is at the path, as RFC 7396 says. Redis 8.12 writes `null` there.
- Filters in JSON paths tell whole numbers above 2^53 apart that are not the same.
- `JSON.DEL` of everything in the outermost object leaves `{}`. Redis deletes the key.
- While the memory is full, clients can still subscribe. Redis 8.12 refuses that.

## What is different

| | |
|---|---|
| **Replication** | The same commands and settings: `REPLICAOF`, `FAILOVER`, `ROLE`, `WAIT`, `INFO replication`. BloodKV can [follow Redis and Valkey](moving.md), but not the other way round. [What else is different](replication.md#what-is-different-from-redis). |
| **Sentinel** | [`bloodkv sentinel`](failover.md), or `--sentinel`, with the same config file, commands and events. It works together with those of Valkey and Redis, on either side. |
| **Cluster** | The same settings, commands and protocol between the servers, so both kinds can be in one cluster. A Valkey cannot be the replica of a BloodKV, only the other way round. Not there: `CLUSTER MIGRATESLOTS` and what belongs to it, `CLUSTERSCAN`. [What else is different](cluster.md#what-is-different) |
| **`MIGRATE`** | Everywhere but in `MULTI` and scripts. |
| **`MULTI`** | The commands of a transaction can be 4 GB together. The one that would be more than that gets an error, and `EXEC` answers `EXECABORT`. |
| **TLS** | The same settings and commands. Only TLS 1.2 and 1.3. [More](tls.md). |
| **Modules** | None can be loaded. JSON documents, vector sets and what RedisBloom has are built in: [Bloom and cuckoo filters, counts, top lists, t-digests](building-blocks.md#have-i-seen-this-before), [time series](time-series.md) and [search](search.md), with [some differences](#search). `MODULE LIST`, `HELLO` and `INFO modules` name them, as some programs do not start otherwise: `search` 2.10.34, `ReJSON` 2.8.19, `bf` 2.8.24, `timeseries` 1.12.17 and `vectorset` 1. But for the last one, these are versions for Redis 7.4, so that no program expects all that came with Redis 8, such as `SVS-VAMANA`; `FT.HYBRID` is there. |
| **Filters and estimates** | The same answers as RedisBloom, down to its false positives, and the same bytes in `BF.SCANDUMP`, `CF.SCANDUMP` and in .rdb files. Smaller limits: 2 GB for a value, 65,536 rows for `CMS` and `TOPK`, 1,000,000 for the `COMPRESSION` of a t-digest. With `maxmemory`, one that would not fit is refused. The `bf-*` and `cf-*` settings are not there; their defaults apply. Filters written by RedisBloom 1 cannot be read. |
| **Time series** | The same answers as RedisTimeSeries 8.12, and the same bytes in .rdb files. Labels and rules work in every database, not only in the first one, and after `SWAPDB`, too. A reply can have 4,194,304 buckets with nothing in them (`EMPTY`), and `GROUPBY`, `TS.NRANGE` and `TS.NREVRANGE` can put 32 million samples together; beyond that there is an error. As in Redis, `DUMP` leaves out the rules. The settings `ts-num-threads`, `ts-libmr-protocol` and `ts-topology-events` are not there. |
| **JSON paths** | Filters know `==`, `!=`, `<`, `<=`, `>`, `>=`, `=~`, `&&`, `\|\|`, `!` and parentheses. What Redis 8 has added to them is not there: `in`, `size` and the like, arithmetic, and functions such as `length()`. |
| **Regular expressions in JSON paths** | Those of RedisJSON: `=~` looks for a match anywhere in a string, `(?i)`, classes, `\b`, counted repetition and Unicode included, and a backslash is written twice (`"\\d+"`). The time grows with the text only, whatever the pattern is. A pattern that needs too much memory, and `\p{...}` with anything but a general category or a script, give an error; in Redis they match nothing. |
| **Scripts** | Lua 5.1 with coroutines, `cjson`, `cmsgpack`, `struct` and `bit`. `loadstring` and `load` take text only, never compiled code, and there is no `string.dump`. Errors name the variable or field they are about, as in Lua. What is said about a wrong argument of a built-in function can be shorter. `error('x', 3)` and higher levels can name another line than Lua does if a tail call or a built-in function is in between. |
| **Persistence** | BloodKV's own log and snapshots, under the same settings: `appendonly`, `appendfsync`, `save`. The log is on unless you turn it off. |
| **Order between keys** | Commands run on several threads. Each command, transaction and script is atomic, and each connection sees its own commands in order, just as with Redis. But two connections working on different keys do so at the same time. |
| **`CONFIG SET`** | `dir`, `databases`, `logfile` and `unixsocket` can only be given at start. `bind` never opens a server without a password to other machines, unless `protected-mode` is `no`. |
| **Databases of a user** | Every user may use all of them. `alldbs`, which Valkey 9.1 writes into every line about a user, says just that and is read, but not written or shown. `db=...` and `resetdbs` are errors. |
| **Signals** | `SIGTERM` and `SIGINT` write everything down and stop, or go on if that fails, as Redis does. `shutdown-on-sigterm` and `shutdown-on-sigint` work. On Windows, Ctrl+C is the second of them, Ctrl+Break and closing the window are the first. |
| **Debugging** | `DEBUG` is off unless `--enable-debug-command yes`, as in Redis 7. |

## Search

[Search](search.md) gives the same answers as the search module of Redis 8.12, in the same order and with the same scores, and mostly the same error texts. Random indexes, documents and queries are sent to both, `FT.EXPLAIN` included. This is different:

| | |
|---|---|
| **Not there** | Shapes (`GEOSHAPE`); synonyms, dictionaries and spelling (`FT.SYN*`, `FT.DICT*`, `FT.SPELLCHECK`); `FT.PROFILE`; `HIGHLIGHT` and `SUMMARIZE`; `PHONETIC`, `FILTER` and `TEMPORARY` in `FT.CREATE`; `EXPLAINSCORE`; `WITHCURSOR` in `FT.SEARCH`; `FORMAT EXPAND` in `FT.HYBRID`; `HLL` and `HLL_SUM` (`COUNT_DISTINCTISH` is there and exact); `matched_terms()`. They give an error that says so. |
| **Query language** | Always dialect 2. `DIALECT` 1, 3 and 4 are accepted and change nothing. |
| **Languages** | Any can be given, but only English words are reduced to their stem. |
| **Scores** | `BM25STD`, which is the default, `BM25STD.TANH`, `BM25STD.NORM` and `DOCSCORE`. `TFIDF` and the others can only be named in an `FT.AGGREGATE` without scores, as redis-py always does. With a pattern such as `lam*`, a document counts one of its words that fit, and it need not be the one RediSearch takes. |
| **Sums and groups** | Groups come in the order in which they were first seen; there, in none. `QUANTILE` is exact. The total in front of the rows is the true number; there, it is an estimate without `WITHCOUNT`. After `LIMIT 0 0`, later steps still run. A cursor is found through its own index only. `COUNT_DISTINCT` leaves out a `null` that an expression gave. A list in a `SORTABLE` field of a JSON document counts with its first element. |
| **Words with vectors** | `FT.HYBRID` answers differently on purpose in two cases. With `IP`, the vectors that are most alike get the best score, as with `COSINE`; there, they get the lowest, so that `LINEAR` puts the worst first. `RANGE` with a `FILTER` goes by distance, and `WINDOW` keeps the nearest; there, both go by the order in which the documents were indexed. `DIALECT` is refused, as in the module. Tags add nothing to the score, except a single optional one (`~@g:{red}`); in the module also one that alone fits a pattern (`@g:{re*}`), or is the only one of an optional list that exists. Names of scores and `SORTABLE` fields can be used in all steps, also with `LOAD *` or when they are not loaded. More than 8 fields in `SORTBY` are an error; there, the rest is ignored. `TIMEOUT` is for each of the two searches and for the steps. |
| **Vectors** | All types are kept as 32-bit floats: `FLOAT64` has their precision, `INT8` takes their space. `HNSW` looks at all vectors for as long as that is quicker, so small indexes are exact. `VECTOR_RANGE` is always exact and takes `EPSILON` without effect, as are `BLOCK_SIZE`, `INITIAL_CAP` and `COMPRESSION`. A vector of zeros has the cosine distance 1; there, it is not a number. A field holds one vector: a document with several (`$.v[*]`) is not indexed. `SVS-VAMANA` is not there. Vectors have up to 65,536 numbers, a query up to 256 vectors, and `KNN` finds up to 1,000,000. |
| **Suggestions** | `FT.SUGGET` always finds the best, and the text that was typed to the end. RediSearch can miss that one, and mix up those with a score below zero, once there are more than `MAX`. With `FUZZY`, there a text that is as long as what was typed and begins like it counts as typed to the end, slip or not (`hell` for `helo`); here it does not. Equal scores come in the order of the letters; there, it hangs on what was added before. Characters beyond U+FFFF, such as emoji, are kept; there they are cut to 16 bits. `COPY` works on them. A score that would not be a number (`inf` plus `-inf`) is an error. |
| **What is up to date** | Everything, always. In RediSearch, expired fields and documents can still be found for a while. A new index has a small number of documents at once and the rest from the background, as there. |
| **Memory** | An index counts towards `maxmemory`, and keys are evicted for it. |
| **Databases** | Indexes are in database 0, as in RediSearch. `FT.SEARCH` can be sent from any. `FLUSHDB` drops them only there. `ASOF` does not go with `FT.SEARCH`. Suggestions are keys like any other and can be in all databases, as there. |
| **Rights** | To search, a user has to be allowed to read all prefixes of the index, by one and the same selector. `FT.DROPINDEX ... DD` needs the right to write them; in RediSearch, reading is enough. |
| **Limits** | 64 text fields in an index (there 128), 1,024 fields. A word or tag counts up to 4,096 bytes. A query can be nested 200 levels deep. An answer can have 512 MB. |
| **Settings** | `FT.CONFIG GET` answers, `FT.CONFIG SET` says that they are fixed. The `search-*` settings and the search section of `INFO` are not there. |
| **.rdb files** | An index in a file from Redis is left out. Create it again after the import; it is built from the documents within seconds. Suggestions come along, and go back with `bloodkv export --modules`. |
