"""I08. Read existing admissions, never grant new ones. Private offline receipts only."""

from collections import Counter
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal as D, Context, localcontext
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from src.experiments import double_play_offline_cycle_v1 as journal
from src.experiments import double_play_memory_report_v1 as memory
from src.experiments import double_play_feedback_v1 as feedback
from src.experiments import double_play_reality_gap_v1 as gap_owner
from src.experiments import scheduled_economics_study_v1 as economics
from src.experiments.double_play_comparison_lock_v1 import pin, read, stamp
from src.experiments.double_play_offline_cycle_v1 import digest, sealed
from src.experiments.scheduled_core_learning_v1 import _utc
from src.experiments.offline_learning_permissions_v1 import reject_permission_claims
from src.learning.deterministic_decision_outcome_v0.learning_outcome_evidence_ingest_v1 import (
    compute_evaluation_bundle_fingerprint_v1,
    derive_learning_state_record_id_v1,
)
from src.meta.learning_loop.learning_output_v1 import reject_reserved_learning_target

VERSION = "double_play_learning_intake.v1"
BLOCKED = "BLOCKED_PENDING_INDEPENDENT_18_21"
SLOTS = {1: "SHADOW", 2: "PAPER_EXCHANGE", 4: "SHADOW", 5: "PAPER_EXCHANGE"}


def require(ok, reason):
    if not ok:
        raise ValueError("INTAKE_" + reason)


def regular(packet, observation, sample, chain, done):
    """Existing DDO export and OPT consumer. The optional study is not an admission gate."""
    b = packet["binding"]
    slot = b["slot"]
    e = packet["learning_evidence"]
    opt = packet["optimization_admission"]
    parent = e["content_hash"]
    p = e["outcome_evidence_provenance"]
    scope = sample["scope"]
    require(
        isinstance(b["session"], str) and re.fullmatch(r"scheduled-[0-9]+-s[1245]", b["session"]),
        "SESSION",
    )
    run = json.loads(b["run"])
    require(
        type(slot) is int
        and slot in SLOTS
        and isinstance(run, list)
        and len(run) == 8
        and type(run[5]) is int
        and run[5] == int(b["session"].split("-")[1])
        and pin(e["content_hash"])
        and pin(b["source_digest"])
        and pin(b["provenance"])
        and type(opt["state_version"]) is type(e["state_version"]) is int,
        "IDENTITY",
    )
    require(
        type(slot) is int
        and slot in SLOTS
        and b["surface"] == SLOTS[slot]
        and re.fullmatch(rf"scheduled-[0-9]+-s{slot}", b["session"])
        and packet["schema"] == "scheduled_offline_learning.v1"
        and b["authority"] == packet["authority"] == observation["authority"] == "NONE"
        and pin(b["review_key"])
        and pin(parent)
        and sample["case"] == b["session"] + "/" + b["review_key"]
        and observation["binding"] == b
        and observation["admission"] == digest(packet)
        and all(scope[k] == b[k] for k in ("slot", "surface", "instrument", "native"))
        and p["instrument_id"] == b["instrument"]
        and p["venue_native_id"] == b["native"]
        and p["decision_event_ref"]
        == e["decision_event_ref"]
        == b["decision"]
        == sample["decision"]
        and p["lineage_digest"] == b["source_digest"] == sample["source"]
        and p["provenance_digest"] == b["provenance"]
        and p["evaluation_horizon"] == scope["horizon"]
        and p["outcome_scalar_kind"]
        == ("LOG_RETURN" if slot in (1, 4) else "NET_PNL_QUOTE_CURRENCY"),
        "ORIGINAL",
    )
    require(
        opt["status"] == "ACCEPTED_OFFLINE_RESEARCH_INPUT"
        and opt["source_learning_state_record_ref"] == e["source_learning_state_record_ref"]
        and opt["state_scope_id"] == e["state_scope_id"]
        and opt["state_version"] == e["state_version"] == 1
        and opt["external_effect_authorized"] is False
        and opt["promotion_authority"] == opt["optimization_productive_authority"] == "NONE"
        and parent
        == opt["learning_evidence_digest"]
        == observation["learning_digest"]
        == sample["learning_digest"]
        == chain["learning_digest"]
        == done["learning_digest"]
        and chain["source"] == done["source"]
        and chain["source"]["admission"] == digest(packet)
        and chain["source"]["session"] == b["session"]
        and chain["source"]["review_key"] == b["review_key"]
        and chain["decision_event_ref"] == b["decision"]
        and chain["authority"] == done["authority"] == "NONE"
        and chain["status"] == done["status"] == "MECHANISM_PASS"
        and chain["productive_apply_authorized"] is False,
        "OPT",
    )
    require(
        _utc(sample["decision_at"])
        == _utc(b["measurement"]["decision_at"])
        == _utc(p["decision_timestamp_utc"])
        < _utc(b["observed_at"])
        == _utc(p["evaluation_timestamp_utc"])
        <= _utc(b["known_at"])
        == _utc(sample["known_at"])
        <= _utc(done["started_utc"])
        <= _utc(done["completed_utc"]),
        "TIME",
    )
    outcome = observation["outcome"]
    if slot in (1, 4):
        require(
            outcome["kind"] == "SHADOW_COUNTERFACTUAL"
            and outcome["n_bars"] == 2
            and type(outcome["log_return"]) in (int, float)
            and D(str(outcome["log_return"])).is_finite()
            and b["measurement"]["bars"] == 2
            and b["measurement"]["family"] == "MARK_PRICE"
            and b["measurement"]["basis"] == "O4_BAR_CLOSE_FINALIZED"
            and b["measurement"]["interval"] == "PT1H"
            and p["fill_source_type"] == "NO_FILL"
            and b["measurement"]["decision_ref"] == b["decision"]
            and _utc(outcome["horizon_end"]) == _utc(b["measurement"]["measurement_end"])
            and _utc(outcome["horizon_start"]) == _utc(b["measurement"]["measurement_start"])
            and _utc(sample["decision_at"])
            <= _utc(outcome["horizon_start"])
            < _utc(outcome["horizon_end"])
            <= _utc(b["observed_at"])
            and _utc(outcome["horizon_end"]) - _utc(outcome["horizon_start"]) == timedelta(hours=2),
            "O4",
        )
    else:
        require(
            outcome["kind"] == "PAPER_SIMULATED_POSITION_OUTCOME"
            and p["fill_source_type"] == "SIMULATED"
            and b["measurement"]["opening_decision"] == b["decision"]
            and outcome["currency"] == scope["currency"] == b["measurement"]["currency"]
            and D(outcome["simulated_net_pnl"]).is_finite(),
            "PAPER",
        )
    return dict(
        parent=parent,
        binding=b,
        admission=digest(packet),
        state=e["source_learning_state_record_ref"],
        provenance=p,
        optimization=opt,
        observation=digest(observation),
        outcome=outcome,
        scope=scope,
        chain=digest(chain),
        completion=digest(done),
        completed=done["completed_utc"],
        role="REGULAR_A",
        training_allowed=False,
    )


