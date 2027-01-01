"""Prospective day, verified Schedule receipt and one research question in an offline copy."""

import json
from dataclasses import replace
from unicodedata import normalize
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import re
from contextlib import contextmanager

from src.experiments import scheduled_contract_v1 as products
from scripts.ops.scheduled_test_slots_v1 import journal
from src.experiments import scheduled_research_family_v1 as family
from src.experiments import scheduled_research_evaluation_v1 as evaluation
from src.experiments.canonical_research_prepared_execution_v1 import (
    digest_v1 as dg,
    read_v1,
    publish_v1,
)
from src.experiments.double_play_comparison_lock_v1 import read, sealed, stamp, pin
from src.learning import stunde_null_master_v1 as master
from src.learning import stunde_null_handoff_v1 as bridge

VERSION = "scheduled_ma_design.v3"
DAY = master.DAY * master.replies.NS
MIN = 60 * master.replies.NS
CONFIG = (
    Path(__file__).resolve().parents[2]
    / "config/research/github_scheduled_offline_research_v1.json"
)


def _check(ok, reason):
    if not ok:
        raise ValueError("S4_SCHEDULE_" + reason)


def validate_stress(stress):
    # The full numeric policy is checked again by the unmodified 08b measurement owner.
    _check(
        set(stress)
        == {
            "block_minutes",
            "alpha",
            "risk_multiplier",
            "depth_fraction",
            "max_move",
            "funding_minutes",
            "funding_shock",
            "impact_bps",
        }
        and all(type(v) in (float, int) and 0 < v < float("inf") for v in stress.values())
        and type(stress["block_minutes"]) is type(stress["funding_minutes"]) is int
        and stress["risk_multiplier"] > 1
        and stress["depth_fraction"] <= 1
        and stress["alpha"] < 1,
        "STRESS",
    )


def _terms(
    frozen,
    *,
    development_ns,
    open_ns,
    revision,
    instrument,
    native,
    slot,
    stress,
    criteria,
    xperp=None,
):
    # No experiment ID, return, final corpus or later GitHub run ID exists yet.
    cfg = json.loads(CONFIG.read_bytes())
    windows = cfg["next_fast_windows"]
    try:
        product = products.slot(native)
    except (TypeError, ValueError) as exc:
        raise ValueError("S4_SCHEDULE_DESIGN") from exc
    _check(
        all(stamp(t) for t in (frozen, development_ns, open_ns))
        and frozen < development_ns < open_ns
        and open_ns % DAY == 0
        and re.fullmatch("[a-f0-9]{40}", revision)
        and type(slot) is int
        and slot in journal.SURFACES
        and instrument == product.instrument_id
        and len(windows) == 3
        and sorted(set(windows)) == windows
        and cfg["first_fast_windows"] == windows[:1]
        and set(criteria) == {"minimum_edge", "uncertainty", "comparison", "replication"}
        and all(pin(v) for v in criteria.values()),
        "DESIGN",
    )
    products.verify(product, xperp, open_ns, open_ns + DAY)
    validate_stress(stress)
    engine = cfg["engine"]
    end = open_ns + DAY
    return dict(
        **({"xperp": xperp} if xperp is not None else {}),
        schema=VERSION,
        authority="NONE",
        frozen_ns=frozen,
        development_ns=development_ns,
        revision=revision,
        slot=slot,
        instrument=instrument,
        native=native,
        open_ns=open_ns,
        end_ns=end,
        due=end // master.replies.NS + master.CRON,
        corpus_rule="PREVIOUS_UTC_DAY_FINAL_1M",
        split=[720, 360, 360],
        config=dg(cfg),
        reference=dg(engine["economic_evaluation_v1"]["strategy_params"]),
        costs=dg(engine["backtest"]),
        risk=dg(engine["risk"]),
        family=windows,
        selection=evaluation.TRAIN_SELECTION,
        stress=stress,
        funding_model=family.FUNDING_MODEL,
        criteria=criteria,
    )


def freeze(**terms):
    """Retain this pin externally before development and in the original calendar."""
    bridge.attribution._offline()
    lock = sealed(_terms(bridge._now().value, **terms))
    return sealed(read(lock, lock["sha256"]))


def _read(design, trusted):
    d = read(design, trusted)
    keys = (
        "development_ns",
        "open_ns",
        "revision",
        "instrument",
        "native",
        "slot",
        "stress",
        "criteria",
    )
    if "xperp" in d:
        keys += ("xperp",)
    _check(dg(d) == dg(_terms(d["frozen_ns"], **{k: d[k] for k in keys})), "RULES")
    return d


