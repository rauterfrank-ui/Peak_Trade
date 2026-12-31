"""Separate, immutable Paper research supplement. No additional learning admission."""

import re
import time
from decimal import Decimal as D

from scripts.ops.autonomy_control_v1.steuerung import replay_point
from scripts.ops import scheduled_learning_economics_v1 as bridge
from scripts.ops.scheduled_double_play_source_v1 import capture
from scripts.ops.scheduled_test_slots_v1.journal import Run, require
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    accounting_decimal_context_v1,
)
from src.experiments import scheduled_double_play_v1 as research
from src.experiments import double_play_reopening_v1 as reopening
from src.experiments import slot_signal_horizon_v1 as signal
from src.experiments.scheduled_learning_continuation_v1 import forward_test
from src.ops.bounded_peaktrade_system_composition_v1 import scheduled_turn_observer_v1 as turn
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
from scripts.ops.scheduled_learning_economics_v1 import publish_v1
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

NAME = "double-play-study-v1.json"
COMPARISON = "turn-comparison-60-v1.json"


@accounting_decimal_context_v1()
def _batch(base, store, run, slot, *, quotes=None):
    original = bridge._bound_study(store, run.session(slot))
    a = original["batch"]
    require(
        original["schema"] == "scheduled_economics_study.v1"
        and original["action"] == "HOLD"
        and original["authority"] == "NONE"
        and original["productive_apply_authorized"] is False
        and a["session"] == run.session(slot)
        and a["slot"] == slot
        and a["revision"] == run.sha
        and a["completed"] <= original["frozen_at"] <= time.time()
        and 1 <= a["attempt"] <= run.attempt,
        "TURN_ADMISSION",
    )
    bridge.require_history(store, run, slot, original, "TURN_A_HISTORY")
    replay, replayed = bridge.replay_batch(store, run, original)
    require(digest_v1(a) == digest_v1(replayed), "TURN_A_CHANGED")
    projection = bridge._projection(replay, slot)
    p = projection["packet"]
    require(projection["content_digest"] == a["b_projection"], "TURN_B_CHANGED")
    batch = _join(
        base / "receiver" / a["session"],
        p,
        a,
        original["frozen_at"],
        digest_v1(original),
        quotes=quotes,
    )
    for row, key in zip(a["rows"], a["keys"], strict=True):
        work = store / a["session"] / key / "research"
        plan = forward_test(work)
        stamp = bridge._utc(plan["frozen_at"]).timestamp()
        require(row["case"] == a["session"] + "/" + key and stamp <= a["completed"], "TURN_CORE")
        batch["switches"][row["label"]["episode"]].update(
            forward=plan["digest"], forward_at=stamp, chain=row["chain_digest"]
        )
    return batch


def _join(root, p, a, completed, admission, *, quotes=None):
    slot = a["slot"]
    require(
        p["identity"]["slot"] == slot
        and p["identity"]["session"] == a["session"]
        and p["revision"] == a["revision"]
        and p["instrument"] == a["instrument"]
        and p["native"] == a["native"]
        and p["returned_at"] <= completed
        and bridge.b.digest(p) == a["b_projection"],
        "TURN_IDENTITY",
    )
    triggers = {}
    points = list(capture(root, p, switches_out=triggers))
    episodes = p["source"]["episodes"]
    index = {r["label"]["episode"]: r for r in a["rows"]}
    scopes = {digest_v1(r["scope"]) for r in a["rows"]}
    require(
        len(scopes) == 1
        and set(index) == {e["episode"] for e in episodes}
        and len(index) == len(episodes)
        and points
        and points[-1].stamp <= p["returned_at"],
        "TURN_BINDING",
    )
    switches = {}
    for e in episodes:
        row = index[e["episode"]]
        exit_id = e["fills"][1]["decision_id"]
        require(
            row["source"] == e["source_digest"]
            and row["decision"] == e["fills"][0]["decision_id"]
            and exit_id != row["decision"]
            and exit_id in triggers,
            "TURN_EPISODE",
        )
        switches[e["episode"]] = dict(**triggers.pop(exit_id), entry=row["decision"])
    require(not triggers, "TURN_UNBOUND_EXIT")
    rows = research.measure(points)
    for row in rows:
        binding = index.get(row["episode"])
        # The open tail has no outcome in A. Keep it as a quote horizon only.
        if binding:
            row["parent"] = binding["learning_digest"]
            row["source_episode"] = binding["source"]
        else:
            require(row["features"]["action"] == "HOLD", "TURN_OPEN_SUCCESSOR")
    if quotes is not None:
        from src.experiments.double_play_market_memory_v1 import development

        require(slot == 2 and not quotes, "TRAINING_ONLY")
        quotes.extend(
            development([point for point, row in zip(points, rows, strict=True) if "parent" in row])
        )
    rows = [r for r in rows if "parent" in r]
    scope = dict(
        implementation=a["revision"],
        study=next(iter(scopes)),
        settlement=episodes[0]["execution"]["settlement_currency"],
        horizons=list(research.HORIZONS),
        tolerance=research.MAX_LAG,
        currency=episodes[0]["currency"],
        fee=str(points[0].fee),
        fee_model=episodes[0]["execution"]["fee_model"],
        funding_model=episodes[0]["execution"]["funding_model"],
    )
    return dict(
        slot=slot,
        session=a["session"],
        attempt=a["attempt"],
        created=a["created"],
        scope=scope,
        instrument=a["instrument"],
        native=a["native"],
        admission=admission,
        projection=a["b_projection"],
        completed=completed,
        rows=rows,
        switches=switches,
        open_tail_excluded=len(points) - len(rows),
    )


