# HTTP, live events, metrics and agents

It is all on the one port. The first bytes of a connection tell what it speaks.

## Commands

```sh
curl localhost:6379/set/hello/world?EX=60        # {"result":"OK"}
curl localhost:6379/get/hello                    # {"result":"world"}
curl localhost:6379 -d '["ZADD","scores","10","ann"]'
curl localhost:6379/pipeline -d '[["INCR","n"],["GET","hello"]]'       # [{"result":1},{"result":"world"}]
curl localhost:6379/multi-exec -d '[["INCR","n"],["INCR","n"]]'        # the same, as one transaction
```

These are the shapes of Upstash's REST API, so its SDKs work: point `UPSTASH_REDIS_REST_URL` here and use the password as the token. An error comes back as `{"error": "..."}` with a fitting status: 400, 401, 403 or 500.

- **Who are you?** `Authorization: Bearer PASSWORD`, `Authorization: Bearer USER:PASSWORD`, or basic authentication.
- **Which database?** `X-DB: 3`.
- **Bytes that are no text?** `Upstash-Encoding: base64` encodes every string in the answer.
- **Waiting** works: `curl localhost:6379/blpop/jobs/30` answers when there is something.

## Live events

```js
const live = new EventSource("http://localhost:6379/subscribe/news");
live.onmessage = (e) => console.log(e.data);     // message,news,hello
```

`/psubscribe/PATTERN` works too. With `notify-keyspace-events` set, `/psubscribe/__keyspace@0__:*` streams what happens to keys.

## SQL

`POST /sql` answers [questions in SQL](sql.md):

```sh
curl localhost:6379/sql -d '{"query": "SELECT type, count(*) AS n FROM keys() GROUP BY ALL"}'
```

```json
{"result": {"columns": ["type", "n"], "types": ["VARCHAR", "BIGINT"], "rows": [["hash", 1200], ["string", 34]]}}
```

| | |
|---|---|
| `query` | One statement |
| `params` | For `$1`, `$2`: a list. For `$name`: an object |
| `as_of` | Shows keys as they were: `"-1h"`, `"2026-01-31T12:00:00Z"` |
| `readonly` | `true` refuses everything that writes |

`X-DB: 3` chooses the database, as everywhere. Something wrong gives `{"error": "..."}`.

## Numbers

`/metrics` has the numbers of `INFO` for Prometheus. `/health` says whether the server is up, without a password, and says so with a full disk, too.

Some of what `INFO` has in words is there as well:

| | |
|---|---|
| `bloodkv_aof_last_write_ok` | 0 while the log cannot be written, as when [the disk is full](configuration.md#when-the-disk-is-full), and the server refuses every change. Otherwise 1. **This is what an alarm should watch** |
| `bloodkv_rdb_last_save_ok`, `bloodkv_aof_last_rewrite_ok` | 0 when the last snapshot failed, until one succeeds. The two are always the same. With `appendonly no` and `save` the server refuses every change until then, so an alarm needs the first one there |
| `bloodkv_instance_info{role="master",maxmemory_policy="noeviction"}` | Always 1. The labels say what the server is: `role` is `master` or `slave`, as in `INFO` |
| `bloodkv_commands_latency_seconds{command="get",quantile="0.99"}` | How long a command takes, in seconds: 99 of 100 calls since the start took no longer than this. `latency-tracking-info-percentiles` says which quantiles there are, and `latency-tracking no` leaves all of these out |

There are others for [replicas](replication.md#settings) and [backups](backup.md#what-it-does-while-the-server-works).

## The dashboard

Open `http://localhost:6379` in a browser: keys of every type, a timeline for each, [SQL for files and keys](sql.md#the-workbench), a console, and what the server is up to. It is part of the binary and fetches nothing from anywhere else.

When something is wrong with the server, a [full disk](configuration.md#when-the-disk-is-full) for example, it says so at the top until it is over, and everything that reads goes on below. A user who lacks a right sees the rest, and which command is missing: `INFO` for the numbers, `SCAN` for the list of keys.

Of a [table](sql.md#tables) you see the columns with their types and the first rows, now and at every moment of its timeline, and *Open in SQL* goes on from there. The timeline says what became of it: `made with 3 columns`, `2 rows more`, `changed`. The history knows how many rows came, but of those that went only in which parts of the table they were. So `3 rows less` is there as long as the timeline reaches back to where the table was made, and otherwise it says `changed`. A set of vectors shows its members in alphabetical order, with what is attached to them.

In the console, `HELP` lists all commands and `HELP zadd` explains one. An answer to `SQL` is a table, which begins with the first 40 rows. It uses the database chosen at the top of the page, so there is no `SELECT`, and each line is a request of its own: `MULTI`, `WATCH` and `SUBSCRIBE` need a connection that lasts, for example `bloodkv cli`.

![The dashboard](images/keys-light.png)

## For AI agents

`/mcp` is a [Model Context Protocol](https://modelcontextprotocol.io) server over streamable HTTP:

```json
{ "mcpServers": { "bloodkv": { "type": "http", "url": "http://localhost:6379/mcp" } } }
```

Most agents read a file like that; others ask for the address only.

![The calls of an agent: it writes a note, spoils it, looks at its history and brings the first version back](images/agent.svg)

| Tool | |
|---|---|
| `get`, `set`, `delete`, `find_keys` | Memory that outlives a conversation. `get` reads a key of any type: a hash is a JSON object, a list, a set or a stream a JSON list. Of a key with very many items it shows 200, says so, and names the command that reads on |
| `key_history`, `undo` | What a key used to be, and a way back when the agent gets it wrong. Of a long value the history shows the first 1000 bytes and says so; `"full": true` gives all of it. What had run out [comes back without an expiry](time-travel.md#a-key-that-has-run-out), and `undo` says so. It takes a lock from nobody who holds it now |
| `sql` | [Questions in SQL](sql.md) about keys, and about files where the server allows them. It can only read |
| `run_command` | Everything else, vector search and JSON documents included |

When there is a password, add `"headers": { "Authorization": "Bearer PASSWORD" }`. To keep an agent to its own keys, give it a user, and `Bearer agent:secret`:

```
ACL SETUSER agent on >secret ~agent:* +@all -@admin -@dangerous +revert
```

All of the tools work for this user, with keys that begin with `agent:`. What other keys hold, now or earlier, is refused, and so is what concerns the whole server, like `FLUSHALL`, `SWAPDB`, `KEYS`, `INFO` and `CONFIG`. `+revert` is for `undo`. What it can still do:

- **See the names of all keys**, and how many there are: with `find_keys`, which is a `SCAN`. So nothing secret belongs in a name.
- **Use, replace and delete [functions](commands.md#scripts)**, which belong to everybody on a server. `-function` at the end leaves it only those that are there, with `FCALL`, and these cannot reach other keys for it either.
- **Read files** with `sql`, and write some with `run_command`, where [the settings](sql.md#what-a-server-allows) allow that. They do not by default.

## Web pages from elsewhere

A page on another site must not be able to talk to the database on your machine just because you have a browser open. So BloodKV turns down requests that come from other sites and, as long as there is no password, those that use a host name that is not a local one, which is how DNS rebinding works. To let pages in, name them:

```
http-origins https://app.example.com
http-hosts   kv.internal
```

`http no` turns all of this off and leaves the Redis protocol.
