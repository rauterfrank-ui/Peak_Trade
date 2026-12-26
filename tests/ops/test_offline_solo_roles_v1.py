"""No operator data, runtime files, network or service management."""

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory

from nacl.signing import SigningKey
import pytest

from scripts.ops import offline_solo_roles_v1 as solo
from src.ops.filegate_recovery_authority_v1 import _signed

ROLES = ("mandate", "producer", "reviewer")


def make_record(keys, programs):
    return solo.roster(
        owner="a" * 64,
        revision="b" * 40,
        plan="c" * 64,
        keys=keys,
        programs=programs,
        starts=100,
        expires=200,
    )


def current(record):
    return solo.Snapshot(
        solo.fingerprint(record), "b" * 40, "c" * 64, record["programs"].copy(), 100
    )


@pytest.fixture
def case():
    secret = {r: SigningKey.generate() for r in ROLES}
    keys = {r: bytes(k.verify_key).hex() for r, k in secret.items()}
    record = make_record(keys, {r: sha256(r.encode()).hexdigest() for r in ROLES})

    def sign(role, pin, challenge):
        body = dict(
            schema="solo.possession.v1",
            profile=pin,
            challenge=challenge,
            role=role,
            authority="NONE",
        )
        return _signed(body, secret[role])["signature"]

    return record, current(record), sign


def test_rehearsal_only(case):
    record, state, sign = case
    receipt = solo.rehearse(record, snapshot=lambda: state, respond=sign)
    assert receipt["authority"] == "NONE"
    assert receipt["independent_custody"] is receipt["automatic_followup"] is False
    assert tuple(receipt["proofs"]) == ROLES
    assert all(proof["body"]["profile"] == state.active_pin for proof in receipt["proofs"].values())
    with pytest.raises(ValueError, match="FILEGATE_SIGNATURE_UNPROVEN"):
        solo.rehearse(
            record, snapshot=lambda: state, respond=lambda r, *_: receipt["proofs"][r]["signature"]
        )
    from scripts.ops.paper_evidence_v1 import calendar

    with pytest.raises(KeyError, match="batch"):
        calendar.verify(receipt)


@pytest.mark.parametrize(
    "field,value",
    [
        ("authority", "LIVE"),
        ("automatic_followup", True),
        ("independent_custody", True),
        ("independent_custody", 0),
        ("control", "INDEPENDENT"),
        ("extra", True),
        ("starts", True),
        ("expires", 100),
        ("owner", ""),
        ("revision", "b" * 39),
        ("plan", None),
        ("programs", {}),
        ("keys", None),
    ],
)
def test_bad_roster_even_if_pinned(case, field, value):
    record, _, _ = case
    record[field] = value
    with pytest.raises(ValueError, match="SOLO_"):
        solo.rehearse(
            record,
            snapshot=lambda: current(record),
            respond=lambda *_: pytest.fail("signed"),
        )


@pytest.mark.parametrize(
    "field,value", [("paper", [2, 3, 5]), ("shadow", [1]), ("arm", "after"), ("action", "TRAIN")]
)
def test_wrong_scope(case, field, value):
    record, _, _ = case
    record["scope"][field] = value
    with pytest.raises(ValueError, match="SOLO_SCHEMA"):
        solo.rehearse(
            record, snapshot=lambda: current(record), respond=lambda *_: pytest.fail("signed")
        )


@pytest.mark.parametrize("mapping", ["keys", "programs"])
@pytest.mark.parametrize("role", ROLES)
def test_role_pins(case, mapping, role):
    record, state, sign = case
    for bad in [None, "A" * 64, record[mapping][ROLES[(ROLES.index(role) + 1) % 3]]]:
        modified = deepcopy(record)
        modified[mapping][role] = bad
        with pytest.raises(ValueError, match="SOLO_ROLES"):
            solo.rehearse(modified, snapshot=lambda: current(modified), respond=sign)
    record[mapping][role] = "e" * 64
    with pytest.raises(ValueError, match="SOLO_WITHDRAWN"):
        solo.rehearse(record, snapshot=lambda: state, respond=sign)


@pytest.mark.parametrize(
    "change",
    [
        dict(now=99),
        dict(now=True),
        dict(now=200),
        dict(active_pin=None),
        dict(revision="d" * 40),
        dict(plan="e" * 64),
        dict(programs={}),
    ],
)
@pytest.mark.parametrize("late", [False, True])
def test_stale_or_withdrawn(case, change, late):
    record, state, sign = case
    changed = replace(state, **change)
    snapshots = iter([state, changed] if late else [changed])
    with pytest.raises(ValueError, match="SOLO_(TIME|WITHDRAWN|CHANGED)"):
        solo.rehearse(
            record,
            snapshot=lambda: next(snapshots),
            respond=sign if late else lambda *_: pytest.fail("signed"),
        )


