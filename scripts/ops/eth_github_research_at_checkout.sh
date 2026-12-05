#!/usr/bin/env bash
# Run the workflow-side transport with imports and dependencies from the research checkout.
set -euo pipefail
research=$(cd "$1" && pwd)
adapter=$(cd "$(dirname "$0")" && pwd)
case "$2" in
  collector) entry=collect_eth_github_minutes_v1.py ;;
  verifier) entry=verify_eth_github_artifacts_v1.py ;;
  *) exit 2 ;;
esac
shift 2
cd "$research"
exec ./scripts/pt -B -c 'import runpy, sys; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name="__main__")' "$adapter/$entry" "$@"
