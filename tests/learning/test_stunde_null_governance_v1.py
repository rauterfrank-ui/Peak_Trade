"""Readback across distinct scopes. Only owner fixtures create disposable test inputs."""

from dataclasses import replace
from datetime import datetime, timedelta
import pytest

from src.learning import stunde_null_governance_v1 as g
from tests.governance import test_f1_m9_scoped_owner_apply_authority_v1 as f1
from tests.governance import test_governed_productive_configuration_apply_authority_v1 as m9
from tests.governance import test_governed_runtime_apply_materialization_v1 as p4
from tests.learning import test_stunde_null_evaluation_v1 as v
from tests.learning.test_stunde_null_meta_d_v1 import offline_cycle as offline_cycle
from tests.ops.test_double_play_test_recovery_v1 import (
    bundles as bundles,
    proof as proof,
    trial as trial,
)

dg = g.digest
sealed = g.sealed


def check(packet):
    row = g.read(packet, packet["sha256"])
    assert row["schema"] == g.VERSION and all(row[k] == value for k, value in g.LIMITS.items())
    return row


def dossier(tmp_path):
    chain = m9._f1_m9_chain(tmp_path)
    i = chain["ingress"]
    owner = m9.build_owner_explicit_productive_authorization_input_v1(
        ingress=i, productive_target_id=m9.PRODUCTIVE_TARGET_ID
    )
    return dict(
        ingress=dict(i),
        owner=owner.to_dict(),
        proposal=dict(m9.build_m10_promotion_proposal_from_ingress_v1(i)),
        promotion=chain["promotion"],
        caller="GOVERNED_APPLY_AUTHORITY",
        requested=True,
    )


def inspect(x):
    return g.inspect_promotion(sealed(x), trusted=dg(x))


def test_stages(tmp_path):
    x = dossier(tmp_path)
    assert check(inspect(x))["decision"] == "APPLY_AUTHORIZED"
    assert check(inspect(dict(x, requested=False)))["decision"] == "APPLY_ELIGIBLE"
    assert check(inspect(dict(x, caller=None)))["reasons"] == ["INVALID_CALLER"]
    assert check(inspect(dict(x, requested=1)))["decision"] == "APPLY_DENIED"
    for caller in ("OPTIMIZATION", "META_LEARNING"):
        result = check(inspect(dict(x, caller=caller)))
        assert result["decision"] == "APPLY_DENIED" and not result["apply_record"]
    for proof in (None, {}, [], "AUTHORIZED"):
        denied = check(inspect(dict(x, promotion=proof)))
        assert denied["decision"] is None and denied["reasons"] == ["MISSING_M10_RECORD"]
    for key in ("candidate_ref", "surface_id", "productive_target_id", "ingress_digest"):
        other = dict(x["promotion"], **{key: dg("other")})
        assert check(inspect(dict(x, promotion=other)))["reasons"] == ["M10_REPLAY_MISMATCH"]
    with pytest.raises(ValueError):
        g.inspect_promotion(sealed(dict(x, requested=False)), trusted=dg(x))


def test_proposal_only(tmp_path):
    x = dossier(tmp_path)
    i = x["ingress"]
    for old in ("M4", "M5"):
        bad = dict(
            i,
            optimization_provenance=dict(
                i["optimization_provenance"], source_plane_schema_version=old
            ),
        )
        stop = check(inspect(dict(x, ingress=bad)))
        assert stop["reasons"] == ["DIRECT_M4_M5_GOVERNANCE_HANDOFF_RETIRED"]
        assert stop["authorization"] is stop["decision"] is None
    denied = check(inspect(dict(x, owner=None)))
    assert denied["admission"] == g.intake.ADMISSION_ADMITTED
    assert denied["authorization"] == "DENIED_FAIL_CLOSED" and denied["decision"] is None
    assert check(inspect(dict(x, proposal=None)))["reasons"] == ["MISSING_PROPOSAL"]


