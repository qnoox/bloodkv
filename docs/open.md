# Looking into a Redis or Valkey you have

```sh
bloodkv open redis://10.0.0.5:6379
```

```
Password (you will not see it while you type):
Redis 7.0.15 at 10.0.0.5:6379 has 141,668 keys and uses 35 MB.
All of it is copied into the memory of this computer: up to twice as much as there, and several times that while you ask. 12 GB are free.
Your data there is not changed. That server has to make the copy once, as it does for a new replica.
Waiting for the copy ...
Getting the copy ...
Putting it in place ...
Got 141,668 keys, 18 MB, after 5.3 seconds.
Open http://127.0.0.1:41233/#key=...
Ctrl and C ends it. Nothing is kept.
```

The browser opens when all of it is there: every key, questions in [SQL](sql.md) over all of them, charts, and what changes from now on, with a [timeline](time-travel.md) for each key. You look at a copy on your computer, not at the server, so no question of yours can slow that down.

- **It is read only.** Nobody can write into the copy, and nothing is ever written to your server.
- **It follows.** Whatever changes over there is here a moment later.
- **It is gone afterwards.** Ctrl and C, a closed terminal, or an error: the copy goes away with the program.

## The address

`redis://user:password@host:port/db`, as `bloodkv cli -u` takes it, too. `rediss://` is with encryption. `valkey://` and `valkeys://` mean the same. All databases are copied, and `/5` only says which one you see first.

**The password** is best left out: then you are asked for it. Or put it into the variable `BLOODKV_PASSWORD`. In the address it works as well, but there it stays in the history of your terminal, and others on your computer can see it in the list of programs. The copy never shows it, not even in `CONFIG GET`.

**Certificates** are checked with those that your system trusts. For others there is `--tls-ca-cert-file ca.crt`, and the [other settings](tls.md) for those who need a certificate of their own.

## A file

```sh
bloodkv open dump.rdb
```

An `.rdb` file that Redis or Valkey wrote, under any name. The file is only read. Keys whose time has run out since it was written are not shown, and it says how many those are. When a part is missing or a byte is wrong, it says so and shows nothing.

## What it costs your server

The same as one new replica, once: a `fork`, and the traffic of one copy. Some wait 5 seconds before they begin, in case a replica comes along (`repl-diskless-sync-delay`). After that it gets every change once more over the network.

**It does not count as a replica.** `WAIT` never counts it. `min-replicas-to-write` counts it for about eleven seconds after the copy, and not after that. A Sentinel does not see it, and never makes it the new primary. When your server is told to stop, this copy lets go of it at once, so nothing has to wait for it.

What your server hears from it is `AUTH`, `INFO`, `REPLCONF`, `SYNC` and `PSYNC`, and nothing else. The tests write down every word.

- **There is a replica?** Take that one, and the primary has nothing to do with it.
- **When a copy breaks off twice,** it does not ask for a third and says why.
- **When very much changes,** more than your computer can take in, your server closes the connection at its own limit (`client-output-buffer-limit`). Up to there it keeps what has not been sent in its memory, 256 MB by default.

## Which rights it needs

```
ACL SETUSER looker on >secret +sync +psync +replconf +info
```

- Without `+info` nobody can tell how large it is, and it asks before it copies.
- Without `+sync` it takes `+psync`, but then it does count as a replica. So it refuses if your server wants enough replicas for every change (`min-replicas-to-write`).
- **Many hosted servers** forbid both. Then have the service write a backup, download that `.rdb` file, and open it.

## What it costs your computer

Memory for all the data: 1.4 to 1.9 times what the server says it uses, in the examples below. Questions in SQL take more for as long as the program runs. With a million short values that was up to nine times what the server uses, and `--sql-memory` limits it.

| | A shop, 141,668 keys | A million short values and small hashes |
|---|---|---|
| Used by Redis 7.0.15 | 35 MB | 127 MB |
| Until the browser opens | 0.5 s | 2.1 s |
| Memory here | 66 MB | 173 MB |
| After a few questions over all keys | 172 MB | 713 MB |
| Longest time that a `GET` on the server took meanwhile | 2.8 ms | 3.2 ms |
| Room on the disk | 20 MB | 64 MB |

That is on one machine with 4 cores for both servers, without the 5 seconds that the server may wait.

Above 1 GB, or above a quarter of the memory that is free, it asks first. What does not fit is refused, and a copy that turns out to be larger stops at the limit.

| | |
|---|---|
| `--yes` | Copy it, however much it is. For scripts, where nobody can be asked |
| `--maxmemory 8gb` | How much the copy may take. Otherwise it is nine tenths of what is free |
| `--any-size` | No limit, even if it does not fit into the memory that is free |
| `--no-browser` | Only print the address |

The timeline needs room on the disk, in a folder of its own among the temporary files (`TMPDIR` names another place): about 1 GB at most, or what `--history-bytes` says. All of it is encrypted with a key that is only in the memory of the program. If that is killed the hard way, the folder stays, but nobody can read it, and the next `bloodkv open` removes it.

## Good to know

- **When your server goes away,** what you have stays, and `INFO replication` says since when nothing new came. It tries again until the server is back, and then gets only what it missed, if that is still known there.
- **The time before is not known.** The timeline begins with the copy. A question about an earlier time is an error, not a zero.
- **What does not exist here** is left out and named, like the data of some modules. [The list](moving.md#what-comes-along).
- **One of a cluster** has only its part of the keys, and that is what you see.
- **On a computer that several people use,** take `--no-browser`, and paste the link it prints into your browser. Otherwise the browser is started with that link, password included, on its command line, and others there can see it in the list of programs.
- **To stay with BloodKV** instead of only looking: [moving over](moving.md).
