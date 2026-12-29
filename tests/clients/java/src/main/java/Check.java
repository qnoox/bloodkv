import io.lettuce.core.*;
import io.lettuce.core.pubsub.*;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import redis.clients.jedis.*;
import redis.clients.jedis.exceptions.JedisDataException;
import redis.clients.jedis.params.*;
import redis.clients.jedis.resps.*;
import redis.clients.jedis.args.SortingOrder;
import redis.clients.jedis.search.*;
import redis.clients.jedis.search.aggr.*;
import redis.clients.jedis.search.schemafields.*;

public class Check {
    static int n;

    static byte[] numbers(float a, float b) { return java.nio.ByteBuffer.allocate(8).order(java.nio.ByteOrder.LITTLE_ENDIAN).putFloat(a).putFloat(b).array(); }
    static void eq(Object got, Object want) {
        n++;
        if (!Objects.equals(got, want)) throw new AssertionError("got " + got + ", want " + want);
    }

    static void later(Runnable r) { CompletableFuture.delayedExecutor(50, TimeUnit.MILLISECONDS).execute(r); }

    public static void main(String[] a) throws Exception {
        int port = Integer.parseInt(System.getenv("PORT"));
        for (var protocol : RedisProtocol.values()) jedis(port, protocol);
        System.out.println("jedis: " + n + " checks");
        n = 0;
        lettuce(port);
        System.out.println("lettuce: " + n + " checks");
        System.exit(0);
    }

    static void jedis(int port, RedisProtocol protocol) throws Exception {
        try (var r = new JedisPooled(new HostAndPort("localhost", port), DefaultJedisClientConfig.builder().protocol(protocol).build())) {
            r.flushAll();
            eq(r.set("k", "é ✓", SetParams.setParams().ex(100)), "OK");
            eq(r.get("k"), "é ✓");
            try (var p = r.pipelined()) { Response<Long> last = null; for (int i = 0; i < 1000; i++) last = p.incr("n"); p.sync(); eq(last.get(), 1000L); }
            r.hset("h", Map.of("a", "1", "b", "two"));
            eq(r.hgetAll("h"), Map.of("a", "1", "b", "two"));
            eq(r.rpush("l", "1", "2", "3"), 3L);
            eq(r.lrange("l", 0, -1), List.of("1", "2", "3"));
            r.zadd("z", Map.of("a", 1.5, "b", 2.0));
            eq(r.zrangeWithScores("z", 0, -1), List.of(new Tuple("a", 1.5), new Tuple("b", 2.0)));
            try (var t = r.multi()) { t.set("t", "1"); t.incr("t"); eq(t.exec(), List.of("OK", 2L)); }
            eq(r.eval("return {KEYS[1], ARGV[1] + 1}", 1, "k", "41"), List.of("k", 42L));
            var heard = new LinkedBlockingQueue<String>();
            var sub = new JedisPubSub() {
                public void onSubscribe(String c, int m) { heard.add("ready"); }
                public void onMessage(String c, String m) { heard.add(c + m); unsubscribe(); }
            };
            var t = new Thread(() -> r.subscribe(sub, "news")); t.start();
            eq(heard.poll(5, TimeUnit.SECONDS), "ready"); eq(r.publish("news", "hi"), 1L); eq(heard.poll(5, TimeUnit.SECONDS), "newshi"); t.join();
            later(() -> r.lpush("q", "x"));
            eq(r.blpop(5.0, "q").getValue(), "x");
            r.xgroupCreate("st", "g", new StreamEntryID(), true);
            var id = r.xadd("st", Map.of("f", "v"), XAddParams.xAddParams());
            var got = r.xreadGroup("g", "me", XReadGroupParams.xReadGroupParams().count(5), Map.of("st", StreamEntryID.XREADGROUP_UNDELIVERED_ENTRY));
            eq(got.get(0).getValue().get(0).getID(), id); eq(got.get(0).getValue().get(0).getFields(), Map.of("f", "v")); eq(r.xack("st", "g", id), 1L);
            try { r.lpush("k", "1"); eq(0, 1); } catch (JedisDataException e) { eq(e.getMessage().startsWith("WRONGTYPE"), true); }
            r.jsonSetWithEscape("doc", Map.of("a", List.of(1, 2)));
            eq(r.jsonGetAsPlainString("doc", new redis.clients.jedis.json.Path(".a")), "[1,2]");
            eq(r.ftCreate("shop", FTCreateParams.createParams().on(IndexDataType.HASH).prefix("p:"), TextField.of("name"), NumericField.of("price").sortable(), TagField.of("tags")), "OK");
            r.hset("p:1", Map.of("name", "desk lamp", "price", "30", "tags", "light,small")); r.hset("p:2", Map.of("name", "floor lamp", "price", "90", "tags", "light"));
            var found = r.ftSearch("shop", "lamps @price:[$a 100]", FTSearchParams.searchParams().sortBy("price", SortingOrder.DESC).limit(0, 5).addParam("a", 5).returnFields("name").dialect(2));
            eq(found.getTotalResults(), 2L); eq(found.getDocuments().stream().map(d -> d.getId() + " " + d.getString("name")).toList(), List.of("p:2 floor lamp", "p:1 desk lamp"));
            var sums = r.ftAggregate("shop", new AggregationBuilder("*").groupBy(List.of(), List.of(Reducers.count().as("n"), Reducers.sum("@price").as("all"))));
            eq(sums.getRows().size(), 1); eq(sums.getRow(0).getLong("n") + " " + sums.getRow(0).getLong("all"), "2 120");
            eq(r.ftCreate("near", FTCreateParams.createParams().on(IndexDataType.HASH).prefix("v:"), VectorField.builder().fieldName("v").algorithm(VectorField.VectorAlgorithm.FLAT).attributes(Map.of("TYPE", "FLOAT32", "DIM", 2, "DISTANCE_METRIC", "L2")).build()), "OK");
            for (int i = 0; i < 5; i++) r.hset(("v:" + i).getBytes(), Map.of("v".getBytes(), numbers(i, 0)));
            var near = r.ftSearch("near", "*=>[KNN 2 @v $v AS far]", FTSearchParams.searchParams().addParam("v", numbers(3.25f, 0)).sortBy("far", SortingOrder.ASC).returnFields("far").dialect(2));
            eq(near.getDocuments().stream().map(d -> d.getId() + " " + d.getString("far")).toList(), List.of("v:3 0.0625", "v:4 0.5625")); eq(r.ftDropIndex("near"), "OK");
            eq(r.ftInfo("shop").get("index_name"), "shop"); eq(r.ftTagVals("shop", "tags"), Set.of("light", "small")); eq(r.ftDropIndex("shop"), "OK");
            eq(((List<?>) r.sendCommand(() -> "HISTORY".getBytes(), "k")).size() >= 1, true);
        }
    }

