"""Two bounded public GET acquisitions for a closed 08c grid. Never run on import."""

import json
import math
import os
from pathlib import Path
import tempfile

import pandas as pd

from src.experiments import scheduled_contract_v1 as products
from scripts.ops import offline_schedule_requests_v1 as dispatch
from scripts.ops import offline_schedule_research_v1 as research
from scripts.ops import run_scheduled_offline_research_v1 as owner
from scripts.ops import scheduled_research_market_data_v1 as public

s, h, ctx = research.s, research.h, research.context
_check, _read = s._check, research._read
MIN_MS = 60_000
ORIGINS = {
    k: s.dg(
        ["okx.public.08c.v1", public.okx.OKX_API_BASE_URL, k, [public.SERIES[r][0] for r in roles]]
    )
    for k, roles in (("execution", tuple(public.SERIES)), ("reference", ("mark",)))
}


class _Limiter(public.okx.RateLimiter):
    def __init__(self, guard, *, final=False):
        super().__init__()
        self.guard = guard
        self.final = final
        self.sent = None

    def wait(self):
        self.guard()
        super().wait()
        self.guard()
        if self.final:
            budget = dispatch.wait(
                None,
                self.guard,
                lambda: h._now().value,
                channel="final",
                retry=self.sent is not None,
            )
            self.sent = h._now()
            return budget


def _grid(window):
    start, end = ctx._at(window["start"]), ctx._at(window["end"])
    product = products.slot(window["native"])
    products.verify(product, window.get("xperp"), start - s.MIN, end)
    _check(
        set(window)
        == {"native", "start", "end"}
        | ({"xperp"} if product.instrument_type == "FUTURES" else set())
        and start % s.MIN == end % s.MIN == 0
        and start < end,
        "EXTERNAL_GRID",
    )
    # OKX labels an interval by its open. 08c labels it by its decision close.
    return (start - s.MIN) // 1_000_000, end // 1_000_000


def _market(window, get, second):
    first, stop = _grid(window)
    native = window["native"]
    product = products.slot(native)
    [venue] = get(
        "venue", "/api/v5/public/instruments", dict(instType=product.instrument_type, instId=native)
    )
    products.verify(
        product, window.get("xperp"), first * 1_000_000, stop * 1_000_000, observed=venue
    )
    _check(
        venue["instId"] == native
        and venue["instType"] == product.instrument_type
        and venue["ctType"] == "linear"
        and venue["uly"] == product.index_id
        and venue.get("ctValCcy") == product.base_currency
        and venue["settleCcy"] == product.settlement_currency
        and int(venue["listTime"]) <= first,
        "EXTERNAL_VENUE",
    )
    series = {}
    # Different page sizes and separate endpoint calls for the two reference closes.
    for role, (path, _) in public.SERIES.items():
        inst = venue["uly"] if role == "index" else native
        points = {}
        cursor = stop
        while cursor > first:
            params = dict(instId=inst, limit="83" if second else "100", after=str(cursor))
            if role != "funding":
                params["bar"] = "1m"
            rows = get(role, path, params)
            _check(0 < len(rows) <= int(params["limit"]), "EXTERNAL_PAGE")
            for row in rows:
                if role == "funding":
                    _check(
                        row["instId"] == native and row["instType"] == product.instrument_type,
                        "EXTERNAL_FUNDING",
                    )
                    at = int(row["fundingTime"])
                else:
                    _check(public.okx._candle_is_final(row), "EXTERNAL_FINAL")
                    at = int(row[0])
                _check(at % MIN_MS == 0 and at < cursor and at not in points, "EXTERNAL_CURSOR")
                points[at] = row
            cursor = min(points)
        selected = {k: v for k, v in points.items() if first <= k < stop}
        if role == "funding":
            _check(first in selected, "EXTERNAL_FUNDING_ANCHOR")
        else:
            _check(set(selected) == set(range(first, stop, MIN_MS)), "EXTERNAL_GAP")
        if role == "ohlcv":
            for candle in selected.values():
                products.base_volume(venue, candle, "EXTERNAL_VOLUME")
        series[role] = selected
    # The independent reference is never populated by indexing the execution tape.
    marks = {}
    for key, close in (("start", first + MIN_MS), ("end", stop)):
        rows = get(
            "reference-" + key,
            public.SERIES["mark"][0],
            dict(instId=native, bar="1m", after=str(close), limit="3" if second else "2"),
        )
        [row] = [v for v in rows if int(v[0]) == close - MIN_MS]
        value = float(row[4])
        _check(
            public.okx._candle_is_final(row)
            and math.isfinite(value)
            and value > 0
            and value == float(series["mark"][close - MIN_MS][4]),
            "EXTERNAL_MARK",
        )
        marks[window[key]] = value
    return series, marks


