# name arity flags first last step group [scope]   -- scope: o one, m many, a all, s server, k special keys; flag l: only for the log, no list names it
import os
# subcommand:arity:flags, as for commands; @ is for a key right after the subcommand
SUBS = """
acl users:2:an deluser:-3:an setuser:-3:an save:2:an load:2:an getuser:3:an whoami:2:n genpass:-2:n log:-2:an dryrun:-4:an cat:-2:n help:2 list:2:an
client tracking:-3:n kill:-3:an pause:-3:an unpause:2:an reply:3:n setinfo:4:n unblock:-3:an trackinginfo:2:n id:2:n caching:3:n setname:3:n no-touch:3:n info:2:n no-evict:3:an getname:2:n help:2 capa:-3:n list:-2:an getredir:2:n
module load:-3:an unload:3:an help:2 list:2:an loadex:-3:an
script flush:-2:n load:3:n debug:3:n exists:-3:n show:3:n kill:2:n help:2
cluster addslots:-3:a addslotsrange:-4:a bumpepoch:2:a count-failure-reports:3:a countkeysinslot:3 delslots:-3:a delslotsrange:-4:a failover:-2:a flushslot:-3:w flushslots:2:a forget:3:a getkeysinslot:4 help:2 info:2 keyslot:3 links:2 meet:-4:a myid:2 myshardid:2 nodes:2 replicas:3:a replicate:-3:a reset:-2:an saveconfig:2:a set-config-epoch:3:a setslot:-4:a shards:2 slaves:3:a slot-stats:-4 slots:2
function restore:-3:wdn stats:2:n flush:-2:wn load:-3:wdn dump:2:n delete:3:wn help:2 kill:2:n list:-2:n
slowlog len:2:a reset:2:a help:2 get:-2:a
commandlog len:3:a reset:3:a help:2 get:4:a
object freq:3:r@ encoding:3:r@ help:2 idletime:3:r@ refcount:3:r@
xinfo help:2 consumers:4:r@ stream:-3:r@ groups:3:r@
config rewrite:2:an set:-4:an resetstat:2:an get:-3:an help:2
latency history:3:an graph:3:an doctor:2:an reset:-2:an latest:2:an help:2 histogram:-2:an
memory purge:2 doctor:2 malloc-stats:2 help:2 usage:-3:r@ stats:2
xgroup setid:-5:w@ createconsumer:5:wd@ create:-5:wd@ destroy:4:w@ delconsumer:5:w@ help:2
command info:-2 getkeysandflags:-3 count:2 help:2 list:-2 docs:-2 getkeys:-3
sentinel ckquorum:3:an config:-4:an debug:-2:an failover:3:an flushconfig:2:an get-master-addr-by-name:3:an get-primary-addr-by-name:3:an help:2 info-cache:-3:an is-master-down-by-addr:6:an is-primary-down-by-addr:6:an master:3:an masters:2:an monitor:6:an myid:2:an pending-scripts:2:an primaries:2:an primary:3:an remove:3:an replicas:3:an reset:3:an sentinels:3:an set:-5:an simulate-failure:-3:an slaves:3:an
pubsub numpat:2:p shardnumsub:-2:p help:2 shardchannels:-2:p channels:-2:p numsub:-2:p
"""
T = """
get 2 rF 1 1 1 string o
set -3 wd 1 1 1 string o
setnx 3 wdF 1 1 1 string o
setex 4 wd 1 1 1 string o
psetex 4 wd 1 1 1 string o
getset 3 wdF 1 1 1 string o
getdel 2 wF 1 1 1 string o
getex -2 wF 1 1 1 string o
delifeq 3 wF 1 1 1 string o
delex -2 wF 1 1 1 string o
digest 2 rF 1 1 1 string o
mget -2 rF 1 -1 1 string m
mset -3 wd 1 -1 2 string m
msetnx -3 wd 1 -1 2 string m
msetex -4 wdM 0 0 0 string k
append 3 wdF 1 1 1 string o
strlen 2 rF 1 1 1 string o
incr 2 wdF 1 1 1 string o
decr 2 wdF 1 1 1 string o
incrby 3 wdF 1 1 1 string o
decrby 3 wdF 1 1 1 string o
incrbyfloat 3 wdF 1 1 1 string o
increx -2 wdF 1 1 1 string o
getrange 4 r 1 1 1 string o
substr 4 r 1 1 1 string o
setrange 4 wd 1 1 1 string o
lcs -3 r 1 2 1 string m
setbit 4 wd 1 1 1 bitmap o
getbit 3 rF 1 1 1 bitmap o
bitcount -2 r 1 1 1 bitmap o
bitpos -3 r 1 1 1 bitmap o
bitrangeintarray -4 r 1 1 1 bitmap o
bitop -4 wd 2 -1 1 bitmap m
bitfield -2 wd 1 1 1 bitmap o
bitfield_ro -2 rF 1 1 1 bitmap o
pfadd -2 wdF 1 1 1 hyperloglog o
pfcount -2 r 1 -1 1 hyperloglog m
pfmerge -2 wd 1 -1 1 hyperloglog m
pfdebug 3 wda 2 2 1 hyperloglog o
pfselftest 1 a 0 0 0 hyperloglog a
del -2 w 1 -1 1 generic m
unlink -2 wF 1 -1 1 generic m
exists -2 rF 1 -1 1 generic m
touch -2 rF 1 -1 1 generic m
type 2 rF 1 1 1 generic o
expire -3 wF 1 1 1 generic o
pexpire -3 wF 1 1 1 generic o
expireat -3 wF 1 1 1 generic o
pexpireat -3 wF 1 1 1 generic o
ttl 2 rF 1 1 1 generic o
pttl 2 rF 1 1 1 generic o
expiretime 2 rF 1 1 1 generic o
pexpiretime 2 rF 1 1 1 generic o
persist 2 wF 1 1 1 generic o
rename 3 w 1 2 1 generic m
renamenx 3 wF 1 2 1 generic m
copy -3 wd 1 2 1 generic m
move 3 wF 1 1 1 generic m
keys 2 r 0 0 0 generic a
randomkey 1 r 0 0 0 generic a
scan -2 r 0 0 0 generic s
dbsize 1 rF 0 0 0 server a
object -2 r 2 2 1 generic o
dump 2 r 1 1 1 generic o
restore -4 wd 1 1 1 generic o
restore-asking -4 wd 1 1 1 generic o
migrate -6 wM 0 0 0 generic s
sort -2 wdM 1 1 1 generic a
sort_ro -2 rM 1 1 1 generic a
flushdb -1 w 0 0 0 server a
flushall -1 w 0 0 0 server a
swapdb 3 wF 0 0 0 server a
memory -2 r 2 2 1 server s
lpush -3 wdF 1 1 1 list o
rpush -3 wdF 1 1 1 list o
lpushx -3 wdF 1 1 1 list o
rpushx -3 wdF 1 1 1 list o
lpop -2 wF 1 1 1 list o
rpop -2 wF 1 1 1 list o
llen 2 rF 1 1 1 list o
lrange 4 r 1 1 1 list o
lindex 3 r 1 1 1 list o
lset 4 wd 1 1 1 list o
linsert 5 wd 1 1 1 list o
lrem 4 w 1 1 1 list o
ltrim 4 w 1 1 1 list o
lpos -3 r 1 1 1 list o
lmove 5 wd 1 2 1 list m
rpoplpush 3 wd 1 2 1 list m
lmpop -4 wM 0 0 0 list k
blpop -3 wb 1 -2 1 list m
brpop -3 wb 1 -2 1 list m
blmove 6 wdb 1 2 1 list m
lmovem -5 wd 1 2 1 list m
blmovem -6 wdb 1 2 1 list m
brpoplpush 4 wdb 1 2 1 list m
blmpop -5 wbM 0 0 0 list k
hset -4 wdF 1 1 1 hash o
hsetnx 4 wdF 1 1 1 hash o
hmset -4 wdF 1 1 1 hash o
hget 3 rF 1 1 1 hash o
hmget -3 rF 1 1 1 hash o
hgetall 2 r 1 1 1 hash o
hkeys 2 r 1 1 1 hash o
hvals 2 r 1 1 1 hash o
hdel -3 wF 1 1 1 hash o
hexists 3 rF 1 1 1 hash o
hlen 2 rF 1 1 1 hash o
hstrlen 3 rF 1 1 1 hash o
hincrby 4 wdF 1 1 1 hash o
hincrbyfloat 4 wdF 1 1 1 hash o
hrandfield -2 r 1 1 1 hash o
hscan -3 r 1 1 1 hash o
hexpire -6 wF 1 1 1 hash o
hpexpire -6 wF 1 1 1 hash o
hexpireat -6 wF 1 1 1 hash o
hpexpireat -6 wF 1 1 1 hash o
httl -5 rF 1 1 1 hash o
hpttl -5 rF 1 1 1 hash o
hexpiretime -5 rF 1 1 1 hash o
hpexpiretime -5 rF 1 1 1 hash o
hpersist -5 wF 1 1 1 hash o
hgetdel -5 wF 1 1 1 hash o
hgetex -5 wF 1 1 1 hash o
hsetex -6 wdF 1 1 1 hash o
sadd -3 wdF 1 1 1 set o
srem -3 wF 1 1 1 set o
smembers 2 r 1 1 1 set o
sismember 3 rF 1 1 1 set o
smismember -3 rF 1 1 1 set o
scard 2 rF 1 1 1 set o
spop -2 wF 1 1 1 set o
srandmember -2 r 1 1 1 set o
sscan -3 r 1 1 1 set o
smove 4 wF 1 2 1 set m
sinter -2 r 1 -1 1 set m
sunion -2 r 1 -1 1 set m
sdiff -2 r 1 -1 1 set m
sinterstore -3 wd 1 -1 1 set m
sunionstore -3 wd 1 -1 1 set m
sdiffstore -3 wd 1 -1 1 set m
sintercard -3 rM 0 0 0 set k
sdiffcard -3 rM 0 0 0 set k
sunioncard -3 rM 0 0 0 set k
zadd -4 wdF 1 1 1 sorted-set o
zincrby 4 wdF 1 1 1 sorted-set o
zrem -3 wF 1 1 1 sorted-set o
zscore 3 rF 1 1 1 sorted-set o
zmscore -3 rF 1 1 1 sorted-set o
zcard 2 rF 1 1 1 sorted-set o
zcount 4 rF 1 1 1 sorted-set o
zlexcount 4 rF 1 1 1 sorted-set o
zrank -3 rF 1 1 1 sorted-set o
zrevrank -3 rF 1 1 1 sorted-set o
zrange -4 r 1 1 1 sorted-set o
zrevrange -4 r 1 1 1 sorted-set o
zrangebyscore -4 r 1 1 1 sorted-set o
zrevrangebyscore -4 r 1 1 1 sorted-set o
zrangebylex -4 r 1 1 1 sorted-set o
zrevrangebylex -4 r 1 1 1 sorted-set o
zrangestore -5 wd 1 2 1 sorted-set m
zremrangebyrank 4 w 1 1 1 sorted-set o
zremrangebyscore 4 w 1 1 1 sorted-set o
zremrangebylex 4 w 1 1 1 sorted-set o
zpopmin -2 wF 1 1 1 sorted-set o
zpopmax -2 wF 1 1 1 sorted-set o
bzpopmin -3 wbF 1 -2 1 sorted-set m
bzpopmax -3 wbF 1 -2 1 sorted-set m
zmpop -4 wM 0 0 0 sorted-set k
bzmpop -5 wbM 0 0 0 sorted-set k
zrandmember -2 r 1 1 1 sorted-set o
zscan -3 r 1 1 1 sorted-set o
zunion -3 rM 0 0 0 sorted-set k
zinter -3 rM 0 0 0 sorted-set k
zdiff -3 rM 0 0 0 sorted-set k
zunionstore -4 wdM 1 1 1 sorted-set k
zinterstore -4 wdM 1 1 1 sorted-set k
zdiffstore -4 wdM 1 1 1 sorted-set k
zintercard -3 rM 0 0 0 sorted-set k
zmove -4 wd 1 2 1 sorted-set m
bzmove -5 wdb 1 2 1 sorted-set m
zmovemember -6 wd 1 2 1 sorted-set m
geoadd -5 wd 1 1 1 geo o
geopos -2 r 1 1 1 geo o
geodist -4 r 1 1 1 geo o
geohash -2 r 1 1 1 geo o
geosearch -7 r 1 1 1 geo o
geosearchstore -8 wd 1 2 1 geo m
georadius -6 wdM 1 1 1 geo k
georadius_ro -6 r 1 1 1 geo k
georadiusbymember -5 wdM 1 1 1 geo k
georadiusbymember_ro -5 r 1 1 1 geo k
xadd -5 wdF 1 1 1 stream o
xlen 2 rF 1 1 1 stream o
xrange -4 r 1 1 1 stream o
xrevrange -4 r 1 1 1 stream o
xread -4 rbM 0 0 0 stream k
xreadgroup -7 wbM 0 0 0 stream k
xgroup -2 wd 2 2 1 stream o
xack -4 wF 1 1 1 stream o
xpending -3 r 1 1 1 stream o
xclaim -6 wF 1 1 1 stream o
xautoclaim -6 wF 1 1 1 stream o
xinfo -2 r 2 2 1 stream o
xdel -3 wF 1 1 1 stream o
xdelex -5 wF 1 1 1 stream o
xackdel -6 wF 1 1 1 stream o
xnack -7 wF 1 1 1 stream o
xcfgset -2 wF 1 1 1 stream o
xidmprecord 5 wdF 1 1 1 stream o
xtrim -4 w 1 1 1 stream o
xsetid -3 wdF 1 1 1 stream o
qpush -3 wdF 1 1 1 queue o
qpop -2 wbF 1 1 1 queue o
qack -3 wF 1 1 1 queue o
qnack -3 wF 1 1 1 queue o
qextend 4 wF 1 1 1 queue o
qretry -3 wF 1 1 1 queue o
qinfo 2 rF 1 1 1 queue o
qlist -3 r 1 1 1 queue o
lock -4 wdbF 1 1 1 primitive o
unlock 3 wF 1 1 1 primitive o
renew 4 wF 1 1 1 primitive o
lockinfo 2 rF 1 1 1 primitive o
throttle -4 wdF 1 1 1 primitive o
cl.throttle -5 wdF 1 1 1 primitive o
fetch -2 wbF 1 1 1 primitive o
fill 5 wdF 1 1 1 primitive o
json.set -4 wd 1 1 1 json o
json.get -2 r 1 1 1 json o
json.mget -3 r 1 -2 1 json m
json.mset -4 wd 1 -1 3 json m
json.merge -4 wd 1 1 1 json o
json.del -2 w 1 1 1 json o
json.forget -2 w 1 1 1 json o
json.type -2 r 1 1 1 json o
json.numincrby 4 wd 1 1 1 json o
json.nummultby 4 wd 1 1 1 json o
json.numpowby 4 wd 1 1 1 json o
json.strappend -3 wd 1 1 1 json o
json.strlen -2 r 1 1 1 json o
json.arrappend -3 wd 1 1 1 json o
json.arrindex -4 r 1 1 1 json o
json.arrinsert -5 wd 1 1 1 json o
json.arrlen -2 r 1 1 1 json o
json.arrpop -2 w 1 1 1 json o
json.arrtrim 5 w 1 1 1 json o
json.objkeys -2 r 1 1 1 json o
json.objlen -2 r 1 1 1 json o
json.toggle 3 w 1 1 1 json o
json.clear -2 w 1 1 1 json o
json.resp -2 r 1 1 1 json o
json.debug -2 rM 0 0 0 json k
vadd -5 wd 1 1 1 vector o
vsim -4 r 1 1 1 vector o
vrem 3 w 1 1 1 vector o
vcard 2 rF 1 1 1 vector o
vdim 2 rF 1 1 1 vector o
vemb -3 rF 1 1 1 vector o
vinfo 2 rF 1 1 1 vector o
vismember 3 rF 1 1 1 vector o
vrandmember -2 r 1 1 1 vector o
vsetattr 4 wF 1 1 1 vector o
vgetattr 3 rF 1 1 1 vector o
vlinks -3 r 1 1 1 vector o
vrange -4 r 1 1 1 vector o
bf.reserve -4 wd 1 1 1 bloom o
bf.add 3 wd 1 1 1 bloom o
bf.madd -3 wd 1 1 1 bloom o
bf.insert -4 wd 1 1 1 bloom o
bf.exists 3 rF 1 1 1 bloom o
bf.mexists -3 rF 1 1 1 bloom o
bf.info -2 rF 1 1 1 bloom o
bf.card 2 rF 1 1 1 bloom o
bf.scandump 3 rF 1 1 1 bloom o
bf.loadchunk 4 wd 1 1 1 bloom o
bf.debug 2 rF 1 1 1 bloom o
cf.reserve -3 wd 1 1 1 cuckoo o
cf.add 3 wd 1 1 1 cuckoo o
cf.addnx 3 wd 1 1 1 cuckoo o
cf.insert -4 wd 1 1 1 cuckoo o
cf.insertnx -4 wd 1 1 1 cuckoo o
cf.exists 3 rF 1 1 1 cuckoo o
cf.mexists -3 rF 1 1 1 cuckoo o
cf.del 3 wF 1 1 1 cuckoo o
cf.count 3 rF 1 1 1 cuckoo o
cf.compact 2 w 1 1 1 cuckoo o
cf.info 2 rF 1 1 1 cuckoo o
cf.scandump 3 rF 1 1 1 cuckoo o
cf.loadchunk 4 wd 1 1 1 cuckoo o
cf.debug 2 rF 1 1 1 cuckoo o
cms.initbydim -4 wd 1 1 1 cms o
cms.initbyprob -4 wd 1 1 1 cms o
cms.incrby -4 wd 1 1 1 cms o
cms.query -3 r 1 1 1 cms o
cms.merge -4 wdM 1 1 1 cms k
cms.info 2 r 1 1 1 cms o
topk.reserve -3 wd 1 1 1 topk o
topk.add -3 wd 1 1 1 topk o
topk.incrby -4 wd 1 1 1 topk o
topk.query -3 r 1 1 1 topk o
topk.count -3 r 1 1 1 topk o
topk.list -2 r 1 1 1 topk o
topk.info 2 r 1 1 1 topk o
topk._add_seeded -4 wdl 1 1 1 topk o
topk._incrby_seeded -5 wdl 1 1 1 topk o
tdigest.create -2 wd 1 1 1 tdigest o
tdigest.reset 2 wd 1 1 1 tdigest o
tdigest.add -3 wd 1 1 1 tdigest o
tdigest.merge -4 wdM 1 1 1 tdigest k
tdigest.min 2 r 1 1 1 tdigest o
tdigest.max 2 r 1 1 1 tdigest o
tdigest.quantile -3 r 1 1 1 tdigest o
tdigest.cdf -3 r 1 1 1 tdigest o
tdigest.rank -3 r 1 1 1 tdigest o
tdigest.revrank -3 r 1 1 1 tdigest o
tdigest.byrank -3 r 1 1 1 tdigest o
tdigest.byrevrank -3 r 1 1 1 tdigest o
tdigest.trimmed_mean 4 r 1 1 1 tdigest o
tdigest.info 2 r 1 1 1 tdigest o
tdigest._read_add -3 wdl 1 1 1 tdigest o
ft.create -5 wd 0 0 0 search a
ft._createifnx -5 wd 0 0 0 search a
ft.alter -6 wd 0 0 0 search a
ft._alterifnx -6 wd 0 0 0 search a
ft.dropindex -2 w 0 0 0 search a
ft._dropindexifx -2 w 0 0 0 search a
ft.aliasadd 3 wd 0 0 0 search a
ft._aliasaddifnx 3 wd 0 0 0 search a
ft.aliasupdate 3 wd 0 0 0 search a
ft.aliasdel 2 w 0 0 0 search a
ft._aliasdelifx 2 w 0 0 0 search a
ft.search -3 r 0 0 0 search s
ft.tagvals 3 r 0 0 0 search s
ft.aliaslist 2 r 0 0 0 search s
ft.explain -3 r 0 0 0 search s
ft.explaincli -3 r 0 0 0 search s
ft.info 2 r 0 0 0 search s
ft._list -1 r 0 0 0 search s
ft.config -2 r 0 0 0 search s
ft.aggregate -3 r 0 0 0 search s
ft.hybrid -7 r 0 0 0 search s
ft.cursor -2 r 0 0 0 search s
ft.sugadd -4 wd 1 1 1 search o
ft.sugget -3 r 1 1 1 search o
ft.sugdel 3 w 1 1 1 search o
ft.suglen 2 r 1 1 1 search o
ts.create -2 wdF 1 1 1 timeseries o
ts.alter -2 wd 1 1 1 timeseries o
ts.add -4 wd 1 1 1 timeseries o
ts.madd -4 wd 1 -1 3 timeseries m
ts.incrby -3 wd 1 1 1 timeseries o
ts.decrby -3 wd 1 1 1 timeseries o
ts.del 4 w 1 1 1 timeseries o
ts.createrule -6 wF 1 2 1 timeseries m
ts.deleterule 3 wF 1 2 1 timeseries m
ts.get -2 rF 1 1 1 timeseries o
ts.range -4 r 1 1 1 timeseries o
ts.revrange -4 r 1 1 1 timeseries o
ts.nrange -5 rM 0 0 0 timeseries k
ts.nrevrange -5 rM 0 0 0 timeseries k
ts.read -3 rb 1 1 1 timeseries o
ts.info -2 rF 1 1 1 timeseries o
ts.mget -3 r 0 0 0 timeseries a
ts.mrange -4 r 0 0 0 timeseries a
ts.mrevrange -4 r 0 0 0 timeseries a
ts.queryindex -2 r 0 0 0 timeseries a
ts.querylabels -2 r 0 0 0 timeseries a
ts._with -5 wMl 0 0 0 timeseries k
table._make -4 wdl 1 1 1 sql o
table._change -4 wdl 1 1 1 sql o
ping -1 F 0 0 0 connection s
echo 2 F 0 0 0 connection s
hello -1 Fnx 0 0 0 connection s
auth -2 Fnx 0 0 0 connection s
quit -1 Fnx 0 0 0 connection s
reset 1 Fnx 0 0 0 connection s
select 2 F 0 0 0 connection s
client -2 n 0 0 0 connection s
command -1 0 0 0 0 server s
info -1 0 0 0 0 server s
config -2 an 0 0 0 server s
time 1 F 0 0 0 server s
save 1 an 0 0 0 server s
bgsave -1 an 0 0 0 server s
bgrewriteaof 1 an 0 0 0 server s
rekey 1 an 0 0 0 server s
lastsave 1 F 0 0 0 server s
shutdown -1 an 0 0 0 server s
debug -2 an 0 0 0 server s
slowlog -2 a 0 0 0 server s
commandlog -2 a 0 0 0 server s
latency -2 an 0 0 0 server s
monitor 1 an 0 0 0 server s
role 1 Fn 0 0 0 server s
replicaof 3 an 0 0 0 server s
slaveof 3 an 0 0 0 server s
failover -1 an 0 0 0 server s
sentinel -2 an 0 0 0 server s
follow -2 an 0 0 0 server s
wait 3 b 0 0 0 generic s
waitaof 4 b 0 0 0 generic s
acl -2 an 0 0 0 server s
multi 1 Fn 0 0 0 transactions s
exec 1 n 0 0 0 transactions s
discard 1 Fn 0 0 0 transactions s
watch -2 Fn 1 -1 1 transactions s
unwatch 1 Fn 0 0 0 transactions s
subscribe -2 pn 0 0 0 pubsub s
unsubscribe -1 pn 0 0 0 pubsub s
psubscribe -2 pn 0 0 0 pubsub s
punsubscribe -1 pn 0 0 0 pubsub s
ssubscribe -2 pn 0 0 0 pubsub s
sunsubscribe -1 pn 0 0 0 pubsub s
publish 3 pF 0 0 0 pubsub s
spublish 3 pF 0 0 0 pubsub s
pubsub -2 p 0 0 0 pubsub s
eval -3 nMv 0 0 0 scripting s
evalsha -3 nMv 0 0 0 scripting s
eval_ro -3 nMv 0 0 0 scripting s
evalsha_ro -3 nMv 0 0 0 scripting s
script -2 n 0 0 0 scripting s
fcall -3 nMv 0 0 0 scripting s
fcall_ro -3 nMv 0 0 0 scripting s
function -2 n 0 0 0 scripting s
history -2 rn 1 1 1 history s
asof -3 rn 0 0 0 history s
revert 3 wdn 1 1 1 history s
sql -2 rn 0 0 0 sql s
cluster -2 0 0 0 0 server s
readonly 1 F 0 0 0 connection s
readwrite 1 F 0 0 0 connection s
asking 1 F 0 0 0 connection s
module -2 an 0 0 0 server s
"""
flag={'w':'W','r':'R','d':'OOM','a':'ADM','p':'PUB','n':'NOS','b':'BLK','F':'FAST','M':'MOV','x':'NOAUTH','v':'SCR','l':'LOG'}
scope={'o':'.One','m':'.Many','a':'.All','s':'.Server','k':'.Asks'}
rows=[]
for l in T.strip().splitlines():
    p=l.split()
    n,ar,fl,a,b,c,g,s=p
    v=''.join(x.capitalize() for x in n.replace('.','_').replace('-','_').split('_'))
    fs=' | '.join(flag[x] for x in fl if x!='0') or '0'
    rows.append((n,v,ar,fs,a,b,c,g,s))
