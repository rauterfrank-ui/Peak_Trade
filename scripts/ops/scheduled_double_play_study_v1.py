"""Separate, immutable Paper research supplement. No additional learning admission."""

import re
import time

from scripts.ops import scheduled_learning_economics_v1 as bridge
from scripts.ops.scheduled_double_play_source_v1 import capture
from scripts.ops.scheduled_test_slots_v1.journal import Run, require
from src.experiments import scheduled_double_play_v1 as research
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

NAME = "double-play-study-v1.json"


def _batch(base, store, run, slot):
    path = store / run.session(slot) / bridge.NAME
    original = bridge._read(path)
    a = original["batch"]
    require(
        original["schema"] == "scheduled_economics_study.v1"
        and original["action"] == "HOLD"
        and original["authority"] == "NONE"
        and original["productive_apply_authorized"] is False
        and a["session"] == run.session(slot)
        and a["slot"] == slot
        and a["revision"] == run.sha
        and a["completed"] <= original["frozen_at"] <= time.time()
        and 1 <= a["attempt"] <= run.attempt,
        "TURN_ADMISSION",
    )
    replay = Run(run.id, run.sha, run.created, a["attempt"])
    require(a == bridge._batch(store, replay, slot, a["keys"]), "TURN_A_CHANGED")
    projection = bridge._projection(replay, slot)
    p = projection["packet"]
    require(projection["content_digest"] == a["b_projection"], "TURN_B_CHANGED")
    return _join(base / "receiver" / a["session"], p, a, original["frozen_at"], digest_v1(original))


def _join(root, p, a, completed, admission):
    slot = a["slot"]
    require(
        p["identity"]["slot"] == slot
        and p["identity"]["session"] == a["session"]
        and p["revision"] == a["revision"]
        and p["instrument"] == a["instrument"]
        and p["native"] == a["native"]
        and p["returned_at"] <= completed
        and bridge.b.digest(p) == a["b_projection"],
        "TURN_IDENTITY",
    )
    points = list(capture(root, p))
    episodes = p["source"]["episodes"]
    index = {r["label"]["episode"]: r for r in a["rows"]}
    scopes = {digest_v1(r["scope"]) for r in a["rows"]}
    require(
        len(scopes) == 1
        and set(index) == {e["episode"] for e in episodes}
        and len(index) == len(episodes)
        and points
        and points[-1].stamp <= p["returned_at"],
        "TURN_BINDING",
    )
    for e in episodes:
        row = index[e["episode"]]
        require(
            row["source"] == e["source_digest"] and row["decision"] == e["fills"][0]["decision_id"],
            "TURN_EPISODE",
        )
    rows = research.measure(points)
    for row in rows:
        binding = index.get(row["episode"])
        # The open tail has no outcome in A. Keep it as a quote horizon only.
        if binding:
            row["parent"] = binding["learning_digest"]
            row["source_episode"] = binding["source"]
        else:
            require(row["features"]["action"] == "HOLD", "TURN_OPEN_SUCCESSOR")
    rows = [r for r in rows if "parent" in r]
    scope = dict(
        implementation=a["revision"],
        study=next(iter(scopes)),
        settlement=episodes[0]["execution"]["settlement_currency"],
        horizons=list(research.HORIZONS),
        tolerance=research.MAX_LAG,
        currency=episodes[0]["currency"],
        fee=str(points[0].fee),
        fee_model=episodes[0]["execution"]["fee_model"],
        funding_model=episodes[0]["execution"]["funding_model"],
    )
    return dict(
        slot=slot,
        session=a["session"],
        attempt=a["attempt"],
        created=a["created"],
        scope=scope,
        instrument=a["instrument"],
        native=a["native"],
        admission=admission,
        projection=a["b_projection"],
        completed=completed,
        rows=rows,
        open_tail_excluded=len(points) - len(rows),
    )


def _record(batch, frozen, prior):
    require(batch["completed"] <= frozen <= time.time(), "TURN_CLOCK")
    return dict(
        schema="scheduled_double_play.v1",
        authority="NONE",
        action="HOLD",
        productive_apply_authorized=False,
        independent_quality_proven=False,
        frozen_at=frozen,
        batch=batch,
        summary=research.summary(batch["rows"]),
        result=research.evaluate(batch, prior),
    )


def _prior(base, store, batch):
    if batch["slot"] == 2:
        return None
    eligible = []
    for path in store.glob("scheduled-*-s2/" + NAME):
        item = bridge._read(path)
        old = item["batch"]
        if item["frozen_at"] >= batch["created"] or old["scope"] != batch["scope"]:
            continue
        match = re.fullmatch("scheduled-([0-9]+)-s2", path.parent.name)
        require(match and old["slot"] == 2 and old["session"] == path.parent.name, "TURN_HISTORY")
        eligible.append((item["frozen_at"], int(match[1]), item))
    if not eligible:
        return None
    require(len(set(x[0] for x in eligible)) == len(eligible), "TURN_AMBIGUOUS_FREEZE")
    frozen, rid, item = max(eligible)
    old = item["batch"]
    origin = Run(rid, old["scope"]["implementation"], old["created"], old["attempt"])
    require(item == _record(_batch(base, store, origin, 2), frozen, None), "TURN_PRIOR_CHANGED")
    return item


def supplement(base, store, approval, run, slot):
    bridge._paths(base, store, approval)
    require(slot in (2, 5), "TURN_PAPER_ONLY")
    path = store / run.session(slot) / NAME
    lock = store / ".double-play-study.lock"
    require_nonlive_write_paths_v1(lock, path)
    for f in (path, lock):
        require(f.resolve() == f, "TURN_REDIRECT")
        if f.exists():
            bridge.b.source._regular(f)
    with bridge.b.exclusive_v1(lock):
        bridge._paths(base, store, approval)
        batch = _batch(base, store, run, slot)
        prior = _prior(base, store, batch)
        frozen = bridge._read(path)["frozen_at"] if path.exists() else time.time()
        record = _record(batch, frozen, prior)
        bridge._paths(base, store, approval)
        publish_v1(path, record)
        require(bridge._read(path) == record, "TURN_READBACK")
    return dict(
        status=record["result"]["status"],
        digest=digest_v1(record),
        counts=record["summary"],
        open_tail_excluded=batch["open_tail_excluded"],
        authority="NONE",
    )
