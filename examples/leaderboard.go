// A leaderboard that also knows who is climbing: the same question, asked now and as of a while ago. No packages.
//
//	build/bloodkv &
//	go run examples/leaderboard.go              # eight players, ten seconds
//	go run examples/leaderboard.go -for 1m -ago 30s
package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"math/rand"
	"net/http"
	"os"
	"strings"
	"time"
)

var at = "http://localhost:6379"

// kv sends one command over HTTP and reads the answer into out.
func kv(out any, command ...any) error {
	body, _ := json.Marshal(command)
	r, err := http.Post(at, "application/json", bytes.NewReader(body))
	if err != nil {
		return err
	}
	defer r.Body.Close()
	var answer struct {
		Result json.RawMessage
		Error  string
	}
	if err := json.NewDecoder(r.Body).Decode(&answer); err != nil {
		return err
	}
	if answer.Error != "" {
		return errors.New(answer.Error)
	}
	return json.Unmarshal(answer.Result, out)
}

func must(err error) {
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func main() {
	play := flag.Duration("for", 10*time.Second, "how long to play")
	ago := flag.Duration("ago", 5*time.Second, "what to compare with")
	flag.Parse()
	if s := os.Getenv("BLOODKV"); s != "" {
		at = s
	}
	names := strings.Fields("Ada Alan Barbara Dennis Edsger Grace Ken Margaret")
	var n int
	must(kv(&n, "DEL", "scores"))
	luck := map[string]int{}
	for start := time.Now(); time.Since(start) < *play; time.Sleep(20 * time.Millisecond) {
		who := names[rand.Intn(len(names))]
		if rand.Intn(20) == 0 {
			luck[who] = rand.Intn(60) // from now on this one plays better, or worse
		}
		var score string
		must(kv(&score, "ZINCRBY", "scores", 1+rand.Intn(20+luck[who]), who))
	}

	var now, then []string
	must(kv(&now, "ZRANGE", "scores", 0, -1, "REV", "WITHSCORES"))
	must(kv(&then, "ASOF", fmt.Sprintf("-%dms", ago.Milliseconds()), "ZRANGE", "scores", 0, -1, "REV"))
	was := map[string]int{}
	for i, name := range then {
		was[name] = i + 1
	}
	fmt.Printf("     player      score   in the last %v\n", *ago)
	for i := 0; i < len(now); i += 2 {
		place, name, moved := i/2+1, now[i], "new"
		switch before := was[name]; {
		case before == place:
			moved = "="
		case before > place:
			moved = fmt.Sprintf("▲ %d", before-place)
		case before > 0:
			moved = fmt.Sprintf("▼ %d", place-before)
		}
		fmt.Printf("%3d  %-10s %6s   %s\n", place, name, now[i+1], moved)
	}
}
