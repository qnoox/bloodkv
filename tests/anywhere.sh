#!/bin/bash
# Do the builds of tools/portable.sh run on the systems they are for? Needs Docker, and fetches the images.
#
#   tests/anywhere.sh GLIBC-BUILD STATIC-BUILD [amd64|arm64]
#
# For the other processor than this machine's, Docker needs an emulator (binfmt_misc with qemu).
set -u
glibc=$(realpath "$1") static=$(realpath "$2")
export arch=${3:-$(docker version -f '{{.Server.Arch}}')}

try() { # build, image: write something, restart, read it from a script
  local id got; id=$(docker run -d --platform "linux/$arch" -v "$1:/bloodkv:ro" --entrypoint /bloodkv "$2" --dir /tmp/kv --port 7000) || return 1
  cli() { docker exec "$id" /bloodkv cli -p 7000 "$@"; }
  up() {
    for _ in $(seq 100); do
      cli --alive > /dev/null 2>&1 && return
      [ "$(docker inspect -f '{{.State.Running}}' "$id")" = true ] || return
      sleep .1
    done
  }
  up; cli set color red > /dev/null 2>&1; docker restart -t 5 "$id" > /dev/null; up
  got=$(cli eval 'return redis.call("get", KEYS[1]) .. cjson.encode({1.5})' 1 color 2>&1)
  if [ "$got" = "red[1.5]" ]; then echo "ok   $2"; else echo "BAD  $2: $(docker logs "$id" 2>&1 | tail -1)"; fi
  docker rm -f "$id" > /dev/null
  [ "$got" = "red[1.5]" ]
}
export -f try
{
  for i in ubuntu:18.04 ubuntu:24.04 debian:10-slim debian:trixie-slim rockylinux:8-minimal fedora:latest amazonlinux:2023; do echo "$glibc $i"; done
  for i in alpine:3.12 alpine:latest busybox:musl debian:10-slim ubuntu:14.04; do echo "$static $i"; done
} | xargs -P 4 -L 1 bash -c 'try "$@"' _
