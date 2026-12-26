"""Read-only, externally pinned audit of signed FLAT fixtures and a paired holdout.

Logical observation and seal times are not filesystem commit timestamps.
Only the registered Paper consumer can demonstrate a change of action.
This reader neither fits a replacement model nor extends a calendar.
"""

from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.ops import offline_flat_originals_v1 as originals
from scripts.ops import offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import checked, digest, require
from scripts.ops.paper_evidence_v1 import feedback
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    PaperLiquidityPolicyV1,
    XperpPaperSlotV1,
    bind_zkp_paper_market_v1,
)
from src.ops.opening_funding_ws_v1 import restore_receipt


def _snapshot(root):
    originals.workspace(root)
    files = {}
    for path in (root, *root.rglob("*")):
        require(not path.is_symlink() and not path.stat().st_mode & 0o222, "READ_ONLY")
        if not path.is_dir():
            require(path.is_file() and path.stat().st_nlink == 1, "ARCHIVE")
            files[str(path.relative_to(root))] = sha256(path.read_bytes()).hexdigest()
    return digest(files)


def _sample(row, previous):
    point = row["point"]
    require(point is not None and row["rejection"] is None, "FIXTURE_POINT")
    native = point["native"]
    slot = XperpPaperSlotV1(point["lane"], native.split("-")[0], native.split("-")[-1])
    require(slot.native_id == native and slot.instrument_id == point["instrument"], "INSTRUMENT")
    policy = PaperLiquidityPolicyV1(
        **{k: v if k == "adv_days" else Decimal(v) for k, v in point["policy"].items()}
    )
    bodies = {k: bytes.fromhex(v) for k, v in row["bodies"].items()}
    receipts = {}
    for k, data in point["receipts"].items():
        require(
            data["transport_class"] == "FIXTURE"
            and sha256(bodies[k]).hexdigest() == data["body_sha256"],
            "FIXTURE_BODY",
        )
        receipts[k] = restore_receipt(
            k, {key: value for key, value in data.items() if key != "payload"}, bodies[k]
        )
    market = bind_zkp_paper_market_v1(
        receipts,
        policy=policy,
        observed_unix=row["received"],
        slot=slot,
        previous_market=previous,
        original_bodies=bodies,
    )
    sample = originals.Sample(market, point["reviewed"], point["booked"])
    require(digest(sample.evidence()) == digest(point), "REBUILD")
    return sample


def _capture(root, plan, anchors, name, key):
    require(study.is_digest_v1(key), "ORDER")
    folder = root / "capture" / key
    record = originals.study.read_v1(folder / "order.json")
    order = record["order"]
    require(
        digest(order) == key
        and order["source"] == "FIXTURE"
        and "batch" not in order
        and order["lane"] == anchors["lane"]
        and order["assignments"] == digest([]),
        "SCOPE",
    )
    release = study.Release(
        anchors["keys"],
        order,
        record["signatures"],
        anchors["journal"],
        anchors["revision"],
        anchors["revision"],
    )
    end = originals.study.read_v1(folder / "end.json")
    body = end["body"]
    require(
        type(body["count"]) is int
        and body["count"] > 0
        and len(list(folder.glob("*.packet"))) == body["count"],
        "INVENTORY",
    )

    def packets():
        prior = None
        for i in range(body["count"]):
            row = originals.study.read_v1(folder / f"{i}.packet")
            sample = _sample(row, prior)
            yield study.Packet(i, row["received"], sample)
            prior = sample.market
        yield study.End(body["at"], end["signatures"])

    stream = study.Stream(root, plan, name, packets(), release)
    samples = list(stream)
    require(samples and stream.covered(samples, samples[0].booked, stream.first + 7200), "COVERAGE")
    return release, samples, stream


