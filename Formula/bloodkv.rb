# Written by tools/pack.py for every release.
class Bloodkv < Formula
  desc "Key-value store that speaks the Redis protocol and remembers the past"
  homepage "https://github.com/qnoox/bloodkv"
  version "0.1.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/qnoox/bloodkv/releases/download/v0.1.0/bloodkv-0.1.0-macos-arm64.tar.gz"
      sha256 "da8978f78351e97b03c01357885fc1740901e1fbf2c826648f456f7acd7049fa"
    end
  end
  on_linux do
    on_arm do
      url "https://github.com/qnoox/bloodkv/releases/download/v0.1.0/bloodkv-0.1.0-linux-arm64.tar.gz"
      sha256 "a83ff32ee6d49a7ff5b68fb2f1778177260f1f8ef3a633ebe6829509e4f65af0"
    end
    on_intel do
      url "https://github.com/qnoox/bloodkv/releases/download/v0.1.0/bloodkv-0.1.0-linux-x86_64.tar.gz"
      sha256 "866bac39ecfc459489707e4d28c9cc58c0b27718758f5e212a3fc52b9b2c4cf7"
    end
  end

  def install
    bin.install "bloodkv"
    (include/"bloodkv").install "bloodkv.h"
    lib.install Dir["libbloodkv.*"]
  end

  service do
    run [opt_bin/"bloodkv", "--dir", var/"bloodkv"]
    keep_alive true
    working_dir var
    log_path var/"log/bloodkv.log"
    error_log_path var/"log/bloodkv.log"
  end

  test do
    port = free_port
    pid = spawn bin/"bloodkv", "--port", port.to_s, "--dir", testpath/"data"
    sleep 2
    assert_equal "PONG", shell_output("#{bin}/bloodkv cli -p #{port} ping").strip
  ensure
    Process.kill "TERM", pid
    Process.wait pid
  end
end
