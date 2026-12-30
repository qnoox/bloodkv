#!/bin/bash
# Moves from Redis or Valkey to BloodKV while somebody writes all the time. Starts both on this machine, and leaves
# nothing behind.
#
#   examples/moving.sh [path/to/bloodkv] [path/to/redis-server or valkey-server]
set -u
bin=$(realpath "${1:-build/bloodkv}") theirs=${2:-$(command -v valkey-server || command -v redis-server)}
at=$(mktemp -d) old=${BASEPORT:-7200} new=$((${BASEPORT:-7200} + 1))
[ -n "$theirs" ] || { echo "needs redis-server or valkey-server"; exit 1; }
trap 'kill $(cat "$at"/*.pid) 2> /dev/null; sleep 0.5; rm -rf "$at"' EXIT
ask() { "$bin" cli -p "$@" 2> /dev/null; }
ms() { local t; t=$(date +%s%3N); case $t in *[!0-9]*) perl -MTime::HiRes=time -e 'printf "%d", time * 1000' ;; *) echo "$t" ;; esac; } # not every date knows %N
say() { local t; t=$(ms); printf '%s.%s  %s\n' "$(date +%T)" "${t: -3}" "$*"; }
about() { ask $1 info replication | tr -d '\r' | sed -n "s/^$2://p"; }

"$theirs" --port $old --dir "$at" --save '' > "$at/old.log" 2>&1 & echo $! > "$at/old.pid"; disown $!
until ask $old ping | grep -q PONG; do sleep 0.1; done
ask $old eval 'for i = 1, 200000 do redis.call("SET", "user:" .. i, "somebody") end' 0 > /dev/null
say "the old server: $("$theirs" --version | grep -o '^[A-Za-z]*\|v=[0-9.]*' | paste -sd' ' - | sed 's/v=//'), $(ask $old dbsize) keys"

# Counts up, on whichever server takes changes, and notes the last number that was confirmed.
(
  sure=0 port=$old from=
  while [ ! -e "$at/enough" ]; do
    if n=$(ask $port incr count) && [ "$n" -gt 0 ] 2> /dev/null; then
      [ -z "$from" ] || { say "writing goes on, on the new one, after $(($(ms) - from)) ms"; from=; }
      sure=$n; echo "$sure" > "$at/next"; mv "$at/next" "$at/sure"
    else
      [ -n "$from" ] || from=$(ms)
      port=$((old + new - port))
    fi
  done
) &
writer=$!
sleep 1

# 1. BloodKV follows the old server.
"$bin" --port $new --dir "$at/data" --replicaof "127.0.0.1 $old" > "$at/new.log" 2>&1 & echo $! > "$at/new.pid"; disown $!
until [ "$(about $new master_link_status)" = up ]; do sleep 0.1; done
say "BloodKV has $(ask $new dbsize) keys, too, and follows. Left out: $(about $new master_commands_left_out)"
sleep 1

# 2. The old one takes no more changes. What it did take is on its way.
ask $old config set min-replicas-to-write 99 > /dev/null
until [ "$(about $new slave_repl_offset)" -ge "$(about $old master_repl_offset)" ]; do :; done

# 3. BloodKV stands alone.
say "BloodKV takes over, with $(ask $new get count) changes counted"
ask $new replicaof no one > /dev/null
sleep 1

touch "$at/enough"; wait $writer
say "the last number that was confirmed: $(cat "$at/sure"). On the new server: $(ask $new get count)"
[ "$(ask $new get count)" -eq "$(cat "$at/sure")" ]
