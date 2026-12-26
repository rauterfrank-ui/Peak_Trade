"""Independent virtual accounts only. No replacement of entry gates or replay results."""

from types import SimpleNamespace
import pytest

from scripts.ops import independent_paper_model_v1 as model
from scripts.ops import run_zkp_lane1_paper_v1 as paper
from scripts.ops.paper_evidence_v1 import host, measurement
from src.ops.ranked_slot_run_source_v1 import read_ranked_paper_slot_v1
from tests.ops.test_paper_evidence_ranked_v1 import ranked_inputs

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def point(w, at, price):
    b = w.plan["binding"]
    return dict(
        lane=b["lane"],
        instrument=b["instrument"],
        native=b["native"],
        event=at - 0.2,
        book=at - 0.1,
        received=at - 0.05,
        reviewed=at,
        booked=at,
        deadline=at + 3000,
        mark=str(price),
    )


def train(w, direction):
    for i in range(3):
        at = w.plan["registered"] + 2 + i * 310
        w.observe(point(w, at, 100))
        w.observe(point(w, at + 302, 100 + direction * 2))
        if i < 2:
            assert w.ready is None
    assert w.ready is not None


def test_window_clock_integrity_and_isolation(tmp_path):
    w = model.Windows(tmp_path.resolve(), dict(lane="LANE_2", native="X", instrument="x"), 1000)
    train(w, 1)
    with pytest.raises(ValueError, match="MODEL_BINDING"):
        w.observe(dict(point(w, 2000, 110), lane="LANE_5"))
    tick = SimpleNamespace(market_event_unix=w.last + 1, book_event_unix=w.last + 2)
    assert w.load(tick) is None
    tick.market_event_unix += 1
    versions = w.load(tick)
    assert versions["BUY"]["versions"][-1]["gross"] == pytest.approx(0.02)
    assert versions["SELL"]["versions"][-1]["gross"] == pytest.approx(-0.02)
    file = w.root / (w.ready + ".json")
    file.write_text("{}")
    with pytest.raises(ValueError, match="MODEL_BINDING"):
        w.load(tick)


def test_late_window_is_discarded(tmp_path):
    w = model.Windows(tmp_path.resolve(), dict(lane="LANE_5", native="Y", instrument="y"), 1000)
    w.observe(point(w, 1010, 100))
    w.observe(point(w, 1310, 105))
    assert not w.completed
    w.observe(point(w, 1319, 103))
    assert not w.completed and w.pending["reviewed"] == 1319
    w.observe(point(w, 1620, 101))
    assert len(w.completed) == 1


@pytest.mark.parametrize(
    "lane,direction,near,trend",
    [
        (2, 1, False, 1),
        (2, -1, False, -1),
        (5, 1, False, 1),
        (5, -1, False, -1),
        (5, 1, True, 1),
        (2, 1, False, 0),
        (5, -1, False, 0),
    ],
)
def test_ranked_model_to_virtual_fill(tmp_path, monkeypatch, lane, direction, near, trend):
    root, revision, cfg, tape = ranked_inputs(tmp_path, monkeypatch, lane, direction, near)
    for wrong in ("scheduled-alias", "other-session"):
        with pytest.raises(ValueError, match="MODEL_BINDING"):
            model.check_request(root, cfg, cfg["lane"], wrong)
    for wrong in (
        dict(cfg, authority="LIVE"),
        dict(cfg, lane="LANE_3"),
        dict(cfg, surface="SHADOW"),
        dict(cfg, session_id="fake"),
    ):
        with pytest.raises(ValueError, match="MODEL_BINDING"):
            model.check_request(root, wrong, cfg["lane"], root.name)
    slot = read_ranked_paper_slot_v1(cfg)[1]
    bound = paper._read_cap24_binding(
        root.with_name(root.name + "-entry") / root.name / "cap24" / cfg["lane"],
        entry_repository_sha=revision,
    )
    session = paper.ZkpPaperEntryV1(
        root=root,
        repo=paper.REPO,
        revision=revision,
        initial_market=tape[0].market,
        duration=7200,
        slot=slot,
        ranked_config=cfg,
        entry_bound=bound,
    )
    cards = paper.InstrumentCardStreamV1(
        root=root,
        bound=bound,
        lane_id=slot.lane_id,
        source_mode="PAPER",
        session_id=root.name,
        budget_source=paper.paper_budget_source_v1(lambda: session),
        ranking_bound=bound,
    )
    owner = model.IndependentModel(session, root.name, tape[0].reviewed - 960)
    train(owner.windows, trend)
    opened = False
    forecasts = []
    for sample in tape:
        m = host.decision_market(sample, cards.market)

        def clock(sample=sample):
            return sample.booked

        v = cards.update_v1(m, now=sample.reviewed)
        _, kwargs = paper._entry_arguments(None, session, cards, v, True, clock)
        with cards.observe_v1():
            result = owner.step(sample.market, m, clock, kwargs, v)
        cards.complete_v1(result)
        assert model.reviews._offline.get() is None
        comparison = result.get("entry_review", {}).get("paper_comparison", {})
        if "prediction" in comparison:
            forecasts.append(comparison["prediction"])
        if result["status"] == "FIRST_FILL_BOOKED":
            plan, files = measurement.opening(root, result, slot.lane_id, slot.native_id)
            measured = plan["measured_paper"]
            assert (
                measured["plan"] == owner.windows.key and measured["bundle"] == owner.windows.ready
            )
            assert measured["model"] == plan["entry_review"]["independent_model"]["version"]
            assert session.accounting.fill_order == [result["fill"]["fill_id"]]
            assert result["orders_sent"] == result["permits_created"] == 0 and len(files) == 3
            opened = True
            break
    assert opened is (not near and trend != 0)
    if trend == 0:
        assert forecasts and all(
            f["choice"] == "WAIT" and f["expected_net_quote"] < 0 for f in forecasts
        )
        assert not session.accounting.fill_order


@pytest.mark.parametrize("lane", [2, 5])
def test_solo_cli_opt_in_and_cold_account(tmp_path, monkeypatch, lane):
    import json
    from scripts.ops import slot2_paper_v1, slot5_paper_v1

    root, _, _, _ = ranked_inputs(tmp_path, monkeypatch, lane, 1, False, count=0)
    cli = slot2_paper_v1 if lane == 2 else slot5_paper_v1
    args = ["start", "--run-root", str(root), "--duration-seconds", "7200"]
    monkeypatch.setenv("PT_INDEPENDENT_PAPER_MODEL_SESSION", "wrong-session")
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code == 2 and not root.exists()
    monkeypatch.setenv("PT_INDEPENDENT_PAPER_MODEL_SESSION", root.name)

    def wait(seconds):
        if len(list((root / "public").glob("*/result.json"))) >= 4:
            (root / "STOP").touch()

    monkeypatch.setattr(paper, "sleep", wait)
    assert cli.main(args) == 0
    (plan,) = list((root / "independent-model").glob("*/plan.json"))
    assert json.loads(plan.read_bytes())["binding"]["lane"] == f"LANE_{lane}"
    assert not (root / "opening-fill.json").exists()
    assert len(list((root / "decisions").glob("*.json"))) >= 2
