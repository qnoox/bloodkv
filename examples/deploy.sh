#!/bin/bash
# Only one deployment at a time, whoever starts it and wherever: examples/deploy.sh ./my-deploy-script [argument ...]
#
# The lock ends by itself if this machine dies. While all is well it is renewed. The command gets the fencing token
# as DEPLOY_TOKEN, a number that grows with every deployment, to turn down stragglers.
set -u
kv() { ${BLOODKV_CLI:-bloodkv cli} "$@"; }
me=$(hostname)-$$ key=lock:deploy ttl=30000

token=$(kv LOCK $key "$me" $ttl WAIT "${WAIT:-60000}")
[ -n "$token" ] || { echo "somebody else is deploying, giving up" >&2; exit 75; }

while sleep 10; do kv RENEW $key "$me" $ttl > /dev/null; done & renewing=$!
trap 'kill $renewing; kv UNLOCK $key "$me" > /dev/null' EXIT

DEPLOY_TOKEN=$token "$@"