def admission(packet, observation, sample, chain, done, *, trusted):
    """Single receipt for a verified native admission of any slot, independent of B."""
    require(trusted == digest([packet, observation, sample, chain, done]), "ADMISSION_PIN")
    case = regular(packet, observation, sample, chain, done)
    key = case["parent"]
    record = dict(kind="REGULAR_A", key=key, parent=case["admission"], value=case)
    return pack({digest(["REGULAR_A", key]): record})


def supplement(case, observation, sample, projection):
    """Keep the original A case even when B is unavailable or the study is ineligible."""
    require(
        digest(observation) == case["observation"]
        and sample["learning_digest"] == case["parent"]
        and sample["scope"] == case["scope"],
        "PAIR",
    )
    if projection is None:
        return dict(status="NO_B_SOURCE", study=None, parent=case["parent"])
    packet = projection["packet"]
    b = case["binding"]
    i = packet["identity"]
    require(
        digest(packet) == projection["content_digest"]
        and packet["authority"] == "NONE"
        and packet["scope"] == "OFFLINE_SOURCE_ONLY"
        and packet["revision"] == json.loads(b["run"])[6]
        and all(b[k] == i[k] for k in ("slot", "session", "run", "surface"))
        and all(b[k] == packet[k] for k in ("instrument", "native", "initial_selection")),
        "B_SOURCE",
    )
    # Validate economic observations independently even for a historical recovery.
    if b["slot"] in (2, 5):
        original = economics._paper(b, case["outcome"], packet["source"])
    else:
        original = economics._shadow(b, case["outcome"], packet["source"], sample["value"])
    eligible = case["scope"]["git_sha"] == packet["revision"]
    return dict(
        status="MATCHED" if eligible else "STUDY_REVISION_MISMATCH",
        parent=case["parent"],
        original=original,
        revision=packet["revision"],
        projection=projection["content_digest"],
        study=economics.observation(observation, sample, packet) if eligible else None,
    )


