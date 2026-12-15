"""Only technical counts go to stdout. No starts, submissions, credentials or uploads."""

import argparse
import json
import os
import sys

from pathlib import Path

from src.ops.slot3_testnet_diagnostics_v1 import schedule

from src.ops.slot3_testnet_diagnostics_v1.archive import reconcile, scan
from src.ops.slot3_testnet_diagnostics_v1.sources import token

STATE = Path.home() / ".local/state/peak_trade"
ROOT = STATE / "slot3-testnet-diagnostics-v1"


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "action", choices=("stage", "readback", "launch-agent", "publish", "scheduled-readback")
    )
    cli.add_argument("--approved-sha", required=True)
    args = cli.parse_args(argv)
    try:
        revision = token(args.approved_sha, 40)
        inbox = ROOT / "inbox" / revision
        delivery = ROOT / "delivery" / revision
        if args.action == "launch-agent":
            sys.stdout.buffer.write(schedule.launch_agent(revision))
            return 0
        if args.action in {"publish", "scheduled-readback"}:
            schedule.require_checkout(revision)
        if args.action == "publish":
            counts = schedule.publish_batch(STATE / "slot3-einzelbetrieb", delivery, revision)
        elif args.action == "scheduled-readback":
            if (
                (STATE / "slot3-einzelbetrieb").exists()
                or (STATE / "slot3-einzelbetrieb").is_symlink()
                or os.access(delivery, os.W_OK)
                or os.access(delivery / "inbox", os.W_OK)
                or any(os.access(f, os.W_OK) for f in (delivery / "inbox").iterdir())
            ):
                raise ValueError("READER_NOT_ISOLATED")
            counts = schedule.read_batch(delivery, ROOT / "reports" / revision, revision)
        elif args.action == "stage":
            counts = scan(STATE / "slot3-einzelbetrieb", inbox, revision)
        else:
            counts = reconcile(inbox, ROOT / "reports" / revision, revision)
        print(json.dumps(counts, sort_keys=True))
        return 2 if counts["blocked"] else 0
    except Exception:
        print('{"status":"BLOCKED"}')
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