def _identity(path):
    return Path(normalize("NFC", str(path.resolve())).casefold())


@contextmanager
def offline_copy(receiver, learning):
    """Select existing private inputs without changing either global service root."""
    from scripts.ops import admit_scheduled_learning_v1 as intake

    bridge.attribution._offline()
    _check(
        intake._research_copy.get() is None
        and family._active.get() is None
        and not _identity(receiver).is_relative_to(_identity(learning))
        and not _identity(learning).is_relative_to(_identity(receiver)),
        "COPY_SCOPE",
    )
    for path in (receiver, learning):
        bridge.require_nonlive_write_paths_v1(path)
        bridge.reject_reserved_learning_target(path)
    token = intake._research_copy.set((receiver, learning))
    try:
        _copy(lambda: False)
        yield
    finally:
        intake._research_copy.reset(token)


def _guard(veto):
    bridge.attribution._offline()
    return _copy(veto)


def _copy(veto):
    from scripts.ops import admit_scheduled_learning_v1 as intake

    service = _identity(Path.home() / ".local/state/peak_trade")
    for path in intake._research_paths():
        _check(
            path.is_absolute()
            and path.resolve() == path
            and path.is_dir()
            and not _identity(path).is_relative_to(service)
            and not service.is_relative_to(_identity(path))
            and not (path / "PAUSE").exists()
            and not (path / "PAUSE").is_symlink(),
            "COPY_STOP",
        )
    _check(veto() is False, "VETO")
    return intake


def _signal(design, design_pin, proof):
    d = _read(design, design_pin)
    source = {k: proof[k] for k in ("evidence", "trusted", "calendar_pin", "baseline")}
    run, delivery = master.schedule(**source)
    data = read(source["evidence"], source["trusted"])
    plan = read(data["calendar"], source["calendar_pin"])
    now = bridge._now().value
    (term,) = [t for t in plan["terms"] if t["id"] == data["term"]]
    _check(
        plan["mandate"] == design_pin
        and term["due"] == d["due"]
        and d["frozen_ns"] <= plan["issued"] * master.replies.NS < d["development_ns"]
        and run.sha == d["revision"]
        and run.created * master.replies.NS <= now
        and data["observations"]["body"]["as_of"] * master.replies.NS <= now,
        "CALENDAR",
    )
    return run, delivery, data, d


def _receiver(intake):
    root = intake._research_paths()[0] / "receiver"
    db = journal.Journal(root)
    _check(db.db.is_file() and db.db.resolve() == db.db and db.db.stat().st_nlink == 1, "JOURNAL")
    return db


def _signal_receipt(run, data, design_pin, calendar_pin):
    return dict(
        schema=VERSION,
        run=run.identity(),
        attempt=run.attempt,
        design=design_pin,
        calendar=calendar_pin,
        term=data["term"],
        authority="NONE",
    )


def collect(
    design, *, design_pin, calendar, calendar_pin, baseline, term, get, veto, allow_pending=False
):
    """Read the repository-relative resources from an explicitly supplied evidence reader."""
    _guard(veto)
    d = _read(design, design_pin)
    plan = read(calendar, calendar_pin)
    _check(
        plan["mandate"] == design_pin
        and plan["baseline"] == baseline
        and get("branches/main")["commit"]["sha"] == d["revision"],
        "REVISION",
    )
    _guard(veto)
    day = datetime.fromtimestamp(d["due"], timezone.utc).date()
    path = f"actions/workflows/{journal.WORKFLOW_ID}/runs?event=schedule&branch=main&status=success&created={day}&per_page=100"
    page = get(path)
    listed = page["workflow_runs"]
    _check(
        len(listed) < 100 and page.get("total_count", len(listed)) == len(listed), "INCOMPLETE_LIST"
    )
    matching = []
    for row in listed:
        if row.get("head_sha") == d["revision"]:
            run = journal.Run.from_github(row, d["revision"])
            if d["due"] <= run.created < d["due"] + master.DAY - master.CRON:
                matching.append((run, row))
    if allow_pending and not matching:
        _guard(veto)
        return None
    _check(len(matching) == 1, "AMBIGUOUS_RUN")
    ((run, row),) = matching
    _guard(veto)
    fetched = get(f"actions/runs/{run.id}")
    _guard(veto)
    _check(get("branches/main")["commit"]["sha"] == run.sha, "REVISION")
    now = bridge._now().value // master.replies.NS
    source = dict(term=term, revision=run.sha, run=run.id, created=run.created, attempt=run.attempt)
    observations = sealed(dict(calendar=calendar_pin, as_of=now, sources=[source], receipts=[]))
    evidence = sealed(
        dict(
            listed=row,
            fetched=fetched,
            term=term,
            calendar=calendar,
            observations=observations,
            slots_paused=False,
            learning_paused=False,
            veto=False,
        )
    )
    proof = dict(
        evidence=evidence, trusted=evidence["sha256"], calendar_pin=calendar_pin, baseline=baseline
    )
    receipt = receive(design, design_pin=design_pin, proof=proof, veto=veto)
    return dict(proof=proof, receipt=receipt)