def cash(link, episode, before, after, unit):
    """Keep price PnL and the accounting delta separate. Never charge embedded slip twice."""
    with localcontext(Context()):
        entry, exit_fill = episode["fills"]
        quantity = D(link["old"])
        require(
            quantity == D(before["target"])
            and quantity != 0
            and unit > 0
            and link["episode"] == before["episode_after"] == episode["episode"]
            and before["fill"] == entry["fill_id"]
            and after["fill"] == exit_fill["fill_id"] == link["fill"]
            and before["decision"] == entry["decision_id"]
            and after["decision"] == exit_fill["decision_id"] == link["decision"]
            and D(entry["episode_contracts"]) == abs(quantity) == D(exit_fill["episode_contracts"]),
            "FILLS",
        )
        gross = quantity * unit * (D(after["price"]) - D(before["price"]))
        realized = D(after["gross_total"]) - D(before["gross_total"])
        funding = D(episode["funding_signed"])
        fees = D(entry["fee"]) + D(exit_fill["fee"])
        slip = D(episode["slippage_in_fill"])
        net = realized + funding - fees
        costs = episode["costs"]
        require(
            gross == D(link["old_gross"])
            and realized == D(episode["realized"])
            and D(exit_fill["fee"]) == D(link["fee_close"])
            and fees == D(episode["fees"]) == D(link["old_fees"]) == D(costs["fees_quote"])
            and funding == D(costs["funding_signed_quote"])
            and slip == D(costs["slippage_in_fill_quote"])
            and min(fees, slip) >= 0
            and net == D(episode["net"]) == D(link["old_net"])
            and D(costs["turnover_quote"]) == D(entry["notional"]) + D(exit_fill["notional"]),
            "CASH",
        )
        return dict(
            episode=link["episode"],
            currency=episode["currency"],
            fill=link["fill"],
            price_gross=str(gross),
            accounting_realized=str(realized),
            difference=str(realized - gross),
            fees=str(fees),
            embedded_slippage=str(slip),
            funding_signed=str(funding),
            net=str(net),
            costs=costs,
            source=digest(episode),
        )


def decision_return(parent, link, ref, gap, back, check):
    """Match the same decision and unit, never use a spread rejection as a return."""
    g = read(gap, gap["sha256"])
    f = read(back, check["source"])
    require(
        parent == g["parent"] == f["original"] == check["original"] == link["research"]["parent"]
        and link["decision"]
        == g["decision"]
        == f["decision"]
        == check["decision"]
        == ref["closing_decision"]
        and g["public_quote"] == f["quote"]
        and f["case"] == gap["sha256"]
        and g["case"] == f["gvef_source"]
        and f["B"]["chain"] == ref["chain"]
        and ref["episode"] == link["episode"]
        and ref["entry"] == link["research"]["entry"],
        "LINEAGE",
    )
    paper = g["paper"]
    quote = g["public_quote"]
    search = f["B"]
    event = search["event"]
    prior = ref["measurements"]
    require(
        search["next_trial"] == prior[-1]
        and quote["experiment"] == prior[-2]
        and search["authority"] == "NONE"
        and search["new_market_samples"] == 0
        and quote["automatic_cost_update"] is False
        and quote["execution"] == "NO_FILL"
        and quote["source"] == ref["follow_up"]["spread"]
        and feedback.assess_refusal(event, event["sha256"], quote, prior[-1])
        == search["assessment"],
        "SEARCH",
    )
    require(
        check["status"] == f["status"] == paper["status"]
        and check["net"] == paper["observed"]
        and check["estimate"] == paper["expected"]
        and (check["absolute_error"] is None)
        == (paper["expected"] is None or paper["observed"] is None)
        and (paper["delta"] is None) == (check["absolute_error"] is None),
        "MEASUREMENT",
    )
    if check["absolute_error"] is not None:
        require(
            gap_owner.signed(D(paper["expected"]), D(paper["observed"])) == paper["delta"]
            and journal.error(paper["expected"], paper["observed"]) == check["absolute_error"],
            "DELTA",
        )
    return dict(
        decision=link["decision"],
        paper=paper,
        quote=quote,
        search=event,
        assessment=search["assessment"],
        next_trial=prior[-1],
        score=check,
        origin=ref["origin"],
        chain=ref["chain"],
        request=ref["request"],
        result=ref["result"],
        core=ref["core"],
        verdict=ref["verdict"],
        loop_feedback=back["sha256"],
    )


