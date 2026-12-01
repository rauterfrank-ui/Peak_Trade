"""Compare Double Play at its decision input using the archived UP measurement.

Rows retain capture order and contain venue event ms, mark price, source digest
and finalized candle-window index. A null index means the archived Paper replay
had no admissible input for that row. The fixture contains no decision outputs.
"""

from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

from scripts.ops.paper_replay_double_play_v1 import PaperReplayDoublePlay


def _advance(mechanics, row, windows):
    event_ms, price, source_digest, window = row
    fact = SimpleNamespace(
        mark_px=price,
        timestamps=SimpleNamespace(venue_event_time_ms=event_ms),
        provenance=SimpleNamespace(raw_payload_digest=source_digest),
    )
    return mechanics.advance(fact, windows[window])


def _switches(mechanics, rows, first_number, windows):
    switches = []
    for number, row in enumerate(rows, first_number):
        if row[3] is None:
            continue
        decision = _advance(mechanics, row, windows)
        if decision["switch_condition_met"]:
            assert (decision["state_pre"], decision["state_post"]) == ("bear", "bull")
            switches.append((number, row[0]))
    return switches


def test_up_rest_switch_occurs_8209_venue_milliseconds_after_paper():
    fixture = Path(__file__).parents[1] / "fixtures" / "up_paper_rest_marks_20261123.json"
    capture = json.loads(fixture.read_bytes())
    windows = [SimpleNamespace(**window) for window in capture["windows"]]
    paper, rest = capture["paper"], capture["rest"]
    assert (len(paper), len(rest)) == (448, 26)
    mechanics = PaperReplayDoublePlay(
        SimpleNamespace(
            universe_id=capture["universe_id"], selection=SimpleNamespace(**capture["selection"])
        )
    )
    assert all(row[3] is None for row in paper[:59])
    for row in paper[59:61]:
        assert _advance(mechanics, row, windows) is None
    assert (mechanics.regime, mechanics.reference) == ("bear", 0.24153)

    # REST #1 predates the shared initialized state at Paper #61.
    assert rest[0][0] < mechanics.last_event == paper[60][0] < rest[1][0]
    rest_mechanics = deepcopy(mechanics)
    (paper_switch,) = _switches(mechanics, paper[61:], 62, windows)
    (rest_switch,) = _switches(rest_mechanics, rest[1:], 2, windows)
    assert paper_switch == (204, 1795434511590)
    assert rest_switch == (15, 1795434519799)
    assert rest_switch[1] - paper_switch[1] == 8209
