#!/usr/bin/env bash
# Supply verified, isolated tools to this job. Never stage them in the ZIP.
set -euo pipefail
: "${RUNNER_TEMP:?expected isolated CI scratch directory}"
: "${GITHUB_ENV:?expected GitHub Actions environment file}"
root="$(cd "$(dirname "$0")/.." && pwd)"
toolroot="$(mktemp -d "$RUNNER_TEMP/blood-ci.XXXXXXXX")"
mkdir -p "$toolroot"/{blood,zig}
cd "$toolroot"
fetch() {
    curl --proto '=https' --proto-redir '=https' --fail --location --silent --show-error \
        --retry 3 --max-time 240 --output "$1" "$2"
    printf '%s  %s\n' "$3" "$1" | sha256sum --check -
}
source "$root/tools/ci-parallel.sh"
install_blood() {
    fetch blood.tar.gz \
        https://github.com/anomalyco/blood/releases/download/v0.0.28/blood-0.0.28-linux-x86_64.tar.gz \
        6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b
    tar --extract --gzip --file=blood.tar.gz --directory=blood
}
install_zig() {
    fetch zig.tar.xz \
        https://ziglang.org/download/0.14.1/zig-x86_64-linux-0.14.1.tar.xz \
        24aeeec8af16c381934a6cd7d95c807a8cb2cf7df9fa40d359aa884195c4716c
    tar --extract --xz --file=zig.tar.xz --directory=zig --strip-components=1
}
ci_pair install_blood install_zig
for notice in LICENSE THIRD-PARTY-NOTICES.md UNICODE-LICENSE.txt; do
    cmp "blood/$notice" "$root/notices/$notice"
done
"$toolroot/blood/blood" --version
"$toolroot/zig/zig" version
printf 'BLOOD=%s\nZIG=%s\n' "$toolroot/blood/blood" "$toolroot/zig/zig" >>"$GITHUB_ENV"
# Blood 0.0.28 keeps workspaces (v1/ws) and packages (v1/pkgs) outside the checkout.
printf 'BLOOD_CACHE_DIR=%s\n' "$toolroot/blood-cache" >>"$GITHUB_ENV"
# Share Zig's resource compiler and runtime only within this job.
printf 'ZIG_GLOBAL_CACHE_DIR=%s\n' "$toolroot/zig-global" >>"$GITHUB_ENV"
