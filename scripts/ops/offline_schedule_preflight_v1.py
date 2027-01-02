"""One explicit, dormant K2 preflight. Never an assignment or schedule original."""

from contextlib import contextmanager
from copy import deepcopy
import fcntl
import stat
import hashlib
import json
import os
from pathlib import Path
import pwd
import time

from scripts.ops import offline_schedule_calendar_inspector_v1 as inspector
from scripts.ops import offline_schedule_funding_v2 as funding
from scripts.ops import offline_schedule_measurement_v1 as meter
from scripts.ops import offline_schedule_service_control_v1 as control

s, check, storage = meter.s, meter.check, meter.storage
VERSION = "s4.preflight.v1"


def dormant(reference, veto):
    """Use only the system's protected, non-issuing planning reference."""
    funding.trace.h.attribution._offline()
    files = control._files()
    assignment, policy = control.inspect_rules(files)
    plan = inspector._reference(reference)
    uid = os.getuid()
    state = Path(pwd.getpwuid(uid).pw_dir) / ".local/state/peak_trade"
    marker = state / "scheduled-test-slots-v1/autonomy-v1/enabled.json"
    check(assignment["client_uid"] == uid and policy["revision"] == plan["revision"], "PRE_OWNER")

    def guard():
        check(inspector._reference(reference) == plan, "PRE_REFERENCE")
        check(
            veto() is False
            and files == control._files()
            and all(control.pauses(uid).values())
            and not os.path.lexists(marker)
            and not any(Path(assignment["budget"][0]).iterdir()),
            "PRE_VETO",
        )
        return False

    guard()
    return plan, guard


def _templates(batch, trusted, plan):
    data = s.read(batch, trusted)
    check(
        set(data) == {"schema", "authority", "templates", "start_ns", "catalogues"}
        and data["schema"] == VERSION
        and data["authority"] == "NONE"
        and type(data["templates"]) is list
        and type(data["catalogues"]) is list
        and all(s.pin(x) for x in data["catalogues"])
        and len(set(data["catalogues"]))
        == len(data["catalogues"])
        == len(data["templates"])
        == plan["days"]
        == 5
        and s.stamp(data["start_ns"])
        and data["start_ns"] % s.DAY == 0,
        "PRE_BATCH",
    )
    days = inspector._days(plan, data["start_ns"], plan["reference_universe"])
    common = None
    for template, day in zip(data["templates"], days, strict=True):
        known, options = funding._preflight(template)
        policy = template["policy"]
        profile = template["plan"]["study"]["preparation"]["freshness"]
        check(
            template["plan"]["authority"] == "NONE"
            and template["plan"]["series"]["first_open_ns"] == day["open_ns"]
            and template["plan"]["series"]["days"][0]["slot"] == day["slot"]
            and len(options) == plan["options_per_day"]
            and s.dg(sorted(options)) == day["universe"]
            and known < data["start_ns"] - plan["start_reserve_ns"]
            and policy["max_age_ns"] == profile["age_ns"]["funding"] == inspector.MAX_AGE
            and profile["attempts"] == plan["attempts"],
            "PRE_DAY",
        )
        identity = (known, s.dg(profile))
        check(common is None or identity == common, "PRE_CUT")
        common = identity
    return data, common[0]


def acquire(batch, *, trusted, reference, veto, limiter):
    """Bind all templates before the first GET. Exactly one common funding observation."""
    plan, guard = dormant(reference, veto)
    data, known = _templates(batch, trusted, plan)
    first = data["templates"][0]
    start = time.time_ns()

    def before():
        guard()
        check(time.time_ns() < known, "PRE_LATE")

    before()
    pages = funding._snapshot_pages(
        funding._preflight(first)[1],
        first["policy"],
        first["plan"]["study"]["preparation"]["freshness"],
        before,
        limiter,
    )
    before()
    check(s.dg(data) == trusted and s.dg(batch["body"]) == trusted, "PRE_CHANGED")
    return s.sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            reference=reference,
            batch=trusted,
            started_ns=start,
            finished_ns=time.time_ns(),
            pages=pages,
        )
    )


