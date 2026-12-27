# Security

## Reporting

Please report holes in private, with **Security → Report a vulnerability** on GitHub, and not in a public issue. You get an answer within a few days.

## What BloodKV does

- **Closed until you open it.** It listens on `127.0.0.1` only, and refuses to start on other addresses without a password.
- **Web pages can't sneak in.** Requests from other sites are turned down and, without a password, those for unknown host names too. So an open browser tab cannot reach the database on your machine, not even by DNS rebinding.
- **Users with rules.** `ACL` limits who may run which commands on which keys and channels. Passwords are kept as SHA-256 hashes, so choose long random ones: `ACL GENPASS` makes them.
- **Input has limits.** Sizes, counts and nesting are bounded, more tightly before a client has logged in. Hash tables are keyed with a random secret. Every command is tested with random arguments, and the Lua interpreter cannot reach anything but the data.
- **Memory-safe.** Everything is written in Blood without `unsafe`, and arithmetic that overflows stops the program instead of corrupting it. The engine is compiled without access to files, network or clock.
- **Files are private.** They are created for their owner only.

## What it does not do

- **No TLS yet.** Passwords and data cross the network in the clear. Use a private network, a tunnel, a TLS proxy, or a unix socket.
- **No encryption on the disk.**
- **It is young.** So is Blood, whose cryptography has had no outside audit; BloodKV uses its SHA-256, SipHash and random numbers. Do not put BloodKV on the open internet.
