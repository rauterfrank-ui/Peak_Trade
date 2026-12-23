"""Operator adapters. Separate role processes own their own approval and signing services."""

from pathlib import Path
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, stamp
from src.experiments.double_play_study_supplier_v1 import partners, scope, VERSION
from src.ops.filegate_recovery_authority_v1 import _verify
from scripts.ops.scheduled_test_slots_v1.journal import require
from . import betrieb, eignung, quelle, messung, steuerung as ctl

# Per signed measurement address. No inferred fact, price or missing forecast.
FACTS = {
    "basis4": dict.fromkeys(("order", "group", "development", "model", "target_ns"), "design"),
    "basis5": dict.fromkeys(("order", "group", "regime", "actions"), "design"),
    "decision": {"comparison": "design", "forecast": "forecast", "response": "guard"},
    "protection": {"reference": "safety"},
    "start": {"finality": "finality"},
    "target": {"finality": "finality"},
    "phase": dict.fromkeys(
        ("classification", "phase", "stationarity_basis", "dependence_basis"), "classification"
    ),
}
PROCESSES = ("producer", "reviewer", "assessor", "supplier")
ROLES = set(PROCESSES) | (quelle.m.supplier.PARTNERS - {"benchmark"})


def requests(c, partner, ack):
    """Offer only a current, independently reconstructible scope to the partner."""
    spec = quelle.m.policy(c.p)
    require(
        spec["schema"] == VERSION
        and partner in partners(c.directory, spec)
        and partner != "benchmark"
        and digest(c.p) == c.key,
        "STUDY_PARTNER_SCOPE",
    )
    for kind, session, limit in quelle.points(ack):
        task = ack["task"]
        if kind == "decision":
            basis = quelle.m.origin.fetch(c.directory, c.p, task, "basis")
            limit = min(
                limit,
                basis["prediction"]["body"]["target_ns"]
                - basis["order"]["body"]["pair"]["compatibility"]["horizon_seconds"] * 10**9,
            )
        key = quelle.m.address(c.p, task, kind, session)
        names = FACTS["basis" + str(task["slot"]) if kind == "basis" else kind]
        for name, owner in names.items():
            if owner == partner:
                yield dict(
                    scope=scope(c.directory, c.p, key, name),
                    kind=kind,
                    session=session,
                    task=task,
                    head=ack["head"],
                    deadline_ns=limit,
                )


def _publish(d, key, packet, limit):
    from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

    folder = d.owner / "measurements"
    path = folder / (key + ".json")
    require_nonlive_write_paths_v1(path)
    buf = encode(packet)
    require(len(buf) <= limit, "STUDY_PARTNER_SIZE")
    quelle.peer.publish(folder, key, packet)
    require(quelle.m.origin.bounded(path, limit) == buf, "STUDY_PARTNER_READBACK")


def deliver(c, partner, request, packet, permitted):
    """Accept an independently signed packet, never keys or data from a different turn."""

    def check():
        require(permitted(partner, c.key, c.cfg["revision"]) is True, "STUDY_PARTNER_PAUSED")
        require(request in requests(c, partner, c.snapshot()), "STUDY_PARTNER_STALE")

    check()
    spec = quelle.m.policy(c.p)
    require(len(encode(packet)) <= c.p["originals"]["packet_bytes"], "STUDY_PARTNER_SIZE")
    body = _verify(packet, partners(c.directory, spec)[partner])
    fact = request["scope"]
    now = quelle.m.registration.time_ns()
    name = fact["component"]
    value = body["value"]
    require(
        body == dict(fact, known_ns=body["known_ns"], value=value)
        and stamp(body["known_ns"])
        and body["known_ns"] <= now
        and now + spec["uncertainty_ns"] < request["deadline_ns"],
        "STUDY_PARTNER_FACT",
    )
    if name in spec["methods"]:
        key = "method_id" if name == "finality" else "method"
        require(value[key] == spec["methods"][name], "STUDY_PARTNER_METHOD")
    check()
    require(
        quelle.m.registration.time_ns() + spec["uncertainty_ns"] < request["deadline_ns"],
        "STUDY_PARTNER_LATE",
    )
    address = digest(fact)
    _publish(c.directory, address, packet, c.p["originals"]["packet_bytes"])
    return address