def _prepare(batch, trusted, observation, observed, reference, plan, guard):
    data, known = _templates(batch, trusted, plan)
    shot = s.read(observation, observed)
    check(
        set(shot)
        == {"schema", "authority", "reference", "batch", "started_ns", "finished_ns", "pages"}
        and shot["schema"] == VERSION
        and shot["authority"] == "NONE"
        and shot["reference"] == reference
        and shot["batch"] == trusted
        and s.stamp(shot["started_ns"])
        and s.stamp(shot["finished_ns"])
        and shot["started_ns"] <= shot["finished_ns"] < known <= time.time_ns()
        and s.dg(sorted(shot["pages"])) == plan["reference_universe"],
        "PRE_ORIGIN",
    )
    for pair in shot["pages"].values():
        for page in pair.values():
            check(
                all(
                    shot["started_ns"] <= p["sent_ns"] <= p["received_ns"] <= shot["finished_ns"]
                    for p in [*page.get("rejected", []), page]
                ),
                "PRE_CAPTURE",
            )
    candidates, openings = {}, []
    for template in data["templates"]:
        guard()
        original = template["plan"]
        day = original["series"]["first_open_ns"]
        key = str(day)
        compiled, duties = funding._compile_pages(deepcopy(template), shot["pages"])
        study = compiled["body"]["study"]
        window = compiled["body"]["windows"][key]
        checks = {name: {} for name in duties}
        start = funding.ctx._at(study["windows"][key]["start"]) - funding.MIN
        funding.preview(
            study,
            key,
            window,
            checks,
            start - study["journal"]["lead_ns"],
            funding.role_floor(day)[2],
        )
        contracts = []
        for name, docs in duties.items():
            proof = checks[name]["funding"]
            check(
                proof["basis"] == "CONDITIONAL"
                and not proof["missing"]
                and len(proof["anchors_ns"]) == 3,
                "PRE_ANCHORS",
            )
            option = dict(
                original["study"]["qualification"]["days"][key][name], calendar=docs["calendar"]
            )
            contracts.append(
                dict(
                    native=name,
                    instrument=funding.products.slot(name).instrument_id,
                    option=option,
                    funding=docs["funding"],
                )
            )
        candidates[key] = dict(eligible=sorted(duties), contracts=contracts)
        draft = deepcopy(original["study"])
        del draft["qualification"]["days"], draft["journal"]["funding"]
        openings.append(
            dict(
                open_ns=day,
                slot=original["series"]["days"][0]["slot"],
                constraints={},
                draft=draft,
                window=window,
            )
        )
    guard()
    check(s.dg(shot) == observed and s.dg(data) == trusted, "PRE_CHANGED")
    schedule = dict(
        lead_ns=plan["development_lead_ns"],
        advance_ns=plan["booking_advance_ns"],
        openings=openings,
    )
    return schedule, candidates, known


def prepare_days(*, reference, start_ns, known_ns, templates, catalogues, veto):
    """Check a separately observed catalogue for every window before pooling GETs."""
    plan, guard = dormant(reference, veto)
    days = inspector._days(plan, start_ns, plan["reference_universe"])
    check(len(catalogues) == len(templates) == len(days), "PRE_DAYS")
    result = []
    prev = 0
    for template, catalogue, day in zip(templates, catalogues, days, strict=True):
        guard()
        raw = deepcopy(template)
        date = day["open_ns"]
        opts = raw["plan"]["study"]["qualification"]["days"][str(date)]
        names = set()
        check(len(catalogue) == 2, "PRE_CATALOGUE")
        for kind, reply in zip(("SWAP", "FUTURES"), catalogue, strict=True):
            check(
                reply["url"] == "instruments?instType=" + kind
                and s.stamp(reply["sent"])
                and s.stamp(reply["received"])
                and prev < reply["sent"] <= reply["received"] <= time.time_ns() < known_ns
                and hashlib.sha256(reply["raw"].encode()).hexdigest() == reply["sha256"],
                "PRE_CATALOGUE",
            )
            prev = reply["received"]
            wire = json.loads(reply["raw"])
            check(wire["code"] == "0", "PRE_CATALOGUE")
            for row in wire["data"]:
                check(row["instType"] == kind, "PRE_KIND")
                if (
                    row["state"] != "live"
                    or row["ctType"] != "linear"
                    or (kind == "FUTURES" and row["ruleType"] != "xperp")
                ):
                    continue
                name = row["instId"]
                check(name in opts and name not in names, "PRE_ROSTER")
                names.add(name)
                product = funding.products.slot(name)
                check(
                    (product.index_id, product.base_currency, product.settlement_currency)
                    == (row["uly"], row["ctValCcy"], row["settleCcy"]),
                    "PRE_CONTRACT",
                )
                end = start_ns + plan["calendar_end_after_ns"]
                if kind == "FUTURES":
                    opts[name]["xperp"] = funding.products.projection(product, row, prev, end)
                funding.products.verify(product, opts[name].get("xperp"), prev, end, observed=row)
        check(
            names == set(opts) and funding.ctx._at(raw["policy"]["known"]) == known_ns, "PRE_ROSTER"
        )
        result.append(raw)
    packet = s.sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            start_ns=start_ns,
            templates=result,
            catalogues=[s.dg(c) for c in catalogues],
        )
    )
    _templates(packet, packet["sha256"], plan)
    return packet


