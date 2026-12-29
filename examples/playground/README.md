# Playground

The dashboard and the whole engine in one static page, without a server: `make playground`, then serve `build/playground` with anything, for example `python3 -m http.server -d build/playground`.

`play.js` is what stands in for the server. What you change stays in the browser, history included, and is there again after a reload. The database itself is `bloodkv.wasm`, the same engine as everywhere else.