out=['/// Every command: its name, how many arguments it takes, where its keys are, and how much of the',
'/// keyspace it needs. Dispatch, ACLs, `COMMAND`, key extraction and locking all read this table.',
'namespace engine','',
'pub const W: u32 = 1 // writes',
'pub const R: u32 = 2 // only reads',
'pub const OOM: u32 = 4 // refused when out of memory',
'pub const ADM: u32 = 8',
'pub const PUB: u32 = 16',
'pub const NOS: u32 = 32 // not from a script',
'pub const BLK: u32 = 64 // may wait',
'pub const FAST: u32 = 128',
'pub const MOV: u32 = 256 // keys depend on other arguments',
'pub const NOAUTH: u32 = 512 // allowed before a password',
'pub const SCR: u32 = 1024 // runs a script',
'pub const LOG: u32 = 2048 // how the log says something: no list names it',
'',
'/// What a command locks. `Asks` finds its keys with `keys_of`.',
'@derive(Copy, Eq) pub enum Scope { One, Many, All, Server, Asks }','',
'@derive(Copy, Eq) pub enum Cmd {']
line='   '
for r in rows:
    if len(line)+len(r[1])+2>116:
        out.append(line); line='   '
    line+=' '+r[1]+','
out.append(line.rstrip(','))
groups=[]
for r in rows:
    if r[7] not in groups: groups.append(r[7])
