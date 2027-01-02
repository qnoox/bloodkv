# Settings

Three ways, all with the same names as `CONFIG GET *` shows:

```sh
bloodkv --port 7000 --maxmemory 1gb --requirepass secret
bloodkv bloodkv.conf --port 7000            # a file, and then what differs
bloodkv cli config set maxmemory 2gb        # while it runs; `config rewrite` keeps it
```

The file may also come as `--config bloodkv.conf`, anywhere among the settings, as in `bloodkv --port 7000 --config bloodkv.conf`. Either way the command line wins over the file, and `config rewrite` writes to that file. There is one file; others go into it with `include other.conf`.

There is nothing you have to set. By default BloodKV listens on `127.0.0.1:6379`, keeps its files in `./bloodkv-data`, syncs them every second, and uses all cores.

| Setting | Default | |
|---|---|---|
| `port`, `bind` | `6379`, `127.0.0.1` | `port 0` listens on no network port. `bind` takes several addresses, `*` for all of IPv4 and `::*` for all of IPv6. One with a `-` in front may be missing |
| `unixsocket`, `unixsocketperm` | none, `700` | A socket in the file system, for programs on the same machine |
| `tls-port`, `tls-cert-file`, `tls-key-file` and others | none | See [encrypted connections](tls.md) |
| `requirepass` | none | The password of the user `default`. Other machines are only let in with one. `requirepass ""` means that there is none |
| `aclfile` | none | Users, as `ACL SAVE` writes them |
| `maxclients` | `10000` | |
| `threads` | one per core | |
| `shards` | `64` | In how many parts the keys are kept, 1 to 256. Fewer make [searches for vectors](search.md#the-nearest-vectors-sooner) faster and writing slower |
| `io-uring` | `yes` | Falls back to `epoll` by itself where the kernel does not offer it |
| `databases` | `16` | At most 255 |
| `maxmemory`, `maxmemory-policy` | no limit, `noeviction` | What to do when it is full: `allkeys-lru`, `allkeys-lfu`, `volatile-ttl` and the rest of them. [On a Mac](install.md#mac), leave more room |
| `maxmemory-clients` | no limit | What all connections together may take |
| `dir` | `bloodkv-data` | |
| `appendonly` | `yes` | Whether there is a log. Without one there is no history either |
| `appendfsync` | `everysec` | `always` answers only once the change is on the disk, and shows it to nobody before that |
| `save` | none | Snapshots happen by themselves as the log grows. `save 60 1000` asks for more |
| `shutdown-on-sigterm`, `shutdown-on-sigint` | `default` | `force` stops even if something cannot be written, `nosave` skips the last snapshot, `now` does not wait for replicas. In a [cluster](cluster.md#when-a-server-fails), `failover` hands over to a replica first, and `safe` stays while slots depend on this server. See [below](#when-the-disk-is-full) |
| `hash-max-listpack-entries`, `hash-max-listpack-value` | `128`, `64` | Hashes with no more fields, and no longer ones, are kept in one piece, which takes much less memory. The same for `set-` and `zset-` |
| `set-max-intset-entries` | `512` | The limit for sets of whole numbers |
| `ts-retention-policy`, `ts-chunk-size-bytes`, `ts-duplicate-policy`, `ts-compaction-policy` and others | `0`, `4096`, `block`, none | What new [time series](time-series.md) are like when the command does not say it, as in Redis |
| `replicaof`, `masterauth`, `min-replicas-to-write` and others | none | See [replicas](replication.md#settings), and [moving](moving.md) if the other one is Redis or Valkey |
| `cluster-enabled`, `cluster-node-timeout` and others | `no`, `15000` | See [data on several servers](cluster.md#settings) |
| `history-hours`, `history-bytes` | `24`, `1gb` | How much of the past is kept, and how long a replica may be away before it needs a new copy |
| `backup`, `backup-interval`, `backup-keep`, `s3-endpoint` and others | none | A copy of everything somewhere else, all the time. See [backups](backup.md#settings) |
| `encryption-key-file`, `encryption-key-command`, `encryption` | none, none, `auto` | With a main key, everything on the disk is encrypted. See [encrypted files](encryption.md) |
| `import` | none | An `.rdb` file of Redis or Valkey to start from, if the folder is empty. [Without a standstill](moving.md) |
| `http` | `yes` | HTTP, the dashboard, `/metrics` and `/mcp` on the same port |
| `http-origins`, `http-hosts` | none | Web pages that may talk to the server, and names it goes by |
| `notify-keyspace-events` | none | Publish what happens to keys, as in Redis |
| `slowlog-log-slower-than` | `10000` | In microseconds |
| `commandlog-request-larger-than`, `commandlog-reply-larger-than` | `1048576` | Requests and replies with more bytes are noted, and shown by `COMMANDLOG GET 10 LARGE-REPLY`. `-1` for none |
| `stream-idmp-duration`, `stream-idmp-maxsize` | `100`, `100` | For how many seconds, and how many of each sender, a new stream remembers the names messages were sent under with `XADD ... IDMP`. `XCFGSET` changes it for one stream |
| `logfile` | none | Where the server's messages go instead of the terminal, taken from `dir`. When the file is moved away, as by `logrotate`, a new one begins. [Every line has the time](#the-log-file) |
| `pidfile` | none | A file with the number of the process, for as long as it runs |

## Misspelt settings

A misspelt setting is an error that names the one you probably meant, on the command line and in a config file. The server does not start until the line is right or gone, and it tells all of them at once:

```
bloodkv: kv.conf, line 12: there is no setting called 'maxmmory', did you mean 'maxmemory'?
kv.conf, line 15: a space has to follow 'appendfsync'
```

Config files made for Redis or Valkey work. The server starts with them, and says what has no effect:

```
ignoring settings that do nothing here: jemalloc-bg-thread rdb-del-sync-files
kv.conf, line 20 does nothing: there is no setting called 'active-replica'
```

- The first line is about settings that Redis or Valkey know and BloodKV has no use for.
- A line like the second one is about a name that nobody knows, and that is not close to any other. It may belong to another program or a newer version. With `logfile`, it stands in the log as well.
- Close means one letter too many, missing, wrong or in the wrong place, or two of them in a name with seven letters or more.
- `backup`, `restore`, `check`, `rewind` and `export` take the file with `--config`, and stop where the server would not start.

These are mistakes as well, as in Redis and Valkey, and nothing starts with them:

- **A setting with nothing after it**, in a file and on the command line. An empty value takes quotes: `requirepass ""` for no password, `logfile ""` for the terminal. Only `save` may stand alone, and then means the same as `save ""`. `dir` cannot be empty.
- **The dashes of the command line in a file.** There it is `requirepass secret`, not `--requirepass secret`. The same goes for `--dir=/data`, which other programs have in their files.
- **More than one word after `requirepass`, `masterauth` or `masteruser`.** One with spaces takes quotes: `requirepass "two words"`. A comment goes on a line of its own.

`password`, `passwd`, `pass`, `auth` and `requirepassword` are no settings. They are an error that names `requirepass`.

A word in quotes is read as Redis reads it. `"..."` knows `\"`, `\\`, `\n`, `\r`, `\t`, `\a`, `\b`, and `\xc3\xa9`, which is how Redis writes an `é`. In `'...'` everything stands for itself, and `\'` for a quote, so paths on Windows are best written there: `dir 'D:\data'`. The file is UTF-8, and so is what `\x` stands for: anything else in a setting, like `"\xff"`, is a mistake, and only remarks may hold it. The same goes for a password in `CONFIG SET` and `ACL SETUSER`. A user can still have one of any bytes: `ACL SETUSER` takes its SHA-256, `#` and 64 hexadecimal digits.

A rule of a user with a space in it goes in quotes as well, `user bob on nopass "~two words:*" +get`, and `CONFIG REWRITE` writes it back like that. An ACL file knows no quotes, and `ACL SETUSER` takes no such rule, nor a new user whose name is empty or starts with a quote.

## Other ports and addresses while it runs

```sh
bloodkv cli config set port 7000
bloodkv cli config set requirepass secret bind '* -::*'     # from this machine only to everybody with the password
bloodkv cli config set port 0 tls-port 6379                 # encrypted from now on, on the same port
```

- Whoever is connected stays connected. Those who connect again, replicas too, have to know the new address.
- When a port is taken or an address is not there, the answer says so, and nothing has changed: neither this setting nor the others in the same command.
- To go from one address to all of them on the same port, the old one has to close first. For a moment nobody gets in. On Windows that takes another port or a restart.
- `bind ''` or `port 0` lets nobody else in. Keep a connection open, or a `unixsocket`, to change it back.
- `config rewrite` keeps it for the next start.

## When the disk is full

- Commands that change something are refused with `MISCONF`, and the reason. Reading goes on. The server prints one line when it begins and one when it is over, and `INFO persistence` says `aof_last_write_status:err` in between.
- It tries again every second. As soon as there is room, everything goes on without a restart, and nothing that was acknowledged is missing.
- `PING` is refused as well, so that monitoring notices, and [Sentinels](failover.md) have a replica take over. The replicas get all that was acknowledged, even what did not fit.
- If there is room for the log but not for a snapshot, only the snapshot is missing. Everything else goes on. With `appendonly no` and `save`, the snapshots are all there is: then changes are refused until one works, unless `stop-writes-on-bgsave-error` is `no`.
- The server **does not stop** while acknowledged changes are in memory only, just like Redis and Valkey when they cannot save. `SIGTERM` then prints how many there are, and `SHUTDOWN` answers with an error. Make room and stop it again, or give them up with `SHUTDOWN FORCE`; the exit code is 1 then. Docker and systemd kill a program that does not stop in time (`docker stop -t`, `TimeoutStopSec`), and that loses them as well.

## The log file

```sh
bloodkv --port 7000 --logfile srv.log &
bloodkv cli -p 7000 replicaof 127.0.0.1 7001
cat bloodkv-data/srv.log
```

```
2027-01-01T06:25:06.591Z bloodkv 0.2.0, PID: 4365, port 7000, 4 threads, 64 shards. Server initialized
2027-01-01T06:25:06.591Z Ready to accept connections
2027-01-01T06:25:07.592Z following 127.0.0.1:7001 from now on
2027-01-01T06:25:07.592Z cannot follow 127.0.0.1:7001 at the moment: Connection refused. Trying again until it works
```

- Every line begins with the date and the time, in UTC and to the millisecond, as in RFC 3339 and ISO 8601. That of a [Sentinel](failover.md), too.
- The time always has 24 characters, so text that is sorted is in order: `sort -s -k 1,1 a.log b.log` makes one story of the files of two servers.
- On the terminal there is no time, and neither with `logfile /dev/stdout`. systemd and Docker note by themselves when a line came.
- What others write into the file is there as they wrote it: a program that the server starts, such as the scripts of a Sentinel, and the last words after a crash.

## In a container

```sh
docker build -t bloodkv .
docker run -p 127.0.0.1:6379:6379 -v kv:/data bloodkv --requirepass secret
```

With a config file, its `dir` and `bind` do nothing there, as the image sets both on the command line. [More about containers](install.md#container), health checks and Kubernetes included.

## With systemd

The [packages for Linux](install.md#without-building) bring a service along. If you install by hand, [`bloodkv.service`](../packages/linux/bloodkv.service) is a good start: it gives the server its data, its settings and the network, and nothing else. The shortest one that works:

```ini
[Service]
ExecStart=/usr/local/bin/bloodkv --dir %S/bloodkv
DynamicUser=yes
StateDirectory=bloodkv
LimitNOFILE=65536
Restart=on-failure

[Install]
WantedBy=multi-user.target
```
