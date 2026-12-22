"""Isolated synthetic development, causal validation and witnessed economic replay."""

import json
from copy import deepcopy
import numpy as np
import pytest
from src.experiments import double_play_attention_v1 as a
from src.experiments import double_play_model_selection_v1 as selection
from src.experiments import double_play_training_evidence_v1 as training
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_online_learning_v1 as prior
from tests.ops import test_scheduled_double_play_v1 as regular

memory = a.memory
NS = memory.NS
signed = prior.signed


def path():
    return [
        memory.quote(
            str(i),
            t * NS,
            (t - 1) * NS,
            str(m),
            [[str(m - 1), "2"]],
            [[str(m + 1), str(i + 1)]],
            "1",
        )
        for i, (t, m) in enumerate([(10, 100), (71, 101), (96, 99), (100, 102)])
    ]


@pytest.mark.parametrize("name", a.METHODS)
def test_reverse_pass(name):
    net = a._initial(name)
    w = memory.features("PAPER", path(), 100 * NS)
    assert w["counts"] == [2, 3, 4]
    idx = int(name == "pretrained")
    y, cache = a._forward(net, name, w)
    g = a._gradient(net, cache, y[idx] - 0.31, idx)

    def loss():
        return (a._forward(net, name, w)[0][idx] - 0.31) ** 2 / 2

    for key, v in net.items():
        for j in np.ndindex(v.shape):
            old = v[j]
            v[j] = old + 1e-6
            plus = loss()
            v[j] = old - 1e-6
            minus = loss()
            v[j] = old
            assert g[key][j] == pytest.approx((plus - minus) / 2e-6, abs=1e-9, rel=1e-6)
        if key in ("query", "key", "value"):
            assert np.all(np.linalg.norm(g[key], axis=(1, 2)) > 0)


def test_self_supervised_separation_and_restart():
    v = a.initial("PAPER", digest("scope"))
    rows = path()
    assert a.predict(v, rows, 100 * NS)["status"] == "INSUFFICIENT_HISTORY"
    original = v["body"]["weights"]
    assert original["pretrained"] == original["multi_scale"]
    aux = a.advance(v, paths=[rows], labels=[], at=101 * NS, receipt=digest(1))
    assert aux["body"]["auxiliary"] == 3 and aux["body"]["count"] == 0
    for name, w in aux["body"]["weights"].items():
        if name == "pretrained":
            assert w["query"] != original[name]["query"] and w["out"][0] == original[name]["out"][0]
        else:
            assert w == original[name]
    assert a.predict(aux, rows, 102 * NS)["status"] == "INSUFFICIENT_HISTORY"
    result = a.advance(aux, paths=[], labels=[(rows, 0.009)], at=103 * NS, receipt=digest(2))
    predictions = a.predict(result, rows, 104 * NS)
    assert predictions == a.predict(json.loads(json.dumps(result)), rows, 104 * NS)
    assert len(set(predictions["predictions"].values())) == 5
    with pytest.raises(ValueError, match="LOOKAHEAD"):
        a.predict(result, rows, 103 * NS)
    with pytest.raises(ValueError, match="ORDER"):
        a.advance(result, paths=[rows], labels=[], at=105 * NS, receipt=digest(2))
    result["body"]["weights"]["multi_head"]["value"][1][0][0] = 42
    with pytest.raises(ValueError, match="SEAL"):
        a.predict(result, rows, 104 * NS)


@pytest.mark.parametrize(
    "fault", ["future", "duplicate", "side", "book", "nan", "leak", "clock", "nonfinal"]
)
def test_unusable_history(fault):
    rows = path()
    if fault == "nonfinal":
        minutes = [
            dict(received=9000, original_row=[(60 * i + 1) * 1000, 0, 0, 0, "1", "1"])
            for i in range(120)
        ]
        assert len(memory.bars(minutes, 9000 * NS)) == 30
        minutes[-1]["original_row"][-1] = "0"
        with pytest.raises(ValueError, match="FINALITY"):
            memory.bars(minutes, 9000 * NS)
        return
    rows[-1].update(
        dict(
            future=dict(known=101 * NS),
            duplicate=dict(key="0"),
            side=dict(held="-1"),
            book=dict(book_time=80 * NS),
            nan=dict(bids="NaN"),
            leak=dict(net="2"),
            clock=dict(time=90 * NS),
        )[fault]
    )
    with pytest.raises(ValueError, match="MEMORY"):
        memory.features("PAPER", rows, 100 * NS)


