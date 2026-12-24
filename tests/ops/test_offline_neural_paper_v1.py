"""Synthetic clocks and isolated Paper accounts. No host or installed receiver."""

from types import SimpleNamespace
from copy import deepcopy
from decimal import Decimal
import pytest
from scripts.ops import offline_neural_paper_v1 as x
from tests.ops import test_double_play_paper_pair_v1 as pair
from tests.ops.test_development_series_v1 import batch, NS
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from src.experiments import double_play_study_frame_v4 as frame

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def examples(t, session, values):
    rows = []
    for i, net in enumerate(values):
        pieces = [
            batch(t + i * 300 + j * 100, s, session + i, net=net) for j, s in enumerate((1, -1))
        ]
        a, b = pieces
        for key in ("packets", "targets", "sources"):
            a[key] += b[key]
        for p in a["packets"]:
            p["spread_bps"] = "10"
        rows.append(a)
    return x.entwicklung.episodes(rows)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    folder = tmp_path / "offline"
    folder.mkdir(mode=0o700)
    chain = pair.chain.__wrapped__(monkeypatch)
    clock = chain[0]
    dev = pair.run(*pair.build(chain, start=3000))
    prior = sealed(dict(dev["body"], session="scheduled-101-s2"))
    spec = pair.CONTRACT.to_dict()
    contract = dict(
        instrument=spec["symbol"],
        currency=spec["quote_currency"],
        spec=digest(spec),
        taker=pair.COSTS["taker"],
    )
    history = examples(10, 80, [0.2, 0.2, 0.2, -0.1, -0.1, -0.1])
    models = x.training.prepare(history, contract, spec, 2000 * NS)
    ref = examples(2100, 91, [0.2, 0.1])

    def win(a, b):
        return dict(start_ns=a * NS, end_ns=b * NS)

    def build(block=16, previous=None, minimum="0"):
        inputs, terms = pair.build(chain, slot=5, development=prior, block=block)
        tape = inputs.pop("tape")
        order = inputs["order"]
        if block != 16:
            sel = dict(inputs["selection"]["body"], session=f"scheduled-{block + 200}-s5")
            clock[0] = sel["start_ns"] // NS + 1
            _, load = pair.prior.load(order, pair.prior.bind(order, sel), pair.prior.artifacts())
            inputs.update(selection=sealed(sel), load=load)
            tape = sealed(dict(tape["body"], session=sel["session"], load=load["sha256"]))
            clock[0] = terms["end"] + 2
        cmp = order["body"]["pair"]
        revision = cmp["revision"]
        rule = dict(
            contract=digest(contract),
            fresh_ns=2 * NS,
            revision=revision,
            max_exits=5,
            quantity="1",
            max_mark="200",
            max_rate=".05",
            max_settlements=2,
            low="1",
            high="200",
            through_ns=9000 * NS,
        )
        ds = dict(
            contract=contract,
            pair=cmp,
            trained_ns=2600 * NS,
            windows={"1": win(2700, 2800), "2": win(2900, 3100)},
        )
        p = dict(
            rule=digest(rule),
            train=dict(win(2000, 2650), groups=[e["group"] for e in ref]),
            validation=win(3200, 3300),
            request=dict(
                embargo_ns=NS,
                regimes=["early"],
                design=dict(variants=2),
                economics={},
                risk_policy=digest("risk"),
                contract=digest(contract),
                instrument="TEST",
                currency="USD",
            ),
            development=sealed(
                dict(
                    spec=ds,
                    completed={
                        "1": dict(run=100, result=prior["body"]["shadow"]),
                        "2": dict(run=101, result=prior["sha256"]),
                    },
                )
            ),
        )
        packet = frame.prepare(p, ref, spec, prior, delay_ms=1)
        p.update(
            originals=dict(paper=packet, packet_bytes=1000000, schema=frame.VERSION),
            learning=dict(episodes=history, models=deepcopy(models)),
        )
        auth = frame.authorization(
            p, order, "early", actions={k: ["HOLD", "TURN", "CLOSE"] for k in pair.study.ROLES}
        )
        from scripts.ops.autonomy_control_v1 import papiermodell as pm

        def window(a, b):
            return dict(win(a, b), data=digest(a), groups=[digest(b)])

        p.update(
            family=digest("new"),
            source=digest("source"),
            calendar=[dict(shadow=window(3450, 3500))],
        )
        p["request"].update(
            floor="0",
            coverage="1",
            stress_floor="0",
            max_loss="1",
            history=[],
            issued_ns=3350 * NS,
            expiry_ns=9200 * NS,
            windows=[window(3550, 8900)],
            economics=dict(duration_ns=NS, min_span_ns=NS, candidate="1", delta="1"),
        )
        old = deepcopy(p)
        old.update(family=digest("old"), calendar=[dict(shadow=window(3050, 3100))])
        old["request"].update(issued_ns=3000 * NS, windows=[window(3200, 3300)])
        methods = dict(early="network")
        old["learning"]["predecessor"] = dict(by_regime=methods, models=models["sha256"])
        report = sealed(
            dict(
                disposition="REPLICATED",
                study=digest(old),
                winners=methods,
                outcomes=dict(
                    missing_exposures=[],
                    paired_exposures=[
                        dict(side=side, regime="early", count=1) for side in ("LONG", "SHORT")
                    ],
                ),
            )
        )
        trial = dict(
            scope="PAPER_COUNTERFACTUAL",
            study=digest(old),
            head=digest("head"),
            report=report["sha256"],
            target=digest(p),
            control="TURN",
            revision=revision,
            models=models["sha256"],
            methods=methods,
            issued_ns=3400 * NS,
            expires_ns=9000 * NS,
        )
        cfg = dict(paper_trial=digest(trial), revision=revision)
        bridge = SimpleNamespace(
            c=SimpleNamespace(p=p, root=folder, cfg=cfg, key=digest(p)),
            key=digest(trial),
            valid=True,
        )
        bridge.c.directory = SimpleNamespace(
            get=lambda group, key: trial if group == "paper_trials" and key == bridge.key else None,
            checkpoint=lambda key: key if bridge.valid else None,
        )
        # Controlled external report and clock. The real comparison checks policy,
        # independent exposures, windows, frozen version, scope and withdrawal.
        monkeypatch.setattr(pm.loop, "_study_report", lambda *a, **kw: (old, report, 3330 * NS))
        monkeypatch.setattr(pm.study.registration, "time_ns", lambda: clock[0] * NS)
        body = dict(
            scope=x.SCOPE,
            authority="NONE",
            trial=bridge.key,
            basis=dict(order=order, regime="early", protection=auth),
            rule=rule,
            parents=inputs,
            terms=terms,
            previous=previous,
            minimum_delta=minimum,
            quantities=dict(minimum="1", maximum="5", lot="1"),
        )

        def open_trial():
            return x.Rehearsal(folder, bridge, sealed(body), trusted=digest(body))

        prefix = tape["body"]["events"][:2]

        def freeze():
            clock[0] = prefix[-1]["known"]
            return open_trial().freeze(prefix, trusted_prefix=digest(prefix))

        def settle():
            clock[0] = terms["end"] + 2
            return open_trial().settle(tape, trusted_tape=tape["sha256"])

        return SimpleNamespace(**locals())

    return SimpleNamespace(**locals())


