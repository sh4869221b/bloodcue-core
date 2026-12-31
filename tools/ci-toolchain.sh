#!/usr/bin/env bash
# Supply verified, isolated tools to this job. Never stage them in the ZIP.
set -euo pipefail
: "${RUNNER_TEMP:?expected isolated CI scratch directory}"
root="$(cd "$(dirname "$0")/.." && pwd)"
source "$root/tools/ci-parallel.sh"
workspace="$PWD"
archive="${BLOODCUE_ZIG_ARCHIVE:-}"
if [[ $# == 0 ]]; then
    : "${GITHUB_ENV:?expected GitHub Actions environment file}"
    version=0.0.28
    blood_sha=6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b
elif [[ $# == 1 && $1 == --reference ]]; then
    # The pinned Local and Stream baselines use this exact Core, Blood and Zig.
    : "${ZIG:?}" "${ZIG_GLOBAL_CACHE_DIR:?}"
    root="$workspace/bloodcue-core"
    pin=befef994bc160a3e8c0f43e5fb63c2d083abc12d
    [[ "$(git rev-parse HEAD:bloodcue-core)" == "$pin" && "$(git -C "$root" rev-parse HEAD)" == "$pin" ]]
    version=0.0.26
    blood_sha=48d8559540831112ae35d5699db990eec5176566eee8e3ac29505fd34e62c1e6
    archive="${ZIG%/zig/zig}/zig.tar.xz"
    [[ -f "$archive" ]]
else
    exit 64
fi

toolroot="$(mktemp -d "$RUNNER_TEMP/blood-ci.XXXXXXXX")"
mkdir -p "$toolroot"/{blood,zig}
cd "$toolroot"
fetch() {
    curl --proto '=https' --proto-redir '=https' --fail --location --silent --show-error \
        --retry 3 --max-time 240 --output "$1" "$2"
}
install_blood() {
    fetch blood.tar.gz "https://github.com/anomalyco/blood/releases/download/v$version/blood-$version-linux-x86_64.tar.gz"
    printf '%s  blood.tar.gz\n' "$blood_sha" | sha256sum --check -
    tar --extract --gzip --file=blood.tar.gz --directory=blood
}
install_zig() {
    # Neither a cache key nor an earlier successful build authenticates these bytes.
    if [[ -n "$archive" && ( -e "$archive" || -L "$archive" ) ]]; then
        [[ -f "$archive" && ! -L "$archive" ]]
        cp -- "$archive" zig.tar.xz
    else
        fetch zig.tar.xz https://ziglang.org/download/0.14.1/zig-x86_64-linux-0.14.1.tar.xz
    fi
    printf '%s  zig.tar.xz\n' 24aeeec8af16c381934a6cd7d95c807a8cb2cf7df9fa40d359aa884195c4716c | sha256sum --check -
    if [[ -n "$archive" && ! -e "$archive" ]]; then cp -- zig.tar.xz "$archive"; fi
    tar --extract --xz --file=zig.tar.xz --directory=zig --strip-components=1
}
ci_pair install_blood install_zig
for notice in LICENSE THIRD-PARTY-NOTICES.md UNICODE-LICENSE.txt; do
    cmp "blood/$notice" "$root/notices/$notice"
done
"$toolroot/blood/blood" --version
"$toolroot/zig/zig" version

if [[ $# == 1 ]]; then
    # Reuse the matching job-local Zig cache, never the candidate's Blood store.
    echo "Reusing this job's Zig cache for the matching reference toolchain."
    cd "$workspace"
    export BLOOD="$toolroot/blood/blood" BLOOD_CACHE_DIR="$toolroot/blood-cache" ZIG="$toolroot/zig/zig"
    exec ./build.sh --probe
fi
printf 'BLOOD=%s\nZIG=%s\n' "$toolroot/blood/blood" "$toolroot/zig/zig" >>"$GITHUB_ENV"
printf 'BLOOD_CACHE_DIR=%s\n' "$toolroot/blood-cache" >>"$GITHUB_ENV"
printf 'ZIG_GLOBAL_CACHE_DIR=%s\n' "$toolroot/zig-global" >>"$GITHUB_ENV"