def test_owner_training_and_phase_choice(tmp_path, monkeypatch):
    s = regular._series_fixture(tmp_path, monkeypatch)
    owner = regular.study
    study = owner.bridge._read(s.store / "scheduled-2-s2" / owner.NAME)
    contract = dict(
        instrument="X", spec=digest(s.contract["contract"]), currency="USD", taker=".001"
    )
    window = dict(start_ns=NS, end_ns=2 * NS)
    draft = dict(
        request=dict(contract=digest(contract), design=dict(variants=2), embargo_ns=NS),
        development=sealed(dict(spec=dict(contract=contract, windows={"1": window}), completed={})),
        validation=dict(start_ns=(s.t + 1) * NS, end_ns=(s.t + 2) * NS),
        train=window,
    )
    args = dict(
        base=s.store.parent / "scheduled-test-slots-v1",
        store=s.store,
        scope=study["batch"]["scope"],
    )
    cohort = signed.paper.loop.study_prepare_learning(draft, **args)
    assert "learning" not in draft
    with pytest.raises(ValueError, match="DRAFT"):
        signed.paper.loop.study_prepare_learning(sealed(draft), **args)
    with pytest.raises(ValueError, match="NO_LABEL"):
        signed.paper.loop.study_prepare_learning(
            dict(draft, train=dict(start_ns=(s.t - 500) * NS, end_ns=(s.t - 1) * NS)), **args
        )
    models = cohort["models"]
    assert len(models["body"]["methods"]) == 11
    for seq in models["body"]["sequence"].values():
        assert seq["body"]["count"] == 1 and seq["body"]["auxiliary"] == 1
    damaged = deepcopy(cohort["scheduled"])
    damaged[-1]["quotes"][-1]["mark"] = "123"
    with pytest.raises(ValueError, match="QUOTE_BINDING"):
        training._scheduled(damaged, contract, s.t * NS)
    plan, result, rows, _ = prior.panel()
    for r in rows:
        r["models"] = models["sha256"]
        obs = r["observations"]
        obs.update({k: dict(obs["zero"]) for k in a.METHODS})
        old, new = ("sgd", "attention") if r["regime"] == "early" else ("adaptive", "pretrained")
        obs[new], obs[old] = obs[old], obs[new]
    chosen = selection.select(plan, result, rows, models, True)
    proposal = selection.proposal(digest("example"), digest("head"), s.t * NS, chosen)
    assert proposal["by_regime"] == dict(early="attention", late="pretrained")
    assert selection.select(plan, result, rows, models, False)["body"]["status"] == "HOLD"
    rows[-1]["status"] = "UNMEASURED"
    assert selection.select(plan, result, rows, models, True)["body"]["status"] == "HOLD"
    p = dict(learning=dict(cohort, predecessor=proposal))

    def event(kind, t):
        return dict(
            decision=kind,
            kind=kind,
            known=t,
            mark_time=t,
            book_time=t,
            at=t + 1,
            expires=t + 1,
            mark="100",
            target="-1" if kind == "EXIT" else None,
            book=dict(bids=[["99", "2"]], asks=[["101", "1"]]),
        )

    e = event("EXIT", s.t + 12)
    start = dict(kind="OPEN", decision="A", target="1")
    prefix = [start, event("HOLD", s.t + 1), e]
    ctx = dict(prefix=prefix, captures={"EXIT": sealed(dict(captured_ns=(s.t + 12) * NS))})
    for phase, key in proposal["by_regime"].items():
        ctx["regime"] = phase
        pred = selection.capture(p, ctx, e)
        assert pred["selected"]["method"] == key
        assert pred["selected"]["version"] == models["body"]["sequence"]["SHORT"]["sha256"]
        assert pred["selected"]["authority"] == "NONE"
        assert pred["selected"]["choice"] == pred["choices"][key]
        assert pred["selected"]["expected_net_quote"] == pred["expected_net_quote"][key]
        later = dict(event("HOLD", s.t + 40), mark="999999")
        assert pred == selection.capture(
            p, dict(ctx, tape=sealed(dict(events=prefix + [later]))), e
        )
        assert selection.capture(p, dict(ctx, prefix=[start, e]), e)["status"] == "NO_SEQUENCE"
        assert (
            selection.capture(p, dict(ctx, prefix=[*prefix[:1], dict(prefix[1], mark="99"), e]), e)[
                "prediction"
            ]
            != pred["prediction"]
        )


