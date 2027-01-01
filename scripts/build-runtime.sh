#!/bin/sh
# The engine is a build dependency, not part of the agent's address space.
set -eu
blood=${BLOOD:-blood}
case "$blood" in
    /*) ;;
    */*) blood="$PWD/$blood" ;;
esac
cd "$(dirname "$0")/.."
export PATH="$HOME/.blood/bin:$PATH"
version=0.19.0
digest=99e20b45dc75293abad3a795957de1a5302e16bdbc707c93550aaf20c9891baf
if [ ! -f "runtime/quickjs/.verified-$digest" ]; then
    tmp=$(mktemp -d "$PWD/runtime/quickjs-build.XXXXXX")
    trap 'rm -rf "$tmp"' EXIT
    curl --fail --silent --show-error --location --proto '=https' \
        "https://codeload.github.com/quickjs-ng/quickjs/tar.gz/refs/tags/v$version" \
        -o "$tmp/source.tar.gz"
    echo "$digest  $tmp/source.tar.gz" | shasum -a 256 -c -
    mkdir "$tmp/src"
    tar xzf "$tmp/source.tar.gz" --strip-components=1 -C "$tmp/src"
    touch "$tmp/src/.verified-$digest"
    if [ -e runtime/quickjs ]; then
        mv runtime/quickjs "$tmp/old"
    fi
    mv "$tmp/src" runtime/quickjs
fi
cd runtime
if [ "${1:-}" = --check ]; then
    "$blood" check
    "$blood" lint
else
    "$blood" build --release -o ../vamp-js
fi
