"""Independent, append-only checkpoints for a single offline 08c custody line."""

from dataclasses import dataclass, replace
from pathlib import Path

from scripts.ops import offline_schedule_failure_custody_v1 as custody

s, check = custody.s, custody.check
VERSION = "s4.schedule.failure.checkpoints.v1"


@dataclass(frozen=True)
class CheckpointStore:
    """Keep trusted outside the three stores. No implicit enrollment on read or repair."""

    root: Path
    trusted: str

    @classmethod
    def initialize(cls, root, sequence, witness, lineage, *, guard):
        """Bind three separate empty private roots. Start with zero observations."""
        guard()
        policy = custody._policy(witness, sequence, lineage, root)
        check(
            all(not any(path.iterdir()) for path in (root, sequence, witness)),
            "CHECKPOINT_NONEMPTY",
        )
        anchor = s.dg(policy)
        initial = dict(schema=VERSION, authority="NONE", policy=policy, minimum=[0, anchor])
        result = cls(root, s.dg(initial))
        guard()
        s.publish_v1(root / "origin.json", initial)
        check(custody._file(root / "origin.json") == initial, "CHECKPOINT_ORIGIN")
        guard()
        s.publish_v1(witness / "policy.json", policy)
        check(result.open(guard=guard).checkpoint() == (0, anchor), "CHECKPOINT_START")
        return result

    def _origin(self):
        custody.storage.signals._layout(self.root)
        identity = custody.storage._identity(str(self.root))
        original = custody._file(self.root / "origin.json")
        check(
            s.pin(self.trusted)
            and s.dg(original) == self.trusted
            and original["schema"] == VERSION
            and original["authority"] == "NONE"
            and original["policy"]["checkpoints"] == identity
            and original["minimum"] == [0, s.dg(original["policy"])],
            "CHECKPOINT_ORIGIN",
        )
        return original["policy"]

    def open(self, *, guard, recover=False):
        """Read-only by default. Recovery may finish only a precommitted exact packet."""
        guard()
        policy = self._origin()
        owner = custody.FailureCustody(
            Path(policy["root"][0]), s.dg(policy), guard, checkpoints=self
        )
        if recover:
            with owner._locked(write=True, repair=True):
                pass
        floor = owner.checkpoint()
        return replace(owner, minimum=floor)

    def _write(self, name, data, owner):
        owner.guard()
        check(self._origin() == owner._policy(), "CHECKPOINT_BINDING")
        owner.guard()
        path = self.root / name
        s.publish_v1(path, data)
        check(custody._file(path) == data, "CHECKPOINT_READBACK")
        owner.guard()

    def check_packet(self, i, packet):
        # A self-consistent checkpoint list is insufficient. Verify each binding
        # while the witness reads its original packets, including intermediate ones.
        step = custody._file(self.root / f"{i + 1}.prepare")
        check(
            step["original"] == s.dg(packet["original"])
            and step["tip"] == s.dg(packet)
            and step["previous"] == packet["previous"],
            "CHECKPOINT_PACKET",
        )

    def prepare(self, owner, i, packet):
        data = dict(
            origin=self.trusted,
            authority="NONE",
            index=i + 1,
            previous=packet["previous"],
            original=s.dg(packet["original"]),
            tip=s.dg(packet),
        )
        self._write(f"{i + 1}.prepare", data, owner)
        return data

    def confirm(self, owner, data):
        n = data["index"]
        check(owner._tip(n) == data["tip"], "CHECKPOINT_TIP")
        self._write(
            f"{n}.confirmed",
            dict(prepare=s.dg(data), minimum=[n, data["tip"]], authority="NONE"),
            owner,
        )

    def verify(self, owner, policy, count, *, repair):
        """Called inside the corresponding witness directory lock, also on warm reads."""
        check(self._origin() == policy, "CHECKPOINT_BINDING")
        files = {p.name for p in self.root.iterdir()} - {"origin.json"}
        done, partial = divmod(len(files), 2)
        expected = {
            f"{n}.{suffix}" for n in range(1, done + 1) for suffix in ("prepare", "confirmed")
        }
        if partial:
            expected.add(f"{done + 1}.prepare")
        check(files == expected, "CHECKPOINT_GAP")
        check(count == done or (partial and count == done + 1), "CHECKPOINT_ROLLBACK")
        tip = owner.anchor
        for n in range(1, done + partial + 1):
            owner.guard()
            step = custody._file(self.root / f"{n}.prepare")
            check(
                set(step) == {"origin", "authority", "index", "previous", "original", "tip"}
                and step["origin"] == self.trusted
                and step["authority"] == "NONE"
                and type(step["index"]) is int
                and step["index"] == n
                and step["previous"] == tip
                and s.pin(step["tip"])
                and s.pin(step["original"]),
                "CHECKPOINT_CHAIN",
            )
            if n <= done:
                check(
                    custody._file(self.root / f"{n}.confirmed")
                    == dict(prepare=s.dg(step), minimum=[n, step["tip"]], authority="NONE"),
                    "CHECKPOINT_CONFIRMATION",
                )
                tip = step["tip"]
        check(owner._tip(done) == tip, "CHECKPOINT_ROLLBACK")
        if not partial:
            return
        check(repair, "CHECKPOINT_PENDING")
        # A missing independent entry is never regenerated from the witness.
        # Only the earlier intention fixes which already verified packet can be finished.
        owner._inventory(done)
        packet = owner._packet(policy, done, step["original"])
        check(s.dg(packet) == step["tip"], "CHECKPOINT_CONFLICT")
        if count == done:
            owner._publish(done, packet)
        else:
            check(owner._record(done) == packet, "CHECKPOINT_CONFLICT")
        self.confirm(owner, step)
