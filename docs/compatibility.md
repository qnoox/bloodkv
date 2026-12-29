# How compatible is it?

Compatible with Redis 7.2 and Valkey 8 as clients see them, and with [most of what Redis 8 and Valkey 9 added](#what-redis-8-and-valkey-9-added). This is how that is tested, all of it by `tests/run.sh`:

- **Valkey's own test suite.** 51 units of the suite of Valkey 8.0.6, about 2,840 tests, run against BloodKV. [`tests/valkey/skip.txt`](../tests/valkey/skip.txt) lists what is left out, with the reason: mostly the insides of Valkey, such as its hash tables and buffers. The tests that need a replica get one.
- **Side by side.** [`tests/fuzz.py`](../tests/fuzz.py) sends the same random commands to BloodKV and to a real Valkey or Redis and compares every reply, in more than a dozen families of commands and in random Lua programs, and in six more next to a Redis with its modules. The newer commands are compared when the other one has them: with Redis 8.12 and Valkey 9.1 beside it there are no differences either, but for the few below. A run counts as passed at zero differences, and if a replica holds the same data in the end. It also listens to every event and to which keys a client's own copy went stale for. [`tests/crowd.py`](../tests/crowd.py) has five clients wait, subscribe, keep copies, run scripts and transactions at once, on both servers, and compares what each of them gets.
- **Client libraries.** Each goes through a checklist: types, pipelines, transactions, pub/sub, scripts, blocking calls, errors, reconnecting.

| Language | Libraries |
|---|---|
| JavaScript | ioredis, redis (node-redis), @upstash/redis, BullMQ, Bun's built-in client |
| Python | redis-py, RQ, Celery |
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

[How to move without stopping anything](moving.md).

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

Not there: arrays (`ARSET` and the others), times for members of sets (`SADDEX`, `SEXPIRE` and the others), `HIMPORT`, `BLESS`, `BACKUP`, `HOTKEYS`, and `FORMAT BSON` and `FPHA` in `JSON.SET`.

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
| **TLS** | The same settings and commands. Only TLS 1.2 and 1.3. [More](tls.md). |
| **Modules** | None can be loaded. JSON documents, vector sets and what RedisBloom has are built in: [Bloom and cuckoo filters, counts, top lists, t-digests](building-blocks.md#have-i-seen-this-before), and [time series](time-series.md). Search indexes are not there. |
| **Filters and estimates** | The same answers as RedisBloom, down to its false positives, and the same bytes in `BF.SCANDUMP`, `CF.SCANDUMP` and in .rdb files. Smaller limits: 2 GB for a value, 65,536 rows for `CMS` and `TOPK`, 1,000,000 for the `COMPRESSION` of a t-digest. With `maxmemory`, one that would not fit is refused. The `bf-*` and `cf-*` settings are not there; their defaults apply. Filters written by RedisBloom 1 cannot be read. |
| **Time series** | The same answers as RedisTimeSeries 8.12, and the same bytes in .rdb files. Labels and rules work in every database, not only in the first one, and after `SWAPDB`, too. A reply can have 4,194,304 buckets with nothing in them (`EMPTY`), and `GROUPBY`, `TS.NRANGE` and `TS.NREVRANGE` can put 32 million samples together; beyond that there is an error. As in Redis, `DUMP` leaves out the rules. The settings `ts-num-threads`, `ts-libmr-protocol` and `ts-topology-events` are not there. |
| **JSON paths** | Filters know `==`, `!=`, `<`, `<=`, `>`, `>=`, `=~`, `&&`, `\|\|`, `!` and parentheses. What Redis 8 has added to them is not there: `in`, `size` and the like, arithmetic, and functions such as `length()`. |
| **Regular expressions in JSON paths** | Those of RedisJSON: `=~` looks for a match anywhere in a string, `(?i)`, classes, `\b`, counted repetition and Unicode included, and a backslash is written twice (`"\\d+"`). The time grows with the text only, whatever the pattern is. A pattern that needs too much memory, and `\p{...}` with anything but a general category or a script, give an error; in Redis they match nothing. |
| **Scripts** | Lua 5.1 with coroutines, `cjson`, `cmsgpack`, `struct` and `bit`. `loadstring` and `load` take text only, never compiled code, and there is no `string.dump`. Errors name the variable or field they are about, as in Lua. What is said about a wrong argument of a built-in function can be shorter. `error('x', 3)` and higher levels can name another line than Lua does if a tail call or a built-in function is in between. |
| **Persistence** | BloodKV's own log and snapshots, under the same settings: `appendonly`, `appendfsync`, `save`. The log is on unless you turn it off. |
| **Order between keys** | Commands run on several threads. Each command, transaction and script is atomic, and each connection sees its own commands in order, just as with Redis. But two connections working on different keys do so at the same time. |
| **`CONFIG SET`** | `dir`, `databases`, `logfile` and `unixsocket` can only be given at start. `bind` never opens a server without a password to other machines, unless `protected-mode` is `no`. |
| **Signals** | `SIGTERM` and `SIGINT` write everything down and stop, or go on if that fails, as Redis does. `shutdown-on-sigterm` and `shutdown-on-sigint` work. |
| **Debugging** | `DEBUG` is off unless `--enable-debug-command yes`, as in Redis 7. |
