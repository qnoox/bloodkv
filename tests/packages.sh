#!/bin/bash
# Makes the packages and tries each: tests/packages.sh BLOODKV [LIBBLOODKV.SO] [BLOODKV.WASM]
#
# The .deb and the .rpm are installed in containers with systemd if Docker is there, and on this machine with
# HERE=1, which is meant for the machines of a release and leaves nothing behind but /var/lib/bloodkv.
set -eu
cd "$(dirname "$0")/.."
bin=$(realpath "$1") lib=$(realpath "${2:-build/libbloodkv.so}") wasm=$(realpath "${3:-build/bloodkv.wasm}")
version=$("$bin" --version | cut -d' ' -f2)
t=$(mktemp -d); server=; trap 'rm -rf "$t"; [ -z "$server" ] || kill $server' EXIT
ok() { printf 'ok   %s\n' "$1"; }
bad() { printf 'FAIL %s\n' "$1"; [ ! -s "$t/said" ] || tail -20 "$t/said"; exit 1; }

# ---- JavaScript ----
if command -v npm > /dev/null; then
  python3 tools/pack.py npm "$wasm" --to "$t" > /dev/null
  mkdir "$t/js"; cd "$t/js"; echo '{"type":"module"}' > package.json
  npm install --offline --no-audit --no-fund "$t/bloodkv-$version.tgz" > "$t/said" 2>&1 || bad "npm install"
  cat > use.ts <<'X'
import { open, BloodError, type BloodKV } from "bloodkv";
const db: BloodKV = await open();
db("SET", "hello", "world", "EX", 60);
const s: string = db("GET", "hello"); if (s !== "world") throw s;
const b: Uint8Array = db.bytes("GET", "hello"); if (b[0] !== 119) throw b;
const [n] = db.atomic([["INCR", "n"], ["LPUSH", "log", 1, 2n, new Uint8Array([0])]]); if (n !== 1) throw n;
try { db("INCR", "hello"); throw 0; } catch (e) { if (!(e instanceof BloodError)) throw e; }
db("HSET", "user:1", "name", "Ana", "age", 31);
const rows = await db.sql<{ name: string; age: number }>("SELECT name, age FROM hashes('user:*') WHERE age > ?", [30]); if (rows.length !== 1 || rows[0].name !== "Ana" || rows[0].age !== 31 || rows.columns[1] !== "age") throw rows;
const files: Record<string, Uint8Array | string> = { "a.csv": "id\n1\n2\n" }; await db.sql("COPY 'a.csv' TO 'b.parquet'", [], { files, timeout: 10000 }); if (!(files["b.parquet"] instanceof Uint8Array)) throw files;
try { await db.sql("SELECT nope"); throw 0; } catch (e) { if (!(e instanceof BloodError)) throw e; }
const again = (await open()).load(db.save()); if (again<string>("GET", "hello") !== "world") throw 1;
again.close();
X
  sed -e 's/, type BloodKV//' -e 's/^const \([a-z]*\): [A-Za-z0-9]* =/const \1 =/' -e 's/^const files: [^=]*=/const files =/' -e 's/<string>//' -e 's/<{[^}]*}>//' use.ts > use.mjs
  node use.mjs > "$t/said" 2>&1 || bad "npm package"
  ok "npm package"
  if command -v tsc > /dev/null; then
    tsc --noEmit --strict --target es2022 --module nodenext --lib es2022,dom use.ts > "$t/said" 2>&1 || bad "its types"
    ok "its types"
  else echo "     its types: left out, no tsc"; fi
  cd - > /dev/null
else echo "     npm package: left out, no npm"; fi

# ---- Python ----
python3 tools/pack.py wheel "$lib" "$bin" --to "$t" > /dev/null
python3 -m venv "$t/venv" && "$t/venv/bin/pip" install -q --no-index --disable-pip-version-check "$t"/bloodkv-*.whl > "$t/said" 2>&1 || bad "pip install"
# A library that lies around where somebody happens to be must not be taken.
mkdir "$t/py"; echo nonsense > "$t/py/libbloodkv.so"; echo nonsense > "$t/py/libbloodkv-sql.so"
(cd "$t/py" && "$t/venv/bin/python" - "$version") > "$t/said" 2>&1 <<'X' || bad "wheel"
import sys, time, importlib.metadata
from bloodkv import BloodKV
assert importlib.metadata.version("bloodkv") == sys.argv[1]
with BloodKV("data") as db:
    db("SET", "a", "one"); time.sleep(.05); db("SET", "a", "two")
    assert [c[1][2] for c in db("HISTORY", "a")] == [b"two", b"one"]
with BloodKV("data") as db:
    assert db("GET", "a") == b"two"
    assert [tuple(r) for r in db.sql("SELECT key, value FROM strings('*') WHERE value = ?", ["two"])] == [("a", "two")]
