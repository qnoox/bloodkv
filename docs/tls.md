# Encrypted connections

With TLS nobody on the way can read or change what clients and the server say to each other, and each side can make sure whom it talks to. The settings are those of Redis and Valkey.

```sh
bloodkv --bind 0.0.0.0 --requirepass secret --port 0 \
        --tls-port 6379 --tls-cert-file server.crt --tls-key-file server.key --tls-auth-clients no
```

```sh
bloodkv cli -u rediss://:secret@db.example.com:6379 ping
```

`port 0` switches the plain port off. With both, unencrypted connections go on working next to the encrypted ones, which helps while you move over. A socket in the file system (`unixsocket`) needs no encryption and has none.

Everything works the same on the encrypted port: every command, HTTP as `https://`, the dashboard, live events and `/metrics`.

## What it needs

**OpenSSL 1.1.1, 3 or 4**, as almost every Linux system has it (`libssl3` in Debian and Ubuntu). BloodKV loads it when TLS is switched on, and not otherwise: without `tls-port` it still needs nothing. The Docker image comes with it. On Windows it takes [two files](install.md#windows).

## Who may come in

As with Redis, clients have to show a certificate of their own unless you say otherwise:

| `tls-auth-clients` | |
|---|---|
| `yes`, the default | Only clients with a certificate signed by one of the authorities in `tls-ca-cert-file` or `tls-ca-cert-dir` |
| `optional` | A certificate is checked if there is one |
| `no` | Clients need none. They still need the password |

A certificate lets a client connect. Who it is, and what it may do, is still a matter of `AUTH` and [`ACL`](commands.md).

## What it costs

Requests per second on a small machine with 4 cores that the clients had to share, 50 connections:

| | encrypted | not encrypted | Valkey 8.0.6, encrypted |
|---|---|---|---|
| `SET`, one at a time | 112,000 | 120,000 | 76,000 |
| `GET`, one at a time | 114,000 | 120,000 | 76,000 |
| `SET`, 32 at a time | 1,460,000 | 1,990,000 | 730,000 |
| `GET`, 32 at a time | 1,920,000 | 2,990,000 | 970,000 |
| `GET` of 64 KB | 25,600 | 40,000 | 19,200 |

BloodKV ran with 2 threads, Valkey as it comes, with one. A new connection takes the server about a millisecond of work, 20 times as much as a plain one, so let clients keep theirs open. An open one takes about 35 KB more memory.

## Certificates to try it with

```sh
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -pkeyopt ec_param_enc:named_curve -nodes -days 365 \
        -keyout server.key -out server.crt -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"
bloodkv --tls-port 6380 --tls-cert-file server.crt --tls-key-file server.key --tls-auth-clients no
bloodkv cli --cacert server.crt -p 6380 ping
```

For the real thing use certificates of your own authority, or of one like Let's Encrypt; there `tls-cert-file` is the file with the whole chain (`fullchain.pem`).

**Renewed certificates are noticed by themselves.** The server looks every minute whether the files have changed. New connections get the new ones, and open ones are not disturbed. While the new files do not fit together, the old ones stay, and the server says so. `CONFIG SET tls-cert-file ... tls-key-file ...` takes others at once, and refuses them if they are of no use.

## Clients

```python
redis.Redis(host="db.example.com", ssl=True, ssl_ca_certs="ca.crt", password="secret")
```

```js
new Redis("rediss://:secret@db.example.com:6379", { tls: { ca: readFileSync("ca.crt") } })
```

`bloodkv cli` and `bloodkv bench` take `rediss://` addresses, `--tls`, `--cacert`, `--cert`, `--key`, `--sni` and the rest, under the names of `redis-cli`. They check the certificate and the name in it. `--insecure` checks neither, for tests.

## Replicas

`tls-replication yes` on a replica encrypts the connection to its primary, whose `tls-port` it has to be told:

```sh
bloodkv --replicaof "10.0.0.1 6380" --tls-replication yes --tls-ca-cert-file ca.crt \
        --tls-cert-file replica.crt --tls-key-file replica.key
```

It always checks that the primary's certificate comes from one of those authorities. As in Redis, it does not compare names, so use an authority of your own there and not a public one.

## Settings

| Setting | Default | |
|---|---|---|
| `tls-port` | `0` | Off |
| `tls-cert-file`, `tls-key-file` | none | The server's certificate, with its chain, and the private key |
| `tls-key-file-pass` | none | The key's password, if it has one |
| `tls-ca-cert-file`, `tls-ca-cert-dir` | none | The authorities to trust |
| `tls-auth-clients` | `yes` | See above |
| `tls-client-cert-file`, `tls-client-key-file`, `tls-client-key-file-pass` | the server's | What a replica shows its primary |
| `tls-replication` | `no` | See above |
| `tls-cluster` | `no` | The connections between the servers of a [cluster](cluster.md#encrypted), and keys that move there |
| `tls-protocols` | `TLSv1.2 TLSv1.3` | Older ones are refused: they are not safe any more |
| `tls-ciphers`, `tls-ciphersuites` | OpenSSL's | For TLS 1.2 and for 1.3 |
| `tls-prefer-server-ciphers` | `no` | Whose order counts |
| `tls-session-caching`, `tls-session-cache-size`, `tls-session-cache-timeout` | `yes`, `20480`, `300` | Whoever comes back within so many seconds connects faster |
| `tls-auto-reload-interval` | `60` | Seconds between two looks at the files, `0` never looks |

All of them can be changed with `CONFIG SET` while the server runs, also from plain to encrypted on the same port: `CONFIG SET port 0 tls-port 6379`. When something is wrong, the server says what: at the start, in the answer to `CONFIG SET`, and for connections that failed in `INFO stats` under `tls_last_handshake_failure`.