gv=lambda g:''.join(x.capitalize() for x in g.split('-'))
def pack(n):
    b=n.encode(); assert len(b)<=24
    b=b+bytes(24-len(b))
    return [int.from_bytes(b[i:i+8],'little') for i in (0,8,16)]
out+=['}','','@derive(Copy, Eq) pub enum Topic { '+', '.join(gv(g) for g in groups)+' }','',
'pub fn topic_name(g: Topic) -> str {','    match g {']
out+=[f'        .{gv(g)} => "{g}"' for g in groups]
out+=['    }','}','',
'/// A command name in lower case, packed into three words: compared and hashed without a loop.',
'@derive(Copy, Eq) pub struct Name { a: u64, b: u64, c: u64 }','',
'@inline',
'pub fn pack_name(d: [u8]) -> Name {',
'    let w: [u64; 3] = [0; 3]',
'    if d.len() > 24 { return Name { a: 0, b: 0, c: 0 } }',
'    for i in 0..d.len() {',
'        let c = d[i]',
"        let l = if c >= 'A' && c <= 'Z' { c | 32 } else { c }",
'        w[i >> 3] = w[i >> 3] | (l.to_u64() << ((i & 7) * 8))',
'    }',
'    Name { a: w[0], b: w[1], c: w[2] }',
'}','',
'pub fn Name.text(n: Name) -> Vec<u8> {',
'    let v: Vec<u8> = Vec.with_capacity(24)',
'    for w in [n.a, n.b, n.c] {',
'        let x = w',
'        while x != 0 { v.push((x & 255).to_u8()); x = x >> 8 }',
'    }',
'    v',
'}','',
'@derive(Copy) pub struct Spec { id: Cmd, name: Name, arity: i64, flags: u32, first: i64, last: i64, step: i64, topic: Topic, scope: Scope }','',
f'pub const COMMANDS: u64 = {len(rows)}','',
'pub fn spec(i: u64) -> Spec { TABLE[i] }','',
'/// Whether people get to see a command where all are listed.','pub fn listed(i: u64) -> bool { (TABLE[i].flags & LOG) == 0 }','',
'const TABLE: ['+f'Spec; {len(rows)}] = [']
for n,v,ar,fs,a,b,c,g,s in rows:
    p=pack(n)
    out.append(f'    // {n}')
    out.append(f'    Spec {{ id: .{v}, name: Name {{ a: {p[0]:#x}, b: {p[1]:#x}, c: {p[2]:#x} }}, arity: {ar}, flags: {fs}, first: {a}, last: {b}, step: {c}, topic: .{gv(g)}, scope: {scope[s]} }},')
