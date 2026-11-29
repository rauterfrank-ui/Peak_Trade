from copy import deepcopy

import pytest

from src.evaluation.golden_vectors.integration.ada_window_receipt_v1 import (
    CONTROL,
    MARKET,
    DURATION_NS,
    attest_ada_window_v1,
)
from src.experiments.canonical_meta_learning_v1 import (
    ADA_EXECUTION_STUDY,
    ADA_REPLICATION,
    select_ada_offline_study_v1,
)

START = 1796022000000000000000
END = START + DURATION_NS
SOURCE = {
    "class": CONTROL,
    "core_revision": "a" * 40,
    "replay_sha256": "b" * 64,
    "vergleich_sha256": "c" * 64,
}


def select(receipt=None, **kwargs):
    inputs = dict(
        agenda=[ADA_EXECUTION_STUDY, ADA_REPLICATION],
        decision_ns=END + 10,
        next_start_ns=END + 1000,
        source_class=CONTROL,
    )
    return select_ada_offline_study_v1(receipt=receipt, **(inputs | kwargs))


def test_open_reason_is_prioritization_neutral_and_cannot_carry_pnl(tmp_path):
    result = dict(start_ns=START, ende_ns=END, status="offen", grund="Funding fehlt")
    receipt = attest_ada_window_v1(tmp_path, result, SOURCE, END + 10)
    assert receipt == attest_ada_window_v1(tmp_path, result, SOURCE, END + 20)
    assert select(receipt)["ordered_candidates"] == select()["ordered_candidates"]
    assert select(receipt)["economic_proposal"] is None
    assert select(receipt)["observed_double_play_minus_long_usdt"] is None
    with pytest.raises(ValueError, match="ONLY_REPORT_REASON"):
        attest_ada_window_v1(
            tmp_path, dict(result, differenz_double_play_minus_long_usdt="0"), SOURCE, END + 20
        )
    for changed in (
        {"source_class": MARKET},
        {"decision_ns": END + 9},
        {"next_start_ns": END + 10},
    ):
        with pytest.raises(ValueError):
            select(receipt, **changed)
    altered = deepcopy(receipt)
    altered["body"]["measurement"]["grund"] = "Anderer Befund"
    with pytest.raises(ValueError, match="RECEIPT_MISMATCH"):
        select(altered)


def test_measured_zero_with_open_reversal_is_a_comparison(tmp_path):
    arm = dict(
        anfang_usdt="100",
        ende_usdt="100",
        netto_usdt="0",
        funding_usdt="0",
        gebuehren_usdt="0",
        offen_am_anfang="0",
        offen_am_ende="0",
        realisiert_im_fenster="0",
        fills_im_fenster=0,
        seite="long",
        kontrakte="1",
    )
    result = dict(
        start_ns=START,
        ende_ns=END,
        status="ausgewertet",
        instrument="ADA-USDT-SWAP",
        umkehr_offen=True,
        gebuehr_basispunkte=5,
        funding=[],
        schlussmarkalter_ns=10**6,
        schlussmark={"exchange_ms": END // 10**6 - 1, "receive_ns": END - 1},
        ausgangsbeleg_sha256="f" * 64,
        verlaeufe={"Double Play": arm, "Durchgehend Long": arm},
        differenz_double_play_minus_long_usdt="0",
    )
    channels = ("mark", "buch", "funding", "fundinghistorie", "markminuten", "kerzen", "kontrakt")
    source = dict(
        SOURCE,
        checkpoint_sha256="d" * 64,
        buchungen_sha256="d" * 64,
        recorder_abschluss_sha256="d" * 64,
        marktdaten_sha256={f"segment-test/{k}.jsonl": "e" * 64 for k in channels},
    )
    receipt = attest_ada_window_v1(tmp_path, result, source, END + 1)
    assert select(receipt)["selected"]["research_path"] == ADA_REPLICATION
    assert (
        select(receipt, agenda=[ADA_EXECUTION_STUDY])["selected"]
        == select(agenda=[ADA_EXECUTION_STUDY])["selected"]
    )
    result["differenz_double_play_minus_long_usdt"] = "1"
    with pytest.raises(ValueError, match="ADA_PAIR_DIRECTION"):
        attest_ada_window_v1(tmp_path, result, source, END + 1)
