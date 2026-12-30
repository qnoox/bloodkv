# Data on several servers

In a cluster, every server holds a part of the data. There is room for more than one machine has, and more of them do the work. When one of them dies, a replica takes its place.

BloodKV speaks the cluster protocol of Valkey and Redis. Client libraries work as they are, so does `valkey-cli --cluster`, and a BloodKV can join a cluster of real Valkeys.

You may not need it. One BloodKV uses all cores, and [a replica and three Sentinels](failover.md) keep a service running. A cluster is for data that does not fit into the memory of one machine.

## Try it

Six servers on one machine: three that share the data, and a replica for each of them.

```sh
for p in 7001 7002 7003 7004 7005 7006; do
  mkdir -p node-$p
  bloodkv --port $p --dir node-$p --cluster-enabled yes &
done
valkey-cli --cluster create 127.0.0.1:700{1..6} --cluster-replicas 1
```

The folders have to be there: with `--cluster-enabled yes`, the server does not make them. `valkey-cli` comes with Valkey, `redis-cli` does the same. It shows its plan and waits for a `yes`. Then:

```
$ bloodkv cli -c -p 7001
127.0.0.1:7001> set user:1 Ada
OK
127.0.0.1:7003> get user:1
"Ada"
```

`-c` goes to the server that has the key. Without it you are told who that is: `MOVED 10778 127.0.0.1:7002`.

