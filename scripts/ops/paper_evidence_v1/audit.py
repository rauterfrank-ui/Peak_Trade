"""Independent cold verification of host decisions. Never approve a follow-up."""

from scripts.ops import offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import checked, digest, require, retain, workspace
from scripts.ops.offline_flat_paper_v1 import Account, accounting_decimal_context_v1
from .measurement import opening
from .series import paper_coverage, starts_measurement


def read_results(folder, order, body, points):
    """Bind the start marker to the first qualifying readback, even on replay."""
    sequences = body["sequences"]
    require(len(points) == len(body["results"]), "COUNT")
    require(
        len(points) == len(sequences)
        and all(type(n) is int and 0 <= n < body["completion"]["count"] for n in sequences)
        and sorted(set(sequences)) == sequences,
        "SEQUENCE",
    )
    observing = order["arm"] == "wait" and order["development"] is None
    key = previous = digest(order)
    events = []
    anchor = None
    for i, point in enumerate(points):
        pin = body["results"][i]
        seq = body["sequences"][i]
        event = checked(folder / f"{seq}.result", pin)
        packet = checked(folder / f"{seq}.packet", event["packet"])
        original = checked(folder / f"{seq}.input", event["input"])
        require(
            event["previous"] == previous
            and packet["point"] == point
            and packet["bodies"] == original["bodies"]
            and original["order"] == key
            and original["market"] == {k: v for k, v in point.items() if k != "booked"},
            "INPUT",
        )
        previous = pin
        if anchor is None and starts_measurement(event["result"], observing=observing):
            anchor = i
        events.append(dict(point=point, **event))
    start = body["start"]
    require(
        anchor is not None
        and body["results"][anchor] == start["result"]
        and points[anchor]["booked"] <= start["wall"]
        and (anchor + 1 == len(points) or start["wall"] <= points[anchor + 1]["received"]),
        "START_RESULT",
    )
    return events


@accounting_decimal_context_v1()
def certify(root, release, request, *, signatures, end_signatures, account_root):
    workspace(root)
    o = release.order
    key = digest(o)
    folder = root / "capture" / key
    plan = checked(root / "plan.json", o["plan"])
    release.verify(plan, o["session"])
    report = _host_report(folder, release, request, signatures, end_signatures, account_root)
    return retain(folder / "host.json", report)


@accounting_decimal_context_v1()
def _host_report(folder, release, request, signatures, end_signatures, account_root):
    """Pure evidence calculation after the caller has verified its receiver and order."""
    o = release.order
    key = digest(o)
    body = checked(folder / "closure-request.json", request)
    roles = ("producer", "reviewer")
    study._signed(release.keys, signatures, roles, body)
    end = body["completion"]
    study._signed(release.keys, end_signatures, roles, end)
    require(
        body["order"] == key
        and body["authority"] == "NONE"
        and end == study.completion(o, end["head"], end["count"], end["at"])
        and release.current(end["at"])
        and account_root.name == o["session"]
        and account_root.resolve() == account_root,
        "CLOSURE",
    )
    checked(folder / "order.json", digest(dict(order=o, signatures=release.signatures)))
    points, first = study._points(folder, end)
    start = body["start"]
    checked(folder / "write-start.json", digest(start))
    events = read_results(folder, o, body, points)
    seen = set()
    consumed = False
    for event in events:
        point = event["point"]
        result = event["result"]
        require(
            result.get("orders_sent", 0) == result.get("permits_created", 0) == 0, "SIDE_EFFECT"
        )
        account = Account.from_durable_dict(event["account"])
        if result.get("fill") and result["status"] in ("FIRST_FILL_BOOKED", "NET_REVERSAL_BOOKED"):
            fill = result["fill"]
            require(fill["fill_id"] not in seen and fill["fill_id"] in account.fill_order, "FILL")
            seen.add(fill["fill_id"])
            if result["status"] == "FIRST_FILL_BOOKED":
                entry, _ = opening(account_root, result, o["lane"], point["native"])
                link = entry["measured_paper"]
                require(
                    o["arm"] != "wait"
                    and link["order"] == key
                    and link["input"] == event["input"]
                    and link["model"] == o["model"]
                    and entry["source_hashes"] == point["sources"],
                    "CONSUMER",
                )
                consumed = True
    import json

    window = body["window"]
    require(
        window == json.loads((account_root / "window.json").read_bytes()),
        "WINDOW",
    )
    audit = paper_coverage(
        o, window, first, start, end["at"], body["end_mono"], [p["booked"] for p in points]
    )
    require(audit == body["audit"] and audit["covered"] and end["at"] <= first + 7200, "INCOMPLETE")
    net, drawdown = study._account(events)
    return dict(
        order=key,
        request=request,
        signatures=signatures,
        end_signatures=end_signatures,
        source=o["source"],
        host_fills=len(seen),
        consumed_at_opening=consumed,
        net_booked=str(net),
        drawdown=str(drawdown),
        open_position=account.position is not None,
        points=digest(points),
        status="LEARNING_REVIEW_REQUIRED",
        authority="NONE",
    )


def assess(root, plan_key, development, releases, results, certificates):
    """Report consumption, decision divergence, and comparison independently."""
    report = study.compare(root, plan_key, development, releases, results)
    require(
        report["source"] == "PUBLIC" and set(certificates) == set(report["sessions"]), "SESSIONS"
    )
    evidence = {}
    for name, row in report["sessions"].items():
        o = releases[name].order
        cert = checked(root / "capture" / digest(o) / "host.json", certificates[name])
        from scripts.ops.scheduled_test_slots_v1 import manual

        require(
            certify(
                root,
                releases[name],
                cert["request"],
                signatures=cert["signatures"],
                end_signatures=cert["end_signatures"],
                account_root=manual.BASE / "receiver" / name,
            )
            == certificates[name],
            "HOST",
        )
        ref = results[name][o["arm"]]
        events, _, _ = study._read_arm(root, ref, o["arm"], o, o["model"])
        require(
            cert["order"] == digest(o) and cert["points"] == digest([v["point"] for v in events]),
            "TAPE",
        )
        evidence[name] = dict(
            host=certificates[name],
            consumed=cert["consumed_at_opening"],
            host_fills=cert["host_fills"],
            contrast=row["contrast"],
        )
    # Reopen the pinned evidence after the independent host checks. Never replace
    # a missing report or publish a verdict on inputs that have since changed.
    report = study.read_comparison(
        root,
        digest(report),
        plan_key=plan_key,
        development=development,
        releases=releases,
        results=results,
    )
    return retain(
        root / (digest(report) + ".host-comparison"),
        dict(
            report=digest(report),
            sessions=evidence,
            changed=report["changed"],
            proposal_only=report["proposal_only"],
            automatic_followup=False,
            authority="NONE",
        ),
    )
