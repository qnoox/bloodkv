package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"fmt"
	"os"
	"reflect"
	"strconv"
	"strings"
	"time"

	"github.com/redis/go-redis/v9"
)

var checks int

func eq(got, want any) {
	checks++
	if !reflect.DeepEqual(got, want) {
		panic(fmt.Sprintf("got %#v, want %#v", got, want))
	}
}

func must[T any](v T, err error) T {
	if err != nil {
		panic(err)
	}
	return v
}

// A client that asks Sentinels where the primary is, and that primary is killed.
func watched() {
	ctx := context.Background()
	var at []string
	for _, p := range strings.Split(os.Getenv("SENTINELS"), ",") {
		at = append(at, "127.0.0.1:"+p)
	}
	s := redis.NewSentinelClient(&redis.Options{Addr: at[0]})
	r := redis.NewFailoverClient(&redis.FailoverOptions{MasterName: "main", SentinelAddrs: at})
	for i := 1; i <= 50; i++ {
		eq(must(r.Incr(ctx, "n").Result()), int64(i))
	}
	old := must(s.GetMasterAddrByName(ctx, "main").Result())[1]
	pid := must(strconv.Atoi(strings.TrimSpace(string(must(os.ReadFile(os.Getenv("GROUP") + "/" + old + ".pid"))))))
	eq(must(os.FindProcess(pid)).Kill(), nil)
	fine := 0
	for from := time.Now(); fine < 50 && time.Since(from) < 30*time.Second; {
		if r.Incr(ctx, "n").Err() == nil {
			fine++
		} else {
			time.Sleep(50 * time.Millisecond)
		}
	}
	eq(fine, 50)
	eq(must(s.GetMasterAddrByName(ctx, "main").Result())[1] != old, true)
	fmt.Printf("go-redis with Sentinels: %d checks\n", checks)
}

// Keys on several servers: slots move while we count, and then one of the servers is killed.
func clustered() {
	ctx, group := context.Background(), os.Getenv("GROUP")
	var at []string
	for _, p := range strings.Split(os.Getenv("NODES"), ",") {
		at = append(at, "127.0.0.1:"+p)
	}
	r := redis.NewClusterClient(&redis.ClusterOptions{Addrs: at})
	count := int64(0)
	for from := time.Now(); time.Since(from) < 4*time.Second; {
		count++
		for i := 0; i < 20; i++ {
			if n := must(r.Incr(ctx, fmt.Sprintf("c%d", i)).Result()); n != count {
				eq(n, count)
			}
		}
	}
	p := r.Pipeline()
	for i := 0; i < 500; i++ {
		p.Set(ctx, fmt.Sprintf("k%d", i), i, 0)
	}
	eq(len(must(p.Exec(ctx))), 500)
	eq(must(r.Eval(ctx, "return redis.call('INCRBY', KEYS[1], ARGV[1])", []string{"{t}n"}, 5).Int()), 5)
	must(r.TxPipelined(ctx, func(p redis.Pipeliner) error { p.Set(ctx, "{t}a", 1, 0); p.Incr(ctx, "{t}a"); return nil }))
	eq(must(r.Get(ctx, "{t}a").Result()), "2")
	eq(os.WriteFile(group+"/still", nil, 0o644), nil)
	for {
		if _, err := os.Stat(group + "/stopped"); err == nil {
			break
		}
		time.Sleep(50 * time.Millisecond)
	}
	time.Sleep(500 * time.Millisecond)
	old := must(r.MasterForKey(ctx, "c0")).Options().Addr
	pid := must(strconv.Atoi(string(must(os.ReadFile(group + "/" + strings.Split(old, ":")[1] + ".pid")))))
	eq(must(os.FindProcess(pid)).Kill(), nil)
	fine := 0
	for from := time.Now(); fine < 50 && time.Since(from) < 30*time.Second; {
		if r.Incr(ctx, "c0").Err() == nil {
			fine++
		} else {
			time.Sleep(50 * time.Millisecond)
		}
	}
	eq(fine, 50)
	eq(must(r.Get(ctx, "c0").Int64()) >= count+50, true)
	fmt.Printf("go-redis with a cluster: %d checks\n", checks)
}

