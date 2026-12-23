"""Process boundaries for ephemeral offline study fixtures. No operator secrets."""

import json
import os
import select
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from nacl.signing import SigningKey

from scripts.ops import prepare_double_play_preregistration_v1 as registration
from scripts.ops.autonomy_control_v1 import originale, pruefung
from src.experiments import (
    double_play_economic_loop_v1 as loop,
)
from src.experiments import (
    double_play_study_control_v1 as ctl,
)
from src.experiments import (
    double_play_study_trust_v1 as trust,
)
from src.experiments.double_play_comparison_lock_v1 import sealed
from src.ops.filegate_recovery_authority_v1 import _signed

ROOT = Path(__file__).resolve().parents[2]


def request(d, *, now=None):
    return dict(
        owner=str(d.d.owner),
        receiver=str(d.d.receiver),
        inbox=str(d.d.inbox),
        root=str(d.root),
        keys=d.d.keys,
        status=d.latest,
        study=d.key,
        source=d.source,
        cfg=d.cfg,
        head=d.head,
        now=ctl.registration.time_ns() if now is None else now,
    )


def campaign(data):
    directory = trust.VerifiedDirectory(
        data["owner"],
        data["receiver"],
        data["inbox"],
        keys=data["keys"],
        checkpoint=lambda _: data["status"],
    )
    registration.source = lambda: data["source"]
    for mod in (ctl.study, ctl.study.lock, ctl.study.shadow, ctl.registration):
        mod.time_ns = lambda: data["now"]
    root = Path(data["root"])
    key = data["study"]
    program = directory.get("programs", key)
    return SimpleNamespace(
        directory=directory,
        p=program["body"],
        key=key,
        root=root,
        cfg=data["cfg"],
        snapshot=lambda: ctl.current(root, program=program, trusted=key, directory=directory),
    )


def serve(role):
    key = SigningKey.generate()
    print(bytes(key.verify_key).hex(), flush=True)

    def sign(body):
        assert trust.ROLE[body["group"]] == role
        return _signed(body, key)

    for line in sys.stdin:
        data = json.loads(line)
        if data.get("rejoin"):
            print(json.dumps(dict(answer="IDLE")), flush=True)
            continue
        c = campaign(data)
        bridge = pruefung.Bridge(c)
        if "timing" in c.p.get("originals", {}):
            bridge.pulse(role, sign)
        assert c.directory.keys[role] == bytes(key.verify_key).hex()
        if "clock_file" in data:
            # Switch these same isolated key holders to the regular loops.
            # Only the artificial UTC clock crosses this boundary. EOF stops both.
            clock = Path(data["clock_file"])

            def time_ns():
                return int(clock.read_text())

            for mod in (ctl.study, ctl.study.lock, ctl.study.shadow, ctl.registration):
                mod.time_ns = time_ns

            class Stop:
                def wait(self, seconds):
                    return bool(select.select([sys.stdin], [], [], seconds)[0])

                def is_set(self):
                    return self.wait(0)

            print(json.dumps(dict(answer="READY")), flush=True)
            if "timing" in c.p.get("originals", {}):
                from scripts.ops.autonomy_control_v1 import betrieb

                def permitted(*scope):
                    return scope == (role, c.key, c.cfg["revision"])

                assert betrieb.supervise_role(c, role, sign, permitted, Stop()) == "STOPPED"
            elif role == "reviewer":
                pruefung.serve(c, sign, Stop())
            else:
                pruefung.serve_producer(c, None, sign, Stop())
            continue
        try:
            if role == "reviewer":
                if data.get("single_audit"):
                    from unittest.mock import patch

                    with patch.object(ctl.originals, "audit", wraps=ctl.originals.audit) as audit:
                        answer = bridge.review_once(sign)
                    assert audit.call_count == 1, audit.call_count
                else:
                    answer = bridge.review_once(sign)
            else:
                assert role == "producer"
                archive = originale.Archive(c, sign)
                if "frame" in data:
                    frame = data["frame"]
                    answer = originale.publish(
                        c, data["head"], "frame", frame["ref"]["session"], frame, data["now"], sign
                    )
                elif "proposal" in data:
                    body = data["proposal"]
                    assert (
                        body["group"] == "inbox"
                        and body["key"] == data["head"]
                        and body["trust"] == c.directory.identity
                    )
                    independent = archive("producer", data["head"], body)
                    if independent is None or independent != body["value"]:
                        raise ValueError("NO_INDEPENDENT_ORIGINAL")
                    answer = sign(body)
                else:
                    answer = bridge.supply_once(archive, sign)
        except ValueError as exc:
            print(json.dumps(dict(error=str(exc))), flush=True)
        else:
            print(json.dumps(dict(answer=answer)), flush=True)


def command(entry):
    return [
        str(ROOT / "scripts/pt"),
        "-B",
        "-c",
        "from tests.ops import _study_delivery_workers_v3 as workers; workers." + entry,
    ]


