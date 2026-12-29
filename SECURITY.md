# Security

## Reporting

Please report holes in private, with **Security → Report a vulnerability** on GitHub, and not in a public issue. You get an answer within a few days.

## What BloodKV does

- **Closed until you open it.** It listens on `127.0.0.1` only, and refuses to start on other addresses without a password.
- **Web pages can't sneak in.** Requests from other sites are turned down and, without a password, those for unknown host names too. So an open browser tab cannot reach the database on your machine, not even by DNS rebinding.
- **Users with rules.** `ACL` limits who may run which commands on which keys and channels. Passwords are kept as SHA-256 hashes, so choose long random ones: `ACL GENPASS` makes them.
- **Input has limits.** Sizes, counts and nesting are bounded, more tightly before a client has logged in. Hash tables are keyed with a random secret. Every command is tested with random arguments, and the Lua interpreter cannot reach anything but the data.
- **Encrypted connections**, if you [switch them on](docs/tls.md): TLS 1.2 and 1.3 with the system's OpenSSL, certificates for clients, certificates that are renewed without a restart.
- **Memory-safe.** Everything is written in Blood without `unsafe`, and arithmetic that overflows stops the program instead of corrupting it. The engine is compiled without access to files, network or clock.
- **Files are private.** They are created for their owner only.

## What it does not do

- **No encryption unless you ask for it.** On the plain port, passwords and data cross the network in the clear. Use [`tls-port`](docs/tls.md), a private network, a tunnel, or a unix socket. With TLS on, OpenSSL reads what strangers send before BloodKV does, and that is written in C: keep it up to date.
- **No encryption on the disk,** nor of [backups](docs/backup.md) where they lie. On the way to S3 they are encrypted, unless you give an endpoint with `http://`.
- **It is young.** So is Blood, whose cryptography has had no outside audit; BloodKV uses its SHA-256, HMAC, SipHash and random numbers. Do not put BloodKV on the open internet.
