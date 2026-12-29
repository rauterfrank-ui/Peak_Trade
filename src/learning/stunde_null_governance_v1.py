"""11b. Offline readback only. No permit creation, runtime target or recovery commands."""

from collections.abc import Mapping
from datetime import timezone
from hashlib import sha256

from src.experiments import double_play_test_recovery_v1 as recovery
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed
from src.governance import authorized_productive_parameter_seam_v1 as seam
from src.governance import explicit_productive_authorization_v1 as owner
from src.governance import f1_m9_scoped_owner_apply_authority_v1 as scoped
from src.governance import governed_productive_configuration_v1 as configuration
from src.governance import governed_productive_configuration_apply_authority_v1 as apply
from src.governance import governed_runtime_apply_materialization_v1 as material
from src.governance import m10_promotion_boundary_v1 as m10
from src.governance import optimization_proposal_governance_ingress_v1 as intake
from src.learning import stunde_null_evaluation_v1 as evaluation
from src.learning import stunde_null_v1 as start

VERSION = "stunde_null_governance.v1"
LIMITS = dict(
    **evaluation.LIMITS,
    runtime_apply_started=False,
    external_effect_authorized=False,
    restart_authorized=False,
)
ROUTES = {"CONFIRMED": "SEPARATE_TEST_REVIEW", "REFUTED": "KEEP_BASELINE", "INCONCLUSIVE": "WAIT"}


def _check(ok, reason):
    if not ok:
        raise ValueError("S4_GOV_" + reason)


def _offline():
    evaluation.meta.prior.original._offline()


def _receipt(stage, **values):
    return sealed(dict(schema=VERSION, stage=stage, **LIMITS, **values))


def _admit(ingress):
    return intake.evaluate_optimization_proposal_governance_admission_v1(
        intake.OptimizationProposalGovernanceAdmissionRequestV1(ingress=ingress)
    )


def validation(root, bundle, run, *, bundle_pin, answer_pin, archive, plan, plan_pin):
    """Reopen 11a at Z08. A forecast verdict can request a test, never a parameter change."""
    _offline()
    e = evaluation

    def load(name, anchor):
        return read(e.meta.trials.read_v1(e.meta._path(root, "validation-" + name)), anchor)

    answer = load("answer", answer_pin)
    measured = load("measurement", answer["measurement"])
    order = load("plan", measured["plan"])
    lock = load("protocol", order["reservation"])
    source, task, version, _ = e._origin(root, lock, order["receipt"])
    p = lock["protocol"]
    slot = p["slot"]
    original = read(bundle, bundle_pin)["shared"]["body"]["question"]["scope"]
    scope = dict(original, slot=slot, surface=e.candidate.slots._ROLES[slot][0], git_sha=run.sha)
    roles = e.meta.prior._roles(bundle, bundle_pin, run, scope, lock["frozen_ns"])
    _check(
        lock["bundle"] == bundle_pin
        and lock["native"] == original["native"]
        and lock["roles"] == roles
        and e._role(lock, slot)["session"] == order["development_session"]
        and e._role(lock, e.CONTROLS[slot])["session"] == order["session"]
        and p["lane"] == order["loop"] == task["route"]
        and p["metric"] == "BRIER"
        and p["unit"] == "1"
        and order["version"] == measured["version"] == version
        and measured["key"] == source["key"]
        and order["parent"] == measured["parent"] == digest(task)
        and measured["stage"] == "MEASURED"
        and answer["stage"] == "VALIDATION"
        and all(
            r["schema"] == e.VERSION and all(r[k] == v for k, v in e.LIMITS.items())
            for r in (answer, measured, lock)
        ),
        "VALIDATION",
    )
    mechanism = answer["mechanism"]
    _check(
        plan.change_id == "stunde-null-validation:" + answer["measurement"]
        and e.reproduce(archive, plan, mechanism["body"]["system"], plan_pin=plan_pin) == mechanism,
        "MECHANISM",
    )
    reply = answer["outcome"]
    pointer = reply["pointer"]
    state = e.meta.returns.reopen(root, pointer)
    (child,) = state["questions"].values()
    status = answer["status"]
    _check(
        pointer["previous"] == source["child"]["result"]
        and reply["version"] == version
        and reply["action"] == ROUTES.get(status)
        and child["parent"] == source["key"]
        and child["previous_action"] == "NEEDS_INDEPENDENT_TEST"
        and child["action"] == "VALIDATION_" + status
        and child["route"] == p["lane"]
        and child["known_ns"] > measured["cutoff_ns"]
        and "value" not in child
        and all(r[k] == v for r in (child, reply) for k, v in e.meta.returns.LIMITS.items()),
        "Z08",
    )
    admission = _admit(answer)
    _check(admission.admission_status == intake.ADMISSION_DENIED, "DIRECT_HANDOFF")
    return _receipt(
        "Z08",
        answer=answer_pin,
        question=source["key"],
        measurement=answer["measurement"],
        version=version,
        native=lock["native"],
        roles=roles,
        slot=slot,
        control=e.CONTROLS[slot],
        lane=p["lane"],
        status=status,
        action=reply["action"],
        recipient=child["recipient"],
        observed=pointer["result"],
        admission=admission.admission_status,
        reasons=list(admission.reason_codes),
    )


