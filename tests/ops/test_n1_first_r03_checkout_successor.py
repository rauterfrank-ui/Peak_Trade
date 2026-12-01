"""Cross-revision registration against a disposable first R03 and its original portfolio."""

from dataclasses import replace
from uuid import UUID
import time
import json
from pathlib import Path
import shutil
import subprocess

import pytest
from nacl.signing import SigningKey

from scripts.ops import n1_first_r03_cap24_transition as cap
from scripts.ops import n1_first_r03_checkout_successor as successor
from src.ops import n1_first_r03_released_revision_v1 as change
from src.ops import n1_mac_host_service_v2 as mac
from src.ops.n1_first_host_v1 import first_host_digest
from tests.ops.test_first_r03_portfolio_v1 import registered_portfolio
from tests.ops.test_n1_first_host_v1 import MAC_BOUND
from tests.ops.test_governed_futures_universe_producer_v1 import _dated
from tests.ops.test_full_core_current_productive_29p_cap24_bound_instrument_provenance_handoff_v1 import (
    _build_fresh_chain,
    _materialize_productivity_root,
)


@pytest.mark.parametrize("revision_changes", [0, 1, 2, 3, 5])
def test_register_one_scoped_checkout(tmp_path, monkeypatch, revision_changes):
    from tests.ops import test_first_r03_portfolio_v1 as portfolio_fixture
    from tests.ops import test_n1_first_host_v1 as host_fixture
    from src.ops import managed_filegate_v1

    bound = replace(
        MAC_BOUND,
        venue_native_id="ZKP-USD_UM_XPERP-310905",
        instrument_id=MAC_BOUND.instrument_id.replace("310404", "310905"),
    )
    monkeypatch.setattr(portfolio_fixture, "MAC_BOUND", bound)
    monkeypatch.setattr(host_fixture, "MAC_BOUND", bound)
    with monkeypatch.context() as ids:
        ids.setattr(managed_filegate_v1, "uuid4", lambda: UUID("369a6323215d4e2ab67419bc03665435"))
        writer, keys, stop, origin, _ = registered_portfolio(tmp_path, monkeypatch)
    old = json.loads(origin.read_bytes())
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD^" if revision_changes else "HEAD"], text=True
    ).strip()
    if revision_changes >= 2:
        revision = "7f232c3363b41ba86827d123d6323cebe8c65b00"
    source = old["bounds"]["repository_sha"]
    if revision == source:
        pytest.skip("requires a distinct checkout revision")
    cap_root = Path(old["runtime_request_config"]["roots"]["cap24_productivity_root"])

    def publish(label, sha, directory):
        root = tmp_path / label
        chain = _build_fresh_chain(
            root,
            repository_sha=sha,
            instrument_rows=[
                _dated(
                    bound.venue_native_id,
                    base="ZKP",
                    quote="USD",
                    settle="USD",
                    ct_val_ccy="ZKP",
                    exp="1933027200000",
                )
            ],
        )
        shutil.copytree(_materialize_productivity_root(root, chain), directory, dirs_exist_ok=True)

    publish("before", source, cap_root)
    seed = tmp_path / "host.seed"
    seed.write_bytes(bytes(keys["HOST"]))
    seed.chmod(0o600)
    sid = stop["stop_id"]
    initial = cap.transition(origin, stop_id=sid)
    old_path = Path(
        cap.transition(
            origin, stop_id=sid, expected=initial["transition_digest"], host_seed_path=seed
        )["manifest"]
    )
    with writer._database(readonly=True) as conn:
        binding, _ = writer._head(conn)
    original = writer.first_host_registration_v1()
    budget = Path(stop["scope"]["host"]) / "owner/reservations.sqlite3"
    budget_bytes = budget.read_bytes()
    decision = successor.owner.load_bounded_continuous_run_owner_go_decision_v1()
    decision = {
        **decision,
        "first_r03_successor": {
            "signed_predecessor": first_host_digest(
                binding["first_cap24_transitions"][-1]["approval"]
            ),
            "reviewed_baseline": revision,
        },
    }
    monkeypatch.setattr(
        successor.owner, "load_bounded_continuous_run_owner_go_decision_v1", lambda **_: decision
    )
    monkeypatch.setattr(
        mac, "load_bounded_continuous_run_owner_go_decision_v1", lambda **_: decision
    )
    publish("after", revision, cap_root.parent / ("cap24-" + revision))

    def register(**kw):
        return successor.register(stop_id=sid, revision=revision, **kw)

    digest = register()["transition_digest"]
    with pytest.raises(ValueError, match="PLAN_CHANGED"):
        register(expected="0" * 64, seed=seed)
    assert writer.first_host_registration_v1() == original
    marker = Path(original["state_root"]) / cap.HOST_MARKER
    publish_json = writer._publish_json

    def interrupted(path, value, **kw):
        if path == marker:
            raise OSError("interrupted")
        return publish_json(path, value, **kw)

    with monkeypatch.context() as fault:
        fault.setattr(type(writer), "_publish_json", staticmethod(interrupted))
        with pytest.raises(OSError, match="interrupted"):
            register(expected=digest, seed=seed)
    assert json.loads(marker.read_bytes()) == original
    committed = register(expected=digest, seed=seed)
    assert register(expected=digest, seed=seed) == committed
    path = Path(committed["manifest"])
    with pytest.raises(ValueError, match="ALREADY_REGISTERED"):
        register(expected="0" * 64, seed=seed)
    assert writer.inspect_stop_v1() == stop and budget.read_bytes() == budget_bytes
    assert (
        "owner_go" not in mac.mac_host_service_v2(action="validate", manifest_path=path)["blockers"]
    )
    valid, reasons = successor.owner.validate_bounded_continuous_run_owner_go_decision_v1(
        repo_root=mac.REPO, baseline_origin_main_sha=revision
    )
    assert not valid and "BASELINE_LINEAGE_IMMUTABLE_SURFACE_DRIFT" in reasons
    historical = cap.inspect_predecessor(old_path, stop_id=sid, source_revision=source)
    saved = mac.mac_host_service_v2(action="capture-first-portfolio", manifest_path=path)
    assert saved["portfolio_digest"] == historical["portfolio_digest"]
    altered = json.loads(path.read_bytes())
    altered["runtime_request_config"]["roots"]["cap24_productivity_root"] = str(cap_root)
    foreign = tmp_path / "foreign.json"
    foreign.write_text(json.dumps(altered))
    with pytest.raises(ValueError, match="OWNER_SCOPE_MISMATCH"):
        mac.mac_host_service_v2(action="validate", manifest_path=foreign)

    from src.ops.filegate_recovery_authority_v1 import attest_filegate_owner_evidence_v1
    from scripts.ops import n1_first_r03_released_cap24 as released
    from src.ops import n1_first_r03_successor_v1 as owner_scope

    assert sid == "369a6323215d4e2ab67419bc03665435"
    now = time.time()
    evidence = {
        role: attest_filegate_owner_evidence_v1(
            role=role,
            stop=stop,
            evidence_sha256="a" * 64,
            observed_at=now,
            expires_at=now + 60,
            key=keys[role],
        )
        for role in ("ACCOUNT", "CAUSE")
    }
    m = mac.load_mac_host_manifest_v2(path)
    evidence["HOST"] = host_fixture.host.attest_managed_n1_wait_checkpoint_v1(
        writer=writer,
        stop=stop,
        state_root=m.state_root,
        bounds=m.bounds,
        expires_at=now + 60,
        key=keys["HOST"],
    )
    writer.release_v1(
        release=writer.issue_release_v1(evidence=evidence, issuer_key=keys["ISSUER"]),
        evidence=evidence,
    )
    active = json.loads(path.read_bytes())
    active["filegate"]["revision"] = host_fixture.host._filegate_revision(writer.state_path)
    start = tmp_path / "active.json"
    start.write_text(json.dumps(active))
    if revision_changes:
        start = check_released_revision(
            tmp_path,
            monkeypatch,
            writer,
            keys["HOST"],
            decision,
            active,
            target=change.SECOND_SOURCE if revision_changes >= 2 else None,
        )
        if revision_changes >= 2:
            test_owner = SigningKey.generate()
            start = check_released_revision(
                tmp_path,
                monkeypatch,
                writer,
                keys["HOST"],
                decision,
                json.loads(start.read_bytes()),
                second=True,
                owner_key=test_owner,
            )
        if revision_changes >= 3:
            source = json.loads(start.read_bytes())
            # The disposable Owner key changes the Git ID of this fixture's second checkout.
            monkeypatch.setattr(change, "THIRD_SOURCE", source["bounds"]["repository_sha"])
            start = check_released_revision(
                tmp_path,
                monkeypatch,
                writer,
                keys["HOST"],
                decision,
                source,
                third_owner=test_owner,
            )
        if revision_changes == 5:
            source = json.loads(start.read_bytes())
            monkeypatch.setattr(change, "FOLLOW_SOURCE", source["bounds"]["repository_sha"])
            for index in (1, 2):
                start = check_released_revision(
                    tmp_path,
                    monkeypatch,
                    writer,
                    keys["HOST"],
                    decision,
                    json.loads(start.read_bytes()),
                    owner_key=test_owner,
                    follow=index,
                )
        revision = mac.load_mac_host_manifest_v2(start).bounds.repository_sha
    publish("renew", revision, cap_root.parent / ("cap24-" + revision))

    def renew(**kw):
        return released.transition(start, stop_id=sid, **kw)

    plan = renew()
    expected = plan["transition_digest"]
    with pytest.raises(ValueError, match="PLAN_CHANGED"):
        renew(expected="0" * 64, host_seed_path=seed)
    with monkeypatch.context() as fault:
        fault.setattr(type(writer), "_publish_json", staticmethod(interrupted))
        with pytest.raises(OSError, match="interrupted"):
            renew(expected=expected, host_seed_path=seed)
    assert json.loads(marker.read_bytes()) != writer.first_host_registration_v1()
    pending_manifest = writer.root / ("first-released-cap24-" + plan["plan"]["manifest"] + ".json")
    with pytest.raises(ValueError, match="OWNER_SCOPE_MISMATCH"):
        mac.mac_host_service_v2(action="validate", manifest_path=pending_manifest)
    with pytest.raises(ValueError, match="OWNER_SCOPE_MISMATCH"):
        mac.mac_host_service_v2(action="validate", manifest_path=start)
    done = renew(expected=expected, host_seed_path=seed)
    assert renew(expected=expected, host_seed_path=seed) == done
    renewed_path = Path(done["manifest"])
    rebuilt = mac.load_mac_host_manifest_v2(renewed_path)
    registration = writer.first_host_registration_v1()
    assert json.loads(marker.read_bytes()) == registration
    assert registration["selection_id"] == rebuilt.runtime_config["bound"]["selection_id"]
    assert registration["bounds_digest"] == first_host_digest(
        json.loads(renewed_path.read_bytes())["bounds"]
    )
    with writer._database(readonly=True) as conn:
        binding, head = writer._head(conn)
        assert head["generation"] == 2 and head["stop"] is None
        from src.ops import n1_first_r03_revision_cap24_v1 as follow

        parent, record, _ = follow.renewal_contract(binding)
        if not revision_changes:
            record = owner_scope.G2_RECORD
        signed = binding[record]["body"]
        assert signed["to_selection"] == registration["selection_id"]
        if revision_changes:
            _, owner_record = follow.checked_renewal(
                binding, head, conn, rebuilt, mac.REPO, decision, writer
            )
            request = rebuilt.prepare_request(1, rebuilt.state_root / "attempts/1")
            host_bound = request.request["bound"]
            mac._require_cap24(request.request["config"], host_bound, revision, now=time.time())
            selections = dict(
                host=host_bound.selection_id,
                owner_go=owner_record["selection"],
                registration=registration["selection_id"],
                marker=json.loads(marker.read_bytes())["selection_id"],
            )
            assert set(selections.values()) == {signed["to_selection"]}
            assert signed["from_selection"] != signed["to_selection"]
            expected_parent = (
                binding[change.FOLLOW_RECORD][-1] if revision_changes == 5 else binding[parent]
            )
            assert signed["successor"] == first_host_digest(expected_parent)
            assert signed["revision"] == revision == registration["repository_sha"]
            assert registration["bound_digest"] == first_host_digest(
                rebuilt.runtime_config["bound"]
            )
        assert not conn.execute("SELECT 1 FROM events WHERE kind='FIRST_ATTEMPT'").fetchone()
    checks = mac.mac_host_service_v2(action="validate", manifest_path=renewed_path)
    assert {"owner_go", "cap24", "request", "checkpoint", "filegate"}.isdisjoint(
        checks["blockers"]
    ), checks
    assert checks["runtime_ports_opened"] is False
    with pytest.raises(ValueError, match="OWNER_SCOPE_MISMATCH"):
        mac.mac_host_service_v2(action="validate", manifest_path=start)
    if revision_changes:
        from src.ops.filegate_recovery_authority_v1 import _signed
        from src.ops.managed_filegate_v1 import canonical_json_text

        earlier_parent = {2: change.RECORD, 3: change.SECOND_RECORD}.get(revision_changes)
        wrong_parent = first_host_digest(binding[earlier_parent]) if earlier_parent else "0" * 64
        if revision_changes == 5:
            wrong_parent = first_host_digest(binding[change.FOLLOW_RECORD][-2])
        bad = {**binding, record: _signed({**signed, "successor": wrong_parent}, keys["HOST"])}
        with writer._database() as conn, conn:
            conn.execute(
                "UPDATE authority SET binding=? WHERE singleton=1", (canonical_json_text(bad),)
            )
        with pytest.raises(ValueError, match="REVISION_CAP24_OWNER_SCOPE_MISMATCH"):
            mac.mac_host_service_v2(action="validate", manifest_path=renewed_path)
        with writer._database() as conn, conn:
            conn.execute(
                "UPDATE authority SET binding=? WHERE singleton=1", (canonical_json_text(binding),)
            )
        report = tmp_path / "cap24-readback.json"
        report.write_text(
            json.dumps(
                dict(
                    offline=True,
                    revision=revision,
                    stop_id=sid,
                    generation=2,
                    release=signed["release"],
                    signed_revision_parent=signed["successor"],
                    selection=selections,
                    native=host_bound.venue_native_id,
                    ranking=host_bound.ranking_snapshot_id,
                    universe=host_bound.universe_snapshot_id,
                    owner_go_accepted="owner_go" not in checks["blockers"],
                    runtime_ports_opened=checks["runtime_ports_opened"],
                ),
                indent=2,
            )
        )
        assert json.loads(report.read_bytes())["selection"] == selections
    assert budget.read_bytes() == budget_bytes


