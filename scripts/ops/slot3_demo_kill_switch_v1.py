"""Explicitly provision or stop the Slot-3 Demo gate independently of a run."""

import argparse
import json
from pathlib import Path

from src.ops.btc_demo_kill_switch_v1 import write_demo_gate_v1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--initialize", action="store_true")
    action.add_argument("--stop-reason")
    args = parser.parse_args()
    print(
        write_demo_gate_v1(
            json.loads(args.config.read_bytes()),
            initialize=args.initialize,
            stop_reason=args.stop_reason,
        )
    )


if __name__ == "__main__":
    main()
