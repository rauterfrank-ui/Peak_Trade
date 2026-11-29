"""GVEF receipt for one paired, funded, terminal-Mark ADA offline measurement."""

import json
import re
from decimal import Decimal
from pathlib import Path

from .domain_result_binding_v1 import EvaluationBindingError, binding_digest_v1
from .evaluation_receipt_v1 import EvaluationReceiptArchiveV1

KIND = "ada_double_play_window"
DURATION_NS = 400 * 60 * 10**9
INSTRUMENT = "ADA-USDT-SWAP"
CONTROL = "SYNTHETIC_CONTROL"
MARKET = "RECORDED_PUBLIC_MARKET"
PAIR = ("Double Play", "Durchgehend Long")
PROTOCOL = "GGE_DOUBLE_PLAY_VS_CONTINUOUS_LONG_400M_NET_USDT_V1"
MEASUREMENT_TERMS = {
    "comparison": "DOUBLE_PLAY_MINUS_CONTINUOUS_LONG",
    "metric": "CHANGE_IN_MARKED_EQUITY_USDT",
    "opening": "COMMON_BOOKED_LONG_ONE_NATIVE_CONTRACT",
    "execution": "MODELED_FIRST_ELIGIBLE_BOOK_AFTER_250MS",
    "fee_bps_on_executed_notional": 5,
    "funding": "NEGATIVE_SIGNED_MARK_NOTIONAL_TIMES_SETTLED_RATE",
    "terminal_valuation": "COMMON_FRESH_MARK_WITHOUT_CLOSE",
    "sample": "ONE_OFFLINE_WINDOW",
}


def require(condition, reason):
    if not condition:
        raise EvaluationBindingError(reason)


def validate_measurement_v1(result, source):
    require(source["class"] in (CONTROL, MARKET), "ADA_SOURCE_CLASS")
    digests = [source["replay_sha256"], source["vergleich_sha256"]]
    require(re.fullmatch("[0-9a-f]{40}", source["core_revision"]), "ADA_CORE_REVISION")
    if result["status"] == "ausgewertet":
        manifest = source["marktdaten_sha256"]
        channels = {Path(name).name for name in manifest}
        require(
            {
                "mark.jsonl",
                "buch.jsonl",
                "funding.jsonl",
                "fundinghistorie.jsonl",
                "kontrakt.jsonl",
                "markminuten.jsonl",
                "kerzen.jsonl",
            }
            <= channels,
            "ADA_ARCHIVE_MANIFEST",
        )
        digests.extend(
            [
                *manifest.values(),
                source["checkpoint_sha256"],
                source["buchungen_sha256"],
                source["recorder_abschluss_sha256"],
                result["ausgangsbeleg_sha256"],
            ]
        )
    require(all(re.fullmatch("[0-9a-f]{64}", v) for v in digests), "ADA_SOURCE_DIGEST")
    require(result["ende_ns"] - result["start_ns"] == DURATION_NS, "ADA_WINDOW_DURATION")
    if result["status"] == "offen":
        require(
            set(result) == {"start_ns", "ende_ns", "status", "grund"}
            and isinstance(result["grund"], str)
            and result["grund"].strip(),
            "ADA_OPEN_MUST_ONLY_REPORT_REASON",
        )
        return
    require(
        result["status"] == "ausgewertet"
        and result["instrument"] == INSTRUMENT
        and set(result["verlaeufe"]) == set(PAIR)
        and result["gebuehr_basispunkte"] == 5,
        "ADA_COMPARISON_CONTRACT",
    )
    start, end = result["start_ns"], result["ende_ns"]
    closing = result["schlussmark"]
    require(
        closing["exchange_ms"] * 10**6 <= closing["receive_ns"] < end
        and end - closing["exchange_ms"] * 10**6 == result["schlussmarkalter_ns"]
        and 0 <= result["schlussmarkalter_ns"] <= 5 * 10**9,
        "ADA_TERMINAL_MARK",
    )
    dp, held = [result["verlaeufe"][role] for role in PAIR]
    require(
        dp["anfang_usdt"] == held["anfang_usdt"]
        and held["seite"] == "long"
        and Decimal(held["kontrakte"]) == 1
        and held["fills_im_fenster"] == 0
        and Decimal(held["gebuehren_usdt"]) == 0,
        "ADA_COMMON_BOOKED_LONG",
    )
    for role, arm in result["verlaeufe"].items():
        cash = sum(Decimal(event["zahlungen"][role]["betrag_usdt"]) for event in result["funding"])
        net = Decimal(arm["netto_usdt"])
        require(
            all(start <= event["termin_ns"] < end for event in result["funding"])
            and cash == Decimal(arm["funding_usdt"])
            and net == Decimal(arm["ende_usdt"]) - Decimal(arm["anfang_usdt"])
            and net
            == Decimal(arm["realisiert_im_fenster"])
            + Decimal(arm["offen_am_ende"])
            - Decimal(arm["offen_am_anfang"])
            - Decimal(arm["gebuehren_usdt"])
            + cash,
            "ADA_NET_EQUITY_RECONCILIATION",
        )
    require(
        Decimal(result["differenz_double_play_minus_long_usdt"])
        == Decimal(dp["netto_usdt"]) - Decimal(held["netto_usdt"]),
        "ADA_PAIR_DIRECTION",
    )


def attest_ada_window_v1(directory, result, source, known_ns):
    """Called after original replay readback. Keep first knowledge time on repeated issuance."""
    validate_measurement_v1(result, source)
    require(known_ns >= result["ende_ns"], "ADA_WINDOW_NOT_FINISHED")
    evidence = dict(
        schema_version="gvef_ada_double_play_window.v1",
        authority="NONE",
        protocol=PROTOCOL,
        measurement_terms=dict(MEASUREMENT_TERMS),
        instrument=INSTRUMENT,
        source=source,
        measurement=result,
    )
    archive = EvaluationReceiptArchiveV1(directory)
    key = binding_digest_v1("ada_attestation_input", evidence)
    pointer = Path("by_input") / (key + ".json")
    with archive.lease_v1():
        if archive.safe_path_v1(pointer).exists():
            ident = json.loads(archive.safe_path_v1(pointer).read_bytes())["receipt_id"]
            body = archive.get_v1(KIND, ident)
            require(
                body == {**evidence, "known_ns": body["known_ns"]}
                and result["ende_ns"] <= body["known_ns"] <= known_ns,
                "ADA_RECEIPT_READBACK",
            )
        else:
            body = {**evidence, "known_ns": known_ns}
            ident = archive.append_v1(KIND, body)
            archive.publish_v1(pointer, {"receipt_id": ident})
    return {"id": ident, "body": archive.get_v1(KIND, ident)}
