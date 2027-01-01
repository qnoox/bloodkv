"""Every command with arguments nobody sane would send: numbers at the edge of what fits, options in
the wrong place, keys of the wrong type. Replies do not matter here; the server has to live."""
import os, random, socket
from rig import *

SEED, TIMES = int(os.environ.get("SEED", 1)), int(os.environ.get("TIMES", 1))
rnd = random.Random(SEED)
I63, U64 = 2**63, 2**64
NUMS = [0, 1, -1, 2, 3, 5, 10, 100, 127, 128, 255, 256, 1000, 65535, 65536, 2**31 - 1, 2**31, 2**32 - 1, 2**32, 2**53, I63 - 1, -I63, I63, U64 - 1, U64, -2**31, -100, -2, -3,
        "0.5", "-0", "+1", "1e308", "-1e308", "1e-320", "inf", "-inf", "nan", "3.0", "0x10", "01", " 1", "", "1e19", "-1e19", "99999999999999999999999"]
WORDS = """NX XX GT LT CH INCR EX PX EXAT PXAT KEEPTTL GET PERSIST WITHSCORES WITHSCORE LIMIT COUNT MATCH TYPE BYSCORE BYLEX REV STORE STOREDIST ASC DESC ALPHA BY LEFT RIGHT BEFORE AFTER
ANY WITHCOORD WITHDIST WITHHASH FROMMEMBER FROMLONLAT BYRADIUS BYBOX m km ft WEIGHTS AGGREGATE SUM MIN MAX MAXLEN MINID NOMKSTREAM ~ = * $ > - + BLOCK STREAMS GROUP CONSUMERS IDLE TIME RETRYCOUNT FORCE JUSTID
LASTID ENTRIESADDED MAXDELETEDID ENTRIESREAD MKSTREAM CREATE SETID DESTROY CREATECONSUMER DELCONSUMER STREAM GROUPS FULL FIELDS OVERFLOW WRAP SAT FAIL SET INCRBY u8 i64 u63 i1 u64 #1 #-1 BIT BYTE AND OR XOR NOT RANK
REPLACE ABSTTL IDLETIME FREQ DB COPY ASYNC SYNC NOVALUES DELAY PRIORITY VT ID RETRIES WAIT TTL DEDUP AT VALUES FP32 ELE REDUCE SETATTR FILTER EF M CAS BIN Q8 NOQUANT TRUTH EPSILON
IFEQ IFNE IFDEQ IFDNE BYINT BYFLOAT LBOUND UBOUND SATURATE ENX KEEPREF DELREF ACKED IDS IDMP IDMPAUTO IDMP-MAXSIZE CLAIM MAXCOUNT MAXSIZE SILENT FATAL EXACTLY OBO BULK MEMBERS APPROX ZEROS DIFF ONE BYPOLYGON FNX FXX MEMORY HELP DOCS LIST INFO LEN RESET [a (a [z (5 ( [ 0-0 1-1 1-* 0-1 18446744073709551615-18446744073709551615 9223372036854775807-0 $ $.a $..* .a $[0] $[-1:] {"a":[1,2,{"b":null}]} [1] 1 "x" null true .a>1""".split()
KEYS = ["str", "int", "list", "hash", "set", "zset", "geo", "stream", "json", "vec", "queue", "lock", "hll", "none", "new"]
SKIP = set("shutdown quit monitor debug subscribe psubscribe ssubscribe replicaof slaveof psync sync reset auth acl config client save bgsave bgrewriteaof failover hello eval evalsha eval_ro evalsha_ro function script fcall fcall_ro latency module multi exec watch".split())