def inventory(deliveries, history, gaps, returns, preflight, pairs):
    """One deterministic record per owner and original identity, independent of delivery order."""
    rows = {}

    def add(kind, key, parent, value):
        require(pin(key) and pin(parent), "ID")
        identity = digest([kind, key])
        require(identity not in rows, "DUPLICATE")
        rows[identity] = dict(kind=kind, key=key, parent=parent, value=value)

    require(
        deliveries["authority"]
        == history["authority"]
        == gaps["authority"]
        == returns["authority"]
        == preflight["authority"]
        == "NONE"
        and deliveries["learning_path"] == "A"
        and deliveries["training_allowed"] is False
        and preflight["status"] == BLOCKED
        and preflight["jobs_started"] == 0
        and returns["independent_improvement"] is None
        and preflight["feedback"] == digest(returns)
        and returns["source"]["gaps"] == digest(gaps)
        and gaps["source"]["review_source"]["memory"] == digest(history)
        and returns["training_allowed"] is preflight["training_allowed"] is False,
        "SCOPE",
    )
    sessions = {}
    for key, item in deliveries["diagnostics"].items():
        name = item["session"]
        require(
            re.fullmatch("scheduled-[0-9]+-s[1245]", name)
            and name not in sessions
            and item["measurement"] is None
            and item["reason"],
            "DELIVERY",
        )
        sessions[name] = key
        add("DELIVERY_A", key, item["source"], item)
    require({int(s[-1]) for s in sessions} == set(SLOTS), "SLOTS")
    trials = {}
    decisions = {}
    failures = {}
    inputs = {}

    def receipt(item):
        event = item["event"]
        ref, fresh = feedback.receive(
            inputs,
            event,
            trusted=item["receipt"]["digest"],
            binding=event["binding"],
            cutoff=returns["archive_cutoff"],
        )
        require(fresh and ref == item["receipt"], "RECEIPT")
        add("FEEDBACK", ref["key"], ref["digest"], item)

    for s in returns["sessions"]:
        for row in s["context"]:
            receipt(row["risk"])
            receipt(row["portfolio"])
        for entry in s["cases"]:
            for item in entry["body"]["receipts"]:
                receipt(item)
    require(
        len(inputs) == preflight["receipts"] == returns["reconciliation"]["unique_inputs"],
        "COVERAGE",
    )
    for parent, pair in pairs.items():
        ref = history["cases"][parent]
        original = pair["regular"]
        b = original["binding"]
        require(
            parent == original["parent"] == pair["economic"]["parent"]
            and ref["entry"] == b["decision"]
            and ref["case"] == b["review_key"]
            and ref["chain"] == original["chain"]
            and b["session"] == ref["session"]
            and ref["episode"] == b["measurement"]["episode"] == pair["cash"]["episode"]
            and ref["closing_decision"] == pair["return"]["decision"]
            and D(pair["cash"]["net"]) == D(original["outcome"]["simulated_net_pnl"])
            and pair["cash"]["currency"] == original["outcome"]["currency"]
            and original["role"] == "REGULAR_A"
            and original["training_allowed"] is False,
            "PAIR",
        )
        ident = (ref["session"], ref["closing_decision"], ref["episode"])
        require(ident not in decisions, "REUSE")
        decisions[ident] = parent
        add("REGULAR_A", parent, sessions[b["session"]], original)
        add(
            "ORIGINAL_B",
            original["binding"]["source_digest"],
            parent,
            dict(projection=pair["economic"], cash=pair["cash"]),
        )
        add("GAP_REVIEW", pair["return"]["quote"]["source"]["gap_id"], parent, pair["return"])
        for measurement in [ref["core"], *ref["measurements"]]:
            eid = measurement["experiment_id"]
            require(eid not in trials, "EXPERIMENT_REUSE")
            trials[eid] = parent
        for fid in pair["return"]["quote"]["source"]["failure_ids"]:
            require(fid not in failures, "FAILURE_REUSE")
            failures[fid] = pair["return"]["quote"]["experiment"]["experiment_id"]
    require(
        pairs.keys() == history["cases"].keys()
        and len(pairs) == preflight["originals"]
        and trials.keys() == history["historical_trials"].keys()
        and failures.keys() == history["failures"].keys(),
        "INVENTORY",
    )
    registrations = {}
    for view in history["diagnostic_input"]:
        for role in ("baseline", "candidate"):
            eid = view[role]
            item = history["registrations"][eid]
            require(
                item["record"]["experiment_id"] == eid
                and item["status"] == "PLANNED_ONLY"
                and item["review_ref"] == view["review"]
                and item["role"] == role
                and item["session"] == view["session"]
                and eid not in trials,
                "PLANNED",
            )
            add("PLAN_ONLY", eid, history["plan_id"], item)
            registrations[view["session"]] = view["review"]
    require(len(registrations) * 2 == len(history["registrations"]), "PLANS")
    for eid, item in history["historical_trials"].items():
        require(item["record"]["experiment_id"] == eid, "TRIAL")
        add("EXPERIMENT", eid, trials[eid], item)
    for fid, item in history["failures"].items():
        require(
            item["experiment_id"] == failures[fid] and item["failure_record_id"] == fid, "FAILURE"
        )
        add("FAILURE", fid, failures[fid], item)
    for key, item in history["events"].items():
        parent = item["parent"]
        if parent not in trials:
            evidence = item["evidence"]
            require(registrations[evidence["session"]] == parent, "REVIEW")
            parent = decisions[(evidence["session"], evidence["decision"], evidence["episode"])]
        add("PROCESS_EVENT", key, parent, item)
    return pack(rows)


