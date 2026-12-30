# Installing

On Linux, x86 or ARM, and on a Mac with Apple silicon there is [nothing to build](#without-building). The same goes for [Docker](#container). Elsewhere, [build it](../README.md#start).

## Which build runs where

| You have | Take | |
|---|---|---|
| Linux with glibc 2.27 or newer: Ubuntu 18.04, Debian 10, RHEL 8, Amazon Linux 2023 and everything later | `make portable` | Full speed, and TLS and [encrypted files](encryption.md) with the OpenSSL of the system |
| Any other Linux: Alpine, an empty container, a small device, something very old | `make static` | One file that needs nothing at all. No [TLS](tls.md), no [encrypted files](encryption.md), and changes cost 10 to 30 % more processor time, because memory is managed by musl instead of glibc |
| A Mac with Apple silicon, macOS 15 or newer | `make` | [Needs LLVM from Homebrew](#mac) |
| Windows 10, 11 or Server 2019 and newer, on x86 | [these commands](#windows) | New, see what is different there |
| The machine you build on | `make CPU=native` | Uses all that its processor can do |
| Linux, and ten minutes | `make tuned` | 10 to 20 % faster with the usual commands, and short scripts run about twice as fast: the compiler sees the server work first, and then knows what matters. The programs of a release are made like this. Needs `llvm-profdata` and the runtime of Clang for it, `libclang-rt-18-dev llvm-18` on Ubuntu 24.04. With several versions of Clang the newest is taken; `make tuned BLOOD_CC=/usr/bin/clang-18` takes the one that has them. Goes together with `CPU=native` |

Every build runs on every 64-bit x86 or ARM processor, only `CPU=native` is for one kind. The machine that builds needs more, because the [Blood toolchain](https://github.com/anomalyco/blood#get-started) does: an Intel Haswell, an AMD Zen, a Graviton2, a Raspberry Pi 5 or something newer.

`make portable` and `make static` leave the program in `build/linux-amd64/` or `build/linux-arm64/`, whichever the machine is. Both can be built for the other processor as well, with `make portable ARCH=arm64`. They fetch an old glibc, or musl, from the archive of Debian and check it against known checksums. A plain `make` links with the C library of your system, so what it makes runs there and on systems that are newer.

## Without building

Everything is at [Releases](https://github.com/qnoox/bloodkv/releases). It is for Linux, on x86 and ARM, and for Macs with Apple silicon. If that page has a file with `windows` in its name, then for Windows on x86 as well.

**The script**, one file and nothing else:

```sh
curl -fsSL https://raw.githubusercontent.com/qnoox/bloodkv/main/install.sh | sh
```

[The script](../install.sh) takes what fits your machine, compares its SHA-256 sum, and puts `bloodkv` into `/usr/local/bin`, or into `~/.local/bin` if you may not write there. `sh -s -- --to ~/bin --version 0.1.0` says where and which.

**Homebrew**

```sh
brew tap qnoox/bloodkv https://github.com/qnoox/bloodkv
brew install qnoox/bloodkv/bloodkv
brew services start bloodkv      # only if it is to run all the time
```

The long name in the second line has to be: Homebrew installs nothing from other people's repositories by the short one.

**Debian, Ubuntu, Fedora, RHEL** and their relatives, for x86-64 and ARM: the `.deb` or `.rpm` of the release.

```sh
curl -LO https://github.com/qnoox/bloodkv/releases/download/v0.1.0/bloodkv_0.1.0_amd64.deb
sudo apt install ./bloodkv_0.1.0_amd64.deb              # starts it, too

sudo dnf install https://github.com/qnoox/bloodkv/releases/download/v0.1.0/bloodkv-0.1.0-1.x86_64.rpm
sudo systemctl enable --now bloodkv
```

It then runs as a service under an account of its own, on `127.0.0.1:6379`. Its settings are in `/etc/bloodkv/bloodkv.conf` and its data in `/var/lib/bloodkv`, which stays there when the package goes.

**With pip** or `pipx`, from the release page, because it is not on PyPI yet. That brings `bloodkv`, the server with all its tools, and [the library](embedding.md) for Python programs. On ARM the name ends with `aarch64`, on a Mac with `macosx_15_0_arm64`:

```sh
pip install https://github.com/qnoox/bloodkv/releases/download/v0.1.0/bloodkv-0.1.0-py3-none-manylinux_2_27_x86_64.whl
```

**Inside a JavaScript program**, on any system: `npm install https://github.com/qnoox/bloodkv/releases/download/v0.1.0/bloodkv-0.1.0.tgz`. [What that is](embedding.md)

## Mac

To build it, `brew install llvm lld` first. The dashboard has a WebAssembly module in it, and Apple's own Clang cannot make one.

```sh
PATH="$(brew --prefix llvm)/bin:$(brew --prefix lld)/bin:$PATH" make
```

`make lib`, the C library alone, does without.

**Memory.** The process takes more than `used_memory` says and `maxmemory` allows, and on a Mac the gap is wider than on Linux. The system there keeps part of the memory that it is given back, and leaves more room between the blocks. Measured on macOS 15 with 60 MB of data: 15 to 27 % more when the server is full, against 15 % at most on Linux, and up to 80 % more after large hashes and sorted sets have come and gone, against about 40 %. So for a server that may take 180 MB, set `maxmemory 100mb`. `INFO` does not say on a Mac how much the process takes, `ps -o rss= -p` does.

## Windows

If [the release](https://github.com/qnoox/bloodkv/releases) has no `windows` file, [build it](#to-build-it).

```powershell
.\bloodkv.exe --dir C:\bloodkv
.\bloodkv.exe cli set hello world
```

Commands, files and protocols are the same as everywhere: a data folder can be moved between Windows, Linux and macOS, and servers can follow each other across them. Ctrl+C, Ctrl+Break and closing the window stop the server as `SIGTERM` does elsewhere, with everything written down. If Windows says that `vcruntime140.dll` is missing, install Microsoft's [Visual C++ Redistributable](https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist). Most machines have it.

What is different:

| | |
|---|---|
| **TLS**, [encrypted files](encryption.md), and backups over HTTPS | They need the two files of OpenSSL 3, `libssl-3-x64.dll` and `libcrypto-3-x64.dll`: next to `bloodkv.exe`, or where the installer of OpenSSL puts them, `C:\Program Files\OpenSSL-Win64`. With OpenSSL 3.2 or newer, the certificates that Windows trusts are trusted here, too. With an older one, name a file in `tls-ca-cert-file` or `s3-ca-cert-file` |
| **Other addresses while it runs** | From one address to all of them, or back, only together with another port. Otherwise the answer is an error and everything stays as it was. After a restart any address will do |
| **A restart** | Windows keeps an address until everybody has hung up who was connected to the server before. If somebody does not, that takes up to two minutes. The new server says so and waits. If another program listens there, it stops right away, as everywhere |
| **Who may read the files** | Whoever may read the folder. Elsewhere they are for one user alone, so choose one that belongs to you |
| **Memory** | What has become free stays with the server until Windows needs it, so it looks larger in the Task Manager than it is |
| **Many clients** | There is no `io_uring` and nothing like it. A few hundred connections are no trouble, for many thousands take Linux |
| **Not there** | `unixsocket`, `cli -s` and `daemonize yes`, which say so. Let the Task Scheduler start a server that is to run all the time. The programs a Sentinel calls have to be `.exe` files |

In a config file, write `dir C:/bloodkv` or `dir C:\bloodkv`. Between quotation marks a backslash has to be there twice.

### To build it

You need the [Blood toolchain](https://github.com/anomalyco/blood/blob/HEAD/docs/windows-bootstrap.md#install-it), Clang 16 or newer with `lld-link`, the Build Tools for Visual Studio with C++ and a Windows SDK, and Python 3:

```powershell
git clone https://github.com/qnoox/bloodkv; cd bloodkv
python tools/gen_web.py
$env:BLOOD_CPU = "x86-64"       # for every processor
blood build server.main --lto thin -o build/bloodkv.exe
blood build embed --release --emit cdylib --emit-header build/bloodkv.h --rt-prefix bkv -o build/bloodkv.dll    # the C library
```

`tests/windows.sh`, in Git Bash, does the same and runs the tests that make sense there.

**How well tried is it?** On Windows Server 2025, on x86-64, it is built and goes through the tests of `tests/windows.sh` for every release and once a week: the server, encrypted files, a cluster, SQL over files and tables, and being killed while clients write. With [Wine](https://www.winehq.org) it went further: a program built on Linux for Windows went through the tests of the server, of SQL over files and tables, and of clusters, thousands of random commands next to Valkey, full disks and kills, with servers on Linux as replicas and primaries. Nobody has used it there for a while yet, nor tried it on Windows for ARM. What nobody knows either is how fast it is there, and what a crash of the whole machine does to the files. Try it before you trust it with something, and please [tell how it went](https://github.com/qnoox/bloodkv/issues/new?template=tried.yml).

## Container

```sh
docker run -d --name kv -p 127.0.0.1:6379:6379 -v kv:/data ghcr.io/qnoox/bloodkv --requirepass secret
docker exec -it kv bloodkv cli -a secret
```

`docker build -t bloodkv .` makes one of your own, out of what is in this folder.

This way only programs on your machine reach it. `-p 6379:6379` lets others in as well, often past the firewall of the machine: take a long password then, and [TLS](tls.md).

The image is 31 MB, 15 to download: the program, the C library, OpenSSL, and the authorities that sign certificates. There is no shell and no package manager in it, and the server does not run as root. It is there for x86 and ARM.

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
