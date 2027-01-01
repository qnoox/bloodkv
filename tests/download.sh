#!/bin/bash
# What a stranger gets: takes the newest release from the outside, in every way that docs/install.md names and this machine
# has, and tries what came.
#
#   tests/download.sh            what needs no rights and leaves nothing behind
#   ALL=1 tests/download.sh      also what installs something for the whole machine: for machines that are thrown away
set -u
repo=https://github.com/qnoox/bloodkv raw=https://raw.githubusercontent.com/qnoox/bloodkv/main bad=()
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT; cd "$t" || exit 2
curl -fsSL --retry 5 "$repo/releases/latest/download/SHA256SUMS.txt" -o sums || { echo "no release can be reached"; exit 2; }
v=$(sed -n 's/.*bloodkv-\([0-9.]*\)-linux-x86_64\.tar\.gz$/\1/p' sums); at=$repo/releases/download/v$v
name() { sed 's/^[0-9a-f]* [ *]//' sums | grep -E "^$1\$" | head -n 1; }
port() { python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }
say() { # what, command...: runs it, and shows everything only when it fails
  printf '%-10s ' "$1"
  if "${@:2}" > said 2>&1; then echo ok; else echo FAILED; sed 's/^/    /' said; bad+=("$1"); fi
}
there() { for _ in $(seq 100); do "$@" --alive > /dev/null 2>&1 && return; sleep 0.2; done; echo "it does not answer"; return 1; }
works() { # program: is it the new one, does it start, does it keep something, does it stop
  local p; p=$(port); [ "$("$1" --version)" = "bloodkv $v" ] || { "$1" --version; return 1; }
  "$1" --port "$p" --dir "$t/data$p" > "$t/log$p" 2>&1 & local me=$!
  there "$1" cli -p "$p" && "$1" cli -p "$p" set hello world && [ "$("$1" cli -p "$p" get hello | tr -d '\r')" = world ] && curl -fsS "localhost:$p/get/hello" | grep '"world"' && "$1" cli -p "$p" shutdown && wait $me || { cat "$t/log$p"; return 1; }
}
script() { curl -fsSL "$raw/install.sh" | sh -s -- --to "$t/bin" && works "$t/bin/bloodkv"; }
static() { curl -fsSL "$raw/install.sh" | sh -s -- --to "$t/static" --static && works "$t/static/bloodkv"; }
wheel() {
  python3 -m venv venv || return 1; local b=venv/bin; [ -d $b ] || b=venv/Scripts
  $b/python -m pip install -q "$at/$(name "bloodkv-$v-py3-none-$1\.whl")" && works "$t/$b/bloodkv" && $b/python -c 'import bloodkv; db = bloodkv.BloodKV("lib"); db("SET", "a", 1); assert db("GET", "a") == b"1", db("GET", "a")'
}
npm_() { mkdir npm && cd npm && npm init -y && npm install "$at/bloodkv-$v.tgz" && printf 'import { open } from "bloodkv"; const db = await open(); db("SET", "a", 1); if (String(db("GET", "a")) !== "1") throw db("GET", "a");' > a.mjs && node a.mjs; }
# By its full name: Homebrew takes nothing from strangers that was not named like this.
brew_() { brew tap qnoox/bloodkv $repo && brew install qnoox/bloodkv/bloodkv && works "$(brew --prefix)/bin/bloodkv" && brew test qnoox/bloodkv/bloodkv; }
service() { brew services start bloodkv && there bloodkv cli && bloodkv cli set a b && brew services stop bloodkv; local r=$?; [ $r = 0 ] || tail "$(brew --prefix)/var/log/bloodkv.log"; return $r; }
deb() { curl -fsSLO "$at/$1" && sudo apt-get install -y "./$1" && there bloodkv cli && works "$(command -v bloodkv)" && systemctl is-active bloodkv; }
rpm_() { docker run --rm fedora:latest sh -ec "dnf install -y $at/$1; test \"\$(bloodkv --version)\" = 'bloodkv $v'; bloodkv --port 7001 --dir /tmp/d & until bloodkv cli -p 7001 --alive; do sleep 0.2; done; bloodkv cli -p 7001 set a b"; }
image() { # without a password it refuses to start, as others could reach it
  docker run -d --name kv-try -p 127.0.0.1:7002:6379 "ghcr.io/qnoox/bloodkv:$1" --requirepass secret && there docker exec kv-try bloodkv cli && [ "$(docker exec kv-try bloodkv --version)" = "bloodkv $v" ] && [ "$(docker exec kv-try bloodkv cli -a secret set a b | tr -d '\r')" = OK ] && curl -fsS -H "Authorization: Bearer secret" localhost:7002/get/a | grep '"b"'
  local r=$?; [ $r = 0 ] || docker logs kv-try; docker rm -f kv-try; return $r
}
windows() { local z; z=$(name "bloodkv-$v-windows-x86_64\.zip"); curl -fsSLO "$at/$z" && unzip -q "$z" && works "$t/${z%.zip}/bloodkv.exe"; }

echo "BloodKV $v on $(uname -sm)"
case $(uname -s)-$(uname -m) in
  Linux-x86_64) say script script; say static static; say pip wheel "manylinux.*_x86_64" ;;
  Linux-aarch64) say script script; say static static; say pip wheel "manylinux.*_aarch64" ;;
  Darwin-arm64) say script script; say pip wheel "macosx.*_arm64" ;;
  MINGW* | MSYS*) if [ -n "$(name 'bloodkv-.*-windows-x86_64\.zip')" ]; then say zip windows; say pip wheel "win_amd64"; else echo "this release has nothing for Windows"; fi ;;
esac
! command -v npm > /dev/null || say npm npm_
if [ -n "${ALL:-}" ]; then
  [ -x "$(command -v brew)" ] || PATH=$PATH:/home/linuxbrew/.linuxbrew/bin
  ! command -v brew > /dev/null || say brew brew_
  [ "$(uname)" != Darwin ] || say service service
  if command -v dpkg > /dev/null && command -v systemctl > /dev/null; then say deb deb "bloodkv_${v}_$(dpkg --print-architecture).deb"; fi
  if [ "$(uname)" = Linux ] && command -v docker > /dev/null; then say rpm rpm_ "bloodkv-$v-1.$(uname -m).rpm"; say image image "$v"; say latest image latest; fi
fi
[ ${#bad[@]} -eq 0 ] || { echo "failed: ${bad[*]}"; exit 1; }