def receive(design, *, design_pin, proof, veto):
    """List/get receipts from 01a only. No polling, starts, testnet jobs or host changes."""
    intake = _guard(veto)
    run, _, data, _ = _signal(design, design_pin, proof)
    db = _receiver(intake)
    record = _signal_receipt(run, data, design_pin, proof["calendar_pin"])
    path = db.root / "s4-receipts" / f"{run.id}.json"
    _check(not path.is_symlink() and path.resolve() == path, "PATH")
    claim = bridge._safe(db.root, "s4-terms/" + dg([proof["calendar_pin"], data["term"]]) + ".json")
    previous = path if path.exists() else claim
    if previous.exists():
        record["received_ns"] = read_v1(previous)["received_ns"]
        _check(read_v1(previous) == record, "REBOUND")
    else:
        record["received_ns"] = bridge._now().value
    _check(
        run.created * master.replies.NS
        <= record["received_ns"]
        < (run.created + journal.RECEIVER_MAX_AGE_S) * master.replies.NS,
        "LATE",
    )
    _guard(veto)
    # A second ID for the same calendar term must never create another job.
    publish_v1(claim, record)
    _check(read_v1(claim) == record, "CLAIM")
    _guard(veto)
    db.enqueue(run, requested=sorted(journal.SURFACES))
    with db.transaction() as con:
        _check(
            con.execute("select first_attempt from runs where id=?", (run.id,)).fetchone()[0]
            == run.attempt,
            "ATTEMPT",
        )
    _guard(veto)
    publish_v1(path, record)
    _check(read_v1(path) == record and db.plan(run)["state"] == "NOT_REQUESTED", "RECEIPT")
    return sealed(record)


@contextmanager
def _case(row, design, design_pin, proof, veto, *, starting=False):
    intake = _guard(veto)
    run, delivery, data, d = _signal(design, design_pin, proof)
    slot = d["slot"]
    db = _receiver(intake)
    signal = _signal_receipt(run, data, design_pin, proof["calendar_pin"])
    path = db.root / "s4-receipts" / f"{run.id}.json"
    (entry,) = [
        r for r in delivery["body"]["rows"] if r["term"] == data["term"] and r["slot"] == slot
    ]
    (item,) = row["episodes"] if slot in (2, 5) else [row]
    decision = master.candidate._ns(item["decision_at"])
    bundle = data["bundle"]
    scope = dict(
        native=d["native"],
        instrument=d["instrument"],
        slot=slot,
        surface=journal.SURFACES[slot],
        git_sha=run.sha,
    )
    master.roles._roles(bundle, proof["bundle_pin"], run, scope, decision)
    _check(path.resolve() == path, "PATH")
    signal["received_ns"] = read_v1(path)["received_ns"]
    _check(
        read_v1(path) == signal
        and run.created * master.replies.NS
        <= signal["received_ns"]
        <= entry["receipt"]["known_ns"]
        <= decision
        and db.plan(run)["requested"] == sorted(journal.SURFACES)
        and entry["status"] == "OBSERVED"
        and entry["receipt"]["state"] == "RETURNED"
        and db.job(run, slot)["state"] == row["job_state"] == "RETURNED"
        and bundle["body"]["mode"] == "LEARNING"
        and run.created * master.replies.NS <= bundle["body"]["shared"]["body"]["known_ns"]
        and row["native"] == d["native"]
        and row["instrument"] == d["instrument"]
        and row["session"] == run.session(slot)
        and pin(item["review_key"])
        and family._active.get() is None,
        "ORIGIN",
    )
    work = intake._research_paths()[1] / run.session(slot) / item["review_key"] / "research"
    _check(work.resolve() == work and work.parent.is_dir(), "PATH")
    admission = bridge._safe(work.parent, "admitted.json")
    _check(admission.is_file() and pin(row["initial_selection"]), "ADMISSION")
    bound = read_v1(admission)["binding"]
    _check(
        bound["run"] == run.identity()
        and bound["slot"] == slot
        and all(
            bound[k] == row[k] for k in ("native", "instrument", "session", "initial_selection")
        )
        and bound["review_key"] == item["review_key"]
        and bound["measurement"]["decision_at"] == item["decision_at"],
        "ADMISSION_CHANGED",
    )
    origin = dict(
        schema=VERSION,
        signal=dg(signal),
        bundle=proof["bundle_pin"],
        obligation=entry["obligation"],
        receipt=entry["receipt"],
        session=row["session"],
        review_key=item["review_key"],
        selection=row["initial_selection"],
        authority="NONE",
    )
    _guard(veto)
    path = bridge._safe(work, "s4-schedule/origin.json")
    if path.exists():
        _check(read_v1(path) == origin, "ORIGIN_CHANGED")
    else:
        _check(
            starting and not (work / "jobs").exists() and not (work / "chain.json").exists(),
            "RETROACTIVE",
        )
        publish_v1(path, origin)

    def stopped():
        # The existing admission lease owns _scheduled_case during research.
        # The outer offline guard remains mandatory at entry and on return.
        _copy(veto)
        read(design, design_pin)
        return False

    token = family._active.set((work, design, design_pin, stopped))
    try:
        yield intake, run, slot, work
    finally:
        family._active.reset(token)