def catalogue(*, reference, veto, limiter):
    """Five fresh, ordered, public-only catalogue pairs. No retry on transport failure."""
    _, guard = dormant(reference, veto)

    def fetch(kind):
        url = "instruments?instType=" + kind
        guard()
        limiter.wait()
        guard()
        sent = time.time_ns()
        connection = funding.prep.HTTPSConnection(funding.prep.regimes.HOST, timeout=10)
        try:
            connection.request("GET", "/api/v5/public/" + url)
            reply = connection.getresponse()
            raw = reply.read(8_000_001)
            received = time.time_ns()
            check(
                reply.status == 200 and len(raw) <= 8_000_000 and json.loads(raw)["code"] == "0",
                "PRE_HTTP",
            )
        finally:
            connection.close()
        guard()
        return dict(
            url=url,
            sent=sent,
            received=received,
            raw=raw.decode(),
            sha256=hashlib.sha256(raw).hexdigest(),
        )

    return [[fetch("SWAP"), fetch("FUTURES")] for _ in range(5)]


def _budget():
    state = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local/state/peak_trade"
    check(state.resolve(strict=True) == state and state.stat().st_uid == os.getuid(), "PRE_STATE")
    root = state / "k2-measurements-v1"
    root.mkdir(mode=0o700, exist_ok=True)
    storage._identity(str(root))
    return root


@contextmanager
def reservation(*, reference, veto):
    """Charge the full projected volume to a dedicated non-operational ledger."""
    plan, guard = dormant(reference, veto)
    root = _budget()
    identity = storage._identity(str(root))
    device = str(identity[1])
    check(set(plan["volumes"]) == {device}, "PRE_VOLUME")
    lock = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # The ledger locks its own directory, so serialize measurements via a separate inode.
        mutex = root / "exclusive"
        mutex.mkdir(mode=0o700, exist_ok=True)
        storage._identity(str(mutex))
        with os.fdopen(
            os.open(
                mutex / "lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600
            ),
            "wb",
        ) as lease:
            st = os.fstat(lease.fileno())
            check(
                stat.S_ISREG(st.st_mode)
                and st.st_uid == os.getuid()
                and st.st_nlink == 1
                and not st.st_mode & 0o077,
                "PRE_LOCK",
            )
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            check(os.path.samestat(root.stat(), os.fstat(lock)), "PRE_CHANGED")
            if os.path.lexists(root / "reservations-v1"):
                check(not storage.ledger._committed(root)[0], "PRE_UNCLOSED")
            token = os.urandom(32).hex()
            key = s.dg([VERSION, identity, reference, token])
            claim = dict(binding=s.dg([VERSION, reference]), bytes=plan["volumes"])

            def access(**kwargs):
                check(storage._identity(str(root)) == identity, "PRE_CHANGED")
                return storage.ledger._inspect(root, {device: root}, key, claim, extra={}, **kwargs)

            guard()
            check(access(commit=True) == "OK", "PRE_RESERVE")
            opened = time.time_ns()

            def poll():
                guard()
                telemetry = {}
                check(
                    access(commit=False, require_existing=True, telemetry=telemetry) == "OK",
                    "PRE_CAPACITY",
                )
                return telemetry[device]

            try:
                poll()
                yield (
                    dict(
                        schema=VERSION,
                        authority="NONE",
                        opened_ns=opened,
                        amounts=dict(claim["bytes"]),
                        key=key,
                        reference=reference,
                    ),
                    poll,
                )
            finally:
                check(
                    access(commit=True, require_existing=True, release=True, terminal=lambda: True)
                    == "RELEASED"
                    and access(commit=False, check_released=True) == "RELEASED",
                    "PRE_RELEASE",
                )
    finally:
        os.close(lock)


