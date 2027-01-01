#!/usr/bin/env python3
"""Makes packages out of what has been built. Needs nothing but Python, and rpmbuild for the .rpm.

    tools/pack.py npm   build/bloodkv.wasm             bloodkv-VERSION.tgz
    tools/pack.py wheel build/libbloodkv.so build/bloodkv   bloodkv-VERSION-py3-none-PLATFORM.whl, the server is in it if it is named
    tools/pack.py deb   build/linux-amd64/bloodkv      bloodkv_VERSION_ARCH.deb
    tools/pack.py rpm   build/linux-amd64/bloodkv      bloodkv-VERSION-1.ARCH.rpm
    tools/pack.py brew  SHA256SUMS.txt                 bloodkv.rb, for the archives of a release

What answers SQL, bloodkv-sql.wasm or libbloodkv-sql.so, is taken from the same folder.

They are put into build/packages, or where --to says. The same input always makes the same file.
"""
import argparse, base64, gzip, hashlib, io, json, os, re, shutil, struct, subprocess, sys, tarfile, tempfile, zipfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
HOME = "https://github.com/qnoox/bloodkv"
SHORT = "Key-value store that speaks the Redis protocol and remembers the past"
LONG = """Works with every Redis client, over HTTP and as an MCP server for AI agents. Every key has
a past that can be looked at, queried and brought back. One program, no dependencies."""
WHEN = 1735689600  # every file is dated 2025-01-01, so that nothing depends on when it was packed


def read(*p):
    with open(os.path.join(ROOT, *p), "rb") as f: return f.read()


def beside(path):
    """The one with SQL that belongs to a library: libbloodkv.so, libbloodkv-sql.so"""
    with open("-sql".join(os.path.splitext(path)), "rb") as f: return f.read()


VERSION = re.search(rb'VERSION: str = "([^"]+)"', read("server/state.blood")).group(1).decode()


def machine(d):
    """x86_64 or arm64, whatever kind of program it is."""
    if d[:4] == b"\x7fELF": return {62: "x86_64", 183: "arm64"}[struct.unpack_from("<H", d, 18)[0]]
    if d[:4] == b"\xcf\xfa\xed\xfe": return {0x01000007: "x86_64", 0x0100000c: "arm64"}[struct.unpack_from("<I", d, 4)[0]]
    if d[:2] == b"MZ": return {0x8664: "x86_64", 0xaa64: "arm64"}[struct.unpack_from("<H", d, struct.unpack_from("<I", d, 60)[0] + 4)[0]]
    sys.exit("not a program for Linux, macOS or Windows")


def glibc(d):
    """The oldest glibc that has everything this program asks for."""
    v = [tuple(map(int, x.split(b"."))) for x in re.findall(rb"\0GLIBC_(\d+\.\d+)", d)]
    if not v: sys.exit("this does not use glibc, or is a static program")
    if b"\0GLIBC_ABI_DT_RELR" in d: v.append((2, 36))  # a plain `make` on a new system; `make portable` is for others
    return max(v)


def macos(d):
    """The oldest macOS it says it runs on."""
    at = 32
    for _ in range(struct.unpack_from("<I", d, 16)[0]):
        cmd, size = struct.unpack_from("<II", d, at)
        if cmd == 0x32:  # LC_BUILD_VERSION
            v = struct.unpack_from("<I", d, at + 12)[0]
            return v >> 16, (v >> 8) & 255
        at += size
    sys.exit("it does not say which macOS it needs")


def tar(files, owner="root"):
    """`files` are (path, mode, bytes); bytes are None for a folder."""
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w", format=tarfile.GNU_FORMAT) as t:
        for path, mode, d in files:
            i = tarfile.TarInfo(path)
            i.mode, i.mtime, i.uname, i.gname = mode, WHEN, owner, owner
            if d is None: i.type = tarfile.DIRTYPE; t.addfile(i)
            else: i.size = len(d); t.addfile(i, io.BytesIO(d))
    return gzip.compress(b.getvalue(), 9, mtime=WHEN)


def npm(path):
    with open(path, "rb") as f: wasm = f.read()
    about = json.loads(read("packages/npm/package.json"))
    about["version"] = VERSION
    files = {"package.json": (json.dumps(about, indent=2) + "\n").encode(), "bloodkv.wasm": wasm, "bloodkv.mjs": read("wasm/bloodkv.mjs"),
             "bloodkv-sql.wasm": beside(path), "bloodkv-sql.mjs": read("wasm/bloodkv-sql.mjs"),
             "bloodkv.d.mts": read("packages/npm/bloodkv.d.mts"), "README.md": read("packages/npm/README.md"), "LICENSE": read("LICENSE"), "NOTICE": read("NOTICE")}
    return "bloodkv-%s.tgz" % VERSION, tar([("package/" + n, 0o644, d) for n, d in files.items()])