X
ok "wheel"
# The server comes with it, in the folder of the programs.
[ "$("$t/venv/bin/bloodkv" --version)" = "bloodkv $version" ] || bad "the server in the wheel"
port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
"$t/venv/bin/bloodkv" --port "$port" --dir "$t/py/data" > "$t/said" 2>&1 < /dev/null & server=$!
for _ in $(seq 100); do ! "$t/venv/bin/bloodkv" cli -p "$port" --alive > /dev/null 2>&1 || break; sleep 0.1; done
[ "$("$t/venv/bin/bloodkv" cli -p "$port" get a)" = two ] || bad "the server in the wheel, on the files of the library"
kill $server; wait $server 2> /dev/null || :; server=
"$t/venv/bin/pip" uninstall -qy --disable-pip-version-check bloodkv > "$t/said" 2>&1 && [ ! -e "$t/venv/bin/bloodkv" ] || bad "pip uninstall"
ok "the server in the wheel"

# ---- the install script, with a release of our own ----
if [ "$(uname)" = Darwin ]; then platform=macos-arm64; else platform=linux-$(uname -m | sed s/aarch64/arm64/); fi
r=$t/web/latest/download; mkdir -p "$r" "$t/web/download"; ln -s ../latest/download "$t/web/download/v$version"
for k in "$platform" "$platform-static"; do d=bloodkv-$version-$k; mkdir -p "$t/a/$d"; cp "$bin" "$t/a/$d/bloodkv"; tar czf "$r/$d.tar.gz" -C "$t/a" "$d"; done
(cd "$r" && for f in *.tar.gz; do python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest()+"  "+sys.argv[1])' "$f"; done > SHA256SUMS.txt)
port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
python3 -m http.server -b 127.0.0.1 -d "$t/web" "$port" > /dev/null 2>&1 < /dev/null & server=$!
sleep 1
for shell in sh dash bash "busybox sh"; do
  command -v ${shell%% *} > /dev/null || continue
  get() { env -u http_proxy -u https_proxy HOME="$t/home" BLOODKV_FROM="http://127.0.0.1:$port" $shell install.sh "$@" > "$t/said" 2>&1; }
  rm -rf "$t/to"; mkdir -p "$t/home"
  get --to "$t/to" && [ "$("$t/to/bloodkv" --version)" = "bloodkv $version" ] || bad "install.sh"
  get --to "$t/to" --version "v$version" --static || bad "install.sh --version --static"
  ! get --to "$t/to" --version 9.9.9 && grep -q "there is no release" "$t/said" || bad "install.sh: a release that is not there"
  ! get --nonsense && grep -q "unknown option" "$t/said" || bad "install.sh: an unknown option"
  [ "$(ls -A "$t/to")" = bloodkv ] || bad "install.sh leaves something behind"
  # Something else than what the sums say: nothing may change.
  f=$r/bloodkv-$version-$platform.tar.gz; cp "$f" "$t/good"; rm -rf "$t/to"; echo x >> "$f"
  ! get --to "$t/to" && grep -q "SHA-256 sum is wrong" "$t/said" && [ ! -e "$t/to" ] || bad "install.sh: a wrong sum"
  cp "$t/good" "$f"
  if [ "$(id -u)" != 0 ]; then ! get --to /usr/none || bad "install.sh: a folder that cannot be written"; fi
done
ok "install.sh"

# ---- Homebrew ----
for k in macos-arm64 linux-arm64 linux-x86_64; do echo "$(printf %064d 7)  bloodkv-$version-$k.tar.gz"; done > "$t/sums"
python3 tools/pack.py brew "$t/sums" --to "$t" > /dev/null
if command -v ruby > /dev/null; then ruby -c "$t/bloodkv.rb" > "$t/said" 2>&1 || bad "formula"; ok "formula"; else echo "     formula: left out, no ruby"; fi
# What the service of the formula starts, in a folder of ours: its log has times.
run=$(sed -n 's/^ *run \[opt_bin\/"bloodkv", \(.*\)\]$/\1/p' "$t/bloodkv.rb" | sed "s|var/\"|\"$t/var/|g" | tr -d '",')
p=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
"$bin" $run --port "$p" > "$t/said" 2>&1 < /dev/null & service=$!
for _ in $(seq 100); do ! "$bin" cli -p "$p" --alive > /dev/null 2>&1 || break; sleep 0.1; done
"$bin" cli -p "$p" shutdown > /dev/null 2>&1 || kill $service; wait $service || bad "formula: the service does not end well"
[ -d "$t/var/bloodkv" ] && grep -q '^20[0-9-]*T[0-9:.]*Z Ready to accept connections' "$t/var/log/bloodkv.log" || bad "formula: the service"
ok "the service of the formula"

