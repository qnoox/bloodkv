#!/usr/bin/env python3
"""Puts the dashboard (web/) into server/look.blood, so that it is part of the binary."""
import pathlib
root = pathlib.Path(__file__).resolve().parent.parent
files = [("PAGE_HTML", "index.html"), ("PAGE_JS", "app.js"), ("PAGE_CSS", "app.css"), ("PAGE_LOGO", "logo.svg"), ("PAGE_BENCH_JS", "bench.js"), ("PAGE_PLOT_JS", "plot.js"), ("PAGE_ENGINE_JS", "engine.js"), ("PAGE_BENCH_CSS", "bench.css")]
out = ["/// The files of the dashboard. Generated from web/ by tools/gen_web.py; do not edit.", "namespace server", ""]
for name, file in files:
    text = (root / "web" / file).read_text()
    marks = "#"
    while '"' + marks in text: marks += "#"
    out.append(f'const {name}: str = r{marks}"{text}"{marks}\n')
(root / "server" / "look.blood").write_text("\n".join(out))

# The module that runs SQL in the page. It is too large for the repository, so `make` builds it first; without it the page says so.
import base64, sys
made = root / "build" / "sql.wasm.gz"
wasm = base64.b64encode(made.read_bytes()).decode() if made.exists() and "--without" not in sys.argv else ""
text = '/// SQL for the page, packed. Written by tools/gen_web.py from build/sql.wasm.gz; not part of the repository.\nnamespace server\n\nconst PAGE_SQL: str = "%s"\n' % wasm
to = root / "server" / "page.blood"
if not to.exists() or to.read_text() != text: to.write_text(text)