out.append(']')
out+=['','/// The subcommands of a command, each with how many arguments it takes. Empty for commands without.',
'pub fn subs_of(id: Cmd) -> str {','    match id {']
for l in SUBS.strip().splitlines():
    n,rest=l.split(' ',1)
    out.append(f'        .{n.capitalize()} => "{" ".join(":".join(x.split(":")[:2]) for x in rest.split())}"')
out+=['        _ => ""','    }','}']
names=[]; bases=[]
for l in SUBS.strip().splitlines():
    n,*rest=l.split(' ')
    bases.append(f'        .{n.capitalize()} => {len(names)}')
    names+=[f'"{n}|{x.split(":")[0]}"' for x in rest]
out+=['','/// All subcommands in one row, those of a command side by side.',f'pub const SUBS: u64 = {len(names)}',
'','pub fn sub_name(i: u64) -> str { SUB_NAMES[i] }','',f'const SUB_NAMES: [str; {len(names)}] = [']
for i in range(0,len(names),10): out.append('    '+', '.join(names[i:i+10])+',')
of={r[0]:r for r in rows}
out+=[']','','/// A subcommand as a command of its own, numbered like `sub_name`, which has its name. The id is that of the whole command.','pub fn sub_spec(i: u64) -> Spec { SUB_TABLE[i] }','',f'const SUB_TABLE: [Spec; {len(names)}] = [']
for l in SUBS.strip().splitlines():
    n,*rest=l.split(' ')
    for x in rest:
        sub,ar,fl=(x+':').split(':')[:3]
        w=pack(n+'|'+sub if len(n+sub)<24 else ''); k=2 if '@' in fl else 0
        fs=' | '.join(flag[c] for c in fl if c!='@') or '0'
        out.append(f'    // {n}|{sub}')
        out.append(f'    Spec {{ id: .{of[n][1]}, name: Name {{ a: {w[0]:#x}, b: {w[1]:#x}, c: {w[2]:#x} }}, arity: {ar}, flags: {fs}, first: {k}, last: {k}, step: {k//2}, topic: .{gv(of[n][7])}, scope: {scope[of[n][8]]} }},')
