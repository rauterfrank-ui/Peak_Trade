"""Synthetic owner, receiver and Paper clocks. No services or live inputs."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import sqlite3

import pytest
from src.experiments import double_play_study_control_v1 as c
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_criteria_v1 as t

native = t.native
prior = native.prior
NS = t.NS


def put(file, data):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data))
    return sha256(file.read_bytes()).hexdigest()


def archive(a, session, at, offset=0, event=None, *, profile=None, limits=("10", "50")):
    cid = digest([session, at])[:32]
    root = a.receiver / session
    folder = root / "public" / cid
    profile = profile or dict(
        contract=prior.paper.CONTRACT.to_dict(),
        authority="NONE",
        fee_rate=".001",
        fee_model="fee",
        repository_sha="a" * 40,
        binding=dict(
            session_id=session,
            fee_rate=".001",
            venue_native_id="TEST",
            environment="INTERNAL_SIMULATED_EXECUTION",
        ),
    )
    put(root / "paper-profile.json", profile)
    spec = profile["contract"]
    symbol = spec["symbol"]
    family = symbol.removesuffix("-SWAP")
    mark = event["mark"] if event else "100"
    book = event["book"] if event else dict(bids=[["99", "5"]], asks=[["101", "5"]])
    due = 435 + offset
    data = dict(
        instrument=[
            dict(
                instId=symbol,
                instFamily=family,
                settleCcy=spec["quote_currency"],
                ctType="linear",
                state="live",
                lotSz="1",
                minSz="1",
                maxMktSz=limits[1],
                ctVal=spec["contract_size"],
                ctMult="1",
                tickSz=spec["tick_size"],
            )
        ],
        tiers=[
            dict(
                instFamily=family,
                tier="1",
                mmr=spec["maintenance_margin_rate"],
                imr=spec["initial_margin_rate"],
                maxLever=spec["max_leverage"],
                maxSz=limits[0],
            )
        ],
        mark=[dict(instId=symbol, ts=at * 1000, markPx=mark)],
        book=[dict(book, ts=at * 1000)],
        funding=[
            dict(
                instId=symbol,
                fundingTime=(due if at < due else due + 90) * 1000,
                prevFundingTime=(due if at >= due else due - 90) * 1000,
            )
        ],
    )
    data["funding-history"] = (
        [] if at < due else [dict(instId=symbol, fundingTime=due * 1000, realizedRate=".001")]
    )
    data["mark-candles"] = [] if at < due else [[(due - 60) * 1000, "", "", "", "110", "1"]]
    records = {}
    for name, rows in data.items():
        path = folder / (name + ".json")
        query = (
            f"instFamily={family}&tdMode=cross" if name == "tiers" else f"instId={symbol}&bar=1m"
        )
        records[name] = dict(
            body_sha256=put(path, dict(code="0", data=rows)),
            auth_header_sent=False,
            data_safety_source_kind="real",
            http_status=200,
            pretrade_decision_id=f"{session}:{cid}:{name}",
            method="GET",
            get_performed=True,
            historical_reuse=False,
            error_class="",
            file=str(path),
            acquired_at_utc=datetime.fromtimestamp(at, timezone.utc).isoformat(),
            endpoint="/api/v5/" + c.sources.ROUTES[name] + "?" + query,
        )
    put(folder / "receipts.json", records)
    return c.sources.reference(a.receiver, session, cid)


class Series:
    duration_ns = 69 * NS

    def __init__(self, tmp):
        folders = [tmp.resolve() / k for k in ("owner", "receiver", "inbox", "state")]
        for d in folders:
            d.mkdir(mode=0o700)
        self.root = folders.pop()
        self.a = c.review.Directory(*folders)
        self.head = None

    def owner(self, group, key, body):
        put(self.a.owner / group / (key + ".json"), body)

    def start(self, run):
        r = t.economic_mandate(run.contract)
        r["economics"]["duration_ns"] = self.duration_ns
        r["windows"] = [prior.window(5 + 2 * i, 400 + 200 * i) for i in range(31)]
        r["expiry_ns"] = 6600 * NS
        for axis in ("candidate", "delta"):
            del r["economics"][axis]["raw_loss_bound"]
        rule = dict(
            known_ns=280 * NS,
            through_ns=r["expiry_ns"],
            duration_ns=self.duration_ns,
            quantity="1",
            max_exits=1,
            low="95",
            high="125",
            max_mark="125",
            max_rate=".002",
            max_settlements=1,
            fresh_ns=2 * NS,
            revision="a" * 40,
            fee_model="fee",
            scope="LINEAR_TERMINAL_PAPER",
            risk_policy=r["risk_policy"],
            contract=r["contract"],
        )
        evidence = sealed(
            dict(
                kind="BINDING_TERMINAL_LIMITS",
                issuer=digest("issuer"),
                coverage=dict(rule),
                units=["NATIVE_CONTRACTS", "USD", "ABSOLUTE_RATE", "NS"],
                covers_terminal=True,
                covers_unfilled=True,
            )
        )
        self.owner("guarantees", evidence["sha256"], dict(status="VALID", terms=evidence))
        self.rule = dict(rule, guarantee=evidence["sha256"])
        self.owner("rules", digest(self.rule), sealed(self.rule))
        self.source = prior.reg.Trial([0], c.registration.REOPEN).source
        self.p = dict(
            # Short synthetic deadline/transport study, never a candidate for promotion.
            purpose="DIAGNOSTIC",
            request=r,
            development=run.state,
            rule=digest(self.rule),
            source=digest(self.source),
            archive=archive(self.a, "scheduled-102-s2", 297),
            family=digest("family"),
            producer=digest("producer"),
            reviewer=digest("peer"),
            embargo_basis=digest("embargo"),
            train=dict(
                start_ns=NS, end_ns=5 * NS, groups=[digest("training")], data=digest("train")
            ),
            validation=dict(
                start_ns=296 * NS, end_ns=298 * NS, groups=[digest("valid")], data=digest("val")
            ),
            calendar=[
                dict(
                    shadow=prior.window(4 + 2 * i, 300 + 200 * i),
                    funding_due=435 + 200 * i,
                    end=482 + 200 * i,
                )
                for i in range(31)
            ],
        )
        self.key = digest(self.p)
        self.order = dict(
            study=self.key,
            status="ACTIVE_RESEARCH",
            reviewer=self.p["reviewer"],
            issued_ns=299 * NS,
            through_ns=r["expiry_ns"],
        )
        self.owner("orders", self.key, self.order)
        self.owner("programs", self.key, sealed(self.p))
        self.args = dict(
            program=sealed(self.p),
            trusted=self.key,
            authority=self.a,
            feed=self.a.feed,
            source=lambda: self.source,
        )
        run.clock[0] = 299
        assert self.tick()["step"] == "REGISTER"

    def tick(self, data=None):
        if data is not None:
            now = c.registration.time_ns()
            event = sealed(
                dict(
                    study=self.key,
                    parent=self.head,
                    producer=self.p["producer"],
                    rule=self.p["rule"],
                    known_ns=now,
                    data=data,
                )
            )
            put(self.a.inbox / (self.head + ".json"), event)
            self.owner(
                "events",
                self.head,
                dict(reviewer=self.p["reviewer"], at_ns=now, digest=event["sha256"]),
            )
        self.ack = t.loop.advance(self.root, expected=self.head, study=self.args)
        self.head = self.ack["head"]
        if self.ack["witness_before_ns"]:
            token = c.review.evaluate(
                self.root,
                expected=self.head,
                trusted_program=self.key,
                directory=self.a,
                source=lambda: self.source,
            )
            self.owner("witnesses", self.head, token)
        assert self.ack["authority"] == "NONE"
        return self.ack

    def send(self, data, step):
        v = self.tick(data)
        assert v["step"] == step, v["action"]
        return v["context"]

    def sample(self, patch, proof, i=0):
        original = prior.study.commit_signal
        settle = prior.study.settle_signal
        current = []

        def register(run):
            current.append(run)
            if self.head is None:
                self.start(run)
            run.clock[0] = 301 + 200 * i
            ctx = self.send(None, "SHADOW_BIND")
            run.state = ctx["native"]
            run.source = self.source
            run.orders = ctx["orders"]

        def link(run, s):
            k = s["slot"]
            if k not in (4, 5):
                return {}
            if getattr(self, "clock_run", None):
                delivered = self.clock_run(k)
                run.series[k] = str(delivered.id)
                s["session"] = delivered.session(k)
            group = run.orders[str(k)]["body"]["request"]["windows"]["independent"]["groups"][0]
            ctx = self.send(
                dict(selection=sealed(s), group=group, regime="early"),
                "SHADOW_COMMIT" if k == 4 else "PAPER_EVENT",
            )
            return dict(link=ctx["link"], link_pin=ctx["link"]["sha256"])

        def commit(state, **kw):
            if kw["selection"]["body"]["slot"] != 4:
                return original(state, **kw)
            with patch.context() as back:
                back.setattr(prior.study, "commit_signal", original)
                return self.send(
                    {k: kw[k] for k in ("order", "prediction", "observation")}, "SHADOW_OUTCOME"
                )["commit"]

        def outcome(state, commit, outcome, **kw):
            if state["body"]["next"] != 4:
                return settle(state, commit, outcome, **kw)
            with patch.context() as back:
                back.setattr(prior.study, "settle_signal", settle)
                ctx = self.send(dict(outcome=outcome, reference=kw["reference"]), "PAPER_BIND")
                return ctx["native"], ctx["shadow"], ctx["trace"]

        def refs(events):
            return [
                archive(self.a, f"scheduled-{current[0].series[5]}-s5", e["known"], 200 * i, e)
                for e in events
            ]

        def capture(args, prefix):
            current[0].clock[0] = prefix[0]["known"]
            self.send(
                dict(kind="POINT", prefix=prefix[:1], archive=refs(prefix[:1])), "PAPER_EVENT"
            )
            current[0].clock[0] = prefix[1]["known"]
            v = self.send(
                dict(kind="CAPTURE", parents=args["inputs"], prefix=prefix, archive=refs(prefix)),
                "PAPER_EVENT",
            )
            return v["captures"]["EXIT"]

        patch.setattr(prior.Run, "freeze", register)
        patch.setattr(prior.Run, "link", link)
        patch.setattr(prior.study, "commit_signal", commit)
        patch.setattr(prior.study, "settle_signal", outcome)
        patch.setattr(native, "freeze", capture)
        run, inputs = native.sample(patch, proof, single=False, block=i)
        tape = inputs["inputs"]["tape"]
        run.clock[0] = tape["body"]["events"][2]["known"]
        three = tape["body"]["events"][:3]
        self.send(dict(kind="POINT", prefix=three, archive=refs(three)), "PAPER_EVENT")
        run.clock[0] = 484 + 200 * i
        data = dict(kind="END", tape=tape, archive=refs(tape["body"]["events"]))
        return run, data, inputs

    def review(self, data, inputs, i=0):
        ctx = self.send(data, "REVIEW")
        report = native.effect.measure(**inputs)[1]
        assert report == ctx["report"]
        self.owner("programs", self.key, self.args["program"])
        self.phase = dict(
            head=self.head,
            study=self.key,
            reviewer=self.p["reviewer"],
            rule=self.p["rule"],
            regime="early",
            window=self.ack["task"]["window"],
            at_ns=c.registration.time_ns(),
            phase=digest(["phase", i]),
            dependence_basis=digest("groups"),
            stationarity_basis=digest("prior"),
            stationarity="PASS",
            independent="PASS",
            risk="PASS",
        )
        self.owner("phases", self.head, self.phase)
        self.facts = c.review.evaluate(
            self.root,
            expected=self.head,
            trusted_program=self.key,
            directory=self.a,
            source=lambda: self.source,
        )
        assert self.facts["accounts"] == report["body"]["costs"]
        self.owner("reviews", report["sha256"], self.facts)


@pytest.fixture(scope="module")
def proof():
    return native.proof.__wrapped__()


def test_full_panel(tmp_path, monkeypatch, proof):
    series = Series(tmp_path)
    for i in range(31):
        with monkeypatch.context() as patch:
            run, data, inputs = series.sample(patch, proof, i)
            series.review(data, inputs, i)
            ack = series.tick()
            assert ack["action"] == (
                "HOLD_EXTREME_RISK" if i == 30 else "WAIT_FOR_REGISTERED_BLOCK"
            ), ack["action"]
            body = ack["receipt"]["body"]["result"]["body"]
            assert (
                body["blocks"] == i + 1
                and body["observations"][-1]["body"]["support_check"] == "PASS"
            )
            assert c.current(series.root, program=series.args["program"], trusted=series.key) == ack
    assert series.tick() == ack
    research = ack["research"]["body"]
    assert research["disposition"] == "DIAGNOSTIC_ONLY"
    assert research["outcomes"]["accounted"] == research["outcomes"]["observed"] == 31
    assert (
        len(
            [
                r
                for r in research["causes"]
                if r["source"] == "ECONOMICS" and r["impossible_even_at_best"]
            ]
        )
        == 6
    )
    assert not research["productive_apply_authorized"]


def started(tmp_path, monkeypatch, proof):
    s = Series(tmp_path)
    run = prior.Run(monkeypatch, proof)
    run.shadow()
    run.account()
    s.start(run)
    return s, run


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("expired", "MISSED_REGISTER"),
        ("mandate", "INVALID_REVIEW_MANDATE"),
        ("guarantee", "INVALID_REVIEW_GUARANTEE"),
        ("source", "INVALID_STUDY_SOURCE_CHANGED"),
        ("terms", "INVALID_COMPARISON_LOCK_SEAL"),
        ("profile", "INVALID_ORIGINAL_PIN"),
    ],
)
def test_preflight_faults(tmp_path, monkeypatch, proof, fault, reason):
    s, run = started(tmp_path, monkeypatch, proof)
    original = s.head
    assert s.tick()["head"] == original
    run.clock[0] = 301
    if fault == "expired":
        run.clock[0] = 312
    elif fault == "mandate":
        s.owner("orders", s.key, dict(s.order, status="REVOKED"))
    elif fault == "guarantee":
        ref = s.rule["guarantee"]
        s.owner("guarantees", ref, dict(s.a.get("guarantees", ref), status="WITHDRAWN"))
    elif fault == "source":
        s.source["revision"] = "c" * 40
    elif fault == "terms":
        s.owner("rules", s.p["rule"], sealed(dict(s.rule, max_mark="999")))
    else:
        put(s.a.receiver / "scheduled-102-s2" / "paper-profile.json", {})
    ack = s.tick()
    assert ack["step"] == "STOP" and ack["action"] == reason
    assert s.tick() == ack and ack["receipt"]["body"]["result"]["body"]["blocks"] == 0
    with pytest.raises(ValueError, match="STALE"):
        t.loop.advance(s.root, expected=original, study=s.args)


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("witness", "INVALID_STUDY_WITNESS_MISSED"),
        ("late", "INVALID_STUDY_WITNESS"),
        ("prefix", "INVALID_STUDY_PREFIX"),
        ("book", "INVALID_ORIGINAL_BOOK"),
        ("funding", "INVALID_ORIGINAL_RECEIPT"),
        ("source", "INVALID_STUDY_REUSE_EVENT"),
        ("end", "INVALID_ORIGINAL_MARK"),
        ("deadline", "MISSED_PAPER_EVENT"),
    ],
)
def test_failed_measurement_cannot_restart(tmp_path, monkeypatch, proof, fault, reason):
    s = Series(tmp_path)
    run, data, _ = s.sample(monkeypatch, proof)
    events = data["tape"]["body"]["events"]
    if fault == "witness":
        (s.a.owner / "witnesses" / (s.head + ".json")).unlink()
    if fault == "late":
        s.owner(
            "witnesses",
            s.head,
            dict(head=s.head, study=s.key, reviewer=s.p["reviewer"], at_ns=437 * NS),
        )
    if fault == "prefix":
        events[1]["target"] = "5"
    if fault == "book":
        events[-1]["book"]["asks"][0][0] = "103"
    if fault == "funding":
        ref = data["archive"][2]
        put(s.a.receiver / ref["session"] / "public" / ref["capture"] / "funding-history.json", {})
    if fault == "source":
        events[-1]["source"] = events[1]["source"]
    if fault == "end":
        events[-1]["mark"] = "500"
    if fault == "deadline":
        run.clock[0] = 494
    data["tape"] = sealed(data["tape"]["body"])
    ack = s.tick(data)
    assert ack["action"] == reason and ack["step"] == "STOP"
    assert s.tick() == ack
    assert ack["receipt"]["body"]["result"]["body"]["blocks"] == 0


@pytest.mark.parametrize("fault", ["same", "accounts", "phase", "pending", "refused"])
def test_separate_review(tmp_path, monkeypatch, proof, fault):
    s = Series(tmp_path)
    run, data, inputs = s.sample(monkeypatch, proof)
    s.review(data, inputs)
    facts = s.facts
    if fault == "same":
        facts["reviewer"] = s.p["producer"]
    if fault == "accounts":
        facts["accounts"]["arms"]["baseline"]["fees"] = "0"
    if fault == "phase":
        with c.store.locked(s.root) as db:
            c.store.claim(db, digest("earlier"), "phase", facts["phase"])
    if fault == "pending":
        (s.a.owner / "reviews" / (facts["report"] + ".json")).unlink()
        old = s.head
        assert s.tick()["head"] == old
        run.clock[0] = 494
        assert s.tick()["action"] == "MISSED_REVIEW"
        return
    if fault == "refused":
        facts["independent"] = "UNKNOWN"
        s.phase["independent"] = "UNKNOWN"
        s.owner("phases", s.head, s.phase)
        facts["phase_record"] = digest(s.phase)
    s.owner("reviews", facts["report"], facts)
    ack = s.tick()
    assert ack["step"] == "STOP" and ack["action"] != "WAIT_FOR_REGISTERED_BLOCK"
    if fault != "refused":
        assert ack["receipt"]["body"]["result"]["body"]["blocks"] == 0


@pytest.mark.parametrize("table", ["study_v1", "economic_v1", "used_v1"])
def test_corrupt_storage(tmp_path, monkeypatch, proof, table):
    s, run = started(tmp_path, monkeypatch, proof)
    run.clock[0] = 301
    s.tick()
    with c.store.locked(s.root) as db:
        db.execute(f"DELETE FROM {table} WHERE rowid=(SELECT max(rowid) FROM {table})")
    with pytest.raises(ValueError, match="STALE|RESUME|REGISTRY"):
        s.tick()


def test_rollback_and_cold_read(tmp_path, monkeypatch, proof):
    import subprocess

    s, run = started(tmp_path, monkeypatch, proof)
    with pytest.raises(RuntimeError):
        with c.store.locked(s.root) as db:
            db.execute("DELETE FROM study_v1")
            raise RuntimeError("interrupted")
    packet = tmp_path / "study.json"
    put(packet, s.args["program"])
    result = subprocess.run(
        [
            "./scripts/pt",
            "-B",
            "-c",
            """import json,sys
