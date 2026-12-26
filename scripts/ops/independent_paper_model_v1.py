"""Prospective session-local Flat vs WAIT estimates for standalone simulated Paper only."""

from dataclasses import replace
from decimal import Decimal, ROUND_CEILING
from src.experiments.slot_entry_economics_v1 import compare_entry_card_v1
from src.ops.instrument_card_budget_assessment_v1 import assess_instrument_budget_v1
import json
from uuid import uuid4

from scripts.ops.offline_flat_originals_v1 import Sample, digest, observation_from_points, study
from scripts.ops.offline_paper_cycle_v1 import _Entry, reviews
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import ZkpPaperEntryV1
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.master_v2_card_precheck_v1 import review_entry_cards_v1
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.opening_funding_ws_v1 import independent_session, RECEIVER

MINUTES = 5
LAG = 8
MIN_WINDOWS = 3


def require(ok):
    if not ok:
        raise ValueError("INDEPENDENT_PAPER_MODEL_BINDING")


def check_request(root, cfg, lane, requested):
    require(
        lane in ("LANE_2", "LANE_5")
        and root.is_absolute()
        and root.resolve() == root
        and not root.is_relative_to(RECEIVER)
        and independent_session(requested)
        and root.name == requested == cfg["session_id"]
        and cfg["lane"] == lane
        and cfg["surface"] == "PAPER_EXCHANGE"
        and cfg["authority"] == "NONE"
        and (
            cfg.get("independent_slot5_session") == requested
            if lane == "LANE_5"
            else "independent_slot5_session" not in cfg
        )
    )
    path = root.with_name(root.name + "-entry") / root.name / "slot-gebunden.json"
    require(
        path.resolve(strict=True) == path
        and path.stat().st_nlink == 1
        and json.loads(path.read_bytes()) == cfg
    )


class Windows:
    """A window starts at a validated card and matures only on a later Mark AND book."""

    def __init__(self, root, binding, registered):
        self.root = root
        self.plan = dict(
            schema="independent_flat_paper.v1",
            authority="NONE",
            binding=binding,
            registered=registered,
            minutes=MINUTES,
            max_lag=LAG,
            minimum_windows=MIN_WINDOWS,
            sides=["BUY", "SELL"],
        )
        self.key = digest(self.plan)
        self.pending = None
        self.completed = []
        self.ready = None
        self.last = registered
        self.store("plan", self.plan)

    def store(self, name, value):
        path = self.root / (name + ".json")
        immutable_json_v1(path, value)
        require(self.read(name) == value)

    def read(self, name):
        path = self.root / (name + ".json")
        require(path.resolve(strict=True) == path and path.stat().st_nlink == 1)
        return json.loads(path.read_bytes())

    def observe(self, point):
        b = self.plan["binding"]
        require(all(point[k] == b[k] for k in ("lane", "native", "instrument")))
        event = min(point["event"], point["book"])
        now = point["reviewed"]
        if event <= self.last or point["received"] > now or now >= point["deadline"]:
            return
        if self.pending is not None:
            due = self.pending["reviewed"] + MINUTES * 60
            if now > due + LAG or now >= self.pending["deadline"]:
                self.pending = None
            elif event < due:
                return
        if self.pending is None:
            if now + MINUTES * 60 + LAG < point["deadline"]:
                self.pending = point
                self.last = now
            return
        pair = [self.pending, point]
        key = digest([self.key, pair])
        self.store(key, pair)
        self.completed.append(key)
        self.last = now
        self.pending = self.ready = None
        if len(self.completed) >= MIN_WINDOWS:
            # Strictly separate outcome receipt from the next eligible decision.
            self.ready = self.fit(now + 1)

    def fit(self, cutoff):
        b = self.plan["binding"]
        models = {}
        for side in self.plan["sides"]:
            target = study.register(
                b["instrument"], b["native"], side, MINUTES, self.plan["registered"], cutoff, LAG
            )
            rows = []
            for key in self.completed:
                pair = self.read(key)
                require(key == digest([self.key, pair]))
                receipt, _ = observation_from_points(
                    dict(target=target, development=self.completed),
                    key,
                    pair,
                    shadow=b["lane"] in ("LANE_1", "LANE_4"),
                )
                require(receipt["row"] is not None)
                rows.append(receipt["row"])
            models[side] = study.fit(target, rows)
        bundle = dict(plan=self.key, windows=list(self.completed), cutoff=cutoff, models=models)
        key = digest(bundle)
        self.store(key, bundle)
        return key

    def load(self, market):
        require(digest(self.read("plan")) == self.key == digest(self.plan))
        if self.ready is None:
            return None
        bundle = self.read(self.ready)
        require(
            digest(bundle) == self.ready
            and bundle["plan"] == self.key
            and bundle["windows"] == self.completed
        )
        if min(market.market_event_unix, market.book_event_unix) <= bundle["cutoff"]:
            return None
        return bundle["models"]


