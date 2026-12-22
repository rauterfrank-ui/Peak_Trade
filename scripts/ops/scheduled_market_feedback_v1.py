"""Research companion of the receiver-pinned original forecast. No dispatch or model override."""

from datetime import timedelta
from src.experiments import double_play_online_learning_v1 as online
from src.experiments import double_play_attention_v1 as attention
from src.experiments import scheduled_learning_cycle_v1 as cycle
from src.experiments.scheduled_core_learning_v1 import _z
from src.experiments.canonical_research_prepared_execution_v1 import publish_v1, read_v1
from src.experiments.scheduled_core_learning_v1 import _safe, _utc
from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
    market_ols_next_forecast_v1 as ols,
    offline_recorded_market_replay_v1 as recorded,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    exclusive_v1,
)

from src.experiments import double_play_uncertainty_v1 as uncertainty

HOUR = 3600 * 10**9


def _stream(base, plan):
    key = online.digest(ols._target_contract(plan["request"]))
    return key, _safe(base, "online-v1/" + key)


def _records(root, scope, cutoff=None):
    current = online.initial("MARK_LOG_RETURN", scope)
    rows = {}
    previous = None
    checkpoint = None
    for i, path in enumerate(sorted(root.glob("*.json")), 1):
        row = read_v1(_safe(root, path.name))
        if cutoff is not None and row["admitted"] >= cutoff:
            break
        key = row["start"]
        online.check(
            path.name == f"{i:016}.json"
            and row["slot"] == 1
            and key % HOUR == 0
            and key - HOUR not in rows
            and key + HOUR not in rows
            and key not in rows
            and key + 2 * HOUR <= row["known"] <= row["admitted"],
            "SEQUENCE",
        )
        # No fitting in the pre-dispatch path. Read the stored parameters and
        # validate the version chain. Replay the math in the settlement worker.
        version = row["after"]
        state = online.read(version, version["sha256"])
        online.check(
            state["parent"] == current["sha256"]
            and state["count"] == i
            and state["receipt"] == row["receipt"]
            and state["scope"] == scope
            and state["known_ns"] == row["admitted"] > current["body"]["known_ns"],
            "LINEAGE",
        )
        if cutoff is None:
            checked = online.learn(
                current, row["feature"], row["target"], row["admitted"], row["receipt"]
            )
            online.check(checked == version, "CHECKPOINT")
        if "context_after" in row:
            ref = row["context_after"]
            online.check(online.pin(ref) and row["context_before"] == previous, "CONTEXT_CHAIN")
            if cutoff is None:
                # Replay from the original observations outside the dispatch path.
                if checkpoint is None:
                    checkpoint = attention.initial("MARK", scope)
                checkpoint = _update(checkpoint, row)
                online.check(checkpoint["sha256"] == ref, "CONTEXT_CHECKPOINT")
            previous = ref
        else:
            online.check(previous is None, "CONTEXT_MISSING")
        current = version
        rows[key] = row
    if previous:
        stored = _weights(root, scope, previous)
        online.check(
            stored["body"]["known_ns"] == current["body"]["known_ns"]
            and stored["body"]["receipt"] == _receipt(next(reversed(rows.values())))
            and (checkpoint is None or checkpoint == stored),
            "CONTEXT_HEAD",
        )
    return current, rows


def _receipt(row):
    return online.digest({k: v for k, v in row.items() if k not in ("after", "context_after")})


def _update(before, row):
    path = row["context_rows"]
    return attention.advance(
        before,
        paths=[path],
        labels=[(path, row["target"])],
        at=row["admitted"],
        receipt=_receipt(row),
    )


def _context(plan, archive):
    request = plan["request"]
    start = _z(_utc(request["horizon_start_time_utc"]) - timedelta(hours=3))
    source, _ = recorded._load(
        archive,
        recorded._recorded_target_identity(request),
        start=start,
        count=2,
        cutoff=plan["forecast_at_utc"],
    )
    rows = attention.memory.bars(
        source["original_minute_rows"], _utc(plan["forecast_at_utc"]).value
    )
    return rows, dict(request, horizon_start_time_utc=start)


def _weights(root, scope, ref):
    if ref is None:
        return attention.initial("MARK", scope)
    online.check(online.pin(ref), "SEQUENCE_REF")
    packet = read_v1(_safe(root, "sequence/" + ref + ".json"))
    state = online.read(packet, ref)
    online.check(state["scope"] == scope and state["kind"] == "MARK", "SEQUENCE_SCOPE")
    return packet


def _head(rows):
    return next((v["context_after"] for v in reversed(rows.values()) if "context_after" in v), None)


def freeze(base, plan, archive, *, original=None):
    predictions, prior, scope, at = _freeze(base, plan, archive)
    if original is not None:
        predictions["uncertainty"] = uncertainty.freeze(
            scope,
            at,
            plan["prior_hour"],
            predictions,
            prior,
            original=original["mean"],
            sigma=original["sigma"],
            receipt=original["receipt"],
        )
    return predictions


