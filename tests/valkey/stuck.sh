#!/bin/bash
# What the servers of a unit are doing that takes too long: the end of their logs, and where each of their threads waits.
#
#   tests/valkey/stuck.sh FOLDER     the one the unit runs in; run.sh does this
for p in /proc/[0-9]*; do
  log=$(readlink "$p/fd/1") && [[ $log == "$1"/tests/tmp/server.* ]] || continue
  echo "server ${p#/proc/}, ${log%/*}:"; tail -qn 15 "${log%/*}"/std{out,err}
  for t in "$p"/task/*; do echo "  thread ${t##*/} $(cat "$t/comm"): $(sed -n 's/^State:\t//p' "$t/status"), $(cat "$t/wchan")"; done
done 2> /dev/null
exit 0
