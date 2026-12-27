<?php
require __DIR__ . "/vendor/autoload.php";
ob_start(); // a session cannot begin once something is printed
$n = 0;
function eq($got, $want) { global $n; $n++; if ($got != $want) throw new Exception("got " . var_export($got, true) . ", want " . var_export($want, true)); }
$port = (int) getenv("PORT");

$r = new Predis\Client(["port" => $port]);
$r->flushall();
eq((string) $r->set("k", "é ✓", "EX", 100), "OK"); eq($r->get("k"), "é ✓");
eq(array_slice($r->pipeline(function ($p) { for ($i = 0; $i < 1000; $i++) $p->incr("n"); }), -1), [1000]);
$r->hmset("h", ["a" => 1, "b" => "two"]); eq($r->hgetall("h"), ["a" => "1", "b" => "two"]);
eq($r->rpush("l", [1, 2, 3]), 3); eq($r->lrange("l", 0, -1), ["1", "2", "3"]);
$r->zadd("z", ["a" => 1.5, "b" => 2]); eq($r->zrange("z", 0, -1, "WITHSCORES"), ["a" => "1.5", "b" => "2"]);
eq((string) $r->transaction(function ($t) { $t->set("t", 1); $t->incr("t"); })[1], "2");
eq($r->eval("return {KEYS[1], ARGV[1] + 1}", 1, "k", 41), ["k", 42]);
$r->xgroup->create("st", "g", "$", true); $id = $r->xadd("st", ["f" => "v"]); eq($r->executeRaw(["XREADGROUP", "GROUP", "g", "me", "STREAMS", "st", ">"]), [["st", [[$id, ["f", "v"]]]]]); eq($r->xack("st", "g", $id), 1);
try { $r->lpush("k", [1]); eq(0, 1); } catch (Predis\Response\ServerException $e) { eq($e->getErrorType(), "WRONGTYPE"); }
eq((string) $r->executeRaw(["JSON.SET", "doc", "$", '{"a":[1,2]}']), "OK"); eq($r->executeRaw(["JSON.GET", "doc", '$.a[1]']), "[2]");
eq(count($r->executeRaw(["HISTORY", "k"])) >= 1, true);
echo "predis " . Predis\Client::VERSION . ": $n checks\n";

if (!extension_loaded("redis")) exit;
$n = 0;
$r = new Redis(); $r->connect("127.0.0.1", $port); $r->flushAll();
eq($r->set("k", "é ✓", ["ex" => 100]), true); eq($r->get("k"), "é ✓"); eq($r->ttl("k"), 100);
$p = $r->multi(Redis::PIPELINE); for ($i = 0; $i < 1000; $i++) $p->incr("n"); eq($p->exec()[999], 1000);
$r->hMSet("h", ["a" => 1, "b" => "two"]); eq($r->hGetAll("h"), ["a" => "1", "b" => "two"]);
eq($r->rPush("l", 1, 2, 3), 3); eq($r->lRange("l", 0, -1), ["1", "2", "3"]);
$r->zAdd("z", 1.5, "a", 2, "b"); eq($r->zRange("z", 0, -1, true), ["a" => 1.5, "b" => 2.0]);
eq($r->multi()->set("t", 1)->incr("t")->exec(), [true, 2]);
$r->watch("t"); $o = new Redis(); $o->connect("127.0.0.1", $port); $o->set("t", 9); eq($r->multi()->incr("t")->exec(), false);
eq($r->eval("return {KEYS[1], ARGV[1] + 1}", ["k", 41], 1), ["k", 42]);
$r->xGroup("CREATE", "st", "g", "$", true); $id = $r->xAdd("st", "*", ["f" => "v"]); eq($r->xReadGroup("g", "me", ["st" => ">"]), ["st" => [$id => ["f" => "v"]]]); eq($r->xAck("st", "g", [$id]), 1);
eq($r->lPush("k", 1), false); eq(str_starts_with($r->getLastError(), "WRONGTYPE"), true);
$r->setOption(Redis::OPT_SCAN, Redis::SCAN_RETRY); $it = null; $seen = 0; while ($ks = $r->scan($it, "?")) $seen += count($ks); eq($seen >= 6, true);
eq(count($r->rawCommand("HISTORY", "k")) >= 1, true);
session_module_name("redis"); session_save_path("tcp://127.0.0.1:$port"); session_id("abc"); @session_start(); $_SESSION["x"] = 1; session_write_close(); eq($r->exists("PHPREDIS_SESSION:abc"), 1);
echo "phpredis " . phpversion("redis") . ": $n checks\n";
