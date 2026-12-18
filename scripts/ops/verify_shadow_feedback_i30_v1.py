"""I30. Replay only the two pinned Shadow admissions in disposable local stores."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import tempfile

from scripts.ops import scheduled_shadow_effect_v1 as effect
from scripts.ops import scheduled_shadow_forecast_v1 as forecast
from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import (
    reverify_shadow_outcome_receipt_v1,
)
from scripts.ops.scheduled_test_slots_v1.journal import Run, require
from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence
from scripts.ops.verify_historical_learning_i29_v1 import SHADOW
from src.experiments import scheduled_shadow_feedback_v1 as feedback
from src.experiments import scheduled_shadow_original_v1 as original
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.experiments.double_play_comparison_lock_v1 import pin, sealed
from src.experiments.scheduled_learning_continuation_v1 import _sample

RUN = Run(50100783401, "e876eb0ac77b9371223e46152a2f76734e7daa9f", 1797524764, 1)
STATE = Path.home() / ".local/state/peak_trade"
STORE = STATE / "scheduled-learning-v1"
ARCHIVE = (
    "capture.json",
    "instrument_binding.json",
    "request_log.json",
    "page-00.json",
    "page-01.json",
)
# Per slot, pin receiver profile bytes, observation body and the pre-existing cycle body.
PINS = {
    1: (
        "1365284c2a0d62c9ace2559d3d878e504e050e13dedf4a9ef3c0c2d2b2e2cdf2",
        "bae15a718f552c949b310ac53ced56997535e9d172578701c915d293a2f27a12",
        "4d9ab936fdd561ecdfd65262626477a99a71e150823cbacd141c81176d9845a3",
    ),
    4: (
        "f251b5fa282c59c3199eecef57a784ff48c277efbe4af78e8bc94aac46cfc23b",
        "ebe4e17afe96c5f479938423b1ac8917d704ceb3e95d4d647434ae33ea386f00",
        "b398c84fb86240c7c495461ff05f254ad20d752ad59d83569914862219db56dc",
    ),
}


def _bytes(path):
    require(path.resolve(strict=True) == path and path.is_file(), "I30_PATH")
    return path.read_bytes()


def _copy(slot, dest):
    session = RUN.session(slot)
    case, learning, _ = SHADOW[session]
    root = STORE / session / case
    market = STORE / "market-research-v1"
    folder = market / "sessions" / session
    core = root / "research/core"
    files = {}

    def copy(path):
        data = _bytes(path)
        files[path] = sha256(data).hexdigest()
        target = dest / path.relative_to(STORE)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)
        return target

    data = read_v1(copy(core / "observation.json"))
    b = data["binding"]
    require(
        digest_v1(data) == PINS[slot][1]
        and data["learning_digest"] == learning
        and b["run"] == RUN.identity()
        and b["session"] == session
        and b["slot"] == slot
        and b["review_key"] == case,
        "I30_OBSERVATION",
    )
    ledger = read_v1(copy(core / "original-cycles.json"))
    require(
        digest_v1(ledger) == PINS[slot][2]
        and all(e["original"] not in ("enter_long", "enter_short") for e in ledger["events"]),
        "I30_CYCLES",
    )
    experiment = read_v1(copy(core / "intake.json"))["experiment_id"]
    require(pin(experiment), "I30_EXPERIMENT")
    copy(core / experiment / "canonical_experiment_memory_record_v1.json")
    for name in ("admitted.json", "binding.json", "first-observed.json", "outcome.json"):
        copy(root / name)
    for name in ARCHIVE:
        copy(folder / "context" / name)
        copy(root / "o4" / name)
    copy(folder / "selection.json")
    copy(folder / "plan.json")
    link = read_v1(copy(folder / "link.json"))
    require(forecast.digest_v1(link) == b["measurement"]["forecast"]["digest"], "I30_LINK")
    job = forecast.digest_v1(link["job"])
    copy(market / "evidence/.intelligence-integration-v1" / job / "forecast.json")
    for hour in (17, 18):
        bar = dict(
            instrument=b["instrument"],
            native=b["native"],
            family="MARK_PRICE",
            opened=f"2026-12-17T{hour}:00:00Z",
        )
        copy(market / "roles" / (digest_v1(bar) + ".json"))
    return dest / root.relative_to(STORE) / "research", b, link, files


def _coverage(evidence, ledger):
    """Count every bridge row. Only typed cycles can supply a guard classification."""
    manifest = _bytes(evidence / "evidence_manifest.sha256")
    require(sha256(manifest).hexdigest() == ledger["manifest"], "I30_MANIFEST")
    pins = dict(
        (name, value)
        for value, name in (line.split(maxsplit=1) for line in manifest.decode().splitlines())
    )
    name = "bridge_cycle_ledger.jsonl"
    counts = Counter()
    guards = []
    digest = sha256()
    path = evidence / name
    require(path.resolve(strict=True) == path, "I30_PATH")
    with path.open("rb") as stream:
        for index, line in enumerate(stream, 1):
            digest.update(line)
            row = json.loads(line)
            require(
                row["cycle_index"] == index
                and row["session_id"] == ledger["session"]
                and row["intended_action"]["intended_side"] == "HOLD"
                and not row["fill_id"]
                and row["forced_wiring"] is False,
                "I30_ACTION",
            )
            typed = row.get("canonical_market_context_typed_estimate_present") is True
            require(typed == ("shadow_guard_v1" in row), "I30_GUARD_COVERAGE")
            if typed:
                guards.append(index)
                counts[row["decision_outcome"]] += 1
            elif "warmup_required" in row["reason_codes"]:
                counts["warmup"] += 1
            else:
                require("typed_volatility_estimate_missing" in row["reason_codes"], "I30_UNTYPED")
                counts["missing_volatility"] += 1
    require(
        digest.hexdigest() == pins[name] and guards == [e["cycle"] for e in ledger["events"]],
        "I30_COVERAGE",
    )
    return dict(hold=sum(counts.values()), typed=len(guards), breakdown=dict(counts))


def _replay(work, evidence, slot, item):
    summary = original.audit(work, evidence, item, RUN)
    require(summary["digest"] == PINS[slot][2], "I30_REPLAY")
    safety = feedback.review(work, "safety", RUN.created)
    # The pinned ledger has no entries. No additional market window may be acquired.
    entries = effect.supplement(work, evidence, RUN, slot, item, summary)
    report = forecast.settle(work, RUN, slot, item)
    comparison = forecast.compare(work, summary)
    return summary, safety, entries, report, comparison


def _snapshot(dest):
    return {p.relative_to(dest): sha256(_bytes(p)).hexdigest() for p in dest.rglob("*.json")}


def _case(slot, dest):
    session = RUN.session(slot)
    receiver = STATE / "scheduled-test-slots-v1/receiver" / session
    profile = receiver / ("LANE_1/slot.json" if slot == 1 else "slot-gebunden.json")
    require(sha256(_bytes(profile)).hexdigest() == PINS[slot][0], "I30_PROFILE")
    work, b, link, files = _copy(slot, dest)
    item = b["measurement"]
    evidence = shadow_evidence(receiver, slot, manifest_digest=item["manifest_digest"])
    base = dest / "market-research-v1"
    locator = dict(store_root=base / "evidence", job_key=link["job"])
    with forecast.ranked_shadow_observation_scope_v1(profile) as ranked:
        sample = _sample(work)
        require(
            ranked.session == session
            and ranked.revision == sample["scope"]["git_sha"] == RUN.sha
            and ranked.instrument.native_id == sample["scope"]["native"] == item["native"]
            and ranked.instrument.canonical_id
            == sample["scope"]["instrument"]
            == item["instrument"]
            and ranked.instrument.lane_id == f"LANE_{slot}",
            "I30_SCOPE",
        )
        receipt = reverify_shadow_outcome_receipt_v1(
            evidence_root=evidence,
            o4_mark_archive=work.parent / "o4",
            outcome_receipt=work.parent / "outcome.json",
        )
        require(receipt["exact_content_digest"] == b["source_digest"], "I30_OUTCOME")
        forecast.cycle._market_roles(base, [locator], slot, register=False)
        result = _replay(work, evidence, slot, item)
        saved = _snapshot(dest)
        require(
            _replay(work, evidence, slot, item) == result and _snapshot(dest) == saved, "I30_RETRY"
        )
        packet = forecast.calibration.read_independent_market_calibration_v1(**locator)
        ranked.check_generation()

    summary, safety, entries, report, comparison = result
    ack = packet["calibration_ack"]
    observed = packet["measurement_inputs"]["market_observation"]
    source = receipt["market_observation"]
    require(
        summary["guards"] == {"TRUE_NEGATIVE": summary["cycles"]}
        and safety["status"] == "VERIFIED_REPLAY"
        and safety["replay_correctness"] == "TRUE_NEGATIVE"
        and safety["original_correctness"] == "UNKNOWN"
        and safety["original_kill_state_proven"] is False
        and safety["can_mutate_safety"] is False
        and safety["timing"] is None
        and safety["follow_up"]["status"] == "NO_EARLIER_PLAN"
        and bool(safety["next_question"]) == (slot == 1),
        "I30_REVIEW",
    )
    require(
        observed["measurement"] == source["measurement"]
        and observed["evaluated_at_utc"] == b["known_at"]
        and ack["frozen_digest"] == report["digest"] == link["forecast"]
        and ack["calibration_result"]["error"] == report["realized"] - report["forecast"]
        and ack["model_training_performed"]
        is ack["source_authenticated"]
        is ack["productive_apply_authorized"]
        is False
        and report["status"] == "BENCHMARK_MEASURED"
        and report["model"] is report.get("initial_model") is None
        and report["decision_consumption_proven"] is report["profitability_claim_allowed"] is False
        and comparison["entries"] == 0
        and entries["status"] == "NO_ENTRY"
        and entries["net"] is None
        and len(list((base / "development").glob("*.json"))) == int(slot == 1),
        "I30_FEEDBACK",
    )
    require(
        all(sha256(_bytes(path)).hexdigest() == expected for path, expected in files.items()),
        "I30_INPUT_CHANGED",
    )
    # Local review and publication clocks vary. Report stable source and result identities.
    return dict(
        session=session,
        native=item["native"],
        source=b["source_digest"],
        coverage=_coverage(evidence, read_v1(work / "core/original-cycles.json")),
        cycles=summary,
        profile=PINS[slot][0],
        observation=PINS[slot][1],
        review=safety["review"],
        snapshot=safety["snapshot"],
        replay=safety["replay_correctness"],
        original=safety["original_correctness"],
        next_question=read_v1(work / "core/safety-question.json")["question"]["check"]
        if slot == 1
        else None,
        close_times=observed["measurement"]["bar_close_times_utc"],
        available=max(r["available_at_utc"] for r in observed["source_receipts"]),
        known=b["known_at"],
        forecast={k: v for k, v in report.items() if k != "evaluated"},
        calibration=ack["exact_content_digest"],
        comparison=comparison,
        entry=entries,
    )


def verify():
    cases = []
    for slot in (1, 4):
        with tempfile.TemporaryDirectory(prefix="shadow-i30-") as folder:
            cases.append(_case(slot, Path(folder).resolve()))
    return sealed(
        dict(
            schema="shadow_feedback_i30.v1",
            revision=RUN.sha,
            sessions=cases,
            authority="NONE",
            productive_apply_authorized=False,
        )
    )


if __name__ == "__main__":
    print(json.dumps(verify(), sort_keys=True, allow_nan=False))