def test_accounts_cold_read_and_return(lab):
    a = lab.build()
    f = a.freeze()
    assert a.freeze() == f
    r = a.settle()
    assert a.settle() == r
    body = r["body"]
    assert body["decisions"] == [f["sha256"]] and not body["training_allowed"]
    assert body["authority"] == "NONE" and not body["productive_apply_authorized"]
    trace = f["body"]["history"]
    for k, target in [(frame.METHOD, "TURN"), ("network", "CLOSE")]:
        arm = body["accounts"][k]["body"]["arms"]["candidate"]
        row = arm["events"][1]
        assert row["action"] == target and row["read_net_quote"] == trace[k][0]["quote"]
    assert Decimal(body["delta"]) < 0 and body["next_method"] == frame.METHOD
    assert body["consumed"] == body["accounts"]["network"]["sha256"]


@pytest.mark.parametrize(
    "fault",
    [
        "changed",
        "stale",
        "missing",
        "revoked",
        "veto",
        "weights",
        "partition",
        "late",
        "version",
        "winner",
        "rule",
        "depth",
    ],
)
def test_holds(lab, fault):
    a = lab.build()
    if fault == "changed":
        a.freeze()
        a.prefix[-1]["mark"] = "109"
        a.tape.update(sealed(a.tape["body"]))
    if fault == "revoked":
        a.freeze()
        a.bridge.valid = False
    if fault == "veto":
        a.prefix[-1]["guards"]["candidate"]["allowed"] = False
    if fault == "depth":
        a.prefix[-1]["book"]["bids"][0][1] = "0.1"
    if fault == "stale":
        a.prefix[-1]["book_time"] -= 12
    if fault == "weights":
        a.freeze()
        path = lab.folder / (a.trial["models"] + ".model")
        path.write_bytes(path.read_bytes() + b" ")
    if fault == "partition":
        p = deepcopy(a.p)
        p["learning"]["episodes"] = lab.ref
        p["learning"]["models"] = x.training.prepare(lab.ref, lab.contract, lab.spec, 2600 * NS)
        with pytest.raises(ValueError, match="OVERLAP"):
            x._models(p, a.rule)
        return
    if fault == "version":
        a.p["learning"]["models"]["body"]["versions"]["SHORT"]["body"]["network"]["c"] += 1
    if fault == "winner":
        a.trial["methods"]["early"] = "sgd"
        a.body["trial"] = a.bridge.key = a.cfg["paper_trial"] = digest(a.trial)
    if fault == "rule":
        a.body["rule"]["quantity"] = "2"
    with pytest.raises((ValueError, FileNotFoundError)):
        if fault in ("missing", "changed", "revoked", "weights"):
            a.settle()
        elif fault == "late":
            a.open_trial().freeze(a.prefix, trusted_prefix=digest(a.prefix))
        else:
            a.freeze()
    assert not list(lab.folder.glob("*.outcome"))