STOPPED_RESEARCH = ("RESEARCH_UNMEASURABLE", "RESEARCH_INVALID", "RESEARCH_UNRESOLVED")
_FAILURE = "s4-schedule/obstruction.json"
_ZERO = {
    "SCHEDULED_CORE_ZERO_VOLUME_EXECUTION_" + part
    for part in ("FULL", "TRAIN", "VALIDATION", "HOLDOUT")
}
_VOLUME = {"SCHEDULED_FAMILY_VOLUME" + suffix for suffix in ("", "_CANDLE", "_MISSING", "_UNITS")}


_EARLY_FUNDING = {"SCHEDULED_FAMILY_FUNDING_ANCHOR", "SCHEDULED_FAMILY_FUNDING_CALENDAR"}


def _disposition(detail, d):
    reason, source = detail["reason"], detail["source"]
    close, variant = detail["close_ns"], detail["variant"]
    _check(set(detail) == {"reason", "source", "close_ns", "variant", "request"}, "ISSUE_FIELDS")
    if reason in _ZERO | _VOLUME:
        _check(
            source == "ohlcv"
            and type(close) is int
            and close % MIN == 0
            and d["open_ns"] < close <= d["end_ns"],
            "ISSUE_CANDLE",
        )
    else:
        _check(close is None, "ISSUE_CLOCK")
    if reason in _ZERO or reason == "SCHEDULED_CORE_UNEXERCISED_STRESS":
        reference = json.loads(CONFIG.read_bytes())["engine"]["economic_evaluation_v1"][
            "strategy_params"
        ]
        _check(
            isinstance(variant, dict)
            and all(type(v) is int for v in variant.values())
            and variant in [reference, *(dict(reference, fast_window=v) for v in d["family"])]
            and (reason in _ZERO or source == "stress")
            and detail["request"] is None,
            "ISSUE_VARIANT",
        )
        return "RESEARCH_UNMEASURABLE"
    _check(variant is None, "ISSUE_SCOPE")
    if (
        reason == "SCHEDULED_FAMILY_FUNDING_SOURCE"
        and source == "funding"
        and detail["request"] is None
    ):
        return "RESEARCH_INVALID"
    if reason in _EARLY_FUNDING or reason in family.FUNDING_ERRORS.values():
        _check(source == "funding" and pin(detail["request"]), "ISSUE_FUNDING")
        return "RESEARCH_INVALID"
    if reason in _VOLUME and detail["request"] is None:
        return "RESEARCH_INVALID"
    if reason in ("RESEARCH_PAGE_UNAVAILABLE", "RESEARCH_PAGE_DEADLINE"):
        _check(
            source in ("ohlcv", "mark", "index", "funding") and pin(detail["request"]),
            "ISSUE_REQUEST",
        )
        return "EXPIRED"
    _check(
        reason == "RESEARCH_EFFECT_UNVERIFIED" and source == "worker" and detail["request"] is None,
        "ISSUE_CODE",
    )
    return "RESEARCH_UNRESOLVED"


