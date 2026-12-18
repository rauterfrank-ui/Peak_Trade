"""I40. Prospective, independent REOPEN measurement on one registered I12 Paper 5 session."""

from bisect import bisect_right
from decimal import Context, Decimal as D, localcontext
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path

from src.experiments import double_play_independent_study_v1 as study
from src.experiments import double_play_test_recovery_v1 as review
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, read, sealed, stamp
from src.experiments.double_play_shadow_signal_v1 import NS, ns, number

VERSION = "double_play_independent_effect.i40.v1"
PARENTS = {"order", "selection", "load", "shadow", "prior"}
LIMITS = dict(**study.LIMITS, independent_improvement=None, order_effect="NONE", trainable=False)


def require(ok, reason):
    if not ok:
        raise ValueError("I40_" + reason)


def _context(state, inputs, *, trusted_state, anchors, registrations, source, link, link_pin):
    """Match both namespaces. The registered experiment and the loaded policy have different IDs."""
    require(set(inputs) == set(anchors) == PARENTS, "PARENTS")
    b, selection = study._check(
        state, trusted_state, 5, inputs["order"], inputs["selection"], anchors
    )
    # I03 also records a scheduled run never delivered locally. A manual run cannot replace it.
    require(study.paper.series(selection["session"]) != "49845966406", "OLD_RUN")
    require(set(b["completed"]) == {"1", "2", "4"} and set(registrations) == {"4", "5"}, "STAGE")
    native = {k: read(inputs[k], anchors[k]) for k in PARENTS}
    load = native["load"]
    study._independent(b, 5, trusted_state, anchors["selection"], load["loaded_ns"], link, link_pin)
    snapshot = source()
    require(digest(snapshot) == b["source"], "SOURCE")
    orders = {
        k: study.registration._load(
            lambda: snapshot, registrations[k], b["orders"][k], b["frozen_ns"]
        )
        for k in ("4", "5")
    }
    order = orders["5"]
    request = order["request"]
    require(
        request["question"] == study.registration.REOPEN
        and request["slot"] == 5
        and request["contract"] == b["spec"]["contract"]
        and request["development"] == anchors["prior"] == b["completed"]["2"]["result"]
        and anchors["shadow"] == b["completed"]["4"]["result"]
        and native["shadow"]["model"] == b["spec"]["model"]
        and b["frozen_ns"] < b["independent"]["4"]["start_ns"]
        and request["windows"]["independent"] == b["independent"]["5"],
        "REGISTRATION",
    )
    receipt = link["body"]["receipt"]
    registered = read(receipt, receipt["sha256"])
    evidence = registered["evidence"]
    rebuilt = study.registration._receipt(
        order, b["orders"]["5"], evidence, registered["loaded_ns"]
    )
    require(
        digest(rebuilt) == receipt["sha256"]
        and all(
            selection[k] == evidence[k] for k in evidence if k not in ("contract", "order", "group")
        )
        and registered["loaded_ns"] <= load["loaded_ns"] <= study.time_ns(),
        "LINK",
    )
    binding = study.lock.bind(
        inputs["order"],
        inputs["selection"],
        trusted_order=anchors["order"],
        trusted_selection=anchors["selection"],
    )
    pair = b["spec"]["pair"]
    views = {}
    for key, arm in pair["arms"].items():
        policy = order["arms"][key]["parameters"]["policy"]
        require(policy.encode() == study.lock.policy_bytes(key), "POLICY")
        views[key] = encode(dict(policy=json.loads(policy), experiment=arm["experiment"]))
    require(
        stamp(load["loaded_ns"])
        and stamp(registered["loaded_ns"])
        and load
        == dict(
            order=anchors["order"],
            binding=binding["sha256"],
            session=selection["session"],
            loaded_ns=load["loaded_ns"],
            candidate=pair["arms"]["candidate"]["experiment"],
            expires_ns=native["order"]["registration"]["expires_ns"],
            compatibility=pair["compatibility"],
            engine=study.lock.engine(),
            loaded={k: sha256(v).hexdigest() for k, v in views.items()},
            selection=anchors["selection"],
            authority="NONE",
        ),
        "LOAD",
    )
    return b, request, views


