"""Two job queues that people run on Redis, with a worker each."""
import os, subprocess, sys, time
import celery, redis, rq

port = os.environ["PORT"]
url = "redis://localhost:%s/" % port
app = celery.Celery("queues", broker=url + "1", backend=url + "2")
app.conf.broker_connection_retry_on_startup = True


@app.task
def add(a, b): return a + b


@app.task(bind=True, max_retries=3)
def shaky(self):
    if self.request.retries < 2: raise self.retry(countdown=0.05)
    return self.request.retries


def double(x): return x * 2


def main():
    here = dict(os.environ, PYTHONPATH=os.path.dirname(os.path.abspath(__file__)), OBJC_DISABLE_INITIALIZE_FORK_SAFETY="YES", C_FORCE_ROOT="1")
    q = rq.Queue(connection=redis.Redis(port=int(port), db=3))
    jobs = [q.enqueue("queues.double", i) for i in range(20)]
    subprocess.run([sys.executable, "-m", "rq.cli", "worker", "--burst", "--quiet", "--url", url + "3"], check=True, env=here, timeout=60)
    assert [j.return_value() for j in jobs] == [2 * i for i in range(20)]
    w = subprocess.Popen([sys.executable, "-m", "celery", "-A", "queues", "worker", "-c", "2", "-l", "error"], env=here, stdout=subprocess.DEVNULL)
    try:
        assert celery.group(add.s(i, i) for i in range(50))().get(timeout=40) == [2 * i for i in range(50)]
        assert celery.chord((add.s(i, 0) for i in range(5)), total.s())().get(timeout=20) == 10
        assert shaky.delay().get(timeout=20) == 2
        assert add.apply_async((1, 2), countdown=0.5).get(timeout=20) == 3
    finally:
        w.terminate()
        try: w.wait(20)
        except subprocess.TimeoutExpired: w.kill()  # on a busy machine Celery sometimes gets stuck while stopping, with Valkey too
    print("rq %s, celery %s: 5 checks" % (rq.VERSION, celery.__version__))


@app.task
def total(x): return sum(x)


if __name__ == "__main__": main()