def _host(start, end):
    import plistlib
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Europe/Berlin")
    base = datetime.fromtimestamp(start / 10**9, tz)
    folder = Path(pwd.getpwuid(os.getuid()).pw_dir) / "Library/LaunchAgents"
    epochs = []
    inputs = {}
    for name in ("daily", "weekly"):
        path = folder / ("com.peaktrade.stage1." + name + ".plist")
        check(path.resolve(strict=True) == path, "PRE_AGENT")
        raw = path.read_bytes()
        cfg = plistlib.loads(raw)
        check(cfg["Label"] == path.stem, "PRE_AGENT")
        rule = cfg["StartCalendarInterval"]
        check(set(rule) in ({"Hour", "Minute"}, {"Hour", "Minute", "Weekday"}), "PRE_AGENT")
        inputs[name] = hashlib.sha256(raw).hexdigest()
        current = base
        while int(current.timestamp()) * 10**9 < end:
            timepoint = current.replace(hour=rule["Hour"], minute=rule["Minute"])
            instant = int(timepoint.timestamp()) * 10**9
            if (
                rule.get("Weekday", current.isoweekday() % 7) == current.isoweekday() % 7
                and start <= instant < end
            ):
                epochs.append([instant, name])
            current += timedelta(days=1)
    return dict(agents=inputs, starts=sorted(epochs))


def _review(document):
    """Use the installed root-owned code image only. No fallback to a development checkout."""
    import subprocess

    root = Path(__file__).resolve().parents[2]
    module = Path(inspector.__file__).read_bytes()
    digest = hashlib.sha256(module).hexdigest()
    fixed = Path(inspector.PLANS) / ("K2-" + digest + ".py")
    check(inspector._read(fixed) == module, "PRE_INSTALL")
    payload = json.dumps(
        document, separators=(",", ":"), allow_nan=False, ensure_ascii=False
    ).encode()
    check(len(payload) <= inspector.LIMIT, "PRE_SIZE")
    child = subprocess.run(
        [str(root / "scripts/pt"), "-I", "-S", "-B", str(fixed)],
        input=payload,
        cwd=root,
        timeout=60,
        capture_output=True,
        check=False,
        env=dict(
            PATH="/usr/bin:/bin:/usr/sbin:/sbin",
            HOME=os.path.expanduser("~"),
            UV_OFFLINE="1",
            PYTHONDONTWRITEBYTECODE="1",
        ),
    )
    result = inspector._parse(child.stdout)
    check(
        child.returncode == 0
        and inspector._read(fixed) == module
        and result["authority"] == "NONE"
        and result["schema"] == "s4.preflight.check.v1"
        and result["status"] == "BLOCKED"
        and result["scope"] == "ARITHMETIC_ONLY"
        and result["model_consistent"] is True
        and result["missing"]
        and "calendar_pin" not in result
        and result["input_sha256"] == inspector._digest(document)
        and result["calendar_sha256"] == document["input"]["offer"]["body"]["calendar"]["sha256"],
        "PRE_REVIEW",
    )
    return result


def compare(owner, *, batch, trusted, observation, observed, catalogues, reference, frozen):
    plan, guard = dormant(reference, owner._stop)
    check(
        type(frozen) is bytes and hashlib.sha256(frozen).hexdigest() in plan["evidence"].values(),
        "PRE_REFERENCE",
    )
    old = inspector._body(inspector._body(inspector._parse(frozen))["calendar"])
    check(
        batch["body"]["catalogues"] == [s.dg(c) for c in catalogues]
        and batch["body"]["start_ns"] == old["start_ns"],
        "PRE_INPUT",
    )
    schedule, roster, known = _prepare(
        batch, trusted, observation, observed, reference, plan, guard
    )
    terms = {
        k: old[k]
        for k in (
            "cycle",
            "generation",
            "revision",
            "volumes",
            "start_ns",
            "occupied",
            "limits",
            "ceiling",
            "reserve",
        )
    }
    terms["known_ns"] = known
    request = dict(terms=terms, candidates=roster, calendar=schedule)
    packet = owner.poll(calendar_request=request)
    source = s.dg(request)
    owner.read_calendar_review(packet, request=request, source_pin=source)
    doc = dict(
        scope=VERSION,
        batch=trusted,
        observation=observed,
        catalogues=catalogues,
        templates=batch["body"],
        captured={k: v for k, v in observation["body"].items() if k != "pages"},
        input=dict(
            offer=packet,
            source=source,
            request=request,
            frozen=frozen.decode(),
            reference=reference,
            start_ns=terms["start_ns"],
            known_ns=known,
            occupied=terms["occupied"],
        ),
    )
    start, end = terms["start_ns"], terms["limits"]["calendar_end_ns"]
    local = _host(start, end)
    guard()
    inspection = _review(doc)
    guard()
    check(
        _host(start, end) == local and time.time_ns() < start - plan["start_reserve_ns"],
        "PRE_DRIFT",
    )
    return s.sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            status="BLOCKED",
            host=local,
            load=list(os.getloadavg()),
            reference=reference,
            batch=trusted,
            observation=observed,
            inspection=inspection,
        )
    )


