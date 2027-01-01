#!/bin/sh
# Builds a program for other machines than this one.
#
#   tools/portable.sh glibc  x86_64|arm64 OUT    any Linux with glibc 2.27 or newer: Ubuntu 18.04, RHEL 8, Debian 10 and later
#   tools/portable.sh static x86_64|arm64 OUT    any Linux at all, Alpine and empty containers too, but without TLS
#   tools/portable.sh lib    x86_64|arm64 OUT    the C library; it needs glibc as well
#   tools/portable.sh sql    x86_64|arm64 OUT    the one with SQL that belongs to it
#
# PGO=build/tuned/bloodkv.profdata, which `make tuned` leaves behind, makes a faster server.
#
# A program needs the C library that it was linked with, or a newer one, so this links with an old glibc, or
# with musl, which then is a part of the program. They come from Debian as packages with known checksums and stay
# in build/sysroot. Takes what every build takes, Blood, Clang and LLD, and curl, ar, tar and xz.
set -eu
cd "$(dirname "$0")/.."
kind=${1-} arch=${2-} out=${3-}
usage() { sed -n '4,7s/^# *//p' "$0" >&2; exit 2; }
[ -n "$out" ] || usage

case $arch in
    x86_64) cpu=x86-64 machine=x86_64 ;;
    arm64) cpu=generic machine=aarch64 ;;
    *) usage ;;
esac
old=https://archive.debian.org/debian/pool/main now=https://snapshot.debian.org/archive/debian/20261201T000000Z/pool/main
case $kind-$arch in
    glibc-x86_64 | lib-x86_64 | sql-x86_64) libc=gnu packages="
$old/g/glibc/libc6_2.28-10+deb10u1_amd64.deb 0ee0f0bfcd7b59ffda1dbc76ef58fa79512913204f2a336206467bfbf45bc69f
$old/g/glibc/libc6-dev_2.28-10+deb10u1_amd64.deb 76b8413920d91a9a4289f99839933d0d30095e0ec12b05bb4f1a7f27e5ef4a55
$old/g/gcc-8/libgcc-8-dev_8.3.0-6_amd64.deb a52d5216858c7185bc245e52ad95a6ad515d087bc25e8556df06c5626b41a837
$old/g/gcc-8/libgcc1_8.3.0-6_amd64.deb b1bb7611f3372732889d502cb1d09fe572b5fbb5288a4a8b1ed0363fecc3555a" ;;
    glibc-arm64 | lib-arm64 | sql-arm64) libc=gnu packages="
$old/g/glibc/libc6_2.28-10+deb10u1_arm64.deb 09f5e92b1527cdc06b757499bb4d97ddf1b064fc3d163f978e5de18b131cd330
$old/g/glibc/libc6-dev_2.28-10+deb10u1_arm64.deb 04097716018288cef8b82339faa1a9847838b89f39574b5b169f4657da8bf269
$old/g/gcc-8/libgcc-8-dev_8.3.0-6_arm64.deb d8385c0106d4ac559ada75b162aecb9d507a67da3ac8742eb32258f501d07c7e
$old/g/gcc-8/libgcc1_8.3.0-6_arm64.deb 2851ac25d12958586c035de5ec4f2fc17272dec48f776dd0dd24c62f62674fd9" ;;
    static-x86_64) libc=musl packages="
$now/m/musl/musl-dev_1.2.5-3.1~deb13u1_amd64.deb a3f7d47e452129bb65aae201d6c115abf4d5d3efb136b38b7c6b4fa03ec065e9
$old/g/gcc-8/libgcc-8-dev_8.3.0-6_amd64.deb a52d5216858c7185bc245e52ad95a6ad515d087bc25e8556df06c5626b41a837" ;;
    static-arm64) libc=musl packages="
$now/m/musl/musl-dev_1.2.5-3.1~deb13u1_arm64.deb 384ea029e3694baac696d3993d93246f9a4b3741c493697e1ceb7256d8820748
$old/g/gcc-8/libgcc-8-dev_8.3.0-6_arm64.deb d8385c0106d4ac559ada75b162aecb9d507a67da3ac8742eb32258f501d07c7e" ;;
    *) usage ;;
esac
triple=$machine-unknown-linux-$libc
root=$PWD/build/sysroot/$libc-$arch

# The folder gets its name when everything is in it.
if [ ! -d "$root" ]; then
    tmp=$root.$$
    trap 'rm -rf "$tmp"' EXIT
    mkdir -p "$tmp/root" "$tmp/deb"
    echo "$packages" | while read -r url sum; do
        [ -n "$url" ] || continue
        echo "${url##*/}"
        curl -fsSL --proto '=https' --retry 3 -o "$tmp/deb/x.deb" "$url"
        [ "$(shasum -a 256 "$tmp/deb/x.deb" 2> /dev/null | cut -d' ' -f1 || :)" = "$sum" ] ||
            echo "$sum  $tmp/deb/x.deb" | sha256sum -c --quiet
        (cd "$tmp/deb" && ar x x.deb && tar xJf data.tar.xz -C ../root)
        rm -f "$tmp/deb/"*
    done
    # Some links in there are absolute and would lead to the libraries of this machine.
    lib=lib/$machine-linux-gnu
    link() { rm -f "$tmp/root/$1" && ln -s "$2" "$tmp/root/$1"; }
    if [ $libc = gnu ]; then
        script() { [ ! -h "$tmp/root/$1" ] && grep -q GROUP "$tmp/root/$1"; }
        for x in dl:2 pthread:0 rt:1 m:6; do
            so=usr/$lib/lib${x%:*}.so
            script "$so" || link "$so" "../../../$lib/lib${x%:*}.so.${x#*:}"
        done
        gcc=usr/lib/gcc/$machine-linux-gnu/8/libgcc_s.so
        script $gcc || link $gcc "../../../../../$lib/libgcc_s.so.1"
        link $gcc.1 "../../../../../$lib/libgcc_s.so.1"
        [ $machine != x86_64 ] || link lib64/ld-linux-x86-64.so.2 ../$lib/ld-2.28.so
    fi
    mv "$tmp/root" "$root"
fi

# Blood calls `clang`: this one adds where to look for the library.
mkdir -p "$root/bin"
cat > "$root/bin/clang" << END
#!/bin/sh
exec "$(command -v clang)" --sysroot="$root" --gcc-toolchain="$root/usr" "\$@"
END
chmod +x "$root/bin/clang"
export BLOOD_CC="$root/bin/clang" BLOOD_MUSL_SYSROOT="$root" BLOOD_CPU=$cpu
# The short form of relocations is a thing of glibc 2.36.
[ $libc = musl ] || { unset BLOOD_MUSL_SYSROOT; export BLOOD_NO_RELR=1; }
blood=${BLOOD-$(command -v blood || echo "$HOME/.blood/bin/blood")}
case $kind in
    lib) "$blood" build embed --target "$triple" --release --emit cdylib --emit-header "${out%/*}/bloodkv.h" --rt-prefix bkv -o "$out" ;;
    sql) "$blood" build embedsql --target "$triple" --release --emit cdylib --emit-header "${out%/*}/bloodkv-sql.h" --rt-prefix bks -o "$out"
        cat embedsql/ask.h >> "${out%/*}/bloodkv-sql.h" ;;
    *) "$blood" build server.main --target "$triple" --lto thin ${PGO:+--pgo "use=$PGO"} -o "$out" ;;
esac