from pathlib import Path
from src.experiments.double_play_study_control_v1 import current
state=current(Path(sys.argv[1]),program=json.loads(Path(sys.argv[2]).read_bytes()),trusted=sys.argv[3])
print(state["head"],state["step"])""",
            str(s.root),
            str(packet),
            s.key,
        ],
        text=True,
        capture_output=True,
        check=True,
    )
    assert s.head + " REGISTER" in result.stdout
    s.owner("programs", s.key, s.args["program"])
    from scripts.ops import prepare_double_play_preregistration_v1 as registration

    monkeypatch.setattr(registration, "source", lambda: s.source)
    run.clock[0] = 301
    with pytest.raises(ValueError, match="STUDY_AUTHENTICATION"):
        t.loop.study_step(s.root, expected=s.head, trusted_program=s.key, directory=s.a)
    ack = s.tick()
    assert ack["authenticated"] is False
    assert ack["step"] == "SHADOW_BIND"
    with pytest.raises(ValueError, match="MIXED_STUDY"):
        t.loop.advance(s.root, expected=ack["head"], study=s.args, research={})


def test_reservations(tmp_path):
    with c.store.locked(tmp_path.resolve()) as db:
        c.store.reserve(db, "run", "123")
        with pytest.raises(ValueError, match="REUSE"):
            c.store.claim(db, digest("study"), "run", "123")
        c.store.claim(db, digest("study"), "event", "event")
        with pytest.raises(ValueError, match="REUSE"):
            c.store.claim(db, digest("other"), "event", "event")
    with sqlite3.connect(tmp_path / "study-v1.sqlite") as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


@pytest.mark.parametrize(
    "kind,reason",
    [
        ("extra", "FUNDING_HISTORY"),
        ("lot", "SPEC"),
        ("tier", "SIZE"),
        ("future", "VALIDITY"),
        ("min", "SIZE"),
    ],
)
def test_valid_receipt_with_invalid_terms(tmp_path, monkeypatch, proof, kind, reason):
    s = Series(tmp_path)
    run, data, _ = s.sample(monkeypatch, proof)
    ref = data["archive"][-1]
    d = s.a.receiver / ref["session"] / "public" / ref["capture"]
    name = {
        "extra": "funding-history",
        "lot": "instrument",
        "tier": "tiers",
        "future": "mark",
        "min": "instrument",
    }[kind]
    file = d / (name + ".json")
    payload = json.loads(file.read_bytes())
    row = payload["data"][0]
    if kind == "extra":
        payload["data"].append(dict(row, fundingTime=425000))
    if kind == "tier":
        row["maxSz"] = "0.5"
    if kind == "lot":
        row["lotSz"] = "2"
    if kind == "min":
        row["minSz"] = "2"
    m = json.loads((d / "receipts.json").read_bytes())
    m[name]["body_sha256"] = put(file, payload)
    if kind == "future":
        m[name]["acquired_at_utc"] = datetime.fromtimestamp(485, timezone.utc).isoformat()
    ref["receipts"] = put(d / "receipts.json", m)
    assert s.tick(data)["action"] == "INVALID_ORIGINAL_" + reason


def test_competing_callbacks(tmp_path, monkeypatch, proof):
    from concurrent.futures import ThreadPoolExecutor

    s, run = started(tmp_path, monkeypatch, proof)
    run.clock[0] = 301

    def callback():
        try:
            return t.loop.advance(s.root, expected=s.head, study=s.args)["step"]
        except ValueError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as workers:
        calls = [workers.submit(callback) for _ in range(2)]
        assert sorted(f.result() for f in calls) == ["SHADOW_BIND", "STUDY_STALE"]
    assert c.current(s.root, program=s.args["program"], trusted=s.key)["sequence"] == 2


def test_calendar_respects_gap():
    windows = [prior.window(5 + 2 * i, 400 + 200 * i) for i in range(3)]
    rows = c.calendar(
        windows, shadow_duration=82 * NS, gap=NS, funding=[435, 635, 835], end=[482, 682, 882]
    )
    for i, block in enumerate(rows):
        assert block["shadow"]["end_ns"] + NS < windows[i]["start_ns"]
        if i:
            assert windows[i - 1]["end_ns"] + NS < block["shadow"]["start_ns"]
