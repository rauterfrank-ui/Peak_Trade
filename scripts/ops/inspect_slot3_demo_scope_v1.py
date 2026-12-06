"""Read the Slot 3 Testnet mark and scope from the local session records."""

import argparse
import json
from pathlib import Path
import time

from src.ops.slot3_demo_observation_v1 import read_slot3_mark_view_v1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(read_slot3_mark_view_v1(args.root, now=time.time()), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
