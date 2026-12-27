#!/bin/bash
# No library at all: curl for HTTP, and bash's own sockets for the wire protocol.
set -eu
n=0
eq() { n=$((n + 1)); [ "$1" = "$2" ] || { echo "got '$1', want '$2'"; exit 1; }; }
at=http://localhost:$PORT
eq "$(curl -s $at/flushall)" '{"result":"OK"}'
eq "$(curl -s $at/set/k/hello?ex=100)" '{"result":"OK"}'
eq "$(curl -s $at/get/k)" '{"result":"hello"}'
eq "$(curl -s $at -d '["LPUSH","l","a b","c"]')" '{"result":2}'
eq "$(curl -s $at/lrange/l/0/-1)" '{"result":["c","a b"]}'
eq "$(curl -s $at/pipeline -d '[["INCR","n"],["INCR","n"]]')" '[{"result":1},{"result":2}]'
eq "$(curl -s -o /dev/null -w '%{http_code}' $at/lpush/k/1)" 400
eq "$(head -c 100000 /dev/zero | curl -s --data-binary @- $at/set/big)" '{"result":"OK"}'
eq "$(curl -s $at/strlen/big)" '{"result":100000}'
exec 3<>/dev/tcp/localhost/$PORT
printf 'PING\r\nSET greeting "hi there"\r\nGET greeting\r\n' >&3
read -r a <&3; read -r b <&3; read -r c <&3; read -r d <&3
eq "$a $b $c $d" $'+PONG\r +OK\r $8\r hi there\r'
echo "curl and bash: $n checks"
