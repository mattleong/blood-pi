#!/bin/sh
# Blood 0.0.23 treats --frozen as offline. On a new machine fetch into
# the shared package cache using a throwaway copy of the pinned manifest.
set -eu
cd "$(dirname "$0")/.."
blood=${BLOOD:-blood}
if "$blood" pkg fetch --frozen 2>/dev/null; then
    exit 0
fi
tmp=$(mktemp -d "${TMPDIR:-/tmp}/bpi-deps.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
cp package.blood package.lock "$tmp/"
case "$blood" in
    /*) ;;
    */*) blood="$PWD/$blood" ;;
esac
(cd "$tmp" && "$blood" pkg fetch)
if ! cmp -s package.lock "$tmp/package.lock"; then
    echo 'Blood tried to change the locked dependencies. Check package.blood and package.lock.' >&2
    exit 1
fi
"$blood" pkg fetch --frozen