@accounting_decimal_context_v1()
def _record(batch, frozen, prior):
    require(batch["completed"] <= frozen <= time.time(), "TURN_CLOCK")
    return dict(
        schema="scheduled_double_play.v1",
        authority="NONE",
        action="HOLD",
        productive_apply_authorized=False,
        independent_quality_proven=False,
        frozen_at=frozen,
        batch={k: v for k, v in batch.items() if k != "switches"},
        summary=research.summary(batch["rows"]),
        result=research.evaluate(batch, prior),
    )


def _binding_path(store, session):
    require(re.fullmatch(r"scheduled-[0-9]+-s[25]", session), "TURN_SESSION")
    path = store / (".paper-" + session) / "binding-v1.json"
    require(path.resolve() == path, "TURN_REDIRECT")
    return path


def _binding(record, prior, decision):
    # The decision digest includes the model, actual read and witnessed result,
    # including legitimate absence. No turn is distinct from a lost comparison.
    return dict(
        schema="scheduled_paper_binding.v1",
        session=record["batch"]["session"],
        scope=digest_v1(record["batch"]["scope"]),
        frozen_at=record["frozen_at"],
        study=digest_v1(record),
        prior=digest_v1(prior) if prior else None,
        decision=digest_v1(decision) if decision is not None else None,
    )


def _require_packet(path, body, reason):
    # Preserve the immutable writer's byte comparison without invoking a writer
    # on replay. Python equality alone accepts e.g. True in place of attempt 1.
    raw = bridge.packets._bytes(dict(body=body, sha256=digest_v1(body)))
    require(bridge.b.source._regular(path).read_bytes() == raw, reason)


def _selected(store, batch):
    if batch["slot"] == 2:
        return None
    eligible = []
    paths = set(store.glob("scheduled-*-s2/" + NAME))
    # Neither a lost plan nor a changed scope may hide an eligible predecessor.
    for directory in store.glob(".paper-scheduled-*-s2"):
        paths.add(store / directory.name.removeprefix(".paper-") / NAME)
    cutoff = batch["created"] * 10**9
    scope = digest_v1(batch["scope"])
    for path in paths:
        name = path.parent.name
        pin = _binding_path(store, name)
        bound = bridge._read(pin) if pin.exists() else None
        item = bridge._read(path) if path.exists() else None
        require(item or bound, "TURN_RECEIPT_CHANGED")
        if not (
            (bound and bound["scope"] == scope and bound["frozen_at"] < batch["created"])
            or (
                item
                and item["batch"]["scope"] == batch["scope"]
                and item["frozen_at"] < batch["created"]
            )
        ):
            continue
        require(item and bound, "TURN_RECEIPT_CHANGED")
        old = item["batch"]
        match = re.fullmatch("scheduled-([0-9]+)-s2", name)
        require(match and old["slot"] == 2 and old["session"] == name, "TURN_HISTORY")
        turn.require_publication(path, item, cutoff, "TURN_PLAN_CLOCK")
        turn.require_publication(pin, bound, cutoff, "TURN_PLAN_CLOCK")
        model = path.with_name(turn.MODEL)
        body = bridge._read(model) if model.exists() else None
        _require_packet(pin, _binding(item, None, body), "TURN_NET_CHANGED")
        eligible.append((item["frozen_at"], int(match[1]), item))
    if not eligible:
        return None
    require(len(set(x[0] for x in eligible)) == len(eligible), "TURN_AMBIGUOUS_FREEZE")
    return max(eligible)