def inspect_promotion(submission, *, trusted):
    """Replay a separately supplied M9 dossier. Return references only, never the M10 record."""
    _offline()
    x = read(submission, trusted)
    _check(
        set(x) == {"ingress", "owner", "proposal", "promotion", "caller", "requested"}, "DOSSIER"
    )
    i = x["ingress"]
    admission = _admit(i)
    steps = dict(
        submission=trusted,
        admission=admission.admission_status,
        authorization=None,
        promotion=None,
        decision=None,
        consumer_observed=False,
    )

    def finish(reasons):
        return _receipt("M9", **steps, reasons=list(reasons))

    if admission.admission_status != intake.ADMISSION_ADMITTED:
        return finish(admission.reason_codes)
    steps.update(
        ingress=i["ingress_digest"],
        surface=i["optimization_surface_id"],
        candidate=i["candidate_ref"],
    )
    if i["optimization_surface_id"] not in apply.RATIFIED_PRODUCTIVE_APPLY_SURFACE_IDS:
        return finish(["UNSUPPORTED_SURFACE"])
    raw = x["owner"]
    evidence = owner.OwnerExplicitProductiveAuthorizationInputV1(**raw) if raw is not None else None
    auth = owner.evaluate_explicit_productive_authorization_v1(
        owner.ExplicitProductiveAuthorizationEvaluateRequestV1(
            ingress=i,
            admission=admission,
            productive_target_id=owner.PRODUCTIVE_TARGET_ID,
            owner_authorization_input=evidence,
        )
    )
    steps["authorization"] = auth.authorization_status
    if not auth.authorized_for_productive_configuration_boundary:
        return finish(auth.reason_codes)
    steps.update(
        authorization_digest=auth.authorization_digest,
        owner=evidence.owner_authorization_record_digest,
    )
    if not isinstance(x["proposal"], Mapping):
        return finish(["MISSING_PROPOSAL"])
    decision = m10.evaluate_m10_promotion_boundary_v1(
        m10.M10PromotionBoundaryEvaluateRequestV1(
            promotion_proposal=x["proposal"],
            governance_admission=admission,
            owner_authorization_input=evidence,
        ),
        ingress=i,
    )
    steps.update(promotion=decision.promotion_state.value, proposal=decision.proposal_digest)
    if decision.promotion_state != m10.M10PromotionState.AUTHORIZED:
        return finish(decision.reason_codes)
    record = x["promotion"]
    # Guard the Mapping boundary before calling the older owner. Never fill in missing proof.
    if not isinstance(record, Mapping) or not record:
        return finish(["MISSING_M10_RECORD"])
    if (
        not m10.verify_m10_authorized_promotion_record_digest_v1(record)
        or decision.authorized_promotion_record != record
        or decision.explicit_authorization_digest != auth.authorization_digest
    ):
        return finish(["M10_REPLAY_MISMATCH"])
    cfg = configuration.materialize_governed_productive_configuration_v1(
        configuration.GovernedProductiveConfigurationMaterializeRequestV1(
            authorization=auth, ingress=i
        )
    )
    if cfg.configuration_record is None:
        return finish(cfg.reason_codes)
    try:
        caller = apply.ApplyAuthorityCallerClassV1(x["caller"])
    except ValueError:
        return finish(["INVALID_CALLER"])
    bound = seam.bind_authorized_productive_parameter_seam_v1(
        seam.AuthorizedProductiveParameterSeamBindRequestV1(configuration=cfg)
    )
    outcome = apply.evaluate_governed_productive_configuration_apply_v1(
        apply.GovernedProductiveConfigurationApplyEvaluateRequestV1(
            caller_class=caller,
            authorized_promotion_record=record,
            ingress=i,
            configuration=cfg,
            seam=bound,
            request_apply_authorization=x["requested"],
        )
    )
    _check(
        not (
            outcome.runtime_apply_started
            or outcome.runtime_materialization_performed
            or outcome.external_effect_authorized
        ),
        "EFFECT",
    )
    steps.update(
        decision=outcome.decision_state.value,
        m10_record=record["authorized_promotion_record_digest"],
        configuration=cfg.configuration_record["configuration_digest"],
        apply_record=outcome.apply_record.apply_record_digest if outcome.apply_record else None,
    )
    return finish(outcome.reason_codes)