def wheel(path, program=None):
    with open(path, "rb") as f: lib = f.read()
    sql, prog = beside(path), None
    if program:
        with open(program, "rb") as f: prog = f.read()
        if (prog[:2], machine(prog)) != (lib[:2], machine(lib)): sys.exit("the library and the program are for different machines")
    if lib[:4] == b"\x7fELF":
        a, b = max(glibc(lib), glibc(sql), glibc(prog or lib), (2, 17)); m = {"x86_64": "x86_64", "arm64": "aarch64"}[machine(lib)]
        tag = "manylinux_%d_%d_%s" % (a, b, m)
        if (a, b) == (2, 17): tag += ".manylinux2014_" + m
        name = "libbloodkv.so"
    elif lib[:2] == b"MZ": tag = {"x86_64": "win_amd64", "arm64": "win_arm64"}[machine(lib)]; name = "bloodkv.dll"
    else:
        a, b = max(macos(lib), macos(sql), macos(prog or lib)); tag = "macosx_%d_%d_%s" % (a, 0 if a > 10 else b, machine(lib)); name = "libbloodkv.dylib"
    info = "bloodkv-%s.dist-info/" % VERSION
    meta = "\n".join(["Metadata-Version: 2.4", "Name: bloodkv", "Version: " + VERSION, "Summary: A key-value store that speaks the Redis protocol and remembers the past: the server, and a library for your program",
                      "Project-URL: Source, " + HOME, "Project-URL: Issues, " + HOME + "/issues", "Project-URL: Commands, " + HOME + "/blob/main/docs/commands.md",
                      "License-Expression: MIT", "License-File: LICENSE", "License-File: NOTICE", "Keywords: key-value,database,redis,valkey,embedded,cache,queue,vector-search",
                      "Classifier: Development Status :: 3 - Alpha", "Classifier: Programming Language :: Python :: 3", "Classifier: Topic :: Database :: Database Engines/Servers",
                      "Requires-Python: >=3.8", "Description-Content-Type: text/markdown", "", ""]).encode() + read("packages/python.md")
    files = {"bloodkv/__init__.py": read("examples/embed/bloodkv.py"), "bloodkv/" + name: lib, "bloodkv/" + "-sql".join(os.path.splitext(name)): sql,
             info + "METADATA": meta, info + "licenses/LICENSE": read("LICENSE"), info + "licenses/NOTICE": read("NOTICE"),
             info + "WHEEL": ("Wheel-Version: 1.0\nGenerator: pack\nRoot-Is-Purelib: false\n" + "".join("Tag: py3-none-%s\n" % t for t in tag.split("."))).encode()}
    if prog: files["bloodkv-%s.data/scripts/bloodkv%s" % (VERSION, ".exe" if prog[:2] == b"MZ" else "")] = prog  # pip puts it next to python
    sums = "".join("%s,sha256=%s,%d\n" % (n, base64.urlsafe_b64encode(hashlib.sha256(d).digest()).rstrip(b"=").decode(), len(d)) for n, d in files.items())
    files[info + "RECORD"] = (sums + info + "RECORD,,\n").encode()
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in files.items():
            i = zipfile.ZipInfo(n, (2025, 1, 1, 0, 0, 0)); i.compress_type = zipfile.ZIP_DEFLATED; i.external_attr = (0o100755 if n.endswith(os.path.splitext(name)[1]) or "/scripts/" in n else 0o100644) << 16  # without the kind of file pip does not make it a program
            z.writestr(i, d)
    return "bloodkv-%s-py3-none-%s.whl" % (VERSION, tag), b.getvalue()


# What a package does on the machine it gets to, in the words of a shell. $first says whether it is new there.
ACCOUNT = """getent passwd bloodkv > /dev/null || useradd --system --user-group --home-dir /var/lib/bloodkv --no-create-home --shell /usr/sbin/nologin bloodkv
"""
START = """if [ -d /run/systemd/system ]; then systemctl daemon-reload; fi
if [ "$first" = yes ]; then
    # Its folder is its own, so that `config rewrite` can put a new file there.
    chown root:bloodkv /etc/bloodkv /etc/bloodkv/bloodkv.conf
    chmod 2770 /etc/bloodkv
    chmod 0660 /etc/bloodkv/bloodkv.conf
"""
STOP = """if [ -d /run/systemd/system ]; then systemctl --no-reload disable --now bloodkv || :
elif command -v systemctl > /dev/null; then systemctl disable bloodkv || :; fi
"""
AGAIN = """elif [ -d /run/systemd/system ]; then
    systemctl try-restart bloodkv || :
fi
"""