def _units(row):
    return {
        **row["bytes"],
        **{key: row[key] for key in ("primary_bytes", "witness_bytes", *meter.TIMES)},
    }


def measure(*, reference, start_ns, specimens, veto):
    """One reserved passive test. Only hashes and observations leave the temporary scope."""
    plan, guard = dormant(reference, veto)
    check(s.stamp(start_ns) and start_ns % s.DAY == 0, "PRE_START")
    days = inspector._days(plan, start_ns, plan["reference_universe"])
    deadline = start_ns - plan["start_reserve_ns"]
    check(time.time_ns() < deadline, "PRE_LATE")
    samples = []
    signals = []
    identities = set()
    with reservation(reference=reference, veto=veto) as (claim, poll):
        scope = s.dg([VERSION, claim, days])

        def stop():
            guard()
            check(time.time_ns() < deadline, "PRE_LATE")
            return False

        with specimens(claim, poll, stop) as stream:
            for day, (stamp, spec) in zip(days, stream, strict=True):
                stop()
                check(
                    day["open_ns"] == stamp and set(spec) == {"roots", "readers", "expected"},
                    "PRE_SPECIMEN",
                )
                roots = spec["roots"]
                units = {(dev, ino) for _, dev, ino in roots.values()}
                check(
                    len(units) == len(meter.SIZES)
                    and all(str(dev) in claim["amounts"] for dev, _ in units)
                    and not identities.intersection(units),
                    "PRE_ALIAS",
                )
                identities.update(tuple(roots[k][1:]) for k in storage.BOUNDS)
                signals.append(poll())
                samples.append(meter.capture(scope=scope, day=stamp, veto=stop, **spec))
                signals.append(poll())
            stop()
            cutoff = time.time_ns()
            rows = meter.sample_rows(samples, days, scope, cutoff, claim["opened_ns"])
            limits = _units(plan["ceiling"])
            reserve = _units(plan["reserve"])
            peaks = {
                k: max(_units(row["observed"])[k] for row in rows) + reserve[k] for k in limits
            }
        guard()
        poll()
    guard()
    return s.sealed(
        dict(
            schema="s4.preflight.measurement.v1",
            authority="NONE",
            scope=scope,
            opened=claim,
            closed_ns=time.time_ns(),
            signals=signals,
            samples=samples,
            peaks=peaks,
            exceeded=sorted(k for k in peaks if peaks[k] > limits[k]),
            registered=False,
            representativeness="NOT_ESTABLISHED",
        )
    )


