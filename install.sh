#!/bin/sh
# Installs BloodKV on Linux or macOS:
#
#   curl -fsSL https://raw.githubusercontent.com/qnoox/bloodkv/main/install.sh | sh
#   curl -fsSL https://raw.githubusercontent.com/qnoox/bloodkv/main/install.sh | sh -s -- --to ~/bin --version 0.1.0
#
# Takes the archive for this machine from the release, compares its SHA-256 sum with the one in
# SHA256SUMS.txt, and puts one file, bloodkv, into /usr/local/bin, or into ~/.local/bin if that is not
# yours to write to. --static takes the one that needs no C library; without glibc that is chosen anyway.
set -eu

main() {
    from=${BLOODKV_FROM:-https://github.com/qnoox/bloodkv/releases} version='' to='' static=''
    while [ $# -gt 0 ]; do
        case $1 in
            --to) [ $# -gt 1 ] || stop "--to needs a folder"; to=$2; shift 2 ;;
            --version) [ $# -gt 1 ] || stop "--version needs a number"; version=${2#v}; shift 2 ;;
            --static) static=-static; shift ;;
            *) stop "unknown option $1; there are --to FOLDER, --version NUMBER and --static" ;;
        esac
    done

    case $(uname -s)-$(uname -m) in
        Linux-x86_64 | Linux-amd64) platform=linux-x86_64 ;;
        Linux-aarch64 | Linux-arm64) platform=linux-arm64 ;;
        Darwin-arm64) platform=macos-arm64 static='' ;;
        *) stop "there is no build for $(uname -s) on $(uname -m); docs/install.md says how to make one" ;;
    esac
    if [ "${platform%-*}" = linux ] && [ -z "$static" ] && ! new_enough "$(getconf GNU_LIBC_VERSION 2> /dev/null || :)"; then static=-static; fi

    if [ -z "$to" ]; then
        if [ -w /usr/local/bin ]; then to=/usr/local/bin; else to=${HOME:?}/.local/bin; fi
    fi

    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    trap 'exit 130' INT TERM
    if [ -n "$version" ]; then at=$from/download/v$version; else at=$from/latest/download; fi
    fetch "$at/SHA256SUMS.txt" "$tmp/sums" || stop "there is no release at $at; README.md says how to build it yourself"
    # One line has to fit, by its name to the end.
    line=$(grep -E "^[0-9a-f]{64} [ *]bloodkv-[0-9][0-9A-Za-z.+~-]*-$platform$static\.tar\.gz\$" "$tmp/sums" | head -n 1)
    [ -n "$line" ] || stop "this release has nothing for $platform$static"
    sum=${line%% *}; name=${line#* }; name=${name#?}
    echo "Fetching $name"
    fetch "$at/$name" "$tmp/x.tar.gz" || stop "$name could not be fetched"
    [ "$(sha256 "$tmp/x.tar.gz")" = "$sum" ] || stop "$name is not what the release says it is (its SHA-256 sum is wrong). Nothing was installed"
    tar xzf "$tmp/x.tar.gz" -C "$tmp"
    program=$tmp/${name%.tar.gz}/bloodkv
    said=$("$program" --version) || stop "it does not run on this machine${static:+, not even the static one}; please report that"

    mkdir -p "$to"
    # Next to its place first: whoever starts it meanwhile gets the old one or the new one, never half of one.
    cp "$program" "$to/.bloodkv.$$" && chmod 755 "$to/.bloodkv.$$" && mv -f "$to/.bloodkv.$$" "$to/bloodkv" || { rm -f "$to/.bloodkv.$$"; stop "cannot write to $to; choose another folder with --to"; }
    echo "$said is in $to/bloodkv"
    case :$PATH: in
        *:"$to":*) echo "Start it with: bloodkv" ;;
        *) echo "Start it with: $to/bloodkv"; echo "($to is not in your PATH)" ;;
    esac
}

stop() { echo "install.sh: $1" >&2; exit 1; }

# "glibc 2.27" or later
new_enough() {
    case $1 in glibc\ 2.*) v=${1#glibc 2.}; [ "${v%%.*}" -ge 27 ] ;; *) return 1 ;; esac
}

fetch() {
    if command -v curl > /dev/null; then curl -fsSL --retry 3 -o "$2" "$1"
    elif command -v wget > /dev/null; then wget -q -O "$2" "$1"
    else stop "curl or wget is needed"; fi
}

sha256() {
    if command -v sha256sum > /dev/null; then sha256sum "$1"
    elif command -v shasum > /dev/null; then shasum -a 256 "$1"
    else stop "sha256sum or shasum is needed"; fi | cut -d ' ' -f 1
}

# All of it has been read before anything is done, so a lost connection cannot leave half a script running.
main "$@"