def pack(rows):
    return sealed(
        dict(
            schema=VERSION,
            rows=rows,
            authority="NONE",
            training_allowed=False,
            jobs_started=0,
            status=BLOCKED,
            productive_apply_authorized=False,
        )
    )


def _offline(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in (
                "training_allowed",
                "productive_apply_authorized",
                "automatic_cost_update",
                "trainable",
                "automatic_retest",
                "external_effect_authorized",
            ):
                require(item is False, "AUTHORITY")
            if key in ("authority", "optimization_productive_authority"):
                require(item == "NONE", "AUTHORITY")
            if isinstance(item, (dict, list)):
                _offline(item)
    elif isinstance(value, list):
        for item in value:
            _offline(item)


def _verify_lineage(rows):
    """Check links again on receipt and restart, even for newly sealed inventories."""

    def value(kind, key):
        row = rows.get(digest([kind, key]))
        require(row is not None, "MISSING_PARENT")
        return row["value"]

    reviews = {
        (r["value"]["session"], r["value"]["review_ref"])
        for r in rows.values()
        if r["kind"] == "PLAN_ONLY"
    }
    for row in rows.values():
        kind, key, parent, item = (row[k] for k in ("kind", "key", "parent", "value"))
        if kind == "DELIVERY_A":
            require(parent == item["source"] and item["measurement"] is None, "DELIVERY_PARENT")
        elif kind == "FEEDBACK":
            ref = item["receipt"]
            event = item["event"]
            binding = event["binding"]
            require(
                key == ref["key"] == digest([binding["source"], binding["purpose"]])
                and parent == ref["digest"] == digest(event)
                and ref["recipient"] == binding["recipient"],
                "FEEDBACK_PARENT",
            )
        elif kind == "PROCESS_EVENT":
            require(key == digest({k: item[k] for k in ("parent", "source", "gate")}), "EVENT_KEY")
            if parent == item["parent"]:
                value("EXPERIMENT", parent)
            else:
                binding = value("REGULAR_A", parent)["binding"]
                evidence = item["evidence"]
                require(
                    (binding["session"], item["parent"]) in reviews
                    and evidence["session"] == binding["session"]
                    and evidence["decision"] == binding["measurement"]["closing_decision"]
                    and evidence["episode"] == binding["measurement"]["episode"],
                    "EVENT_PARENT",
                )
        elif kind == "REGULAR_A":
            opt = item["optimization"]
            binding = item["binding"]
            require(
                key == item["parent"] == opt["learning_evidence_digest"]
                and item["state"] == opt["source_learning_state_record_ref"]
                and binding["decision"] == item["provenance"]["decision_event_ref"]
                and item["role"] == kind
                and item["training_allowed"] is False
                and opt["status"] == "ACCEPTED_OFFLINE_RESEARCH_INPUT",
                "LEARNING_PARENT",
            )
            if "ddo" in item:
                delivery = value("DELIVERY_A", parent)
                ddo = item["ddo"]
                require(
                    delivery["session"] == binding["session"]
                    and len(ddo["records"]) == 5
                    and ddo["records"][0]["id"] == ddo["decision"] == binding["decision"]
                    and ddo["records"][-1]["id"] == item["state"],
                    "DDO_PARENT",
                )
                _, outcome, attribution, counterfactual, _ = ddo["records"]
                fingerprint = compute_evaluation_bundle_fingerprint_v1(
                    outcome_content_hash=outcome["content"],
                    attribution_content_hash=attribution["content"],
                    counterfactual_content_hash=counterfactual["content"],
                )
                require(
                    fingerprint == ddo["fingerprint"]
                    and item["state"]
                    == derive_learning_state_record_id_v1(
                        state_scope_id=opt["state_scope_id"], fingerprint=fingerprint
                    ),
                    "DDO_BUNDLE",
                )
            else:
                require(parent == item["admission"], "ADMISSION_PARENT")
        elif kind in ("EXPERIMENT", "PLAN_ONLY"):
            record = item["record"]
            memory.experiments.validate_canonical_experiment_memory_record_v1(record)
            require(record["experiment_id"] == key, "TRIAL")
            if kind == "PLAN_ONLY":
                require(
                    item["status"] == "PLANNED_ONLY" and digest(["EXPERIMENT", key]) not in rows,
                    "PLANNED",
                )
                continue
            original = value("REGULAR_A", parent)
            ref = record["experiment_identity"]["parent_lineage"]["parent_lineage_ref"]
            require(
                all(
                    record[k] == item[k]
                    for k in ("strategy_family", "hypothesis_id", "hypothesis_fingerprint")
                ),
                "TRIAL_IDENTITY",
            )
            if record["strategy_family"] == "original_core_direction":
                require(
                    ref is None
                    and item["artifact"] == original["observation"]
                    and any(
                        a["digest"] == item["artifact"]
                        and a["ref"] == "observation.json"
                        and a["kind"] == "STORE_RELATIVE"
                        for a in record["artifacts"]
                    ),
                    "CORE_PARENT",
                )
            else:
                require(ref == "ddo-learning-evidence:sha256:" + parent, "TRIAL_PARENT")
        elif kind == "FAILURE":
            require(
                item["failure_record_id"] == key and item["experiment_id"] == parent,
                "FAILURE_PARENT",
            )
            memory.join_failure(value("EXPERIMENT", parent)["record"], item)
        elif kind == "ORIGINAL_B":
            original = value("REGULAR_A", parent)
            require(
                original["binding"]["source_digest"] == key
                and item["projection"]["parent"] == parent
                and item["cash"]["episode"] == original["binding"]["measurement"]["episode"]
                and item["cash"]["currency"] == original["outcome"]["currency"]
                and D(item["cash"]["net"]) == D(original["outcome"]["simulated_net_pnl"]),
                "COST_PARENT",
            )
        elif kind == "GAP_REVIEW":
            original = value("REGULAR_A", parent)
            require(
                key == item["quote"]["source"]["gap_id"]
                and item["score"]["original"] == parent
                and item["chain"] == original["chain"]
                and item["decision"] == original["binding"]["measurement"]["closing_decision"],
                "GAP_PARENT",
            )


def _verified(batch, trusted):
    data = read(batch, trusted)
    reject_permission_claims(data, ValueError)
    rows = data["rows"]
    require(rows and pack(rows)["sha256"] == trusted, "RIGHTS")
    _offline(data)
    for identity, item in rows.items():
        require(
            set(item) == {"kind", "key", "parent", "value"}
            and pin(item["parent"])
            and pin(item["key"])
            and identity == digest([item["kind"], item["key"]])
            and item["kind"]
            in {
                "DELIVERY_A",
                "REGULAR_A",
                "ORIGINAL_B",
                "GAP_REVIEW",
                "EXPERIMENT",
                "FAILURE",
                "PROCESS_EVENT",
                "FEEDBACK",
                "PLAN_ONLY",
            },
            "ROW",
        )
    _verify_lineage(rows)
    return rows


@contextmanager
def _locked(root):
    require(
        root.parent == journal.ROOT
        and re.fullmatch(journal.PREFIX + r"[a-z0-9_]{8}", root.name)
        and root.resolve() == root,
        "ROOT",
    )
    reject_reserved_learning_target(root, directory=True)
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, "ACCESS")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield fd
    finally:
        os.close(fd)


