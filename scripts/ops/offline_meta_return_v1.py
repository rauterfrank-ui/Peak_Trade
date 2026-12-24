"""Chronological, immutable SL11 development trials. No registration or execution rights."""

from decimal import Decimal, localcontext
from pathlib import Path

from src.experiments import double_play_meta_loops_v1 as loops
from src.experiments import double_play_meta_questions_v1 as study
from src.experiments.canonical_research_prepared_execution_v1 import publish_v1, read_v1
from src.experiments.double_play_feedback_v1 import digest, sealed
from src.experiments.scheduled_core_learning_v1 import _safe
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1


def check(ok, reason):
    if not ok:
        raise ValueError("META_RETURN_" + reason)


def path(root, agenda, name):
    check(study.pin(agenda), "ID")
    target = _safe(root, f"meta-returns/{agenda}/{name}.json")
    require_nonlive_write_paths_v1(target)
    return target


def save(target, row):
    check(
        not target.resolve().is_relative_to(Path.home() / ".local/state/peak_trade"),
        "OPERATIONAL_STORE",
    )
    publish_v1(target, row)
    check(digest(read_v1(target)) == digest(row), "READBACK")


def propose(root, plan, evidence, *, trusted_plan, trusted_evidence, **search):
    """Route the original inputs to OPT or the representation reader before any labels."""
    agenda = loops.question(
        plan, evidence, trusted_plan=trusted_plan, trusted_evidence=trusted_evidence, **search
    )
    return _publish_agenda(root, agenda)


def _publish_agenda(root, agenda, *, origin=None):
    stage = loops.feedback(agenda, trusted_agenda=agenda["sha256"])
    if stage["body"]["status"] == "WAIT_FOR_PAIRED_MEASUREMENT":
        save(path(root, agenda["sha256"], "origin"), dict(trial=origin))
        save(path(root, agenda["sha256"], "agenda"), agenda)
    return dict(agenda=agenda, feedback=stage)


def _forecasts(agenda, frozen, pin):
    a = agenda["body"]
    check(
        digest(frozen) == pin
        and set(frozen)
        == {
            "agenda",
            "registered_ns",
            "predictions",
            "target",
            "role",
            "cohort",
            "lane",
            "authority",
        }
        and frozen["agenda"] == agenda["sha256"]
        and frozen["role"] == "DEVELOPMENT"
        and frozen["authority"] == "NONE"
        and study.pin(frozen["target"])
        and frozen["cohort"] == a["cohort"]
        and frozen["lane"] == a["lane"]
        and study.positive(frozen["registered_ns"])
        and frozen["registered_ns"] > a["cutoff_ns"],
        "FREEZE",
    )
    drafts = {d["sha256"] for d in a["drafts"]}
    estimates = frozen["predictions"]
    check(isinstance(estimates, dict) and set(estimates) == drafts, "COVERAGE")
    registrations = set()
    for item in estimates.values():
        check(
            set(item) == {"probability", "registration"}
            and study.pin(item["registration"])
            and item["registration"] not in registrations
            and len(item["probability"]) <= 40
            and 0 <= study.number(item["probability"]) <= 1,
            "FORECAST",
        )
        registrations.add(item["registration"])


def freeze(root, agenda_id, frozen, *, trusted):
    """Bind externally registered predictions for every draft to one future target."""
    agenda = read_v1(path(root, agenda_id, "agenda"))
    study.unpack(agenda, agenda_id)
    _forecasts(agenda, frozen, trusted)
    save(path(root, agenda_id, "predictions"), frozen)
    return trusted


def _measure(agenda, frozen, label, trusted):
    check(
        digest(label) == trusted
        and set(label)
        == {"target", "freeze", "observed_ns", "known_ns", "value", "source", "role", "authority"}
        and label["role"] == "DEVELOPMENT"
        and label["authority"] == "NONE"
        and label["target"] == frozen["target"]
        and label["freeze"] == digest(frozen)
        and study.pin(label["source"])
        and type(label["value"]) is int
        and label["value"] in (0, 1)
        and study.positive(label["observed_ns"])
        and study.positive(label["known_ns"])
        and frozen["registered_ns"] < label["observed_ns"] <= label["known_ns"],
        "LABEL",
    )
    results = []
    with localcontext() as ctx:
        ctx.prec = 96
        for key, item in sorted(frozen["predictions"].items()):
            probability = study.number(item["probability"])
            check(probability.as_tuple().exponent >= -40, "PRECISION")
            loss = (probability - Decimal(label["value"])) ** 2
            results.append(
                dict(
                    draft=key,
                    observations=trusted,
                    registration=item["registration"],
                    artifact=digest([key, item, trusted]),
                    loss=str(loss),
                )
            )
    receipt = sealed(
        dict(
            agenda=agenda["sha256"],
            lane=frozen["lane"],
            cohort=frozen["cohort"],
            role="DEVELOPMENT",
            metric="BRIER",
            unit="1",
            authority="NONE",
            productive_apply_authorized=False,
            training_allowed=False,
            registered_ns=frozen["registered_ns"],
            observed_ns=label["observed_ns"],
            known_ns=label["known_ns"],
            observations=trusted,
            results=results,
        )
    )
    return loops.feedback(
        agenda, trusted_agenda=agenda["sha256"], receipt=receipt, trusted_receipt=receipt["sha256"]
    )


def settle(root, agenda_id, label, *, trusted, trusted_freeze):
    agenda = read_v1(path(root, agenda_id, "agenda"))
    study.unpack(agenda, agenda_id)
    frozen = read_v1(path(root, agenda_id, "predictions"))
    _forecasts(agenda, frozen, trusted_freeze)
    answer = _measure(agenda, frozen, label, trusted)
    save(path(root, agenda_id, "settled"), dict(label=label, answer=answer))
    return answer["sha256"]


def consume(root, sources, *, lane, cohort, cutoff_ns):
    """Rebuild from the agenda, both predictions and label, even on a cold replay."""
    packets = []
    for agenda_id, pin in sorted(sources.items()):
        agenda = read_v1(path(root, agenda_id, "agenda"))
        study.unpack(agenda, agenda_id)
        frozen = read_v1(path(root, agenda_id, "predictions"))
        saved = read_v1(path(root, agenda_id, "settled"))
        label = saved["label"]
        _forecasts(agenda, frozen, label["freeze"])
        answer = _measure(agenda, frozen, label, digest(label))
        check(saved["answer"] == answer and answer["sha256"] == pin, "SOURCE")
        packets.append(answer)
    return loops.consume(
        packets,
        trusted=[p["sha256"] for p in packets],
        lane=lane,
        cohort=cohort,
        cutoff_ns=cutoff_ns,
    )