def affordable_limit(card, review, side, now):
    """Bound the preview, never size a fill. Keep the unmodified review for replay."""
    row = review["sides"][side]
    if not row["eligible"] or (
        not row["capacity_admitted"]
        and row["capacity_reasons"] != ["CARD_ORDER_NOTIONAL_EXCEEDS_AVAILABLE_BUDGET"]
    ):
        return None
    lot = card.market.lot_size
    minimum = Decimal(row["minimum_contracts"])
    capacity = Decimal(row["capacity_contracts"])
    require(lot.is_finite() and lot > 0 and minimum > 0 and capacity.is_finite())
    low = int((minimum / lot).to_integral_value(rounding=ROUND_CEILING))
    high = int(capacity // lot)

    def fits(units):
        quantity = units * lot
        measured = assess_instrument_budget_v1(
            market=card.market,
            available_usdc=card.budget["available_for_new_entry"],
            side=side,
            quantity_contracts=quantity,
        )
        if not measured["measurement_admitted"]:
            return False
        report = compare_entry_card_v1(
            card, now=now, side=side, quantity_contracts=quantity, horizon_minutes=MINUTES
        )["body"]
        require(report["inputs"]["mode"] == "PAPER")
        return "COSTS_EXCEED_AVAILABLE_CAPITAL" not in report["reasons"]

    if high < low:
        return None
    if row["capacity_admitted"] and fits(high):
        return high * lot
    # The upper bound failed. Each candidate is checked at its own book depth.
    high -= 1
    best = None
    while low <= high:
        mid = (low + high) // 2
        if fits(mid):
            best = mid * lot
            low = mid + 1
        else:
            high = mid - 1
    return best


def _restore_failed_preview(entry, prior, pending):
    """Only our own pre-booking exception may undo its exact negative cursor marker."""
    from src.ops.first_entry_mark_clock_v2 import ENTRY_OUTCOMES
    from src.ops.full_core_live_path_composition_root_v1 import (
        current_productive_sidestate_confirmation_cursor_v1 as cursors,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_core_entry_assessment_frame_v1 import (
        UNCOMMITTED_ATTEMPT_SCHEMA,
        read_current_core_entry_assessment_frame_v1,
    )
    from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
        exclusive_v1,
    )

    session = entry.session
    slot = session.slot
    root = session.root
    state = session.cursor_root
    event_ms = int(entry.sample.market.market_event_unix * 1000)
    cycle = f"{root.name}:paper:{event_ms}:{slot.lane_id}"
    marker = pending["entry_assessment_frame"]
    require(
        prior is not None
        and entry.proof is None
        and state == root / "flat-entry-mark-v2" / slot.lane_id
        and state.resolve() == state
        and marker["schema"] == UNCOMMITTED_ATTEMPT_SCHEMA
        and marker["status"] == "EVALUATION_NOT_COMMITTED"
        and marker["runtime_authorization_effect"] == "NONE"
        and marker["cycle_id"] == cycle
        and marker["instrument_id"] == prior["instrument_id"] == slot.instrument_id
        and marker["venue_native_id"] == prior["venue_native_id"] == slot.native_id
        and marker["prior_cursor_digest"] == cursors.current_productive_cursor_digest_v1(prior)
        and pending == dict(prior, entry_assessment_frame=marker)
    )
    cursor = cursors.parse_current_productive_sidestate_confirmation_cursor_v1(prior)
    frame = read_current_core_entry_assessment_frame_v1(cursor)
    require(frame["entry"]["decision_outcome"] not in ENTRY_OUTCOMES)
    expected = cursors.current_productive_cursor_digest_v1(pending)
    with (
        exclusive_v1(root / ".paper-opening.lock"),
        exclusive_v1(state / "first_entry_mark_v2.lock"),
    ):
        entry.validate()
        require(
            not session.accounting.fill_order
            and not any(
                path.exists() or path.is_symlink()
                for path in (
                    root / "opening-plan.json",
                    root / "opening-fill.json",
                    root / "decisions" / f"{event_ms}.json",
                )
            )
            and cursors.load_current_productive_sidestate_confirmation_cursor_v1(state) == pending
        )
        receipt = dict(
            session=root.name,
            lane=slot.lane_id,
            cycle=cycle,
            attempt=expected,
            predecessor=marker["prior_cursor_digest"],
            plan=entry.owner.windows.key,
            status="PREVIEW_ABORTED",
            authority="NONE",
        )
        immutable_json_v1(root / "independent-recovery" / (expected + ".json"), receipt)
        cursors.persist_current_productive_sidestate_confirmation_cursor_v1(
            cursor, store_root=state, expected_prior_digest=expected
        )
        require(cursors.load_current_productive_sidestate_confirmation_cursor_v1(state) == prior)


class IndependentEntry(_Entry):
    """Reuse the existing Paper preview, quantity recheck, survival and fill proof."""

    def __init__(self, owner, sample, version, models):
        self.owner = owner
        self.models = models
        self.pin = owner.windows.ready
        super().__init__(owner.session, sample, None, None, version)

    def validate(self):
        require(
            type(self.owner) is IndependentModel
            and self.owner.session is self.session
            and self.pin == self.owner.windows.ready
            and self.models is not None
            and self.models == self.owner.windows.load(self.sample.market)
            and reviews._offline.get() is self
        )
        self.owner.validate(self.sample.market)

    def prepare(self, inp, card, review):
        try:
            return self._preview(inp, card, review)
        except (ValueError, KeyError, TypeError, ArithmeticError):
            # Capture the exact failed attempt while both original locks are held.
            from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
                load_current_productive_sidestate_confirmation_cursor_v1 as load,
            )

            self.aborted = load(self.session.cursor_root)
            raise

    def _preview(self, inp, card, review):
        lane = self.session.slot.lane_id
        require(
            card.market == self.owner.current and review["card_version"] == self.version["version"]
        )
        cut = review_entry_cards_v1({lane: card}, now=self.sample.reviewed)[lane]
        cut["card_version"] = self.version["version"]
        require(
            self.sample.reviewed <= review["observed_unix"]
            and all(k == "observed_unix" or review.get(k) == v for k, v in cut.items())
        )
        if self.sample.reviewed + MINUTES * 60 >= card.market.trade_deadline:
            review["paper_comparison"] = {"blocked": ["HORIZON_CROSSES_FUNDING_OR_EXPIRY"]}
            return None
        observed = {}
        reviews._compare(inp, card, cut, "PAPER", observed)
        side = observed.get("observed_side")
        if side is None:
            return None
        self.model = self.models[side]
        require(self.model["plan"]["side"] == side)
        self.limit = affordable_limit(card, cut, side, self.sample.reviewed)
        if self.limit is None:
            review["paper_comparison"] = {"blocked": ["NO_ADMISSIBLE_PAPER_QUANTITY"]}
            return None
        if self.limit < Decimal(cut["sides"][side]["capacity_contracts"]):
            self.rechecked_limit = self.limit
        review["independent_model"] = dict(
            bundle=self.pin,
            version=self.model["version"],
            side=side,
            observations=len(self.model["rows"]),
            authority="NONE",
        )
        bound = super().prepare(inp, card, cut)
        if "paper_comparison" in cut:
            review["paper_comparison"] = cut["paper_comparison"]
        return bound

    def verify(self, session, cycle, fill, evidence, clock):
        self.validate()
        require(
            self.proof
            and session is self.session
            and self.proof[0].event_time_unix == self.sample.reviewed <= fill.event_time_unix
        )
        self.proof = (replace(self.proof[0], event_time_unix=fill.event_time_unix), *self.proof[1:])
        super().verify(session, cycle, fill, evidence, clock)
        evidence["measured_paper"].update(bundle=self.pin, plan=self.owner.windows.key)


