"""Prospective split of one approved Paper-2 series. No study results are inputs."""

from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, stamp, sealed
from src.experiments.double_play_shadow_signal_v1 import ns
from src.experiments import double_play_research_v1 as research
from . import entwicklung as dev, erhebung
from .entwicklungsakte import check


def validate(plan, cfg):
    """The generation in both the register proof and mandate commits the split before collection."""
    check(
        set(plan) - {"planning"}
        == {
            "revision",
            "instance",
            "instrument",
            "metadata",
            "contract",
            "policy",
            "network_end_ns",
            "train_start_ns",
            "embargo_ns",
            "authority",
        }
        and digest(plan) == cfg["generation"]
        and plan["revision"] == cfg["revision"]
        and plan["authority"] == cfg["authority"] == "NONE"
        and all(pin(plan[k]) for k in ("instance", "metadata", "contract", "policy"))
        and cfg["instruments"] == [plan["instrument"]]
        and all(stamp(plan[k]) for k in ("network_end_ns", "train_start_ns", "embargo_ns"))
        and cfg["start_ns"] < plan["network_end_ns"]
        and plan["network_end_ns"] + plan["embargo_ns"] < plan["train_start_ns"] < cfg["end_ns"],
        "PARTITION_PLAN",
    )


def split(report, plan, key, contract):
    """Include every eligible session of this order, without discretionary sample selection."""
    cfg = report["orders"][key]
    validate(plan, cfg)
    pair = plan["instrument"]
    check(
        key == digest(cfg) == report["head"]
        and report["revision"] == cfg["revision"]
        and cfg["generation"] not in report["revoked"]
        and report["cutoff_ns"] >= cfg["end_ns"]
        and digest(contract) == plan["contract"]
        and contract["spec"] == plan["metadata"]
        and contract["instrument"] == pair["native"],
        "COLLECTION_HISTORY",
    )
    records = {}
    for group in report["training"]:
        for batch in group["batches"]:
            name = batch["session"]
            check(name not in records, "DUPLICATE")
            records[name] = (group, batch, group["reports"][name])
    check(
        records.keys().isdisjoint(report["exclusions"])
        and records.keys() | report["exclusions"].keys()
        == {name for part in report["groups"] for name in part["sessions"]},
        "INCOMPLETE_ACCOUNT",
    )
    network = []
    baseline = []
    reasons = {}
    for name, row in sorted(
        report["rows"].items(), key=lambda entry: (entry[1]["created"], entry[0])
    ):
        if row["order"] != key:
            continue
        state = row["state"]
        if state not in ("RETURNED", "RECONCILED"):
            check(
                state in ("SKIPPED", "BLOCKED", "EXPIRED", "COLLECTION_NOT_STARTED"), "UNFINISHED"
            )
            reasons[name] = state
            continue
        check(row["instrument"] == pair, "INSTRUMENT")
        if name in report["exclusions"]:
            proof = report["exclusions"][name]
            check(proof["status"] == "NO_TURN" and proof["created"] == row["created"], "PENDING")
            reasons[name] = "NO_TURN"
            continue
        group, batch, info = records[name]
        check(
            group["profile"] == plan["metadata"] == digest(group["metadata"])
            and group["native"] == pair["native"]
            and group["canonical"] == pair["canonical"]
            and info["created"] == row["created"]
            and info["group"] == batch["group"],
            "PROFILE",
        )
        start = ns(row["created"])
        end = ns(info["completed"])
        check(cfg["start_ns"] <= start < end <= cfg["end_ns"], "SESSION_TIME")
        if end <= plan["network_end_ns"]:
            dest = network
        elif start >= plan["train_start_ns"]:
            dest = baseline
        else:
            reasons[name] = "EMBARGO"
            continue
        if not any(t["window_status"] == "MEASURED" for t in batch["targets"]):
            reasons[name] = "NO_LABEL"
            continue
        dest.append(batch)

    def sides(data):
        return {
            s: sum(
                any(t["window_status"] == "MEASURED" and t["side"] == s for t in b["targets"])
                for b in data
            )
            for s in ("LONG", "SHORT")
        }

    coverage = dict(network=sides(network), reference=sides(baseline))
    check(
        len(baseline) >= 2
        and min(coverage["reference"].values()) >= 1
        and min(coverage["network"].values()) >= 3,
        "COVERAGE",
    )
    spec = records[baseline[0]["session"]][0]["metadata"]
    dev.contract(spec)

    def rebuild(data, cutoff):
        episodes = dev.episodes(data)
        models = dev.frame.training.prepare(episodes, contract, spec, cutoff)
        return dict(episodes=episodes, models=models)

    candidate = rebuild(network, plan["network_end_ns"])
    reference = rebuild(baseline, report["cutoff_ns"])
    a, b = [item["models"]["body"] for item in (candidate, reference)]
    check(
        set(a["versions"]) == set(b["versions"]) == {"LONG", "SHORT"}
        and all("tuning" in v["body"] for v in a["versions"].values())
        and set(a["groups"]).isdisjoint(b["groups"])
        and set(a["runs"]).isdisjoint(b["runs"]),
        "PARTITIONS",
    )
    return dict(
        order=key,
        inventory=digest(report),
        coverage=coverage,
        excluded=reasons,
        sessions=[v["session"] for v in baseline],
        reference=reference["models"]["sha256"],
        learning=candidate,
        authority="NONE",
    )


