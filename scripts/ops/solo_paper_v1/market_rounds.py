"""Chronological research replay of one archived Paper session. Never a signed study."""

from dataclasses import dataclass
from decimal import Decimal
import json
import re

from scripts.ops import compare_slot_entry_economics_v1 as archive
from scripts.ops import offline_flat_originals_v1 as originals
from scripts.ops.offline_flat_originals_v1 import digest, study as files
from src.ops import opening_funding_ws_v1 as funding
from src.ops.bounded_peaktrade_system_composition_v1 import (
    slot2_paper_initial_funding_v1 as two,
    slot5_paper_opening_v1 as five,
)
from src.ops.master_v2_card_precheck_v1 import review_entry_cards_v1

from . import rounds
from .common import require

WINDOW = 90
LAG = 15


def _read(path):
    require(path.is_file() and path.resolve() == path, "ARCHIVE_PATH")
    return json.loads(path.read_bytes())


def _lane(name):
    # Historical standalone slot 5 pilots have their own recorded identity.
    if re.fullmatch(r"paper5-[1-9][0-9]*-[ab]", name):
        return "LANE_5"
    require(re.fullmatch(r"scheduled-[1-9][0-9]*-s[25]", name), "ARCHIVE_PLAN")
    return "LANE_" + name[-1]


def plan(source, *, first_ms, count, side):
    """Pin the ordered decision inventory before calling run. No outcome-based filtering."""
    _lane(source.name)
    require(
        type(first_ms) is int
        and first_ms > 0
        and type(count) is int
        and count >= 2
        and side in ("BUY", "SELL"),
        "ARCHIVE_PLAN",
    )
    folder = source / "decisions"
    require(folder.resolve() == folder and folder.is_dir(), "ARCHIVE_PATH")
    end = first_ms + (2 + 2 * count) * WINDOW * 1000
    rows = []
    for path in sorted(folder.glob("*.json")):
        require(re.fullmatch("[1-9][0-9]{12}", path.stem), "ARCHIVE_NAME")
        if first_ms <= int(path.stem) < end:
            rows.append([path.stem, digest(_read(path))])
    require(rows and int(rows[0][0]) == first_ms, "ARCHIVE_START")
    return dict(
        schema="solo.market_rounds.v1",
        session=source.name,
        profile=digest(_read(source / "paper-profile.json")),
        rows=rows,
        first_ms=first_ms,
        count=count,
        side=side,
        seconds=WINDOW,
        max_gap=LAG,
        minutes=1,
        limit="1",
        authority="NONE",
        training_target=False,
    )


@dataclass(frozen=True)
class _Point:
    cycle: str
    card: object
    review: dict
    sample: originals.Sample
    expires: float


def _public(market, config):
    sources = market.source_observations
    capture = sources["mark"].pretrade_decision_id.rsplit(":", 1)[0]
    require(
        re.fullmatch(config["session_id"] + r":(?:[0-9a-f]{32}|[0-9]+)", capture), "ARCHIVE_CAPTURE"
    )
    for label, receipt in sources.items():
        require(receipt.pretrade_decision_id == capture + ":" + label, "ARCHIVE_MIX")
        if isinstance(receipt, funding.FundingPush):
            require(
                label == "funding"
                and receipt.scope == funding.scope(config, market.slot.instrument_type),
                "ARCHIVE_WS",
            )
        else:
            require(
                receipt.transport_class == "FULL_CORE_PRODUCTIVE_READ_ONLY_GET_V1"
                and receipt.data_safety_source_kind == "real",
                "ARCHIVE_PUBLIC",
            )
    return capture


def _decision(source, profile, row, recorded):
    # The opening card is finalized with the separately verified funding receipt.
    opening = two if _lane(source.name) == "LANE_2" else five
    if recorded != row:
        proof = profile.get(opening.PROOF)
        require(
            proof is not None
            and proof["observed_unix"] == row["observed_unix"]
            and opening.RESULT not in row
            and recorded == _read(source / "initial-result.json")
            and recorded == dict(row, **{opening.RESULT: archive.canonical_digest_v1(proof)}),
            "ARCHIVE_OPENING",
        )


