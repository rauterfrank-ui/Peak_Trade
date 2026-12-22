"""Rebuild a research cohort from the owner's development Paper replay, before registration."""

from decimal import Decimal as D, localcontext, Context
import re

from src.experiments import double_play_attention_v1 as attention
from src.experiments import double_play_forecast_loop_v1 as replay
from src.experiments import double_play_online_learning_v1 as online
from src.experiments import double_play_independent_study_v1 as study
from src.experiments import double_play_preregistration_v1 as registration
from src.experiments.double_play_comparison_lock_v1 import digest, pin, sealed
from src.experiments.double_play_shadow_signal_v1 import ns


def require(ok, code):
    if not ok:
        raise ValueError("COHORT_" + code)


def prepare(episodes, contract, spec, cutoff):
    """The program signer binds the actual packets, sources, targets and partition IDs.
    No study report or independent account is accepted at this interface.
    """
    require(
        digest(spec) == contract["spec"]
        and spec["symbol"] == contract["instrument"]
        and spec["quote_currency"] == contract["currency"]
        and episodes,
        "CONTRACT",
    )
    horizon = registration.protocol(registration.REOPEN)["change"]["outcome"]["primary_seconds"]
    streams = {}
    examples = {}
    runs = set()
    groups = set()
    start = 0
    excluded = []
    for batch in episodes:
        require(
            set(batch) == {"packets", "sources", "targets", "group"}
            and pin(batch["group"])
            and batch["group"] not in groups,
            "PARTITION",
        )
        groups.add(batch["group"])
        packets = batch["packets"]
        require(packets, "EMPTY")
        name = packets[0]["session"]
        match = re.fullmatch(r"scheduled-([1-9][0-9]*)-s2", name)
        require(
            match
            and match[1] not in runs
            and match[1] not in study.EXCLUDED
            and match[1] != "49845966406",
            "DEVELOPMENT",
        )
        runs.add(match[1])
        require(
            all(
                p["session"] == name
                and p["instrument"] == contract["instrument"]
                and p["currency"] == contract["currency"]
                and D(p["unit"]) == D(spec["contract_size"])
                and D(p["fee_rate"]) == D(contract["taker"])
                and start < ns(p["observed"]) < ns(s["stamp"]) < cutoff
                for p, s in zip(packets, batch["sources"], strict=True)
            ),
            "SCOPE",
        )
        trace = replay.replay(packets, batch["sources"], batch["targets"], horizon)
        start = ns(batch["sources"][-1]["stamp"])
        for key, row in trace["rows"].items():
            if row["update"] is None:
                excluded.append([name, key, row["reads"]["included"]["target"]["window_status"]])
        by_decision = {v["decision"]: ns(v["observed"]) for v in packets}
        for side, head in trace["heads"].items():
            for sample in trace["versions"][head]["body"]["samples"]:
                at = ns(sample["known"])
                require(at < cutoff, "FUTURE")
                start = max(start, at)
                stream = streams.setdefault(
                    side, online.initial("TURN_MINUS_CLOSE", digest([contract, horizon, side]))
                )
                feature = float(sample["features"]["spread_bps"])
                examples.setdefault(side, []).append(
                    (
                        name,
                        by_decision[sample["decision"]],
                        at,
                        feature,
                        float(sample["net_fraction"]),
                        digest(sample),
                    )
                )
                streams[side] = online.learn(
                    stream, feature, float(sample["net_fraction"]), at, digest(sample)
                )
    require(streams, "NO_LABEL")
    streams = {side: online.tune_development(v, examples[side]) for side, v in streams.items()}
    return sealed(
        dict(
            versions=streams,
            training=digest(episodes),
            groups=sorted(groups),
            runs=sorted(runs),
            excluded=excluded,
            contract=digest(contract),
            unit=spec["contract_size"],
            horizon=horizon,
            methods=list(online.METHODS),
        )
    )


def _disjoint(begin, end, windows, gap):
    return all(end + gap < w["start_ns"] or w["end_ns"] + gap < begin for w in windows)