func main() {
	if len(os.Args) > 1 && os.Args[1] == "clustered" {
		clustered()
		return
	}
	if len(os.Args) > 1 {
		watched()
		return
	}
	ctx := context.Background()
	for _, protocol := range []int{2, 3} {
		r := redis.NewClient(&redis.Options{Addr: "localhost:" + os.Getenv("PORT"), Protocol: protocol})
		r.FlushAll(ctx)
		eq(must(r.Set(ctx, "k", "é ✓", time.Minute).Result()), "OK")
		eq(must(r.Get(ctx, "k").Result()), "é ✓")
		eq(must(r.TTL(ctx, "k").Result()), time.Minute)
		_, err := r.Get(ctx, "nothing").Result()
		eq(err, redis.Nil)
		p := r.Pipeline()
		var last *redis.IntCmd
		for i := 0; i < 1000; i++ {
			last = p.Incr(ctx, "n")
		}
		must(p.Exec(ctx))
		eq(last.Val(), int64(1000))
		r.HSet(ctx, "h", "a", 1, "b", "two")
		eq(must(r.HGetAll(ctx, "h").Result()), map[string]string{"a": "1", "b": "two"})
		var h struct {
			A int    `redis:"a"`
			B string `redis:"b"`
		}
		eq(r.HGetAll(ctx, "h").Scan(&h), nil)
		eq(h.A, 1)
		r.RPush(ctx, "l", 1, 2, 3)
		eq(must(r.LRange(ctx, "l", 0, -1).Result()), []string{"1", "2", "3"})
		r.ZAdd(ctx, "z", redis.Z{Score: 1.5, Member: "a"}, redis.Z{Score: 2, Member: "b"})
		eq(must(r.ZRangeWithScores(ctx, "z", 0, -1).Result()), []redis.Z{{Score: 1.5, Member: "a"}, {Score: 2, Member: "b"}})
		cmds := must(r.TxPipelined(ctx, func(p redis.Pipeliner) error { p.Set(ctx, "t", 1, 0); p.Incr(ctx, "t"); return nil }))
		eq(cmds[1].(*redis.IntCmd).Val(), int64(2))
		err = r.Watch(ctx, func(tx *redis.Tx) error {
			r.Set(ctx, "t", 9, 0)
			_, err := tx.TxPipelined(ctx, func(p redis.Pipeliner) error { p.Incr(ctx, "t"); return nil })
			return err
		}, "t")
		eq(errors.Is(err, redis.TxFailedErr), true)
		eq(must(redis.NewScript("return {KEYS[1], ARGV[1] + 1}").Run(ctx, r, []string{"k"}, 41).Slice()), []any{"k", int64(42)})
		sub := r.Subscribe(ctx, "news")
		must(sub.Receive(ctx))
		eq(must(r.Publish(ctx, "news", "hi").Result()), int64(1))
		eq((<-sub.Channel()).Payload, "hi")
		sub.Close()
		go func() { time.Sleep(50 * time.Millisecond); r.LPush(ctx, "q", "x") }()
		eq(must(r.BLPop(ctx, 5*time.Second, "q").Result()), []string{"q", "x"})
		r.XGroupCreateMkStream(ctx, "st", "g", "$")
		id := must(r.XAdd(ctx, &redis.XAddArgs{Stream: "st", Values: []string{"f", "v"}}).Result())
		got := must(r.XReadGroup(ctx, &redis.XReadGroupArgs{Group: "g", Consumer: "me", Streams: []string{"st", ">"}}).Result())
		eq(got[0].Messages[0].ID, id)
		eq(got[0].Messages[0].Values, map[string]any{"f": "v"})
		eq(must(r.XAck(ctx, "st", "g", id).Result()), int64(1))
		eq(must(r.JSONSet(ctx, "doc", "$", `{"a":[1,2]}`).Result()), "OK")
		eq(must(r.JSONGet(ctx, "doc", "$.a[1]").Result()), "[2]")
		eq(must(r.FTCreate(ctx, "shop", &redis.FTCreateOptions{OnHash: true, Prefix: []any{"p:"}}, &redis.FieldSchema{FieldName: "name", FieldType: redis.SearchFieldTypeText},
			&redis.FieldSchema{FieldName: "price", FieldType: redis.SearchFieldTypeNumeric, Sortable: true}, &redis.FieldSchema{FieldName: "tags", FieldType: redis.SearchFieldTypeTag}).Result()), "OK")
		r.HSet(ctx, "p:1", "name", "desk lamp", "price", 30, "tags", "light,small")
		r.HSet(ctx, "p:2", "name", "floor lamp", "price", 90, "tags", "light")
		if protocol == 2 { // this library only hands on what a server says in RESP 3
			found := must(r.FTSearchWithArgs(ctx, "shop", "lamps @price:[$a 100]", &redis.FTSearchOptions{SortBy: []redis.FTSearchSortBy{{FieldName: "price", Desc: true}}, LimitOffset: 0, Limit: 5, Params: map[string]any{"a": 5}, DialectVersion: 2}).Result())
			eq([]any{found.Total, found.Docs[0].ID, found.Docs[1].Fields["name"]}, []any{2, "p:2", "desk lamp"})
			info := must(r.FTInfo(ctx, "shop").Result())
			eq([]any{info.IndexName, info.NumDocs, len(info.Attributes)}, []any{"shop", 2, 3})
			eq(len(must(r.FTTagVals(ctx, "shop", "tags").Result())), 2)
			sums := must(r.FTAggregateWithArgs(ctx, "shop", "*", &redis.FTAggregateOptions{GroupBy: []redis.FTAggregateGroupBy{{Fields: []any{}, Reduce: []redis.FTAggregateReducer{{Reducer: redis.SearchCount, As: "n"}, {Reducer: redis.SearchSum, Args: []any{"@price"}, As: "all"}}}}}).Result())
			eq([]any{len(sums.Rows), sums.Rows[0].Fields["n"], sums.Rows[0].Fields["all"]}, []any{1, "2", "120"})
			eq(must(r.FTCreate(ctx, "near", &redis.FTCreateOptions{OnHash: true, Prefix: []any{"v:"}}, &redis.FieldSchema{FieldName: "v", FieldType: redis.SearchFieldTypeVector, VectorArgs: &redis.FTVectorArgs{HNSWOptions: &redis.FTHNSWOptions{Type: "FLOAT32", Dim: 2, DistanceMetric: "L2"}}}).Result()), "OK")
			for i := 0; i < 5; i++ {
				r.HSet(ctx, fmt.Sprint("v:", i), "v", []byte{0, 0, byte([]int{0, 0x80, 0, 0x40, 0x80}[i]), byte([]int{0, 0x3f, 0x40, 0x40, 0x40}[i]), 0, 0, 0, 0}) // i, 0
			}
			near := must(r.FTSearchWithArgs(ctx, "near", "*=>[KNN 2 @v $v AS far]", &redis.FTSearchOptions{Return: []redis.FTSearchReturn{{FieldName: "far"}}, SortBy: []redis.FTSearchSortBy{{FieldName: "far", Asc: true}}, Params: map[string]any{"v": []byte{0, 0, 0x50, 0x40, 0, 0, 0, 0}}, DialectVersion: 2}).Result())
			eq([]any{near.Docs[0].ID, near.Docs[0].Fields["far"], near.Docs[1].ID}, []any{"v:3", "0.0625", "v:4"})
			eq(must(r.FTDropIndex(ctx, "near").Result()), "OK")
		}
		eq(must(r.FTDropIndex(ctx, "shop").Result()), "OK")
		eq(strings.HasPrefix(r.LPush(ctx, "k", 1).Err().Error(), "WRONGTYPE"), true)
		keys := 0
		for it := r.Scan(ctx, 0, "?", 0).Iterator(); it.Next(ctx); {
			keys++
		}
		eq(keys >= 6, true)
		eq(len(must(r.Do(ctx, "HISTORY", "k").Slice())) >= 1, true)
		eq(must(r.Do(ctx, "LOCK", "mutex", "me", 1000).Int64()) > 0, true)
		r.Close()
	}
	if port := os.Getenv("TLS_PORT"); port != "" {
		trusted := x509.NewCertPool()
		eq(trusted.AppendCertsFromPEM(must(os.ReadFile(os.Getenv("CA")))), true)
		r := redis.NewClient(&redis.Options{Addr: "localhost:" + port, TLSConfig: &tls.Config{RootCAs: trusted, ServerName: "localhost"}})
		big := strings.Repeat("x", 300000)
		eq(must(r.Set(ctx, "big", big, 0).Result()), "OK")
		eq(must(r.Get(ctx, "big").Result()), big)
		cmds := must(r.Pipelined(ctx, func(p redis.Pipeliner) error {
			for i := 0; i < 1000; i++ {
				p.Incr(ctx, "m")
			}
			return nil
		}))
		eq(cmds[999].(*redis.IntCmd).Val(), int64(1000))
		r.Close()
		r = redis.NewClient(&redis.Options{Addr: "localhost:" + port, TLSConfig: &tls.Config{}, MaxRetries: -1})
		eq(strings.Contains(r.Ping(ctx).Err().Error(), "certificate"), true)
		r.Close()
	}
	fmt.Printf("go-redis %s: %d checks\n", redis.Version(), checks)
}
