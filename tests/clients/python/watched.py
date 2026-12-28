"""A client that asks Sentinels where the primary is, and that primary is killed."""
import os, signal, time
import redis
from redis.sentinel import Sentinel

s = Sentinel([("127.0.0.1", int(p)) for p in os.environ["SENTINELS"].split(",")], socket_timeout=1)
old = s.discover_master("main")
assert len(s.discover_slaves("main")) == 2
db, copy = s.master_for("main"), s.slave_for("main")
for i in range(1, 101):
    assert db.incr("n") == i
assert db.execute_command("WAIT", 2, 5000) == 2 and copy.get("n") == b"100"
os.kill(int(open(f"{os.environ['GROUP']}/{old[1]}.pid").read()), signal.SIGKILL)
t, fine = time.time(), 0
while fine < 100 and time.time() - t < 30:
    try:
        db.incr("n"); fine += 1
    except (redis.ConnectionError, redis.TimeoutError, redis.ReadOnlyError):
        time.sleep(0.05)
now = s.discover_master("main")
assert fine == 100 and int(db.get("n")) >= 200 and now != old, (fine, now, old)
print("redis-py with Sentinels: 5 checks")
