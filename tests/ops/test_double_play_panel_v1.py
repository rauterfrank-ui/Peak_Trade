"""Large precommitted panels and independent measured inputs. No service access."""

from fractions import Fraction as F
import pytest
from tests.ops import test_double_play_criteria_v1 as t
from tests.ops import test_double_play_extremes_v1 as x


def large_series(n):
    phases = ("early", "late") if n >= 3000 else ("early",)
    m = t.economic_mandate(n=n, regimes=phases)
    m["design"].update(capacity=n, variants=4 if len(phases) > 1 else 1, budget=len(phases))
    x.bind_limits(m)
    p, rows = t.panel(m)
    for i in range(n):
        x.set_account(rows, i, regime=phases[i % len(phases)])
        t.edit(rows, i, shadow_run=str(100000 + i))
    return p, rows


@pytest.mark.parametrize(
    "n,minimum", [(512, None), (513, None), (992, None), (993, 993), (3069, 3070), (3070, 3070)]
)
def test_capacity_does_not_change_limits(n, minimum):
    p, rows = large_series(n)
    method = p["methods"]["uncertainty_method"]["economics"]
    assert method["minimum_economic_blocks"] == minimum
    assert method["feasible_at_best"] == (n in (993, 3070))
    b = t.verdict(p, rows)
    assert b["blocks"] == n and b["authority"] == "NONE"
    assert b["next_step"] == (
        "REQUIRE_INDEPENDENT_ADJUDICATION"
        if n in (993, 3070)
        else "HOLD_NET_EXPECTATION"
        if n in (992, 3069)
        else "HOLD_EXTREME_RISK"
    )


def test_fixed_resource_mandate_still_applies():
    with pytest.raises(ValueError, match="WINDOW_COUNT"):
        t.c._build(t.economic_mandate(n=513))


def test_long_ratio_does_not_change_interpreter():
    assert t.c._ratio(F(1, 10**4500)) == "1/1" + "0" * 4500


def test_compact_chain_and_middle_corruption(monkeypatch):
    import sqlite3
    from contextlib import closing

    l = t.loop
    monkeypatch.setattr(l, "_implementation", lambda: t.digest("pinned unit"))
    plan = t.sealed({"frozen": True})
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(
            "CREATE TABLE economic_v1(proposal TEXT,kind TEXT, packet BLOB, PRIMARY KEY(proposal,kind))"
        )
        receipt = None
        items = []
        for i in range(40):
            if i:
                items.append(t.sealed({"seq": i, "payload": "x" * 1500}))
            result = t.sealed(dict(observations=items[:], blocks=len(items)))
            receipt = l._panel_append(db, "key", plan, 1, receipt, result)
        assert l._panel_read(db, "key") == receipt
        assert db.execute("SELECT SUM(length(packet)) FROM economic_v1").fetchone()[0] < 40 * 3000
        db.execute("DELETE FROM economic_v1 WHERE rowid=9")
        with pytest.raises(ValueError, match="PANEL_CHAIN"):
            l._panel_read(db, "key")


@pytest.mark.parametrize(
    "field,reason",
    [
        ("sources", "SOURCE_REUSE"),
        ("captures", "SOURCE_REUSE"),
        ("shadow_result", "SOURCE_REUSE"),
        ("shadow_order", "SOURCE_REUSE"),
        ("shadow_start", "SHADOW_WINDOW"),
        ("generation", "SOURCE_DRIFT"),
        ("development", "DEVELOPMENT_REUSE"),
        ("development_runs", "DEPENDENT_RUN"),
    ],
)
def test_cross_account_reuse_even_with_a_new_tape(field, reason):
    p, rows = x.series()
    first = rows[0]["body"]
    value = first["origin"][field]
    if field == "generation":
        value = t.digest("different code")
    if field == "development":
        value = first["origin"]["sources"]
    if field == "development_runs":
        value = [first["shadow_run"], "102"]
    t.edit(rows, 1, origin=dict(rows[1]["body"]["origin"], **{field: value}))
    with pytest.raises(ValueError, match=reason):
        t.verdict(p, rows)


