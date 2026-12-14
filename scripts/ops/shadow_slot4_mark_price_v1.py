"""Read the latest accepted OKX mark for one prepared Slot 4 Shadow session."""

import argparse
import json
from math import isfinite
from pathlib import Path
from time import time

from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.constants_v1 import (
    MARK_PRICE_ENDPOINT,
    MARK_PRICE_FIELD,
)
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_mark_price_freshness_v1,
)


def _last_observation(path):
    with path.open("rb") as stream:
        end = stream.seek(0, 2)
        tail = b""
        while end and tail.count(b"\n") < 2:
            size = min(end, 8192)
            end -= size
            stream.seek(end)
            tail = stream.read(size) + tail
    lines = tail.split(b"\n")[:-1]
    return json.loads(lines[-1]) if lines else None


def market_price(profile, evidence, *, clock=time):
    cfg = json.loads(profile.read_bytes())
    session = cfg["session_id"]
    instrument = cfg["native_instrument_id"]
    ref = cfg["shadow_entry_admission"]["occupancy"]
    if not (
        session
        and cfg["surface"] == "SHADOW"
        and cfg["authority"] == "NONE"
        and cfg["lane"] == ref["lane_id"] == "LANE_4"
        and ref["canonical_instrument_id"] == cfg["canonical_instrument_id"]
        and ref["venue_native_id"] == instrument
        and cfg["slot4_position_binding"] == dict(session_id=session, assignment=ref)
    ):
        raise ValueError("SLOT4_PREPARED_POSITION_BINDING_MISMATCH")
    result = dict(slot="LANE_4", sitzung=session, instrument=instrument)
    manifest_path = evidence / "session_manifest.json"
    sequence = evidence / "market_data_sequence.jsonl"
    try:
        if manifest_path.exists() or sequence.exists():
            manifest = json.loads(manifest_path.read_bytes())
            if (manifest["session_id"], manifest["lane_id"], manifest["n5_assignment"]) != (
                session,
                "LANE_4",
                ref,
            ):
                raise ValueError("SLOT4_MARK_SESSION_MISMATCH")
        row = _last_observation(sequence) if sequence.exists() else None
        if row is None:
            return dict(result, status="KEINE_AUFNAHME")
        mark, event, received = row["mark_px"], row["event_ts_unix"], row["mark_receive_ts_unix"]
        endpoint = MARK_PRICE_ENDPOINT
        if row["mark_price_endpoint"] == "mark-price" or "slot4_ws_generation" in manifest:
            from src.ops.shadow_slot4_ws_v1 import verify_tick

            verify_tick(evidence, row, manifest)
            endpoint = "mark-price"
        now = clock()
        if (
            row["canonical_instrument_id"] != ref["canonical_instrument_id"]
            or row["venue_instrument_id"] != instrument
            or (row["mark_price_endpoint"], row["mark_price_field"]) != (endpoint, MARK_PRICE_FIELD)
            or not all(
                type(v) in (float, int) and isfinite(v) and v > 0
                for v in (mark, event, received, now)
            )
            or not event <= received <= now
        ):
            raise ValueError("SLOT4_MARK_EVIDENCE_INVALID")
        age = now - event
        freshness = classify_live_mark_price_freshness_v1(age_seconds=age)
        return dict(
            result,
            status="AKTUELL" if freshness.publishable else "VERALTET",
            markPx=mark,
            boersenzeit_unix=event,
            empfangszeit_unix=received,
            alter_sekunden=round(age, 3),
        )
    except (ValueError, KeyError, TypeError, OSError, ArithmeticError, IndexError, AttributeError):
        return dict(result, status="BELEG_UNLESBAR")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profil", required=True, type=Path, help="Gebundene Slot-4-Datei slot-gebunden.json"
    )
    args = parser.parse_args(argv)
    profile = args.profil.resolve(strict=True)
    producer = json.loads(profile.with_name("producer-gebunden.json").read_bytes())
    inputs = producer["arguments"]
    if producer["mode"] != "observe" or Path(inputs["--ranked-slot-config"]) != profile:
        parser.error("Die Beobachtung gehört nicht zu diesem Slotprofil.")
    result = market_price(profile, Path(inputs["--evidence-root"]))
    print(json.dumps(result, ensure_ascii=False))
    return 2 if result["status"] == "BELEG_UNLESBAR" else 0


if __name__ == "__main__":
    raise SystemExit(main())
