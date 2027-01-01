#!/bin/sh
# Install a relocatable tree. vamp discovers docs and the CodeMode worker
# relative to its executable after the platform resolves the symlink.
set -eu
cd "$(dirname "$0")/.."
stage=$1
prefix=$2
binaries=${3:-.}
case "$prefix" in
    /*) ;;
    *) printf '%s\n' "PREFIX must be an absolute path." >&2; exit 2 ;;
esac
bin=$stage$prefix/bin
lib=$stage$prefix/libexec/vamp
target=../libexec/vamp/vamp

if [ -e "$bin/vamp" ] || [ -L "$bin/vamp" ]; then
    old=$(readlink "$bin/vamp" || true)
    if [ "$old" != "$target" ] && [ "$old" != "$PWD/vamp" ]; then
        printf 'Existing executable at %s/vamp. Choose a different PREFIX.\n' "$bin" >&2
        exit 1
    fi
fi
for item in "$binaries/vamp" "$binaries/vamp-js" LICENSE UPSTREAM THIRD_PARTY_NOTICES README.md CHANGELOG.md docs/*.md bench/README.md bench/RESULTS.md bench/scorecard-m4.json bench/memory-m4.svg bench/targets.json bench/targets-v2.json bench/driver.blood bench/large.blood examples/*.blood runtime/licenses/*.txt; do
    [ -f "$item" ] || { printf 'Missing install input %s\n' "$item" >&2; exit 1; }
done
mkdir -p "$bin" "$lib/docs" "$lib/bench" "$lib/examples" "$lib/runtime/licenses"
install -m 755 "$binaries/vamp" "$binaries/vamp-js" "$lib/"
install -m 644 LICENSE UPSTREAM THIRD_PARTY_NOTICES README.md CHANGELOG.md "$lib/"
install -m 644 docs/*.md "$lib/docs/"
install -m 644 bench/README.md bench/RESULTS.md bench/scorecard-m4.json bench/memory-m4.svg bench/targets.json bench/targets-v2.json bench/driver.blood bench/large.blood "$lib/bench/"
install -m 644 examples/*.blood "$lib/examples/"
install -m 644 runtime/licenses/*.txt "$lib/runtime/licenses/"
ln -sfn "$target" "$bin/vamp"
printf 'Installed %s/vamp\n' "$bin"