def admit(p, request):
    cohort = p["learning"]
    spec = p["development"]["body"]["spec"]
    windows = [p["train"], *spec["windows"].values(), p["validation"]]
    require(request["design"]["variants"] >= 2, "FAMILY")
    cutoff = p["validation"]["start_ns"] - request["embargo_ns"]
    ranges = []
    if "scheduled" in cohort:
        require(set(cohort) - {"predecessor"} == {"scheduled", "models"}, "FAMILY")
        verified = _scheduled(cohort["scheduled"], spec["contract"], cutoff)
        for item in cohort["scheduled"]:
            batch = item["plan"]["batch"]
            ranges.append((ns(batch["created"]), ns(batch["completed"])))
    else:
        require(set(cohort) - {"predecessor"} == {"episodes", "models"}, "FAMILY")
        proof = request["economics"]["support_proof"]
        verified = prepare(cohort["episodes"], spec["contract"], proof["spec"], cutoff)
        for episode in cohort["episodes"]:
            begin = min(
                ns(p[k]) for p in episode["packets"] for k in ("book_time", "trigger", "observed")
            )
            end = max(ns(t.get("known_at", t["fill"])) for t in episode["targets"])
            ranges.append((begin, end))
    require(verified == cohort["models"], "REPLAY")
    for begin, end in ranges:
        require(
            _disjoint(begin, end, windows, request["embargo_ns"]),
            "OVERLAP",
        )
    return verified["body"]


def forecast(models, event, regime, captured_ns, *, prefix=None):
    """No updates here. Only use information available to the actual decision."""
    body = online.read(models, models["sha256"])
    with localcontext(Context()):
        target = D(event["target"])
        side = "LONG" if target > 0 else "SHORT"
        bid = D(event["book"]["bids"][0][0])
        ask = D(event["book"]["asks"][0][0])
        mark = D(event["mark"])
        known = ns(event["known"])
        require(
            event["kind"] == "EXIT"
            and 0 < bid < ask
            and mark > 0
            and target
            and ns(event["mark_time"]) <= known
            and ns(event["book_time"])
            <= known
            <= captured_ns
            < ns(event["at"])
            <= ns(event["expires"]),
            "CLOCK",
        )
        spread = (ask - bid) * 10000 / mark
        nominal = abs(target) * D(body["unit"]) * mark
        version = body["versions"].get(side)
        frozen = dict(
            models=models["sha256"],
            event=digest(event),
            decision=event["decision"],
            regime=regime,
            side=side,
            nominal=str(nominal),
            captured_ns=captured_ns,
        )
        if not version:
            return dict(frozen, status="NO_SIDE_HISTORY")
        pred = online.predict(version, float(spread), known)
        if "sequence" in body:
            rows = attention.memory.prospective(prefix, event)
            model = body["sequence"].get(side)
            if not rows or not model:
                return dict(frozen, status="NO_SEQUENCE")
            context = attention.predict(model, rows, known)
            if context["status"] != "FROZEN":
                return dict(frozen, status="NO_SEQUENCE", context=context)
            pred["context"] = context
            pred["predictions"].update(context["predictions"])
        require(set(pred["predictions"]) == set(body["methods"]), "METHODS")
        quotes = {key: str(D(str(v)) * nominal) for key, v in pred["predictions"].items()}
        return dict(
            frozen,
            status="FROZEN",
            prediction=pred,
            expected_net_quote=quotes,
            choices={k: "TURN" if D(v) > 0 else "CLOSE" for k, v in quotes.items()},
        )


