# Installing

## Which build runs where

| You have | Take | |
|---|---|---|
| Linux with glibc 2.27 or newer: Ubuntu 18.04, Debian 10, RHEL 8, Amazon Linux 2023 and everything later | `make portable` | Full speed, and TLS and [encrypted files](encryption.md) with the OpenSSL of the system |
| Any other Linux: Alpine, an empty container, a small device, something very old | `make static` | One file that needs nothing at all. No [TLS](tls.md), no [encrypted files](encryption.md), and changes cost 10 to 30 % more processor time, because memory is managed by musl instead of glibc |
| A Mac with Apple silicon | `make` | |
| The machine you build on | `make CPU=native` | Uses all that its processor can do |

Every build runs on every 64-bit x86 or ARM processor, only `CPU=native` is for one kind.

`make portable` and `make static` leave the program in `build/linux-amd64/` or `build/linux-arm64/`, whichever the machine is. Both can be built for the other processor as well, with `make portable ARCH=arm64`. They fetch an old glibc, or musl, from the archive of Debian and check it against known checksums. A plain `make` links with the C library of your system, so what it makes runs there and on systems that are newer.

## Without building

There is something for everyone with every release, from 0.1.0 on, at [Releases](https://github.com/qnoox/bloodkv/releases).

**Linux and macOS**, one file and nothing else:

```sh
curl -fsSL https://raw.githubusercontent.com/qnoox/bloodkv/main/install.sh | sh
```

[The script](../install.sh) takes what fits your machine, compares its SHA-256 sum, and puts `bloodkv` into `/usr/local/bin`, or into `~/.local/bin` if you may not write there. `sh -s -- --to ~/bin --version 0.1.0` says where and which.

**Homebrew**

```sh
brew tap qnoox/bloodkv https://github.com/qnoox/bloodkv
brew install bloodkv
brew services start bloodkv      # only if it is to run all the time
```

**Debian, Ubuntu, Fedora, RHEL** and their relatives, for x86-64 and ARM: the `.deb` or `.rpm` of the release.

```sh
sudo apt install ./bloodkv_0.1.0_amd64.deb              # starts it, too
sudo dnf install ./bloodkv-0.1.0-1.x86_64.rpm && sudo systemctl enable --now bloodkv
```

It then runs as a service under an account of its own, on `127.0.0.1:6379`. Its settings are in `/etc/bloodkv/bloodkv.conf` and its data in `/var/lib/bloodkv`, which stays there when the package goes.

**Inside your program**: `pip install bloodkv` or `npm install bloodkv`. [What that is](embedding.md)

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