def read_retries(work, design_pin, deadline):
    """Check all links, not just the current wakeup, on dispatch and cold read."""
    attempts = bridge._safe(work, "s4-schedule/retries")
    chain = []
    previous = None
    if attempts.exists():
        names = {p.name for p in attempts.iterdir()}
        count = len(names)
        _check(names == {f"{i}.json" for i in range(1, count + 1)}, "RETRY_GAP")
        for i in range(1, count + 1):
            attempt = read_v1(bridge._safe(attempts, f"{i}.json"))
            _check(
                type(deadline) is int
                and type(attempt["known_ns"]) is int
                and type(attempt["wake_ns"]) is int
                and type(attempt["attempt_no"]) is int
                and attempt["known_ns"] < attempt["wake_ns"] <= deadline
                and attempt["design"] == design_pin
                and attempt["deadline_ns"] == deadline
                and attempt["parent"] == dg(previous)
                and attempt["attempt_no"] == i
                and attempt["authority"] == "NONE"
                and attempt["status"] == "WAIT_RESEARCH_SOURCE"
                and attempt["reason"] == "RESEARCH_PAGE_UNAVAILABLE"
                and attempt["source"] in ("ohlcv", "mark", "index", "funding")
                and pin(attempt["request_pin"])
                and attempt["origin"] == dg(read_v1(bridge._safe(work, "s4-schedule/origin.json")))
                and attempt["wake_ns"] == min(attempt["known_ns"] + MIN, deadline)
                and (previous is None or previous["wake_ns"] <= attempt["known_ns"]),
                "RETRY_DRIFT",
            )
            previous = attempt
            chain.append(attempt)
    return chain


def _rejection(work, design):
    return family.rejection(
        read_v1(bridge._safe(work, family.REJECTED_FUNDING)),
        design,
        read_v1(bridge._safe(work, "s4-schedule/origin.json")),
    )


def _obstruction(work, design, trusted, detail, known, deadline):
    """Rebuild the case and original input pins without launching another experiment."""
    d = _read(design, trusted)
    status = _disposition(detail, d)
    origin = read_v1(bridge._safe(work, "s4-schedule/origin.json"))
    packet = read_v1(bridge._safe(work.parent, "admitted.json"))
    b = packet["binding"]
    _check(
        b["session"] == origin["session"] == work.parent.parent.name
        and b["review_key"] == origin["review_key"] == work.parent.name
        and b["initial_selection"] == origin["selection"]
        and all(b[k] == d[k] for k in ("native", "instrument", "slot"))
        and type(known) is int
        and known >= master.candidate._ns(b["known_at"])
        and (deadline is None or type(deadline) is int and deadline > d["end_ns"])
        and not bridge._safe(work, "s4-schedule/realization.json").exists(),
        "ISSUE_ORIGIN",
    )
    inputs = dict(origin=dg(origin), admission=dg(packet), design=trusted)
    chain = read_retries(work, trusted, deadline)
    if chain:
        _check(
            master.candidate._ns(b["known_at"]) <= chain[0]["known_ns"]
            and chain[-1]["wake_ns"] <= known,
            "RETRY_TIME",
        )
        inputs["retries"] = dict(
            count=len(chain),
            tail=dg(chain[-1]),
            request=chain[-1]["request_pin"],
            source=chain[-1]["source"],
        )
    rejected = bridge._safe(work, family.REJECTED_FUNDING).exists()
    _check(rejected == (detail["reason"] in family.FUNDING_ERRORS.values()), "ISSUE_REJECTION")
    if rejected:
        proof = _rejection(work, design)
        _check(
            proof["reason"] == detail["reason"]
            and proof["request"] == detail["request"]
            and proof["received_ns"] <= known
            and (not chain or chain[-1]["wake_ns"] <= proof["requested_ns"])
            and not bridge._safe(work, "market").exists()
            and not bridge._safe(work, "chain.json").exists()
            and not bridge._safe(
                work, "jobs/" + packet["learning_evidence"]["content_hash"] + ".json"
            ).exists(),
            "ISSUE_REJECTION",
        )
        inputs["rejection"] = proof
    elif status in ("RESEARCH_UNMEASURABLE", "RESEARCH_INVALID"):
        market = bridge._safe(work, "market")
        manifest = read_v1(bridge._safe(market, "source.json"))
        _check(
            manifest["venue"]["instId"] == d["native"]
            and manifest["run"] == b["run"]
            and master.candidate._ns(manifest["known"]) <= known
            and set(manifest["pages"]) | {"source.json"} == {f.name for f in market.iterdir()}
            and not bridge._safe(work, "chain.json").exists(),
            "ISSUE_INPUT",
        )
        for name, page in manifest["pages"].items():
            file = bridge._safe(market, name)
            _check(
                file.parent == market and sha256(file.read_bytes()).hexdigest() == page["sha256"],
                "ISSUE_PAGE",
            )
        inputs.update(market=dg(manifest))
        job_path = bridge._safe(
            work, "jobs/" + packet["learning_evidence"]["content_hash"] + ".json"
        )
        if detail["reason"] in _EARLY_FUNDING:
            reason, calendar = family.early_funding_issue(
                market, d["native"], d["open_ns"], d["end_ns"]
            )
            _check(
                not job_path.exists()
                and reason == detail["reason"]
                and d["funding_model"] == family.FUNDING_MODEL
                and calendar["manifest"] == detail["request"] == dg(manifest),
                "ISSUE_FUNDING",
            )
            inputs.update(calendar=calendar["reconciliation"])
        else:
            job = read_v1(job_path)
            _check(
                master.candidate._ns(manifest["known"])
                <= master.candidate._ns(job["started_utc"])
                <= known
                and job["family_design"] == trusted
                and job["code_sha"] == d["revision"]
                and job["research_config"] == d["config"]
                and pin(job["input_digest"]),
                "ISSUE_INPUT",
            )
            inputs.update(job=dg(job), measurement=job["input_digest"])
    if status == "EXPIRED":
        _check(
            deadline is not None
            and known >= deadline
            and not bridge._safe(work, "market").exists(),
            "ISSUE_EXPIRY",
        )
    return dict(
        schema="scheduled_research_obstruction.v1",
        status=status,
        detail=detail,
        native=d["native"],
        instrument=d["instrument"],
        slot=d["slot"],
        surface=b["surface"],
        open_ns=d["open_ns"],
        session=b["session"],
        case=b["review_key"],
        selection=origin["selection"],
        known_ns=known,
        deadline_ns=deadline,
        inputs=inputs,
        authority="NONE",
    )


