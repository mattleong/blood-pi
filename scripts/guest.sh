#!/bin/sh
# Regenerate just the JS evaluated inside QuickJS. The host stays in Blood.
set -eu
cd "$(dirname "$0")/.."
sha=063c03b859edc0fb154b94a0525613aa89251126f36cf226cfa90900a9b77c3c
rev=$(sed -n '2p' UPSTREAM)
tmp=$(mktemp)
trap 'unlink "$tmp"' EXIT
if [ "$#" -gt 0 ]; then
    cp "$1" "$tmp"
else
    curl -fsSL --proto '=https' \
        "https://raw.githubusercontent.com/earendil-works/pi/$rev/packages/codemode/src/runtime/prelude-source.ts" \
        -o "$tmp"
fi
echo "$sha  $tmp" | shasum -a 256 -c -
python3 - "$tmp" <<'PY'
import json, pathlib, sys
text = pathlib.Path(sys.argv[1]).read_text()
expect = text.split("const IMAGE_HELPER_EXPECTS =")[1].split("'")[1]
guest = text.split("export const PRELUDE_SOURCE: string = `")[1].rsplit("`;", 1)[0]
for key, value in (("MAX_STORE_VALUE_CHARS", 256 * 1024), ("MAX_STORE_TOTAL_CHARS", 1024 * 1024),
                   ("MAX_OUTPUT_CHARS", 16 * 1024 * 1024), ("MAX_OUTPUT_ITEMS", 100000),
                   ("JSON.stringify(IMAGE_HELPER_EXPECTS)", expect)):
    guest = guest.replace("$" + "{" + key + "}", json.dumps(value))
assert "$" + "{" not in guest
guest = guest.replace("\\`", "`").replace("\\\\", "\\")
assert '"###' not in guest
pathlib.Path("runtime/prelude.blood").write_text(
    'namespace sandbox\n\n// Generated from Pi’s MIT-licensed guest prelude by scripts/guest.sh.\n'
    'priv const PRELUDE: str = r###"' + guest + '"###\n')
PY
