# Security

## Reporting

**Please do not open a public issue.** Report it in private, with **[Security → Report a vulnerability](https://github.com/qnoox/bloodkv/security/advisories/new)** here on GitHub. Only you and the maintainer see it.

What helps:

- `bloodkv --version`, your system, and the settings that matter
- the commands, or the file, that show it
- what somebody could do with it

You get an answer within a few days, and a mention in the notes of the fix if you like.

If that page does not open for you, write to [@qnoox on X](https://x.com/qnoox) that you found something, but not what: you then get a private place for it.

BloodKV is experimental. Fixes go into `main` and into the newest release. Older releases get none.

## What BloodKV does

- **Closed until you open it.** It listens on `127.0.0.1` only, and refuses to start on other addresses without a password.
- **Web pages can't sneak in.** Requests from other sites are turned down and, without a password, those for unknown host names too. So an open browser tab cannot reach the database on your machine, not even by DNS rebinding.
- **Users with rules.** `ACL` limits who may run which commands on which keys and channels. Passwords are kept as SHA-256 hashes, so choose long random ones: `ACL GENPASS` makes them.
- **Input has limits.** Sizes, counts and nesting are bounded, more tightly before a client has logged in. Hash tables are keyed with a random secret. Every command is tested with random arguments, and the Lua interpreter cannot reach anything but the data.
- **Encrypted connections**, if you [switch them on](docs/tls.md): TLS 1.2 and 1.3 with the system's OpenSSL, certificates for clients, certificates that are renewed without a restart.
- **Encrypted files**, if you [give it a key](docs/encryption.md): log, snapshots, history, and so backups, with AES-256-GCM from the system's OpenSSL. Every frame is tied to its place, so whoever has the disk can read nothing and change nothing unnoticed. The key comes from a file, a vault or the environment, and is never written or shown.
- **Memory safety from the language.** Everything is written in Blood, whose compiler checks who owns what, and arithmetic that overflows stops the program instead of corrupting it. The engine is compiled without access to files, network or clock, and calls nothing written in C. Only the server does: functions of the system, and of OpenSSL. This is as good as the compiler, which is early pre-alpha and [still lets some faults through](https://github.com/anomalyco/blood/blob/HEAD/.github/SECURITY.md#what-blood-does-and-doesnt-protect).
- **Files are private.** They are created for their owner only.

## What it does not do

- **No encryption unless you ask for it.** On the plain port, passwords and data cross the network in the clear. Use [`tls-port`](docs/tls.md), a private network, a tunnel, or a unix socket. With TLS on, OpenSSL reads what strangers send before BloodKV does, and that is written in C: keep it up to date.
- **No encryption on the disk unless you ask for it,** nor of [backups](docs/backup.md) where they lie. On the way to S3 they are encrypted, unless you give an endpoint with `http://`. [Encrypted files](docs/encryption.md#what-it-does-not-protect-from) do not help against somebody who is on the machine while the server runs, sizes and times of the files can be seen, and an older state of the whole folder looks genuine.
- **It is young.** So is Blood, whose cryptography has had no outside audit; BloodKV uses its SHA-256, HMAC, SipHash and random numbers, but not its ciphers. Do not put BloodKV on the open internet.