def from_scheduled(base, store, *, contract, scope, cutoff_ns, reserved=None):
    """Research owner prepares a signed cohort from the regular Slot 2 ledger.
    Input roots come from the owner, never from a program or message.
    """
    from scripts.ops import scheduled_double_play_study_v1 as owner

    items = []
    checks = []
    before = cutoff_ns // 10**9
    owner._selected(store, dict(slot=5, scope=scope, created=before))
    for file in sorted(store.glob("scheduled-*-s2/" + owner.NAME)):
        require(file.resolve() == file, "REDIRECT")
        plan = owner.bridge._read(file)
        if plan["frozen_at"] >= before or plan["batch"]["scope"] != scope:
            continue
        batch = plan["batch"]
        if reserved is not None:
            dev = reserved["development"]["body"]
            if batch["session"] in {f"scheduled-{v['run']}-s2" for v in dev["completed"].values()}:
                continue
            windows = [reserved["train"], *dev["spec"]["windows"].values(), reserved["validation"]]
            if not _disjoint(
                ns(batch["created"]),
                ns(batch["completed"]),
                windows,
                reserved["request"]["embargo_ns"],
            ):
                continue
        model_path = file.with_name(owner.turn.MODEL)
        if not model_path.exists():
            require(
                not any(r["features"]["action"] == "TURN" for r in plan["batch"]["rows"]),
                "MISSING_MODEL",
            )
            continue
        model = owner.bridge._read(model_path)
        require(model["session"] == file.parent.name, "SESSION")
        if reserved is not None and digest(model["contract"]["contract"]) != contract["spec"]:
            continue
        quotes = []
        checks.append(owner.model_snapshot(base, store, model, before, quotes=quotes))
        items.append(dict(plan=plan, model=model, quotes=quotes))
    items.sort(key=lambda i: i["plan"]["batch"]["created"])
    models = _scheduled(items, contract, cutoff_ns)
    for check in checks:
        owner.bridge.check_snapshot(check, "TURN_RECEIPT_CHANGED")
    return dict(scheduled=items, models=models)


def _scheduled(items, contract, cutoff):
    from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
        accounting_decimal_context_v1,
    )

    streams = {}
    examples = {}
    groups = set()
    runs = set()
    previous = 0
    scope = None
    excluded = []
    seen = set()
    sequence = {}
    contextual = any("quotes" in item for item in items)
    require(not contextual or all("quotes" in item for item in items), "PARTIAL_HISTORY")
    for item in items:
        plan, model = item["plan"], item["model"]
        batch = plan["batch"]
        c = model["contract"]
        spec = c["contract"]
        s = batch["scope"]
        if scope is None:
            scope = s
        name = batch["session"]
        match = re.fullmatch(r"scheduled-([1-9][0-9]*)-s2", name)
        require(
            match
            and match[1] not in runs
            and match[1] not in study.EXCLUDED
            and match[1] != "49845966406"
            and batch["slot"] == 2
            and batch["projection"] not in groups
            and pin(batch["projection"])
            and name == model["session"]
            and s == scope
            and digest(plan) == model["study"]
            and model["schema"] == "scheduled_turn_net.v1"
            and plan["schema"] == "scheduled_double_play.v1"
            and plan["authority"] == model["authority"] == "NONE"
            and plan["productive_apply_authorized"] is model["productive_apply_authorized"] is False
            and previous
            < batch["created"]
            <= batch["completed"]
            <= plan["frozen_at"]
            <= model["frozen_at"]
            and ns(model["frozen_at"]) < cutoff
            and model["admission"] == batch["admission"]
            and model["horizon_seconds"]
            == registration.protocol(registration.REOPEN)["change"]["outcome"]["primary_seconds"],
            "SCHEDULED",
        )
        require(
            batch["instrument"] == c["binding"]["instrument_id"]
            and batch["native"] == c["binding"]["venue_native_id"]
            and contract["instrument"] == spec.get("symbol", batch["instrument"])
            and s["implementation"] == c["revision"]
            and s["currency"] == spec["quote_currency"] == contract["currency"]
            and D(s["fee"]) == D(contract["taker"])
            and digest(spec) == contract["spec"],
            "SCHEDULED_SCOPE",
        )
        previous = batch["completed"]
        groups.add(batch["projection"])
        runs.add(match[1])
        used = set()
        rows = {r["decision"]: r for r in batch["rows"]}
        require(len(rows) == len(batch["rows"]) and set(model["arms"]) == {"LONG", "SHORT"}, "ROWS")
        for side, arm in model["arms"].items():
            for sample in arm["samples"]:
                row = rows[sample["decision"]]
                w = row["windows"]["60"]
                with accounting_decimal_context_v1():
                    nominal = abs(D(row["target"])) * D(spec["contract_size"]) * D(row["mark"])
                    require(
                        sample["learning"] == row["parent"]
                        and row["parent"] not in seen
                        and row["source_episode"] == sample["source"]
                        and sample["episode"] == row["episode"]
                        and row["features"]["action"] == "TURN"
                        and side == ("LONG" if D(row["target"]) > 0 else "SHORT")
                        and w["status"] == "MEASURED"
                        and w["label"] == "BOOKED_TURN"
                        and batch["created"]
                        <= row["observed"]
                        <= row["stamp"]
                        < w["known_at"]
                        == sample["known_at"]
                        <= batch["completed"]
                        and nominal == D(sample["nominal"]) > 0
                        and sample["net"] == w["turn_minus_exit"]
                        and D(sample["net_fraction"]) == D(sample["net"]) / nominal,
                        "SCHEDULED_SAMPLE",
                    )
                seen.add(row["parent"])
                used.add(row["decision"])
                state = streams.setdefault(
                    side, online.initial("TURN_MINUS_CLOSE", digest([contract, s, side]))
                )
                examples.setdefault(side, []).append(
                    (
                        name,
                        ns(row["observed"]),
                        ns(sample["known_at"]),
                        float(row["features"]["spread_bps"]),
                        float(sample["net_fraction"]),
                        digest(sample),
                    )
                )
                streams[side] = online.learn(
                    state,
                    float(row["features"]["spread_bps"]),
                    float(sample["net_fraction"]),
                    ns(sample["known_at"]),
                    digest(sample),
                )
        if contextual:
            _sequences(item, contract, sequence)
        excluded.extend(
            [name, k, r["windows"]["60"]["status"]]
            for k, r in rows.items()
            if r["features"]["action"] == "TURN" and k not in used
        )
    require(streams, "NO_LABEL")
    streams = {side: online.tune_development(v, examples[side]) for side, v in streams.items()}
    return sealed(
        dict(
            versions=streams,
            training=digest(items),
            groups=sorted(groups),
            runs=sorted(runs),
            excluded=excluded,
            contract=digest(contract),
            unit=spec["contract_size"],
            horizon=60,
            methods=list(online.METHODS + (attention.METHODS if contextual else ())),
            **(dict(sequence=sequence) if contextual else {}),
        )
    )