def check_released_revision(
    tmp_path,
    monkeypatch,
    writer,
    key,
    decision,
    source,
    *,
    target=None,
    second=False,
    owner_key=None,
    third_owner=None,
    follow=0,
):
    from src.ops import n1_first_r03_successor_v1 as owner
    from src.ops.filegate_recovery_authority_v1 import _signed
    from src.ops.managed_filegate_v1 import canonical_json_text
    from src.ops.n1_first_host_v1 import HOST_MARKER, first_host_digest as digest

    third = third_owner is not None
    root = tmp_path / ("third-target" if third else "second-target" if second else "target")
    if follow:
        root = tmp_path / f"follow-{follow}"
    target = target or subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    subprocess.run(
        ["git", "clone", "-q", "--shared", "--no-checkout", str(mac.REPO), str(root)], check=True
    )
    if third or follow:
        target = source["bounds"]["repository_sha"]
    subprocess.run(["git", "-C", root, "checkout", "-q", "--detach", target], check=True)
    if second or third or follow:
        if third:
            owner_key = third_owner
        (root / change.OWNER_KEY).write_text(bytes(owner_key.verify_key).hex() + "\n")
        subprocess.run(["git", "-C", root, "add", change.OWNER_KEY], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                root,
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "commit",
                "--allow-empty",
                "-qm",
                "Pin disposable Owner test key",
            ],
            check=True,
        )
        target = subprocess.check_output(
            ["git", "-C", root, "rev-parse", "HEAD"], text=True
        ).strip()

    subprocess.run(
        ["git", "-C", root, "update-ref", "refs/remotes/origin/main", target], check=True
    )
    monkeypatch.setattr(mac, "REPO", root)
    monkeypatch.setattr(mac.startup_factory_v1, "_REPO", root)
    old = source["runtime_request_config"]
    ledger = mac.ledger_paths.resolve_canonical_f1_m9_productive_apply_ledger_paths_v1(
        repo_root=root
    )
    caproot = Path(old["roots"]["cap24_productivity_root"]).parent / ("cap24-" + target)
    caproot.mkdir()
    ledger.apply_ledger_path.parent.mkdir(parents=True, exist_ok=True)
    cfg = {
        **old,
        "repository_sha": target,
        "roots": {
            **old["roots"],
            "cap24_productivity_root": str(caproot),
            "f1_m9_ledger_root": str(ledger.apply_ledger_path.parent),
        },
    }
    doc = mac.build_mac_host_manifest_v2(
        host_id=source["bounds"]["host_id"],
        state_root=Path(source["state_root"]),
        expires_at_unix=source["bounds"]["expires_at_unix"],
        runtime_config=cfg,
        checkpoint=None,
        registered_flat_start=True,
        filegate_path=writer.state_path,
        filegate_authority_root=writer.root,
        filegate_revision=source["filegate"]["revision"],
    )
    prefix = "first-released-revision-"
    manifest_path = writer.root / (prefix + digest(doc) + ".json")
    manifest_path.write_text(json.dumps(doc))
    with writer._database(readonly=True) as conn:
        binding, head = writer._head(conn)
    previous = binding["first_host"]
    successor_record = binding[owner.RECORD]["approval"]
    prior = successor_record["body"]
    reg = {
        **previous,
        "bounds_digest": digest(doc["bounds"]),
        "checkout": str(root),
        "repository_sha": target,
    }
    if follow:
        parents = binding.get(change.FOLLOW_RECORD, [])
        immediate = parents[-1] if parents else binding[change.THIRD_RECORD]
    body = dict(
        purpose=change.THIRD_PURPOSE
        if third
        else change.SECOND_PURPOSE
        if second
        else change.PURPOSE,
        stop_id=previous["registration_id"],
        stop_digest=prior["stop"],
        generation=2,
        release=head["projection"]["filegate_release_sha256"],
        projection=doc["filegate"]["revision"],
        previous_signature=digest(
            binding[change.SECOND_RECORD]
            if third
            else binding[change.RECORD]
            if second
            else successor_record
        ),
        previous_registration=digest(previous),
        source_manifest=digest(source),
        source=source["bounds"]["repository_sha"],
        target=target,
        checkout=str(root),
        tree=subprocess.check_output(
            ["git", "-C", root, "rev-parse", "HEAD^{tree}"], text=True
        ).strip(),
        owner_decision=digest(decision),
        baseline=decision["first_r03_successor"]["reviewed_baseline"],
        portfolio=prior["portfolio"],
        budget=previous["budget_revision"],
        selection_history_only=prior["selection"],
        registration=digest(reg),
        manifest=digest(doc),
        bounds=digest(doc["bounds"]),
        runtime_config=digest(cfg),
    )

    if follow:
        body.update(purpose=change.FOLLOW_PURPOSE, previous_signature=digest(immediate))

    if second or third or follow:
        owner_body = dict(
            purpose=change.THIRD_OWNER_PURPOSE if third else change.OWNER_PURPOSE,
            status="OWNER_APPROVED",
            runtime_authorization_effect="NONE",
            stop_id=body["stop_id"],
            generation=2,
            source=body["source"],
            target=target,
            target_tree=body["tree"],
            release=body["release"],
            previous_host_signature_digest=body["previous_signature"],
            source_registration_digest=body["previous_registration"],
            source_manifest_digest=body["source_manifest"],
            owner_decision_digest=body["owner_decision"],
            budget_revision=body["budget"],
            selection_history_only=body["selection_history_only"],
        )
        owner_path = writer.root / (change.THIRD_OWNER_APPROVAL if third else change.OWNER_APPROVAL)
        if follow:
            owner_path = writer.root / ("first-r03-follow-owner-" + digest(immediate) + ".json")
            owner_body["purpose"] = change.FOLLOW_OWNER_PURPOSE
        envelope = _signed(owner_body, owner_key)
        owner_path.write_text(json.dumps(envelope))
        if third or follow:
            body["owner_approval"] = digest(envelope)

    record = change.THIRD_RECORD if third else change.SECOND_RECORD if second else change.RECORD

    if follow:
        record = change.FOLLOW_RECORD

    def persist(payload, registration, *, chain=None):
        stored = {
            **(binding if chain is None else chain),
            record: [*parents, _signed(payload, key)] if follow else _signed(payload, key),
            "first_host": registration,
        }
        with writer._database() as conn, conn:
            conn.execute(
                "UPDATE authority SET binding=? WHERE singleton=1", (canonical_json_text(stored),)
            )

    def readback():
        manifest = mac.load_mac_host_manifest_v2(manifest_path)
        with owner.registered_owner_scope(manifest, root, decision):
            assert owner.scoped_baseline(root, target, decision) == body["baseline"]
            ok, reasons = successor.owner.validate_bounded_continuous_run_owner_go_decision_v1(
                repo_root=root, baseline_origin_main_sha=target
            )
            assert ok, reasons
            return manifest.bounds.repository_sha

    marker = Path(source["state_root"]) / HOST_MARKER
    persist(body, reg)
    with pytest.raises(ValueError, match="OWNER_SCOPE_MISMATCH"):
        readback()
    marker.write_text(json.dumps(reg))
    assert (
        readback()
        == writer.first_host_registration_v1()["repository_sha"]
        == json.loads(marker.read_bytes())["repository_sha"]
        == target
    )
    assert owner.scoped_baseline(root, target, decision) == decision["baseline_origin_main_sha"]
    if follow:
        from src.ops import n1_first_r03_revision_cap24_v1 as cap24

        with pytest.raises(ValueError, match="CHAIN_REQUIRED"):
            cap24.renewal_contract({**binding, change.FOLLOW_RECORD: []})
        owner_path.unlink()
        with pytest.raises(ValueError, match="OWNER_APPROVAL_REQUIRED"):
            readback()
        # The fixture makes an empty commit, so its parent has the same tree.
        assert (
            subprocess.check_output(
                ["git", "-C", root, "rev-parse", "HEAD^^{tree}"], text=True
            ).strip()
            == body["tree"]
        )
        for field, value in (("target", body["source"]), ("target_tree", "0" * 40)):
            bad = _signed({**owner_body, field: value}, owner_key)
            owner_path.write_text(json.dumps(bad))
            persist({**body, "owner_approval": digest(bad)}, reg)
            with pytest.raises(ValueError, match="OWNER_(TARGET|APPROVAL)_MISMATCH"):
                readback()
        owner_path.write_text(json.dumps(envelope))
        persist(body, reg, chain={k: v for k, v in binding.items() if k != change.THIRD_RECORD})
        with pytest.raises(ValueError, match="CHAIN_REQUIRED"):
            readback()
        persist({**body, "previous_signature": digest(binding[change.SECOND_RECORD])}, reg)
        with pytest.raises(ValueError, match="CHAIN_REQUIRED"):
            readback()
        persist(body, reg)
        assert readback() == target
        report = tmp_path / f"follow-{follow}-readback.json"
        report.write_text(
            json.dumps(
                dict(
                    owner_go=readback(),
                    registration=writer.first_host_registration_v1()["repository_sha"],
                    marker=json.loads(marker.read_bytes())["repository_sha"],
                    checkout=target,
                    tree=body["tree"],
                    parent=digest(immediate),
                )
            )
        )
        assert (
            len(
                {
                    json.loads(report.read_bytes())[k]
                    for k in ("owner_go", "registration", "marker", "checkout")
                }
            )
            == 1
        )
        return manifest_path
    for field in (
        "target",
        "stop_id",
        "release",
        "previous_signature",
        "owner_decision",
        "purpose",
    ):
        persist({**body, field: "foreign"}, reg)
        with pytest.raises(ValueError, match="REVISION_OWNER_SCOPE_MISMATCH"):
            readback()
    persist(body, {**reg, "repository_sha": prior["revision"]})
    with pytest.raises(ValueError, match="REVISION_OWNER_SCOPE_MISMATCH"):
        readback()
    if second:
        persist(body, reg, chain={k: v for k, v in binding.items() if k != change.RECORD})
        with pytest.raises(ValueError, match="CHAIN_REQUIRED"):
            readback()
        with writer._database() as conn, conn:
            conn.execute(
                "UPDATE authority SET binding=? WHERE singleton=1",
                (canonical_json_text({**binding, "first_host": reg}),),
            )
        with pytest.raises(ValueError, match="CHAIN_REQUIRED"):
            readback()
        persist(body, reg)
        saved = owner_path.read_bytes()
        owner_path.unlink()
        with pytest.raises(ValueError, match="OWNER_APPROVAL_REQUIRED"):
            readback()
        for bad in (
            _signed(owner_body, SigningKey.generate()),
            _signed({**owner_body, "generation": 1}, owner_key),
            _signed({**owner_body, "target_tree": "0" * 40}, owner_key),
        ):
            owner_path.write_text(json.dumps(bad))
            with pytest.raises(ValueError, match="SIGNATURE_UNPROVEN|OWNER_APPROVAL_MISMATCH"):
                readback()
        owner_path.write_bytes(saved)
        persist({**body, "previous_signature": digest(successor_record)}, reg)
        with pytest.raises(ValueError, match="REVISION_OWNER_SCOPE_MISMATCH"):
            readback()
        swapped = _signed({**binding[change.RECORD]["body"], "budget": "0" * 64}, key)
        persist(body, reg, chain={**binding, change.RECORD: swapped})
        with pytest.raises(ValueError, match="REVISION_OWNER_SCOPE_MISMATCH"):
            readback()
    if third:
        for missing in (change.RECORD, change.SECOND_RECORD):
            persist(body, reg, chain={k: v for k, v in binding.items() if k != missing})
            with pytest.raises(ValueError, match="CHAIN_REQUIRED"):
                readback()
        for field, value in (
            ("previous_signature", digest(binding[change.RECORD])),
            ("owner_approval", "0" * 64),
            ("generation", 1),
            ("source", change.SECOND_SOURCE),
            ("budget", "0" * 64),
        ):
            persist({**body, field: value}, reg)
            with pytest.raises(ValueError, match="OWNER_SCOPE_MISMATCH"):
                readback()
        persist(body, reg)
        saved = owner_path.read_bytes()
        owner_path.unlink()
        with pytest.raises(ValueError, match="OWNER_APPROVAL_REQUIRED"):
            readback()
        owner_path.write_text(
            json.dumps(_signed({**owner_body, "target_tree": "0" * 40}, owner_key))
        )
        with pytest.raises(ValueError, match="OWNER_APPROVAL_MISMATCH"):
            readback()
        owner_path.write_bytes(saved)
    persist(body, reg)
    assert readback() == target
    checks = mac.mac_host_service_v2(action="validate", manifest_path=manifest_path)
    assert "owner_go" not in checks["blockers"] and "request" not in checks["blockers"], checks
    assert "cap24" in checks["blockers"] and checks["runtime_ports_opened"] is False
    if second or third:
        parent_record = change.SECOND_RECORD if third else change.RECORD
        with writer._database(readonly=True) as conn:
            stored, head = writer._head(conn)
            assert not conn.execute("SELECT 1 FROM events WHERE kind='FIRST_ATTEMPT'").fetchone()
        result = dict(
            stop=reg["registration_id"],
            generation=head["generation"],
            source=stored[parent_record]["body"]["target"],
            previous_signature=digest(stored[parent_record]),
            checkout=subprocess.check_output(
                ["git", "-C", root, "rev-parse", "HEAD"], text=True
            ).strip(),
            owner_go=readback(),
            registration=stored["first_host"]["repository_sha"],
            marker=json.loads(marker.read_bytes())["repository_sha"],
            historical_selection=body["selection_history_only"],
            blockers=checks["blockers"],
            runtime_ports_opened=checks["runtime_ports_opened"],
        )
        assert result["previous_signature"] == stored[record]["body"]["previous_signature"]
        assert not any(caproot.iterdir())
        report = tmp_path / (
            "third-revision-readback.json" if third else "second-revision-readback.json"
        )
        report.write_text(json.dumps(result, indent=2))
        assert json.loads(report.read_bytes()) == result
    return manifest_path