def _point(source, profile, stem, pin):
    lane = _lane(source.name)
    row = _read(source / "decisions" / (stem + ".json"))
    require(
        digest(row) == pin
        and row["status"] == "EVALUATED"
        and row["cycle_id"] == f"{source.name}:paper:{stem}:{lane}"
        and int(row["mark_event_unix"] * 1000) == int(stem),
        "ARCHIVE_DECISION",
    )
    review = row["entry_review"]
    version = review["card_version"]
    require(rounds.study.is_digest_v1(version), "ARCHIVE_VERSION")
    folder = source / "instrument-cards" / lane / "versions" / version
    card, _ = archive.read_archived_card_v1(folder)
    market = card.market
    record = _read(folder / "decision.json")
    body = record["body"]
    now = review["observed_unix"]
    expected = review_entry_cards_v1({lane: card}, now=now)[lane]
    require(
        archive.canonical_digest_v1(body) == record["sha256"]
        and body["status"] == "EVALUATED"
        and body["version"] == version
        and archive.canonical_digest_v1(
            dict(body, status="OBSERVING", master_v2=None, version=None)
        )
        == version
        and body["source_mode"] == "PAPER"
        and body["session_id"] == source.name
        and body["lane_id"] == lane
        and row["source_hashes"] == market.source_hashes
        and row["mark_event_unix"] == market.market_event_unix
        and all(review.get(k) == v for k, v in expected.items()),
        "ARCHIVE_CARD",
    )
    _decision(source, profile, row, body["master_v2"]["decision"])
    capture = _public(market, profile["ranked_config"])
    # The replay clock stops at review. There is no execution or historical fill claim.
    return capture, _Point(
        row["cycle_id"],
        card,
        review,
        originals.Sample(market, now, now),
        min(body["valid_until_unix"], market.trade_deadline),
    )


def _points(source, request):
    profile = _read(source / "paper-profile.json")
    config = profile["ranked_config"]
    require(
        digest(profile) == request["profile"]
        and profile["venue_order_transport"] is False
        and profile["authority"] == config["authority"] == "NONE"
        and profile["execution_environment"] == "INTERNAL_SIMULATED_EXECUTION"
        and config["surface"] == "PAPER_EXCHANGE"
        and config["session_id"] == source.name
        and config["lane"] == _lane(source.name)
        and config["n5_source"]["repository_sha"] == profile["repository_sha"],
        "ARCHIVE_PROFILE",
    )
    if config["lane"] == "LANE_2":
        two.verify_initial(source, profile)
    else:
        five.verify_opening(source, profile)
    seen = set()
    previous = None
    for stem, pin in request["rows"]:
        capture, item = _point(source, profile, stem, pin)
        sample = item.sample
        m = sample.market
        if previous is None:
            design = dict(
                market=originals.scope(m),
                target=dict(instrument=m.slot.instrument_id, native=m.slot.native_id),
            )
        require(
            capture not in seen
            and sample.reviewed < item.expires
            and (
                previous is None
                or (
                    sample.reviewed - previous.reviewed <= LAG
                    and m.market_event_unix - previous.market.market_event_unix <= LAG
                    and 0 <= m.book_event_unix - previous.market.book_event_unix <= LAG
                    and m.trade_deadline == previous.market.trade_deadline
                )
            ),
            "ARCHIVE_GAP",
        )
        sample.verify(design, previous)
        previous = sample
        seen.add(capture)
        yield item


class _Log:
    """Recompute every step on resume. A missing predecessor must never be recreated."""

    def __init__(self, root):
        originals.workspace(root)
        self.root = root
        self.existing = {p for p in root.iterdir() if p.suffix in (".json", ".model")}
        self.pins = {}
        self.parent = None

    def _record(self, path, value):
        require(path in self.existing or not self.existing, "ARCHIVE_GAP_ON_DISK")
        self.existing.discard(path)
        key = originals.retain(path, value)
        self.pins[path] = key
        return key

    def seal(self, stage, value):
        packet = dict(stage=stage, parent=self.parent, value=value, authority="NONE")
        self.parent = self._record(self.root / f"{len(self.pins):06d}.json", packet)

    def store(self, target, rows):
        model = files.fit(target, rows)
        originals.verify_estimates(target, rows, model)
        path = self.root / (model["version"] + ".model")
        self._record(path, model)
        return files.load(path, model["version"])

    def finish(self):
        require(not self.existing, "ARCHIVE_EXTRA")
        for path, key in self.pins.items():
            originals.checked(path, key)
        return self.parent