def create():
    """Private, one immutable inventory per directory. Never initialize over another journal."""
    root = Path(tempfile.mkdtemp(prefix=journal.PREFIX, dir=journal.ROOT))
    with _locked(root) as fd:
        journal._save(
            fd,
            dict(version=journal.VERSION, folder=root.name, reader=VERSION, batch=None, ack=None),
        )
    return root


def _load(fd, root):
    state = journal._read(fd)
    require(
        set(state) == {"version", "folder", "reader", "batch", "ack"}
        and state["folder"] == root.name
        and state["reader"] == VERSION
        and (state["batch"] is not None or state["ack"] is None),
        "JOURNAL",
    )
    return state


def _ack(rows):
    # The receiver confirms the original record, not a delivery count.
    return {key: digest(dict(reader=VERSION, record=row)) for key, row in rows.items()}


def _confirmed(state, trusted):
    rows = _verified(state["batch"], trusted)
    require(state["ack"] == _ack(rows), "ACK")
    return rows


def consume(root, batch, *, trusted):
    """Retry after an interrupted confirmation by reading the already saved cases."""
    with _locked(root) as fd:
        state = _load(fd, root)
        batch = pack(_verified(batch, trusted))
        if state["batch"] is None:
            state["batch"] = batch
            journal._save(fd, state)
            state = _load(fd, root)
        if state["ack"] is None:
            rows = _verified(state["batch"], trusted)
            state["ack"] = _ack(rows)
            journal._save(fd, state)
            state = _load(fd, root)
        return _receipt(state, trusted)


