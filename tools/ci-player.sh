#!/usr/bin/env bash
# Run in a clean Local or Stream checkout after verifying the toolchain.
set -euo pipefail
if [[ $# -gt 0 ]]; then
    [[ $# == 1 && "$1" == --actions && "${GITHUB_ACTIONS:-}" == true && "${RUNNER_OS:-}" == Linux ]] || exit 64
fi
actions="${1:-}"
core=bloodcue-core
if [[ -e dist ]] || compgen -G 'rebuild-*' >/dev/null; then
    echo 'Run the candidate build from a fresh checkout.' >&2
    exit 1
fi
identity="$(python3 "$core/tools/pin.py")"
product="${identity%% *}"
source "$core/tools/ci-parallel.sh"
# Actions checks the login boundary in the fast job. build-player.sh
# checks and tests every public package in the actual Windows workspace.
check_inputs() {
    if [[ "$actions" != --actions ]]; then
        BLOODCUE_PRODUCT="$product" node --test "$core/tests/official-page.test.mjs"
    fi
    if [[ "$product" == Stream ]]; then
        if [[ "$actions" == --actions ]] && { ! command -v ffmpeg >/dev/null || ! command -v openssl >/dev/null; }; then
            sudo apt-get update
            sudo apt-get install -y --no-install-recommends ffmpeg openssl
        fi
        time python3 tests/hls_probe.py --generate dist/mock-hls --split
    fi
}
# Each Windows build owns a fresh rebuild directory and local Zig cache.
build_probe() { ./build.sh --probe; }
build_players() {
    unset ZIG_LOCAL_CACHE_DIR
    ci_pair ./build.sh build_probe
}
ci_pair check_inputs build_players
python3 "$core/tools/package.py" rebuild-*/"BloodCue$product.exe"
probe="BloodCue${product}Probe.exe"
cp rebuild-*/"$probe" dist/
python3 "$core/tests/package_test.py" -v
(cd dist && sha256sum --check SHA256SUMS.txt)
digest="$(sha256sum "dist/$probe" | cut -d ' ' -f 1)"
echo "Probe SHA-256 $digest"
if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
    printf 'probe=%s\n' "$digest" >> "$GITHUB_OUTPUT"
    printf 'core=%s\n' "${identity##* }" >> "$GITHUB_OUTPUT"
fi
git diff --exit-code HEAD --ignore-submodules=none
git -C "$core" diff --exit-code HEAD