@pytest.mark.parametrize("run", t.c.effect.study.EXCLUDED)
def test_all_inspected_runs_remain_excluded(run):
    p, rows = x.series()
    t.edit(rows, 0, session=f"scheduled-{run}-s5")
    with pytest.raises(ValueError, match="DEPENDENT_RUN"):
        t.verdict(p, rows)


def test_native_series_through_all_owners(monkeypatch):
    """No patched measurements or account decisions. All market inputs are synthetic."""
    from contextlib import ExitStack

    native = t.native
    prior = native.prior
    proof = native.proof.__wrapped__()
    original = prior.Run.freeze
    register = prior.reg.Trial.register
    series = {}
    with ExitStack() as stack:

        def precommit(run):
            if not series:
                run.clock[0] = 299
                pair = t.sealed(run.spec["pair"])
                root, head = stack.enter_context(
                    t.loop.journal.sandbox(pair, trusted_pair=pair["sha256"], owner=t.OWNER)
                )
                r = t.economic_mandate(run.contract)
                r["windows"] = [prior.window(5 + 2 * i, 400 + 200 * i) for i in range(31)]
                r["expiry_ns"] = 6600 * t.NS
                x.bind_limits(r, run.contract)
                for key in x.e.AXES:
                    del r["economics"][key]["raw_loss_bound"]
                req = t.sealed(r)
                args = dict(mandate=req, trusted_mandate=req["sha256"])
                first = t.loop.advance(root, expected=head, research=args)
                series.update(
                    root=root,
                    head=head,
                    args=args,
                    plan=first["receipt"]["body"]["plan"],
                    latest=first["receipt"]["sha256"],
                )
            return original(run)

        def apply(trial, previous=None):
            p = series["plan"]["body"]
            trial.r.update(criteria=p["criteria"], expires_ns=p["request"]["expiry_ns"])
            return register(trial, previous)

        for i in range(31):
            with monkeypatch.context() as patch:
                patch.setattr(prior.Run, "freeze", precommit)
                patch.setattr(prior.reg.Trial, "register", apply)
                run, inputs = native.sample(patch, proof, single=False, block=i)
                _, report = t.c.effect.measure(**inputs)
                review = t.sealed(
                    dict(
                        plan=series["plan"]["sha256"],
                        report=report["sha256"],
                        basis=t.digest(["review", i]),
                        regime="early",
                        regime_known_ns=(413 + 200 * i) * t.NS,
                        known_ns=(484 + 200 * i) * t.NS,
                        risk="PASS",
                        costs="PASS",
                        independent="PASS",
                        support="PASS",
                        stationarity="PASS",
                    )
                )
                payload = dict(
                    report=report,
                    trusted_report=report["sha256"],
                    inputs=inputs,
                    review=review,
                    trusted_review=review["sha256"],
                )
                args = dict(series["args"], trusted_previous=series["latest"], measurement=payload)
                ack = t.loop.advance(series["root"], expected=series["head"], research=args)
                series["latest"] = ack["receipt"]["sha256"]
                body = ack["receipt"]["body"]["result"]["body"]
                assert body["blocks"] == i + 1 and body["authority"] == "NONE"
                assert body["observations"][-1]["body"]["support_check"] == "PASS"
                if i < 30:
                    assert ack["action"] == "WAIT_FOR_REGISTERED_BLOCK"
                else:
                    assert ack["action"] == "HOLD_EXTREME_RISK"
                    args.update(trusted_previous=series["latest"], measurement=None)
                    assert (
                        t.loop.advance(series["root"], expected=series["head"], research=args)
                        == ack
                    )
                    assert len({v["body"]["session"] for v in body["observations"]}) == 31


def limits():
    r = t.economic_mandate()
    x.bind_limits(r)
    for axis in x.e.AXES:
        del r["economics"][axis]["raw_loss_bound"]
        r["economics"][axis].update(threshold=".5", contribution_limit=".5")
    return r


def policy(r):
    return t.c._build(r)["body"]["methods"]["uncertainty_method"]["economics"]