On several machines, let the servers listen for the others, with a password: `--bind '*' --requirepass secret --masterauth secret`. Every server has a second port that only the others use, 10,000 above the first one: 17001 for 7001. Both have to be open between them. **Whoever reaches that second port can do anything to the cluster**: keep it inside your network, or [encrypt it](#encrypted).

## Clients

They ask one server who has what, and then talk to the right one themselves:

```python
# pip install redis
from redis.cluster import RedisCluster
db = RedisCluster(host="127.0.0.1", port=7001)
db.set("greeting", "hello")
```

```js
// npm install ioredis
import Redis from "ioredis";
const db = new Redis.Cluster([{ host: "127.0.0.1", port: 7001 }]);
```

```go
// go get github.com/redis/go-redis/v9
db := redis.NewClusterClient(&redis.ClusterOptions{Addrs: []string{":7001", ":7002"}})
```

## Which key is where

The name of a key decides its **slot**, one of 16,384, and each slot belongs to one server. Commands with several keys, transactions and scripts need all of their keys in one slot; otherwise the answer is `CROSSSLOT`. Put the part that keys have in common in braces, then only that part counts: `{user:1}:name` and `{user:1}:cart` are always together.

A cluster has one database, `0`. `cluster-databases` allows more.

## More servers, or fewer

```sh
mkdir node-7007
bloodkv --port 7007 --dir node-7007 --cluster-enabled yes &
sleep 1
valkey-cli --cluster add-node 127.0.0.1:7007 127.0.0.1:7001
sleep 5          # until all have heard of it; before that, the next one ends with "Unknown node"
valkey-cli --cluster rebalance 127.0.0.1:7001 --cluster-use-empty-masters
```

Slots move while clients read and write. To take a server out, move its slots away first, `--cluster rebalance ... --cluster-weight ID=0`, and then `--cluster del-node`. `check` says whether everything is in order, and `fix` finishes a move that was interrupted.

A key is deleted from its old server only once the new one has it, and one of the new one's replicas, too, if one is there and answers within half a second. The tests move slots while clients count things, kill servers in the middle of it, and look whether a single count is missing.

`fix` should not run while a primary is gone and its replica has not taken over yet: it cannot see the keys that are there.

## When a server fails

1. The others notice that it does not answer, after `cluster-node-timeout`, which is 15 seconds. More than half of the primaries have to agree.
2. They elect the replica that has the most, and it takes over within a moment. Clients hear of it from whatever server they ask.
3. When the old one is back, it becomes a replica.

This needs **at least three primaries**: with two, neither of them is more than half. A primary that can reach only a minority stops answering, so that two never take changes for the same key for long. A primary that lost all its replicas gets one from another that has several.

Until the replica has taken over, no key can be read or written on any server, since a part is missing. `cluster-require-full-coverage no` keeps the rest going.

What can get lost is the same as with [Sentinel](failover.md#what-can-get-lost): what the primary had acknowledged in the last moment, and no replica had yet. `WAIT 1 100` after a change that matters tells you that it is safe.

To stop a server for an update, use `bloodkv cli -p 7001 shutdown failover`. It hands over to a replica first, and clients wait a few milliseconds instead of seconds. `shutdown-on-sigterm failover` has every `systemctl stop` do this. `SHUTDOWN SAFE` refuses when the slots would be without a server. `CLUSTER FAILOVER`, sent to a replica, has the two swap places, and loses nothing.

## Moving in from a Valkey or Redis cluster

Server by server, while it is used. Add a BloodKV as a replica for each primary, wait until it is up to date, and have it take over:

```sh
mkdir new-1
bloodkv --port 7101 --dir new-1 --cluster-enabled yes &
valkey-cli --cluster add-node 127.0.0.1:7101 127.0.0.1:7001 --cluster-replica --cluster-master-id ID-OF-7001
bloodkv cli -p 7101 info replication             # wait for master_link_status:up
bloodkv cli -p 7101 cluster failover
valkey-cli --cluster del-node 127.0.0.1:7101 ID-OF-7001
```

**There is no way back in the same manner.** A BloodKV follows a Valkey, but a Valkey cannot follow a BloodKV: after the takeover, the old primary is a replica that gets nothing new. Remove it, and give the new primary a BloodKV as a replica. Slots can move in both directions, though, as long as both sides can read the format: Valkey 8 and Redis 7 read what BloodKV writes, except for kinds of values that they do not have.

A single server that is not in a cluster can become one: start it with `--cluster-enabled yes`, and it owns the slots of all keys it has. Give it the rest with `CLUSTER ADDSLOTS`, add others, and rebalance. Keys in other databases than `0` need `--cluster-databases`. Without the setting it is a single server again, with everything that it has.

## Encrypted

With `tls-cluster yes`, the second port is encrypted, and only those with a certificate of your authority can join. Keys that move are encrypted as well; what goes to replicas is with `tls-replication yes`. See [encrypted connections](tls.md) for `tls-cert-file`, `tls-key-file` and `tls-ca-cert-file`.

## Settings

The names, defaults and meanings are those of Valkey.

| | Default | |
|---|---|---|
| `cluster-enabled` | `no` | Only at the start |
| `cluster-node-timeout` | `15000` | Milliseconds until a server that does not answer counts as gone |
| `cluster-config-file` | `nodes.conf` | What the server knows of the others, in its folder. It writes this file itself. Do not copy it to another server |
| `cluster-port` | port + 10000 | The second port |
| `cluster-announce-ip`, `-port`, `-tls-port`, `-bus-port`, `-hostname` and others | none | What to tell the others and the clients, for containers and NAT |
| `cluster-preferred-endpoint-type` | `ip` | `hostname` gives clients the names |
| `cluster-require-full-coverage` | `yes` | Whether everything stops when a slot has no server |
| `cluster-allow-reads-when-down` | `no` | Whether what is there can be read then |
| `cluster-replica-validity-factor` | `10` | A replica that has been cut off for so many timeouts does not take over. `0`: it always may |
| `cluster-replica-no-failover` | `no` | This replica never takes over by itself |
| `cluster-allow-replica-migration`, `cluster-migration-barrier` | `yes`, `1` | Whether a replica may go to a primary that has none, and how many its own one keeps |
| `cluster-databases` | `1` | |
| `cluster-link-sendbuf-limit` | none | How much may wait to be sent to another server before the connection is closed |
| `cluster-manual-failover-timeout`, `cluster-blacklist-ttl`, `cluster-allow-pubsubshard-when-down`, `cluster-slot-stats-enabled`, `availability-zone` | as in Valkey | |
| `cluster-config-save-behavior` | `sync` | What to do when `nodes.conf` cannot be written. With `sync`, the server says so, tells the others nothing any more, and its replica takes over (Valkey stops the server). With `best-effort`, it goes on, and a restart may forget something |

## What is different

- Four rare cases in which confirmed changes could get lost when servers fail while slots move are closed. Going by its source, Valkey 8.0 has them. A key that moves is only deleted once a replica of the new server has it, too: when that server falls silent before it has said so, `MIGRATE` ends with `IOERR` and the key stays. A primary that was away does not finish a move on its own word, but asks the others first. A slot stays where it was brought, also when the old owner still claims it. And when a primary has taken an epoch while nobody could hear it, and its replica was elected in the same one, the elected one is right.
- For two seconds after a start, `CLUSTER SETSLOT ... NODE` with the server's own name can answer `TRYAGAIN`, until it has heard who has its slots now.
- `MIGRATE` does not run inside `MULTI` or a script.
- While one key moves, it can be read, but not written: whoever wants to write it waits. For a key of usual size that is less than a millisecond.
- `CLUSTER SLOT-STATS` counts keys, not time and traffic.
- Not there: moving whole slots as Valkey 9 does it (`CLUSTER MIGRATESLOTS`, `CANCELSLOTMIGRATIONS`, `GETSLOTMIGRATIONS`), and `CLUSTERSCAN`. `valkey-cli --cluster` does not need them.
- SQL asks one server about the keys it has. A question about a [table](sql.md#tables) goes to where that is: the others answer `MOVED`, as for any key, and clients for clusters follow. Tables that are asked about together need the same `{tag}` in their names.
- The past stays where it was made: `HISTORY`, `ASOF` and `REVERT` know what happened to a key on this server, not what happened elsewhere before its slot came here.
- `bloodkv sentinel` is for servers without a cluster. `REPLICAOF` is refused in one; `CLUSTER REPLICATE` does this.
- [Encrypted files](encryption.md): `nodes.conf` is not encrypted. It holds addresses and slots, no keys and no passwords.
