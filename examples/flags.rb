# Switches for features, for some or for all, that take effect everywhere at once. Needs nothing but Ruby.
#
#   ruby examples/flags.rb watch ann                 what ann gets to see, as it changes
#   ruby examples/flags.rb set new-checkout 25       in another window: for a quarter of all people
require "json"
require "net/http"
require "zlib"

class Flags
  def initialize(at = ENV.fetch("BLOODKV", "http://localhost:6379"))
    @at = URI(at)
  end

  def kv(*command)
    answer = JSON.parse(Net::HTTP.post(@at, command.to_json).body)
    raise answer["error"] if answer["error"]
    answer["result"]
  end

  def set(name, percent)
    kv("HSET", "flags", name, percent)
    kv("PUBLISH", "flags", name)
  end

  # Keeps all switches in memory, so `on?` costs nothing. BloodKV says when something has changed.
  def follow
    Net::HTTP.start(@at.host, @at.port, read_timeout: nil) do |http|
      http.request(Net::HTTP::Get.new("/subscribe/flags")) do |stream|
        stream.read_body do |said|
          next unless said.include?("data:")
          @percent = kv("HGETALL", "flags").each_slice(2).to_h.transform_values(&:to_i)
          yield
        end
      end
    end
  end

  # The same person always gets the same answer, and whoever had it at 25 % still has it at 50 %.
  def on?(name, who) = Zlib.crc32("#{name}:#{who}") % 100 < @percent.fetch(name, 0)
  def names = @percent.keys.sort
end

flags = Flags.new
case ARGV
in ["set", name, percent] then flags.set(name, Integer(percent))
in ["watch", who]
  $stdout.sync = true
  flags.follow { puts "#{Time.now.strftime("%T")}  " + flags.names.map { |n| "#{n}: #{flags.on?(n, who) ? "on" : "off"}" }.join("   ") }
else abort "ruby flags.rb watch NAME, or ruby flags.rb set FLAG PERCENT"
end