out+=[']','','/// Where the subcommands of a command start.','pub fn sub_base(id: Cmd) -> u64 {','    match id {']+bases+['        _ => 0','    }','}']
open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','engine','table.blood'),'w').write('\n'.join(out)+'\n')
# What `help` and COMMAND DOCS say, in the order of the rows above.
words={}
for l in open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'words.txt'),encoding='utf-8'):
    if l.strip() and l[0]!='#':
        name,rest=l.rstrip('\n').split(' | ',1) if ' | ' in l else (l,'')
        syntax,_,about=rest.rpartition(' | ')
        words[name]=(syntax.strip(),about.strip() or rest.strip(' |'))
subnames=[f'{l.split(" ")[0]} {x.split(":")[0]}' for l in SUBS.strip().splitlines() for x in l.split(' ')[1:]]
quoted=lambda s:'"'+s.replace('\\','\\\\').replace('"','\\"').replace('$','$$')+'"'
w=['/// What commands take and do, in words. Generated by tools/gen_table.py from tools/words.txt.','namespace engine','']
for what,names_ in (('COMMAND',[r[0] for r in rows]),('SUB',subnames)):
    for i,part in enumerate(('SYNTAX','ABOUT')):
        w.append(f'const {what}_{part}: [str; {len(names_)}] = [')
        w+=['    '+quoted(words[n][i])+',' for n in names_]
        w+=[']','']
w+=['/// The arguments of a command.','pub fn syntax_of(i: u64) -> str { COMMAND_SYNTAX[i] }','','/// What a command does.','pub fn about(i: u64) -> str { COMMAND_ABOUT[i] }','',
'/// The same for subcommands, numbered like `sub_name`.','pub fn sub_syntax(i: u64) -> str { SUB_SYNTAX[i] }','pub fn sub_about(i: u64) -> str { SUB_ABOUT[i] }']
open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','engine','words.blood'),'w',encoding='utf-8').write('\n'.join(w)+'\n')
print(len(rows))
