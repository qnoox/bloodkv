# Settings

Three ways, all with the same names as `CONFIG GET *` shows:

```sh
bloodkv --port 7000 --maxmemory 1gb --requirepass secret
bloodkv bloodkv.conf --port 7000            # a file, and then what differs
bloodkv cli config set maxmemory 2gb        # while it runs; `config rewrite` keeps it
```

There is nothing you have to set. By default BloodKV listens on `127.0.0.1:6379`, keeps its files in `./bloodkv-data`, syncs them every second, and uses all cores.

| Setting | Default | |
|---|---|---|
| `port`, `bind` | `6379`, `127.0.0.1` | `port 0` listens on no network port |
| `unixsocket`, `unixsocketperm` | none, `700` | A socket in the file system, for programs on the same machine |
| `requirepass` | none | The password of the user `default`. Other machines are only let in with one |
| `aclfile` | none | Users, as `ACL SAVE` writes them |
| `maxclients` | `10000` | |
| `threads` | one per core | |
| `io-uring` | `yes` | Falls back to `epoll` by itself where the kernel does not offer it |
| `databases` | `16` | At most 255 |
| `maxmemory`, `maxmemory-policy` | no limit, `noeviction` | What to do when it is full: `allkeys-lru`, `allkeys-lfu`, `volatile-ttl` and the rest of them |
| `maxmemory-clients` | no limit | What all connections together may take |
| `dir` | `bloodkv-data` | |
| `appendonly` | `yes` | Whether there is a log. Without one there is no history either |
| `appendfsync` | `everysec` | `always` answers only once the change is on the disk |
| `save` | none | Snapshots happen by themselves as the log grows. `save 60 1000` asks for more |
| `history-hours`, `history-bytes` | `24`, `1gb` | How much of the past is kept |
| `import` | none | An `.rdb` file of Redis or Valkey to start from, if the folder is empty |
| `http` | `yes` | HTTP, the dashboard, `/metrics` and `/mcp` on the same port |
| `http-origins`, `http-hosts` | none | Web pages that may talk to the server, and names it goes by |
| `notify-keyspace-events` | none | Publish what happens to keys, as in Redis |
| `slowlog-log-slower-than` | `10000` | In microseconds |

A misspelt setting on the command line is an error that names the one you probably meant. In a file it is ignored, so that files made for Redis or Valkey work, and the server says so at the start.

## In a container

```sh
docker build -t bloodkv .
docker run -p 6379:6379 -v kv:/data bloodkv --requirepass secret
```

## With systemd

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
