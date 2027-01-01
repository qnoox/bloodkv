# Replicas

A replica is a second server that holds the same data, a moment behind. It answers reads, and it takes over when the first one is gone.

```sh
bloodkv --port 7001 --dir a
bloodkv --port 7002 --dir b --replicaof "127.0.0.1 7001"
```

```
$ bloodkv cli -p 7001 set greeting hello
OK
$ bloodkv cli -p 7002 get greeting
hello
$ bloodkv cli -p 7002 set greeting bye
READONLY You can't write against a read only replica.
```

`REPLICAOF host port` does the same while a server runs. **What it held before is gone then**, as with Redis. A replica may have replicas of its own.

## When the first one is gone

Three small servers can [take care of that by themselves](failover.md). By hand it goes like this:

```sh
bloodkv cli -p 7002 replicaof no one          # this one takes changes from now on
bloodkv cli -p 7001 replicaof 127.0.0.1 7002  # the old one follows it, once it is back
```

If there are several replicas, take the one with the largest `slave_repl_offset` in `INFO replication`, and have the others follow it. They go on where they were; nothing is copied again.

If the first one can still be stopped, use `SHUTDOWN` or `SIGTERM`. It takes no more changes, waits until its replicas have everything (`shutdown-timeout`, 10 seconds at most), and only then ends. So the replica that takes over misses nothing.

## Swapping roles

To update a machine, for example, without losing a change and without stopping anything:

```sh
bloodkv cli -p 7001 failover to 127.0.0.1 7002   # without `to`: whichever replica is up to date first
```

It answers `OK` at once. Changes then wait until the replica has everything, which takes a few milliseconds if it keeps up. It takes over, and the server that led until now follows it. Clients that waited get `READONLY`, or are told where to go, see below. `master_failover_state` in `INFO replication` is `no-failover` again when that is done. Any other replicas stay with the server they follow until they are told otherwise.

| | |
|---|---|
| `FAILOVER TIMEOUT 1000` | gives up after a second, and takes changes again |
| `FAILOVER TO host port FORCE TIMEOUT 1000` | after a second, hands over even though the replica does not have everything |
| `FAILOVER ABORT` | calls it off |

When the replica refuses to take over, or cannot be reached any more, all stays as it was. At no time do both take changes.

## Clients that find their way

A client that sends `CLIENT CAPA REDIRECT` gets `REDIRECT host:port` from a replica in place of data, unless it has said `READONLY`. While roles are swapped, its commands wait until it is clear where they belong. The client libraries of Valkey know how to handle that.

What is published with `PUBLISH` or `SPUBLISH` reaches the clients of all replicas, after the changes made before it.

## What can get lost

A client gets its `OK` before the replica has the change, usually about a millisecond before. If the machine dies in between, that change is not on the replica. A replica keeps up with a busy server: on a small machine with 4 cores that both had to share, it was a tenth of a second behind at most while 1.6 million changes a second came in.

There are three ways to want more:

| | |
|---|---|
| `WAIT 1 100` | after a change that matters: answers how many replicas have it, after 100 ms at the latest |
| `WAITAOF 1 1 100` | the same, but it has to be on their disks, and on this one |
| `min-replicas-to-write 1` | refuses changes while there is no replica less than `min-replicas-max-lag` seconds behind |

A replica never shows half a transaction, nor half an `MSET`.

**When the disk of the primary is full,** it refuses changes, but what it had already said yes to still reaches the replicas, from memory. So one of them can take over with everything, by hand or [by itself](failover.md).

## A short interruption, and a long one

A replica is sent the log, the same one that is on the disk. When the connection breaks, or the replica is restarted, it says how far it has got, and is sent what followed. That works for as long as the log goes back: a day or 1 GB, unless [`history-hours` and `history-bytes`](configuration.md) say otherwise. A slow replica costs the primary 8 MB of memory at most, and what is published while it does not listen; with too much of that it is cut off, see `client-output-buffer-limit`.

If it was away for longer, or has changes that the primary does not have, it gets a copy of everything. It answers with its old data until the copy has arrived. While it loads that, it answers `LOADING`, as Redis does: a few milliseconds for a small amount of data, longer for a large one. Nobody ever sees half a copy.

Replicas keep their own log, so [time travel](time-travel.md) works there, too: `HISTORY` and `ASOF` need not burden the primary. A copy brings no past with it; from then on they remember, and `history_since` in `INFO persistence` says [since when](time-travel.md#since-when).

**With `appendonly no`** there is a log only while there are replicas, and it begins with a snapshot. So when such a server crashes and comes back, it still has its data. Otherwise its replicas would lose everything, too. A replica without a log keeps the last 10 MB of changes in memory. Should it take over, the others go on from there.

## Settings

| Setting | Default | |
|---|---|---|
| `replicaof` | none | `"host port"`: whom to follow |
| `masterauth`, `masteruser` | none | The password for that server, and the user. It has to be allowed the command `FOLLOW` |
| `tls-replication` | `no` | Whether to [encrypt](tls.md#replicas) the connection to that server |
| `replica-serve-stale-data` | `yes` | `no` refuses to answer while the connection is down |
| `min-replicas-to-write`, `min-replicas-max-lag` | `0`, `10` | See above |
| `shutdown-timeout` | `10` | Seconds to wait for replicas when stopping. `SHUTDOWN NOW` does not wait |
| `repl-timeout` | `60` | After so many seconds of silence either side gives up on the other |
| `repl-backlog-size` | `10mb` | How much is kept in memory for others that follow: by a replica with `appendonly no` for the case that it takes over, and by a primary while it cannot write to its disk |
| `client-output-buffer-limit` | `slave 256mb 64mb 60` | With the class `slave` or `replica`: a replica that leaves more than this lying is cut off. It comes back by itself |
| `repl-backlog-ttl` | `3600` | With `appendonly no` there is a log only for the replicas. It is kept for so many seconds after the last one has left |
| `replica-priority` | `100` | Which replica [takes over](failover.md) first: the one with the lowest number. `0` never does |
| `replica-announce-ip`, `replica-announce-port` | none | The address others are told, when there is a translation in between |

The names with `slave` and, for the password, `primary` work as well.

`INFO replication`, `ROLE` and `CLIENT LIST TYPE replica` say who follows whom, and how far behind. For Prometheus there are `bloodkv_replica_up`, `bloodkv_replica_lag_seconds` and, on the other side, `bloodkv_master_link_up` in `/metrics`. `master_repl_offset` counts steps of the log, not bytes: it is there to be compared.

## What is different from Redis

- Redis and Valkey cannot follow BloodKV. BloodKV can follow them, [to move over](moving.md).
- Replicas never take changes: `replica-read-only no` is refused.
- Users and settings are not copied. Functions are.
- A replica clears away keys whose time is up by itself, as soon as it has every change from before that time. It does not wait for the primary to do so.
- The connection is only encrypted with `tls-replication yes`. Without it, use a private network or a tunnel between machines.
