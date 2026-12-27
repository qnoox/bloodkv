require "redis"
require "sidekiq"

$n = 0
def eq(got, want) = ($n += 1; got == want or raise "got #{got.inspect}, want #{want.inspect}")

url = "redis://localhost:#{ENV["PORT"]}"
r = Redis.new(url: url)
r.flushall
eq r.set("k", "é ✓", ex: 100), "OK"
eq r.get("k"), "é ✓"
eq r.pipelined { |p| 1000.times { p.incr("n") } }.last, 1000
r.hset("h", "a" => 1, "b" => "two")
eq r.hgetall("h"), { "a" => "1", "b" => "two" }
eq r.rpush("l", [1, 2, 3]), 3
eq r.lrange("l", 0, -1), %w[1 2 3]
r.zadd("z", [[1.5, "a"], [2, "b"]])
eq r.zrange("z", 0, -1, with_scores: true), [["a", 1.5], ["b", 2.0]]
r.sadd("s", %w[x y])
eq r.smembers("s").sort, %w[x y]
eq r.multi { |m| m.set("t", 1); m.incr("t") }, ["OK", 2]
eq r.watch("t") { |c| Redis.new(url: url).set("t", 9); c.multi { |m| m.incr("t") } }, nil
eq r.eval("return {KEYS[1], ARGV[1] + 1}", ["k"], [41]), ["k", 42]
heard = Queue.new
sub = Redis.new(url: url)
t = Thread.new { sub.subscribe("news") { |on| on.subscribe { heard << :ready }; on.message { |c, m| heard << [c, m]; sub.unsubscribe } } }
eq heard.pop, :ready
eq r.publish("news", "hi"), 1
eq heard.pop, %w[news hi]
t.join
Thread.new { sleep 0.05; Redis.new(url: url).lpush("q", "x") }
eq r.blpop("q", timeout: 5), %w[q x]
r.xgroup(:create, "st", "g", "$", mkstream: true)
id = r.xadd("st", { "f" => "v" })
eq r.xreadgroup("g", "me", "st", ">"), { "st" => [[id, { "f" => "v" }]] }
eq r.xack("st", "g", id), 1
begin
  r.lpush("k", 1)
  eq 0, 1
rescue Redis::CommandError => e
  eq e.message.start_with?("WRONGTYPE"), true
end
eq r.call("JSON.SET", "doc", "$", '{"a":[1,2]}'), "OK"
eq r.call("JSON.GET", "doc", "$.a[1]"), "[2]"
eq r.call("HISTORY", "k").size >= 1, true
puts "redis-rb #{Redis::VERSION}: #{$n} checks"

# Sidekiq: jobs now, later, and tried again
$n = 0
$done = Queue.new
class Add
  include Sidekiq::Job
  sidekiq_retry_in { 0 }
  def perform(a, b) = $done << a + b
end
class Shaky
  include Sidekiq::Job
  sidekiq_options retry: 3
  sidekiq_retry_in { 0 }
  def perform(id) = Sidekiq.redis { |c| c.call("incr", "try:#{id}") } < 2 ? raise("not yet") : $done << id
end
Sidekiq.configure_client { |c| c.redis = { url: "#{url}/4" } }
app = Sidekiq.configure_embed { |c| c.redis = { url: "#{url}/4" }; c.logger.level = Logger::FATAL; c.concurrency = 5; c.average_scheduled_poll_interval = 1; c[:poll_interval_average] = 1 }
app.run
100.times { |i| Add.perform_async(i, i) }
eq 100.times.map { $done.pop(timeout: 10) }.sort, 100.times.map { |i| 2 * i }
Add.perform_in(0.5, 1, 2)
eq $done.pop(timeout: 20), 3
Shaky.perform_async("s")
eq $done.pop(timeout: 30), "s"
app.stop
puts "sidekiq #{Sidekiq::VERSION}: #{$n} checks"