def read_obstruction(work, design, trusted):
    _check(read_v1(bridge._safe(work, "s4-schedule/design.json")) == design, "ISSUE_DESIGN")
    item = read_v1(bridge._safe(work, _FAILURE))
    _check(
        item
        == _obstruction(
            work, design, trusted, item["detail"], item["known_ns"], item["deadline_ns"]
        ),
        "ISSUE_CHANGED",
    )
    return item


def _blocked(item):
    return dict(
        source=item["detail"]["source"],
        status=item["status"],
        reason=item["detail"]["reason"],
        obstruction=dg(item),
        deadline_ns=item["deadline_ns"],
        known_ns=item["known_ns"],
    )


def _attempt(intake, run, slot, row, work, design, design_pin, veto):
    from scripts.ops import scheduled_learning_research_v1 as worker

    path = bridge._safe(work, _FAILURE)
    deadline = family._deadline.get()
    if path.exists():
        item = read_obstruction(work, design, design_pin)
        _check(item["deadline_ns"] == deadline, "ISSUE_REBIND")
        return _blocked(item)
    attempts = bridge._safe(work, "s4-schedule/retries")
    chain = read_retries(work, design_pin, deadline)
    count = len(chain)
    previous = chain[-1] if chain else None
    if previous is not None and bridge._now().value < previous["wake_ns"]:
        return dict(previous, retry_pin=dg(previous))
    rejected = bridge._safe(work, family.REJECTED_FUNDING)
    try:
        if rejected.exists():
            proof = _rejection(work, design)
            raise family.StudyIssue(proof["reason"], "funding", request=proof["request"])
        if (
            previous is not None
            and bridge._now().value >= deadline
            and not bridge._safe(work, "market").exists()
        ):
            raise family.StudyIssue(
                "RESEARCH_PAGE_DEADLINE", previous["source"], request=previous["request_pin"]
            )
        (result,) = intake._slot(run, slot, row, research=True)
    except family.StudyIssue as exc:
        detail = exc.detail
    else:
        if result["status"] != "BLOCKED":
            return result
        # A string (even a familiar identifier) is never proof of a particular cause.
        detail = family.StudyIssue("RESEARCH_EFFECT_UNVERIFIED", "worker").detail
    _guard(veto)
    known = master.candidate._ns(worker.scheduled.now())
    status = _disposition(detail, design["body"])
    if status == "EXPIRED" and deadline is not None and known < deadline:
        _check(not bridge._safe(work, "market").exists(), "ISSUE_ARCHIVED")
        attempt = dict(
            parent=dg(previous),
            attempt_no=count + 1,
            design=design_pin,
            authority="NONE",
            origin=dg(read_v1(bridge._safe(work, "s4-schedule/origin.json"))),
            status="WAIT_RESEARCH_SOURCE",
            reason=detail["reason"],
            source=detail["source"],
            request_pin=detail["request"],
            known_ns=known,
            deadline_ns=deadline,
            wake_ns=min(known + MIN, deadline),
        )
        publish_v1(bridge._safe(attempts, f"{count + 1}.json"), attempt)
        return dict(attempt, retry_pin=dg(attempt))
    item = _obstruction(work, design, design_pin, detail, known, deadline)
    _guard(veto)
    publish_v1(bridge._safe(work, "s4-schedule/design.json"), design)
    publish_v1(path, item)
    return _blocked(read_obstruction(work, design, design_pin))


