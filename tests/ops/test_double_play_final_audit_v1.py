"""Step 39. Adversarial checks on an isolated decision and registration."""

from pathlib import Path
import pytest
from src.experiments.double_play_final_audit_v1 import case_row, examples, master
from src.experiments.double_play_regime_v1 import digest, sealed
from scripts.ops.prepare_double_play_final_audit_v1 import prepare


def fixture():
    c = dict(
        decision="d",
        status="WIN",
        reason="ISOLATED_WINDOW_ONLY",
        actions={"original": "TURN"},
        reached=False,
        observed=1,
        fill=2,
        known=3,
        delta="2",
        turn_minus_close="-2",
        choice="CLOSE",
    )
    p = dict(
        candidate_minus_baseline="2", actual=dict(mark="-1", fees="-1", execution="0", funding="0")
    )
    event = sealed(dict(status="REJECTED_DUPLICATE_WITHOUT_RETEST"))
    meta = dict(
        status="RETEST_CLOSED",
        automatic_retest=False,
        market_count_change=0,
        forecast_update=None,
        parent=event["sha256"],
    )
    return c, p, event, meta


def check(c, p, event, meta):
    gap = sealed(dict(case=digest(c), decision="d", paper=p))
    packet = sealed(
        dict(
            original="o",
            decision="d",
            gvef_source=digest(c),
            B=dict(event=event, assessment=sealed(meta)),
        )
    )
    t = dict(
        source=packet["sha256"],
        gvef_case=digest(c),
        decision="d",
        original="o",
        status=c["status"],
        actions=c["actions"],
        reached=False,
        A=None,
        B=dict(search=event, meta=sealed(meta), selection_changed=False, opportunity_effect=None),
        C={},
        readers={},
    )
    return case_row("s", c, gap, packet, t, dict(session="s", closing_decision="d"))


def test_separate_window_and_rejection():
    v = check(*fixture())
    assert (
        v["status"] == "WIN"
        and not v["reached"]
        and v["B"]["meta"]["body"]["status"] == "RETEST_CLOSED"
    )
    with pytest.raises(ValueError, match="EXAMPLE"):
        examples([v])


@pytest.mark.parametrize(
    "reason,change",
    [
        ("SWAPPED", lambda c, p, e, m: c.update(decision="other")),
        ("DELTA", lambda c, p, e, m: p.update(candidate_minus_baseline="1")),
        ("BRIDGE", lambda c, p, e, m: c.update(known=2)),
        ("BRIDGE", lambda c, p, e, m: p["actual"].update(fees="0")),
        ("BRIDGE", lambda c, p, e, m: c.update(status="LOSS")),
        ("META", lambda c, p, e, m: m.update(parent="other")),
        ("REFUSAL", lambda c, p, e, m: m.update(automatic_retest=True)),
        ("REFUSAL", lambda c, p, e, m: m.update(market_count_change=1)),
        ("REFUSAL", lambda c, p, e, m: m.update(forecast_update="yes")),
    ],
)
def test_even_resealed(reason, change):
    fields = fixture()
    change(*fields)
    with pytest.raises(ValueError, match=reason):
        check(*fields)


def test_wrong_or_incomplete_register():
    line = "| 1 | SL00 | `TEST=true` | [01](Stufenplan.md#n01) |"
    with pytest.raises(ValueError, match="MASTER"):
        master([line], ["TEST=false"], {})
    with pytest.raises(ValueError, match="REGISTER"):
        master([line], ["TEST=true"], {"01": ("owner", "result", "control")})


def test_replaced_inputs(tmp_path: Path):
    for name in (
        "Register.md",
        "Stufenplan.md",
        "Schritte-00-01-Schreibwege.md",
        "Pruefbericht.md",
        "blueprint",
    ):
        (tmp_path / name).write_text("wrong")
    with pytest.raises(ValueError, match="SOURCE"):
        prepare(tmp_path, tmp_path, tmp_path / "blueprint")