def _sequences(item, contract, states):
    """Split at changes of position. Learn only from the development owner's
    admitted sample set, with one terminal forecast per certified reversal.
    """
    from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
        accounting_decimal_context_v1,
    )

    batch = item["plan"]["batch"]
    model = item["model"]
    cut = ns(batch["completed"])
    known = ns(model["frozen_at"])
    paths = {"LONG": [], "SHORT": []}
    labels = {"LONG": [], "SHORT": []}
    samples = {v["decision"]: v for arm in model["arms"].values() for v in arm["samples"]}
    position = None
    seen = set()
    last = 0
    for row, q in zip(batch["rows"], item["quotes"], strict=True):
        with accounting_decimal_context_v1():
            spread = (D(q["ask"]) - D(q["bid"])) * 10000 / D(q["mark"])
            require(
                q["key"] == row["decision"]
                and ns(batch["created"])
                <= q["book_time"]
                <= q["known"]
                == ns(row["observed"])
                <= cut
                and q["known"] > last
                and D(row["old"]) == D(q["held"])
                and D(row["mark"]) == D(q["mark"])
                and spread == D(row["features"]["spread_bps"])
                and abs((q["known"] - q["book_time"]) / 10**9 - row["features"]["book_age_seconds"])
                < 1e-6,
                "QUOTE_BINDING",
            )
        last = q["known"]
        side = "LONG" if D(q["held"]) < 0 else "SHORT"
        if row["episode"] != position:
            require(row["episode"] not in seen, "EPISODE")
            seen.add(row["episode"])
            position = row["episode"]
            direction = side
            paths[side].append([])
        require(position and direction == side, "DIRECTION")
        path = paths[side][-1]
        path.append(q)
        if q["key"] in samples:
            require(
                row["features"]["action"] == "TURN" and (D(row["target"]) > 0) == (side == "LONG"),
                "TURN",
            )
            labels[side].append(
                (path[-attention.memory.LIMIT :], float(samples.pop(q["key"])["net_fraction"]))
            )
    require(not samples, "LABELS")
    for side, series in paths.items():
        if not series:
            continue
        key = digest([contract, batch["scope"], side])
        previous = states.get(side) or attention.initial("PAPER", key)
        states[side] = attention.advance(
            previous, paths=series, labels=labels[side], at=known, receipt=digest(item)
        )