def _predict(item, model, limit):
    sample = item.sample
    prediction = files.forecast(
        model,
        item.cycle,
        item.card,
        item.review,
        limit=Decimal(limit),
        now=sample.reviewed,
        valid_until=item.expires,
    )
    rounds.comparison._verify_prediction(prediction, model, item.cycle, sample)
    return prediction


def _window(log, stream, start, request, models, stage):
    # The first eligible event AND book after the cutoff, without inspecting its return.
    for item in stream:
        m = item.sample.market
        if min(m.market_event_unix, m.book_event_unix) > start:
            break
    else:
        raise ValueError("SOLO_ARCHIVE_INCOMPLETE")
    require(item.sample.reviewed < start + LAG, "ARCHIVE_LATE_START")
    target = files.register(
        m.slot.instrument_id,
        m.slot.native_id,
        request["side"],
        1,
        request["first_ms"] / 1000,
        start + WINDOW,
        LAG,
    )
    predictions = [_predict(item, model, request["limit"]) for model in models]
    pins = [digest(p) for p in predictions]
    log.seal(stage, dict(cycle=item.cycle, target=target, predictions=predictions))
    points = [item.sample.evidence()]
    for later in stream:
        points.append(later.sample.evidence())
        if originals.followup(later.sample, item.sample.reviewed, target):
            break
        require(later.sample.reviewed <= item.sample.reviewed + 60 + LAG, "ARCHIVE_LATE")
    else:
        raise ValueError("SOLO_ARCHIVE_UNMEASURED")
    # The row key is the recorded cycle ID, never a new calendar session.
    timing = None
    if stage != "evaluation":
        design = dict(target=target, development=[item.cycle])
        receipt, timing = originals.observation_from_points(design, item.cycle, points)
    scores = [
        files.settle(p, pin, later.card, later.review)
        for p, pin in zip(predictions, pins, strict=True)
    ]
    log.seal(
        "measurement",
        dict(
            source=digest([item.cycle, points]),
            timing=timing,
            measured_cycle=later.cycle,
            known=later.sample.reviewed,
            scores=scores,
            training_target=False,
            role=stage,
        ),
    )
    if stage != "evaluation":
        return design, receipt["row"]


@rounds.study.accounting_decimal_context_v1()
def run(source, output, request, *, anchor):
    """Advance the experimental candidate only. A single archive cannot authorize selection."""
    request = json.loads(json.dumps(request, allow_nan=False))
    args = {k: request[k] for k in ("first_ms", "count", "side")}
    require(digest(request) == anchor == digest(plan(source, **args)), "ARCHIVE_ANCHOR")
    require(
        not output.is_relative_to(source) and not source.is_relative_to(output), "ARCHIVE_OUTPUT"
    )
    log = _Log(output)
    log.seal("archive", request)
    stream = _points(source, request)
    start = request["first_ms"] / 1000
    warm = []
    for _ in range(2):
        design, row = _window(log, stream, start, request, [], "warmup")
        warm.append(row)
        start += WINDOW
    target = design["target"]
    model = log.store(target, [dict(r, plan=digest(target)) for r in warm])
    for _ in range(request["count"]):
        design, row = _window(log, stream, start, request, [model], "development")
        reference, model = rounds._extend(log, design, model, row)
        start += WINDOW
        _window(log, stream, start, request, [reference, model], "evaluation")
        start += WINDOW
    # Validate the unused tail and the same inventory before committing a result.
    for _ in stream:
        pass
    require(digest(plan(source, **args)) == anchor, "ARCHIVE_CHANGED")
    result = dict(
        archive=anchor,
        research_model=model["version"],
        rounds=request["count"],
        authority="NONE",
        training_target=False,
        promotion=False,
    )
    log.seal("complete", result)
    return dict(result, proof=log.finish())
