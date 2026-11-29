#!/usr/bin/env bash
# Read only trusted base CODEOWNERS. stdin is a NUL-separated list of changed paths.
set -euo pipefail
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
git -C "$root" init -q
awk '
  /^# Learning cycle: sole owner \(last matching rules take precedence\)\.$/ { found++; next }
  found && NF {
    if (NF != 2 || $2 != "@rauterfrank-ui" || $1 !~ /^(\/|\*)/ || $1 ~ /[!#\\\[\]]/) exit 2
    print $1
    count++
  }
  END { if (found != 1 || !count) exit 2 }
' "$1" > "$root/.git/info/exclude"
# Isolate the matcher from per-user ignore rules and from the contents of the PR.
cat > "$root/paths"
if git -C "$root" -c core.excludesFile=/dev/null -c core.ignoreCase=false check-ignore \
    --no-index --stdin -z < "$root/paths" > "$root/matches"; then
  echo protected
else
  rc=$?
  [[ $rc == 1 ]] || exit "$rc"
  echo unrelated
fi
