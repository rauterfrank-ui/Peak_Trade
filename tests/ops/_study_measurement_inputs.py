"""Simulated external inputs. The real assessor constructs and signs all study deliveries."""

from hashlib import sha256
from nacl.signing import SigningKey
from scripts.ops.autonomy_control_v1 import messung
from src.experiments import double_play_study_measurement_v1 as m
from src.experiments import double_play_study_timing_v1 as timing
from src.experiments import double_play_study_peer_v1 as peer
from src.experiments.double_play_comparison_lock_v1 import digest, encode
from src.ops.filegate_recovery_authority_v1 import _signed


class MeasurementInputs:
    def external(self, body):
        return _signed(body, self.origin_key)

    def load_trace(self):
        self.origin_key = SigningKey.generate()
        o = self.p["originals"]
        o["measurement"] = dict(
            schema=m.VERSION,
            source_key=bytes(self.origin_key.verify_key).hex(),
            uncertainty_ns=1000,
        )
        runs = {}
        samples = {}
        for i, mode in enumerate(("cold", "concurrent"), 1):
            start = i * 10**9
            stride = i * 10**7
            times = {
                name: dict(zip(keys, range(start, start + stride * len(keys), stride), strict=True))
                for name, keys in timing.PHASES.items()
            }
            times["capture"] = dict(
                started=times["dispatch"]["started"], observed=start + 4 * stride
            )
            times["shadow_finish"] = {k: v + 10**9 for k, v in times["shadow_finish"].items()}
            samples[mode] = times
            run = digest(mode)
            row = dict(
                id=run,
                mode=mode,
                clock="UTC_NS",
                process_ns=start - 1,
                bytes=o["shadow_bytes"],
                duration_ns=10**9,
                environment=digest("isolated"),
                archive=digest("generated"),
                trace={k: dict(run=run, points=v) for k, v in times.items()},
            )
            if mode == "cold":
                row.update(cold_reader=True, prior_reads=0)
            else:
                row.update(
                    parallel=dict(id=digest("other"), start_ns=start, end_ns=start + 2 * 10**9)
                )
            runs[mode] = row
        log = dict(
            schema=m.VERSION,
            authority="NONE",
            trust=self.d.identity,
            timeout_ns=15 * 10**9,
            shadow_bytes=o["shadow_bytes"],
            revision=self.profile["repository_sha"],
            runs=runs,
            samples=samples,
        )
        peer.publish(self.d.owner / "measurements", digest(log), self.external(log))
        return samples, digest(log)

    def put_external(self, kind, session, data):
        ack = self.c.snapshot()
        key = m.publish_input(self.d, self.p, ack["task"], kind, session, data, self.external)
        if not hasattr(self, "inputs"):
            self.inputs = {}
        self.inputs[kind] = self.d.owner / "measurements" / (key + ".json")

    def turn(self, kind):
        from scripts.ops.autonomy_control_v1 import betrieb
        from time import monotonic

        ack = self.c.snapshot()
        session = None if kind == "basis" else self.runs[-1].session(4)
        group, key = (
            ("phases", ack["head"])
            if kind == "phase"
            else ("measurements", m.origin.locator(self.p, ack["task"], kind, session))
        )
        ready = self.d.owner / group / (key + ".json")
        assert not ready.exists()
        deadline = monotonic() + 15

        class Stop:
            def is_set(self):
                assert monotonic() < deadline
                return ready.exists()

            def wait(self, delay):
                return self.is_set()

        def allowed(*scope):
            return scope == ("assessor", self.key, self.cfg["revision"])

        assert (
            betrieb.supervise_role(self.c, "assessor", self.sign("assessor"), allowed, Stop())
            == "STOPPED"
        )
        assert self.d.get(group, key)
        print("Assessor", kind)

    def measure_basis(self, slot, order, group, t):
        data = dict(order=order, group=group)
        if slot == 4:
            data.update(development=self.dev, model=self.model, target_ns=(t + 82) * 10**9)
        else:
            data.update(
                regime="early",
                actions=dict(
                    baseline=["OPEN", "TURN", "HOLD"], candidate=["OPEN", "TURN", "CLOSE", "HOLD"]
                ),
            )
        self.put_external("basis", None, data)
        self.turn("basis")

    def measure_input(self, kind, session, value):
        if kind == "decision":
            self.put_external(kind, session, value["observation"]["body"])
            self.turn(kind)
        else:
            assert kind == "protection"
            self.put_external(
                kind, session, dict(decision=value["decision"], reference=value["reference"])
            )

    def measure_marks(self, writer, t, session, config):
        root = writer.evidence_root
        self.turn("protection")
        for seq in range(2, 15):
            ts = t + 22 + 5 * (seq - 2)
            price = "100" if seq == 2 else "99"
            row = dict(
                sequence=seq,
                mark_px=float(price),
                event_ts_unix=ts,
                receive_ts_unix=ts + 1,
                mark_receive_ts_unix=ts + 1,
            )
            if seq in (2, 14):
                if seq == 14:
                    self.advance_clock(t + 83)
                folder = root.parent / "swap-public-facts" / session / str(seq)
                folder.mkdir(parents=True)
                payload = encode(
                    dict(
                        code="0",
                        data=[
                            dict(
                                instId=self.symbol, instType="SWAP", markPx=price, ts=str(ts * 1000)
                            )
                        ],
                    )
                )
                sha = sha256(payload).hexdigest()
                receipt = dict(
                    path="/api/v5/public/mark-price",
                    query=dict(instId=self.symbol, instType="SWAP"),
                    received_at_unix=ts + 1,
                    sha256=sha,
                )
                (folder / "mark.json").write_bytes(payload)
                file = folder / "receipts.json"
                file.write_bytes(encode(dict(mark=receipt)))
                row.update(
                    venue_instrument_id=self.symbol,
                    canonical_instrument_id=config["canonical_instrument_id"],
                    mark_price_endpoint=receipt["path"],
                    mark_price_field="markPx",
                    swap_public_facts=dict(
                        relative_receipt=str(file.relative_to(root.parent)),
                        decision_blocker=None,
                        source_sha256=dict(mark=sha),
                    ),
                )
            with (root / "market_data_sequence.jsonl").open("ab") as out:
                out.write(encode(row) + b"\n")
            with (root / "bridge_cycle_ledger.jsonl").open("ab") as out:
                out.write(
                    encode(
                        dict(
                            cycle_index=seq,
                            session_id=session,
                            decision_outcome="hold",
                            decision_cycle_ts_unix=ts + 1,
                            terminal_outcome_class="HOLD_NO_ACTION",
                        )
                    )
                    + b"\n"
                )
            if seq in (2, 14):
                kind = "start" if seq == 2 else "target"
                self.put_external(
                    kind,
                    session,
                    dict(
                        sequence=seq,
                        body_sha256=sha,
                        receipt=digest(receipt),
                        meaning="OKX_RETURN_TIME_MS",
                        historical_reuse=False,
                        final=True,
                        method="GET",
                        status=200,
                        authenticated=False,
                        valid_until_ns=(ts + 2) * 10**9,
                    ),
                )
                self.turn(kind)
                if seq == 2:
                    self.review()
                    self.review()
                    proofs = [
                        p
                        for p in (self.d.owner / "witnesses").glob("*.json")
                        if (proof := m.market.decode(p.read_bytes())["body"]["value"]).get("stage")
                        == "durable"
                        and proof["session"] == session
                        and proof["study"] == digest(self.p)
                    ]
                    assert len(proofs) == 1
                    self.inputs["witness"] = proofs[0]
                    self.inputs["mark"] = folder / "mark.json"

    def measure_phase(self, head):
        ack = self.c.snapshot()
        now = m.registration.time_ns()
        assert ack["head"] == head
        start = ack["task"]["window"]["start_ns"]
        values = dict(
            rule=self.p["rule"],
            regime=ack["context"]["regime"],
            instrument=self.symbol,
            from_ns=start,
            through_ns=now,
        )
        for i, k in enumerate(("phase", "stationarity_basis", "dependence_basis")):
            values[k] = dict(
                result="PASS",
                method=digest(["synthetic", k]),
                observations=[dict(event_ns=start, known_ns=now, value=i)],
            )
        self.put_external("phase", head, values)
        self.turn("phase")