def _prior(base, store, batch):
    selected = _selected(store, batch)
    if selected is None:
        return None
    frozen, rid, item = selected
    old = item["batch"]
    origin = Run(rid, old["scope"]["implementation"], old["created"], old["attempt"])
    require(item == _record(_batch(base, store, origin, 2), frozen, None), "TURN_PRIOR_CHANGED")
    return item


def model_snapshot(base, store, model, created, *, quotes=None):
    """Read-only admission of the selected model before the first Paper trigger."""
    name = model["session"]
    root = store / name
    pin = _binding_path(store, name)
    plan = bridge._read(root / NAME)
    batch = plan["batch"]
    cutoff = created * 10**9
    files = bridge.file_snapshot([root / turn.MODEL, root / NAME, pin])
    require(
        plan["schema"] == "scheduled_double_play.v1"
        and plan["action"] == "HOLD"
        and plan["authority"] == "NONE"
        and plan["productive_apply_authorized"] is False
        and batch["session"] == name
        and batch["slot"] == 2
        and batch["created"] == model["created"]
        and batch["completed"] <= plan["frozen_at"] <= model["frozen_at"] < created
        and batch["scope"]["implementation"] == model["contract"]["revision"]
        and batch["admission"] == model["admission"]
        and digest_v1(plan) == model["study"]
        and model["horizon_seconds"] == 60,
        "TURN_NET_CHANGED",
    )
    _selected(store, dict(slot=5, scope=batch["scope"], created=created))
    binding = _binding(plan, None, model)
    _require_packet(pin, binding, "TURN_NET_CHANGED")
    for path, body in ((root / turn.MODEL, model), (root / NAME, plan), (pin, binding)):
        turn.require_publication(path, body, cutoff, "TURN_MODEL_CLOCK")

    origin = Run(
        int(name.split("-")[1]),
        batch["scope"]["implementation"],
        batch["created"],
        batch["attempt"],
    )
    receipt = {}
    bridge.verify_receipt(store, origin, 2, batch["admission"], completion=receipt)
    files.update(receipt["economics"])
    economics = bridge._bound_study(store, name)
    require(
        economics["schema"] == "scheduled_economics_study.v1"
        and economics["role"] == bridge.b.ROLES[2]
        and economics["action"] == "HOLD"
        and economics["authority"] == "NONE"
        and economics["productive_apply_authorized"] is False
        and economics["batch"]["slot"] == 2
        and economics["batch"]["instrument"] == batch["instrument"]
        and economics["batch"]["native"] == batch["native"]
        and economics["batch"]["b_projection"] == batch["projection"]
        and economics["batch"]["completed"] <= economics["frozen_at"]
        and economics["batch"]["revision"] == origin.sha
        and economics["batch"]["created"] == origin.created
        and economics["batch"]["attempt"] == origin.attempt
        and economics["frozen_at"] <= plan["frozen_at"]
        and digest_v1(economics) == batch["admission"],
        "TURN_ADMISSION",
    )
    turn.require_publication(root / bridge.NAME, economics, cutoff, "STUDY_PUBLICATION_CLOCK")
    turn.require_publication(
        bridge._binding_path(store, name),
        bridge._binding(economics),
        cutoff,
        "STUDY_PUBLICATION_CLOCK",
    )
    with bridge.original_inputs("TURN_RECEIPT_CHANGED") as originals:
        if economics["previous"]:
            bridge._history(store, origin, 2, economics["frozen_at"])
        _verified_development(base, store, origin, plan, model, quotes=quotes)
    files.update(originals)
    bridge.check_snapshot(files, "TURN_RECEIPT_CHANGED")
    return files


