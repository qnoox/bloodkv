# Examples

Each is one short file. Start a server first: `build/bloodkv`.

| | |
|---|---|
| [`api.mjs`](api.mjs) | A web API with a rate limit and a cache that never stampedes. Node, no packages |
| [`worker.py`](worker.py) | A job queue: retries with growing pauses, jobs for later, dead ones. Python with `redis` |
| [`deploy.sh`](deploy.sh) | Only one deployment at a time, whoever starts it and wherever. A shell |
| [`chat.html`](chat.html) | A chat, in a page without a backend |
| [`embed/`](embed) | The database inside a C or Python program |
| [`playground/`](playground) | The database inside a web page |
