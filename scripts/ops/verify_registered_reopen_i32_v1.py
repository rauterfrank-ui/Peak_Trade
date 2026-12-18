"""I32. Reconcile the original registrations and reached choices without opening a new trial."""

import argparse
import json
from pathlib import Path

from scripts.ops import prepare_double_play_independent_study_v1 as inventory
from scripts.ops import verify_reached_choice_i31_v1 as choices
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed

I31 = "4cbed1a30c2563afc1e9d60a4f03be27c873691011322c455131470346161165"
PRIOR_REPLAY = "8c7ec281b0118bd5249a714a9b4fd2a5619fa23edfd16341a97ec9bd530f5a77"
CURRENT_REPLAY = "bfb6499fb0544d61569e120e1c044a2667ad3912be6bb47eba5111a6f08f7f8b"
I32_INPUT = "131ee2128e0042caef01ad08f242ce021c47e10ecb79adf6daf5c578600d456f"
I32_REPORT = "799c09df34630a060b7cf09eef9c3d5153fca9a5c544960be0f2b14b265772f3"


def require(ok, reason):
    if not ok:
        raise ValueError("I32_" + reason)


def reconcile(study, replay):
    b = read(replay, replay["sha256"])
    registration = b["registration"]
    review = registration["readback"]
    require(review["replay_sha256"] == CURRENT_REPLAY, "READER")
    # I32 and I33 change the reviewer source binding. The entire previous I31 result
    # must still match once just that derived reference is projected back.
    old = dict(registration, readback=dict(review, replay_sha256=PRIOR_REPLAY))
    require(digest(dict(b, registration=old)) == I31, "HISTORY")
    require(
        study["registered_measurements"]
        == study["registered_pairs"]
        == registration["registered_pairs"]
        == 0
        and study["drafts"]["REOPEN"]["pin"] == registration["draft"]
        and sorted(study["unresolved"]) == registration["unresolved"]
        and all(value is None for value in study["unresolved"].values())
        and registration["first_decision"]
        is registration["generation_change"]
        is b["independent_improvement"]
        is None,
        "REGISTRATION",
    )
    slots = {}
    for generation in study["inventory"]:
        for s in generation["slots"]:
            require(s["session"] not in slots and s["status"] == "NO_PRIOR_I12_ORDER", "SLOT")
            slots[s["session"]] = dict(s, revision=generation["revision"])
    for row in study["shadow"]:
        require(slots[row["session"]]["mode"] == "SHADOW" and row["measurement"] is None, "SHADOW")
    paper = []
    for row, item in zip(study["paper"], b["sessions"], strict=True):
        trial = item["replay"]["body"]
        c = trial["binding"]
        slot = slots[row["session"]]
        require(
            row["registered"] is False
            and row["role"] == "HISTORICAL_ONLY"
            and slot["mode"] == "PAPER"
            and slot["revision"] == trial["revision"]
            and slot["selection"] == c["selection"]
            and slot["session"] == c["session"]
            and row["instrument"] == c["native"]
            and row["currency"] == c["currency"]
            and all(
                row["accounts"][role]["path"] == trial["paths"][role]
                for role in ("baseline", "candidate")
            ),
            "PAPER",
        )
        paper.append(
            dict(
                session=c["session"],
                slot_role=slot["role"],
                registration=slot["status"],
                reached=trial["reached"],
                paired=trial["paired"],
                currency=c["currency"],
                historical_effect=row["effect"],
            )
        )
    return sealed(
        dict(
            schema="registered_reopen.i32.v1",
            scope="HISTORICAL_INVENTORY_ONLY",
            inventory=digest(study),
            original=I31,
            replay=replay["sha256"],
            runs=[g["run"] for g in study["inventory"]],
            selections=len(slots),
            shadow=len(study["shadow"]),
            paper=paper,
            unresolved=registration["unresolved"],
            registered_pairs=registration["registered_pairs"],
            next=study["next"],
            independent_improvement=None,
            **inventory.study.LIMITS,
        )
    )


def verify(root):
    root = root.resolve(strict=True)
    anchor = choices.recovery.PINS["I12"]
    saved = read(choices._packet(root, "I12-Vorpruefung-*.json"), anchor)
    require(read(inventory.prepare(root), anchor) == saved, "INVENTORY")
    result = reconcile(saved, choices.verify(root))
    # I33 must also preserve the aggregate I32 judgement, including every exclusion.
    require(digest(dict(result["body"], replay=I32_INPUT)) == I32_REPORT, "INVENTORY_DRIFT")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(verify(parser.parse_args().archive), sort_keys=True, allow_nan=False))
