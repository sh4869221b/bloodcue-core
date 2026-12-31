#!/usr/bin/env bash
# Linux x64 host, Windows x64 target. ARM64 cross-check is separate.
set -euo pipefail
core="$(cd "$(dirname "$0")/.." && pwd)"
root="$(dirname "$core")"
cd "$root"
: "${BLOOD:?Absolute path to the official Blood compiler}"
: "${ZIG:?Absolute path to zig 0.14.1}"
export ZIG
product="${1:?expected local or stream}"
shift
case "$product" in
  local) label=Local ;;
  stream) label=Stream ;;
  *) exit 64 ;;
esac
identity="$(python3 "$core/tools/pin.py")"
[[ "$identity" == "$label "* ]]
echo "BloodCue $identity"
kind="${1:-app}"
if [[ "$#" -gt 1 || ( "$kind" != app && "$kind" != --probe && "$kind" != --check-arm64 ) ]]; then
  printf 'Usage: %s [--probe|--check-arm64]\n' "$0" >&2
  exit 64
fi
artifact="BloodCue${label}.exe"
triple=x86_64-pc-windows-msvc
export WIN_ABI=x86_64-windows-gnu
[[ "$BLOOD" == /* && "$ZIG" == /* ]]
# Check the supplied binary against the package pin before creating a build.
export BLOOD_TOOLCHAIN_AUTO=0
blood_version="$(sed -n 's/^ *toolchain: "\([0-9.]*\)"$/\1/p' "$root/workspace.blood")"
if [[ ! "$blood_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ || "$("$BLOOD" --version)" != "blood $blood_version "* ]]; then
  printf 'Expected Blood %s from workspace.blood. Check BLOOD.\n' "$blood_version" >&2
  exit 1
fi
[[ "$("$ZIG" version)" == "0.14.1" ]]
work="$(mktemp -d "$root/rebuild-XXXXXX")"
mkdir -p "$work/app" "$work/obj"
# Compile a locked workspace without copying developer caches or symlinks.
stage_options=()
if [[ "$kind" == --probe ]]; then stage_options+=(--probe); fi
python3 "$core/tools/stage.py" "$product" "$work" "${stage_options[@]}"
if [[ "$kind" == --probe ]]; then
  artifact="BloodCue${label}Probe.exe"
  sed -i '/^pub fn main()/,$d' "$work/app/main.blood"
  cp "$core"/tests/shared/*.blood "$work/app/"
  if [[ "$product" == stream ]]; then
    cp "$root"/tests/stream/*.blood "$work/app/"
  else
    cp "$root"/tests/native/*.blood "$work/app/"
  fi
elif [[ "$kind" == --check-arm64 ]]; then
  artifact=Arm64LinkCheck.exe
  triple=aarch64-pc-windows-msvc
  export WIN_ABI=aarch64-windows-gnu
  sed -i 's/ARCH_LABEL:str="x64"/ARCH_LABEL:str="ARM64"/;s/TARGET_ARM64:bool=false/TARGET_ARM64:bool=true/' "$work/app/version.blood"
  grep -q 'TARGET_ARM64:bool=true' "$work/app/version.blood"
fi
commit="$(git -C "$root" rev-parse HEAD)"
[[ "$commit" =~ ^[[:xdigit:]]{40}$ ]]
sed -i "s/\"development\"/\"$commit\"/" "$work/app/version.blood"
export ZIG_GLOBAL_CACHE_DIR="${ZIG_GLOBAL_CACHE_DIR:-$work/zig-cache}"
export ZIG_LOCAL_CACHE_DIR="${ZIG_LOCAL_CACHE_DIR:-$work/zig-local}"
export BLOOD_CC="$work/blood-cc"
cat >"$BLOOD_CC" <<'WRAPPER'
#!/usr/bin/env bash
exec "$ZIG" cc "$@"
WRAPPER
chmod +x "$BLOOD_CC"
cd "$work"
source "$core/tools/ci-parallel.sh"
build_objects() {
  "$BLOOD" pkg fetch
  cmp "$core/windows/package.lock" "$work/package.lock"
  "$BLOOD" check
  if [[ "$kind" == app ]]; then
    "$BLOOD" lint
    "$BLOOD" test --engine vm
    # --seeds excludes ordinary examples. Keep both runs.
    "$BLOOD" test --engine vm --seeds 32
  fi
  "$BLOOD" build player.main --release --emit ir --target "$triple" -o "$work/ir"
  # Object compilation needs only the IR. Wait for the resources at link time.
  printf '%s\n' ir/*.ll | xargs -P 4 -n 1 bash -c '
    flags=()
    if [[ "$WIN_ABI" == x86_64-windows-gnu ]]; then flags+=(-march=haswell); fi
    "$ZIG" cc -target "$WIN_ABI" "${flags[@]}" -O2 -Wno-override-module -c "$0" -o "obj/${0##*/}.o"
  '
}
# Zig builds its resource compiler on first use. The icon and manifest
# need only the staged version, so they can run alongside Blood.
build_resources() {
  "$core/tools/win-resources.sh" "$work/app/version.blood" "$artifact" "$product" "$root/resources"
}
ci_pair build_resources build_objects
# Keep the image independent of the PDB GUID generated from each build
# directory. The packaged program identifies its sources by commit.
"$ZIG" cc -target "$WIN_ABI" -O2 -s obj/*.o player-resources.o -Wl,--subsystem,windows -o "$artifact" \
  -ld3d11 -ldxgi -ld2d1 -ldwrite -lmfplat -lmf -lmfreadwrite -lole32 -luser32 -lkernel32 \
  -lws2_32 -lbcrypt -ladvapi32 -lshell32 -luserenv -lpsapi -lgdi32 -lwinhttp \
  -ldwmapi -luxtheme -lshlwapi -lcrypt32 -loleaut32 -luiautomationcore -lntdll -lwintrust -lwindowscodecs -limm32 -lcomctl32 \
  -lxaudio2_9 -lapi-ms-win-core-synch-l1-2-0
if [[ "$kind" == --check-arm64 ]]; then
  file "$artifact" | grep -E 'PE32\+.*ARM64'
  echo 'ARM64 link check only. No Windows ARM runtime test or candidate.'
  exit 0
fi
cp "$core/testdata/sync.mp4" "$core/NOTICES.md" "$work/"
cp -R "$core/notices" "$work/"
sha256sum "$work/$artifact"
