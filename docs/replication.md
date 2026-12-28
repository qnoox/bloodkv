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

Nothing happens by itself: somebody, or some script, decides.

```sh
bloodkv cli -p 7002 replicaof no one          # this one takes changes from now on
bloodkv cli -p 7001 replicaof 127.0.0.1 7002  # the old one follows it, once it is back
```

If there are several replicas, take the one with the largest `slave_repl_offset` in `INFO replication`, and have the others follow it. They go on where they were; nothing is copied again.

To swap roles on purpose, stop the first one with `SHUTDOWN` or `SIGTERM`. It takes no more changes, waits until its replicas have everything (`shutdown-timeout`, 10 seconds at most), and only then ends. So the replica that takes over misses nothing.

## What can get lost

A client gets its `OK` before the replica has the change, usually about a millisecond before. If the machine dies in between, that change is not on the replica. A replica keeps up with a busy server: on a small machine with 4 cores that both had to share, it was a tenth of a second behind at most while 1.6 million changes a second came in.

There are three ways to want more:

| | |
|---|---|
| `WAIT 1 100` | after a change that matters: answers how many replicas have it, after 100 ms at the latest |
| `WAITAOF 1 1 100` | the same, but it has to be on their disks, and on this one |
| `min-replicas-to-write 1` | refuses changes while there is no replica less than `min-replicas-max-lag` seconds behind |

A replica never shows half a transaction, nor half an `MSET`.

## A short interruption, and a long one

A replica is sent the log, the same one that is on the disk. When the connection breaks, or the replica is restarted, it says how far it has got, and is sent what followed. That works for as long as the log goes back: a day or 1 GB, unless [`history-hours` and `history-bytes`](configuration.md) say otherwise. There is no buffer in memory to be sized, and a slow replica costs the primary 8 MB of memory at most.

If it was away for longer, or has changes that the primary does not have, it gets a copy of everything. It answers with its old data until the copy has arrived. While it loads that, it answers `LOADING`, as Redis does: a few milliseconds for a small amount of data, longer for a large one. Nobody ever sees half a copy.

Replicas keep their own log, so [time travel](time-travel.md) works there, too: `HISTORY` and `ASOF` need not burden the primary. A copy brings no past with it; from then on they remember.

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
| `repl-backlog-ttl` | `3600` | With `appendonly no` there is a log only for the replicas. It is kept for so many seconds after the last one has left |
| `replica-announce-ip`, `replica-announce-port` | none | The address others are told, when there is a translation in between |

The names with `slave` and, for the password, `primary` work as well.

`INFO replication`, `ROLE` and `CLIENT LIST TYPE replica` say who follows whom, and how far behind. For Prometheus there are `bloodkv_replica_up`, `bloodkv_replica_lag_seconds` and, on the other side, `bloodkv_master_link_up` in `/metrics`. `master_repl_offset` counts steps of the log, not bytes: it is there to be compared.

## What is different from Redis

- Both sides have to be BloodKV. To move over from Redis or Valkey, use `bloodkv --import dump.rdb`.
- Replicas never take changes: `replica-read-only no` is refused.
- What is published with `PUBLISH` stays on the server where it was published.
- Users and settings are not copied. Functions are.
- A replica clears away keys whose time is up by itself, as soon as it has every change from before that time. It does not wait for the primary to do so.
- There is no Sentinel support and no `FAILOVER` command yet.
- The connection is not encrypted. Between machines, use a private network or a tunnel.
