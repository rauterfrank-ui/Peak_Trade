"""Slot 1 and 2 only. Preserve original decisions, receipts and the common Paper tape."""

from decimal import Decimal
from src.evaluation.golden_vectors.contracts.primitives import ReplayTraceV1
from scripts.ops import prepare_double_play_independent_study_v1 as signals
from src.experiments import double_play_independent_study_v1 as study
from src.experiments import double_play_study_frame_v4 as frame
from src.experiments.double_play_comparison_lock_v1 import digest, sealed, read, pin, stamp
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import ContractMetadataV1
from . import messauftrag
from .entwicklungsakte import check

NS = 10**9


def contract(spec):
    result = ContractMetadataV1(
        **{
            k: v if k in ("symbol", "quote_currency", "contract_type") else Decimal(v)
            for k, v in spec.items()
        }
    )
    check(
        result.to_dict() == spec
        and result.contract_type == "linear"
        and result.quote_currency in ("USD", "USDT")
        and min(result.contract_size, result.tick_size, result.min_qty) > 0,
        "CONTRACT",
    )
    return result


def episodes(originals):
    """Join original exports by decision within each session, never by file position."""
    out = []
    for batch in originals:
        name = batch["session"]
        packets = batch["packets"]
        check(packets and all(p["session"] == name for p in packets), "SESSION")
        keys = [p["decision"] for p in packets]
        row = dict(packets=packets, group=batch["group"])
        for field in ("sources", "targets"):
            items = batch[field]
            index = {v["decision"]: v for v in items}
            check(len(keys) == len(index) == len(items) and set(keys) == set(index), "JOIN")
            row[field] = [index[k] for k in keys]
        out.append(row)
    return out


def begin(cfg, p):
    request = p["request"]
    spec = read(request, cfg["request"])
    state = study.begin(
        request,
        trusted_request=cfg["request"],
        judgment=p["judgment"],
        trace=ReplayTraceV1.model_validate(p["trace"]),
    )
    windows = [p["train"], spec["windows"]["1"], spec["windows"]["2"], p["validation"]]
    study._separate(windows)
    gap = p["embargo_ns"]
    check(
        spec["pair"]["revision"] == cfg["revision"]
        and stamp(gap)
        and all(a["end_ns"] + gap < b["start_ns"] for a, b in zip(windows, windows[1:]))
        and p["train"]["start_ns"] < spec["trained_ns"] <= p["train"]["end_ns"]
        and p["validation"]["end_ns"] < cfg["expires_ns"],
        "WINDOW",
    )
    # The approved partition inventory pins the underlying source IDs, not just labels.
    groups = p["groups"]
    check(
        digest(groups) == cfg["groups"]
        and set(groups) == {g for w in windows for g in w["groups"]},
        "GROUPS",
    )
    sources = []
    for members in groups.values():
        check(type(members) is list and members and all(pin(v) for v in members), "ORIGIN")
        sources.extend(members)
    check(len(set(sources)) == len(sources), "REUSE")
    data = p["originals"]
    check(
        sorted(x["group"] for x in data) == sorted(p["train"]["groups"])
        and all(
            digest({k: v for k, v in x.items() if k != "group"}) in groups[x["group"]] for x in data
        ),
        "ARCHIVE",
    )
    contract(p["metadata"])
    history = episodes(data)
    model = frame.training.prepare(history, spec["contract"], p["metadata"], spec["trained_ns"])[
        "body"
    ]
    check(set(model["versions"]) == {"LONG", "SHORT"} and len(model["runs"]) >= 2, "SIDES")
    check(
        all(
            study.shadow.ns(min(v["trigger"], v["book_time"])) >= p["train"]["start_ns"]
            for batch in history
            for v in batch["packets"]
        ),
        "EARLY",
    )
    return dict(state=state, runs=model["runs"], training=model["training"])


def order(state, slot, p):
    body = study._state(state, state["sha256"], slot)
    spec = body["spec"]
    pair = spec["pair"]
    w = spec["windows"][str(slot)]
    r = p["registration"]
    before = body["issued_ns"] if slot == 1 else body["completed"]["1"]["accepted_ns"]
    check(
        r["slot"] == slot
        and r["approval"] == state["sha256"]
        and r["data"] == w["data"]
        and before <= r["cutoff_ns"]
        and w["end_ns"] <= r["expires_ns"],
        "ORDER",
    )
    if slot == 2:
        check(
            r["plan"]
            == digest(
                dict(
                    schema=study.paper.VERSION,
                    terms=spec["terms"],
                    shadow=body["completed"]["1"]["result"],
                    prior=None,
                    pair=digest(pair),
                    data=w["data"],
                )
            ),
            "PREDECESSOR",
        )
    o = study.lock.issue(pair, sealed(r), trusted_pair=digest(pair), trusted_registration=digest(r))
    result = dict(order=o)
    if slot == 1:
        check(
            w["start_ns"] < p["target_ns"] - NS * messauftrag.horizon()
            and p["target_ns"] < w["end_ns"],
            "TARGET",
        )
        result["prediction"] = study.shadow.predict(
            o,
            trusted_order=o["sha256"],
            target_ns=p["target_ns"],
            expected=p["expected"],
            model=spec["model"],
        )
    return result


def select(state, order, slot, p):
    o = order["order"]
    selection = sealed(p["selection"])
    anchors = dict(order=o["sha256"], selection=selection["sha256"])
    study._check(state, state["sha256"], slot, o, selection, anchors)
    binding = study.lock.bind(
        o, selection, trusted_order=o["sha256"], trusted_selection=selection["sha256"]
    )
    _, load = study.lock.load_pair(
        o,
        binding,
        {k: study.lock.policy_bytes(k) for k in study.lock.ROLES},
        trusted_order=o["sha256"],
        trusted_binding=binding["sha256"],
    )
    return dict(selection=selection, load=load)


