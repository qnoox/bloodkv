<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/banner-dark.svg">
    <img src="docs/images/banner-light.svg" alt="BloodKV. The key-value store that remembers." width="620">
  </picture>
</p>

<p align="center">
  <a href="#how-far-is-it"><img src="https://img.shields.io/badge/status-experimental-e6a23c" alt="status: experimental"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-d1293d" alt="MIT licence"></a>
  <a href="https://github.com/anomalyco/blood"><img src="https://img.shields.io/badge/written_in-Blood-d1293d" alt="written in Blood"></a>
  <img src="https://img.shields.io/badge/dependencies-0-d1293d" alt="no dependencies">
  <a href="docs/compatibility.md"><img src="https://img.shields.io/badge/speaks-Redis_·_HTTP_·_MCP-d1293d" alt="speaks Redis, HTTP and MCP"></a>
  <a href="#help-wanted"><img src="https://img.shields.io/badge/help-wanted-2e7d32" alt="help wanted"></a>
  <a href="https://x.com/qnoox"><img src="https://img.shields.io/badge/@qnoox-000000?logo=x&amp;logoColor=white" alt="@qnoox on X"></a>
</p>

<p align="center">
  <a href="#a-look-around">A look around</a> ·
  <a href="#start">Start</a> ·
  <a href="#any-language">Any language</a> ·
  <a href="#what-is-in-it">What is in it</a> ·
  <a href="#advanced">Advanced</a> ·
  <a href="#examples">Examples</a> ·
  <a href="#speed">Speed</a> ·
  <a href="#can-i-trust-it">Can I trust it?</a> ·
  <a href="#documentation">Documentation</a> ·
  <a href="#help-wanted"><b>Help wanted</b></a>
</p>

<p align="center">
  <a href="#what-is-in-it"><picture>
    <source media="(max-width: 640px)" srcset="docs/images/features-narrow.svg">
    <img src="docs/images/features.svg" alt="What BloodKV can do: 4 times the writes of Redis 7.0 with 32 commands at a time, more than 420 commands, no dependencies. Every key has a past that you can bring back. SQL on files and live keys. Search, vectors, queues, locks, memory for AI agents, failover, backups, a dashboard, and it runs anywhere.">
  </picture></a>
  <br>
  <a href="docs/time-travel.md">Time travel</a> ·
  <a href="docs/sql.md">SQL</a> ·
  <a href="docs/search.md">Search</a> ·
  <a href="docs/building-blocks.md">Queues, locks, limits</a> ·
  <a href="docs/http.md">HTTP and AI agents</a> ·
  <a href="docs/failover.md">Failover</a> ·
  <a href="docs/backup.md">Backups</a> ·
  <a href="docs/embedding.md">Embedding</a> ·
  <a href="docs/speed.md">All the numbers</a>
</p>

BloodKV is a key-value server that speaks the protocol of Redis, in one program that needs nothing else. Your Redis client can talk to it, and so can `curl`, your browser, and your AI agent. And it has a memory: **every key has a past that you can look at, query, and bring back.**

