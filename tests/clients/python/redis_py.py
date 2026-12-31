import asyncio, os, struct, threading, time
import redis, redis.asyncio
from redis.cache import CacheConfig
from redis.commands.search import reducers
from redis.commands.search.aggregation import AggregateRequest, Desc
from redis.commands.search.field import NumericField, TagField, TextField, VectorField
from redis.commands.search.index_definition import IndexDefinition, IndexType
from redis.commands.search.query import NumericFilter, Query
from redis.commands.search.suggestion import Suggestion

port, n = int(os.environ["PORT"]), 0


def eq(got, want):
    global n
    n += 1
    assert got == want, (got, want)


for protocol in (2, 3):
    r = redis.Redis(port=port, protocol=protocol, decode_responses=True)
    raw = redis.Redis(port=port, protocol=protocol)
    r.flushall()
    eq(r.set("k", "é ✓", ex=100), True); eq(r.get("k"), "é ✓"); eq(r.ttl("k"), 100)
    raw.set("b", bytes(range(256))); eq(raw.get("b"), bytes(range(256)))
    with r.pipeline(transaction=False) as p:
        for _ in range(1000): p.incr("n")
        eq(p.execute()[-1], 1000)
    r.hset("h", mapping={"a": 1, "b": "two"}); eq(r.hgetall("h"), {"a": "1", "b": "two"})
    eq(r.rpush("l", 1, 2, 3), 3); eq(r.lrange("l", 0, -1), ["1", "2", "3"])
    r.zadd("z", {"a": 1.5, "b": 2}); eq([tuple(x) for x in r.zrange("z", 0, -1, withscores=True)], [("a", 1.5), ("b", 2.0)])
    r.sadd("s", "x", "y"); eq(r.smembers("s"), {"x", "y"})
    with r.pipeline() as p:
        p.watch("n"); r.set("n", 5); p.multi(); p.incr("n")
        try: p.execute(); eq(0, 1)
        except redis.WatchError: eq(1, 1)
    eq(r.transaction(lambda p: (p.multi(), p.incr("n")), "n"), [6])
    eq(r.register_script("return {KEYS[1], ARGV[1] * 2}")(keys=["k"], args=[21]), ["k", 42])
    with r.pubsub(ignore_subscribe_messages=True) as sub:
        sub.subscribe("news"); sub.psubscribe("n?ws"); sub.get_message(timeout=1); sub.get_message(timeout=1)
        eq(r.publish("news", "hi"), 2)
        eq({sub.get_message(timeout=1)["type"], sub.get_message(timeout=1)["type"]}, {"message", "pmessage"})
    threading.Timer(0.05, r.lpush, ("q", "x")).start(); eq(tuple(r.blpop("q", 5)), ("q", "x"))
    r.xgroup_create("st", "g", mkstream=True); i = r.xadd("st", {"f": "v"})
    got = r.xreadgroup("g", "me", {"st": ">"}); eq(list(got.items())[0][1] if isinstance(got, dict) else got[0][1], [(i, {"f": "v"})] if not isinstance(got, dict) else [[(i, {"f": "v"})]])
    eq(r.xpending("st", "g")["pending"], 1); eq(r.xack("st", "g", i), 1)
    eq(r.json().set("doc", "$", {"a": [1, 2], "b": {"c": True}}), True); eq(r.json().get("doc", "$.a[1]"), [2]); eq(r.json().get("doc"), {"a": [1, 2], "b": {"c": True}})
    r.vset().vadd("v", [1.0, 0.0], "east"); r.vset().vadd("v", [0.0, 1.0], "north"); eq(r.vset().vsim("v", [0.9, 0.1], count=1), ["east"])
    r.geoadd("g", (13.361389, 38.115556, "Palermo", 15.087269, 37.502669, "Catania")); eq(round(r.geodist("g", "Palermo", "Catania", "km")), 166)
    lock = r.lock("mutex", timeout=5); eq(lock.acquire(), True); eq(r.lock("mutex", timeout=5).acquire(blocking=False), False); lock.release()
    try: r.lpush("k", 1); eq(0, 1)
    except redis.ResponseError as e: eq(str(e).startswith("WRONGTYPE"), True)
    eq(sorted(r.scan_iter("[hl]")), ["h", "l"]); eq(int(r.info("clients")["connected_clients"]) >= 2, True); eq(r.config_get("maxmemory"), {"maxmemory": "0"})
    shop = r.ft("shop"); r.hset("p:1", mapping={"name": "desk lamp", "price": 30, "tags": "light,small"})
    eq(shop.create_index([TextField("name", weight=5), NumericField("price", sortable=True), TagField("tags")], definition=IndexDefinition(prefix=["p:"], index_type=IndexType.HASH)), "OK")
    r.hset("p:2", mapping={"name": "floor lamp", "price": 90, "tags": "light"}); r.hset("p:3", mapping={"name": "desk", "price": 250, "tags": "wood"})
    ids = lambda q, **k: (lambda a: (a.total, [d.id for d in a.docs]) if protocol == 2 else (a["total_results"], [d["id"] for d in a["results"]]))(shop.search(q, k or None))
    eq(ids(Query("lamps").sort_by("price", asc=False)), (2, ["p:2", "p:1"])); eq(ids(Query("@tags:{light} @price:[$a $b]").dialect(2), a=0, b=50), (1, ["p:1"]))
    eq(ids(Query("*").add_filter(NumericFilter("price", 50, NumericFilter.INF)).sort_by("price").paging(1, 1).no_content()), (2, ["p:3"]))
    got = shop.search(Query("wood | floor").return_fields("price").with_scores()); eq(got.docs[0].price if protocol == 2 else got["results"][0]["extra_attributes"], "90" if protocol == 2 else {"price": "90"})
    info = shop.info(); eq((int(info["num_docs"]), info["index_name"], len(info["attributes"])), (3, "shop", 3)); eq(set(shop.tagvals("tags")), {"light", "small", "wood"})
    rows = lambda a: [x["extra_attributes"] for x in a["results"]] if protocol == 3 else [dict(zip(x[::2], x[1::2])) for x in a.rows]
    eq(rows(shop.aggregate(AggregateRequest("*").load("tags").apply(tag="split(@tags)").group_by("@tag", reducers.count().alias("n"), reducers.avg("@price").alias("p")).sort_by(Desc("@n"), max=1))), [{"tag": "light", "n": "2", "p": "60"}])
    got = shop.aggregate(AggregateRequest("*").sort_by("@price").cursor(count=2)); eq(rows(got if protocol == 2 else got[0]), [{"price": "30"}, {"price": "90"}])
    if protocol == 2: rest = shop.aggregate(got.cursor); eq((rows(rest), rest.cursor.cid), ([{"price": "250"}], 0))
    near = r.ft("near"); near.create_index([VectorField("v", "HNSW", {"TYPE": "FLOAT32", "DIM": 2, "DISTANCE_METRIC": "L2"})], definition=IndexDefinition(prefix=["v:"]))
    for i in range(5): r.hset("v:%d" % i, "v", struct.pack("<2f", i, 0))
    got = near.search(Query("*=>[KNN 2 @v $v AS far]").sort_by("far").return_fields("far").dialect(2), {"v": struct.pack("<2f", 3.25, 0)})
    eq([(d.id, d.far) for d in got.docs] if protocol == 2 else [(d["id"], d["extra_attributes"]["far"]) for d in got["results"]], [("v:3", "0.0625"), ("v:4", "0.5625")]); eq(near.dropindex(), "OK")
    eq(r.ft().sugadd("words", Suggestion("desk lamp", 5), Suggestion("desktop", 3, payload="p:3")), 2)
    eq([str(x) for x in r.ft().sugget("words", "DE")], ["desk lamp", "desktop"]); eq([(x.string, x.payload) for x in r.ft().sugget("words", "dekt", fuzzy=True, with_scores=True, with_payloads=True)], [("desktop", "p:3")])
    eq((r.ft().sugdel("words", "desktop"), r.ft().suglen("words")), (1, 1))
    r.json().set("j:1", "$", {"name": "chair", "of": ["oak", "steel"]}); eq(r.ft("j").create_index([TextField("$.name", as_name="name"), TagField("$.of[*]", as_name="of")], definition=IndexDefinition(prefix=["j:"], index_type=IndexType.JSON)), "OK")
    got = r.ft("j").search("@of:{oak} chair"); eq(got.docs[0].id if protocol == 2 else got["results"][0]["id"], "j:1"); eq(shop.aliasadd("other"), "OK"); eq(r.ft("other").dropindex(), "OK"); eq(r.execute_command("FT._LIST") in (["j"], {"j"}), True)
    # What only this server has.
    r.set("price", 1); time.sleep(0.01); t = time.time_ns() // 1_000_000; time.sleep(0.01); r.set("price", 2)
    eq(r.execute_command("ASOF", t, "GET", "price"), "1"); eq(len(r.execute_command("HISTORY", "price", "COUNT", 2)), 2)
    eq(isinstance(r.execute_command("LOCK", "l1", "me", 1000), int), True); eq(r.execute_command("QPUSH", "jobs", "body") is not None, True)