FILL = [l.split() for l in """SET str hello
SET int 9223372036854775806
RPUSH list a b c 1 2 3
HSET hash a 1 b 2 n 9223372036854775807 f 1.5
SADD set a b c 1 2 3
ZADD zset 1 a 2 b inf c -inf d 1e308 e
GEOADD geo 13.36 38.11 a 15.08 37.50 b
XADD stream 1-1 a 1
XADD stream 5-18446744073709551615 a 1
XGROUP CREATE stream g 0
XREADGROUP GROUP g c COUNT 1 STREAMS stream >
JSON.SET json $ {"a":[1,2,9223372036854775807],"b":"x","c":{"d":1.5}}
VADD vec VALUES 2 1 0 a
VADD vec VALUES 2 0 1 b SETATTR {"a":2}
QPUSH queue a
QPUSH queue b PRIORITY 5
QPOP queue
PFADD hll a b c
LOCK lock me 100000
FT.CREATE idx SCHEMA a TEXT b TAG n NUMERIC SORTABLE f NUMERIC t TEXT SORTABLE g GEO
FT.CREATE docs ON JSON SCHEMA $.a[*] AS a NUMERIC $.b AS b TAG $.c AS c TEXT
HSET words a hello t world b red,blue n 5 g 13.36,38.11""".split("\n")]
BITS = "a b hello wor* *l* %helo% w'h?l*' \"a b\" @a:x @b:{red|b*} @n:[N N] @n:[(N N] @n>=N @n==N @g:[N N N km] @t|a:( ( ) | - ~ : = > < >= $p $ { } [ ] \" ' * % => =>{$weight:N;} =>{$slop:N;$inorder:true;} =>[KNN @ isempty(@a) ismissing(@b) \\ ; , + N".split()


def every(c):
    """What COMMAND says of all commands, those too that are only for the log and in no list."""
    return c.call("COMMAND") + c.call("COMMAND", "INFO", *"topk._add_seeded topk._incrby_seeded tdigest._read_add ts._with table._make table._change".split())


def arg():
    k = rnd.random()
    if k < 0.36: return rnd.choice(NUMS)
    if k < 0.62: return rnd.choice(WORDS)
    if k < 0.80: return rnd.choice(["a", "b", "c", "g", "c1", "me", "n", "f", "x" * 70, "\x00\xff", "*", "[a-", "\\"])
    return rnd.choice(KEYS)