    static void lettuce(int port) throws Exception {
        var client = RedisClient.create("redis://localhost:" + port);
        var link = client.connect();
        var r = link.sync();
        r.flushall();
        eq(r.set("k", "é ✓", SetArgs.Builder.ex(100)), "OK");
        eq(r.get("k"), "é ✓");
        var all = new ArrayList<RedisFuture<Long>>();
        for (int i = 0; i < 1000; i++) all.add(link.async().incr("n"));
        eq(all.get(999).get(), 1000L);
        r.hset("h", Map.of("a", "1", "b", "two"));
        eq(r.hgetall("h"), Map.of("a", "1", "b", "two"));
        r.zadd("z", ScoredValue.just(1.5, "a"), ScoredValue.just(2, "b"));
        eq(r.zrangeWithScores("z", 0, -1), List.of(ScoredValue.just(1.5, "a"), ScoredValue.just(2, "b")));
        r.multi(); r.set("t", "1"); r.incr("t");
        eq(r.exec().get(1), 2L);
        eq(r.eval("return ARGV[1] + 1", ScriptOutputType.INTEGER, new String[] {"k"}, "41"), 42L);
        var heard = new LinkedBlockingQueue<String>();
        var sub = client.connectPubSub();
        sub.addListener(new RedisPubSubAdapter<>() { public void message(String c, String m) { heard.add(c + m); } });
        sub.sync().subscribe("news");
        eq(r.publish("news", "hi"), 1L); eq(heard.poll(5, TimeUnit.SECONDS), "newshi");
        var other = client.connect();
        later(() -> other.sync().lpush("q", "x"));
        eq(r.blpop(5, "q").getValue(), "x");
        r.xgroupCreate(XReadArgs.StreamOffset.latest("st"), "g", XGroupCreateArgs.Builder.mkstream());
        var id = r.xadd("st", Map.of("f", "v"));
        eq(r.xreadgroup(Consumer.from("g", "me"), XReadArgs.StreamOffset.lastConsumed("st")).get(0).getId(), id);
        try { r.lpush("k", "1"); eq(0, 1); } catch (RedisCommandExecutionException e) { eq(e.getMessage().startsWith("WRONGTYPE"), true); }
        client.shutdown(Duration.ZERO, Duration.ofSeconds(1));
    }
}