def inspect_scope(promotion, request, *, trusted, owner_pin):
    """Independent F1/M9 lineage, interval and revocation checks. Never submit to Apply."""
    _offline()
    prev = read(promotion, trusted)
    _check(
        prev["schema"] == VERSION
        and prev["stage"] == "M9"
        and prev["decision"] == "APPLY_AUTHORIZED"
        and pin(prev["apply_record"])
        and all(prev[k] == v for k, v in LIMITS.items()),
        "PARENT",
    )
    proof = request.owner_apply_input
    record = proof.owner_apply_authorization_record
    cfg = request.configuration.configuration_record
    auth = request.authorization
    _check(
        owner_pin
        == proof.owner_apply_authorization_record_digest
        == record["owner_apply_authorization_record_digest"]
        and scoped.verify_owner_apply_authorization_record_digest_v1(record)
        and request.configuration.configuration_status == configuration.STATUS_MATERIALIZED
        and cfg is not None
        and auth.authorization_record is not None
        and auth.authorized_for_productive_configuration_boundary is True
        and auth.authorization_status == prev["authorization"]
        and request.configuration.configuration_digest == prev["configuration"]
        and prev["configuration"] == cfg["configuration_digest"] == record["configuration_digest"]
        and configuration.verify_configuration_record_digest_v1(cfg)
        and auth.ingress_digest == prev["ingress"]
        and auth.authorization_record["authorization_digest"]
        == auth.authorization_digest
        == prev["authorization_digest"]
        and owner.verify_authorization_record_digest_v1(auth.authorization_record),
        "OWNER",
    )
    now = request.evaluation_time_utc
    _check(now is not None and now.utcoffset() is not None, "UTC")
    now = now.astimezone(timezone.utc)
    reasons = list(
        scoped.validate_f1_m9_owner_apply_lineage_v1(
            record=record,
            binding=request.per_ingress_binding,
            authorization=auth,
            configuration=request.configuration,
            registry_digest=request.registry_digest,
        )
    )
    reasons.extend(scoped.validate_f1_m9_owner_apply_temporal_v1(record, now))
    rev = request.ledger_paths.revocation_ledger_path
    snapshot = None
    try:
        scoped.assert_revocation_state_available_v1(rev)
        before = rev.read_bytes()
        scoped.assert_not_revoked_v1(
            revocation_ledger_path=rev,
            owner_apply_authorization_record_digest=owner_pin,
            configuration_digest=prev["configuration"],
        )
        _check(before == rev.read_bytes(), "REVOCATION_CHANGED")
        snapshot = sha256(before).hexdigest()
    except scoped.ProductiveApplyLedgerError as exc:
        reasons.append(str(exc))
    return _receipt(
        "SCOPED_REVIEW",
        parent=trusted,
        owner_apply=owner_pin,
        at=now.isoformat(),
        status="BLOCKED" if reasons else "REVIEW_ONLY",
        reasons=reasons,
        revocation_snapshot=snapshot,
        consumer_observed=False,
    )