# Orders that make some sense, so that the wild parts get further in.
SHAPES = [s.split() for s in """SETRANGE K N x|GETRANGE K N N|SETBIT K N 1|GETBIT K N|BITCOUNT K N N BIT|BITPOS K 1 N N BIT|BITFIELD K SET u8 N N INCRBY i64 N N|BITFIELD K OVERFLOW SAT INCRBY i63 N N OVERFLOW FAIL INCRBY u1 N N
BITFIELD K GET u63 N GET i64 #N|INCRBY K N|DECRBY K N|INCRBYFLOAT K N|HINCRBY K n N|HINCRBYFLOAT K f N|EXPIRE K N|PEXPIRE K N|EXPIREAT K N|PEXPIREAT K N NX|SET K v EX N|SET K v PX N|SET K v PXAT N|GETEX K EX N|SETEX K N v|PSETEX K N v
LRANGE K N N|LINDEX K N|LSET K N v|LREM K N a|LTRIM K N N|LPOP K N|RPOP K N|LPOS K a RANK N COUNT N MAXLEN N|LMPOP N K LEFT COUNT N|SORT K LIMIT N N ALPHA|SORT K BY *->n GET # LIMIT N N
SRANDMEMBER K N|SPOP K N|SSCAN K N COUNT N|SINTERCARD N K LIMIT N|HRANDFIELD K N WITHVALUES|HSCAN K N COUNT N|HEXPIRE K N FIELDS N a b|HPEXPIREAT K N FIELDS 1 a|HGETEX K EX N FIELDS 1 a|SCAN N COUNT N
ZADD K N a N b|ZADD K INCR N a|ZINCRBY K N a|ZRANGE K N N BYSCORE LIMIT N N|ZRANGE K N N REV WITHSCORES|ZRANGEBYSCORE K N N LIMIT N N|ZCOUNT K N N|ZREMRANGEBYRANK K N N|ZREMRANGEBYSCORE K N N|ZPOPMIN K N|ZPOPMAX K N|ZRANDMEMBER K N WITHSCORES
ZUNIONSTORE new N K K WEIGHTS N N AGGREGATE SUM|ZINTERCARD N K LIMIT N|ZMPOP N K MAX COUNT N|GEOADD K N N x|GEOSEARCH K FROMLONLAT N N BYRADIUS N km COUNT N|GEOSEARCH K FROMMEMBER a BYBOX N N m ASC|GEODIST K a b
XADD K N-N a 1|XADD K N-* a 1|XADD K MAXLEN ~ N LIMIT N * a 1|XADD K MINID N-N * a 1|XTRIM K MAXLEN N|XTRIM K MINID N LIMIT N|XRANGE K N N-N COUNT N|XREVRANGE K + N COUNT N|XRANGE K (N +|XREAD COUNT N STREAMS K N-N
XSETID K N-N ENTRIESADDED N MAXDELETEDID N-N|XGROUP CREATE K h N ENTRIESREAD N|XGROUP SETID K g N-N ENTRIESREAD N|XREADGROUP GROUP g c COUNT N STREAMS K >|XREADGROUP GROUP h c COUNT N STREAMS K >|XREADGROUP GROUP g c STREAMS K N|XPENDING K g IDLE N - + N|XINFO STREAM K FULL COUNT N|XINFO GROUPS K
XCLAIM K g c N 1-1 IDLE N RETRYCOUNT N|XCLAIM K g c N 1-1 TIME N FORCE LASTID N-N|XAUTOCLAIM K g c N N COUNT N JUSTID|XACK K g N-N|XDEL K N-N|XPENDING K g
QPUSH K a DELAY N|QPUSH K a PRIORITY N ID N|QPUSH K a RETRIES N|QPUSH K a AT N|QPOP K COUNT N VT N|QEXTEND K N N|QNACK K a DELAY N|QLIST K READY N N|QRETRY K N|LOCK K me N|RENEW K me N|THROTTLE K N N N|THROTTLE K N N N N|CL.THROTTLE K N N N N|FETCH K N N|FILL K N v N
JSON.NUMINCRBY K $..* N|JSON.NUMMULTBY K $..* N|JSON.ARRPOP K $.a N|JSON.ARRINSERT K $.a N 1|JSON.ARRTRIM K $.a N N|JSON.ARRINDEX K $.a 1 N N|JSON.GET K $.a[N:N:N]|JSON.GET K $.a[N,N]|JSON.SET K $.a[N] N
VADD K VALUES 2 N N x|VADD K VALUES N 1 2 x EF N M N|VADD K REDUCE N VALUES 2 1 2 x|VSIM K VALUES 2 N N COUNT N EF N FILTER .a%N==N WITHSCORES|VSIM K ELE a COUNT N EPSILON N FILTER-EF N|VRANDMEMBER K N|VRANGE K - + N
RESTORE new N abc|OBJECT FREQ K|SETBIT new N 1|COPY K new DB N|MOVE K N|SELECT N|SWAPDB N N|HISTORY K N N|HISTORY K LIMIT N|HISTORY K WITHIDS SINCE N|HISTORY K PREVIEW N COUNT N|ASOF N GET K|ASOF N-N GET K|REVERT K N|REVERT K N-N|GETAT K N|WAIT N 1|WAITAOF N N 1|SLOWLOG GET N|MEMORY USAGE K SAMPLES N|COMMAND GETKEYS EVAL x N a|COMMAND GETKEYS ZUNIONSTORE a N b
FT.SEARCH I Q|FT.SEARCH I Q LIMIT N N|FT.SEARCH I Q SORTBY n DESC LIMIT 0 N|FT.SEARCH I Q PARAMS 2 p N|FT.SEARCH I Q RETURN N a b AS c n|FT.SEARCH I Q INKEYS N words hash|FT.SEARCH I Q SLOP N INORDER WITHSCORES|FT.SEARCH I Q FILTER n N N|FT.SEARCH I Q GEOFILTER g N N N km|FT.SEARCH I Q TIMEOUT N INFIELDS N a t|FT.SEARCH I Q SCORER BM25STD.TANH BM25STD_TANH_FACTOR N
FT.EXPLAIN I Q|FT.EXPLAINCLI I Q|FT.TAGVALS I b|FT.INFO I|FT.CREATE new PREFIX N a b SCHEMA a TEXT WEIGHT N|FT.CREATE new STOPWORDS N a b SCHEMA a TAG SEPARATOR N|FT.CREATE new SCORE N SCHEMA n NUMERIC|FT.ALTER I SCHEMA ADD N TAG|FT.ALIASADD N I|FT.DROPINDEX new DD|FT.DROPINDEX I|HSET words n N g N,N t N a N
SET K v IFEQ N|CAS K a N|CAD K N|DELIFEQ K N|LCS str K MINMATCHLEN N IDX|OBJECT IDLETIME K|DUMP K|TOUCH K|RENAME K new|PFMERGE new K|SETRANGE new N y
SET K v IFDEQ N|DELEX K IFDNE N|DIGEST K|MSETEX N K v new v PX N|INCREX K BYINT N LBOUND N UBOUND N SATURATE PX N|INCREX K BYFLOAT N LBOUND N UBOUND N EXAT N|INCREX K UBOUND N ENX|BITRANGEINTARRAY K N N BIT LIMIT N ZEROS|BITRANGEINTARRAY K N N|BITOP ANDOR new K K str|BITOP ONE K K K
LMOVEM K new LEFT RIGHT COUNT N BULK|LMOVEM K K RIGHT LEFT EXACTLY N OBO|ZMOVE K new BYSCORE N N COUNT N|ZMOVE K K MIN COUNT N|ZMOVEMEMBER K K MEMBERS N a b|SDIFFCARD N K K LIMIT N|SUNIONCARD N K K APPROX LIMIT N|HSETEX K NX EX N FIELDS N a b|HGETDEL K FIELDS N a b|HEXPIRE K N GT FIELDS N a b
XADD K ACKED MAXLEN N IDMP p N * a 1|XADD K IDMPAUTO N * a N|XADD K DELREF MINID ~ N-N LIMIT N * a 1|XTRIM K MAXLEN N ACKED|XTRIM K MINID N DELREF|XDELEX K DELREF IDS N 1-1 N-N|XACKDEL K g ACKED IDS N 1-1 N-N|XNACK K g FAIL IDS N 1-1 N-N RETRYCOUNT N FORCE|XNACK K g SILENT IDS 1 1-1
XCFGSET K IDMP-DURATION N IDMP-MAXSIZE N|XIDMPRECORD K p N 1-1|XREADGROUP GROUP g c COUNT N CLAIM N STREAMS K >|XREAD MAXCOUNT N MAXSIZE N COUNT N STREAMS K 0
GEOSEARCH K BYPOLYGON N N N N N N N ASC COUNT N WITHDIST|GEOSEARCHSTORE new K BYPOLYGON 3 13 37 16 37 N N|JSON.NUMPOWBY K $..* N|JSON.NUMPOWBY K .a N|JSON.RESP K $.a[N]|JSON.DEBUG MEMORY K $..*|COMMANDLOG GET N SLOW|COMMANDLOG GET N LARGE-REPLY""".replace("\n", "|").split("|")]