@pytest.mark.parametrize("after", [1, 2, 3])
def test_stop_on_withdrawal(case, after):
    record, state, sign = case
    calls = []

    def respond(role, *args):
        calls.append(role)
        return sign(role, *args)

    def snapshot():
        return replace(state, active_pin=None) if len(calls) >= after else state

    with pytest.raises(ValueError, match="SOLO_WITHDRAWN"):
        solo.rehearse(record, snapshot=snapshot, respond=respond)
    assert calls == list(ROLES[:after])


def test_clock_reversal(case):
    record, state, sign = case
    snapshots = iter([replace(state, now=199), state])
    with pytest.raises(ValueError, match="SOLO_CLOCK"):
        solo.rehearse(record, snapshot=lambda: next(snapshots), respond=sign)


@pytest.mark.parametrize("role", ROLES)
def test_failed_role(case, role):
    record, state, sign = case
    other = ROLES[(ROLES.index(role) + 1) % 3]
    for failure in (
        lambda *a: None,
        lambda r, p, c: sign(other, p, c),
        lambda r, p, c: sign(r, "0" * 64, c),
    ):
        with pytest.raises(ValueError, match="SOLO_PROOF|FILEGATE_SIGNATURE_UNPROVEN"):
            solo.rehearse(
                record,
                snapshot=lambda: state,
                respond=lambda r, p, c: (failure if r == role else sign)(r, p, c),
            )


def test_renewal(case):
    old, state, sign = case
    new = dict(old, starts=200, expires=300)
    renewed = replace(current(new), now=200)
    with pytest.raises(ValueError, match="SOLO_WITHDRAWN"):
        solo.rehearse(old, snapshot=lambda: renewed, respond=sign)
    assert solo.rehearse(new, snapshot=lambda: renewed, respond=sign)["profile"] != state.active_pin


def _preferences():
    # Compare only the default and search list. Never inspect keychain entries.
    return tuple(
        sha256(subprocess.check_output(["/usr/bin/security", c, "-d", "user"], timeout=10)).digest()
        for c in ("list-keychains", "default-keychain")
    )


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS file keychain integration")
def test_private_macos_store():
    before = _preferences()
    try:
        with TemporaryDirectory(prefix="pt-solo-test-") as directory:
            _probe(Path(directory).resolve())
    finally:
        assert _preferences() == before


def _probe(root, exercise=None):
    source = Path(__file__).parent / "fixtures" / "solo_store_v1.swift"
    for role in (*ROLES, "controller", "replacement"):
        subprocess.run(
            [
                "/usr/bin/swiftc",
                "-module-cache-path",
                str(root / "cache"),
                "-D",
                "REVIEWER" if role == "replacement" else role.upper(),
                str(source),
                "-o",
                str(root / role),
            ],
            check=True,
            timeout=180,
        )

    def invoke(role, op, target="-", data="", *, denied=False):
        result = subprocess.run(
            [root / role, op, target],
            cwd=root,
            input=data,
            text=True,
            capture_output=True,
            timeout=15,
        )
        if denied:
            # errSecAuthFailed or errSecInteractionNotAllowed, never a helper guard.
            assert result.returncode == 1 and result.stdout.strip() in {"-25293", "-25308"}
        else:
            assert result.returncode == 0, (op, result.returncode)
        return result.stdout.strip()

    def respond(role, pin, challenge):
        return invoke(role, "prove", role, f"{pin}\n{challenge}\n")

    def programs():
        return {r: sha256((root / r).read_bytes()).hexdigest() for r in ROLES}

    # Only the test supervisor ever has the temporary unlock secret.
    temporary_unlock_code = secrets.token_hex(32)
    invoke("controller", "new", data=temporary_unlock_code)
    try:
        keys = {role: invoke(role, "add", role) for role in ROLES}
        if exercise is not None:
            exercise(keys, programs, invoke)
        record = make_record(keys, programs())
        state = current(record)

        def snapshot():
            return replace(state, programs=programs())

        challenge = "a" * 64 + "\n" + "b" * 64 + "\n"
        for _ in range(2):
            receipt = solo.rehearse(record, snapshot=snapshot, respond=respond)
            assert receipt["profile"] == state.active_pin
            for role in ROLES:
                for target in ROLES:
                    if role != target:
                        invoke(role, "prove", target, challenge, denied=True)
            invoke("controller", "lock")
            for role in ROLES:
                invoke(role, "prove", role, challenge, denied=True)
            invoke("controller", "unlock", data=temporary_unlock_code)

        # A changed helper at the same path must block before requesting a proof.
        (root / "replacement").replace(root / "reviewer")
        with pytest.raises(ValueError, match="SOLO_CHANGED"):
            solo.rehearse(record, snapshot=snapshot, respond=lambda *_: pytest.fail("signed"))
        invoke("reviewer", "prove", "reviewer", challenge, denied=True)
        for role in ("producer", "mandate"):
            assert len(invoke(role, "prove", role, challenge)) == 128
    finally:
        invoke("controller", "lock")
