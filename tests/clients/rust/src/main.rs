use redis::{streams::*, Commands, JsonCommands, PubSubCommands, ControlFlow};
use std::{collections::HashMap, env, thread, time::Duration};

fn main() -> redis::RedisResult<()> {
    let mut n = 0;
    macro_rules! eq { ($a:expr, $b:expr) => {{ n += 1; assert_eq!($a, $b) }}; }
    for protocol in ["resp2", "resp3"] {
        let client = redis::Client::open(format!("redis://127.0.0.1:{}/?protocol={protocol}", env::var("PORT").unwrap()))?;
        let mut r = client.get_connection()?;
        redis::cmd("FLUSHALL").exec(&mut r)?;
        r.set_ex::<_, _, ()>("k", "é ✓", 100)?;
        eq!(r.get::<_, String>("k")?, "é ✓");
        eq!(r.get::<_, Option<String>>("nothing")?, None);
        let mut p = redis::pipe();
        for _ in 0..1000 { p.incr("n", 1); }
        eq!(p.query::<Vec<i64>>(&mut r)?[999], 1000);
        r.hset_multiple::<_, _, _, ()>("h", &[("a", "1"), ("b", "two")])?;
        eq!(r.hgetall::<_, HashMap<String, String>>("h")?["b"], "two");
        eq!(r.rpush::<_, _, i64>("l", &[1, 2, 3])?, 3);
        eq!(r.lrange::<_, Vec<i64>>("l", 0, -1)?, [1, 2, 3]);
        r.zadd_multiple::<_, _, _, ()>("z", &[(1.5, "a"), (2.0, "b")])?;
        eq!(r.zrange_withscores::<_, Vec<(String, f64)>>("z", 0, -1)?, [("a".to_string(), 1.5), ("b".to_string(), 2.0)]);
        let (t,): (i64,) = redis::transaction(&mut r, &["n"], |c, p| { let old: i64 = c.get("n")?; p.set("n", old * 2).ignore().get("n").query(c) })?;
        eq!(t, 2000);
        eq!(redis::Script::new("return ARGV[1] + 1").arg(41).key("k").invoke::<i64>(&mut r)?, 42);
        let mut sub = client.get_connection()?;
        let c2 = client.clone();
        let shout = thread::spawn(move || { let mut r = c2.get_connection().unwrap(); while r.publish::<_, _, i64>("news", "hi").unwrap() == 0 { thread::sleep(Duration::from_millis(5)) } });
        let heard: String = sub.subscribe(&["news"], |m| ControlFlow::Break(m.get_payload().unwrap()))?;
        eq!(heard, "hi");
        shout.join().unwrap();
        let c2 = client.clone();
        thread::spawn(move || { thread::sleep(Duration::from_millis(50)); c2.get_connection().unwrap().lpush::<_, _, ()>("q", "x").unwrap() });
        eq!(r.blpop::<_, (String, String)>("q", 5.0)?.1, "x");
        r.xgroup_create_mkstream::<_, _, _, ()>("st", "g", "$")?;
        let id: String = r.xadd("st", "*", &[("f", "v")])?;
        let got: StreamReadReply = r.xread_options(&["st"], &[">"], &StreamReadOptions::default().group("g", "me"))?;
        eq!(got.keys[0].ids[0].id, id);
        eq!(r.xack::<_, _, _, i64>("st", "g", &[&id])?, 1);
        eq!(r.lpush::<_, _, i64>("k", 1).unwrap_err().code(), Some("WRONGTYPE"));
        r.json_set::<_, _, _, ()>("doc", "$", &serde_json::json!({"a": [1, 2]}))?;
        eq!(r.json_get::<_, _, String>("doc", "$.a[1]")?, "[2]");
        eq!(redis::cmd("HISTORY").arg("k").query::<Vec<redis::Value>>(&mut r)?.is_empty(), false);
    }
    println!("redis-rs: {n} checks");
    Ok(())
}