def archive_probe(*, reference, veto, mount, volume_uuid, packet, trusted):
    """Round-trip an actual preflight input on a verified second volume, never a service archive."""
    import plistlib
    import subprocess
    import tempfile

    plan, guard = dormant(reference, veto)
    body = s.read(packet, trusted)
    check(
        body["schema"] == VERSION
        and body["authority"] == "NONE"
        and body["reference"] == reference
        and s.dg(sorted(body["pages"])) == plan["reference_universe"],
        "PRE_ARCHIVE",
    )
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    check(len(raw) <= inspector.LIMIT and hashlib.sha256(raw).hexdigest() == trusted, "PRE_BYTES")
    mount = Path(mount)

    def medium():
        check(
            mount.is_absolute()
            and mount.resolve(strict=True) == mount
            and mount.is_mount()
            and str(mount.stat().st_dev) not in plan["volumes"],
            "PRE_MOUNT",
        )
        info = plistlib.loads(
            subprocess.check_output(
                ["/usr/sbin/diskutil", "info", "-plist", str(mount)], timeout=15
            )
        )
        check(
            info["MountPoint"] == str(mount)
            and info["VolumeUUID"] == volume_uuid
            and bool(volume_uuid),
            "PRE_MEDIUM",
        )
        return mount.stat().st_dev, mount.stat().st_ino

    identity = medium()
    check(storage.ledger.store.capacity(mount, planned=len(raw))["status"] == "OK", "PRE_SPACE")
    with reservation(reference=reference, veto=veto) as (claim, poll):
        started = time.time_ns()
        poll()
        with tempfile.TemporaryDirectory(prefix=".peaktrade-k2-", dir=mount) as tmp:
            target = Path(tmp) / "observation.json"
            check(target.parent.stat().st_dev == identity[0] and medium() == identity, "PRE_DEVICE")
            with target.open("xb") as file:
                file.write(raw)
                file.flush()
                os.fsync(file.fileno())
                info = os.fstat(file.fileno())
            check(info.st_size == len(raw) and info.st_nlink == 1, "PRE_LENGTH")
            for _ in range(2):
                guard()
                check(
                    os.path.samestat(target.lstat(), info)
                    and target.lstat().st_ctime_ns == info.st_ctime_ns
                    and target.read_bytes() == raw,
                    "PRE_COPY",
                )
            with tempfile.TemporaryFile(dir=_budget()) as restored:
                restored.write(target.read_bytes())
                restored.flush()
                os.fsync(restored.fileno())
                restored.seek(0)
                check(restored.read() == raw, "PRE_RESTORE")
            check(medium() == identity, "PRE_DEVICE")
        poll()
        check(not os.path.lexists(tmp), "PRE_CLEANUP")
    guard()
    return s.sealed(
        dict(
            schema="s4.preflight.archive.v1",
            source=trusted,
            amount=len(raw),
            elapsed_ns=time.time_ns() - started,
            authority="NONE",
            readbacks=2,
            restored=True,
            reservation=claim["key"],
            registered=False,
        )
    )


def cycle(owner, *, reference, frozen, start_ns, templates, specimens, mount, volume_uuid):
    """Run on explicit offline input. Return one report, never a handover.

    The caller supplies prospective owner templates and a passive specimen context.
    Measure before the public cut. Never move a missed cut or schedule a retry.
    """
    plan, guard = dormant(reference, owner._stop)
    check(
        type(frozen) is bytes and hashlib.sha256(frozen).hexdigest() in plan["evidence"].values(),
        "PRE_REFERENCE",
    )
    old = inspector._body(inspector._body(inspector._parse(frozen))["calendar"])
    check(old["start_ns"] == start_ns and len(templates) == plan["days"], "PRE_INPUT")
    cuts = {funding._preflight(t)[0] for t in templates}
    check(len(cuts) == 1, "PRE_CUT")
    known = cuts.pop()
    check(time.time_ns() < known < start_ns - plan["start_reserve_ns"], "PRE_LATE")
    capacity = measure(
        reference=reference, start_ns=start_ns, specimens=specimens, veto=owner._stop
    )
    check(not capacity["body"]["exceeded"], "PRE_CAPACITY")
    guard()
    check(time.time_ns() < known, "PRE_LATE")
    limiter = funding.prep.trace.public.public.okx.RateLimiter(requests_per_two_seconds=16)
    catalogues = catalogue(reference=reference, veto=owner._stop, limiter=limiter)
    batch = prepare_days(
        reference=reference,
        start_ns=start_ns,
        known_ns=known,
        templates=templates,
        catalogues=catalogues,
        veto=owner._stop,
    )
    observation = acquire(
        batch, trusted=batch["sha256"], reference=reference, veto=owner._stop, limiter=limiter
    )
    funding.prep.fresh.pause(known, start_ns - plan["start_reserve_ns"], guard, funding.prep.clock)
    guard()
    review = owner.preflight(
        batch=batch,
        trusted=batch["sha256"],
        observation=observation,
        observed=observation["sha256"],
        catalogues=catalogues,
        reference=reference,
        frozen=frozen,
    )
    archive = archive_probe(
        reference=reference,
        veto=owner._stop,
        mount=mount,
        volume_uuid=volume_uuid,
        packet=observation,
        trusted=observation["sha256"],
    )
    guard()
    return s.sealed(
        dict(
            schema="s4.preflight.report.v1",
            authority="NONE",
            status="BLOCKED",
            review=review,
            capacity=capacity,
            archive=archive,
            catalogues=catalogues,
            batch=batch,
            observation=observation,
        )
    )
