#!/bin/bash
# Runs real client libraries against BloodKV, each through the same kind of checklist.
#
#   tests/clients/run.sh path/to/bloodkv [node|bun|python|go|ruby|php|java|rust|c|shell ...]
#
# Languages that are not installed are left out. Everything downloaded goes to build/clients.
# With openssl there is also an encrypted port, TLS_PORT, with a certificate signed by CA.
set -u
export PIP_DISABLE_PIP_VERSION_CHECK=1
here=$(cd "$(dirname "$0")" && pwd)
bin=$(realpath "$1"); shift
work=${WORK:-$here/../../build/clients}; mkdir -p "$work"; work=$(realpath "$work")
langs=("$@"); [ ${#langs[@]} -gt 0 ] || langs=(node bun python go ruby php java rust c shell)

ca=$work/tls; mkdir -p "$ca"
if command -v openssl > /dev/null; then
  ec=(-newkey ec -pkeyopt ec_paramgen_curve:P-256 -pkeyopt ec_param_enc:named_curve -nodes -days 30)
  # settings of ours: with those of the system, OpenSSL 1.1.1 writes some extensions twice, and nobody accepts that
  (cd "$ca" && printf '[req]\ndistinguished_name = who\n[who]\n' > openssl.cnf && export OPENSSL_CONF=$PWD/openssl.cnf \
    && openssl req -x509 "${ec[@]}" -keyout ca.key -out ca.crt -subj /CN=ca -addext basicConstraints=critical,CA:TRUE -addext keyUsage=critical,keyCertSign,cRLSign -addext subjectKeyIdentifier=hash \
    && printf 'subjectAltName=DNS:localhost,IP:127.0.0.1\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n' > server.ext \
    && openssl req -new "${ec[@]:0:7}" -keyout server.key -subj /CN=server -out server.csr \
    && openssl x509 -req -sha256 -CA ca.crt -CAkey ca.key -set_serial 0x$(openssl rand -hex 8) -days 30 -extfile server.ext -in server.csr -out server.crt) > "$ca/log.txt" 2>&1 \
    && export CA=$ca/ca.crt || { cat "$ca/log.txt"; exit 2; }
fi

# Three servers in the folder $1, and three Sentinels that watch over them: SENTINELS says where. The name of a server's
# port with .pid at the end is a file with its number.
group() {
  local d=$1 i s p=() again=${2:-3}; mkdir -p "$d"
  for i in 0 1 2 3 4 5; do p+=("$(free)"); done
  for i in 0 1 2; do
    local of=(); [ $i = 0 ] || of=(--replicaof "127.0.0.1 ${p[0]}")
    "$bin" --port "${p[i]}" --dir "$d/data$i" "${of[@]}" > "$d/server$i.txt" 2>&1 < /dev/null & echo $! > "$d/${p[i]}.pid"
  done
  for i in 3 4 5; do
    printf 'port %s\nsentinel monitor main 127.0.0.1 %s 2\nsentinel down-after-milliseconds main 1000\nsentinel failover-timeout main 3000\n' "${p[i]}" "${p[0]}" > "$d/s$i.conf"
    "$bin" sentinel "$d/s$i.conf" > "$d/sentinel$i.txt" 2>&1 < /dev/null & echo $! > "$d/${p[i]}.pid"
  done
  export GROUP=$d SENTINELS=${p[3]},${p[4]},${p[5]}
  # Somebody else on this machine may have taken a port since it was free: then all of them anew.
  for i in $(seq 200); do [ "$(find "$d" -maxdepth 1 -name "*.txt" -size +0 | wc -l)" -ge 6 ] && break; sleep 0.05; done
  if [ "$again" -gt 0 ] && cat "$d"/*.txt | grep -q "the address is in use"; then disband; group "$d-$again" $((again - 1)); return; fi
  for i in 3 4 5; do
    for _ in $(seq 200); do
      s=$("$bin" cli -p "${p[i]}" sentinel primary main 2> /dev/null | paste -sd' ')
      [[ $s == *"num-slaves 2 num-other-sentinels 2 "* ]] && break; sleep 0.1
    done
  done
}
disband() { [ -z "${GROUP:-}" ] || cat "$GROUP"/*.pid | xargs -r kill 2> /dev/null; }
# With the program that follows, a primary gets killed.
watched() { group "$data/group" && timeout 100 "$@"; local code=$?; disband; return $code; }
# With the program that follows, slots move from one server to another, and a primary gets killed.
clustered() {
  local d="$data/circle" i code; mkdir -p "$d"
  python3 "$here/circle.py" "$bin" "$d" > "$d/out.txt" 2>&1 < /dev/null & local keeper=$!
  for i in $(seq 300); do [ -s "$d/nodes" ] && break; kill -0 $keeper 2> /dev/null || break; sleep 0.1; done
  GROUP=$d NODES=$(cat "$d/nodes") timeout 100 "$@"; code=$?
  kill -0 $keeper 2> /dev/null || { tail -5 "$d/out.txt"; code=1; }
  kill $keeper 2> /dev/null; wait $keeper 2> /dev/null; return $code
}
need() { command -v "$1" > /dev/null || { echo "$1 is not installed"; return 3; }; }
each() { for f in "$@"; do timeout 120 $run "$f" || return 1; done; }
in_node() { need node && { [ -d node_modules ] || npm install --silent --no-audit --no-fund; } && run=node each ioredis.mjs redis.mjs upstash.mjs mcp.mjs bullmq.mjs && watched node watched.mjs && clustered node clustered.mjs; }
in_bun() { need bun && { [ -d node_modules ] || bun install --silent; } && run="bun run" each ioredis.mjs redis.mjs upstash.mjs && timeout 60 bun run native.mjs; }
with() { [ -d "$1" ] || { python3 -m venv "$1" && "$1/bin/pip" install -q -r "$2"; }; }
# What searches has its own redis-py, so that the newest one is tested above, whatever the others get along with.
in_python() { need python3 && with venv requirements.txt && with search search.txt && with asking asking.txt && run=venv/bin/python each redis_py.py queues.py && run=search/bin/python each search.py && run=asking/bin/python each asking.py && watched venv/bin/python watched.py && clustered venv/bin/python clustered.py; }
in_go() { need go && { [ -f go.sum ] || go mod tidy > setup.txt 2>&1 || { tail setup.txt; return 1; }; } && go build -o check . && timeout 120 ./check && watched ./check watched && clustered ./check clustered; }
in_ruby() { need bundle && export BUNDLE_PATH=$PWD/gems && { [ -f Gemfile.lock ] || bundle install --quiet; } && timeout 120 bundle exec ruby check.rb && watched bundle exec ruby watched.rb; }
in_php() { need composer && { [ -d vendor ] || composer install -q --no-interaction; } && timeout 120 php check.php; }
in_java() { need mvn && timeout 300 mvn -q compile exec:java; }
in_rust() { need cargo && cargo build -q --release && timeout 120 target/release/check; }
in_c() {
  need gcc && { [ -d hiredis ] || git -c advice.detachedHead=false clone -q --depth 1 --branch v1.3.0 https://github.com/redis/hiredis; } \
    && gcc -O1 -Ihiredis -o check check.c hiredis/{alloc,net,hiredis,sds,async,read,sockcompat}.c && timeout 60 ./check
}
in_shell() { need curl && timeout 60 bash check.sh; }

free() { python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }
one() {
  local d="$work/$1" src="$here/$1" data; [ "$1" = bun ] && src="$here/node"
  mkdir -p "$d"; cp -r "$src/." "$d/"; [ "$1" = bun ] && cp -r "$here/bun/." "$d/"
  data=$(mktemp -d "$work/data-XXXXXX")
  export PORT=$(free)
  export TLS_PORT=; local tls=()
  [ -z "${CA:-}" ] || { TLS_PORT=$(free); tls=(--tls-port "$TLS_PORT" --tls-cert-file "${CA%ca.crt}server.crt" --tls-key-file "${CA%ca.crt}server.key" --tls-auth-clients no); }
  "$bin" --port "$PORT" "${tls[@]}" --dir "$data" > "$d/server.txt" 2>&1 & local server=$!
  for _ in $(seq 100); do "$bin" cli -p "$PORT" ping > /dev/null 2>&1 && break; sleep 0.05; done
  local from=$SECONDS out code
  out=$(cd "$d" && "in_$1" 2>&1); code=$?
  kill -0 $server 2> /dev/null || { out+=$'\nthe server is gone: '"$(tail -5 "$d/server.txt")"; code=1; }
  kill $server 2> /dev/null; wait $server 2> /dev/null
  case $code in 0) local how=ok;; 3) how=skipped;; *) how=FAILED;; esac
  printf '%-7s %-7s %3ss  %s\n' "$how" "$1" $((SECONDS - from)) "$(if [ $how = FAILED ]; then echo "$out" | tail -40; else echo "$out" | grep 'checks$\|installed$\|built-in' | paste -sd'|' | sed 's/|/, /g'; fi)"
  [ $how != FAILED ]
}
export -f one need each with free group disband watched clustered; for l in node bun python go ruby php java rust c shell; do export -f "in_$l"; done; export here bin work
printf '%s\n' "${langs[@]}" | xargs -P "${JOBS:-4}" -I{} bash -c 'one {}' || { echo "some clients failed"; exit 1; }