def test_mark_recovery(tmp_path, monkeypatch, n1_path_reservation):
    root = tmp_path.resolve()
    fw = prior.market.future
    args = prior.market._case(root, monkeypatch, 1)
    first = fw._settle(*args)["online"]
    assert first["context_state"] == "INSUFFICIENT_HISTORY"
    assert fw._settle(*args)["online"] == first
    with monkeypatch.context() as patch:

        def reject(*args, **kw):
            raise AssertionError("Training in validation or dispatch")

        patch.setattr(a, "advance", reject)
        val = fw._settle(*prior.market._case(root, patch, 2, 4))["online"]
        assert not val["training"] and set(val["context_errors"]) == set(a.METHODS)
    args = prior.market._case(root, monkeypatch, 5)
    recovered = fw._settle(*args)["online"]
    assert recovered["context_state"] == "STALE" and not recovered["context_errors"]
    assert recovered["context_before"] == first["context_after"]
    fresh = fw._settle(*prior.market._case(root, monkeypatch, 6, 4))["online"]
    assert fresh["context_state"] == "FROZEN" and len(fresh["context_errors"]) == 5
    folder = root / "market-research-v1/online-v1"
    files = list(folder.glob("*/sequence/*.json"))
    assert len(files) == 2
    file = next(f for f in files if f.stem == recovered["context_after"])
    payload = json.loads(file.read_text())
    assert payload["body"]["body"]["count"] == 2
    assert payload["body"]["body"]["auxiliary"] == 58
    payload["body"]["body"]["weights"]["pretrained"]["key"][0][0][0] += 1
    file.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="PACKET_DIGEST_MISMATCH"):
        prior.market._case(root, monkeypatch, 7)


def _study_training(p):
    """Small synthetic owner series within the test mandate's unused training interval."""
    spec = signed.study.prior.paper.CONTRACT.to_dict()
    contract = p["development"]["body"]["spec"]["contract"]
    scope = dict(implementation="a" * 40, currency="USD", fee=".001")
    batch = dict(
        created=100,
        completed=190,
        session="scheduled-80-s2",
        slot=2,
        scope=scope,
        projection=digest("training-only"),
        instrument="TEST",
        native="TEST",
        admission=digest("admitted"),
        rows=[],
    )
    quotes = []
    for action, t in (("HOLD", 107), ("TURN", 126)):
        q = memory.quote(action, t * NS, t * NS, "100", [["99", "5"]], [["101", "3"]], "1")
        quotes.append(q)
        batch["rows"].append(
            dict(
                decision=action,
                episode="ep",
                observed=t,
                stamp=t + 0.4,
                features=dict(action=action, spread_bps="200", book_age_seconds=0),
                mark="100",
                old="1",
                target="-1",
                parent=digest("ep"),
                source_episode=digest("source"),
                windows={
                    "60": dict(
                        status="MEASURED", label="BOOKED_TURN", known_at=187, turn_minus_exit="1"
                    )
                },
            )
        )
    flags = dict(authority="NONE", productive_apply_authorized=False)
    plan = dict(**flags, schema="scheduled_double_play.v1", batch=batch, frozen_at=191)
    sample = dict(
        decision="TURN",
        episode="ep",
        source=digest("source"),
        learning=digest("ep"),
        known_at=187,
        net="1",
        nominal="100",
        net_fraction=".01",
    )
    model = dict(
        **flags,
        schema="scheduled_turn_net.v1",
        session=batch["session"],
        study=digest(plan),
        frozen_at=192,
        admission=batch["admission"],
        horizon_seconds=60,
        arms=dict(LONG=dict(samples=[]), SHORT=dict(samples=[sample])),
        contract=dict(
            contract=spec,
            revision=scope["implementation"],
            binding=dict(instrument_id="TEST", venue_native_id="TEST"),
        ),
    )
    items = [dict(model=model, plan=plan, quotes=quotes)]
    return dict(scheduled=items, models=training._scheduled(items, contract, 295 * NS))


class Witnessed(signed.SignedSeries):
    def start(self, run):
        self.clock = run.clock
        super().start(run)

    def enroll(self):
        self.p["learning"] = _study_training(self.p)
        self.p["request"]["design"].update(variants=2, alternative=".95")
        super().enroll()

    def send(self, data, step):
        if data and data.get("kind") == "CAPTURE":
            at = self.clock[0]
            self.clock[0] = 418
            hold = deepcopy(data["prefix"][-1])
            hold.update(
                kind="HOLD",
                decision="PRE",
                target=None,
                known=418,
                at=419,
                expires=419,
                mark_time=418,
                book_time=418,
                mark="107",
                book=dict(bids=[["106", "4"]], asks=[["108", "7"]]),
            )
            for g in hold["guards"].values():
                g.update(known=418, expires=419, position="1", target="1", decision="PRE")
            ref = signed.study.archive(self.a, "scheduled-105-s5", 418, 0, hold)
            super().send(dict(kind="POINT", prefix=[hold], archive=[ref]), step)
            self.clock[0] = at
        return super().send(data, step)