def inspect_materialization(request, *, seam_pin, binding_pin):
    """P4/L6 has its own parents. A materialized object does not establish a read."""
    _offline()
    source = request.ingress
    _check(
        source.p4_l6_seam_result_digest == seam_pin
        and pin(seam_pin)
        and source.p3_binding_result_digest == binding_pin
        and pin(binding_pin),
        "P4_PARENT",
    )
    r = material.evaluate_runtime_apply_materialization_v1(request)
    record = r.materialization_record
    if record:
        guard = material.evaluate_runtime_apply_consumer_boundary_v1(record)
        _check(
            not (
                guard.reason_codes
                or guard.post_allowed
                or guard.wire_send_permitted
                or guard.real_venue_post_allowed
                or guard.credential_access_performed
                or guard.autonomy_can_mint_permit
                or guard.autonomy_can_post
            ),
            "CONSUMER",
        )
    _check(not (r.configuration_applied or r.external_effect_authorized), "P4_EFFECT")
    return _receipt(
        "P4_L6",
        seam=seam_pin,
        binding=binding_pin,
        decision=r.decision_state.value,
        materialized=r.configuration_materialized,
        record=record.materialization_record_digest if record else None,
        consumer_observed=False,
        reasons=list(r.reason_codes),
    )


def _first(s, prior):
    decision = s["result"]["decision"]
    first = decision["first"]
    arm = first["role"]
    head = s["history"][-1]["body"]
    _check(
        arm == head["role"]
        and first == head["first"]
        and first["head"] == prior["history"][-1]["sha256"]
        and first["arm"] == digest(s["pair"]["body"]["arms"][arm])
        and decision["original_arm"] == digest(s["original"])
        and decision["changed"] is (first["action"] != decision["original_action"])
        and decision["at_ns"] == s["at"] == head["time_ns"]
        and s["result"]["gate"]["allowed"] is True
        and head["blocked"] is False,
        "FIRST_READ",
    )
    if arm == "baseline":
        _check(not decision["changed"] and first["arm"] == decision["original_arm"], "BASE")
    return dict(
        role=arm,
        arm=first["arm"],
        session=first["session"],
        load=first["load"],
        action=first["action"],
        original=decision["original_action"],
        changed=decision["changed"],
    )