# ---- Debian, Ubuntu, Fedora, RHEL ----
[ "$(uname)" = Linux ] || exit 0
# Every setting that the file of the service suggests has to be one.
mkdir "$t/data" "$t/copy"; sed -e 's/^# \([a-z-]* [^ ]*\)$/\1/' -e "s|^backup s3:.*|backup $t/copy|" packages/linux/bloodkv.conf > "$t/all.conf"
[ "$(grep -c '^history\|^requirepass\|^maxmemory\|^backup' "$t/all.conf")" = 6 ] || bad "bloodkv.conf: not what is expected"
kill $server; "$bin" "$t/all.conf" --dir "$t/data" --port "$port" > "$t/said" 2>&1 < /dev/null & server=$!
for _ in $(seq 100); do ! "$bin" cli -p "$port" -a something-long --alive > /dev/null 2>&1 || break; sleep 0.1; done
[ "$("$bin" cli -p "$port" -a something-long config get history-hours 2> /dev/null | tail -1 | tr -dc 0-9)" = 168 ] || bad "bloodkv.conf"
ok "bloodkv.conf"
python3 tools/pack.py deb "$bin" --to "$t/pk" > /dev/null
if command -v rpmbuild > /dev/null; then python3 tools/pack.py rpm "$bin" --to "$t/pk" > /dev/null; else echo "     .rpm: left out, no rpmbuild"; fi
cat > "$t/pk/try.sh" <<'X'
# Runs as root where the package is to be tried. $1 is the package.
set -eu
until systemctl is-system-running 2> /dev/null | grep -q 'running\|degraded'; do sleep 0.2; done
kv() { bloodkv cli "$@"; }
up() { for _ in $(seq 50); do kv --alive && return; sleep 0.1; done; systemctl status bloodkv --no-pager || :; journalctl -u bloodkv --no-pager | tail; exit 1; }
case $1 in
  *.deb) put() { dpkg -i "$1"; }; remove() { dpkg -r bloodkv; }; purge() { dpkg -P bloodkv; } ;;
  *.rpm) put() { rpm -U --replacepkgs "$1"; }; remove() { rpm -e bloodkv; }; purge() { :; } ;;
esac
put "$1"
case $1 in *.rpm) ! systemctl is-active -q bloodkv; systemctl enable -q --now bloodkv ;; esac
up; systemctl is-enabled -q bloodkv
[ "$(ps -o user= -p "$(systemctl show -p MainPID --value bloodkv)")" = bloodkv ]
[ "$(kv set a 1)" = OK ]
# Settings can be kept while it runs, survive, and are still there after an update.
[ "$(kv config set maxmemory 64mb)" = OK ]; [ "$(kv config rewrite)" = OK ]; grep -q '^maxmemory' /etc/bloodkv/bloodkv.conf
systemctl restart bloodkv; up; [ "$(kv get a)" = 1 ]
before=$(systemctl show -p MainPID --value bloodkv)
put "$1"; up; [ "$(kv get a)" = 1 ]; [ "$(systemctl show -p MainPID --value bloodkv)" != "$before" ]
kv config get maxmemory | grep -q 67108864
remove; ! systemctl is-active -q bloodkv; [ ! -e /usr/bin/bloodkv ]; [ -d /var/lib/bloodkv ]
purge; case $1 in *.deb) [ ! -e /etc/bloodkv ] ;; esac
echo good
X
if [ -n "${HERE:-}" ]; then
  sudo bash "$t/pk/try.sh" "$t"/pk/*.deb > "$t/said" 2>&1 && [ "$(tail -1 "$t/said")" = good ] || bad ".deb"
  ok ".deb"
fi
if docker info > /dev/null 2>&1; then
  while read -r from kind setup; do
    set -- "$t"/pk/*."$kind"; [ -e "$1" ] || continue
    image=bloodkv-try-$(echo "$from" | tr -c 'a-z0-9\n' -)
    # Docker sets up the network itself, and systemd would wait forever to do it.
    docker build -q ${DOCKER_BUILD:-} -t "$image" - > "$t/said" 2>&1 <<X || bad "$from: no image"
FROM $from
RUN $setup && ln -sf /dev/null /etc/systemd/system/systemd-networkd-wait-online.service
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
X
    c=$(docker run -d --privileged --cgroupns=private --tmpfs /run --tmpfs /tmp -v "$t/pk:/pk:ro" "$image")
    if timeout 100 docker exec "$c" bash /pk/try.sh "/pk/$(basename "$1")" > "$t/said" 2>&1 && [ "$(tail -1 "$t/said")" = good ]; then ok ".$kind on $from"; else docker rm -f "$c" > /dev/null; bad ".$kind on $from"; fi
    docker rm -f "$c" > /dev/null
  done <<X
debian:12 deb apt-get update && apt-get install -y systemd systemd-sysv procps
ubuntu:20.04 deb apt-get update && apt-get install -y systemd systemd-sysv procps
amazonlinux:2023 rpm dnf install -y systemd procps-ng shadow-utils
rockylinux/rockylinux:9 rpm dnf install -y systemd procps-ng shadow-utils
X
else echo "     .deb and .rpm in containers: left out, no Docker"; fi
