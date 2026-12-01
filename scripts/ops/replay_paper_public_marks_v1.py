"""Replay a recorded public Paper mark reference with contemporaneous REST captures.

Writes one JSON line per archived mark to stdout. Does not start a trading session.
Run with scripts/pt -m scripts.ops.replay_paper_public_marks_v1.
"""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from scripts.ops.measure_nonlive_mark_path_v1 import reference_identity
from scripts.ops.run_zkp_lane1_paper_v1 import REPO, _read_paper_slot
from src.ops.bounded_peaktrade_system_composition_v1.paper_public_mark_input_v1 import (
    PaperPublicMarkInputV1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    bind_zkp_paper_market_v1,
    load_paper_liquidity_policy_v1,
    zkp_public_queries_v1,
)
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    FreshPretradeGetTransportResultV1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.ws_binding_v1 import (
    load_ratified_eea_public_ws_binding_v1,
)


def read_context(folder, *, record, slot, policy):
    receipts = json.loads((folder / "receipts.json").read_bytes())
    inputs = {}
    for name in zkp_public_queries_v1(policy.adv_days, slot=slot):
        metadata = receipts[name]
        body = (folder / (name + ".json")).read_bytes()
        if sha256(body).hexdigest() != metadata["body_sha256"]:
            raise ValueError(f"PAPER_WS_CONTEXT_DIGEST_MISMATCH:{name}")
        inputs[name] = FreshPretradeGetTransportResultV1(
            payload=json.loads(body), **{k: v for k, v in metadata.items() if k != "file"}
        )
    return bind_zkp_paper_market_v1(
        inputs, slot=slot, policy=policy, observed_unix=record["end_wall_ns"] / 1_000_000_000
    )


def replay(archive, slot_config):
    slot = _read_paper_slot(slot_config)
    identity = reference_identity(SimpleNamespace(slot_config=slot_config, demo_bound=None))
    with (archive / "public-ws.jsonl").open() as stream:
        header = json.loads(next(stream))
        if (
            identity["mode"] != "PAPER"
            or header["kind"] != "start"
            or header["schema"] != "nonlive_mark_reference.v1"
            or header["endpoint"] != load_ratified_eea_public_ws_binding_v1().ws_base_url
            or any(header[k] != v for k, v in identity.items())
        ):
            raise ValueError("PAPER_WS_REFERENCE_BINDING_MISMATCH")
        ingress = PaperPublicMarkInputV1(
            slot=slot, session=identity["session"], binding_digest=identity["binding_digest"]
        )
        policy = load_paper_liquidity_policy_v1(REPO)
        captures = [
            json.loads(line) for line in (archive / "public-rest.jsonl").read_text().splitlines()
        ]
        for i, record in enumerate(captures):
            if (
                record["i"] != i + 1
                or record["start_mono_ns"] > record["end_mono_ns"]
                or (i and captures[i - 1]["end_mono_ns"] > record["start_mono_ns"])
            ):
                raise ValueError("PAPER_WS_CONTEXT_TIMELINE_INVALID")
        i = 0
        prior_receipt = 0
        context = None
        context_reason = None
        for line in stream:
            row = json.loads(line)
            if row["kind"] == "end":
                if row.get("complete") is not True or stream.read().strip():
                    raise ValueError("PAPER_WS_REFERENCE_INCOMPLETE")
                return
            if row["kind"] == "endpoint_notice":
                continue
            if row["kind"] != "mark" or row["received_mono_ns"] < prior_receipt:
                raise ValueError("PAPER_WS_REFERENCE_ORDER_INVALID")
            prior_receipt = row["received_mono_ns"]
            while i < len(captures) and captures[i]["end_mono_ns"] <= prior_receipt:
                record = captures[i]
                i += 1
                context = None
                context_reason = None
                if record["ok"] is not True:
                    context_reason = record["reason"]
                else:
                    try:
                        context = read_context(
                            archive / "public-rest" / str(i),
                            record=record,
                            slot=slot,
                            policy=policy,
                        )
                    except ValueError as exc:
                        context_reason = str(exc)
            frame = {
                "arg": {"instId": slot.native_id, "channel": "mark-price"},
                "data": [row["raw_row"]],
            }
            ((fact, envelope),) = ingress.receive(frame, received_ns=row["received_ns"])
            if (
                fact.mark_px != row["mark_px"]
                or envelope.event_ts_ms != row["event_ms"]
                or any(
                    getattr(envelope, name) != row[name]
                    for name in ("duplicate", "corrected", "out_of_order")
                )
            ):
                raise ValueError("PAPER_WS_ARCHIVED_EVENT_MISMATCH")
            reason = context_reason
            checked_input = {}
            if reason is None:
                try:
                    ingress.check_context(
                        fact,
                        envelope,
                        context=context,
                        now=row["received_ns"] / 1_000_000_000,
                        record_input=checked_input.update,
                    )
                except ValueError as exc:
                    reason = str(exc)
            yield dict(
                session=identity["session"],
                lane=slot.lane_id,
                instrument=slot.native_id,
                event_ms=envelope.event_ts_ms,
                received_ns=row["received_ns"],
                received_mono_ns=prior_receipt,
                mark_px=fact.mark_px,
                source_sha256=fact.provenance.raw_payload_digest,
                context_index=i or None,
                paper_input=checked_input or None,
                mark_clock_admitted=reason is None,
                reason=reason,
            )
    raise ValueError("PAPER_WS_REFERENCE_INCOMPLETE")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--slot-config", required=True, type=Path)
    args = parser.parse_args()
    for result in replay(args.archive, args.slot_config):
        print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