def _development(root, plan, anchors, proof):
    folder = root / "feedback"
    prior = plan["target"]["registered"]
    parent = None
    rows = []
    models = []
    trace = []
    for name, link in zip(plan["development"], proof["history"], strict=True):
        step = checked(folder / (name + ".step"), anchors["steps"][name])
        release, samples, stream = _capture(root, plan, anchors, name, link["order"])
        first = samples[0]
        require(
            release.order["arm"] == "wait"
            and release.order.get("model") is None
            and release.order["lineage"] is None
            and prior < first.market.market_event_unix
            and stream.end < plan["target"]["holdout"],
            "PARTITION",
        )
        receipt, timing = originals.observation_from_points(
            plan, name, [s.evidence() for s in samples]
        )
        require(receipt["row"] is not None and receipt["row"]["known"] <= stream.end, "UNMEASURED")
        # Reconstruct the original card from the signed raw book before adding
        # this session's observation. Never compare two different decision cuts.
        available = models[-2:]
        predictions = feedback._forecast(plan, name, first, available)
        feedback.check_forecast(plan, first.evidence(), available, predictions)
        forecast = dict(
            plan=anchors["plan"],
            parent=parent,
            decision=link["decision"],
            session=name,
            prior_end=prior,
            reviewed=first.reviewed,
            action="OBSERVE",
            predictions=predictions,
            authority="NONE",
        )
        checked(folder / (name + ".forecast"), digest(forecast))
        rows.append(receipt["row"])
        version = step["model"]
        if len(rows) == 1:
            require(version is None, "SEED")
        else:
            require(study.is_digest_v1(version), "MODEL")
            model = originals.study.read_v1(folder / (version + ".model"))
            originals.verify_estimates(plan["target"], rows, model)
            require(version == model["version"], "VERSION")
            models.append(model)
        expected = dict(
            plan=anchors["plan"],
            parent=parent,
            population=proof["population"],
            link=link,
            end=stream.end,
            observation=digest(receipt),
            forecast=digest(forecast),
            model=version,
            authority="NONE",
            automatic_followup=False,
        )
        require(digest(expected) == digest(step), "STEP")
        reads = [
            dict(
                version=p["model"],
                known=m["versions"][-1]["known"],
                gross=p["gross"],
                net_fraction=p["net_fraction"],
                above_cost=p["above_cost"],
                card=p["card"]["sha256"],
            )
            for p, m in zip(predictions, available, strict=True)
        ]
        trace.append(
            dict(
                session=name,
                order=link["order"],
                forecast=step["forecast"],
                observation=step["observation"],
                parent=parent,
                step=digest(step),
                decision=link["decision"],
                source=receipt["source"],
                action="OBSERVE",
                event=first.market.market_event_unix,
                book=first.market.book_event_unix,
                reviewed=first.reviewed,
                reads=reads,
                cost_test_changed=len(reads) == 2
                and reads[0]["above_cost"] != reads[1]["above_cost"],
                timing=timing,
                seal=link["seal"],
                closed=stream.end,
                model=version,
                estimate=models[-1]["versions"][-1] if version else None,
            )
        )
        parent = digest(step)
        prior = stream.end
    require([m["version"] for m in models[-2:]] == proof["versions"], "HISTORY")
    for row, successor in zip(trace[1:-1], trace[2:], strict=True):
        require(successor["reads"][-1]["version"] == row["model"], "CONSUMPTION")
        row["next_read"] = successor["session"]
    return trace, models[-2:]