**[Try it in your browser](https://qnoox.github.io/bloodkv/)**, without installing anything.

<a id="how-far-is-it"></a>

> [!WARNING]
> **Experimental, and work in progress.** Things can break, and still change. Do not give it the only copy of something you need.

**How far is it?** Version 0.2.0 is out, and [one line installs it](#start). It has a [lot of tests](#can-i-trust-it).

![A key is deleted by mistake, read as it was a minute ago, and put back.](docs/images/demo.svg)

> [!IMPORTANT]
> **Help is wanted!** BloodKV is young, and there is more to do than one pair of hands can. Ten minutes are enough to be of use, and much of it needs no code: [here is what you could do](#help-wanted).

## A look around

The dashboard is part of the binary: start the server, and open <http://localhost:6379> in a browser. Or `bloodkv open sales.csv`, and look at a file without any server.

**Ask files and live keys in SQL, and see the answer as a chart:**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/sql-dark.png">
  <img src="docs/images/sql-light.png" alt="The workbench: files and keys on the left, a question in SQL, and its answer as a chart">
</picture>

<table>
<tr>
<td width="50%" valign="top"><a href="docs/images/files-light.png"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/files-dark.png">
  <img src="docs/images/files-light.png" alt="A question in SQL that joins a CSV file with an Excel sheet, and its answer: 60,000 rows">
</picture></a><br><b>Files are tables</b><br>Drop CSV, Parquet, JSON, Excel, OpenDocument or DuckDB files on the page, and join one with another, or with your keys. They stay on your computer: an engine within the page reads them.</td>
<td width="50%" valign="top"><a href="docs/images/overview-light.png"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/overview-dark.png">
  <img src="docs/images/overview-light.png" alt="For every column its type, how many different values and gaps it has, and how they are spread">
</picture></a><br><b>What is in it?</b><br>One click, and every column shows its range, its gaps, and how its values are spread, over all rows.</td>
</tr>
<tr>
<td width="50%" valign="top"><a href="docs/images/notebook-light.png"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/notebook-dark.png">
  <img src="docs/images/notebook-light.png" alt="A notebook: a text, a number, and a question in SQL with a chart of what sells month by month">
</picture></a><br><b>Notebooks</b><br>Text, questions and charts on one page. A notebook is a plain <code>.sql</code> file, and also runs on the command line.</td>
<td width="50%" valign="top"><a href="docs/images/figures-light.png"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/figures-dark.png">
  <img src="docs/images/figures-light.png" alt="A board with two numbers, a chart over months, one by city, and a table of the best guests that comes from live keys">
</picture></a><br><b>Boards</b><br>The figures that you look at every morning, from files and from live keys, fresh every few seconds.</td>
</tr>
</table>

**Or without opening anything:** the same questions on the command line, and any answer into a file of any of these kinds.

![Three questions on the command line: a CSV file joined with an Excel sheet, a folder of JSON files turned into Parquet, and the keys of a running server.](docs/images/ask.svg)

There is more to see: [the past of a key, the console, and what the server is up to](#what-is-in-it).

## Start

On Linux, x86 or ARM, there is nothing to build:

```sh
curl -fsSL https://raw.githubusercontent.com/qnoox/bloodkv/main/install.sh | sh
bloodkv
```

[The script](install.sh) puts one file into `/usr/local/bin`, or into `~/.local/bin` if you may not write there. There are [a `.deb`, an `.rpm` and a wheel for `pip`](docs/install.md#without-building) as well.

What starts then is a server on port 6379, with its data in `./bloodkv-data`. Open <http://localhost:6379> for the dashboard, or talk to it:

```sh
bloodkv cli                                     # a console with hints and completion
redis-cli                                       # works just as well
curl localhost:6379/set/hello/world             # and so does this
```

If a Redis runs on this machine already, take another port: `bloodkv --port 7000`, and `-p 7000` for both command lines.

<details><summary>Building it yourself, and on a Mac</summary>

On Linux, or on a Mac with Apple silicon. [Windows](docs/install.md#windows) is new. You need the [Blood toolchain](https://github.com/anomalyco/blood#get-started), Clang 16 or newer (18 for Linux on ARM), `lld`, `make`, Python 3 and `git`: all but the first are `sudo apt install clang lld make python3 git` on Debian 13 and Ubuntu 24.04. On a Mac, Clang and `lld` come from Homebrew, and [the line with `make` is another one](docs/install.md#mac).

```sh
git clone https://github.com/qnoox/bloodkv && cd bloodkv
make CPU=native         # just `make` for one that runs on other machines, too
build/bloodkv
```

Building takes about four minutes with 4 cores. `sudo install build/bloodkv /usr/local/bin/` puts it where `bloodkv` alone works, which is how it is called everywhere in these pages.

</details>

<details><summary>With Docker</summary>

```sh
docker build -t bloodkv .
docker run -p 127.0.0.1:6379:6379 -v bloodkv:/data bloodkv --requirepass secret
```

The image is 31 MB, 15 to download, for x86 and ARM. `make portable` and `make static` build programs that run on [old Linux systems, on Alpine, or anywhere](docs/install.md).

</details>

<details><summary>With the data of your Redis or Valkey</summary>

```sh
bloodkv --replicaof "old-server 6379"   # move in while it runs
bloodkv --import dump.rdb               # or with its file, into an empty data folder
bloodkv export dump.rdb                 # and out again, for Redis or Valkey from 7.2 on
```

[How to switch without stopping anything](docs/moving.md), and [what cannot go back](docs/moving.md#going-back)

</details>

## Any language

If there is a Redis client for it, you are done. No client? HTTP. No server? [Embed it](docs/embedding.md).

```js
// JavaScript: npm install redis
import { createClient } from "redis";
const db = await createClient().connect();
await db.set("hello", "world", { EX: 60 });
await db.sendCommand(["ASOF", "-5m", "GET", "hello"]);   // as it was five minutes ago: null if it was not there yet
```

```python
# Python: pip install redis
import redis
db = redis.Redis(decode_responses=True)
db.zincrby("scores", 10, "ann")
db.execute_command("HISTORY", "scores")
```

<details><summary>Go, Rust, Java, Ruby, PHP, C, a shell</summary>

```go
db := redis.NewClient(&redis.Options{Addr: "localhost:6379"})
db.Set(ctx, "hello", "world", time.Minute)
db.Do(ctx, "LOCK", "deploy", "ann", 30000).Int64()
```

```rust
let mut db = redis::Client::open("redis://localhost")?.get_connection()?;
db.set_ex::<_, _, ()>("hello", "world", 60)?;
let past: Option<String> = redis::cmd("ASOF").arg("-5m").arg("GET").arg("hello").query(&mut db)?;
```

```java
var db = new Jedis("localhost", 6379);
db.setex("hello", 60, "world");
```

```ruby
db = Redis.new
db.set("hello", "world", ex: 60)
db.call("REVERT", "hello", "-5m")
```

```php
$db = new Redis(); $db->connect('localhost');
$db->setex('hello', 60, 'world');
$db->rawCommand('THROTTLE', 'api:ann', 100, 60000);
```

```c
redisContext *db = redisConnect("localhost", 6379);
redisReply *r = redisCommand(db, "HISTORY %s", "hello");
```

```sh
curl localhost:6379 -d '["JSON.SET","user:1","$","{\"name\":\"Ada\"}"]'
curl localhost:6379/json.get/user:1/name
```

</details>

## What is in it

**Everything you know from Redis.** Strings, hashes, lists, sets, sorted sets, streams with consumer groups, bitmaps, geo, HyperLogLog, pub/sub, transactions, Lua scripts, users and rights, client-side caching. [More than 420 commands](docs/commands.md), no modules to install for JSON, search, vectors, Bloom filters or time series.

**[Time travel.](docs/time-travel.md)** For the last 24 hours, or as long as you say, `HISTORY key` lists what a key used to be. `ASOF -5m` in front of any reading command answers it as it would have been answered five minutes ago. `REVERT` brings one key back, and `bloodkv rewind` everything, down to the moment before somebody typed `FLUSHALL`.

**[The things you would otherwise write yourself.](docs/building-blocks.md)**

| | |
|---|---|
| `QPUSH` `QPOP` `QACK` … | Job queues with delays, priorities, retries, once-per-id, and a place for jobs that keep failing |
| `LOCK` `RENEW` `UNLOCK` `LOCKINFO` | Locks with fencing tokens, which stay safe when their holder is paused |
| `THROTTLE` | Rate limits without bursts at the full minute |
| `FETCH` `FILL` | A cache in which one caller computes and the rest wait, instead of a stampede |
| `JSON.SET` `JSON.GET` … | Documents, with JSONPath |
| `FT.CREATE` `FT.SEARCH` … | [Search](docs/search.md) over hashes and documents: words, tags, numbers, places, vectors; sums and groups of what is found |
| `VADD` `VSIM` … | Vector search, with filters on attributes |
| `BF.ADD` `TOPK.ADD` `TDIGEST.ADD` … | "Have I seen this before?", the most frequent, the slowest 1%: of millions, in very little memory |

**[One port for everything.](docs/http.md)** The Redis protocol, commands over HTTP in the shape of Upstash's API, live events for browsers, `/metrics` for Prometheus, and `/mcp` for AI agents, who get a memory with an undo button:

```json
{ "mcpServers": { "bloodkv": { "type": "http", "url": "http://localhost:6379/mcp" } } }
```

**[SQL, over files and live keys.](docs/sql.md)** CSV, Parquet, JSON, Excel, DuckDB files, whole folders and buckets are tables, and so are your keys, now or an hour ago. In the dialect of DuckDB, on the command line, from every client, and in the browser:

```sql
SELECT u.plan, sum(s.amount) AS sold
FROM 's3://shop/sales/2026-*.parquet' s
JOIN hashes('user:*') u ON u.key = 'user:' || s.customer
GROUP BY ALL ORDER BY sold DESC;
```

**Notebooks** are plain `.sql` files: text, questions and charts on one page, which also run as a whole on the command line. Try `bloodkv open examples/coffee.sql`. [This is what it looks like.](#a-look-around)

**A dashboard,** part of the binary, with a timeline next to every key:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/keys-dark.png">
  <img src="docs/images/keys-light.png" alt="The dashboard shows a JSON document as it was four changes ago, next to its timeline">
</picture>

<details><summary>The console, and what the server is up to</summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/console-dark.png">
  <img src="docs/images/console-light.png" alt="The console in the dashboard, with replies and suggestions">
</picture>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/activity-dark.png">
  <img src="docs/images/activity-light.png" alt="Commands per second, memory, traffic and clients over the last minute">
</picture>

</details>

**[Replicas.](docs/replication.md)** `--replicaof "other-host 6379"`, and a second server holds the same data. One that was away gets what it missed, up to a day later, and not everything again. Each of them remembers the past, so questions about it need not burden the first.

**[Takeover by itself.](docs/failover.md)** Three `bloodkv sentinel` watch over them. When the first server dies, hangs or runs out of disk, a replica takes over within seconds, and clients find it. It is the protocol of Redis Sentinel, so your client library already knows it.

![The first server is killed while somebody writes. After three seconds writing goes on with another one, and nothing that was confirmed is lost.](docs/images/failover.svg)

**[Data on several servers.](docs/cluster.md)** `--cluster-enabled yes`, and several servers share the data. Parts of it move from one to another while you use it, and when one dies, a replica takes over. It is the cluster protocol of Redis and Valkey, for your client library, for `valkey-cli --cluster`, and for a real Valkey in the same cluster.

**[Moving in without a standstill.](docs/moving.md)** BloodKV follows your running Redis or Valkey like one of its replicas, for as long as you want to look at it. Then you switch, and writing pauses for a moment: 10 to 20 milliseconds in [this example](examples/moving.sh).

![Somebody writes to Redis all the time. BloodKV follows, takes over, and writing goes on with it after a few milliseconds.](docs/images/moving.svg)

**[Backups that make themselves.](docs/backup.md)** `--backup s3://bucket/path`, or a folder on another disk, and everything is there a minute later, history included. `bloodkv restore` brings back any moment of it.

**[Encrypted files.](docs/encryption.md)** `--encryption-key-file main.key`, and whoever gets hold of the disk or a backup can read nothing in there, and change nothing unnoticed. The key can come from any vault, and be changed while the server runs.

**[Without a server, too.](docs/embedding.md)** The same engine is a C library that writes the same files, and a WebAssembly module (2.9 MB, 1 MB compressed) for browsers, Node and the edge. `make playground` makes a static page of the whole dashboard, for any web server.

```js
import { open } from "./bloodkv.mjs";
const db = await open({ name: "app" });   // in a browser: still there after a reload
db("ZADD", "scores", 10, "ann");
```

## Advanced

Questions that people have about their data, what to type, and what comes back. Type the SQL in the dashboard or after `bloodkv sql`, or send it from any Redis client: `SQL "..."`.

### What did we have at midnight, and what went since?

Every key has a past, and SQL can put it next to the present. Nobody had to plan for it: no copy at night, no extra table.

```sql
SELECT now.item, was.pieces AS midnight, now.pieces AS now
FROM hashes('stock:*') now
JOIN hashes('stock:*', as_of = '2026-03-02T00:00:00Z') was USING (key)
WHERE now.pieces < was.pieces
ORDER BY was.pieces - now.pieces DESC;
```

```text
┌───────────┬──────────┬────────┐
│   item    │ midnight │  now   │
│  varchar  │  bigint  │ bigint │
├───────────┼──────────┼────────┤
│ oak desk  │      102 │     81 │
│ rug       │       89 │     76 │
│ desk lamp │      125 │    116 │
│ chair     │       51 │     47 │
└───────────┴──────────┴────────┘
4 rows
```

`Z` is UTC, and `+01:00` works as well. The last 24 hours are there by themselves, and a week with `--history-hours 168`, [as long as it fits](docs/time-travel.md#what-it-costs).

### What fills our Redis?

```sh
bloodkv open redis://10.0.0.5:6379
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/kinds-dark.png">
  <img src="docs/images/kinds-light.png" alt="All kinds of keys in a Redis, the largest first: 46,000 sessions take 9.1 MB, and only 32 % of them run out">
</picture>

Sessions, and two of three never run out. You look at a copy in the memory of your own computer, so no question slows your Redis down. It makes that copy once, as for a new replica, and nothing is ever written there. The copy follows every change, and is gone when you end it with Ctrl and C. [What it costs](docs/open.md#what-it-costs-your-server)

### And these

<details><summary><b>Every branch sends another kind of file. Who is behind the plan?</b> CSV, Excel and JSON in one question</summary>

For whoever puts the month together from what others send. Packed CSV, an Excel sheet and JSON, compared with a plan in another sheet:

```sh
bloodkv sql "
  WITH sales AS (
    FROM 'north/*.csv.gz' UNION ALL BY NAME
    FROM 'south.xlsx' UNION ALL BY NAME
    FROM 'west.json')
  SELECT region, sum(amount)::INT AS sold, plan, round(100 * sum(amount) / plan)::INT AS percent
  FROM sales JOIN 'plan.xlsx' USING (region)
  GROUP BY ALL ORDER BY percent"
```

```text
┌─────────┬─────────┬────────┬─────────┐
│ region  │  sold   │  plan  │ percent │
│ varchar │ integer │ bigint │ integer │
├─────────┼─────────┼────────┼─────────┤
│ north   │  360955 │ 380000 │      95 │
│ south   │  194146 │ 190000 │     102 │
│ west    │  307148 │ 290000 │     106 │
└─────────┴─────────┴────────┴─────────┘
3 rows
```

No server, no import: the files are read where they are, and the title above the columns of `south.xlsx` is skipped by itself. One line makes something else of them:

```sql
COPY (FROM 'south.xlsx') TO 'south.parquet';              -- a sheet into Parquet
COPY 'plan.xlsx' TO hashes('plan:{region}');              -- a sheet into keys, for your app
SELECT shop, sum(people) FROM 'app.sqlite' GROUP BY ALL;  -- the database of an app
```

In a Python script it is the same SQL, [also without a server](docs/embedding.md#sql):

```python
from bloodkv import BloodKV
best = "SELECT item, sum(pieces) AS sold FROM 'south.xlsx' GROUP BY ALL ORDER BY sold DESC LIMIT 2"
for item, sold in BloodKV().sql(best): print(item, sold)
```

```text
rug 600
floor lamp 500
```

[Which files, and how](docs/formats.md). Iceberg, Delta Lake, maps and other extensions of DuckDB are not there.

</details>

<details><summary><b>Whose jobs fail, and why?</b> The queue of BullMQ, asked in SQL</summary>

For whoever looks after a queue. BullMQ keeps every job as a hash, so its queue `mail` can be asked, here in the copy of the Redis above:

```sql
SELECT data->>'customer' AS customer, count(*) AS jobs,
       count(failedReason) AS failed, mode(failedReason) AS mostly
FROM hashes('bull:mail:*')
GROUP BY ALL HAVING failed > 0
ORDER BY failed DESC LIMIT 10;
```

```text
┌─────────────────────┬────────┬────────┬────────────────────┐
│      customer       │  jobs  │ failed │       mostly       │
│       varchar       │ bigint │ bigint │      varchar       │
├─────────────────────┼────────┼────────┼────────────────────┤
│ Gull Island Ferries │     92 │     31 │ no such address    │
│ Delta Print         │     46 │     22 │ mailbox full       │
│ Birch & Co          │     47 │      4 │ timeout after 30 s │
└─────────────────────┴────────┴────────┴────────────────────┘
3 rows
```

BloodKV's own queues are not tables yet: `QLIST mail dead` lists what failed there.

</details>

<details><summary><b>Somebody forgot the <code>WHERE</code>. Can we have the prices back?</b> A table with an undo</summary>

For whoever keeps a table that others change. A table on the server is a key, so it has a past as well:

```sh
bloodkv sql "CREATE TABLE server.prices AS FROM 'prices.csv'"
```

Ten minutes later, when only the rug was meant:

```sh
bloodkv sql "UPDATE prices SET price = price / 2"
bloodkv sql "SELECT item, was.price AS before, now.price AS now
  FROM prices now JOIN tables('prices', as_of = '-5m') was USING (item) ORDER BY item LIMIT 3"
bloodkv cli REVERT prices -5m
```

```text
┌────────┐
│ Count  │
│ bigint │
├────────┤
│      6 │
└────────┘
┌────────────┬────────┬────────┐
│    item    │ before │  now   │
│  varchar   │ double │ double │
├────────────┼────────┼────────┤
│ chair      │  119.0 │   59.5 │
│ desk lamp  │   39.0 │   19.5 │
│ floor lamp │   89.0 │   44.5 │
└────────────┴────────┴────────┘
3 rows
OK
```

Such tables have no `PRIMARY KEY` and no index, and several statements cannot be one change. [What they can do](docs/sql.md#tables)

</details>

<details><summary><b>How long was the fridge too warm?</b> Readings of sensors, and the gaps in them</summary>

For whoever has sensors, and has to show what they measured. Each fridge sends its reading with `TS.ADD fridge:dairy * 3.5`, once a minute:

```sql
SELECT split_part(key, ':', 2) AS fridge, max(value) AS warmest,
       min(time) FILTER (value > 8) AS above_8_since, count(*) FILTER (value > 8) AS minutes
FROM series('fridge:*')
GROUP BY ALL ORDER BY minutes DESC, fridge;
```

```text
┌─────────┬─────────┬──────────────────────────┬─────────┐
│ fridge  │ warmest │      above_8_since       │ minutes │
│ varchar │ double  │ timestamp with time zone │ bigint  │
├─────────┼─────────┼──────────────────────────┼─────────┤
│ dairy   │    11.0 │ 2026-02-28 23:01:00+00   │     157 │
│ bakery  │     4.6 │ NULL                     │       0 │
│ fish    │     2.1 │ NULL                     │       0 │
└─────────┴─────────┴──────────────────────────┴─────────┘
3 rows
```

And did one of them say nothing for a while?

```sql
SELECT key, time AS last_reading, next - time AS silent
FROM (SELECT *, lead(time) OVER (PARTITION BY key ORDER BY time) AS next FROM series('fridge:*'))
WHERE next - time > INTERVAL 5 MINUTES;
```

```text
┌─────────────┬──────────────────────────┬──────────┐
│     key     │       last_reading       │  silent  │
│   varchar   │ timestamp with time zone │ interval │
├─────────────┼──────────────────────────┼──────────┤
│ fridge:fish │ 2026-02-27 02:59:00+00   │ 04:26:00 │
└─────────────┴──────────────────────────┴──────────┘
```

A week of three fridges, 29,975 readings, takes 107 KB of memory. [Averages by the hour keep themselves](docs/time-series.md#keep-the-averages-for-longer). Labels are for the `TS.` commands; in SQL there are only the name of the key, the time and the value.

</details>

<details><summary><b>Who buys, and where do they come from?</b> Events as they happen, and a board for the team</summary>

For whoever wants to know that without an analytics service. The shop writes down every step, in one line: `XADD visits * who 986 did basket came newsletter`

```sql
SELECT came, count(DISTINCT who) AS looked,
       count(DISTINCT who) FILTER (did = 'basket') AS basket,
       count(DISTINCT who) FILTER (did = 'pay') AS paid,
       round(100 * paid / looked)::INT AS percent
FROM stream('visits')
GROUP BY came ORDER BY percent DESC;
```

```text
┌────────────┬────────┬────────┬────────┬─────────┐
│    came    │ looked │ basket │  paid  │ percent │
│  varchar   │ bigint │ bigint │ bigint │ integer │
├────────────┼────────┼────────┼────────┼─────────┤
│ a friend   │    326 │    201 │    111 │      34 │
│ newsletter │    515 │    215 │    130 │      25 │
│ search     │    959 │    236 │    129 │      13 │
└────────────┴────────┴────────┴────────┴─────────┘
3 rows
```

*Pin* in the dashboard puts such an answer on a board, as a number or a chart. A click on *newsletter* in one chart, and all others show only that:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/filter-dark.png">
  <img src="docs/images/filter-light.png" alt="A board: 515 visitors, 130 paid. In the chart of where they come from, only the bar of the newsletter is in full colour; the chart of how far they get shows 515, 215 and 130">
</picture>

It asks again every few seconds, if you like. *Save as a file* makes one small file of it, which others drop on their page, and *Save as a page* one that shows the numbers as they are now, without a server. [More about boards](docs/sql.md#boards-that-filter)

</details>

<details><summary><b>May an agent answer questions about our data, without being able to change it?</b> MCP, and a user who can only read</summary>

For whoever does not want to write every question in SQL. Make a user that can only read:

```sh
bloodkv cli ACL SETUSER analyst on '>secret' '~*' +@read +sql
```

Give it to the agent:

```json
{ "mcpServers": { "shop": {
  "type": "http", "url": "http://localhost:6379/mcp",
  "headers": { "Authorization": "Bearer analyst:secret" } } } }
```

Then ask it something like "do people from the newsletter buy more?". It finds the tool `sql`, which explains how keys are tables. What it must not do is refused by the server, whatever anybody talks it into:

```sh
curl localhost:6379/del/visits -H 'Authorization: Bearer analyst:secret'
```

```text
{"error":"NOPERM User analyst has no permissions to run the 'del' command"}
```

Two things belong to it. The server needs a password (`--requirepass`), otherwise whoever leaves out the header may do everything. And the user is gone after a restart unless there is an [`aclfile`](docs/configuration.md) and `ACL SAVE`. Without a user of its own an agent can also write, and take that back: [its tools](docs/http.md#for-ai-agents).

</details>

## Examples

A board that several people move cards on at once, with a slider that shows it as it was. It is [one HTML file](examples/board.html) without a backend. To open it from the disk, start the server with `--http-origins null`:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/board-dark.gif">
  <img src="docs/images/board-light.gif" alt="Cards move in both of two windows. Then the slider in one goes back in time, and the board as it was is brought back.">
</picture>

<table>
<tr>
<td width="50%" valign="top"><a href="examples/seats.php"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/seats-dark.png">
  <img src="docs/images/seats-light.png" alt="A plan of the seats in a cinema">
</picture></a><br><b><a href="examples/seats.php">Seats</a></b> that nobody gets twice. PHP</td>
<td width="50%" valign="top"><a href="examples/chat.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/chat-dark.png">
  <img src="docs/images/chat-light.png" alt="Two people chat">
</picture></a><br><b><a href="examples/chat.html">A chat</a></b> without a backend. HTML</td>
</tr>
<tr>
<td valign="top"><a href="examples/leaderboard.go"><img src="docs/images/leaderboard.svg" alt="Eight players with their scores, and how many places each has gone up or down"></a><br><b><a href="examples/leaderboard.go">A leaderboard</a></b> that knows who is climbing. Go</td>
<td valign="top"><a href="examples/orders.rs"><img src="docs/images/orders.svg" alt="Three workers make nine orders. Bob drops one and is gone, and somebody else makes it."></a><br><b><a href="examples/orders.rs">Orders</a></b> that survive the worker who drops them. Rust</td>
</tr>
</table>

[All of them](examples), with a search that forgives typing errors, an agent's memory, a job queue, a rate-limited API, switches for features, a visitor counter, a deployment lock and the engine inside your own program.

## Speed

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/speed-dark.svg">
  <img src="docs/images/speed-light.svg" alt="Requests per second of BloodKV, Redis and Valkey in nine tests. The numbers are in docs/speed.md">
</picture>

Next to Redis 7.0 and Valkey 8.0, which are not the newest: with 32 commands at a time, simple writes run at about 3 to 4.5 times their speed, `GET` and short scripts at 1.9 to 2.7 times, and `MGET` and `MSET` with ten keys at 1.3 to 2.1 times. One at a time, it is 1.1 to 2.3 times. It loses where a script calculates a lot: about five times slower. All of this on one small machine with 4 cores, with a log on disk, and with the program that `make tuned` makes. The one from `make` is slower, above all with scripts: short ones run at about half that speed, which is little more than that of Redis.

SQL over tables takes about as long as in DuckDB: of 56 questions, 25 are answered at least as fast, 54 within three times as long, and the one in the middle takes 1.1 times as long. [The numbers, and how to get your own.](docs/speed.md)

## Can I trust it?

It is new, and so is the language it is written in, which calls itself early pre-alpha. So do not take my word for it. `tests/run.sh build/bloodkv` runs all of this. What needs a program that you do not have is left out, and it says so; [at the top of the script](tests/run.sh) stands what it takes:

| | |
|---|---|
| **Valkey's own test suite** | 54 units, about 2,900 tests, and those for its Sentinel and its cluster. Then once more with every connection encrypted |
| **Side by side with the others** | Random commands to BloodKV and to Valkey, or to Redis with its modules for search, JSON, Bloom filters and time series; every reply has to be the same |
| **DuckDB's own tests** | 1,647 files of them for SQL, and random questions to both |
| **Pulling the plug** | A simulated disk loses power at every single write, and a real server is killed again and again under load. What was acknowledged is there afterwards, and transactions are there whole or not at all. The same with three servers that follow each other and take over, and with a cluster whose slots move while servers are killed |
| **18 client libraries** | [In eight languages](docs/compatibility.md), BullMQ, Sidekiq and Celery included |
| **Nonsense** | Random arguments to every command, clients that send half a request, clients that never read |

By default it listens on your machine only, and it refuses to start on a network without a password. The engine is compiled without access to files, network or clock, and calls nothing written in C. [Encrypted connections](docs/tls.md) and [encrypted files](docs/encryption.md) are one setting away each and use OpenSSL, which is only loaded then. More in [SECURITY.md](SECURITY.md).

**What is missing,** and what is different from Redis and Valkey, [is written down](docs/compatibility.md#what-is-different).

## Help wanted

I would love to have company here. Pick whatever fits, and if you get stuck, [ask](https://github.com/qnoox/bloodkv/issues).

| You have | You could |
|---|---|
| **Ten minutes** | Run it with a program of yours, and [say how it went](https://github.com/qnoox/bloodkv/issues/new?template=tried.yml). Give the [issues](https://github.com/qnoox/bloodkv/issues) you care about a thumbs-up |
| **A machine I do not have** | [Windows](docs/install.md#windows), [many cores](https://github.com/qnoox/bloodkv/issues/14), a Raspberry Pi, a NAS, a BSD: [how did it go](https://github.com/qnoox/bloodkv/issues/new?template=tried.yml)? |
| **A favourite language** | An [example](examples), a [client library to test](tests/clients), a binding on top of the [C library](docs/embedding.md): five functions |
| **An evening** | [Good first issues](https://github.com/qnoox/bloodkv/issues?q=is%3Aopen+label%3A%22good+first+issue%22). [Your first command takes ten minutes](CONTRIBUTING.md#your-first-change-in-ten-minutes) |
| **A weekend** | What [search](docs/compatibility.md) does not have yet |
| **A suspicious mind** | Try to make it lose data |

You need not know Blood: whoever has written Rust, Go or Swift can read it, and the tests tell you when something is wrong. [How to begin](CONTRIBUTING.md).

## Documentation

- [Commands](docs/commands.md)
- [Examples](examples) in nine languages
- [Time travel](docs/time-travel.md)
- [Backups](docs/backup.md)
- [Queues, locks, limits, caches](docs/building-blocks.md)
- [Search](docs/search.md)
- [Time series](docs/time-series.md)
- [SQL and the workbench](docs/sql.md), [files as tables](docs/formats.md)
- [HTTP, live events, metrics, agents](docs/http.md)
- [Inside your program: C, Python, WebAssembly](docs/embedding.md)
- [Moving from Redis or Valkey](docs/moving.md) without a standstill
- [Replicas](docs/replication.md), and [what happens when a server fails](docs/failover.md)
- [Data on several servers](docs/cluster.md)
- [Encrypted connections](docs/tls.md), [encrypted files](docs/encryption.md)
- [Which build runs where](docs/install.md), containers and health checks
- [Settings](docs/configuration.md)
- [Compatibility](docs/compatibility.md)
- [Speed](docs/speed.md)
- [How it works](docs/internals.md)
- [The plan it was built from](docs/PRD.md), and the one for [files, SQL and a workbench](docs/PRD-analytics.md)

## Licence

MIT. [NOTICE](NOTICE) names those whose work is in here. BloodKV is not affiliated with Redis, Valkey or DuckDB. These names belong to their owners, and are here only to say what BloodKV works with.
