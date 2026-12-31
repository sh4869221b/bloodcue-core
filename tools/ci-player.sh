#!/usr/bin/env bash
# Run in a clean Local or Stream checkout after verifying the toolchain.
set -euo pipefail
core=bloodcue-core
if [[ -e dist ]] || compgen -G 'rebuild-*' >/dev/null; then
    echo 'Run the candidate build from a fresh checkout.' >&2
    exit 1
fi
identity="$(python3 "$core/tools/pin.py")"
product="${identity%% *}"
source "$core/tools/ci-parallel.sh"
check_workspace() {
    "$core/tools/test-workspace.sh"
    if [[ "$product" == Stream ]]; then
        python3 tests/hls_probe.py --generate dist/mock-hls
    fi
}
# The public workspace has no dependencies on the staged Windows project.
# Join before packaging and keep the two CPU-heavy links sequential.
ci_pair check_workspace ./build.sh
python3 "$core/tools/package.py" rebuild-*/"BloodCue$product.exe"
./build.sh --probe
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
