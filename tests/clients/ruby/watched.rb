# A client that asks Sentinels where the primary is, and that primary is killed.
require "redis"
sentinels = ENV["SENTINELS"].split(",").map { |p| { host: "127.0.0.1", port: p.to_i } }
where = -> { Redis.new(port: sentinels[0][:port]).call("SENTINEL", "GET-PRIMARY-ADDR-BY-NAME", "main")[1] }
r = Redis.new(name: "main", sentinels: sentinels, role: :master)
50.times { r.incr("n") }
old, fine, from = where.(), 0, Time.now
Process.kill("KILL", File.read("#{ENV["GROUP"]}/#{old}.pid").to_i)
while fine < 50 && Time.now - from < 30
  begin r.incr("n"); fine += 1
  rescue Redis::BaseError then sleep 0.05
  end
end
raise "#{fine} went well" unless fine == 50 && where.() != old
puts "redis-rb with Sentinels: 2 checks"