def _fresh_sources(parents, events):
    # A new group digest cannot make a known development quote independent.
    development = parents["prior"]["body"]["arms"]["baseline"]["events"]
    used = {row["source"] for row in development}
    for event in events:
        key = event["source"]
        require(pin(key) and key not in used, "SOURCE_REUSE")
        used.add(key)


def _freeze(context, inputs, anchors, prefix, at, link_pin):
    b, request, views = context
    require(type(prefix) is list and prefix and prefix[-1]["kind"] == "EXIT", "PREFIX")
    last = prefix[-1]
    load = inputs["load"]
    deadline = b["test_terms"]["funding_due"]
    previous = load["body"]["loaded_ns"]
    _fresh_sources(inputs, prefix)
    for row in prefix:
        require(previous <= ns(row["known"]) <= at and ns(row["known"]) < ns(row["at"]), "TIMELINE")
        if row["funding"] is not None:
            require(ns(row["funding"]["known"]) <= ns(row["known"]), "FUNDING")
            deadline = row["funding"]["next"]
        previous = ns(row["at"])
    require(
        stamp(at)
        and ns(last["book_time"]) <= ns(last["known"])
        and at < ns(last["at"]) < b["independent"]["5"]["end_ns"],
        "LATE",
    )
    f = last["forecast"]
    if f is not None:
        require(
            request["windows"]["train"]["start_ns"]
            <= ns(f["training_known_at"])
            <= b["spec"]["trained_ns"]
            and ns(f["frozen_at"]) <= at,
            "TRAINING",
        )
    choices = study.paper.choices(
        last, views, load, anchors["load"], inputs["order"]["body"]["registration"], deadline
    )
    return sealed(
        dict(
            schema=VERSION,
            reader=sha256(Path(__file__).read_bytes()).hexdigest(),
            study=digest(b),
            link=link_pin,
            parents=dict(anchors),
            prefix=digest(prefix),
            model=b["spec"]["model"],
            decision=last["decision"],
            captured_ns=at,
            forecast=digest(f),
            choices=choices,
            **LIMITS,
        )
    )


def capture(state, parents, prefix, *, trusted_prefix, **binding):
    """Capture only the known prefix at an exit, before its fill. Keep the receipt externally."""
    with localcontext(Context()):
        context = _context(state, parents, **binding)
        require(digest(prefix) == trusted_prefix, "PREFIX")
        receipt = _freeze(
            context, parents, binding["anchors"], prefix, study.time_ns(), binding["link_pin"]
        )
        require(receipt["body"]["captured_ns"] <= study.time_ns() < ns(prefix[-1]["at"]), "LATE")
        return receipt


def _cash(event, change, contract, rate, execution=None):
    """Walk signed contract quantity against raw levels, independently of booked equity."""
    book = study.paper.PaperBookV1.from_okx_v1(
        event["book"], tick=contract.tick_size, lot=contract.min_qty
    )
    remaining = abs(change)
    turnover = D(0)
    levels = []
    for price, size in book.asks if change > 0 else book.bids:
        take = min(remaining, size)
        turnover += price * take
        levels.append([str(price), str(take)])
        remaining -= take
        if not remaining:
            break
    if remaining:
        require(execution is None, "DEPTH")
        return None
    amount = turnover * contract.contract_size
    fee = amount * rate
    if execution is not None:
        f = execution["fill"]
        require(
            pin(execution["accounting"])
            and execution["levels"] == levels
            and f["side"] == ("BUY" if change > 0 else "SELL")
            and number(f["quantity"]) == abs(change)
            and f["instrument_id"] == contract.symbol
            and f["event_time_unix"] == event["at"]
            and number(f["notional"]) == amount
            and number(f["fee"]) == fee
            and number(f["fill_price"]) == amount / (abs(change) * contract.contract_size),
            "FILL",
        )
    return (-amount if change > 0 else amount) - fee


