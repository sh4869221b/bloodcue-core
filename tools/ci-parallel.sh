# Source from CI scripts. Each argument names a command or shell function.
# Join both even if the first fails. A bare "wait" would lose exit statuses.
ci_pair() (
    set -euo pipefail
    "$1" &
    first=$!
    "$2" &
    second=$!
    status=0
    wait "$first" || status=$?
    wait "$second" || status=$?
    exit "$status"
)