def receive_load(
    directory, spec, packet, archive, *, revision, timeout, shadow_bytes, packet_bytes
):
    """Pre-mandate benchmark intake. The signer is external to supplier and assessor."""
    from src.experiments.double_play_study_frame_v4 import transport_ns

    require(
        stamp(packet_bytes) and stamp(shadow_bytes) and len(encode(packet)) <= packet_bytes,
        "STUDY_LOAD_SIZE",
    )
    value = _verify(packet, partners(directory, spec)["benchmark"])
    measured = eignung.inventory(Path(archive), workload=True)
    require(
        spec["schema"] == VERSION
        and value["schema"] == "study.load.events.v1"
        and value["mode"] in eignung.MODES
        and value["trust"] == directory.identity
        and value["revision"] == revision
        and value["authority"] == "NONE"
        and value["timeout_ns"] == transport_ns(timeout)
        and pin(value["id"])
        and value["environment"] == eignung.environment(directory.receiver)
        and value["archive"] == digest(measured)
        and value["shadow_bytes"] == shadow_bytes
        and stamp(value["minimum_bytes"])
        and stamp(value["session_extra_bytes"])
        and value["minimum_bytes"]
        <= measured["evidence_bytes"]
        <= shadow_bytes
        <= measured["bytes"]
        == value["bytes"]
        and stamp(value["known_ns"])
        and value["known_ns"] <= quelle.m.registration.time_ns(),
        "STUDY_LOAD_INTAKE",
    )
    trace = {}
    for event in value["events"]:
        phase = trace.setdefault(event["phase"], {"points": {}})["points"]
        require(
            event["boundary"] not in phase
            and event["run"] == value["id"]
            and stamp(event["at_ns"])
            and value["process_ns"] <= event["at_ns"] <= value["known_ns"],
            "STUDY_LOAD_EVENT",
        )
        phase[event["boundary"]] = event["at_ns"]
    from src.experiments.double_play_study_timing_v1 import PHASES

    require(
        set(trace) == set(PHASES)
        and all(set(trace[k]["points"]) == set(fields) for k, fields in PHASES.items()),
        "STUDY_LOAD_EVENT",
    )
    eignung.check_run(
        value["mode"],
        dict(value, trace=trace),
        eignung.environment(directory.receiver),
        measured,
        dict(
            shadow_bytes=shadow_bytes,
            minimum_bytes=value["minimum_bytes"],
            session_extra_bytes=value["session_extra_bytes"],
        ),
    )
    key = digest(value)
    _publish(directory, key, packet, packet_bytes)
    return key, measured


def supply_load(directory, spec, refs, sign, **bounds):
    return quelle.benchmark(directory, spec, refs, sign=sign, **bounds)


def qualify_load(directory, spec, source, sign, **bounds):
    return messung.qualify(
        directory, public=spec["source_key"], source=source, spec=spec, sign=sign, **bounds
    )