def pins(values):
    return {k: v["sha256"] for k, v in values.items()}


def provenance(rows, slot, packet):
    # The producer signs the join and the reviewer independently confirms the full bytes.
    initial = rows["OPEN"]["event"]["body"]["payload"]
    w = initial["request"]["body"]["windows"][str(slot)]
    selected = rows[f"SELECT{slot}"]["result"]["selection"]
    source = packet["outcome" if slot == 1 else "tape"]
    body = read(source, source["sha256"])
    expected = dict(
        session=selected["body"]["session"],
        data=w["data"],
        selection=selected["sha256"],
        original=source["sha256"],
        groups={key: initial["groups"][key] for key in w["groups"]},
    )
    check(
        packet["lineage"] == expected
        and body["session"] == expected["session"]
        and body["data"] == w["data"],
        "ORIGINAL",
    )


def finish(cfg, rows, p):
    initial = rows["OPEN"]["event"]["body"]["payload"]
    orig = rows["OPEN"]["result"]
    first = rows["SHADOW"]["result"]
    last = rows["PAPER"]["result"]
    state = last["state"]
    body = study._state(state, state["sha256"], "FREEZE")
    check(
        body["spec"] == read(initial["request"], cfg["request"])
        and digest(initial["groups"]) == cfg["groups"],
        "SOURCE",
    )
    for slot, row in (("1", first), ("2", last)):
        key = "SHADOW" if slot == "1" else "PAPER"
        provenance(rows, int(slot), rows[key]["event"]["body"]["payload"])
        done = body["completed"][slot]
        read(row["result"], done["result"])
        read(row["evidence"], done["evidence"])
    for key in ("train", "validation"):
        check(p[key] == initial[key], "PARTITION")
    check(
        p["request"]["embargo_ns"] == initial["embargo_ns"]
        and p["request"]["issued_ns"] <= study.time_ns()
        and stamp(p["packet_bytes"]),
        "EXPORT",
    )
    rule = p["rule"]
    program = dict(
        request=p["request"],
        rule=rule["sha256"],
        train=p["train"],
        validation=p["validation"],
        development=state,
    )
    paper = frame.prepare(
        program,
        episodes(initial["originals"]),
        initial["metadata"],
        last["result"],
        delay_ms=p["delay_ms"],
    )
    program["originals"] = dict(paper=paper, packet_bytes=p["packet_bytes"])

    class Rules:
        def get(self, group, key):
            check(group == "rules" and rule["sha256"] == key, "RULE")
            return rule

    receipt = messauftrag.development(program, Rules(), cfg["revision"])
    check(
        min(receipt["sides"].values()) > 0
        and orig["training"] == digest(episodes(initial["originals"])),
        "HISTORY",
    )
    return dict(program=program, receipt=receipt, authority="NONE")


def transition(series, rows, action, p):
    from .entwicklungsbetrieb import returned

    if action == "OPEN":
        return begin(series.cfg, p)
    if action == "EXPORT":
        for slot in (1, 2):
            key = "SHADOW" if slot == 1 else "PAPER"
            check(returned(series, rows, slot) == rows[key]["result"]["archive"], "ARCHIVE")
        c = rows["SIGNAL"]["result"]["body"]
        payload = rows["SHADOW"]["event"]["body"]["payload"]
        ref = payload["reference"]
        record, prediction, outcome = c["record"], c["prediction"], payload["outcome"]
        from .steuerung import receiver

        checked = signals.signals.verified_return(
            receiver / "receiver" / c["selection"]["session"],
            record,
            prediction,
            outcome,
            trusted_record=record["sha256"],
            trusted_prediction=prediction["sha256"],
            trusted_outcome=outcome["sha256"],
            reference=ref,
            trusted_reference=ref and digest(ref),
        )
        check(checked == rows["SHADOW"]["result"]["result"], "SHADOW_READBACK")
        return finish(series.cfg, rows, p)
    slot = 1 if action in ("ORDER1", "SELECT1", "SIGNAL", "SHADOW") else 2
    state = rows["OPEN" if slot == 1 else "SHADOW"]["result"]["state"]
    if action.startswith("ORDER"):
        return order(state, slot, p)
    issued = rows[f"ORDER{slot}"]["result"]
    if action.startswith("SELECT"):
        return select(state, issued, slot, p)
    bound = rows[f"SELECT{slot}"]["result"]
    if action == "SIGNAL":
        check(p["load"] == bound["load"], "LOAD")
        inputs = dict(**issued, selection=bound["selection"], observation=sealed(p))
        return study.commit_signal(
            state,
            **inputs,
            trusted_state=state["sha256"],
            anchors=pins(dict(inputs, load=p["load"])),
        )
    provenance(rows, slot, p)
    archive = returned(series, rows, slot)
    if slot == 1:
        commit = rows["SIGNAL"]["result"]
        outcome = p["outcome"]
        ref = p["reference"]
        result = signals.settle_verified(
            state,
            commit,
            outcome,
            trusted_state=state["sha256"],
            trusted_commit=commit["sha256"],
            trusted_outcome=outcome["sha256"],
            reference=ref,
            trusted_reference=ref and digest(ref),
        )
    else:
        inputs = dict(**issued, **bound, tape=p["tape"], shadow=rows["SHADOW"]["result"]["result"])
        metadata = rows["OPEN"]["event"]["body"]["payload"]["metadata"]
        result = study.accounts(
            state,
            inputs,
            trusted_state=state["sha256"],
            anchors=pins(inputs),
            contract=contract(metadata),
        )
    return dict(zip(("state", "result", "evidence"), result, strict=True), archive=archive)
