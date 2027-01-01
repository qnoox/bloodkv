# Playground

The dashboard and the whole engine in one static page, without a server: `make playground`, then serve `build/playground` with anything, for example `python3 -m http.server -d build/playground`.

`play.js` is what stands in for the server. What you change stays in the browser, history included, and is there again after a reload. The database itself is `bloodkv.wasm`, the same engine as everywhere else. `head.html` is what other sites show when somebody shares the link.

SQL is a second module, which runs in a worker. It has no keys: for each question it says which ones it needs, as of now or as of a time in the past, and gets a copy of them, all from one moment. A question can bring 512 MB of keys. It only reads them: `COPY ... TO hashes(...)` and tables that stay need a server.
