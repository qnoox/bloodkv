# Written by tools/pack.py for every release.
class Bloodkv < Formula
  desc "Key-value store that speaks the Redis protocol and remembers the past"
  homepage "https://github.com/qnoox/bloodkv"
  version "0.1.1"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/qnoox/bloodkv/releases/download/v0.1.1/bloodkv-0.1.1-macos-arm64.tar.gz"
      sha256 "d9b663d91ca4189a78c210e509121a535096eba4c75e87bcc12731224099c3ec"
    end
  end
  on_linux do
    on_arm do
      url "https://github.com/qnoox/bloodkv/releases/download/v0.1.1/bloodkv-0.1.1-linux-arm64.tar.gz"
      sha256 "86a66db1c7c3131adcd6d0d31a3c1ff654de629cd7717868ff6cd959c16a2f45"
    end
    on_intel do
      url "https://github.com/qnoox/bloodkv/releases/download/v0.1.1/bloodkv-0.1.1-linux-x86_64.tar.gz"
      sha256 "c6907059a69ed85fc5b593f7bfedf7ed613db688103676589e5326dac1c37b20"
    end
  end

  def install
    bin.install "bloodkv"
    (include/"bloodkv").install "bloodkv.h", "bloodkv-sql.h"
    lib.install Dir["libbloodkv.*", "libbloodkv-sql.*"]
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