def deb(path):
    with open(path, "rb") as f: prog = f.read()
    arch = {"x86_64": "amd64", "arm64": "arm64"}[machine(prog)]
    folders = ["etc", "etc/bloodkv", "usr", "usr/bin", "usr/lib", "usr/lib/systemd", "usr/lib/systemd/system", "usr/share", "usr/share/doc", "usr/share/doc/bloodkv"]
    files = [("etc/bloodkv/bloodkv.conf", 0o640, read("packages/linux/bloodkv.conf")), ("usr/bin/bloodkv", 0o755, prog), ("usr/lib/systemd/system/bloodkv.service", 0o644, read("packages/linux/bloodkv.service")),
             ("usr/share/doc/bloodkv/copyright", 0o644, read("LICENSE") + b"\n" + read("NOTICE"))]
    control = "\n".join(["Package: bloodkv", "Version: " + VERSION, "Architecture: " + arch, "Maintainer: BloodKV <noreply@bloodkv.invalid>", "Installed-Size: %d" % (sum(len(d) for *_, d in files) // 1024 + 1),
                         "Depends: libc6 (>= %d.%d), passwd" % glibc(prog), "Recommends: libssl3t64 | libssl3 | libssl1.1, ca-certificates", "Section: database", "Priority: optional", "Homepage: " + HOME,
                         "Description: " + SHORT, *(" " + x for x in LONG.split("\n")), ""])
    head = "#!/bin/sh\nset -e\n"
    post = head + '[ "$1" = configure ] || exit 0\nif [ -z "$2" ]; then first=yes; else first=no; fi\n' + ACCOUNT + START + """    if [ -d /run/systemd/system ]; then
        systemctl enable --now bloodkv || echo "bloodkv does not run yet. Does something else use port 6379? See: systemctl status bloodkv" >&2
    elif command -v systemctl > /dev/null; then
        systemctl enable bloodkv || :
    fi
""" + AGAIN
    pre = head + '[ "$1" = remove ] || exit 0\n' + STOP
    gone = head + """if [ -d /run/systemd/system ]; then systemctl daemon-reload || :; fi
if [ "$1" = purge ]; then
    rm -rf /etc/bloodkv
    if [ -d /var/lib/bloodkv ]; then echo "Your data is still in /var/lib/bloodkv."; fi
fi
"""
    parts = [("debian-binary", b"2.0\n"),
             ("control.tar.gz", tar([("./control", 0o644, control.encode()), ("./conffiles", 0o644, b"/etc/bloodkv/bloodkv.conf\n"), ("./md5sums", 0o644, "".join("%s  %s\n" % (hashlib.md5(d).hexdigest(), n) for n, _, d in files if not n.startswith("etc/")).encode()),
                                     ("./postinst", 0o755, post.encode()), ("./prerm", 0o755, pre.encode()), ("./postrm", 0o755, gone.encode())])),
             ("data.tar.gz", tar([("./" + f, 0o755, None) for f in folders] + [("./" + n, m, d) for n, m, d in files]))]
    out = b"!<arch>\n"
    for n, d in parts: out += b"%-16s%-12d%-6d%-6d%-8s%-10d`\n" % (n.encode(), WHEN, 0, 0, b"100644", len(d)) + d + b"\n" * (len(d) & 1)
    return "bloodkv_%s_%s.deb" % (VERSION, arch), out


def rpm(path):
    if not shutil.which("rpmbuild"): sys.exit("rpmbuild is missing; on Debian and Ubuntu it is in the package rpm")
    with open(path, "rb") as f: prog = f.read()
    arch = {"x86_64": "x86_64", "arm64": "aarch64"}[machine(prog)]
    d = tempfile.mkdtemp(prefix="bloodkv-rpm-")
    try:
        for n, b, m in [("bloodkv", prog, 0o755), ("bloodkv.conf", read("packages/linux/bloodkv.conf"), 0o644), ("bloodkv.service", read("packages/linux/bloodkv.service"), 0o644), ("LICENSE", read("LICENSE"), 0o644), ("NOTICE", read("NOTICE"), 0o644)]:
            with open(os.path.join(d, n), "wb") as f: f.write(b)
            os.chmod(os.path.join(d, n), m)
        with open(os.path.join(d, "bloodkv.spec"), "w") as f: f.write("""# The program is there already: nothing is built, stripped or looked into.
%%global debug_package %%{nil}
%%global __os_install_post %%{nil}
%%global _build_id_links none
%%global source_date_epoch_from_changelog 0
%%global use_source_date_epoch_as_buildtime 1
%%global clamp_mtime_to_source_date_epoch 1
Name: bloodkv
Version: %s
Release: 1
Summary: %s
License: MIT
URL: %s
AutoReqProv: no
Requires: glibc >= %d.%d
Requires(pre): shadow-utils
Recommends: openssl-libs, ca-certificates
%%description
%s
%%install
install -D -m 0755 %s/bloodkv %%{buildroot}/usr/bin/bloodkv
install -D -m 0644 %s/bloodkv.service %%{buildroot}/usr/lib/systemd/system/bloodkv.service
install -D -m 0640 %s/bloodkv.conf %%{buildroot}/etc/bloodkv/bloodkv.conf
install -D -m 0644 %s/LICENSE %%{buildroot}/usr/share/licenses/bloodkv/LICENSE
install -D -m 0644 %s/NOTICE %%{buildroot}/usr/share/licenses/bloodkv/NOTICE
%%files
/usr/bin/bloodkv
/usr/lib/systemd/system/bloodkv.service
/usr/share/licenses/bloodkv
%%dir %%attr(2770, root, bloodkv) /etc/bloodkv
%%config(noreplace) %%attr(0660, root, bloodkv) /etc/bloodkv/bloodkv.conf
%%pre
%s
%%post
if [ "$1" = 1 ]; then first=yes; else first=no; fi
%s    echo "To start it: systemctl enable --now bloodkv"
fi
%%preun
if [ "$1" = 0 ]; then
%s
fi
%%postun
if [ -d /run/systemd/system ]; then
    systemctl daemon-reload || :
    if [ "$1" -ge 1 ]; then systemctl try-restart bloodkv || :; fi
fi
""" % (VERSION.replace("-", "~"), SHORT, HOME, *glibc(prog), LONG, d, d, d, d, d, ACCOUNT, START, STOP))
        r = subprocess.run(["rpmbuild", "-bb", "--quiet", "--target", arch, "--define", "_topdir " + d, "--define", "_buildhost bloodkv", os.path.join(d, "bloodkv.spec")],
                           env={**os.environ, "SOURCE_DATE_EPOCH": str(WHEN)}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if r.returncode: sys.exit(r.stdout)
        out = os.path.join(d, "RPMS", arch)
        name, = os.listdir(out)
        with open(os.path.join(out, name), "rb") as f: return name, f.read()
    finally: shutil.rmtree(d)


def brew(path):
    with open(path) as f: sums = {x.split()[1].lstrip("*"): x.split()[0] for x in f if x.strip()}
    def at(platform):
        n = "bloodkv-%s-%s.tar.gz" % (VERSION, platform)
        if n not in sums: sys.exit(n + " is not in " + path)
        return 'url "%s/releases/download/v%s/%s"\n      sha256 "%s"' % (HOME, VERSION, n, sums[n])
    return "bloodkv.rb", ('''# Written by tools/pack.py for every release.
class Bloodkv < Formula
  desc "%s"
  homepage "%s"
  version "%s"
  license "MIT"

  on_macos do
    on_arm do
      %s
    end
  end
  on_linux do
    on_arm do
      %s
    end
    on_intel do
      %s
    end
  end

  def install
    bin.install "bloodkv"
    (include/"bloodkv").install "bloodkv.h", "bloodkv-sql.h"
    lib.install Dir["libbloodkv.*", "libbloodkv-sql.*"]
  end

  service do
    run [opt_bin/"bloodkv", "--dir", var/"bloodkv", "--logfile", var/"log/bloodkv.log"]
    keep_alive true
    working_dir var
    log_path var/"log/bloodkv.log"
    error_log_path var/"log/bloodkv.log"
  end

  test do
    port = free_port
    pid = spawn bin/"bloodkv", "--port", port.to_s, "--dir", testpath/"data"
    sleep 2
    assert_equal "PONG", shell_output("#{bin}/bloodkv cli -p #{port} ping").strip
  ensure
    Process.kill "TERM", pid
    Process.wait pid
  end
end
''' % (SHORT, HOME, VERSION, at("macos-arm64"), at("linux-arm64"), at("linux-x86_64"))).encode()


p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("kind", choices=["npm", "wheel", "deb", "rpm", "brew"]); p.add_argument("file"); p.add_argument("program", nargs="?", help="the server, for a wheel"); p.add_argument("--to", default=os.path.join(ROOT, "build/packages"))
a = p.parse_args()
if a.program and a.kind != "wheel": p.error("only a wheel takes a second file")
name, data = globals()[a.kind](a.file, *[a.program] if a.program else [])
os.makedirs(a.to, exist_ok=True)
with open(os.path.join(a.to, name), "wb") as f: f.write(data)
print(os.path.relpath(os.path.join(a.to, name)))