def _check_cards(plan, name, samples, rows):
    """Reprice a single opening episode in an isolated Paper book."""
    with TemporaryDirectory() as temp:
        cards = feedback.paper.Arm(Path(temp).resolve(), name, plan, samples[0].market, None).cards
        opened = False
        for sample, row in zip(samples, rows, strict=True):
            if opened:
                require(
                    study._prediction(row) is None
                    and row["result"]["status"] != "FIRST_FILL_BOOKED",
                    "SECOND_OPENING",
                )
                continue
            market = feedback.paper.decision_market(sample, cards.market)
            version = cards.update_v1(market, now=sample.reviewed)
            result = row["result"]
            prediction = study._prediction(row)
            if prediction is not None:
                limit = Decimal(prediction["limit"])
                card = cards.entry_card_v1()
                lane = market.slot.lane_id
                review = feedback.paper.review_entry_cards_v1({lane: card}, now=sample.reviewed)[
                    lane
                ]
                capacity = review["sides"][plan["target"]["side"]]
                qty = min(limit, Decimal(capacity["capacity_contracts"]))
                expected = feedback.compare_entry_card_v1(
                    card,
                    now=sample.reviewed,
                    side=plan["target"]["side"],
                    quantity_contracts=qty,
                    horizon_minutes=plan["target"]["minutes"],
                )
                require(
                    prediction["authority"] == expected["body"]["authority"] == "NONE"
                    and digest(expected) == digest(prediction["card"])
                    and prediction["valid_until"] == version["valid_until_unix"]
                    and sample.booked < prediction["valid_until"]
                    and capacity["capacity_admitted"]
                    and Decimal(capacity["minimum_contracts"])
                    <= qty
                    <= limit
                    <= Decimal(plan["limit"]),
                    "REPRICE",
                )
            if result["status"] == "FIRST_FILL_BOOKED":
                require(
                    prediction
                    and prediction["choice"] == "ENTER"
                    and result["fill"]["quantity"]
                    == prediction["card"]["body"]["quantity_contracts"],
                    "ENTRY",
                )
                opened = True
                continue
            if result["status"] == "WAITING_FOR_LIQUID_MARKET":
                cards.defer_entry_v1(result["entry_review"])
            else:
                cards.complete_v1(result)


def _holdout(root, plan, anchors, models, capture):
    name = anchors["holdout"]
    require(name in plan["comparison"] and set(anchors["results"]) == set(study.ARMS), "HOLDOUT")
    release, samples, stream = capture
    order = release.order
    require(
        order["development"] == anchors["development"]
        and order["lineage"] == anchors["lineage"]
        and plan["target"]["holdout"] < samples[0].market.market_event_unix,
        "HOLDOUT",
    )
    events = {}
    arms = {}
    for arm, model in zip(study.ARMS, [None, *models], strict=True):
        ref = anchors["results"][arm]
        version = model["version"] if model else None
        rows, closure, stats = study._read_arm(root, ref, arm, order, version)
        require(closure["seal"] == stream.seal and closure["covered"], "TAPE")
        study.audit_capture(root, release, plan, closure, rows)
        settings = checked(root / ref["folder"] / "session.json", ref["folder"])
        require(
            settings["authority"] == "NONE"
            and settings["turn_key"] is None
            and settings["revoked_at"] is None
            and settings["assignment_key"] is None
            and settings["tape"] == anchors["order"],
            "SETTINGS",
        )
        if model:
            _check_cards(plan, name, samples, rows)
        observed = []
        for i, row in enumerate(rows):
            p = study._prediction(row)
            if p is None:
                continue
            point = row["point"]
            require(
                model
                and p["model"] == version
                and p["session"] == name
                and p["plan"] == plan["target"]
                and p["standard_error"] == model["versions"][-1]["standard_error"]
                and p["gross"] == model["versions"][-1]["gross"]
                and p["card"]["body"]["decision_unix"] == point["reviewed"]
                and model["versions"][-1]["known"] < point["event"],
                "CONSUMER",
            )
            fill = row["result"].get("fill")
            if fill:
                require(
                    fill["instrument_id"] == plan["target"]["native"]
                    and fill["side"] == plan["target"]["side"]
                    and point["reviewed"] <= fill["event_time_unix"] <= point["booked"]
                    and fill["fill_id"] in row["account"]["fill_order"],
                    "FILL",
                )
            observed.append(
                dict(
                    index=i,
                    read=point["reviewed"],
                    card=p["card"]["sha256"],
                    limit=p["limit"],
                    quantity=p["card"]["body"]["quantity_contracts"],
                    total_cost_quote=p["card"]["body"]["total_cost_quote"],
                    gross=p["gross"],
                    choice=p["choice"],
                    net_quote=p["expected_net_quote"],
                    status=row["result"]["status"],
                    fill=row["result"].get("fill"),
                )
            )
        require(bool(observed) == (model is not None), "NO_READER")
        require(
            all(
                r["account"]["contract"] == r["point"]["contract"]
                and r["account"]["contract"]["quote_currency"] == plan["quote"]
                for r in rows
            ),
            "CONTRACT",
        )
        events[arm] = rows
        arms[arm] = dict(
            version=version, reads=observed, account=stats, position=rows[-1]["account"]["position"]
        )
    contrast = study._contrast(events["before"], events["after"])
    return dict(
        session=name,
        order=anchors["order"],
        seal=stream.seal,
        results=anchors["results"],
        arms=arms,
        contrast=contrast,
        action_change=contrast["first_action_change"] is not None,
    )