def command(table):
    if rnd.random() < 0.6:
        s = []
        for w in rnd.choice(SHAPES):
            if w == "K": w = rnd.choice(KEYS)
            if w == "I": w = rnd.choice(["idx", "docs"])
            if w == "Q": w = rnd.choice(["", " "]).join(rnd.choice(BITS) for _ in range(rnd.randrange(1, 9)))
            while "N" in w and w not in WORDS and not w.isalpha() or w == "N": w = w.replace("N", str(rnd.choice(NUMS)), 1)
            s.append(w)
        return s
    name, arity, first = rnd.choice(table)
    n = arity - 1 if arity > 0 else -arity - 1 + min(rnd.randrange(7), rnd.randrange(7))
    a = [arg() for _ in range(n)]
    if first > 0 and len(a) >= first and rnd.random() < 0.9: a[first - 1] = rnd.choice(KEYS)
    return [name] + a


def test_wild_arguments():
    s = Server("--maxmemory", "400mb", "--save", "")
    table = [(n.decode(), ar, first) for n, ar, _, first, *_ in every(s.conn())]
    table = [t for t in table if t[0] not in SKIP and not t[0].startswith(("bl", "bz", "br", "wait"))]
    assert len(table) > 200, len(table)
    r, stops = s.conn(timeout=3), {}
    for round in range(120 * TIMES):
        batch = [["FLUSHALL"]] * (round % 4 == 0) + FILL + [command(table) for _ in range(150)]
        try:
            r.many(batch)
        except socket.timeout:
            r = s.conn(timeout=3)  # something waits, as it may
        except ConnectionError:
            time.sleep(0.3)
            if s.p.poll() is None:
                r = s.conn(timeout=3)
                continue
            log = s.output()
            trap = log[log.rfind("trap") - 6:].split("\n")[0]
            if trap not in stops:
                stops[trap] = blame(batch)
            s = Server("--maxmemory", "400mb", "--save", "")
            r = s.conn(timeout=3)
    assert not stops, "\n" + "\n".join("  %s\n      after %r" % x for x in stops.items())
    eq(s.conn().call("PING"), "PONG")
    eq(s.stop(), 0)