def test_separate_candidate_and_relative_support():
    r = limits()
    m = policy(r)
    b = m["loss_support"]
    assert (
        F(b["price"]) == F(".9") and F(b["fees"]) == F(".0075") and F(b["funding"]) == F(".00375")
    )
    assert F(b["candidate"]) == F(".91125") and F(b["delta"]) == F("1.815")
    for key in x.e.AXES:
        assert F(m["axes"][key]["bound"]) == F(b[key]) + F(".25")


@pytest.mark.parametrize(
    "kind",
    [
        "quantity",
        "max_exits",
        "low",
        "funding_abs_sum",
        "through_ns",
        "known_ns",
        "duration_ns",
        "basis",
        "scope",
        "late_edit",
        "understated",
    ],
)
def test_loss_proof_is_not_a_free_parameter(kind):
    r = t.economic_mandate()
    proof = x.bind_limits(r)
    if kind == "understated":
        r["economics"]["delta"]["raw_loss_bound"] = "1.814999999"
    elif kind == "scope":
        proof["spec"]["contract_size"] = "100"
    elif kind == "late_edit":
        proof["max_mark"] = "1000"
    else:
        proof[kind] = dict(
            quantity=".5",
            max_exits=True,
            low="0",
            funding_abs_sum="-.01",
            through_ns=r["expiry_ns"] - 1,
            known_ns=r["issued_ns"],
            duration_ns=40 * t.NS,
            basis="",
        )[kind]
    if kind != "late_edit":
        r["economics"]["basis"] = t.digest(proof)
    with pytest.raises(ValueError, match="SUPPORT|UNDERSTATED"):
        policy(r)


def test_values_or_peer_pass_alone_never_suffice():
    r = t.economic_mandate(n=100)
    for key in x.e.AXES:
        r["economics"][key].update(
            raw_loss_bound="2", threshold="1", probability_limit=".2", contribution_limit=".5"
        )
    p, rows = t.panel(r)
    for i in range(len(rows)):
        x.set_account(rows, i, regime="early")
    assert t.verdict(p, rows)["next_step"] == "HOLD_UNPROVEN_SUPPORT"


@pytest.mark.parametrize(
    "field,bad,reason",
    [
        ("target", "-2", "QUANTITY"),
        ("mark", "126", "MARK"),
        ("preceding_mark", "126", "FUNDING_MARK"),
        ("realized_rate", "-.00200001", "FUNDING_RATE"),
        ("price", "125.0001", "BOOK"),
        ("net", "-.91125001", "NET"),
        ("fees", ".00750001", "COSTS"),
        ("exits", 2, "EXITS"),
    ],
)
def test_bad_event_stops_whole_panel(field, bad, reason):
    from types import SimpleNamespace

    r = limits()
    proof = r["economics"]["support_proof"]
    b = policy(r)["loss_support"]
    book = {"bids": [["95", "1"]], "asks": [["125", "1"]]}
    event = dict(
        kind="EXIT",
        target="1",
        mark="125",
        book=book,
        funding=dict(preceding_mark="125", realized_rate=".002"),
    )
    tape = [event]
    arm = dict(net="-.91125", fees=".0075", funding="-.00375")
    costs = dict(arms=dict(candidate=arm, baseline=arm))
    inputs = dict(
        contract=SimpleNamespace(to_dict=lambda: proof["spec"]),
        registrations={"5": {"body": {"request": {"contract": proof["contract"]}}}},
        inputs=dict(tape=dict(body=dict(events=tape))),
    )

    def check():
        return x.e.support.check_tape(proof, inputs, costs, b, t.c._amount)

    assert check() == "PASS"
    if field in arm:
        arm[field] = bad
    elif field in event:
        event[field] = bad
    elif field in event["funding"]:
        event["funding"][field] = bad
    elif field == "exits":
        tape.append(event)
    else:
        book["asks"][0][0] = bad
    assert check() == reason
    p, rows = x.series()
    t.edit(rows, 1, support_check=reason)
    assert t.verdict(p, rows)["next_step"] == "STOP_SUPPORT_VIOLATION"
