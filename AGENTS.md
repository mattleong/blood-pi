# Local Vampyre release preference

When finishing a Vampyre change or building a new version in this checkout, replace the installed copy with the new optimized build unless the user requests otherwise. Run `make test-optimized </dev/null` first. If it passes, run `make install-optimized` and verify that `vamp` on PATH matches `build/.optimized/vamp`. If validation fails, keep the existing install and report the failure. Do not restart running sessions automatically.
