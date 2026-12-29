#!/usr/bin/env python3
"""Puts the dashboard (web/) into server/look.blood, so that it is part of the binary."""
import pathlib, re
root = pathlib.Path(__file__).resolve().parent.parent
files = [("PAGE_HTML", "index.html"), ("PAGE_JS", "app.js"), ("PAGE_CSS", "app.css"), ("PAGE_LOGO", "logo.svg"), ("PAGE_BENCH_JS", "bench.js"), ("PAGE_PLOT_JS", "plot.js"), ("PAGE_BOARD_JS", "board.js"), ("PAGE_ENGINE_JS", "engine.js"), ("PAGE_BENCH_CSS", "bench.css")]
out = ["/// The files of the dashboard. Generated from web/ by tools/gen_web.py; do not edit.", "namespace server", ""]

# The scripts of the page share their names: one that is there twice would stop the second script as a whole.
owner = {}
for file in ("app.js", "plot.js", "board.js", "bench.js"):
    for line in (root / "web" / file).read_bytes().decode().split("\n"):
        m = re.match(r"(?:async )?(?:function|const|let|class) ([\w$]+)(.*)", line)
        if not m: continue
        more = re.findall(r"(?:^|, )([\w$]+)(?= = |, |;)", m[2]) if line.startswith("let ") else []
        for name in [m[1], *more]:
            if owner.setdefault(name, file) != file: raise SystemExit(f"web/{file}: `{name}` is in web/{owner[name]} already")

for name, file in files:
    text = (root / "web" / file).read_bytes().decode()
    marks = "#"
    while '"' + marks in text: marks += "#"
    out.append(f'const {name}: str = r{marks}"{text}"{marks}\n')
(root / "server" / "look.blood").write_bytes("\n".join(out).encode())

# The module that runs SQL in the page. It is too large for the repository, so `make` builds it first; without it the page says so.
import base64, sys
made = root / "build" / "sql.wasm.gz"
wasm = base64.b64encode(made.read_bytes()).decode() if made.exists() and "--without" not in sys.argv else ""
text = '/// SQL for the page, packed. Written by tools/gen_web.py from build/sql.wasm.gz; not part of the repository.\nnamespace server\n\nconst PAGE_SQL: str = "%s"\n' % wasm
to = root / "server" / "page.blood"
if not to.exists() or to.read_bytes() != text.encode(): to.write_bytes(text.encode())