@study.accounting_decimal_context_v1()
def audit(root, anchors, *, trusted):
    """The reviewer pins keys, study identity, every step and the held-out results outside root."""
    require(digest(anchors) == trusted, "ANCHORS")
    snapshot = _snapshot(root)
    with originals.verify_existing():
        plan = checked(root / "plan.json", anchors["plan"])
        target = plan["target"]
        names = plan["development"]
        originals.check_design(
            plan["revision"],
            names,
            plan["comparison"],
            plan["replication"],
            *[Decimal(plan[k]) for k in ("minimum_delta", "max_drawdown", "uncertainty", "limit")],
        )
        require(
            len(names) >= 5
            and set(names) == set(anchors["steps"])
            and plan["schema"] == "offline_flat_calendar.v1"
            and plan["revision"] == anchors["revision"]
            and target["instrument"] == anchors["instrument"]
            and target["side"] == anchors["side"]
            and target["authority"] == plan["authority"] == "NONE"
            and study.is_digest_v1(anchors["development"]),
            "PLAN",
        )
        dev = anchors["development"]
        proof = checked(root / (dev + ".lineage"), anchors["lineage"])
        manifest = checked(root / "development.json", dev)
        require(
            manifest["authority"] == "NONE"
            and len(manifest["versions"]) == 2
            and all(study.is_digest_v1(k) for k in manifest["versions"])
            and set(manifest["originals"]) == set(names)
            and all(study.is_digest_v1(item["order"]) for item in proof["history"]),
            "INVENTORY",
        )
        versions = originals.models(root, anchors["plan"], dev)
        capture = _capture(root, plan, anchors, anchors["holdout"], anchors["order"])
        release, samples, _ = capture
        require(
            release.order["lineage"] == anchors["lineage"] and release.order["development"] == dev,
            "LINEAGE",
        )
        registered = originals.register(
            samples[0].market,
            revision=anchors["revision"],
            **{k: target[k] for k in ("side", "minutes", "registered", "holdout", "max_lag")},
            **{k: plan[k] for k in ("development", "comparison", "replication")},
            **{
                k: Decimal(plan[k])
                for k in ("minimum_delta", "max_drawdown", "uncertainty", "limit")
            },
        )
        require(digest(registered) == anchors["plan"], "DESIGN")
        study.check_lineage(root, plan, dev, release, versions)
        trace, models = _development(root, plan, anchors, proof)
        holdout = _holdout(root, plan, anchors, models, capture)
        trace[-1]["next_read"] = holdout["session"]
    require(snapshot == _snapshot(root) and digest(anchors) == trusted, "CHANGED")
    return dict(
        schema="offline_paper_generations.v1",
        source="FIXTURE",
        anchors=trusted,
        archive=snapshot,
        plan=anchors["plan"],
        revision=plan["revision"],
        lane=anchors["lane"],
        instrument=target["instrument"],
        side=target["side"],
        quote=plan["quote"],
        generations=trace,
        holdout=holdout,
        authority="NONE",
        economic_benefit="OPEN",
        regular_cycles="OPEN",
        autonomy="OPEN",
        persistence_time="UNRECORDED",
    )