def _table(window, series):
    with tempfile.TemporaryDirectory() as tmp:
        for role, points in series.items():
            (Path(tmp) / (role + "_p0000.json")).write_text(
                json.dumps(dict(code="0", data=list(points.values())))
            )
        bars, checks = owner.normalize_economic_research_bars(
            raw_dir=Path(tmp),
            start_utc=ctx._iso(ctx._at(window["start"]) - s.MIN),
            end_utc=ctx._iso(ctx._at(window["end"]) - s.MIN),
        )
    bars.index = bars.index + h.MINUTE
    _check(
        checks.passed
        and bars.index.equals(pd.date_range(window["start"], window["end"], freq="min"))
        and all(
            bars[k].map(math.isfinite).all()
            for k in (
                "open",
                "high",
                "low",
                "close",
                "volume",
                "mark_price",
                "index_price",
                "funding_rate",
            )
        ),
        "EXTERNAL_BARS",
    )
    bars["decision_time"] = bars.index
    bars["bar_interval"] = "1m"
    frame = owner.materialize_volatility_estimate_on_bars_v1(bars).bars
    frame["decision_time"] = [h._z(v) for v in frame.index]
    # The canonical volatility warmup stays unavailable, never zero or forward-filled.
    return dict(
        columns=list(frame),
        index_name=frame.index.name,
        rows=frame.astype(object).where(frame.notna(), None).to_dict("records"),
    )


def _capture(window, second, guard, archive=None):
    """Use exactly the same request sequence on immutable readback. No HTTP on replay."""
    pages = []
    limiter = _Limiter(guard, final=True)
    boundary = ctx._at(window["end"]) + s.MIN

    def get(role, endpoint, params):
        guard()
        if archive is None:
            begin = h._now()
            _check(begin.value >= boundary, "EXTERNAL_EARLY")
            limiter.sent = None
            raw, _ = public.read_page(endpoint, params, limiter)
            if limiter.sent is not None:
                begin = limiter.sent
            page = dict(
                role=role,
                endpoint=endpoint,
                params=params,
                requested=h._z(begin),
                received=h._z(h._now()),
                body=raw.decode("utf-8"),
            )
        else:
            page = archive["pages"][len(pages)]
        guard()
        body = json.loads(page["body"])
        _check(
            page["role"] == role
            and page["endpoint"] == endpoint
            and page["params"] == params
            and boundary
            <= ctx._at(page["requested"])
            <= ctx._at(page["received"])
            <= h._now().value
            and body["code"] == "0"
            and isinstance(body["data"], list)
            and body["data"],
            "EXTERNAL_RECEIPT",
        )
        pages.append(page)
        return body["data"]

    series, marks = _market(window, get, second)
    values = dict(reference=marks, execution=_table(window, series))
    guard()
    known = h._z(h._now()) if archive is None else archive["known"]
    result = dict(window=window, second=second, known=known, pages=pages, values=s.dg(values))
    _check(
        max(ctx._at(p["received"]) for p in pages) <= ctx._at(known) <= h._now().value
        and (archive is None or s.dg(archive) == s.dg(result)),
        "EXTERNAL_ARCHIVE",
    )
    return result, values


def _record(window, key, known, value):
    return dict(window=window, channel=key, origin=ORIGINS[key], known=known, value=value)


def _paths(window):
    name = s.dg(window) + ".json"
    return "okx-08c/" + name, {k: k + "/" + name for k in ORIGINS}


def _confirmed(window, original, audit, guard):
    a, one = _capture(window, False, guard, original)
    b, two = _capture(window, True, guard, audit)
    _check(
        ctx._at(a["known"]) <= ctx._at(b["pages"][0]["requested"])
        and a["values"] == b["values"]
        and one == two,
        "EXTERNAL_DISAGREEMENT",
    )
    return one


def marker(window):
    return "okx-08c/" + s.dg(window) + ".complete.json"


def check_public(paths, window, channel, record, proof, guard):
    """Check both raw acquisitions in the learner. No HTTP or producer writes here."""
    guard()
    raw, files = _paths(window)
    source, counter = (Path(path[0]) for path in paths)
    a, b = (_read(path, raw) for path in (source, counter))
    values = _confirmed(window, a, b, guard)
    records = {k: _record(window, k, a["known"], v) for k, v in values.items()}
    seals = []
    for path, archive in ((source, a), (counter, b)):
        seal = _read(path, marker(window))
        _check(
            seal
            == dict(
                original=s.dg(a), capture=s.dg(archive), records=s.dg(records), authority="NONE"
            ),
            "EXTERNAL_SEAL",
        )
        seals.append(s.dg(seal))
    _check(
        channel in files
        and s.dg(record) == s.dg(records[channel])
        and proof == dict(record=s.dg(record), known=b["known"]),
        "EXTERNAL_CHANGED",
    )
    guard()
    return s.dg(seals)


