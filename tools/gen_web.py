#!/usr/bin/env python3
"""Puts the dashboard (web/) into server/look.blood, so that it is part of the binary."""
import lzma, pathlib, re, struct, sys
root = pathlib.Path(__file__).resolve().parent.parent

def packed(raw):
    """As tightly as it goes. web/engine.js unpacks it."""
    lz = lzma.compress(raw, format=lzma.FORMAT_ALONE, filters=[{"id": lzma.FILTER_LZMA1, "preset": 9 | lzma.PRESET_EXTREME, "dict_size": 1 << 23, "lc": 4, "lp": 0, "pb": 0}])
    return lz[:5] + struct.pack("<Q", len(raw)) + lz[13:]
# For the page that needs no server: `--pack build/sql-alone.wasm sql.lz`, and nothing else.
if "--pack" in sys.argv:
    made, to = sys.argv[-2:]
    pathlib.Path(to).write_bytes(packed(pathlib.Path(made).read_bytes()))
    raise SystemExit
files = [("PAGE_HTML", "index.html"), ("PAGE_JS", "app.js"), ("PAGE_CSS", "app.css"), ("PAGE_LOGO", "logo.svg"), ("PAGE_BENCH_JS", "bench.js"), ("PAGE_PLOT_JS", "plot.js"), ("PAGE_BOARD_JS", "board.js"), ("PAGE_NOTE_JS", "note.js"), ("PAGE_KINDS_JS", "kinds.js"), ("PAGE_ENGINE_JS", "engine.js"), ("PAGE_BENCH_CSS", "bench.css")]
out = ["/// The files of the dashboard. Generated from web/ by tools/gen_web.py; do not edit.", "namespace server", ""]

# The scripts of the page share their names: one that is there twice would stop the second script as a whole.
owner = {}
for file in ("app.js", "plot.js", "board.js", "note.js", "kinds.js", "bench.js"):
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
made = root / "build" / "sql.wasm"
kept = root / "build" / "sql.lz"
lz = b""
if made.exists() and "--without" not in sys.argv:
    lz = packed(made.read_bytes())
    if not kept.exists() or kept.read_bytes() != lz: kept.write_bytes(lz)
# Text that takes 7 bits of it with each character. The compiler needs far too much memory for bytes as they are.
bits = int.from_bytes(lz, "big"); n = -(-len(lz) * 8 // 7); bits <<= n * 7 - len(lz) * 8
seven = bytearray(n)
# In pieces, because each step on one huge number takes as long as the number is.
raw7 = bin(bits)[2:].zfill(n * 7) if n else ""
for k in range(n): seven[k] = int(raw7[k * 7:k * 7 + 7], 2)
marks = [chr(b) if 32 <= b < 127 and chr(b) not in '"\\${}' else "\\x%02x" % b for b in range(128)]
text = '/// SQL for the page, packed. Written by tools/gen_web.py from build/sql.wasm; not part of the repository.\nnamespace server\n\nconst PAGE_SQL: str = "%s"\n' % "".join(marks[b] for b in seven)
to = root / "server" / "page.blood"
if not to.exists() or to.read_bytes() != text.encode(): to.write_bytes(text.encode())
