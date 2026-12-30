#!/bin/bash
# What happens when a server dies: three servers and three Sentinels on this machine, somebody who writes all the time,
# and then a kill -9. Leaves nothing behind.
#
#   examples/failover.sh [path/to/bloodkv]
set -u
bin=$(realpath "${1:-build/bloodkv}") at=$(mktemp -d) base=${BASEPORT:-7100}
trap 'kill $(cat "$at"/*.pid) 2> /dev/null; sleep 0.5; rm -rf "$at"' EXIT
start() { local name=$1; shift; "$bin" "$@" > "$at/$name.log" 2>&1 & echo $! > "$at/$name.pid"; disown $!; }
ask() { "$bin" cli -p "$@" 2> /dev/null; }
ms() { local t; t=$(date +%s%3N); case $t in *[!0-9]*) perl -MTime::HiRes=time -e 'printf "%d", time * 1000' ;; *) echo "$t" ;; esac; } # not every date knows %N
say() { local t; t=$(ms); printf '%s.%s  %s\n' "$(date +%T)" "${t: -3}" "$*"; }

for n in 1 2 3; do
  of=(); [ $n = 1 ] || of=(--replicaof "127.0.0.1 $((base + 1))")
  start server$n --port $((base + n)) --dir "$at/$n" ${of[@]+"${of[@]}"}
done
for n in 4 5 6; do
  # Two of the three have to agree that the server is gone, after two seconds without an answer.
  printf 'port %s\nsentinel monitor main 127.0.0.1 %s 2\nsentinel down-after-milliseconds main 2000\nsentinel failover-timeout main 10000\n' \
    $((base + n)) $((base + 1)) > "$at/$n.conf"
  start sentinel$n sentinel "$at/$n.conf"
done
for n in 4 5 6; do
  until ask $((base + n)) sentinel primary main | paste -sd' ' - | grep -q 'num-slaves 2 num-other-sentinels 2 '; do sleep 0.2; done
done
say "three servers and three Sentinels are up, and know each other"

# Counts up, on whichever server leads, and notes what two servers have.
leader() { ask $((base + 5)) sentinel get-primary-addr-by-name main | tail -1; }
(
  sure=0 port=$(leader) from=
  while [ ! -e "$at/enough" ]; do
    if n=$(ask "$port" incr count) && [ "$(ask "$port" wait 1 1000)" -ge 1 ] 2> /dev/null; then
      [ -z "$from" ] || { say "writing goes on, on $port, after $(($(ms) - from)) ms"; from=; }
      sure=$n; echo "$sure" > "$at/new"; mv "$at/new" "$at/sure"
    else
      [ -n "$from" ] || { from=$(ms); say "writing fails"; }
      sleep 0.1; port=$(leader)
    fi
  done
) &
writer=$!
sleep 1.5
say "kill -9 for the first server, $((base + 1)), at $(cat "$at/sure")"
kill -9 "$(cat "$at/server1.pid")"
sleep 6
say "the first server is back"
start server1 --port $((base + 1)) --dir "$at/1"
until ask $((base + 1)) info replication | grep -q 'master_link_status:up'; do sleep 0.2; done
say "it follows the new one now, and gets what it missed"
sleep 0.5; touch "$at/enough"; wait $writer
now=$(leader) sure=$(cat "$at/sure")
ask "$now" wait 2 2000 > /dev/null
say "the last number that was safe: $sure. On the three servers: $(for n in 1 2 3; do ask $((base + n)) get count; done | paste -sd' ' -)"
[ "$(ask "$now" get count)" -ge "$sure" ]
