"""I09. Two causal reads of one archived Paper packet. No account or model-store writes."""

from collections import Counter
from decimal import Context, Decimal as D, localcontext
import heapq
from math import isfinite

from src.experiments import double_play_feedback_v1 as feedback
from src.experiments import double_play_forecast_v1 as model
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed


def require(ok, reason):
    if not ok:
        raise ValueError("FORECAST_LOOP_" + reason)


def _clock(t):
    return type(t) in (float, int) and isfinite(t) and t > 0


def _history(version):
    """Deserialize each side independently. Never borrow the current in-memory fit."""
    return [dict(s, net_fraction=D(s["net_fraction"])) for s in version["samples"]]


def _version(samples, previous, score):
    return sealed(
        dict(
            samples=[dict(s, net_fraction=str(s["net_fraction"])) for s in samples],
            state=feedback.state(samples),
            previous=previous,
            scored_before_update=score,
        )
    )


def _predict(entry, seconds, versions, key):
    state = read(versions[key], key)
    samples = _history(state)
    frozen = model.freeze(entry, seconds, samples)
    require(feedback.state(samples) == state["state"], "STATE")
    return dict(version=key, frozen=frozen)


def _observe(packet, seconds, versions, head):
    # No target, account disposition, actual fill or next packet at this interface.
    entry = model.inputs(packet)
    current = read(versions[head], head)
    previous = current["previous"]
    return sealed(
        dict(
            entry=entry,
            seconds=seconds,
            latest=current["samples"][-1]["decision"] if previous else None,
            included=_predict(entry, seconds, versions, head),
            omitted=_predict(entry, seconds, versions, previous) if previous else None,
        )
    )


def _consume(case, snapshot, anchor):
    # The only use of the simulated fill clock before scoring is the owner's cutoff check.
    view = read(snapshot, anchor)
    require(view["entry"] == model.inputs(case["packet"]), "IDENTITY")
    result = {}
    for name in ("included", "omitted"):
        if view[name]:
            frozen = view[name]["frozen"]
            choices = model.consume(case, frozen)
            result[name] = dict(frozen=frozen, choices=choices, fill=case["fill_cutoff"])
    return result


def _settle(item, source, target, versions, heads):
    snapshot = read(item["freeze"], item["anchor"])
    entry = snapshot["entry"]
    side = entry["side"]
    key = heads[side]
    state = read(versions[key], key)
    rows = item["reads"]
    current = rows["included"]
    sample = model.settle(current, target, source)
    scores = current["scores"].get("base")
    net = D(target["turn_minus_exit"]) if sample else None
    old = rows.get("omitted")
    delta = None
    if old:
        require(model.settle(old, target, source) == sample, "WINDOW")
        delta = dict(
            parent=snapshot["latest"], **feedback.compare(item["without_last"], item["read"], net)
        )
        if delta["paired"] and sample:
            prior = old["scores"]["base"]
            item["brier_reduction"] = str(D(prior["brier"]) - D(scores["brier"]))
            require(
                D(delta["error_reduction"])
                == D(prior["absolute_error"]) - D(scores["absolute_error"])
                and D(delta["net_effect"]) == D(scores["chosen_net"]) - D(prior["chosen_net"]),
                "ERROR",
            )
    item.update(change=delta, update=None)
    if sample:
        # A different prediction may have matured between this freeze and receipt.
        history = _history(state)
        require(not history or history[-1]["known"] < sample["known"], "AMBIGUOUS_RECEIPT")
        version = _version(history + [sample], key, scores)
        new = version["sha256"]
        versions[new] = version
        heads[side] = new
        item["update"] = dict(before=key, after=new, known=sample["known"])


_FIELDS = set(
    """session instrument currency decision episode observed trigger old target
trigger_cm trigger_distance mark execution_mark trigger_mark book_time spread_bps unit
fee_rate book funding_deadline close_cash turn_cash review""".split()
)


def _check_packet(p, source, first, last):
    require(set(p) == _FIELDS, "FIELDS")
    review = p["review"]
    require(
        review is None
        or (
            set(review)
            == {"c1", "confirmed", "counter_move", "distance", "event", "mark_sha256", "reference"}
            and review["confirmed"] is True
            and _clock(review["event"])
            and review["event"] <= p["observed"]
        ),
        "REVIEW",
    )
    require(
        all(p[k] == first[k] for k in ("session", "instrument", "currency", "unit", "fee_rate"))
        and source["role"] == "EXIT"
        and source["cohort"] == "COMMON_EXIT"
        and all(
            p[k] == source[k] for k in ("decision", "observed", "old", "target", "mark", "episode")
        )
        and p["trigger_cm"] == source["counter"]
        and p["trigger_distance"] == source["distance"]
        and p["book"] == source["book_sha256"]
        and p["book_time"] == source["book"]
        and p["funding_deadline"] == source["deadline"],
        "SOURCE",
    )
    require(
        all(_clock(p[k]) for k in ("trigger", "book_time", "observed", "funding_deadline"))
        and _clock(source["stamp"])
        and last < p["observed"] < source["stamp"],
        "ORDER",
    )