@contextmanager
def worker(d, role):
    with subprocess.Popen(
        command(f"serve({role!r})"),
        cwd=ROOT,
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as child:
        try:

            def receive():
                if not select.select([child.stdout], [], [], 45)[0]:
                    child.kill()
                    raise TimeoutError(role)
                return child.stdout.readline()

            public = receive().strip()
            assert len(public) == 64

            def call(**extra):
                print(json.dumps({**request(d), **extra}), file=child.stdin, flush=True)
                reply = json.loads(receive())
                if "error" in reply:
                    raise ValueError(reply["error"])
                return reply["answer"]

            yield public, call
        finally:
            child.stdin.close()
            try:
                assert child.wait(timeout=15) == 0
            except subprocess.TimeoutExpired:
                child.kill()
                raise


def interrupt_step():
    data = json.load(sys.stdin)
    c = campaign(data)
    if data["expected_step"] == "REGISTER":
        ctl.store._load = lambda: [0.1] * 3
        ctl.store._memory_pressure = lambda: "NORMAL"
    if data["before_commit"]:
        write = ctl.store.append

        def stop(*args, **kwargs):
            result = write(*args, **kwargs)
            assert result["step"] == data["expected_step"]
            os._exit(37)

        ctl.store.append = stop
    result = loop.study_step(
        c.root, expected=data["head"], trusted_program=c.key, directory=c.directory
    )
    assert result["step"] == data["expected_step"]
    os._exit(38)


def crash_commit(d, expected_step="SHADOW_OUTCOME"):
    parent = d.head
    for before, code in [(True, 37), (False, 38)]:
        result = subprocess.run(
            command("interrupt_step()"),
            cwd=ROOT,
            input=json.dumps(dict(request(d), before_commit=before, expected_step=expected_step)),
            text=True,
            timeout=45,
        )
        assert result.returncode == code
        # A writer must recover a hot SQLite rollback journal before a read-only audit.
        with ctl.store.locked(d.root) as db:
            state = ctl.store.latest(db, d.key)
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert (state["head"] == parent) == before
    ack = ctl.current(d.root, program=sealed(d.p), trusted=d.key, directory=d.d)
    assert ack["sequence"] == d.ack["sequence"] + 1
    d.head = ack["head"]
    d.ack = ack
    if expected_step == "SHADOW_OUTCOME":
        d.exchange.review(d.head)


def interrupt_publication():
    """Stop only this child, at real peer.publish file and directory boundaries."""
    from src.experiments import double_play_study_peer_v1 as peer

    folder, key, packet, phase = json.load(sys.stdin)
    rename, flags = peer._exclusive_rename()
    sync = os.fsync

    def stop(label):
        if phase == label:
            os._exit(39)

    def publish(*args):
        stop("before_rename")
        result = rename(*args)
        assert result == 0
        stop("after_rename")
        return result

    def fsync(fd):
        import stat

        kind = "dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file"
        stop("before_" + kind)
        sync(fd)
        stop("after_" + kind)

    peer._exclusive_rename = lambda: (publish, flags)
    os.fsync = fsync
    if key is None:
        peer.publish_bytes(Path(folder), json.dumps(packet).encode())
    else:
        peer.publish(Path(folder), key, packet)
    raise AssertionError("Boundary not reached")


def interrupt_preparation():
    from scripts.ops.scheduled_test_slots_v1 import journal
    from src.experiments import double_play_study_provenance_v3 as v

    folder, job, task, cfg, key, basis, now, before = json.load(sys.stdin)

    class Host(journal.Journal):
        @contextmanager
        def transaction(self):
            with super().transaction() as db:
                yield db
                if before:
                    os._exit(40)
            os._exit(41)

    v.remember(Host(Path(folder)), journal.Run(**job), task, cfg, key, basis, now)


def crash_preparation(q, job, task, cfg, key, basis, now):
    from dataclasses import asdict

    from src.experiments import double_play_study_provenance_v3 as v

    for before, code in [(True, 40), (False, 41)]:
        result = subprocess.run(
            command("interrupt_preparation()"),
            cwd=ROOT,
            input=json.dumps([str(q.root), asdict(job), task, cfg, key, basis, now, before]),
            text=True,
            timeout=45,
        )
        assert result.returncode == code
        with q.transaction() as db:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            if before:
                assert not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='study_preparation_v3'"
                ).fetchall()
    v.remember(q, job, task, cfg, key, basis, now + 1)
    with q.transaction() as db:
        rows = db.execute(
            "SELECT selected FROM study_preparation_v3 WHERE run=?", (job.id,)
        ).fetchall()
        assert [row[0] for row in rows] == [now]


def reopen_acceptance():
    """A new interpreter only receives public role keys, paths and simulated time."""
    from scripts.ops.autonomy_control_v1 import studien, lieferungen
    from scripts.ops.scheduled_test_slots_v1 import manual

    data = json.load(sys.stdin)
    manual.BASE = Path(data["receiver"]).parent
    c = campaign(data)
    fresh = studien.Campaign(c.cfg, c.directory.receiver)
    ack = fresh.snapshot()
    proof = lieferungen.reconcile(fresh, ack, data["deliveries"])
    print(proof["sha256"])
