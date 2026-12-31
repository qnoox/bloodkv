# Moving from Redis or Valkey

BloodKV can follow a running Redis or Valkey server as if it were one of its replicas. It takes over all the data, then every change, while your programs go on as before. When you are ready, you switch. Writing pauses for a moment, 10 to 20 ms in the example below, and nothing gets lost.

![Somebody writes to Redis all the time. BloodKV follows, takes over, and writing goes on with it after a few milliseconds.](images/moving.svg)

To see that on your machine: [`examples/moving.sh`](../examples/moving.sh). Only want to look at what is in your Redis? `bloodkv open redis://...` shows it in the browser, [without moving anything](open.md).

## How to do it

**1. Follow.** Start BloodKV next to the old server, which knows nothing about it and needs no change:

```sh
bloodkv --port 6380 --replicaof "10.0.0.5 6379" --masterauth secret
```

```
connected to 10.0.0.5:6379, which is Redis or something like it: getting a copy of everything
took over 1105209 keys from Redis 7.0.15 at 10.0.0.5:6379 in 880 ms, and follow it from now on
```

**2. Look around.** As long as you like: days, if you want. Send it the reads of one of your programs. `INFO replication` says how it is going:

| | |
|---|---|
| `master_link_status` | `up` when it has everything and follows |
| `slave_repl_offset` | How far it is. The old server has the same number in its `master_repl_offset` |
| `master_commands_left_out` | How many changes could not be made here, and `master_last_left_out` the last one with the reason. **It should be 0** |
| `master_values_left_out` | What was in the copy and does not exist here |

**3. Switch.**

```sh
# The old one takes no more changes, but still answers reads
redis-cli -h 10.0.0.5 config set min-replicas-to-write 99

# Wait until slave_repl_offset is what the old one has as master_repl_offset
bloodkv cli -p 6380 info replication

# From here on this one takes changes
bloodkv cli -p 6380 replicaof no one
```

Then point your programs to the new address. [The example](../examples/moving.sh) does these three steps in 10 to 20 ms.

Changed your mind before that? `config set min-replicas-to-write 0` on the old server, and all is as it was. BloodKV never writes to it. Later it takes an export, see [below](#going-back).

## What comes along

All the data in all databases, with the time each key and each field of a hash has left, functions, and what is published. Then every change, transactions and scripts included; a transaction arrives whole. Keys disappear when the old server says so, exactly as with its own replicas.

If the connection breaks, or BloodKV loses it for a while, it goes on where it was, as long as the old server remembers that (`repl-backlog-size` there). Otherwise it gets a new copy. **After a restart of BloodKV it always does.** Until the copy is there, it answers with what it had.

Not along come:

- **Settings and users.** BloodKV reads the same config file, and the same `ACL SETUSER` lines.
- **What does not exist here:** the data of modules other than JSON, vector sets, RedisBloom and RedisTimeSeries, and commands and kinds of values that Redis or Valkey got lately. The server names each of them once in its output, counts all of them, and goes on.
- **Search indexes** of RediSearch. Send the same `FT.CREATE` once BloodKV is on its own; the documents are there, and an index of a million small ones is built in less than a minute, while others go on writing.
- **What `VADD` changes in an element that is there already**, while BloodKV follows a Redis. Redis 8.12 does not tell its replicas about that, not even its own.
- **When somebody read a t-digest.** That decides which of its points are merged, and Redis does not tell its replicas. So quantiles may differ a little, as they do between Redis and its own replicas.
- **`SCRIPT LOAD`.** Client libraries send a script again by themselves when a server does not know it.

What BloodKV held before is gone when it begins to follow, though [`ASOF`](time-travel.md) can still look at it.

## Good to know

- **A password, a user:** `masterauth`, and `masteruser` if it is not the default one. That user needs `+psync +replconf +ping` and no more.
- **TLS:** `--tls-replication yes`, see [encrypted connections](tls.md#replicas).
- **More than 16 databases** on the old server: start BloodKV with as many, `--databases 32`. It says so if they do not suffice.
- **It costs the old server** what a new replica costs: a `fork` and the traffic of one copy, best not at the busiest hour. Some wait 5 seconds before they begin, in case another replica comes along (`repl-diskless-sync-delay`).
- **Replicas of BloodKV** can be there from the start, `--replicaof` with its address. So you switch to a pair at once.
- **Sentinels** of the old server see BloodKV as one more replica, with priority 0. So they never pick it by themselves. If another server takes over there, they tell BloodKV, and it goes on where it was.
- **After the switch, have them forget it:** `SENTINEL REMOVE name` on each of them. They would take BloodKV for a replica that has lost its way, and make it one again a few seconds later. Between Redis servers that costs everything written since the switch. BloodKV does not let them, and says so in its output, but only you can tell them to stop trying.
- **A cluster:** BloodKV joins it, as a replica of each primary, and then takes over. [How](cluster.md#moving-in-from-a-valkey-or-redis-cluster).
- **A hosted service** may not allow it. Google Memorystore and Azure Managed Redis, for example, block `PSYNC`. Take a snapshot there, and start with that file, see below.

## With a file instead

```sh
bloodkv --import dump.rdb          # the folder has to be empty
```

That is all it takes when a short standstill does no harm: stop writing, `SAVE` on the old server, and start BloodKV with its file. `bloodkv open dump.rdb` [only shows what is in it](open.md#a-file).

## Going back

```sh
bloodkv cli shutdown               # it can also stay on, but then the last second may be missing
bloodkv export dump.rdb            # reads the files in ./bloodkv-data, or in --dir FOLDER
```

Redis and Valkey load this file from 7.2 on. **Redis 7.0 and older cannot read it.** Not everything goes along, and the command says how many keys it left out:

- vector sets, queues, locks, tables, and hashes with fields that run out,
- JSON documents, filters, estimates, time series and suggestions, unless you say `--modules`. Then only a server with those modules can read the file.

## How sure is that?

[`tests/moving.py`](../tests/moving.py) sends random commands of every kind to a real server, thousands a second, with transactions, scripts, and keys that live for milliseconds. Meanwhile it breaks the connection again and again and kills BloodKV. In the end, every key has to be the same on both. That holds with Redis 7.0 and 8.12, and with Valkey 8.0 and 9.1.

It has found a few things that Redis does not tell its replicas, its own ones included, and so not BloodKV either: in some cases how often an entry of a stream was delivered and how many a group has read, consumers that have nothing to do, and the empty string that `BITFIELD ... OVERFLOW FAIL` makes when nothing fits.

On a small machine with 4 cores that both had to share, BloodKV took over 1.1 million keys in 0.9 seconds and then kept up with 496,000 `SET` a second. A change is usually there after 0.2 ms.