LUA = """return redis.call(ARGV[1],unpack(ARGV,2))|return redis.pcall(ARGV[1],unpack(ARGV,2))|return cjson.encode(cjson.decode(ARGV[1]))|return cmsgpack.unpack(ARGV[1])|return cmsgpack.pack(tonumber(ARGV[1]),ARGV[2])
return struct.pack(ARGV[1],tonumber(ARGV[2]) or 1,ARGV[3])|return struct.unpack(ARGV[1],ARGV[2],tonumber(ARGV[3]) or 1)|return bit.lshift(tonumber(ARGV[1]) or 0,tonumber(ARGV[2]) or 1)|return bit.tohex(tonumber(ARGV[1]) or 0,tonumber(ARGV[2]) or 1)
return string.rep(ARGV[1],tonumber(ARGV[2]) or 1)|return string.format('%'..ARGV[1]..'d',tonumber(ARGV[2]) or 1)|return string.format('%'..ARGV[1]..'g',tonumber(ARGV[2]) or 1)|return string.format('%.99f|%99s|%5.3q',tonumber(ARGV[1]) or 1,ARGV[2],ARGV[3])
return string.sub(ARGV[1],tonumber(ARGV[2]) or 1,tonumber(ARGV[3]) or 1)|return string.find(ARGV[1],ARGV[2],tonumber(ARGV[3]) or 1)|return string.gsub(ARGV[1],ARGV[2],ARGV[3])|return string.char(tonumber(ARGV[1]) or 1)|return string.byte(ARGV[1],tonumber(ARGV[2]) or 1,tonumber(ARGV[3]) or 1)
local t={1,2,3} table.insert(t,tonumber(ARGV[1]) or 1,5) return #t|local t={1,2,3} return table.remove(t,tonumber(ARGV[1]) or 1)|return table.concat({1,2,3},ARGV[1],tonumber(ARGV[2]) or 1,tonumber(ARGV[3]) or 1)|return {unpack({1,2},tonumber(ARGV[1]) or 1,tonumber(ARGV[2]) or 1)}
return math.random(tonumber(ARGV[1]) or 1,tonumber(ARGV[2]) or 1)|math.randomseed(tonumber(ARGV[1]) or 1) return math.random(5)|return tonumber(ARGV[1],tonumber(ARGV[2]) or 10)|return 7 % (tonumber(ARGV[1]) or 1)|return (tonumber(ARGV[1]) or 1)^(tonumber(ARGV[2]) or 1)|return math.ldexp(tonumber(ARGV[1]) or 1,tonumber(ARGV[2]) or 1)
local t={} for i=tonumber(ARGV[1]) or 1,(tonumber(ARGV[1]) or 1)+3,tonumber(ARGV[2]) or 1 do t[#t+1]=i if #t>5 then break end end return t|local t={} t[tonumber(ARGV[1]) or 1]=1 return #t|return redis.setresp(tonumber(ARGV[1]) or 1)|redis.log(tonumber(ARGV[1]) or 1,ARGV[2]) return 1|return redis.set_repl(tonumber(ARGV[1]) or 1)
return select(tonumber(ARGV[1]) or 1,1,2,3)|return string.format(ARGV[1],ARGV[2])|return string.match(ARGV[1],ARGV[2])|return os.time()|return {err=ARGV[1]}|return {ok=ARGV[1]}|return {double=tonumber(ARGV[1])}|return {tonumber(ARGV[1]),{ARGV[2]}}|return tostring(tonumber(ARGV[1]))|return cjson.decode(ARGV[1])""".replace("\n", "|").split("|return ")
LUA = [LUA[0]] + ["return " + x for x in LUA[1:]]
SETTINGS = "maxmemory maxmemory-samples lfu-log-factor lfu-decay-time slowlog-log-slower-than slowlog-max-len latency-monitor-threshold hash-max-listpack-entries list-max-listpack-size set-max-intset-entries zset-max-listpack-value stream-node-max-entries stream-node-max-bytes maxclients timeout tcp-keepalive proto-max-bulk-len client-query-buffer-limit tracking-table-max-keys active-expire-effort hz busy-reply-threshold acllog-max-len history notify-keyspace-events client-output-buffer-limit maxmemory-clients".split()