def rebuild(assignment, spec):
    cfg = assignment["collection"]
    plan = cfg["plan"]
    report = erhebung.report(plan["revision"], spec["trained_ns"])
    check(cfg["inventory"] == digest(report), "INVENTORY_CHANGED")
    return split(report, plan, cfg["order"], spec["contract"])


def verify(payload, spec):
    assignment = payload["basis"]["approval"]
    return _verify_split(payload, spec, rebuild(assignment, spec))


def _verify_split(payload, spec, result):
    cfg = payload["basis"]["approval"]["collection"]
    plan = cfg["plan"]
    check(
        result["sessions"] == [b["session"] for b in payload["originals"]]
        and result["reference"]
        == dev.frame.training.prepare(
            dev.episodes(payload["originals"]),
            spec["contract"],
            payload["metadata"],
            spec["trained_ns"],
        )["sha256"]
        and plan["embargo_ns"] == payload["embargo_ns"]
        and plan["train_start_ns"] == payload["train"]["start_ns"]
        and cfg["models"] == result["learning"]["models"]["sha256"],
        "COLLECTION_SPLIT",
    )
    return result


def comparison(payload, program, rule):
    """Return a proposal only. The independent study owner still has to admit and score it."""
    spec = payload["request"]["body"]
    return _comparison(payload, program, rule, verify(payload, spec))


def _comparison(payload, program, rule, result):
    spec = payload["request"]["body"]
    plan = payload["basis"]["approval"]["collection"]["plan"]
    check(
        "learning" not in program
        and digest(rule) == program["rule"]
        and ("planning" not in plan or plan["planning"]["rule"] == program["rule"])
        and encode(program["development"]["body"]["spec"]) == encode(spec)
        and program["train"] == payload["train"]
        and program["validation"] == payload["validation"]
        and program["request"]["embargo_ns"] == plan["embargo_ns"]
        and research.policy_id(program["request"]) == plan["policy"],
        "COMPARISON_POLICY",
    )
    from scripts.ops.offline_neural_paper_v1 import _models

    ref, model = _models(dict(program, learning=result["learning"]), rule)
    check(
        ref["model"] == result["reference"] and model == result["learning"]["models"], "REFERENCE"
    )
    return sealed(
        dict(
            **result,
            program=digest(program),
            training_allowed=False,
            productive_apply_authorized=False,
        )
    )
