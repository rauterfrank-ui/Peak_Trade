"""Read-only qualification of independently held 08c originals. Never issue approval."""

import json
import math
from pathlib import Path
import re
import subprocess

from scripts.ops import check_operating_boundaries_v1 as boundary
from scripts.ops import check_n1_double_play_runtime_seal_v1 as n1
from scripts.ops import offline_schedule_readiness_v1 as ready

from src.ops.full_core_live_path_composition_root_v1 import (
    current_productive_canonical_price_provenance_v1 as price,
)

s, ctx, check = ready.s, ready.ctx, ready.check
single = ready.study.protocol.single
prep, trace = single.prep, single.trace
VERSION = "s4.schedule.qualification.v1"


def _release(revision, release):
    """Check the target-side receipt, both Git parents and the effective checkout."""
    root = Path(__file__).resolve().parents[2]
    check(re.fullmatch("[0-9a-f]{40}", revision), "QUAL_REVISION")
    ready.watch.intake.host.clean_revision(revision)
    git = boundary._git
    check(
        git(root, "rev-parse", "refs/remotes/origin/main").decode().strip() == revision, "QUAL_MAIN"
    )
    _transition(root, revision, release)


def _transition(root, revision, release):
    git = boundary._git
    check(git(root, "rev-parse", "HEAD").decode().strip() == revision, "QUAL_HEAD")
    parents = git(root, "show", "-s", "--format=%P", revision).decode().split()
    check(len(parents) == 2, "QUAL_MERGE")
    base, head = parents
    receipt = json.loads(git(root, "show", base + ":" + boundary.TRANSITION))
    candidate = receipt["candidate_source_commit"]
    check(
        re.fullmatch("[0-9a-f]{40}", candidate)
        and receipt["schema"] == "peaktrade.exact_source_transition.v1"
        and receipt["runtime_authorization_effect"] == "NONE"
        and s.stamp(receipt["pull_request"])
        and boundary.MANIFEST in receipt["operating_paths"]
        and git(root, "diff", "--name-only", base, revision, "--", boundary.MANIFEST)
        .decode()
        .splitlines()
        == [boundary.MANIFEST]
        and not receipt["n1_paths"]
        and git(root, "merge-base", candidate, head).decode().strip() == candidate
        and not git(root, "diff", "--name-only", base, revision, "--", boundary.TRANSITION)
        and not boundary.verify_base(root, base)
        and not n1.verify_base_policy(root, base),
        "QUAL_TRANSITION",
    )
    receipt_parents = git(root, "show", "-s", "--format=%P", base).decode().split()
    check(len(receipt_parents) == 2, "QUAL_TARGET")
    approvals = [
        dict(
            head=commit,
            environments=["learning-owner-go"],
            reviewer="rauterfrank-ui",
            state="approved",
        )
        for commit in (receipt_parents[1], head)
    ]
    check(
        release
        == dict(
            main=revision,
            signal=revision,
            copy=revision,
            reader=revision,
            target=base,
            head=head,
            receipt=s.dg(receipt),
            pull_request=receipt["pull_request"],
            approvals=approvals,
            authority="NONE",
        ),
        "QUAL_REVIEW",
    )


def seed_venue(native, policy, venue, start, stop):
    product = prep.products.slot(native)
    close = start // s.MIN * s.MIN
    request = next(prep._requests(native, close, policy["samples"]))
    check(
        s.stamp(start)
        and s.stamp(stop)
        and stop % ctx.NS == 0
        and set(venue) == {"role", "path", "query", "sent", "received", "body"}
        and (venue["role"], venue["path"], venue["query"]) == request
        and s.stamp(venue["sent"])
        and s.stamp(venue["received"])
        and start <= venue["sent"] <= venue["received"] < stop <= close + s.MIN,
        "SEED_SOURCE",
    )
    [terms] = prep.fresh.rows(venue["body"])
    check(
        terms["instId"] == native
        and terms["instType"] == product.instrument_type
        and terms["state"] == "live"
        and terms["uly"] == product.index_id
        and terms["ctType"] == "linear"
        and terms["ctValCcy"] == product.base_currency
        and terms["settleCcy"] == product.settlement_currency
        and re.fullmatch(r"[0-9]{1,13}", terms["listTime"])
        and 0 < int(terms["listTime"]) * prep.MS <= venue["received"]
        and all(
            prep.regimes.number(terms[k]) > 0
            for k in ("ctVal", "ctMult", "minSz", "lotSz", "tickSz")
        ),
        "SEED_VENUE",
    )
    return terms


