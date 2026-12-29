"""Keys on several servers: slots move while we count, and then one of the servers is killed."""
import os, signal, time
import redis
from redis.cluster import ClusterNode, RedisCluster

group = os.environ["GROUP"]
db = RedisCluster(startup_nodes=[ClusterNode("127.0.0.1", int(p)) for p in os.environ["NODES"].split(",")], decode_responses=True)
assert len(db.get_primaries()) == 3 and len(db.get_replicas()) == 3
count, end = {}, time.time() + 4
while time.time() < end:
    for i in range(20):
        count[i] = count.get(i, 0) + 1
        assert db.incr(f"c{i}") == count[i]
db.mset_nonatomic({f"k{i}": i for i in range(500)})
assert db.mget_nonatomic([f"k{i}" for i in range(500)]) == [str(i) for i in range(500)]
with db.pipeline() as p:
    for i in range(500): p.get(f"k{i}")
    assert p.execute() == [str(i) for i in range(500)]
assert db.eval("return redis.call('INCRBY', KEYS[1], ARGV[1])", 1, "{tag}n", 5) == 5
assert db.mset({"{tag}a": 1, "{tag}b": 2}) and db.sinter("{tag}x", "{tag}y") == set()
open(f"{group}/still", "w").close()
while not os.path.exists(f"{group}/stopped"): time.sleep(0.05)
assert int(open(f"{group}/stopped").read()) > 5
node = db.get_node_from_key("c0")
time.sleep(0.5)
os.kill(int(open(f"{group}/{node.port}.pid").read()), signal.SIGKILL)
t, fine = time.time(), 0
while fine < 100 and time.time() - t < 30:
    try: db.incr("c0"); fine += 1
    except redis.RedisError: time.sleep(0.05)
assert fine == 100 and int(db.get("c0")) >= count[0] + 100 and db.get_node_from_key("c0").port != node.port
print("redis-py with a cluster: 9 checks")