def research(row, *, design, design_pin, proof, veto):
    """The existing admission owner supplies the learning evidence and all native inputs."""
    with _case(row, design, design_pin, proof, veto, starting=True) as (intake, run, slot, work):
        result = _attempt(intake, run, slot, row, work, design, design_pin, veto)
        if result["status"] != "RESEARCH_VERIFIED":
            return result
        _guard(veto)
        chain = read_v1(work / "chain.json")
        result = resolve(work, chain, design, design_pin)
        folder = work / "s4-schedule"
        _guard(veto)
        publish_v1(bridge._safe(folder, "design.json"), design)
        publish_v1(bridge._safe(folder, "realization.json"), result)
        return result


def resolve(work, chain, design, design_pin):
    """Seal the realized corpus and all outcomes, including a rejected primary."""
    d = _read(design, design_pin)
    key = chain["learning_digest"]
    job = read_v1(work / "jobs" / (key + ".json"))
    done = read_v1(work / "completed" / (key + ".json"))
    panel = chain["research_panel"]
    trials = panel["trials"]
    reference = json.loads(CONFIG.read_bytes())["engine"]["economic_evaluation_v1"][
        "strategy_params"
    ]
    _check(
        dg(read_v1(bridge._safe(work, "chain.json"))) == dg(chain)
        and job["family_design"] == done["family_design"] == design_pin
        and job["code_sha"] == d["revision"]
        and job["research_config"] == d["config"]
        and job["source"] == done["source"] == chain["source"]
        and chain["source"]["slot"] == d["slot"]
        and sorted(t["holdout"]["parameters"]["fast_window"] for t in trials) == d["family"]
        and all(
            t["holdout"]["parameters"]["slow_window"] == reference["slow_window"] for t in trials
        )
        and all(t["shadow_question"]["instrument"] == d["instrument"] for t in trials)
        and all(
            t["holdout"]["observations"] == 360
            and master.candidate._ns(t["holdout"]["start"]) == d["end_ns"] - 359 * MIN
            and master.candidate._ns(t["holdout"]["end"]) == d["end_ns"]
            for t in trials
        ),
        "REALIZATION",
    )

    def rank(t):
        value = t["supplemental"]["observations"]["split_metrics"]["train"]["sharpe"]
        return evaluation.training_key(value, t["holdout"]["parameters"])

    primary = min(trials, key=rank)
    identity = primary["supplemental"]["experiment_identity"]
    verdict = master.candidate.decisions.trial_decision(chain, primary, d["instrument"])
    criteria = dict(
        d["criteria"],
        corpus=identity["dataset_digest"],
        reference=d["reference"],
        costs=identity["cost_model_digest"],
        risk=identity["risk_policy_digest"],
    )
    origin = read_v1(bridge._safe(work, "s4-schedule/origin.json"))
    _check(
        origin["session"] == chain["source"]["session"]
        and origin["review_key"] == chain["source"]["review_key"],
        "ORIGIN",
    )
    return sealed(
        dict(
            schema=VERSION,
            design=design_pin,
            origin=dg(origin),
            source=chain["source"],
            learning=key,
            chain=dg(chain),
            job=dg(job),
            completion=dg(done),
            criteria=criteria,
            experiment=primary["experiment_id"],
            decision=verdict,
            authority="NONE",
            productive_apply_authorized=False,
        )
    )


