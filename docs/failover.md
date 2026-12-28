# When a server fails

`bloodkv sentinel` starts a small server that holds no data. It watches a primary and its [replicas](replication.md). When the primary is gone, it has a replica take over, and tells clients where to go. Run three of them, on three machines: they decide together, so that one with a bad network cannot do it alone.

They speak the protocol of Redis Sentinel and Valkey Sentinel. Clients and tools that know those work without a change, and you can mix them in one group.

## Try it

A primary, two replicas and three Sentinels, all on one machine:

```sh
bloodkv --port 7001 --dir a &
bloodkv --port 7002 --dir b --replicaof "127.0.0.1 7001" &
bloodkv --port 7003 --dir c --replicaof "127.0.0.1 7001" &

for n in 1 2 3; do
  cat > s$n.conf <<END
port 2700$n
sentinel monitor main 127.0.0.1 7001 2
sentinel down-after-milliseconds main 5000
sentinel failover-timeout main 60000
END
  bloodkv sentinel s$n.conf &
done
```

`main` is a name of your choice. The `2` is the quorum: so many Sentinels have to agree that the primary is gone. You need not tell them about the replicas, nor about each other. They find out, and write it into their files.

```
$ bloodkv cli -p 27001 sentinel ckquorum main
OK 3 usable Sentinels. Quorum and failover authorization can be reached
```

Now kill the first server with `kill -9`, and ask again a few seconds later:

```
$ bloodkv cli -p 27002 sentinel get-primary-addr-by-name main
127.0.0.1
7003
```

Start it again, and it becomes a replica of the new primary. It gets only what it missed.

## Clients

A client is given the Sentinels, not the server. It asks one of them where the primary is, and again when the connection breaks:

```python
# pip install redis
from redis.sentinel import Sentinel
db = Sentinel([("127.0.0.1", 27001), ("127.0.0.1", 27002), ("127.0.0.1", 27003)]).master_for("main")
db.set("greeting", "hello")
```

```js
// npm install ioredis
import Redis from "ioredis";
const sentinels = [27001, 27002, 27003].map((port) => ({ host: "127.0.0.1", port }));
const db = new Redis({ sentinels, name: "main" });
```

```go
// go get github.com/redis/go-redis/v9
db := redis.NewFailoverClient(&redis.FailoverOptions{MasterName: "main", SentinelAddrs: []string{":27001", ":27002", ":27003"}})
```

For a few seconds there is no primary, and commands fail. Have your program try again.

## What happens, and when

1. Each Sentinel sends `PING` once a second. When there has been no good answer for `down-after-milliseconds`, it takes the primary for dead.
2. When as many as the quorum say so, they elect one among them. More than half of **all** Sentinels have to vote for it, whatever the quorum is. So with a network that is split in two, only one side can act, or none.
3. That one picks a replica: the lowest `replica-priority` that is not `0`, then the one that has the most. It takes over at once, and the others follow it.

In the example that takes the five seconds, and about one more.

A server that is there but cannot do its work counts as gone as well. When its **disk is full** and it refuses changes, `PING` says so, and another takes over. It has everything that was acknowledged, even what did not fit on that disk.

## What can get lost

The same as with any takeover: what the primary had acknowledged in the last moment, and no replica had yet, [usually about a millisecond](replication.md#what-can-get-lost). `WAIT 1 100` after a change that matters tells you that it is safe. The tests kill primaries under load and look for every change confirmed that way.

A primary that was cut off, and not dead, goes on taking changes until it hears of the new one. Then it follows that one, and those changes are gone. `min-replicas-to-write 1` on the servers ends this after `min-replicas-max-lag` seconds: without a replica it refuses changes.

## Settings

They stand in the file. A Sentinel changes that file itself, so it has to be allowed to write there. It keeps your comments and the order.

| | Default | |
|---|---|---|
| `sentinel monitor name host port quorum` | | What to watch. One Sentinel can watch several primaries |
| `sentinel down-after-milliseconds name` | `30000` | How long without an answer until it counts as gone |
| `sentinel failover-timeout name` | `180000` | Twice that has to pass before the same primary is tried again |
| `sentinel parallel-syncs name` | `1` | How many replicas at once are sent to the new primary |
| `sentinel auth-pass name`, `sentinel auth-user name` | none | The password of the servers, and the user |
| `sentinel notification-script name`, `sentinel client-reconfig-script name` | none | A program to run when something happens, and one when the primary is another |
| `sentinel rename-command name from to` | none | If a command has another name there |
| `requirepass`, or `sentinel sentinel-pass` | none | A password for the Sentinel, which the others need as well. Give all of them the same |
| `sentinel resolve-hostnames`, `sentinel announce-hostnames` | `no` | Names instead of addresses |
| `sentinel announce-ip`, `sentinel announce-port` | none | The address others are told, as with Docker |
| `port`, `bind`, `dir` | `26379`, see below, `.` | |

**Several machines.** A Sentinel must be reachable for the others. Without `bind`, it listens on all addresses as soon as it has a password, or with `protected-mode no` in a network you trust. Otherwise it listens on its own machine only, and says so.

**Encryption.** With `tls-replication yes` and the [certificates](tls.md#replicas), it talks to servers and other Sentinels encrypted. `tls-port` in place of `port` has it accept nothing else.

**On the servers** `replica-priority 0` keeps a replica from ever taking over, and with `replica-announced no` the Sentinels do not show it.

## Commands

All of `SENTINEL HELP`. The most useful ones:

| | |
|---|---|
| `SENTINEL PRIMARY name`, `REPLICAS name`, `SENTINELS name` | What it knows |
| `SENTINEL GET-PRIMARY-ADDR-BY-NAME name` | Where the primary is now |
| `SENTINEL CKQUORUM name` | Whether a takeover would work. Good for monitoring |
| `SENTINEL FAILOVER name` | Do it now, without asking the others. To update a machine, `FAILOVER` on [the server itself](replication.md#swapping-roles) is better: it loses nothing |
| `SENTINEL SET name option value` | Changes a setting, on this Sentinel only |
| `SENTINEL RESET pattern` | Forgets replicas and Sentinels that are gone for good |
| `PSUBSCRIBE *` | Tells you all that happens, `+switch-master` above all |

`master` in place of `primary`, and `slaves` in place of `replicas`, work as well.

## How it is tested

- The rules are a package without network or clock. A simulation runs them with made-up servers that die, hang and lose their connections, thousands of times. No two Sentinels ever win the same election.
- Valkey's own tests for its Sentinel, all 17 groups. With BloodKV as Sentinel, as server and as both, each also mixed with Valkey, plain and encrypted.
- Real servers are killed and stopped under load, and redis-py, ioredis, node-redis, go-redis and redis-rb have to find the new primary.