def run(revision, study, role, *, permitted, exchange, stop, interval=0.1):
    """Run one externally authorised role in the caller's process. Never dispatch a host."""
    from scripts.ops.scheduled_test_slots_v1 import journal
    from . import studien

    require(
        role in ROLES
        and pin(study)
        and callable(permitted)
        and callable(exchange)
        and 0 < interval <= 1,
        "STUDY_PARTICIPANT",
    )
    from .termine import local

    plan = ctl.host_plan(revision)
    root = Path(__file__).resolve().parents[3]
    require(ctl.command("git", "rev-parse", "HEAD", cwd=root) == revision, "STUDY_ROLE_REVISION")
    release = ctl.permitted(plan, revision)
    require(
        release.get("paper_only") is True and release.get("study_clock") == "study_clock_v1",
        "STUDY_ROLE_RELEASE",
    )
    receiver = ctl.receiver / "receiver"
    c = studien.enrollment(journal.Journal(receiver), revision)
    require(
        c is not None and c.key == study and quelle.enabled(c) and local(c.cfg["operations"]),
        "STUDY_ROLE_SCOPE",
    )
    require(permitted(role, study, revision) is True and not stop.is_set(), "STUDY_ROLE_PAUSED")
    eignung.assess_load(c.directory, c.cfg, c.p)
    binding = release["study"]

    def gate(name, key, rev):
        if (name, key, rev) != (role, study, revision) or stop.is_set() or ctl.paused():
            return False
        return (
            permitted(name, key, rev) is True
            and ctl.host_plan(rev) == plan
            and ctl.sha(ctl.private(Path(binding["path"]))) == binding["digest"]
            and c.key == key
            and not ctl.paused()
        )

    require(gate(role, study, revision), "STUDY_ROLE_PAUSED")
    if role in PROCESSES:
        return betrieb.supervise_role(c, role, exchange, gate, stop, interval=interval)
    while gate(role, study, revision):
        if c.cfg.get("followups"):
            from .folge import restore

            restore(c)
            if c.key != study:
                break
        ack = c.snapshot()
        for request in requests(c, role, ack):
            if not gate(role, study, revision):
                return "STOPPED"
            path = c.directory.owner / "measurements" / (digest(request["scope"]) + ".json")
            if (
                path.exists()
                or quelle.m.registration.time_ns() + quelle.m.policy(c.p)["uncertainty_ns"]
                >= request["deadline_ns"]
            ):
                continue
            response = exchange(request)
            if response is not None:
                deliver(c, role, request, response, gate)
        stop.wait(interval)
    return "STOPPED"


def channel(stream, revision, study, role):
    """Use one inherited local stream. The operator owns the peer and its keys."""
    import socket
    import time
    import secrets

    require(
        stream.family == socket.AF_UNIX and stream.type == socket.SOCK_STREAM, "STUDY_ROLE_CHANNEL"
    )
    limit = 16 * 1024 * 1024

    def ask(action, value):
        message = dict(
            schema="study.role.request.v1",
            revision=revision,
            study=study,
            role=role,
            action=action,
            value=value,
            nonce=secrets.token_hex(16),
            authority="NONE",
        )
        buf = encode(message)
        require(len(buf) <= limit, "STUDY_CHANNEL_SIZE")
        end = time.monotonic() + 5
        stream.settimeout(5)
        stream.sendall(len(buf).to_bytes(4, "big") + buf)

        def read(n):
            data = bytearray()
            while len(data) < n:
                left = end - time.monotonic()
                require(left > 0, "STUDY_CHANNEL_TIMEOUT")
                stream.settimeout(left)
                chunk = stream.recv(min(65536, n - len(data)))
                require(chunk, "STUDY_CHANNEL_CLOSED")
                data.extend(chunk)
            return bytes(data)

        size = int.from_bytes(read(4), "big")
        require(0 < size <= limit, "STUDY_CHANNEL_SIZE")
        raw = read(size)
        answer = quelle.m.market.decode(raw)
        require(
            encode(answer) == raw
            and answer == dict(request=digest(message), value=answer["value"]),
            "STUDY_CHANNEL_REPLY",
        )
        return answer["value"]

    def permitted(name, key, rev):
        return (name, key, rev) == (role, study, revision) and ask("PERMIT", None) is True

    def exchange(value):
        return ask("SIGN" if role in PROCESSES else "FACT", value)

    return permitted, exchange


def main():
    """Only invoked by the independent operator. No launcher, listener or key store."""
    import argparse
    import socket
    import threading

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel-fd", type=int, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--study", required=True)
    parser.add_argument("--role", choices=sorted(ROLES), required=True)
    args = parser.parse_args()
    require(args.channel_fd >= 3, "STUDY_ROLE_CHANNEL")
    with socket.socket(fileno=args.channel_fd) as sock:
        permit, exchange = channel(sock, args.revision, args.study, args.role)
        result = run(
            args.revision,
            args.study,
            args.role,
            permitted=permit,
            exchange=exchange,
            stop=threading.Event(),
        )
        require(result == "STOPPED", "STUDY_ROLE_STOP")


if __name__ == "__main__":
    main()