def _replies(work, chain, delivery):
    """Use the first proven availability bound, never a search planning clock."""
    ns = master.candidate._ns
    packet = read_v1(work.parent / "admitted.json")
    b = packet["binding"]
    key = chain["learning_digest"]
    (parent,) = [
        r
        for r in delivery["body"]["rows"]
        if r["slot"] == b["slot"] and r["receipt"] and r["receipt"]["session"] == b["session"]
    ]
    q = dict(
        obligation=parent["obligation"],
        kind="RESEARCH",
        origin=key,
        session=b["session"],
        native=b["native"],
        selection=b["initial_selection"],
        ttl_s=None,
        start_ns=ns(b["measurement"]["decision_at"]),
        end_ns=ns(b["observed_at"]),
        known_ns=ns(b["known_at"]),
    )
    question = master.replies.question_id(q)
    folder = work / "offline-ddo-research" / key
    receipt = chain["evaluation"]["receipt_id"]
    decision = folder / "follow-up-decisions" / (receipt + ".json")
    grant = read_v1(decision)
    plan = read_v1(folder / "spread-plan.json")
    quote = read_v1(folder / "observation.json")
    ret = read_v1(folder / "spread-return.json")
    result = read_v1(folder / "result.json")
    first, nxt, follow = [m["artifact_id"] for m in chain["measurements"]]
    _check(
        chain["source"]["admission"] == dg(packet)
        and grant["prior_artifact_ids"] == [first, nxt]
        and grant["request_digest"] == dg(read_v1(folder / "request.json"))
        and grant["action"] == "SEARCH_ONCE"
        and grant["authority"] == "NONE"
        and result["follow_up"]["decision"] == grant
        and result["follow_up"]["artifact_id"] == follow
        and grant["evaluation"] == chain["evaluation"]
        and plan["artifact"] == nxt
        and plan["decision_digest"] == dg(grant)
        and quote["plan"] == plan
        and ret["proof_digest"] == dg(quote)
        and ret["received"] == quote["received"]
        and ret == chain["spread_return"],
        "TRACE",
    )
    registered = ns(plan["registered"])
    end = ns(read_v1(work / "completion-clock.json")["end"])

    def packet_path(artifact):
        _check(pin(artifact), "ARTIFACT")
        return folder / "native-archive" / (artifact + ".json")

    inputs = [
        (work.parent / "admitted.json", q["known_ns"]),
        (folder / "request.json", registered),
        (packet_path(first), registered),
        (packet_path(nxt), registered),
        (decision, registered),
        (folder / "spread-plan.json", registered),
        (folder / "observation.json", ns(quote["received"])),
        (folder / "spread-return.json", end),
        (packet_path(follow), end),
        (work / "chain.json", end),
    ]
    trace = []
    for (stage, _, _), (path, known) in zip(master.replies.RESEARCH, inputs, strict=True):
        _check(path.resolve() == path, "PATH")
        h = sha256(path.read_bytes()).hexdigest()
        if stage in master.replies.PACKETS:
            _check(h == path.stem, "PACKET")
        trace.append(
            dict(question=question, origin=key, stage=stage, known_ns=known, proof=h, readable=True)
        )
    plan = sealed(dict(delivery=delivery["sha256"], questions=[q]))
    observations = sealed(dict(plan=plan["sha256"], answers=trace))
    answers = master.replies.review(
        delivery,
        plan,
        observations,
        delivery_pin=delivery["sha256"],
        questions_pin=plan["sha256"],
        observations_pin=observations["sha256"],
    )
    _check(answers["body"]["cases"][question]["disposition"] == "CHAIN_READ", "READ")
    return question, plan, observations, answers


def readback(row, *, design, design_pin, proof, veto):
    """Supply facts for the independent review. This function cannot issue that approval."""
    with _case(row, design, design_pin, proof, veto) as (_, run, slot, work):
        _, delivery, data, _ = _signal(design, design_pin, proof)
        chain = read_v1(work / "chain.json")
        result = resolve(work, chain, design, design_pin)
        _check(read_v1(work / "s4-schedule/realization.json") == result, "RESULT")
        question, plan, observations, answers = _replies(work, chain, delivery)
        evidence = sealed(dict(data, questions=plan, answers=observations))
        _guard(veto)
        return dict(
            realization=result,
            question=question,
            answers=answers,
            proof=dict(proof, evidence=evidence, trusted=evidence["sha256"]),
        )


def drive(row, ticket, *, wait=None):
    """Continue precisely the same question through the protected 09a/09b owner."""
    reg = ticket["registration"]
    design = reg["design"]
    reviewed = readback(
        row,
        design=design,
        design_pin=reg["design_pin"],
        proof=ticket["proof"],
        veto=ticket["handoff"].veto,
    )
    _check(
        reviewed["proof"] == ticket["proof"] and reviewed["answers"] == reg["answers"], "ANSWERS"
    )
    with _case(row, design, reg["design_pin"], ticket["proof"], ticket["handoff"].veto) as (
        intake,
        run,
        slot,
        work,
    ):
        guarded = replace(ticket["handoff"], veto=family._active.get()[3])
        return intake.drive_offline_candidate(
            run, slot, row, dict(ticket, handoff=guarded), wait=wait
        )
