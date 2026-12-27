#!/usr/bin/env python3
"""A job queue in BloodKV: retries with growing pauses, jobs for later, and a place for those that never work.

    pip install redis
    python3 examples/worker.py add 5        # add five jobs
    python3 examples/worker.py              # work until there is nothing left to do; start as many as you like
"""
import json, os, random, sys, time
import redis

db = redis.Redis.from_url(os.environ.get("BLOODKV_URL", "redis://localhost:6379"), decode_responses=True)
QUEUE, PATIENCE = "mail", 30_000  # how long a job may take, in ms, before somebody else gets it


def add(n):
    for i in range(n):
        job = json.dumps({"to": f"user{i}@example.com"})
        # The same id twice is the same job: whoever presses the button twice still sends one mail.
        new = db.execute_command("QPUSH", QUEUE, job, "ID", f"welcome:{i}", "RETRIES", 4, "DELAY", 200 * i)
        print("added" if new else "already there", job)


def send(mail):
    if random.random() < 0.3: raise ConnectionError("the mail server is busy")
    print("sent to", mail["to"], flush=True)


def work():
    while True:
        for id, body, attempt in db.execute_command("QPOP", QUEUE, "COUNT", 1, "VISIBILITY", PATIENCE, "BLOCK", 2000) or []:
            try:
                send(json.loads(body))
                db.execute_command("QACK", QUEUE, id)
            except Exception as e:
                pause = 100 * 2 ** int(attempt)
                print(f"{id}: {e}, attempt {attempt}, again in {pause} ms", flush=True)
                db.execute_command("QNACK", QUEUE, id, "DELAY", pause)
            break
        else:
            state = db.execute_command("QINFO", QUEUE)
            state = state if isinstance(state, dict) else dict(zip(state[::2], state[1::2]))
            if not int(state["ready"]) + int(state["delayed"]) + int(state["active"]):
                print("nothing left to do;", state["dead"], "gave up for good"); return


if __name__ == "__main__":
    add(int(sys.argv[2])) if sys.argv[1:2] == ["add"] else work()
