"""Reproduce the old offline fill scenarios only in explicitly marked comparisons."""

from contextlib import contextmanager
import hashlib
from pathlib import Path
from unittest.mock import patch


@contextmanager
def historical_slot_scenario():
    """Keep the original booking, restart and reversal assertions for the sealed fixture."""
    from src.ops.full_core_live_path_composition_root_v1 import (
        current_productive_numeric_entry_admission_v1 as admission,
    )
    from trading.master_v2 import integrated_offline_trading_logic_replay_v1 as replay

    from src.ops.slot_entry_review_v1 import _offline

    assert _offline.get() is None
    assert hashlib.sha256(Path(replay.__file__).read_bytes()).hexdigest() == (
        "16428288516bcff6395cd542a9cf33770080f543d3d224d83e82efaef5fb131c"
    )
    current_check = admission.restrict_slot_scenario_entry_v1

    def historical_input(inp):
        bound, reasons = current_check(inp)
        if reasons:
            assert "SURVIVAL_GROSS_EDGE_SOURCE_MISSING" in reasons
            assert bound.trading_gate == admission.TradingGate.EXIT_ONLY
            assert bound.input_digest != inp.input_digest
        else:
            assert bound is inp
        return inp, ()

    with patch.object(admission, "restrict_slot_scenario_entry_v1", historical_input):
        yield