@pytest.mark.parametrize("minimum,method", [("0", frame.METHOD), ("-100", "network")])
def test_precommitted_boundary_changes_next_reader(lab, minimum, method):
    a = lab.build(minimum=minimum)
    a.freeze()
    old = a.settle()
    b = lab.build(block=17, previous=old["sha256"], minimum=minimum)
    decision = b.freeze()["body"]
    assert decision["method"] == method
    assert decision["choice"] == ("TURN" if method == frame.METHOD else "CLOSE")
    assert decision["active"] == decision["history"][method][-1]
    row = b.settle()["body"]
    assert row["previous"] == old["sha256"]
    assert row["consumed"] == row["accounts"][method]["sha256"]
    assert row["models"] == old["body"]["models"]
    assert len(row["lineage"]) == 2


def test_changed_prior_or_consumed_choice_fails(lab):
    a = lab.build()
    f = a.freeze()
    with pytest.raises(ValueError, match="STATE"):
        obj = a.open_trial()
        obj.method = frame.METHOD
        obj.freeze(a.prefix, trusted_prefix=digest(a.prefix))
    path = next(lab.folder.glob("*.decision"))
    path.write_bytes(x.encode(sealed(dict(f["body"], choice="TURN"))))
    with pytest.raises(ValueError, match="READBACK"):
        a.settle()


def test_no_lookahead_and_no_implicit_second_decision(lab):
    a = lab.build()
    prefix = deepcopy(a.prefix)
    prefix.append(
        dict(prefix[-1], decision="second", target="1", known=3623, at=3624, expires=3624)
    )
    with pytest.raises(FileNotFoundError):
        a.open_trial().freeze(prefix, trusted_prefix=digest(prefix))
    assert not list(lab.folder.glob("*.decision"))


def test_unapproved_or_reused_parent(lab):
    a = lab.build()
    a.freeze()
    old = a.settle()
    with pytest.raises(ValueError, match="PARENT"):
        lab.build(block=17, previous=old["sha256"], minimum="-10").open_trial()
    with pytest.raises(ValueError, match="PARENT"):
        lab.build(previous=old["sha256"]).open_trial()


def test_no_fork_or_restart_without_feedback(lab):
    a = lab.build()
    a.freeze()
    old = a.settle()
    with pytest.raises(ValueError, match="CONFLICT"):
        lab.build(block=17).open_trial()
    b = lab.build(block=17, previous=old["sha256"])
    b.freeze()
    with pytest.raises(ValueError, match="CONFLICT"):
        lab.build(block=18, previous=old["sha256"]).open_trial()


def test_excess_funding_cannot_enter_feedback(lab):
    a = lab.build()
    a.freeze()
    a.tape["body"]["events"][2]["funding"]["realized_rate"] = "0.1"
    a.tape.update(sealed(a.tape["body"]))
    with pytest.raises(ValueError, match="FUNDING"):
        a.settle()


def test_long_target_uses_long_weights(lab):
    a = lab.build()
    events = a.tape["body"]["events"]
    events[0]["target"] = "-1"
    for guard in events[0]["guards"].values():
        guard["target"] = "-1"
    events[1]["target"] = "1"
    for guard in events[1]["guards"].values():
        guard["position"] = "-1"
    events[1]["guards"]["baseline"]["target"] = "1"
    for guard in events[2]["guards"].values():
        guard.update(position="1", target="1")
    a.tape.update(sealed(a.tape["body"]))
    frozen = a.freeze()["body"]
    assert frozen["active"]["side"] == "LONG"
    assert frozen["active"]["version"] == lab.models["body"]["versions"]["LONG"]["sha256"]
    assert frozen["choice"] == "CLOSE"
    assert (
        a.settle()["body"]["accounts"]["network"]["body"]["arms"]["candidate"]["events"][1][
            "action"
        ]
        == "CLOSE"
    )


@pytest.mark.parametrize("role", ["baseline", "candidate"])
def test_original_guard_cannot_be_repaired_by_replay(lab, role):
    a = lab.build()
    a.prefix[1]["guards"][role]["position"] = "0"
    with pytest.raises(ValueError, match="PROTECTION"):
        a.freeze()