def scoped_request(root):
    y = f1._build_chain_artifacts(root)
    inp = f1._apply_input_from_artifacts(y)
    start = datetime.fromisoformat(
        inp.owner_apply_authorization_record["not_before"].replace("Z", "+00:00")
    )
    return f1.F1M9ScopedOwnerApplyAdjudicationRequestV1(
        owner_apply_input=inp,
        per_ingress_binding=y["binding"],
        authorization=y["authorization"],
        configuration=y["configuration"],
        registry_digest=y["registry_digest"],
        ledger_paths=f1._ledger_paths(root),
        evaluation_time_utc=start,
    )


def test_scoped(tmp_path):
    x = dossier(tmp_path)
    auth = inspect(x)
    req = scoped_request(tmp_path)
    inp = req.owner_apply_input
    key = inp.owner_apply_authorization_record_digest
    record = inp.owner_apply_authorization_record
    start = req.evaluation_time_utc
    end = datetime.fromisoformat(record["expires_at"].replace("Z", "+00:00"))

    def at(t, prior=auth):
        return check(
            g.inspect_scope(
                prior, replace(req, evaluation_time_utc=t), trusted=prior["sha256"], owner_pin=key
            )
        )

    assert at(start)["status"] == "REVIEW_ONLY"
    for bad in (
        replace(
            req,
            authorization=replace(
                req.authorization, authorized_for_productive_configuration_boundary=False
            ),
        ),
        replace(req, configuration=replace(req.configuration, configuration_digest=dg("foreign"))),
    ):
        with pytest.raises(ValueError, match="OWNER"):
            g.inspect_scope(auth, bad, trusted=auth["sha256"], owner_pin=key)
    assert "APPLY_NOT_YET_VALID" in at(start - timedelta(microseconds=1))["reasons"]
    assert "APPLY_EXPIRED" in at(end)["reasons"]
    with pytest.raises(ValueError, match="PARENT"):
        at(start, inspect(dict(x, requested=False)))
    with pytest.raises(ValueError, match="OWNER"):
        g.inspect_scope(auth, req, trusted=auth["sha256"], owner_pin=dg("other"))
    with pytest.raises(ValueError, match="UTC"):
        at(start.replace(tzinfo=None))
    ledger = req.ledger_paths.revocation_ledger_path
    f1.append_revocation_ledger_entry_v1(
        revocation_ledger_path=ledger,
        owner_apply_authorization_record_digest=key,
        configuration_digest=record["configuration_digest"],
        reason="test",
        operator_reference="test",
        revoked_at=record["not_before"],
    )
    assert "owner_apply_authorization_revoked" in at(start)["reasons"]
    ledger.unlink()
    assert "revocation_ledger_unavailable" in at(start)["reasons"]
    assert not req.ledger_paths.apply_ledger_path.exists()


@pytest.mark.parametrize("requested", [True, False])
def test_separate_materialization(requested):
    i = p4._valid_ingress()
    req = p4.RuntimeApplyMaterializationEvaluateRequestV1(
        ingress=i, request_materialization_authorization=requested
    )
    r = check(
        g.inspect_materialization(
            req, seam_pin=i.p4_l6_seam_result_digest, binding_pin=i.p3_binding_result_digest
        )
    )
    assert r["materialized"] and not r["consumer_observed"]
    assert r["decision"] == (
        "MATERIALIZATION_AUTHORIZED" if requested else "MATERIALIZATION_ELIGIBLE"
    )
    with pytest.raises(ValueError, match="P4_PARENT"):
        g.inspect_materialization(req, seam_pin=dg("M10"), binding_pin=i.p3_binding_result_digest)


def readback(t, **changes):
    pins = dict(
        expected=t.head,
        owner_pin=t.body["owner"],
        pair_pin=t.bundles[0]["pair"]["sha256"],
        bundle_pin=dg(t.bundles[0]),
    )
    return check(g.inspect_trial(t.path, **(pins | changes)))


def test_reader_transition(trial):
    t = trial
    t.switch()
    assert readback(t)["candidate"] is None
    t.read(530, "candidate")
    assert readback(t)["candidate"]["action"] == "CLOSE"
    t.stop()
    r = readback(t)
    assert r["stop"] == t.head and not r["release"] and not r["restored"]
    t.send(554, "AUTHORIZE", release=t.release())
    t.send(555, "RESUME")
    assert readback(t)["restored"] is None
    t.send(557, "RESUME")
    assert readback(t)["restored"] is None
    t.read(560)
    verified = readback(t)
    assert verified == readback(t) and verified["state"] == "RESTORED"
    assert verified["restored"]["action"] == verified["baseline"]["action"] == "TURN"
    assert verified["restored"]["arm"] == verified["baseline"]["arm"]
    assert verified["restored"]["load"] != verified["baseline"]["load"]
    for key in ("owner_pin", "pair_pin", "bundle_pin", "expected"):
        with pytest.raises(ValueError):
            readback(t, **{key: dg(key)})