def serverly():
    k = rnd.randrange(10)
    if k < 4: return ["EVAL", rnd.choice(LUA), 0] + [arg() for _ in range(rnd.randrange(1, 5))]
    if k < 5: return ["EVAL", LUA[rnd.randrange(2)], 0] + command([("GET", 2, 1)])
    if k < 6: return ["CONFIG", "SET", rnd.choice(SETTINGS), rnd.choice(NUMS)]
    return rnd.choice([lambda n: ["SLOWLOG", "GET", n], lambda n: ["CLIENT", "NO-EVICT", n], lambda n: ["CLIENT", "TRACKING", "ON", "REDIRECT", n], lambda n: ["CLIENT", "UNBLOCK", n], lambda n: ["CLIENT", "KILL", "ID", n], lambda n: ["CLIENT", "KILL", "MAXAGE", n],
        lambda n: ["CLIENT", "LIST", "ID", n], lambda n: ["ACL", "LOG", n], lambda n: ["ACL", "GENPASS", n], lambda n: ["LATENCY", "HISTOGRAM", n], lambda n: ["COMMAND", "INFO", n], lambda n: ["HELLO", n], lambda n: ["EVAL", "return 1", n, "a"], lambda n: ["SCRIPT", "EXISTS", n],
        lambda n: ["CLUSTER", "KEYSLOT", n], lambda n: ["CLUSTER", "GETKEYSINSLOT", n, n], lambda n: ["CLUSTER", "COUNTKEYSINSLOT", n], lambda n: ["FUNCTION", "RESTORE", n], lambda n: ["MEMORY", "USAGE", "hash", "SAMPLES", n], lambda n: ["CLIENT", "SETNAME", n], lambda n: ["LOLWUT", "VERSION", n, n, n, n],
        lambda n: ["DEBUG", "SLEEP", "0"], lambda n: ["OBJECT", "HELP", n], lambda n: ["PUBLISH", n, n], lambda n: ["PUBSUB", "NUMSUB", n], lambda n: ["ACL", "SETUSER", "u", "on", "~*", "resetkeys", "%R~" + str(n), ">" + str(n)], lambda n: ["ACL", "DRYRUN", "u", "GET", n], lambda n: ["MULTI"], lambda n: ["EXEC"], lambda n: ["INFO", n]])(rnd.choice(NUMS))


def test_wild_scripts_and_settings():
    s, stops = Server("--save", ""), {}
    r = s.conn(timeout=4)
    for round in range(60 * TIMES):
        batch = FILL + [serverly() for _ in range(80)]
        try:
            r.many(batch)
        except (socket.timeout, ConnectionError, ValueError):
            time.sleep(0.05)
        if s.p.poll() is not None or round % 10 == 9:
            if s.p.poll() is not None:
                log = s.output()
                trap = log[log.rfind("trap") - 6:].split("\n")[0]
                if trap not in stops: stops[trap] = blame(batch)
            else: s.kill()
            s = Server("--save", "")
        r = s.conn(timeout=4)
    assert not stops, "\n" + "\n".join("  %s\n      after %r" % x for x in stops.items())


SPOIL = "hello 3|hello|reset|monitor|psync ? -1|client reply on|subscribe x|psubscribe x*|ssubscribe x|client tracking on|client tracking on bcast prefix a|select 1".split("|")  # what follows would look different


