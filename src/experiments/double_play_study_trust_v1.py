"""Authenticated research documents. Verification uses externally supplied public keys.
No enrollment, key generation, policy issuance or access to a production credential.
"""

import json
from hashlib import sha256
from functools import lru_cache
from src.ops.filegate_recovery_authority_v1 import _verify
from src.experiments.double_play_comparison_lock_v1 import digest, read, pin, stamp
from src.experiments.double_play_study_review_v1 import Directory
from src.experiments.double_play_study_sources_v1 import raw

ROLE = {
    "orders": "mandate",
    "programs": "mandate",
    "drafts": "mandate",
    "offers": "mandate",
    "withdrawals": "mandate",
    "paper_trials": "mandate",
    "rules": "mandate",
    "guarantees": "issuer",
    "coverage": "assessor",
    "checkpoints": "assessor",
    "status": "issuer",
    "phases": "assessor",
    "measurements": "assessor",
    "events": "reviewer",
    "witnesses": "reviewer",
    "reviews": "reviewer",
    "inbox": "producer",
    "frames": "producer",
    "originals": "producer",
    "producer_health": "producer",
    "reviewer_health": "reviewer",
}
DOMAIN = "double_play_paper5_document.v1"


def check(ok, code):
    if not ok:
        raise ValueError("STUDY_TRUST_" + code)


@lru_cache(maxsize=256)
def _verified_archive(data, public_key):
    """Reuse only signature verification of byte-identical archival envelopes."""
    from .double_play_study_market_v2 import decode

    _verify(decode(data), public_key)


class VerifiedDirectory(Directory):
    """External anchors must come from the research owner, never from the study inbox.
    checkpoint(study) reads the independently retained latest status digest.
    """

    def __init__(self, owner, receiver, inbox, *, keys, checkpoint):
        super().__init__(owner, receiver, inbox)
        check(
            set(keys) == set(ROLE.values())
            and all(pin(k) for k in keys.values())
            and len(set(keys.values())) == len(keys)
            and callable(checkpoint),
            "ROLES",
        )
        self.keys = dict(keys)
        self.identity = digest(self.keys)
        self.checkpoint = checkpoint
        self._checked_program = None

    def unwrap(self, group, key, packet):
        check(digest(self.keys) == self.identity and group in ROLE and pin(key), "ADDRESS")
        return self._value(group, key, _verify(packet, self.keys[ROLE[group]]))

    def _value(self, group, key, signed):
        check(
            set(signed) == {"domain", "group", "key", "value", "trust"}
            and signed["domain"] == DOMAIN
            and signed["trust"] == self.identity
            and signed["group"] == group
            and signed["key"] == key,
            "SCOPE",
        )
        return signed["value"]

    def wrap(self, group, key, value, sign):
        body = dict(domain=DOMAIN, group=group, key=key, trust=self.identity, value=value)
        packet = sign(body)
        check(self.unwrap(group, key, packet) == value, "SIGNER")
        return packet

    def get(self, group, key, optional=False, *, max_bytes=None):
        check(group in ROLE and pin(key), "ADDRESS")
        folder = self.inbox if group == "inbox" else self.owner / group
        file = folder / (key + ".json")
        if optional and not file.exists():
            return None
        from src.experiments.double_play_study_market_v2 import decode
        from src.experiments.double_play_comparison_lock_v1 import encode

        if max_bytes is not None:
            check(file.stat().st_size <= max_bytes, "ORIGINAL_PACKET_BYTES")
        data = raw(file)
        if max_bytes is not None:
            check(len(data) <= max_bytes, "ORIGINAL_PACKET_BYTES")
        packet = decode(data)
        if group in ("originals", "measurements"):
            check(data == encode(packet), "ORIGINAL_ENCODING")
        if (
            group in ("originals", "measurements", "frames", "events", "witnesses")
            and len(data) <= 32768
        ):
            # Reopen, parse and check the address and trust scope on every read.
            # No grant, status, mutable decoded object or failed check is cached.
            check(digest(self.keys) == self.identity, "ADDRESS")
            _verified_archive(data, self.keys[ROLE[group]])
            return self._value(group, key, packet["body"])
        return self.unwrap(group, key, packet)

    def feed(self, task, context):
        return self.get("inbox", task["head"], optional=True)

    def _check_program(self, p, study):
        """Reopen the signed original every time. Remember only one verified identity.

        A match binds the entire envelope, including its signature, to this
        study and mandate key. Never reuse status, terms or a mutable object.
        """
        check(pin(study) and digest(self.keys) == self.identity, "ADDRESS")
        packet = raw(self.owner / "programs" / (study + ".json"))
        marker = (
            DOMAIN,
            self.identity,
            self.keys[ROLE["programs"]],
            study,
            sha256(packet).digest(),
        )
        if self._checked_program != marker:
            program = self.unwrap("programs", study, json.loads(packet))
            check(read(program, study) == p, "PROGRAM")
            self._checked_program = marker
        # The caller or a checkpoint callback may have changed the in-memory program.
        check(digest(p) == study, "PROGRAM")

    def verify_coverage(self, p, rule, terms, now, *, study=None):
        if study is None:
            study = digest(p)
        check(pin(study), "ADDRESS")
        ref = rule["guarantee"]
        proof = self.get("coverage", ref)
        status = self.get("status", study)
        check(
            p["producer"] == digest(self.keys["producer"])
            and p["reviewer"] == digest(self.keys["reviewer"])
            and terms["issuer"] == digest(self.keys["issuer"]),
            "IDENTITY",
        )
        # A price band, historical peak or an unsigned declaration is insufficient.
        document = terms["document"]
        check(
            pin(document)
            and sha256(raw(self.owner / "contracts" / document)).hexdigest() == document,
            "DOCUMENT",
        )
        check(
            proof["document"] == document
            and proof["terms"] == ref
            and proof["contract"] == rule["contract"]
            and proof["decision"] == "BINDING"
            and proof["funding"] == "ALL_SETTLEMENTS"
            and proof["execution"] == "BOTH_ARMS_INCLUDING_TERMINAL_AND_UNFILLED"
            and proof["limits"] == terms["coverage"]
            and digest(proof["limits"]) == digest(terms["coverage"])
            and stamp(proof["verified_ns"])
            and proof["verified_ns"] <= rule["known_ns"]
            and stamp(proof["through_ns"])
            and proof["through_ns"] >= rule["through_ns"],
            "COVERAGE",
        )
        check(
            digest(status) == self.checkpoint(study)
            and status["study"] == study
            and status["terms"] == ref
            and status["document"] == document
            and status["state"] == "ACTIVE"
            and stamp(status["known_ns"])
            and stamp(status["expires_ns"])
            and rule["known_ns"] <= status["known_ns"] <= now < status["expires_ns"],
            "REVOCATION",
        )
        self._check_program(p, study)
        return dict(coverage=digest(proof), document=document, status=digest(status))