def _receipt(state, trusted):
    rows = _confirmed(state, trusted)
    return sealed(
        dict(
            schema=VERSION,
            batch=trusted,
            ack=digest(state["ack"]),
            counts=dict(Counter(r["kind"] for r in rows.values())),
            authority="NONE",
            training_allowed=False,
            jobs_started=0,
            status=BLOCKED,
        )
    )


def snapshot(root, receipt, *, trusted):
    """Portable evidence, with no mutable journal path or operational authority."""
    view = read(receipt, trusted)
    with _locked(root) as fd:
        state = _load(fd, root)
        require(
            state["batch"] is not None
            and state["ack"] is not None
            and _receipt(state, view["batch"]) == receipt,
            "UNCONFIRMED",
        )
        return sealed(dict(batch=state["batch"], ack=state["ack"], receipt=receipt))


def archived(packet, *, trusted, kind, key):
    """Reconstruct the acknowledged inventory from a separate archive on any later day."""
    saved = read(packet, trusted)
    receipt = saved["receipt"]
    require(
        set(saved) == {"batch", "ack", "receipt"}
        and _receipt(saved, saved["batch"]["sha256"]) == receipt,
        "ARCHIVE",
    )
    return _one(saved, receipt["sha256"], kind, key)


def _one(state, trusted, kind, key):
    identity = digest([kind, key])
    rows = state["batch"]["body"]["rows"]
    require(identity in rows, "NOT_FOUND")
    return sealed(
        dict(
            record=rows[identity],
            ack=state["ack"][identity],
            receipt=trusted,
            authority="NONE",
            training_allowed=False,
        )
    )


def lookup(root, receipt, *, trusted, kind, key):
    """Read only one confirmed event. Recheck the whole snapshot before exposing it."""
    view = read(receipt, trusted)
    with _locked(root) as fd:
        state = _load(fd, root)
        require(
            state["batch"] is not None
            and state["ack"] is not None
            and _receipt(state, view["batch"]) == receipt,
            "UNCONFIRMED",
        )
        return _one(state, trusted, kind, key)