def _freeze(base, plan, archive):
    scope, root = _stream(base, plan)
    at = _utc(plan["forecast_at_utc"]).value
    # Immutable atomic records. A simultaneous admission may finish after the
    # cutoff. Never let a reader take the sole development writer lock.
    version, rows = _records(root, scope, cutoff=at)
    # Use the same evidence-age ceiling as the original scheduled OLS owner.
    path, _ = _context(plan, archive)
    ref = _head(rows)
    if rows and at - max(r["known"] for r in rows.values()) > 48 * HOUR:
        return (
            dict(
                status="STALE",
                version=version["sha256"],
                context_parent=ref,
                context=dict(status="STALE", input=online.digest(path)),
            ),
            rows,
            scope,
            at,
        )
    model = _weights(root, scope, ref)
    return (
        dict(
            context_parent=ref,
            context=attention.predict(model, path, at),
            status="FROZEN",
            checkpoint=version,
            prediction=online.predict(version, plan["prior_hour"], at),
        ),
        rows,
        scope,
        at,
    )


def settle(base, plan, link, result, known, slot, archive, *, sigma=None):
    """Invoked only after source, role and calibration readback by the original owner."""
    scope, root = _stream(base, plan)
    start = _utc(plan["request"]["horizon_start_time_utc"]).value
    feature = plan["prior_hour"]
    target = result["realized"]
    cut = _utc(known).value
    at = _utc(result["evaluated"]).value
    frozen = link["online"]
    online.check(
        slot == plan["scope"]["slot"] and slot in (1, 4) and start + 2 * HOUR <= cut <= at, "ROLE"
    )
    errors = None
    if frozen["status"] == "FROZEN":
        v = frozen["checkpoint"]
        pred = online.predict(v, feature, _utc(plan["forecast_at_utc"]).value)
        online.check(v["body"]["scope"] == scope and pred == frozen["prediction"], "FREEZE")
        errors = {
            name: online.scalar(abs(target - y))
            for name, y in dict(pred["predictions"], original=link["mean"]).items()
        }
    report = dict(
        slot=slot,
        start=start,
        receipt=link["forecast"],
        feature=feature,
        target=target,
        known=cut,
        admitted=at,
        frozen=online.digest(frozen),
        absolute_errors=errors,
    )
    path_data = None
    if "context" in frozen:
        path_data, context_request = _context(plan, archive)
        pinned = _weights(root, scope, frozen["context_parent"])
        if frozen["status"] == "STALE":
            checked = dict(status="STALE", input=online.digest(path_data))
        else:
            checked = attention.predict(pinned, path_data, _utc(plan["forecast_at_utc"]).value)
        online.check(checked == frozen["context"], "CONTEXT_REPLAY")
        report.update(
            context_state=checked["status"],
            context_errors={
                name: online.scalar(abs(target - y))
                for name, y in checked.get("predictions", {}).items()
            },
        )
    if "uncertainty" in frozen:
        issued = _utc(plan["forecast_at_utc"]).value
        _, prior = _records(root, scope, cutoff=issued)
        calibration = uncertainty.freeze(
            scope,
            issued,
            feature,
            frozen,
            prior,
            original=link["mean"],
            sigma=sigma,
            receipt=link["forecast"],
        )
        online.check(calibration == frozen["uncertainty"], "UNCERTAINTY_REPLAY")
        report["distribution"] = uncertainty.measure(calibration, target, prior)
    if slot == 4:
        return dict(report, training=False, after=None)
    if path_data is not None:
        # Never fit even the auxiliary head on an independent target bar.
        cycle._bar_roles(base, [(context_request, "DEVELOPMENT")], register=True)
        report["context_rows"] = path_data
    with exclusive_v1(_safe(root, ".lock")):
        current, rows = _records(root, scope)
        if start in rows:
            old = rows[start]
            if path_data is not None:
                report["context_before"] = old["context_before"]
            online.check(
                {k: v for k, v in old.items() if k not in ("after", "context_after")} == report,
                "CONFLICT",
            )
            if path_data is not None:
                saved = _weights(root, scope, old["context_after"])
                online.check(saved["body"]["receipt"] == online.digest(report), "CONTEXT_RECEIPT")
                report["context_after"] = old["context_after"]
            after = old["after"]
        else:
            online.check(all(abs(start - k) >= 2 * HOUR for k in rows), "OVERLAP")
            after = online.learn(current, feature, target, at, link["forecast"])
            if path_data is not None:
                report["context_before"] = _head(rows)
                before = _weights(root, scope, report["context_before"])
                new = _update(before, report)
                ref = new["sha256"]
                publish_v1(_safe(root, "sequence/" + ref + ".json"), new)
                online.check(_weights(root, scope, ref) == new, "CONTEXT_STORE")
                report["context_after"] = ref
            path = _safe(root, f"{len(rows) + 1:016}.json")
            row = dict(report, after=after)
            publish_v1(path, row)
            online.check(read_v1(path) == row, "STORE")
    parent = online.initial("MARK_LOG_RETURN", scope)
    for row in rows.values():
        if row["after"]["sha256"] == after["body"]["parent"]:
            parent = row["after"]
    online.check(parent["sha256"] == after["body"]["parent"], "PARENT_READBACK")
    changed = any(
        parent["body"][key] != after["body"][key]
        for key in ("linear", "network", "ols", "adaptive")
    )
    return dict(
        report,
        training=True,
        before=parent["sha256"],
        parameters_changed=changed,
        after=after["sha256"],
    )