@pytest.mark.parametrize("mode", ["expiry", "veto", "pending", "reserved", "second_veto"])
def test_stopped(trial, mode):
    t = trial
    t.switch()
    if mode == "veto":
        t.write("KILLED")
    if mode == "expiry":
        t.send(580, "READ", input=sealed(t.candidate_input(530)))
    else:
        t.read(530, "candidate")
    if mode not in ("veto", "expiry"):
        t.stop()
        t.send(554, "AUTHORIZE", release=t.release())
        guard = t.guard(557)
        if mode == "pending":
            guard["pending"] = [dg(mode)]
        if mode == "reserved":
            guard["reserved"] = "0.01"
        t.send(557, "RESUME", guard=guard)
        if mode == "second_veto":
            t.write("KILLED")
            t.read(560)
    r = readback(t)
    assert r["state"] == "STOP" and not r["restored"] and r["stop"] == t.head
    assert (r["candidate"] is None) == (mode in ("veto", "expiry"))


@pytest.mark.parametrize(
    "slot,lane,values,status,action",
    [
        (1, "B", [1, 1], "CONFIRMED", "SEPARATE_TEST_REVIEW"),
        (2, "C", [0, 0], "REFUTED", "KEEP_BASELINE"),
        (1, "B", [1, 0], "CONFIRMED", "WAIT"),
    ],
)
def test_validation(offline_cycle, monkeypatch, slot, lane, values, status, action):
    root = offline_cycle[0]
    clock = [v.roles.BEFORE]
    e = g.evaluation
    monkeypatch.setattr(e, "time_ns", lambda: clock[0])
    lock = v.reserve(v.protocol(slot, lane))
    origin = v.develop(offline_cycle, monkeypatch, slot, lane)
    order, measurement = v.independent(root, lock, origin, clock, values)
    proof, key, _ = v.mechanical(root / "proof", "stunde-null-validation:" + measurement["sha256"])
    peer = sealed(
        dict(
            measurement=measurement["sha256"],
            uncertainty=measurement["body"]["uncertainty"],
            known_ns=clock[0],
            status=status,
            evidence=dg("independent peer"),
            gvef=key,
            authority="NONE",
        )
    )
    reply = e.return_verdict(
        root,
        lock,
        order,
        measurement,
        peer,
        trusted_plan=order["sha256"],
        trusted_measurement=measurement["sha256"],
        trusted_peer=peer["sha256"],
        **proof,
    )
    bundle = v.roles.bundle()

    def verify(**change):
        pins = dict(bundle_pin=bundle["sha256"], answer_pin=reply["sha256"], **proof)
        return check(g.validation(root, bundle, v.roles.RUN, **(pins | change)))

    out = verify()
    assert out["action"] == action and out["admission"] == g.intake.ADMISSION_DENIED
    assert out["native"] == "ETH-USDT-SWAP" and out["control"] == {1: 4, 2: 5}[slot]
    assert out["roles"] == lock["body"]["roles"] and len(out["roles"]) == 5
    assert out["question"] == origin["body"]["key"]
    assert out["observed"] == reply["body"]["outcome"]["pointer"]["result"]
    for field in ("answer_pin", "bundle_pin"):
        with pytest.raises(ValueError):
            verify(**{field: dg(field)})


def test_separate_proofs():
    packet = sealed(
        dict(
            schema=g.VERSION,
            register=g.start.REGISTER,
            authority="NONE",
            **dict.fromkeys(
                ("governance", "roles", "reviews", "recovery", "tests", "n1"), dg("one")
            ),
        )
    )
    with pytest.raises(ValueError, match="REPORT"):
        g.project(b"", packet, report_pin=packet["sha256"])