def deliver(root, binding, previous_end, *, trusted, veto, second):
    """One external publisher OR one counter-reader. Explicitly pinned to a single grid.

    The caller holds the binding independently. The learner never invokes either writer.
    """
    from scripts.ops import offline_schedule_study_v1 as study

    _check(
        type(second) is bool
        and s.pin(trusted)
        and trusted == s.dg(binding)
        and all(binding["channels"][k] == v for k, v in ORIGINS.items()),
        "EXTERNAL_MANDATE",
    )
    window = binding["days"][previous_end]
    _grid(window)
    _check(ctx._at(previous_end) < ctx._at(window["start"]), "EXTERNAL_PERIOD")
    a, b = binding["paths"]
    source, counter = Path(a[0]), Path(b[0])
    destination = counter if second else source

    def guard():
        h.attribution._offline()
        _check(
            veto() is False
            and os.environ.get("PEAK_TRADE_PAPER_ONLY") != "1"
            and not os.path.lexists(root / "PAUSE")
            and not os.path.lexists(root / "source/PAUSE")
            and not os.path.lexists(root / "witness/PAUSE")
            and study._roots(root, source, counter) == [a, b]
            and s.dg(binding) == trusted,
            "EXTERNAL_STOP",
        )

    def save(name, body):
        guard()
        s.publish_v1(h._safe(destination, name), body)
        _check(s.dg(_read(destination, name)) == s.dg(body), "EXTERNAL_WRITE")
        guard()

    guard()
    if h._now().value < ctx._at(window["end"]) + s.MIN:
        return "WAIT_CLOSE"
    raw, files = _paths(window)
    if second and not all(h._safe(source, path).exists() for path in files.values()):
        _check(not h._safe(counter, raw).exists(), "EXTERNAL_ORIGINAL_LOST")
        return "WAIT_SOURCE"
    if second and not h._safe(source, marker(window)).exists():
        _check(not h._safe(counter, raw).exists(), "EXTERNAL_ORIGINAL_LOST")
        return "WAIT_SOURCE"
    saved = h._safe(destination, raw)
    complete = marker(window)
    done = h._safe(destination, complete).exists()
    if done:
        _check(
            saved.exists() and all(h._safe(destination, f).exists() for f in files.values()),
            "EXTERNAL_LOST",
        )
    if not saved.exists():
        _check(
            not any(
                h._safe(destination, f).exists() or (not second and h._safe(counter, f).exists())
                for f in files.values()
            ),
            "EXTERNAL_ORPHAN",
        )
        fresh, _ = _capture(window, second, guard)
        save(raw, fresh)
    actual = _read(destination, raw)
    original = _read(source, raw)
    if second:
        values = _confirmed(window, original, actual, guard)
    else:
        _, values = _capture(window, False, guard, original)
    records = {k: _record(window, k, original["known"], v) for k, v in values.items()}
    if second:
        _check(
            _read(source, marker(window))
            == dict(
                original=s.dg(original),
                capture=s.dg(original),
                records=s.dg(records),
                authority="NONE",
            )
            and all(s.dg(_read(source, files[k])) == s.dg(row) for k, row in records.items()),
            "EXTERNAL_ORIGINAL_CHANGED",
        )
    for k, row in records.items():
        save(files[k], dict(record=s.dg(row), known=actual["known"]) if second else row)
    save(
        complete,
        dict(
            original=s.dg(original), capture=s.dg(actual), records=s.dg(records), authority="NONE"
        ),
    )
    return "CORROBORATED" if second else "PUBLISHED"


def requested(root, *, trusted, veto, second):
    """External poll of observation requests for a previously pinned supply manifest."""
    from scripts.ops import offline_schedule_study_v1 as study

    h.attribution._offline()
    study.custody.signals._layout(root)
    manifest = _read(root, "source/manifest.json")
    _check(
        s.pin(trusted)
        and s.dg(manifest) == trusted
        and manifest["authority"] == "NONE"
        and manifest["schema"] == "s4_slot3_supply.v1"
        and manifest["origin"] == study.custody._identity(root / "source"),
        "EXTERNAL_MANIFEST",
    )
    binding = manifest["study"]
    answers = {}
    folder = h._safe(root, "source/context")
    if not folder.exists():
        return answers
    for case in sorted(folder.iterdir()):
        _check(s.pin(case.name) and case.resolve() == case, "EXTERNAL_CASE")
        name = case.name + "/observation/request.json"
        if not h._safe(folder, name).exists():
            continue
        q = _read(folder, name)
        lock = q["parent"]
        lease = s.read(lock, lock["sha256"])
        parent = lease["parent"]
        previous = parent["previous_end"]
        d = lease["design"]
        window = binding["days"][previous]
        design = s.sealed(d)
        initial = dict(request=case.name, stage="design", parent=parent, authority="NONE")
        packet = dict(request=s.dg(initial), packet=design, bars=None)
        paired = dict(request=s.dg(initial), response=s.dg(packet))
        _check(
            q == dict(request=case.name, stage="observation", parent=lock, authority="NONE")
            and all(d[k] == v for k, v in window.items())
            and all(d[k] == v for k, v in ORIGINS.items())
            and lease["issued"] <= h._now().value
            and lock == ctx._freeze(parent, design, design["sha256"], lease["issued"])
            and _read(case, "design/request.json") == initial
            and _read(case, "design/response.json") == packet
            and _read(case, "design/accepted.json")
            == paired
            == _read(root, "witness/context/" + case.name + "/design.json")
            and _read(case, "design/origins.json")["binding"] == s.dg(binding),
            "EXTERNAL_REQUEST",
        )
        answers[case.name] = deliver(
            root, binding, previous, trusted=s.dg(binding), veto=veto, second=second
        )
    return answers