# Client side caching, told by the server when something changed
c = redis.Redis(port=port, protocol=3, cache_config=CacheConfig(), decode_responses=True)
c.set("cached", 1); eq([c.get("cached"), c.get("cached")], ["1", "1"]); r.set("cached", 2); time.sleep(0.05); eq(c.get("cached"), "2")


async def later():
    a = redis.asyncio.Redis(port=port, decode_responses=True)
    eq(sorted(await asyncio.gather(*(a.incr("async") for _ in range(100)))), list(range(1, 101)))
    async with a.pubsub() as s:
        # Only sends it: whoever publishes on another connection before the answer is there may be faster.
        await s.subscribe("c"); eq((await s.get_message(timeout=5))["type"], "subscribe"); await a.publish("c", "m")
        async for m in s.listen():
            if m["type"] == "message": eq(m["data"], "m"); break
    await a.aclose()


asyncio.run(later())


def encrypted(port, ca):
    for proto in (2, 3):
        s = redis.Redis(host="localhost", port=port, ssl=True, ssl_ca_certs=ca, protocol=proto); big = b"x" * 300_000
        eq(s.set("big", big), True); eq(s.get("big"), big)
        p = s.pipeline(transaction=False)
        for i in range(1000): p.set("e%d" % i, i)
        eq(p.execute(), [True] * 1000)
        with s.pubsub(ignore_subscribe_messages=True) as sub:
            sub.subscribe("quiet"); sub.get_message(timeout=1); eq(r.publish("quiet", "hi"), 1); eq(sub.get_message(timeout=1)["data"], b"hi")
    eq(redis.Redis.from_url("rediss://localhost:%d" % port, ssl_ca_certs=ca).ping(), True)
    try: redis.Redis(host="localhost", port=port, ssl=True).ping(); eq(0, 1)
    except redis.ConnectionError as e: eq("certificate" in str(e).lower(), True)


if os.environ.get("TLS_PORT"): encrypted(int(os.environ["TLS_PORT"]), os.environ["CA"])
print("redis-py %s: %d checks" % (redis.__version__, n))
