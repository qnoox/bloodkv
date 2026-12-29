# How compatible is it?

Compatible with Redis 7.2 and Valkey 8 as clients see them. This is how that is tested, all of it by `tests/run.sh`:

- **Valkey's own test suite.** 51 units of the suite of Valkey 8.0.6, about 2,840 tests, run against BloodKV. [`tests/valkey/skip.txt`](../tests/valkey/skip.txt) lists what is left out, with the reason: mostly the insides of Valkey, such as its hash tables and buffers. The tests that need a replica get one.
- **Side by side.** [`tests/fuzz.py`](../tests/fuzz.py) sends the same random commands to BloodKV and to a real Valkey and compares every reply, in ten families of commands, and in three more against a Redis with its Bloom module. A run counts as passed at zero differences, and if a replica holds the same data in the end.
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
```

[How to move without stopping anything](moving.md).

`DUMP` and `RESTORE` use the same bytes, too. Config files are read as they are: settings that do nothing here are accepted, and the server says at the start which ones it ignores.

## What is different

| | |
|---|---|
| **Replication** | The same commands and settings: `REPLICAOF`, `FAILOVER`, `ROLE`, `WAIT`, `INFO replication`. BloodKV can [follow Redis and Valkey](moving.md), but not the other way round. [What else is different](replication.md#what-is-different-from-redis). |
| **Sentinel** | [`bloodkv sentinel`](failover.md), or `--sentinel`, with the same config file, commands and events. It works together with those of Valkey and Redis, on either side. |
| **Cluster, `MIGRATE`** | Not there yet. `CLUSTER INFO` says that cluster support is off. |
| **TLS** | The same settings and commands. Only TLS 1.2 and 1.3. [More](tls.md). |
| **Modules** | None can be loaded. JSON documents, vector sets and what RedisBloom has are built in: [Bloom and cuckoo filters, counts, top lists, t-digests](building-blocks.md#have-i-seen-this-before). Search indexes and time series are not there. |
| **Filters and estimates** | The same answers as RedisBloom, down to its false positives, and the same bytes in `BF.SCANDUMP`, `CF.SCANDUMP` and in .rdb files. Smaller limits: 2 GB for a value, 65,536 rows for `CMS` and `TOPK`, 1,000,000 for the `COMPRESSION` of a t-digest. With `maxmemory`, one that would not fit is refused. The `bf-*` and `cf-*` settings are not there; their defaults apply. Filters written by RedisBloom 1 cannot be read. |
| **JSON paths** | Everything of RedisJSON's JSONPath but regular expressions (`=~`). |
| **Scripts** | Lua 5.1 with `cjson`, `cmsgpack`, `struct` and `bit`. There is no `loadstring` and there are no coroutines. |
| **Persistence** | BloodKV's own log and snapshots, under the same settings: `appendonly`, `appendfsync`, `save`. The log is on unless you turn it off. |
| **Order between keys** | Commands run on several threads. Each command, transaction and script is atomic, and each connection sees its own commands in order, just as with Redis. But two connections working on different keys do so at the same time. |
| **`CONFIG SET`** | `dir`, `databases`, `logfile` and `unixsocket` can only be given at start. `bind` never opens a server without a password to other machines, unless `protected-mode` is `no`. |
| **Signals** | `SIGTERM` and `SIGINT` write everything down and stop, or go on if that fails, as Redis does. `shutdown-on-sigterm` and `shutdown-on-sigint` work. |
| **Debugging** | `DEBUG` is off unless `--enable-debug-command yes`, as in Redis 7. |