def _ledger(events, arm, contract, rate):
    """Keep balances by economic event time. The terminal valuation stays separate."""
    position = cash = D(0)
    path = []
    for event, row in zip(events, arm["events"], strict=True):
        require(
            row["event"] == digest(event) and number(row["before"]["position"]) == position,
            "POSITION",
        )
        payment = event["funding"]
        if payment is not None:
            funding = (
                -position
                * contract.contract_size
                * number(payment["preceding_mark"])
                * number(payment["realized_rate"])
            )
            require(funding == number(row["funding"]), "FUNDING")
            cash += funding
            path.append((ns(payment["event"]), position, cash))
        after = number(row["after"]["position"])
        if row["status"] == "FILLED":
            require(after != position, "POSITION")
            cash += _cash(event, after - position, contract, rate, row)
            path.append((ns(event["at"]), after, cash))
        else:
            require(after == position and "fill" not in row, "POSITION")
        position = after
    terminal = arm["terminal"]
    if position:
        require(terminal["kind"] == "END_VALUATION", "TERMINAL")
        cash += _cash(events[-1], -position, contract, rate, terminal)
    else:
        require(terminal["kind"] == "FLAT_CASH", "TERMINAL")
    require(cash == number(arm["net"]), "CASH")
    return path


def _at_book(path, book):
    # Paper orders settlements after the preceding fill and before this packet's
    # fill. Even an earlier packet can carry funding later than this book.
    # Include funding due exactly at the book, before the hypothetical close.
    stop = bisect_right(path, book, key=lambda entry: entry[0])
    require(stop > 0, "BRANCH")
    return path[stop - 1][1:]


def _primary(events, paths, index, rules, contract, rate):
    """First changed exit only. Mark before any action at the first qualifying book."""
    goal = ns(events[index]["at"]) + rules["primary_seconds"] * NS

    def pending(reason):
        return dict(status=reason, target_ns=goal, turn_minus_close=None)

    for i in range(index + 1, len(events)):
        e = events[i]
        book = ns(e["book_time"])
        if book >= goal:
            if book > goal + rules["book_lag_max_seconds"] * NS:
                return pending("LATE")
            position, cash = _at_book(paths["baseline"], book)
            flat, closed = _at_book(paths["candidate"], book)
            require(position and not flat, "BRANCH")
            end = _cash(e, -position, contract, rate)
            if end is None:
                return pending("DEPTH")
            net = cash + end - closed
            return dict(
                status="MEASURED",
                target_ns=goal,
                book_ns=book,
                known_ns=ns(e["known"]),
                source=e["source"],
                turn_minus_close=str(net),
                candidate_minus_control=str(-net),
            )
        if e["kind"] == "EXIT":
            return pending("INTERRUPTED")
    return pending("NO_END_BOOK")