def initial_evidence(result, capture, reviewed):
    """Keep the original funding clock and the re-admission clock separate."""
    require(
        capture.slot == reviewed.slot
        and capture.source_hashes == reviewed.source_hashes
        and capture.funding_evidence() == reviewed.funding_evidence()
        and capture.observed_unix <= reviewed.observed_unix
        and result.get("observed_unix", reviewed.observed_unix) == reviewed.observed_unix
        and result.get("source_hashes", capture.source_hashes) == capture.source_hashes
        and result.get("funding_selection", reviewed.funding_evidence().get("funding_selection"))
        == reviewed.funding_evidence().get("funding_selection")
    )
    return dict(
        result,
        observed_unix=capture.observed_unix,
        review_observed_unix=reviewed.observed_unix,
        source_hashes=capture.source_hashes,
        **capture.funding_evidence(),
    )


class IndependentModel:
    def __init__(self, session, requested, now):
        require(type(session) is ZkpPaperEntryV1)
        cfg = session.ranked_config
        check_request(session.root, cfg, session.slot.lane_id, requested)
        require(
            session.entry_admission is not None
            and session.revision == cfg["n5_source"]["repository_sha"]
        )
        session._require_current_global_assignment()
        self.session = session
        self.profile = digest(cfg)
        # A resumed flat process starts a fresh measurement generation. It cannot
        # silently inherit a model from a different session or an interrupted window.
        path = session.root / "independent-model" / uuid4().hex
        require_nonlive_write_paths_v1(path)
        path.mkdir(mode=0o700, parents=True, exist_ok=False)
        self.windows = Windows(
            path,
            dict(
                lane=session.slot.lane_id,
                session=session.root.name,
                instrument=session.slot.instrument_id,
                native=session.slot.native_id,
                revision=session.revision,
                profile=self.profile,
            ),
            now,
        )

    def validate(self, market):
        s = self.session
        require(
            type(s) is ZkpPaperEntryV1
            and s.slot == market.slot
            and self.profile == digest(s.ranked_config)
            and s.accounting.position is None
            and self.windows.root.parent == s.root / "independent-model"
            and self.windows.plan["binding"]
            == dict(
                lane=s.slot.lane_id,
                session=s.root.name,
                instrument=s.slot.instrument_id,
                native=s.slot.native_id,
                revision=s.revision,
                profile=self.profile,
            )
        )
        s.entry_admission.require_current_v1(market.observed_unix)

    def step(self, original, market, clock, kwargs, version):
        self.validate(market)
        require("paper_card" in kwargs and reviews._offline.get() is None)
        self.current = market
        sample = Sample(original, market.observed_unix, market.observed_unix)
        require(
            original.slot == market.slot
            and original.source_hashes == market.source_hashes
            and original.market_event_unix == market.market_event_unix
            and original.book_event_unix == market.book_event_unix
            and original.mark == market.mark
            and original.observed_unix <= sample.reviewed
        )
        point = dict(
            lane=original.slot.lane_id,
            native=original.slot.native_id,
            instrument=original.slot.instrument_id,
            mark=str(original.mark),
            event=original.market_event_unix,
            book=original.book_event_unix,
            received=original.observed_unix,
            reviewed=sample.reviewed,
            booked=sample.booked,
            deadline=original.trade_deadline,
            sources=original.source_hashes,
            card=version["version"],
        )
        self.windows.observe(point)
        models = self.windows.load(original)
        if models is None:
            return self.session.step_v1(market, clock=clock, **kwargs)
        from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
            load_current_productive_sidestate_confirmation_cursor_v1 as load,
        )

        prior = load(self.session.cursor_root)
        entry = IndependentEntry(self, sample, version, models)
        entry.aborted = None
        token = reviews._offline.set(entry)
        try:
            return self.session.step_v1(market, clock=clock, **kwargs)
        except (ValueError, KeyError, TypeError, ArithmeticError):
            if entry.aborted is not None and prior is not None:
                _restore_failed_preview(entry, prior, entry.aborted)
            raise
        finally:
            reviews._offline.reset(token)
            self.session.measured_cap = None