def replay(packets, sources, targets, seconds):
    """Replay one diagnostic session with a separate receipt queue per horizon."""
    require(packets and type(seconds) is int and seconds in model.signal.dp.HORIZONS, "SCOPE")
    with localcontext(Context(prec=28)):
        initial = _version([], None, None)
        root = initial["sha256"]
        versions = {root: initial}
        heads = dict(LONG=root, SHORT=root)
        pending = []
        rows = {}
        last = 0

        def drain(until):
            while pending and (until is None or pending[0][0] < until):
                _, decision, source, target = heapq.heappop(pending)
                _settle(rows[decision], source, target, versions, heads)

        for p, source, target in zip(packets, sources, targets, strict=True):
            _check_packet(p, source, packets[0], last)
            last = source["stamp"]
            decision = p["decision"]
            require(decision and decision not in rows, "DUPLICATE")
            drain(p["observed"])
            head = heads[model.inputs(p)["side"]]
            snapshot = _observe(p, seconds, versions, head)
            anchor = snapshot["sha256"]
            case = dict(status="COMMON_EXIT", divergence=None, packet=p, fill_cutoff=last)
            reads = _consume(case, snapshot, anchor)
            item = dict(
                freeze=snapshot,
                anchor=anchor,
                reads=reads,
                read=feedback.read_choice(case, reads["included"]["frozen"], "base"),
                without_last=feedback.read_choice(case, reads["omitted"]["frozen"], "base")
                if "omitted" in reads
                else None,
                brier_reduction=None,
            )
            rows[decision] = item
            if target["window_status"] == "MEASURED":
                known = target["known_at"]
                w = source["windows"][str(seconds)]
                require(
                    _clock(known)
                    and known >= last + seconds
                    and _clock(w["book_time"])
                    and _clock(w["receipt"])
                    and w["book_time"] < p["funding_deadline"],
                    "RECEIPT",
                )
                heapq.heappush(pending, (known, decision, source, target))
            else:
                _settle(item, source, target, versions, heads)
        drain(None)
        # Build forward links only after closing the trace. They cannot enter a freeze.
        uses = {k: dict(first_read=None, latest_for=[]) for k, r in rows.items() if r["update"]}
        for decision, r in rows.items():
            parents = r["reads"]["included"]["frozen"]["body"]["training"]
            for parent in parents:
                use = uses[parent["decision"]]
                if use["first_read"] is None:
                    use["first_read"] = decision
            if parents:
                uses[parents[-1]["decision"]]["latest_for"].append(decision)
        return dict(
            versions=versions,
            heads=heads,
            rows=rows,
            uses=uses,
            summary=summary(list(rows.values())),
        )


def summary(items):
    def selected(name):
        return [r for r in items if r["change"] and r["change"][name]]

    paired = selected("paired")
    scored = [r for r in paired if r["brier_reduction"] is not None]
    changed = selected("choice_changed")
    disjoint = []
    for r in scored:
        target = r["reads"]["included"]["target"]
        if (
            not disjoint
            or target["observed"] > disjoint[-1]["reads"]["included"]["target"]["known_at"]
        ):
            disjoint.append(r)

    def metrics(group):
        return {
            key: model._metrics([r["reads"][key] for r in group], "base")
            for key in ("omitted", "included")
        }

    def direction(values):
        return dict(
            better=sum(x > 0 for x in values),
            equal=sum(x == 0 for x in values),
            worse=sum(x < 0 for x in values),
        )

    return dict(
        total=len(items),
        windows=dict(Counter(r["reads"]["included"]["target"]["window_status"] for r in items)),
        measured=sum(bool(r["update"]) for r in items),
        predicted=sum(r["read"]["estimate"] is not None for r in items),
        scored=sum("base" in r["reads"]["included"]["scores"] for r in items),
        distinct_latest=len({r["change"]["parent"] for r in items if r["change"]}),
        paired=len(paired),
        estimate_changed=len(selected("estimate_changed")),
        choice_changed=[r["freeze"]["body"]["entry"]["decision"] for r in changed],
        paired_scored=len(scored),
        absolute_error=direction([D(r["change"]["error_reduction"]) for r in scored]),
        brier=direction([D(r["brier_reduction"]) for r in scored]),
        comparison=metrics(scored),
        nonoverlapping=dict(
            decisions=[r["freeze"]["body"]["entry"]["decision"] for r in disjoint],
            comparison=metrics(disjoint),
        ),
    )


def reconcile(result, item):
    """Reconstruct the original Step 21 loop A fields, including overlapping windows."""
    frozen = item["freeze"]["body"]
    entry = frozen["entry"]
    row = item["reads"]["included"]

    def state(key):
        return read(result["versions"][key], key)["state"]

    update = item["update"]
    previous = item["change"]
    a = dict(
        before=state(frozen["included"]["version"]),
        observed=entry["observed"],
        side=entry["side"],
        nominal=entry["nominal"],
        measured_net=row["target"].get("turn_minus_exit"),
        read=item["read"],
        score=row["scores"].get("base"),
        after=None,
        previous=None,
        known=row["target"].get("known_at"),
    )
    if previous:
        a["previous"] = dict(**previous, without_last=item["without_last"])
        parent = result["rows"][previous["parent"]]["update"]
        require(
            parent["after"] == frozen["included"]["version"]
            and parent["before"] == frozen["omitted"]["version"]
            and parent["known"] < entry["observed"],
            "PARENT",
        )
    if update:
        a.update(at_settlement=state(update["before"]), after=state(update["after"]))
    return a