def measure(state, inputs, *, contract, captures, trusted_captures, **binding):
    """Return the native I12 transition and a separate measurement, without adjudication."""
    with localcontext(Context()):
        require(
            set(binding)
            == {"trusted_state", "anchors", "registrations", "source", "link", "link_pin"},
            "BINDING",
        )
        anchors = binding["anchors"]
        require(set(inputs) == set(anchors) == PARENTS | {"tape"}, "INPUTS")
        parents = {k: inputs[k] for k in PARENTS}
        pins = {k: anchors[k] for k in PARENTS}
        ctx = _context(state, parents, **dict(binding, anchors=pins))
        b, request, _ = ctx
        tape = read(inputs["tape"], anchors["tape"])
        events = tape["events"]
        require(stamp(tape["completed_ns"]), "TAPE")
        _fresh_sources(parents, events)
        loaded = parents["load"]["body"]["loaded_ns"]
        previous = loaded - 1
        for e in events:
            if e.get("book") is not None and e.get("mark") is not None and e["kind"] != "GAP":
                require(
                    previous < ns(e["book_time"]) <= ns(e["known"])
                    and loaded <= ns(e["mark_time"]),
                    "BOOK_ORDER",
                )
                previous = ns(e["book_time"])
        transition = study.accounts(
            state,
            inputs,
            contract=contract,
            **{k: binding[k] for k in ("trusted_state", "anchors", "link", "link_pin")},
        )
        current, result, evidence = transition
        accepted = current["body"]["completed"]["5"]["accepted_ns"]
        registered = review._registered_orders(current["body"], binding["registrations"], accepted)
        require(
            registered == request
            and accepted < request["expires_ns"]
            and digest(binding["source"]()) == b["source"],
            "DRIFT",
        )
        row = result["body"]
        arms = row["arms"]
        require(set(captures) == set(trusted_captures), "CAPTURES")
        consumed = []
        for i, new in enumerate(arms["candidate"]["events"]):
            e = events[i]
            if e["kind"] != "EXIT" or new.get("action") == "PAUSED" or "decision" not in new:
                continue
            key = e["decision"]
            require(key in captures, "UNFROZEN")
            receipt = read(captures[key], trusted_captures[key])
            frozen = _freeze(
                ctx, parents, pins, events[: i + 1], receipt["captured_ns"], binding["link_pin"]
            )
            require(frozen["sha256"] == trusted_captures[key], "REPLAY")
            control = arms["baseline"]["events"][i]
            require(
                control["read_net_quote"] is None
                and new["read_net_quote"] == (e["forecast"] and e["forecast"]["expected_net_quote"])
                and new["action"] == receipt["choices"]["candidate"]
                and control["action"] == receipt["choices"]["baseline"],
                "CONSUMPTION",
            )
            consumed.append(key)
        require(set(consumed) == set(captures), "UNUSED")
        trace = evidence["body"]["trace"]
        report = dict(
            schema=VERSION,
            study=binding["trusted_state"],
            orders=b["orders"],
            criteria=request["criteria"],
            model=b["spec"]["model"],
            session=row["session"],
            data=row["data"],
            currency=row["currency"],
            instrument=row["instrument"],
            result=result["sha256"],
            evidence=evidence["sha256"],
            captures=trusted_captures,
            registration_experiments=b["experiments"]["5"],
            loaded_experiments={k: v["experiment"] for k, v in b["spec"]["pair"]["arms"].items()},
            order=anchors["order"],
            selection=anchors["selection"],
            load=anchors["load"],
            tape=anchors["tape"],
            status="INCOMPLETE",
            account_delta=None,
            costs=None,
            primary=None,
            execution_coverage=None,
            observations=0,
            unmet=[],
            **LIMITS,
        )
        if row["status"] == "PAIRED":
            reached, filled, changed = review._execution_coverage(trace)
            require(reached > 0 and reached == row["common_exits"], "COVERAGE")
            rate = number(b["test_terms"]["costs"]["taker"])
            paths = {k: _ledger(events, v, contract, rate) for k, v in arms.items()}
            delta = row["candidate_minus_baseline"]
            report.update(
                account_delta=delta,
                costs=trace["costs"],
                observations=int(filled > 0),
                execution_coverage=dict(reached=reached, filled=filled, changed=changed),
            )
            if changed:
                key = trace["step21"]["first_choice_difference"]
                i = next(i for i, e in enumerate(events) if e["decision"] == key)
                rules = binding["registrations"]["5"]["body"]["protocol"]["change"]["outcome"]
                report["primary"] = dict(
                    _primary(events, paths, i, rules, contract, rate), decision=key
                )
            values = {k: v["value"] for k, v in request["criteria"].items()}
            tests = dict(
                EXECUTED_CHANGE=changed,
                COVERAGE=Fraction(filled, reached) >= Fraction(number(values["minimum_coverage"])),
                POSITIVE_REGISTERED_NET=number(delta) > 0
                and number(delta) >= number(values["minimum_net_improvement"]),
                SESSIONS=values["independent_sessions"] <= 1,
                SAMPLE_CAPACITY=number(values["effective_sample_size"]) <= 1,
                PRIMARY_BOOK=changed and report["primary"]["status"] == "MEASURED",
            )
            report["unmet"] = [k for k, ok in tests.items() if not ok]
            report["status"] = "WAIT" if report["unmet"] else "REQUIRES_INDEPENDENT_ADJUDICATION"
        return transition, sealed(json.loads(encode(report)))


def verify(report, *, trusted, **inputs):
    """Recompute while the independent window is open. Never extend an expired order."""
    body = read(report, trusted)
    require(measure(**inputs)[1]["sha256"] == trusted, "READBACK")
    return body
