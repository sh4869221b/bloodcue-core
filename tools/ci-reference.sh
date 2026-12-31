#!/usr/bin/env bash
# Run inside a pinned historical app checkout. Its own installer verifies the
# historical Blood release, notices and Zig, without changing later job steps.
set -euo pipefail
: "${RUNNER_TEMP:?}" "${ZIG:?}" "${ZIG_GLOBAL_CACHE_DIR:?}"
[[ "$(git -C bloodcue-core rev-parse HEAD)" == "$(git rev-parse HEAD:bloodcue-core)" ]]
reference_env="$(mktemp "$RUNNER_TEMP/reference.XXXXXXXX")"
GITHUB_ENV="$reference_env" bloodcue-core/tools/ci-toolchain.sh
mapfile -t tools < "$reference_env"

# Both installers keep the verified archive beside the extracted zig/ tree.
# Reuse only this job's compiled Zig tools when the full distributions match.
reference_zig="$(sed -n 's/^ZIG=//p' "$reference_env")"
if cmp -s "${ZIG%/zig/zig}/zig.tar.xz" "${reference_zig%/zig/zig}/zig.tar.xz"; then
    tools+=("ZIG_GLOBAL_CACHE_DIR=$ZIG_GLOBAL_CACHE_DIR")
    echo "Reusing this job's Zig cache for the matching reference toolchain."
fi
env "${tools[@]}" ./build.sh --probe