def reversal_activity(rows):
    """Describe booked Paper turns from verified study rows, never horizon labels."""
    minutes = {}
    stamps = []
    left = peak = 0
    seen = set()
    for row in rows:
        if row["features"]["action"] != "TURN":
            continue
        stamp = D(str(row["stamp"]))
        old, target = D(row["old"]), D(row["target"])
        require(
            row["decision"] not in seen
            and stamp.is_finite()
            and 0 < D(str(row["observed"])) <= stamp
            and (not stamps or stamps[-1] < stamp)
            and old.is_finite()
            and target.is_finite()
            and old * target < 0,
            "TURN_ACTIVITY",
        )
        seen.add(row["decision"])
        stamps.append(stamp)
        # Exclude an event exactly 60 seconds earlier. The peak can span a UTC boundary.
        while stamp - stamps[left] >= 60:
            left += 1
        peak = max(peak, len(stamps) - left)
        start = int(stamp // 60) * 60
        bucket = minutes.setdefault(start, dict(start_unix=start, count=0, to_long=0, to_short=0))
        bucket["count"] += 1
        bucket["to_long" if target > 0 else "to_short"] += 1
    return dict(
        booked_turns=len(stamps),
        minutes_with_multiple_turns=sum(m["count"] > 1 for m in minutes.values()),
        max_turns_in_60s=peak,
        utc_minutes_with_turns=list(minutes.values()),
    )


def supplement(base, store, approval, run, slot, admission=None, completion=None):
    bridge._paths(base, store, approval)
    require(slot in (2, 5), "TURN_PAPER_ONLY")
    path = store / run.session(slot) / NAME
    pin = _binding_path(store, run.session(slot))
    output = path.with_name(turn.MODEL if slot == 2 else COMPARISON)
    lock = store / ".double-play-study.lock"
    require_nonlive_write_paths_v1(lock, path, pin, output)
    for f in (path, lock, pin, output):
        require(f.resolve() == f, "TURN_REDIRECT")
        if f.exists():
            bridge.b.source._regular(f)
    with bridge.b.exclusive_v1(lock), bridge.original_inputs("TURN_RECEIPT_CHANGED") as originals:
        bridge._paths(base, store, approval)
        expected = None
        if completion is not None and "paper" in completion:
            # Never repair a lost publication as a side effect of a pending poll.
            expected = bridge.replay_snapshot(completion["paper"], "TURN_RECEIPT_CHANGED")
        batch = _batch(base, store, run, slot)
        if admission is not None:
            require(batch["admission"] == admission, "TURN_ADMISSION")
        prior = _prior(base, store, batch)
        replay = pin.parent.exists() or path.exists() or output.exists()
        if replay:
            require(pin.is_file() and path.is_file(), "TURN_RECEIPT_CHANGED")
        frozen = bridge._read(path)["frozen_at"] if replay else time.time()
        record = _record(batch, frozen, prior)

        def check_sources():
            if originals:
                bridge.check_snapshot(originals, "TURN_RECEIPT_CHANGED")
            bridge._paths(base, store, approval)
            selected = _selected(store, batch)
            require((selected[2] if selected else None) == prior, "TURN_PRIOR_CHANGED")
            pins = bridge.verify_receipt(store, run, slot, batch["admission"])
            if prior:
                old = prior["batch"]
                require(
                    dict(session=old["session"], digest=old["admission"]) in pins, "TURN_A_HISTORY"
                )
            return pins

        with replay_point("model_fit"):
            body, decision, sources, missing, check_inputs = _prepare_decision(
                base, store, batch, record, output
            )
        if prior:
            name = prior["batch"]["session"]
            sources.extend((store / name / NAME, _binding_path(store, name)))

        # Commit both intended publications before making either visible.
        # A retry is read-only, even if a previous attempt left a partial set.
        binding = _binding(record, prior, body)
        if replay:
            require(output.exists() == (body is not None), "TURN_RECEIPT_CHANGED")
        else:
            publish_v1(pin, binding, before_link=check_sources)
        files = bridge.file_snapshot([pin, *sources])
        files.update(dict.fromkeys(missing))
        files.update(originals)

        def check_binding():
            _require_packet(pin, binding, "TURN_RECEIPT_CHANGED")
            check_inputs(check_sources())
            bridge.check_snapshot(files, "TURN_RECEIPT_CHANGED")

        def check_study():
            _require_packet(path, record, "TURN_RECEIPT_CHANGED")
            check_binding()

        if not replay:
            publish_v1(path, record, before_link=check_binding)
        files.update(bridge.file_snapshot([path]))
        check_study()
        if body is not None:
            if not replay:
                publish_v1(output, body, before_link=check_study)
            with replay_point("model_readback"):
                files.update(bridge.file_snapshot([output]))
                _require_packet(output, body, "TURN_NET_READBACK")
                check_study()
        if expected is not None:
            bridge.require_replay(
                store, completion["paper"], expected, files, "TURN_RECEIPT_CHANGED"
            )
    if completion is not None:
        completion["paper"] = files
    return dict(
        status=record["result"]["status"],
        digest=digest_v1(record),
        counts=record["summary"],
        reversal_activity=reversal_activity(record["batch"]["rows"]),
        turn_decision=decision,
        open_tail_excluded=batch["open_tail_excluded"],
        authority="NONE",
    )


def _turns(batch):
    for row in batch["rows"]:
        if row["features"]["action"] != "TURN":
            continue
        evidence = batch["switches"][row["episode"]]
        packet = evidence["packet"]
        scope = evidence["contract"]
        require(
            packet["decision"] == row["decision"]
            and packet["session"] == batch["session"]
            and packet["instrument"] == scope["binding"]["venue_native_id"] == batch["native"]
            and scope["binding"]["instrument_id"] == batch["instrument"]
            and scope["revision"] == batch["scope"]["implementation"]
            and scope["contract"]["quote_currency"] == batch["scope"]["currency"]
            and D(scope["contract"]["contract_size"]) == D(evidence["unit"])
            and packet["observed"] == row["observed"] >= batch["created"]
            and packet["side"] == ("LONG" if D(row["target"]) > 0 else "SHORT"),
            "TURN_DECISION_BINDING",
        )
        yield row, evidence


def _nominal(row, evidence):
    return abs(D(row["target"])) * D(evidence["unit"]) * D(row["mark"])


@accounting_decimal_context_v1()
def _model(batch, record, frozen):
    require(batch["slot"] == 2 and record["frozen_at"] <= frozen <= time.time(), "TURN_NET_CLOCK")
    samples = {"LONG": [], "SHORT": []}
    seen = set()
    for row, evidence in _turns(batch):
        w = row["windows"]["60"]
        if evidence["retry"] or w["status"] != "MEASURED":
            continue
        group = samples[evidence["packet"]["side"]]
        if group and row["observed"] <= group[-1]["known_at"]:
            continue
        require(
            w["label"] == "BOOKED_TURN"
            and row["stamp"] < w["known_at"] <= batch["completed"]
            and row["parent"] not in seen,
            "TURN_NET_SOURCE",
        )
        seen.add(row["parent"])
        nominal = _nominal(row, evidence)
        group.append(
            dict(
                episode=row["episode"],
                entry=evidence["entry"],
                decision=row["decision"],
                learning=row["parent"],
                source=row["source_episode"],
                chain=evidence["chain"],
                forward=evidence["forward"],
                forward_at=evidence["forward_at"],
                known_at=w["known_at"],
                nominal=str(nominal),
                net=w["turn_minus_exit"],
                net_fraction=str(D(w["turn_minus_exit"]) / nominal),
            )
        )

    def fit(group):
        inputs = [dict(decision=x["decision"], net_fraction=D(x["net_fraction"])) for x in group]
        return signal._fit(inputs, {}, (), D(1))

    return dict(
        schema="scheduled_turn_net.v1",
        authority="NONE",
        productive_apply_authorized=False,
        session=batch["session"],
        created=batch["created"],
        frozen_at=frozen,
        contract=next(iter(batch["switches"].values()))["contract"],
        study=digest_v1(record),
        admission=batch["admission"],
        horizon_seconds=60,
        arms={
            side: dict(samples=g, full=fit(g), without_latest=fit(g[:-1]))
            for side, g in samples.items()
        },
    )


def _verified_development(base, store, origin, plan, model, *, quotes=None):
    # Rebuild the switches omitted from the saved plan. A matching Paper
    # binding alone cannot prove the samples or either estimate on either side.
    source = _batch(base, store, origin, 2, **({} if quotes is None else dict(quotes=quotes)))
    require(
        digest_v1(plan) == digest_v1(_record(source, plan["frozen_at"], None))
        and digest_v1(model) == digest_v1(_model(source, plan, model["frozen_at"])),
        "TURN_NET_CHANGED",
    )
    return source


def _recheck(base, store, model, batch):
    name = model["session"]
    path = store / name / NAME
    item = bridge._read(path)
    turn.require_publication(path, item, batch["created"] * 10**9, "TURN_PLAN_CLOCK")
    old = item["batch"]
    origin = Run(
        int(name.split("-")[1]), old["scope"]["implementation"], old["created"], old["attempt"]
    )
    source = _verified_development(base, store, origin, item, model)
    require(
        source["scope"] == batch["scope"]
        and source["session"] == name
        and source["projection"] != batch["projection"]
        and source["admission"] != batch["admission"]
        and {r["parent"] for r in source["rows"]}.isdisjoint(r["parent"] for r in batch["rows"])
        and {r["decision"] for r in source["rows"]}.isdisjoint(
            r["decision"] for r in batch["rows"]
        ),
        "TURN_NET_CHANGED",
    )


_unix_ns = turn.unix_ns


@accounting_decimal_context_v1()
def _compare(batch, row, evidence, model, receipt, witness_path):
    packet = evidence["packet"]
    if evidence["retry"]:
        # A waiting trigger has a different book and clock from the eventual fill.
        # Do not replace the first trigger with a more convenient later switch.
        require(
            receipt["packet"]["ddo"] == packet["ddo"] and receipt["model"] == digest_v1(model),
            "TURN_READ_CHANGED",
        )
        return dict(status="EXCLUDED_RETRY")
    loaded, read = receipt["loaded_ns"], receipt["read_ns"]
    observed_ns = _unix_ns(row["observed"])
    fill_ns = _unix_ns(row["stamp"])
    require(
        type(loaded) is int
        and type(read) is int
        and model["frozen_at"] < batch["created"]
        and batch["created"] * 10**9 <= loaded <= observed_ns <= read < fill_ns,
        "TURN_READ_CLOCK",
    )
    expected = dict(
        **turn.choice(model, packet, version=digest_v1(model)), loaded_ns=loaded, read_ns=read
    )
    require(digest_v1(receipt) == digest_v1(expected), "TURN_READ_CHANGED")
    commitment = digest_v1(receipt)
    times = turn.witness_times(witness_path, commitment)
    if times is None:
        return dict(status="UNVERIFIED_READ", reason="MISSING_WITNESS")
    modified, changed_ns = times
    if not read <= modified <= changed_ns < fill_ns:
        return dict(status="UNVERIFIED_READ", reason="WITNESS_CLOCK")
    # Only the first common exit. The recorded future path cannot continue after CLOSE.
    # Only the transient comparator packet uses ns. Keep the witnessed receipt intact.
    bound = dict(
        packet,
        currency=batch["scope"]["currency"],
        observed=observed_ns,
        funding_deadline=_unix_ns(packet["funding_deadline"]),
    )
    case = dict(status="COMMON_EXIT", divergence=None, packet=bound, fill_cutoff=fill_ns)
    nominal = _nominal(row, evidence)
    results = {}
    for key, observed in receipt["choices"].items():
        forecast = None
        if observed:
            forecast = dict(
                packet=digest_v1(bound),
                currency=bound["currency"],
                training_known_at=_unix_ns(model["frozen_at"]),
                frozen_at=read,
                expected_net_quote=str(D(observed["fraction"]) * nominal),
            )
        decision = reopening.compare_choice(case, forecast=forecast)
        require(decision["candidate"] == (observed and observed["candidate"]), "TURN_SIGN")
        results[key] = dict(**decision, expected_quote=forecast and forecast["expected_net_quote"])
    full = results["full"]["candidate"]
    previous = results["without_latest"]["candidate"]
    return dict(
        status="CONSUMED" if full else "NO_HISTORY",
        witness=dict(sha256=commitment, modified_ns=modified, changed_ns=changed_ns),
        comparison=results,
        nominal=str(nominal),
        currency=bound["currency"],
        changed=full != previous if previous else None,
        outcome=row["windows"]["60"],
    )


@accounting_decimal_context_v1()
def _economic_feedback(comparison):
    """Attribute a single observed choice. Never fit the development arm on Paper 5."""
    row = comparison["result"]
    result = dict(
        schema="scheduled_turn_effect.v1",
        comparison=digest_v1(comparison),
        authority="NONE",
        training_allowed=False,
        productive_apply_authorized=False,
        independent_improvement=None,
        candidate_minus_baseline=None,
        latest_sample_effect=None,
        next_step="REQUIRE_VERIFIED_READ",
    )
    if row["status"] != "CONSUMED":
        return dict(result, status=row["status"])
    window = row["outcome"]
    choices = row["comparison"]
    chosen = choices["full"]["candidate"]
    omitted = choices["without_latest"]["candidate"]
    result.update(
        currency=row["currency"], horizon_seconds=60, chosen=chosen, without_latest=omitted
    )
    if window["status"] != "MEASURED":
        return dict(result, status=window["status"], next_step="REVIEW_MEASUREMENT")
    # TURN minus immediate exit includes book depth and both taker legs.
    # A missing comparator is not an implicit CLOSE and has no marginal effect.
    delta = D(window["turn_minus_exit"])
    require(
        delta.is_finite()
        and chosen in ("TURN", "CLOSE")
        and omitted in ("TURN", "CLOSE", None)
        and choices["full"]["baseline"] == "TURN",
        "TURN_EFFECT",
    )
    relative = delta.copy_negate() if chosen == "CLOSE" else D(0)
    marginal = None if omitted is None else (int(chosen == "TURN") - int(omitted == "TURN")) * delta
    if window["crossed_protection_distance"]:
        step = "REVIEW_PROTECTION_PATH"
    elif relative < 0 or (marginal is not None and marginal < 0):
        step = "INVESTIGATE_NET_DETERIORATION"
    elif relative > 0:
        step = "REQUIRE_INDEPENDENT_REPLICATION"
    else:
        step = "RETAIN_BASELINE"
    return dict(
        result,
        status="MEASURED",
        known_at=window["known_at"],
        next_step=step,
        candidate_minus_baseline=str(relative),
        latest_sample_effect=str(marginal) if marginal is not None else None,
    )


@accounting_decimal_context_v1()
def _diagnose(feedback, comparison, windows, model):
    """Explain a witnessed outcome without choosing a new arm or horizon on the holdout."""
    if feedback["status"] != "MEASURED":
        return feedback
    row = comparison["result"]
    side = comparison["receipt"]["packet"]["side"]
    arm = model["arms"][side]
    latest = arm["samples"][-1]
    require(
        model["horizon_seconds"] == 60
        and digest_v1(windows["60"]) == digest_v1(row["outcome"])
        and latest["decision"] == arm["full"]["parents"][-1],
        "TURN_ATTRIBUTION",
    )
    actual = D(row["outcome"]["turn_minus_exit"])
    errors = {
        name: str(abs(D(choice["expected_quote"]) - actual))
        if choice["expected_quote"] is not None
        else None
        for name, choice in row["comparison"].items()
    }
    # The forecast target is TURN minus CLOSE. The economic effect depends
    # on the branch that consumed it. Better calibration alone has no cash value.
    diagnostic = dict(
        development=model["session"],
        side=side,
        latest=latest["decision"],
        learning=latest["learning"],
        latest_known_at=latest["known_at"],
        expected_turn_minus_exit={k: v["expected_quote"] for k, v in row["comparison"].items()},
        absolute_error=errors,
        error_reduction=str(D(errors["without_latest"]) - D(errors["full"]))
        if errors["without_latest"] is not None
        else None,
        changed=row["changed"],
        sensitivity=None,
        candidate_minus_recorded=str(
            D(feedback["candidate_minus_baseline"]) + D(row["outcome"]["turn_minus_recorded"])
        ),
    )
    if feedback["next_step"] in ("REVIEW_PROTECTION_PATH", "INVESTIGATE_NET_DETERIORATION"):
        # Retain ALL existing horizons including missing and censored windows.
        # They share an entry and never count as independent replications.
        sensitivity = {}
        for seconds in research.HORIZONS:
            window = windows[str(seconds)]
            r = dict(status=window["status"], candidate_minus_baseline=None)
            if window["status"] == "MEASURED":
                effect = -D(window["turn_minus_exit"]) if feedback["chosen"] == "CLOSE" else D(0)
                r.update(
                    candidate_minus_baseline=str(effect),
                    known_at=window["known_at"],
                    protection_crossed=window["crossed_protection_distance"],
                )
            sensitivity[str(seconds)] = r
        diagnostic["sensitivity"] = sensitivity
    return dict(feedback, diagnostic=diagnostic)


def _prepare_decision(base, store, batch, record, path):
    first = next(_turns(batch), None)
    if first is None:
        return None, dict(status="NO_TURN"), [], [], lambda pins: None
    row, evidence = first
    session = batch["session"]
    development = batch["slot"] == 2
    if development:
        frozen = bridge._read(path)["frozen_at"] if path.exists() else time.time()
        body = _model(batch, record, frozen)
        summary = dict(
            status="FROZEN", counts={side: arm["full"]["n"] for side, arm in body["arms"].items()}
        )
    else:
        model = turn.latest(store, evidence["contract"], batch["created"])
        read_path = base / "receiver" / session / "slot5-ddo" / turn.READ
        require(read_path.resolve() == read_path, "TURN_READ_REDIRECT")
        receipt = bridge._read(read_path) if read_path.exists() else None
        if receipt is None:
            summary = dict(status="MISSING_READ" if model else "NO_PRIOR")
        else:
            require(model is not None, "TURN_MODEL_MISSING")
            _recheck(base, store, model, batch)
            summary = _compare(
                batch, row, evidence, model, receipt, read_path.parent / turn.WITNESS
            )
        body = dict(
            schema="scheduled_turn_comparison.v1",
            authority="NONE",
            productive_apply_authorized=False,
            study=digest_v1(record),
            model=digest_v1(model) if model else None,
            receipt=receipt,
            result=summary,
        )

        feedback = _diagnose(_economic_feedback(body), body, row["windows"], model)
        # Reconstruct legacy receipts without backfilling the original publication.
        if not path.exists() or "economic_feedback" in bridge._read(path):
            body["economic_feedback"] = feedback

    def check_inputs(pins):
        if not development:
            require(
                digest_v1(turn.latest(store, evidence["contract"], batch["created"]))
                == digest_v1(model),
                "TURN_NET_CHANGED",
            )
            current = bridge._read(read_path) if read_path.exists() else None
            require(digest_v1(current) == digest_v1(receipt), "TURN_READ_CHANGED")
            if receipt is not None:
                source = store / model["session"] / NAME
                plan = bridge._read(source)
                turn.require_publication(source, plan, batch["created"] * 10**9, "TURN_PLAN_CLOCK")
                require(digest_v1(plan) == model["study"], "TURN_NET_CHANGED")
                require(
                    _compare(batch, row, evidence, model, receipt, read_path.parent / turn.WITNESS)
                    == summary,
                    "TURN_READ_CHANGED",
                )

        if not development and receipt is not None:
            require(
                dict(session=model["session"], digest=model["admission"]) in pins, "TURN_A_HISTORY"
            )

    # The selected model can originate from a different study than the
    # latest compatible plan. Keep both sources and the actual read evidence.
    sources = []
    missing = []
    if not development:
        if model is not None:
            origin = store / model["session"]
            sources.extend((origin / turn.MODEL, _binding_path(store, model["session"])))
            if receipt is not None:
                sources.append(origin / NAME)
        if receipt is not None:
            sources.append(read_path)
            if "witness" in summary or summary.get("reason") == "WITNESS_CLOCK":
                sources.append(read_path.parent / turn.WITNESS)
            elif summary.get("reason") == "MISSING_WITNESS":
                missing.append(read_path.parent / turn.WITNESS)
        else:
            missing.append(read_path)
    decision = dict(**summary, digest=digest_v1(body))
    if not development:
        decision["economic_feedback"] = feedback
    return body, decision, sources, missing, check_inputs
