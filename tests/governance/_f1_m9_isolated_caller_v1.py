"""Ephemeral caller for isolated F1/M9 integration tests only."""

import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import gettempdir
from unittest.mock import patch

import pytest
from nacl.signing import SigningKey

from src.governance import f1_m9_scoped_owner_apply_authority_v1 as owner


@contextmanager
def isolated_caller(tmp_path):
    root = tmp_path.resolve(strict=True)
    checkout = Path(owner.__file__).resolve().parents[2]
    temp = Path(gettempdir()).resolve()
    if (
        root == temp
        or not root.is_relative_to(temp)
        or root.is_relative_to(checkout)
        or checkout.is_relative_to(root)
    ):
        raise ValueError("Isolated workspace required")
    key = SigningKey.generate()

    def respond(message):
        body = json.loads(message)
        fields = ["apply", "revocation"]
        if body["purpose"] == "peaktrade.f1_m9.initialize_ledgers.v1":
            fields.extend(["threshold", "threshold_revocation"])
        elif body["purpose"] != "peaktrade.f1_m9.authorized_productive_apply.v1":
            raise ValueError("Unexpected signing purpose")
        for field in fields:
            Path(body[field]).resolve().relative_to(root)
        return key.sign(message).signature

    with patch.object(owner, "_CALLER_VERIFY_KEY", bytes(key.verify_key)):
        with owner.f1_m9_caller_v1(respond):
            yield


@pytest.fixture
def signed_f1_m9(tmp_path):
    with isolated_caller(tmp_path):
        yield