def inspect_trial(root, *, expected, owner_pin, pair_pin, bundle_pin):
    """Read only the latest I14 generation. A release or clearance is never a first read."""
    _offline()
    journal = recovery.history(root, expected=expected)
    s = journal[-1]["body"]
    pair = read(s["pair"], pair_pin)
    _check(s["owner"] == owner_pin and s["original"] == pair["arms"]["baseline"], "TRIAL")
    generation = [r for r in journal if r["body"]["generation"] == s["generation"]]
    prev = generation[0]["body"]
    _check(prev["stage"] == "BASELINE", "GENERATION")
    proposal = fallback = permit = stop = release = None
    baseline = candidate = restored = None
    events = []
    for parent, current in zip(generation, generation[1:]):
        row = current["body"]
        result = row["result"]
        stage = row["stage"]
        event = result["status"]
        top = row["history"][-1]
        h = read(top, top["sha256"])
        _check(
            row["pair"] == s["pair"]
            and h["pair"] == pair_pin
            and row["previous"] == parent["sha256"],
            "PAIR",
        )
        learn = result["learning_a"]
        label = read(learn, learn["sha256"])
        _check(
            label["reference"] == top["sha256"]
            and label["status"] == event
            and label["recipient"] == "LEARNING_A"
            and label["source"] == row["request"]
            and label["decision"] == result["decision"]
            and label["trainable"] is False
            and label["authority"] == "NONE"
            and label["guard"] == result.get("gate"),
            "LEARNING_A",
        )
        if event == "PROPOSE":
            proposal = row["proposal"]["sha256"]
            proof = read(result["review"], proposal)
            _check(
                proof["verification"] == bundle_pin
                and proof["pair"] == pair_pin
                and proof["action"] == "PROPOSE"
                and proof["issued_ns"] == row["at"]
                and proof["scope"] == recovery.ref.SCOPE
                and proof["authority"] == "NONE",
                "STUDY",
            )
        if event == "SWITCH":
            permit = h["permit"]
            _check(
                pin(permit)
                and proposal
                and h["proposal"] == proposal
                and h["fallback"] == fallback
                and row["at"] < h["expires_ns"]
                and result["gate"]["allowed"] is True
                and result["decision"] is None,
                "PERMIT",
            )
        if event == "FIRST_READ":
            effect = _first(row, prev)
            if stage == "READY":
                _check(effect["role"] == "baseline", "REFERENCE")
                baseline = effect
                fallback = top["sha256"]
            elif stage == "OBSERVED":
                _check(
                    effect["role"] == "candidate" and h["permit"] == permit and pin(permit),
                    "CANDIDATE",
                )
                candidate = effect
            else:
                _check(
                    stage == "RESTORED"
                    and prev["stage"] == "CLEARED"
                    and effect["role"] == "baseline"
                    and pin(stop)
                    and release
                    and row["at"] < release["expires_ns"]
                    and effect["arm"] == baseline["arm"]
                    and effect["load"] != baseline["load"]
                    and effect["session"] != baseline["session"],
                    "RESTORED",
                )
                restored = effect
        if stage == "STOP":
            _check(
                row["release"] is None and result["decision"] is None and pin(row["incident"]),
                "STOP",
            )
            if prev["stage"] in ("TRIAL", "OBSERVED"):
                _check(
                    h["blocked"] is True and h["role"] == "baseline" and h["restored"] == fallback,
                    "ROLLBACK",
                )
            stop = current["sha256"]
            release = None
        if event == "AUTHORIZED_WAIT":
            release = row["release"]
            _check(
                prev["stage"] == "STOP"
                and release["head"] == stop
                and release["owner"] == owner_pin
                and release["incident"] == prev["incident"]
                and release["scope"] == recovery.ref.SCOPE
                and prev["at"] < release["approved_ns"] <= row["at"] < release["expires_ns"],
                "RELEASE",
            )
        if event == "CLEARANCE_READ":
            _check(
                release
                and digest(release) == result["release"]
                and result["predecessor"] == prev["history"][-1]["sha256"]
                and result["gate"]["allowed"] is True
                and result["decision"] is None
                and release["approved_ns"] + release["cooldown_ns"]
                <= row["at"]
                < release["expires_ns"],
                "CLEAR",
            )
        events.append(
            dict(
                parent=row["previous"],
                head=current["sha256"],
                at=row["at"],
                stage=stage,
                status=event,
                learning=learn["sha256"],
                reader=top["sha256"],
            )
        )
        prev = row
    return _receipt(
        "ISOLATED_READBACK",
        scope=recovery.ref.SCOPE,
        owner=owner_pin,
        head=expected,
        pair=pair_pin,
        generation=s["generation"],
        instrument=pair["compatibility"]["instrument"],
        proposal=proposal,
        permit=permit,
        baseline=baseline,
        candidate=candidate,
        stop=stop,
        release=digest(release) if release else None,
        restored=restored,
        state=s["stage"],
        events=events,
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("governance", "roles", "reviews", "recovery", "tests", "n1")
    _check(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "11b" else None)
        for k, v in start.routes(raw).items()
    }