def test_everything_from_within():
    """In a script or a transaction nothing waits, and nothing reaches for data that is held already."""
    s, stops = Server("--save", ""), []
    def crowd():
        """Others who wait, listen and keep copies: that is when a change has the most to do."""
        a, b, c = s.conn(resp3=True), s.conn(), s.conn()
        a.many([["PSUBSCRIBE", "__key*__:*"], ["CLIENT", "TRACKING", "ON", "BCAST"]])
        b.send("BLPOP", "none", "waits", 0); c.send("XREAD", "BLOCK", 0, "STREAMS", "stream", "new", "$", "$")
        return a, b, c
    r, others = s.conn(timeout=5), crowd()
    leave_out = set("shutdown quit monitor debug subscribe psubscribe ssubscribe unsubscribe punsubscribe sunsubscribe replicaof slaveof follow reset hello auth multi exec discard client config acl".split())
    table = [(n.decode(), ar, first) for n, ar, _, first, *_ in every(r) if n.decode() not in leave_out]
    table += [(x, 1, 0) for x in ("info replication", "info everything", "wait 1 0", "waitaof 1 0 0", "waitaof 0 3 0", "blpop none 0", "xread BLOCK 0 STREAMS none $", "lock lock you 100 WAIT 0", "client list", "client info", "config get *", "acl list", "memory stats", "object encoding str", "script load x")]
    table += [(x, 1, 0) for x in """client id|client getname|client setname x|client setinfo lib-name x|client no-evict on|client no-touch on|client tracking on|client tracking on bcast prefix a|client tracking on optin
client caching yes|client tracking off|client tracking on noloop|client trackinginfo|client getredir|client unblock 3|client unblock 4 error|client kill id 4|client kill type pubsub|client kill maxage 0 skipme yes|client pause 1|client pause 1 write|client unpause|client reply on
config set maxmemory 100mb|config set maxmemory 0|config set history 10|config set history 0|config set notify-keyspace-events KEA|config set save 100 1|config set appendfsync always|config set appendfsync everysec|config set maxclients 100|config resetstat|config rewrite|config set hash-max-listpack-entries 1
acl setuser joe on nopass +@all ~*|acl getuser joe|acl whoami|acl deluser joe|acl cat|acl log|acl log reset|acl dryrun default get x|acl genpass|acl users|acl save|acl load|debug digest|debug digest-value str list|debug object str|debug reload|debug sleep 0|debug jmap|debug change-repl-id
subscribe x|psubscribe x*|ssubscribe x|unsubscribe|punsubscribe|sunsubscribe|publish x y|spublish x y|pubsub channels|pubsub numsub x|pubsub numpat|watch str|unwatch|hello 3|hello 2|hello|replicaof no one|flushall async|flushdb|swapdb 0 1|select 1|select 0|save|bgsave|bgrewriteaof|lastsave
latency doctor|latency histogram|latency reset|slowlog get|slowlog reset|commandlog get 1 slow|memory usage list|memory doctor|memory purge|function load x|function list|function flush|function dump|function stats|script flush|script exists x|script kill|function kill|failover|psync ? -1|monitor|asking|readonly|cluster info|cluster slots
module list|object freq str|dbsize|randomkey|scan 0|keys *|time|lolwut|reset|follow""".replace("\n", "|").split("|")]
    assert len(table) > 400, len(table)
    r.many(FILL)
    for name, arity, first in table:
        words = name.split()
        for n in ([0] if len(words) > 1 else {max(abs(arity) - 1, 0), abs(arity), abs(arity) + 2}):
            a = words + [rnd.choice(KEYS) if first and i == first - 1 else arg() for i in range(n)]
            for way in ([["EVAL", "return redis.pcall(unpack(ARGV))", 0] + a], [["EVAL", "redis.call('SET', KEYS[1], 1) return redis.pcall(unpack(ARGV))", 1, "new"] + a], [["MULTI"], ["SET", "new", 1], a, ["EXEC"]], [["MULTI"], a, ["EXEC"]]):
                try:
                    r.many(way)
                    if name in SPOIL: r = s.conn(timeout=5)
                    if s.p.poll() is not None: raise ConnectionError
                except (ConnectionError, socket.timeout) as e:
                    if name.startswith("client kill") and s.p.poll() is None: r, others = s.conn(timeout=5), crowd(); continue
                    stops.append((type(e).__name__, way))
                    if s.p.poll() is None: s.kill()
                    s = Server("--save", "")
                    r, others = s.conn(timeout=5), crowd()
                    r.many(FILL)
    assert not stops, "\n" + "\n".join("  %s after %r" % x for x in stops)
    eq(s.stop(), 0)


def blame(batch):
    """Which command it was."""
    s = Server("--save", "")
    q = s.conn()
    for c in batch:
        try:
            q.call(*c)
        except (ConnectionError, socket.timeout):
            return c
    s.kill()


main(globals())
