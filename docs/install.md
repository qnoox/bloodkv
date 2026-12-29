# Which build runs where

| You have | Take | |
|---|---|---|
| Linux with glibc 2.27 or newer: Ubuntu 18.04, Debian 10, RHEL 8, Amazon Linux 2023 and everything later | `make portable` | Full speed, and TLS with the OpenSSL of the system |
| Any other Linux: Alpine, an empty container, a small device, something very old | `make static` | One file that needs nothing at all. No [TLS](tls.md), and changes cost 10 to 30 % more processor time, because memory is managed by musl instead of glibc |
| A Mac with Apple silicon | `make` | |
| The machine you build on | `make CPU=native` | Uses all that its processor can do |

Every build runs on every 64-bit x86 or ARM processor, only `CPU=native` is for one kind.

`make portable` and `make static` leave the program in `build/linux-amd64/` or `build/linux-arm64/`, whichever the machine is. Both can be built for the other processor as well, with `make portable ARCH=arm64`. They fetch an old glibc, or musl, from the archive of Debian and check it against known checksums. A plain `make` links with the C library of your system, so what it makes runs there and on systems that are newer.

## Container

```sh
docker build -t bloodkv .
docker run -p 6379:6379 -v kv:/data bloodkv --requirepass secret
docker exec -it NAME bloodkv cli
```

The image is 25 MB: the program, the C library, OpenSSL, and the authorities that sign certificates. There is no shell and no package manager in it, and the server does not run as root. It is there for x86 and ARM.

`bloodkv cli --alive` is made for health checks. It ends with 0 as soon as the server answers anything, even that it wants a password or that it is still loading. Docker uses it by itself. For Kubernetes:

```yaml
env:
  - name: BLOODKV_PASSWORD      # for the commands below; the server has --requirepass
    valueFrom: { secretKeyRef: { name: bloodkv, key: password } }
livenessProbe:
  exec: { command: [bloodkv, cli, --alive] }
readinessProbe:                 # fails while it is loading, and when it cannot write to its disk
  exec: { command: [bloodkv, cli, ping] }
```
