#!/usr/bin/env python3
"""Puts the dashboard (web/) into server/look.blood, so that it is part of the binary."""
import pathlib
root = pathlib.Path(__file__).resolve().parent.parent
files = [("PAGE_HTML", "index.html"), ("PAGE_JS", "app.js"), ("PAGE_CSS", "app.css"), ("PAGE_LOGO", "logo.svg")]
out = ["/// The files of the dashboard. Generated from web/ by tools/gen_web.py; do not edit.", "namespace server", ""]
for name, file in files:
    text = (root / "web" / file).read_bytes().decode()
    marks = "#"
    while '"' + marks in text: marks += "#"
    out.append(f'const {name}: str = r{marks}"{text}"{marks}\n')
(root / "server" / "look.blood").write_bytes("\n".join(out).encode())