def seed_case(native, policy, seed):
    """Resolve the actual contract and due time before the first prefix page."""
    funding = ready.funding
    venue, current = seed["venue"], seed["current"]
    start, stop = seed["start_ns"], seed["stop_ns"]
    product = prep.products.slot(native)
    close = start // s.MIN * s.MIN
    terms = seed_venue(native, policy, venue, start, stop)
    check(
        set(seed) == {"venue", "current", "start_ns", "stop_ns"}
        and int(terms["listTime"]) * prep.MS <= close - 100 * s.MIN
        and current["request"] == funding.request(native, 0, False),
        "SEED_SOURCE",
    )
    funding._verify_attempts(
        current,
        native,
        False,
        policy["freshness"],
        stop,
        prep.fresh.age(policy, "funding"),
        start=venue["received"],
    )
    notice = funding.parse(native, current["raw"], history=False)
    due = notice["at_ns"]
    check(
        notice["previous_ns"] <= current["sent_ns"]
        and all(notice[k] % s.MIN == 0 for k in ("previous_ns", "at_ns", "forecast_ns")),
        "SEED_GRID",
    )
    window = dict(native=native)
    if product.instrument_type == "FUTURES":
        window["xperp"] = prep.products.projection(product, terms, close - 100 * s.MIN, due)
    case = dict(day=dict(window=window, opening_ns=due), requested_ns=close, at=stop // ctx.NS)
    return case, prep.fresh.funding_point(dict(body=current["raw"]))


def verify_seed(sample, native, policy):
    seed, raw = sample["seed"], sample["raw"]
    case, prior = seed_case(native, policy, seed)
    check(
        sample["case"] == case
        and raw["previous"] == prior
        and seed["current"]["received_ns"] <= raw["start"] <= sample["known_ns"] < seed["stop_ns"],
        "SEED_LINK",
    )
    [first] = prep.fresh.rows(seed["venue"]["body"])
    [actual] = prep.fresh.rows(raw["pages"][0]["body"])
    check(
        all(
            first[k] == actual[k]
            for k in ("ctVal", "ctMult", "minSz", "lotSz", "tickSz", "listTime")
        ),
        "SEED_TERMS",
    )
    settled = ready.funding.parse(native, raw["pages"][3]["body"], history=True)
    latest = ready.funding.parse(native, raw["pages"][4]["body"], history=False)
    check(
        settled["at_ns"] == latest["previous_ns"] == int(prior[1]["prevFundingTime"]) * prep.MS
        and latest["at_ns"] == case["day"]["opening_ns"]
        and latest["forecast_ns"] == int(prior[1]["nextFundingTime"]) * prep.MS,
        "SEED_FUNDING",
    )

    expected = prep.requests_for(native, case["requested_ns"], policy)
    check([r["role"] for r in raw["pages"]] == [r[0] for r in expected], "SEED_ORDER")
    frames = [r for r in raw["pages"] if r["role"] in prep.fresh.SERIES]
    for i in range(0, len(frames), 3):
        book, index, mark = frames[i : i + 3]
        check(
            int(prep.fresh.rows(book["body"])[0]["ts"]) * prep.MS >= case["requested_ns"],
            "SEED_BOOK",
        )
        provenance = price.build_cmc_mark_provenance_from_okx_mark_price_payload_v1(
            mark_price_payload=json.loads(mark["body"]),
            venue_native_id=native,
            index_from_index_tickers=json.loads(index["body"]),
            index_acquired_at_utc=ctx._iso(index.get("wire_ns", index["received"])),
            mark_acquired_at_utc=ctx._iso(mark["received"]),
        )
        check(
            provenance.require_current_mark_clock_v1(observed_unix=mark["received"] / ctx.NS)
            >= case["requested_ns"] / ctx.NS,
            "SEED_PRICE",
        )


def seed_continuity(previous, sample):
    if previous is None:
        return
    old = previous["raw"]
    first, latest = [prep.fresh.rows(x["seed"]["venue"]["body"])[0] for x in (previous, sample)]
    check(
        all(
            first[k] == latest[k]
            for k in ("instId", "ctVal", "ctMult", "minSz", "lotSz", "tickSz", "listTime")
        ),
        "SEED_CHANGED",
    )
    at, row = prep.fresh.prior_funding(old)
    when, current = sample["raw"]["previous"]
    check(
        (when > at or (when == at and row == current))
        and int(current["fundingTime"]) >= int(row["fundingTime"])
        and (
            current["fundingTime"] == row["fundingTime"]
            or int(current["prevFundingTime"]) >= int(row["fundingTime"])
        ),
        "SEED_ROLLBACK",
    )


def _sample(sample, native, policy, lower, upper, *, training=False):
    """Reconsume historical public pages, without calling the acquisition adapter."""
    case, raw, known = sample["case"], sample["raw"], sample["known_ns"]
    check(
        s.stamp(known)
        and case["day"]["window"]["native"] == native
        and lower <= raw["start"] // s.MIN * s.MIN - 100 * s.MIN
        and known <= upper,
        "QUAL_SPLIT",
    )
    data, frames, close, period = prep._inputs(case, policy, raw, known, training=training)
    detail = prep.regimes.classify(
        policy, data["marks"], close, [x["book"] for x in frames], data["funding"], period
    )
    check(s.dg(detail) == sample["result"], "QUAL_REPLAY")
    return known


def propose_gaps(
    policy, options, training, *, frozen_ns, minimum, floor_ns, step_ns, windowed=None
):
    """Fit the entire declared universe before control. Do not select or substitute a slot."""
    check(set(options) == set(training) and options, "QUAL_FIT_UNIVERSE")
    for native, samples in training.items():
        check(
            all(
                x["case"]["day"]["window"].get("xperp") == options[native].get("xperp")
                for x in samples
            ),
            "QUAL_PRODUCT",
        )
    return prep.fit_gaps(
        policy,
        training,
        frozen_ns=frozen_ns,
        minimum=minimum,
        floor_ns=floor_ns,
        step_ns=step_ns,
        windowed=windowed,
    )


def _calibration(spec, report, options, known):
    policy = spec["preparation"]
    prior = policy["calibration"]
    start, end, issued = (ctx._at(prior[k]) for k in ("start", "end", "known"))
    check(
        s.dg(report) == prior["source"]
        and issued <= known
        and s.dg(report["limits"]) == s.dg(policy["limits"])
        and set(report["samples"]) == set(options)
        and s.stamp(report["minimum"])
        and report["method"].strip(),
        "QUAL_CALIBRATION",
    )
    # Freeze all fitted terms before the first minute of any control input.
    frozen = report["frozen_ns"]
    check(s.stamp(frozen) and start < frozen < end, "QUAL_FREEZE")
    fit = policy.get("freshness", {}).get("gap_fit")
    check(report.get("gap_fit") == fit, "QUAL_FIT_ANCHOR")
    windowed = fit is not None and "windows" in fit
    if policy.get("freshness", {}).get("xperp_source") == prep.fresh.BOOK_FIRST:
        check(
            windowed and report["method"] == prep.fresh.WINDOWS and s.pin(report.get("bootstrap")),
            "QUAL_CHAIN",
        )
    if windowed:
        check(
            report["minimum"] >= 2 and fit["windows"]["count"] == report["minimum"], "QUAL_WINDOWS"
        )
    if windowed and "bootstrap" in report:
        check(report["method"] == prep.fresh.WINDOWS, "QUAL_WINDOWS")
    if report["method"] == prep.fresh.WINDOWS:
        check(windowed and "bootstrap" in report, "QUAL_WINDOWS")
    if fit is not None:
        rule = policy["freshness"].copy()
        del rule["gap_fit"]
        derived = propose_gaps(
            dict(policy, freshness=rule),
            options,
            {native: group["train"] for native, group in report["samples"].items()},
            frozen_ns=frozen,
            minimum=report["minimum"],
            floor_ns=fit["floor_ns"],
            step_ns=fit["step_ns"],
            windowed=windowed,
        )
        check(derived == fit, "QUAL_FIT")
    for native, study in report["samples"].items():
        previous = None
        check(set(study) == {"train", "control"}, "QUAL_GROUPS")
        for group, lower, upper in (("train", start, frozen), ("control", frozen + 1, end)):
            samples = study[group]
            check(len(samples) >= report["minimum"], "QUAL_COVERAGE")
            if report["method"] == prep.fresh.WINDOWS:
                check(len(samples) == report["minimum"], "QUAL_WINDOWS")
            for sample in samples:
                check(
                    sample["case"]["day"]["window"].get("xperp") == options[native].get("xperp"),
                    "QUAL_PRODUCT",
                )
                if "seed" in sample or "bootstrap" in report:
                    check(lower <= sample["seed"]["start_ns"], "QUAL_SEED_SPLIT")
                    verify_seed(sample, native, policy)
                    seed_continuity(previous, sample)
                    previous = sample
                lower = _sample(sample, native, policy, lower, upper, training=group == "train") + 1


def _option(native, rule, journal, option, originals, risk, known, limits=None):
    funding, calendar = originals["funding"], originals["calendar"]
    check(originals.get("xperp") == rule.get("xperp"), "QUAL_PRODUCT")
    cal = rule["calendar"]
    opening = ctx._at(journal["anchor"])
    times = cal["events"]
    first = option["points"][0]["at_ns"]
    last = option["phases"][-1]["ticks"][-1]["at_ns"]
    conditional = "policy" in cal
    if conditional:
        docs = ready.funding.declaration(native, times, cal["policy"], opening, cal["pair"], limits)
        check(calendar == docs["calendar"] and funding == docs["funding"], "QUAL_CONDITION")
    check(
        not option["funding"]["missing"]
        and all(
            t % ctx.NS == 0 and t // ctx.NS in times
            for t in option["funding"]["anchors_ns"].values()
        ),
        "QUAL_FUNDING_ANCHORS",
    )
    # Trials can span several periods. sample_case uses each trial's own due time.
    earlier = [t for t in times if t * ctx.NS < opening]
    check(
        s.dg(funding) == journal["source"]
        and s.dg(calendar) == cal["source"]
        and funding["native"] == calendar["native"] == native
        and funding["event"] == journal["event"]
        and funding["known"] == journal["known"]
        and calendar["known"] == cal["known"]
        and ctx._at(calendar["event"]) <= ctx._at(cal["known"]) <= known
        and ctx._at(journal["known"]) <= known
        and funding["anchor"] == journal["anchor"]
        and funding["method"] == ("conditional_current_period" if conditional else "current_period")
        and s.dg(calendar["events"]) == s.dg(times)
        and s.stamp(funding["previous"])
        and earlier
        and earlier[0] * ctx.NS <= first
        and earlier[-1] == funding["previous"]
        and len([t for t in times if t * ctx.NS > last]) >= 2
        and single.due(rule, opening // ctx.NS) == funding["following"]
        and all(x["issuer"].strip() and x["reference"].strip() for x in (calendar, funding)),
        "QUAL_CALENDAR",
    )
    p = rule["profile"]
    terms = originals["terms"]
    models = originals["models"]
    check(
        set(models) == {"pool", "funding_model", "slippage_model"}
        and all(
            s.dg(model) == p[key] and model["native"] == native for key, model in models.items()
        )
        and models["pool"]["allocation"] == p["allocation"]
        and models["pool"]["currency"] == p["currency"]
        and models["funding_model"]["unit"] == "fraction_per_event"
        and models["slippage_model"]["basis"] == "observed_book_levels",
        "QUAL_MODELS",
    )
    check(
        set(p["contracts"]) == set(p["taker"]) == {native}
        and 0 <= single.sync.number(p["taker"][native]) < 1
        and s.dg(terms)
        == s.dg(
            dict(
                native=native,
                members=rule["members"],
                minimum=rule["minimum"],
                thresholds=rule["thresholds"],
                profile=p,
                stress_bps=rule["stress_bps"],
                stress_size=rule["stress_size"],
                risk=risk,
                comparison=["all", *p["priority"]],
                funding_unit="fraction_per_event",
                fee_unit="fraction_of_notional",
                slippage="observed_book_levels",
            )
        ),
        "QUAL_TERMS",
    )
    rationale = originals["rationale"]
    check(
        s.dg(rationale) == rule["hypothesis"]
        and rationale["terms"] == s.dg(terms)
        and all(
            rationale[k].strip()
            for k in ("hypothesis", "coverage", "thresholds", "costs", "risk", "comparison")
        ),
        "QUAL_RATIONALE",
    )


def assignment(operator, preview, proposal, roles):
    """Public payload for trace.message. No signature, authority or custody writes."""
    p = s.read(preview, preview["sha256"])
    keys = s.read(proposal, p["proposal"])["study"]["journal"]["keys"]
    duty = {k: v for k, v in p.items() if k.endswith("_ns") and k != "checked_ns"}
    duty.update(windows=p["windows"], options=s.dg(p["options"]))
    check(
        p["status"] == "PLAN_ONLY"
        and p["authority"] == "NONE"
        and set(roles) == {"supervisor", "author", "witness", "reader", "custodian"}
        and roles["supervisor"] == operator
        and all(type(v) is str and v.strip() == v and v for v in roles.values())
        and len({roles[k].casefold() for k in ("author", "witness", "custodian")}) == 3
        and roles["custodian"].casefold()
        not in {roles[k].casefold() for k in ("reader", "supervisor")},
        "QUAL_ROLES",
    )
    public = {role: sorted({v[role] for v in keys.values()}) for role in ("author", "witness")}
    return dict(
        schema=VERSION,
        proposal=p["proposal"],
        roles=roles,
        keys=public,
        revision=p["revision"],
        day=p["open_ns"],
        duty=duty,
    )


def _duties(case, body, lower):
    public = case["keys"]
    check(s.dg(body["duty"]) == s.dg(case["duty"]), "QUAL_DEADLINES")
    check(set(body["proofs"]) == set(public), "QUAL_SIGNERS")
    for role, expected in public.items():
        proofs = body["proofs"][role]
        check(sorted(proofs) == expected, "QUAL_SIGNERS")
        for key in expected:
            trace._verify(key, case, VERSION, role, key, proofs[key], lower, body["known_ns"])


def anchors(p, body):
    """Read-only namespaces. A day roster is independent of the chosen proposal."""
    cal = body["calibration"]
    training = {k: v["train"] for k, v in cal["samples"].items()}
    frozen = dict(cal, samples=training)
    day = str(p["open_ns"])
    return {
        "universe/" + p["revision"] + "/" + day: s.dg(body["universe"]),
        "fit/" + day + "/" + str(cal["frozen_ns"]): s.dg(frozen),
        "release/" + p["revision"]: s.dg(body["release"]),
        **({"bootstrap/" + cal["bootstrap"]: s.dg(body["archive"])} if "archive" in body else {}),
    }


def _archive(body, policy, keeper):
    """Only reopen an externally pinned training chain. The report alone is insufficient."""
    from scripts.ops import offline_schedule_bootstrap_v1 as boot

    report = body["calibration"]
    ref = body.get("archive")
    key = "bootstrap/" + report["bootstrap"]
    check(
        type(ref) is dict
        and set(ref) == {"root", "head"}
        and s.pin(ref["head"])
        and keeper.lookup(key) == s.dg(ref),
        "QUAL_ARCHIVE",
    )
    state = boot.readback(Path(ref["root"]), trusted=ref["head"])
    check(
        state["status"] == "PROPOSAL_ONLY"
        and state.get("archive") == ref
        and state["result"]["preparation"] == policy
        and s.dg(state["result"]["calibration"]) == s.dg(report)
        and keeper.lookup(key) == s.dg(ref),
        "QUAL_CHAIN",
    )


def address(plan, entry):
    p = entry["preview"]["body"]
    return "qualification/" + s.dg(
        [VERSION, plan["operator"], p["revision"], p["root"], p["proposal"]]
    )


def comparison_criteria(minimum):
    """Prospective B-window policy. No implicit economic threshold or permission."""
    check(type(minimum) in (float, int) and 0 < minimum < float("inf"), "QUAL_COMPARISON")
    strategy = json.loads(s.CONFIG.read_bytes())["engine"]["economic_evaluation_v1"][
        "strategy_params"
    ]
    return dict(
        minimum_edge=dict(
            metric="B_PROPOSED_MINUS_PRIMARY",
            unit="ENGINE_PRE_FUNDING_RETURN_ON_BEGINNING_EQUITY_V1",
            direction="AT_LEAST",
            minimum=minimum,
        ),
        comparison=dict(
            reference=s.dg(strategy),
            selection=s.evaluation.TRAIN_SELECTION,
            control="TRAIN_SELECTED_PRIMARY",
        ),
        uncertainty=dict(method="OBSERVED_RANGE_LOWER_ENDPOINT"),
        replication=dict(method="TWO_ADJACENT_MATCHED_B_WINDOWS"),
    )


def _comparison(series, comparison):
    engine = json.loads(s.CONFIG.read_bytes())["engine"]
    terms = series["days"][0]
    rules = comparison.get("criteria")
    check(type(rules) is dict and type(rules.get("minimum_edge")) is dict, "QUAL_COMPARISON")
    expected = comparison_criteria(rules["minimum_edge"].get("minimum"))
    check(
        s.dg(comparison["strategy"]) == s.dg(engine["economic_evaluation_v1"]["strategy_params"])
        and s.dg(comparison["costs"]) == s.dg(engine["backtest"])
        and s.dg(comparison["risk"]) == s.dg(engine["risk"])
        and comparison["split"] == [720, 360, 360]
        and s.dg(comparison["stress"]) == s.dg(terms["stress"])
        and s.dg(comparison["baseline"]) == series["baseline"]
        and {k: s.dg(v) for k, v in rules.items()} == terms["criteria"]
        and rules == expected,
        "QUAL_COMPARISON",
    )


def assess(entry, original, pin, day, learning):
    """Use only the registered question and the independently reopened measurement."""
    bound = s.read(original, pin)["comparison"]
    preview = entry["preview"]["body"]
    series = s.read(entry["proposal"], preview["proposal"])["series"]
    _comparison(series, bound)
    rules = bound["criteria"]
    edge = rules["minimum_edge"]
    row = learning["comparison"]
    value = row["difference"]
    check(
        day["status"] == "MEASURED"
        and day["open_ns"] == preview["open_ns"]
        and day["run"] == learning["run_id"]
        and day["slot"] == row["slot"] == series["days"][0]["slot"]
        and day["measurement"] == row["measurement"]
        and learning["authority"] == "NONE"
        and row["unit"] == edge["unit"]
        and row["reference"] != row["proposed"]
        and type(value) in (float, int)
        and math.isfinite(value),
        "QUAL_MEASUREMENT",
    )
    return dict(
        qualification=pin,
        criteria=rules,
        scope=s.dg(
            dict(
                origin=learning["origin"],
                instrument=day["instrument"],
                native=day["native"],
                slot=row["slot"],
                reference=row["reference"],
                proposed=row["proposed"],
                costs=row["costs"],
                risk=bound["risk"],
                stress=bound["stress"],
                rules=rules,
            )
        ),
        measurement=row["measurement"],
        known=row["known"],
        difference=value,
        status="BELOW_MINIMUM" if value < edge["minimum"] else "AWAITING_REPLICATION",
        authority="NONE",
        economic_acceptance=False,
        productive_apply_authorized=False,
    )


def replicate(left, right):
    """Descriptive range of two actual effects. Never substitute an older success."""
    a, b = left["edge"], right["edge"]
    check(
        right["day"]["open_ns"] == left["day"]["open_ns"] + s.DAY
        and a["measurement"] != b["measurement"]
        and ctx._at(a["known"]) < ctx._at(b["known"]),
        "QUAL_REPLICATION",
    )
    result = dict(
        days=[s.dg(a), s.dg(b)],
        authority="NONE",
        economic_acceptance=False,
        productive_apply_authorized=False,
    )
    if a["scope"] != b["scope"]:
        return dict(result, status="NOT_COMPARABLE", reason="CHANGED_QUESTION")
    low, high = sorted((a["difference"], b["difference"]))
    minimum = b["criteria"]["minimum_edge"]["minimum"]
    return dict(
        result,
        lower=low,
        upper=high,
        minimum=minimum,
        status="REPLICATED_MINIMUM" if low >= minimum else "BELOW_MINIMUM",
    )


def verify(plan, entry, keeper, *, full):
    """An external write-once address must already exist. Never infer it from local files."""
    p = entry["preview"]["body"]
    key = address(plan, entry)
    pin = keeper.lookup(key)
    check(s.pin(pin), "QUAL_MISSING")
    if not full:
        return pin
    original = keeper.original(pin)
    check(isinstance(original, dict), "QUAL_ORIGINAL")
    body = s.read(original, pin)
    known = body["known_ns"]
    check(
        body["schema"] == VERSION
        and body["address"] == key
        and s.stamp(known)
        and known <= p["checked_ns"] < p["development_ns"]
        and p["revision"] == plan["revision"]
        and body["authority"] == "NONE",
        "QUAL_BINDING",
    )
    proposal = s.read(entry["proposal"], p["proposal"])
    spec = proposal["study"]
    day = str(p["open_ns"])
    options = spec["qualification"]["days"][day]
    check(
        body["universe"] == sorted(options)
        and set(body["options"]) == set(options)
        and set(p["options"]) == set(options),
        "QUAL_UNIVERSE",
    )
    case = assignment(plan["operator"], entry["preview"], entry["proposal"], body["roles"])
    lower = max(
        ctx._at(spec["preparation"]["calibration"]["known"]),
        *(ctx._at(r["calendar"]["known"]) for r in options.values()),
        *(ctx._at(r["known"]) for r in spec["journal"]["funding"][day].values()),
    )
    _duties(case, body, lower)
    _comparison(proposal["series"], body["comparison"])
    for native, rule in options.items():
        _option(
            native,
            rule,
            spec["journal"]["funding"][day][native],
            p["options"][native],
            body["options"][native],
            spec["observation"]["risk"],
            known,
            spec["preparation"].get("freshness"),
        )
    _calibration(spec, body["calibration"], options, known)
    if spec["preparation"].get("freshness", {}).get("xperp_source") == prep.fresh.BOOK_FIRST:
        _archive(body, spec["preparation"], keeper)
    for location, expected in anchors(p, body).items():
        check(
            keeper.lookup(location) == expected, "QUAL_EXTERNAL_" + location.split("/")[0].upper()
        )
    try:
        _release(plan["revision"], body["release"])
    except subprocess.CalledProcessError as exc:
        raise ValueError("QUAL_GIT") from exc
    check(keeper.lookup(key) == pin, "QUAL_CHANGED")
    return pin