def test_signed_economic_review(tmp_path, monkeypatch):
    s = Witnessed(tmp_path, monkeypatch)
    run, data, _ = s.sample(monkeypatch, prior.proof.__wrapped__())
    pred = deepcopy(s.adapter.ack["context"]["predictions"]["EXIT"])
    assert pred["status"] == "FROZEN" and len(pred["choices"]) == 11
    run.clock[0] = 481
    s.frame = data["tape"]["body"]["events"][-1]
    ref = data["archive"][-1]
    s.market(ref)
    file = signed.paper._path(s.d.receiver, ref)
    signed.study.put(
        file, dict(status="WAIT", decision_id="FINAL_HOLD", source_hashes=s.snap["hashes"])
    )
    s.adapter.after(file)
    run.clock[0] = 484
    s.adapter.finish()
    ack = s.adapter.ack
    assert not s.adapter.failure, (s.adapter.failure, ack["action"])
    assert s.adapter.done and ack["authenticated"] and ack["authority"] == "NONE"
    assert ack["comparison"]["body"]["status"] == "HOLD"
    assert len(list((s.d.owner / "witnesses").glob("*.json"))) == 5
    (fact,) = (s.d.owner / "reviews").glob("*.json")
    review = s.d.get("reviews", fact.stem)
    row = review["comparison"]
    assert row["status"] == "PAIRED" and row["forecast"] == digest(pred)
    assert set(row["observations"]) == set(pred["choices"])
    for k, item in row["observations"].items():
        role = "baseline" if pred["choices"][k] == "TURN" else "candidate"
        assert item["terminal_net"] == review["accounts"]["arms"][role]["net"]
    current = signed.study.c.current(s.root, program=sealed(s.p), trusted=s.key)
    assert current["comparison"] == ack["comparison"]


def test_reserved_validation_hour_never_pretrains(tmp_path, monkeypatch, n1_path_reservation):
    root = tmp_path.resolve()
    fw = prior.market.future
    args = prior.market._case(root, monkeypatch, 1)
    base = root / "market-research-v1"
    folder = base / "sessions" / args[1].session(1)
    plan = fw.read_v1(folder / "plan.json")
    _, request = fw.feedback._context(plan, fw.read_captured_mark_archive_v1(folder / "context"))
    fw.cycle._bar_roles(base, [(request, "VALIDATION")], register=True)
    with pytest.raises(ValueError, match="MARKET_ROLE_CONFLICT"):
        fw._settle(*args)
    assert not list((base / "online-v1").rglob("*.json"))


def test_replicate_exact_selected_version(monkeypatch):
    """Isolate draft preparation after a synthetic verified selection."""
    from types import SimpleNamespace

    loop = signed.paper.loop
    spec = signed.study.prior.paper.CONTRACT.to_dict()
    contract = dict(instrument="TEST", spec=digest(spec), currency="USD", taker=".001")
    draft = dict(
        source=digest("code"),
        request=dict(
            regimes=["early"],
            risk_policy=digest("policy"),
            issued_ns=300 * NS,
            contract=digest(contract),
            design=dict(variants=2),
            embargo_ns=NS,
        ),
        development=sealed(dict(spec=dict(contract=contract, windows={}), completed={})),
        validation=dict(start_ns=296 * NS, end_ns=298 * NS),
        train=dict(start_ns=NS, end_ns=5 * NS),
    )
    cohort = _study_training(draft)
    version = cohort["models"]["sha256"]
    scope = cohort["scheduled"][0]["plan"]["batch"]["scope"]
    old = sealed(dict(draft, learning=cohort))
    prev = dict(
        directory=SimpleNamespace(get=lambda *args: old),
        trusted_program=old["sha256"],
        expected=digest("head"),
        root=None,
    )
    result = dict(
        status="RESEARCH_PROPOSAL",
        models=version,
        known_ns=250 * NS,
        by_regime=dict(early="attention"),
    )
    monkeypatch.setattr(loop, "study_successor", lambda **kw: result)
    args = dict(base=None, store=None, scope=scope, previous=prev)
    assert loop.study_prepare_learning(draft, **args) == dict(cohort, predecessor=result)
    for fault in (dict(status="HOLD"), dict(known_ns=301 * NS), dict(models=digest("different"))):
        with monkeypatch.context() as patch:
            patch.setattr(loop, "study_successor", lambda **kw: dict(result, **fault))
            with pytest.raises(ValueError, match="PREDECESSOR"):
                loop.study_prepare_learning(draft, **args)
