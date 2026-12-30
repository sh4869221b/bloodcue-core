#!/usr/bin/env bash
# Run in the Core checkout, or in the root of either app.
set -euo pipefail
: "${BLOOD:?Absolute path to Blood 0.0.27}"
export BLOOD_TOOLCHAIN_AUTO=0
core="$(cd "$(dirname "$0")/.." && pwd)"
[[ "$("$BLOOD" --version)" == "blood 0.0.27 "* ]]
if [[ $# -gt 0 ]]; then
  [[ $# == 1 && "$1" == --explore && "$(pwd -P)" == "$core" ]] || exit 2
  git rev-parse HEAD
  "$BLOOD" --version
  exec python3 -u "$core/tools/portable.py"
fi
if [[ "$(pwd -P)" == "$core" ]]; then
  export BLOODCUE_PRODUCT=Core
else
  [[ "$(pwd -P)" == "$(dirname "$core")" ]]
  identity="$(python3 "$core/tools/pin.py")"
  export BLOODCUE_PRODUCT="${identity%% *}"
  python3 "$core/tools/package.py" --check-docs
fi
node --test "$core/tests/official-page.test.mjs"
"$BLOOD" check
"$BLOOD" lint
"$BLOOD" test --engine vm
"$BLOOD" test --engine vm --seeds 32
