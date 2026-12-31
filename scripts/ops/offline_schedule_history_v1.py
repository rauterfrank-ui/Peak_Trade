"""One fixed instrument across the private daily copies of an offline programme."""

from contextlib import contextmanager
from pathlib import Path

from scripts.ops import offline_schedule_signal_v1 as signals
from src.learning import stunde_null_attribution_v1 as attribution

core, follow = attribution.core, attribution.follow
dg, read = core.digest_v1, core.read_v1
SLOTS = (1, 2, 4, 5)


def check(ok, reason):
    if not ok:
        raise ValueError("S4_HISTORY_" + reason)


def _store(day):
    return signals._layout(Path(day["root"]) / "copy")[1]


def _clock():
    return signals.h._now().value


def _file(root, name):
    return read(attribution._file(root, name))


def _readers(samples):
    # Both estimates are fixed before launch. The new label cannot change either.
    return dict(full=follow._fit(samples), without_last=follow._fit(samples[:-1]))


def _compare(reader, sample):
    key = dg(sample["context"]) if sample["context"] else None
    outcome = sample["value"]
    result = {}
    for arm, model in reader.items():
        cell = model["by_context"].get(key)
        p = cell["probability"] if cell else None
        loss = None if p is None or outcome is None else (outcome - p) ** 2
        result[arm] = dict(probability=p, brier=loss, model=dg(model))
    a, b = (result[k]["brier"] for k in ("full", "without_last"))
    return dict(result, improvement=None if a is None or b is None else b - a)


def _repeat(previous, result):
    """Report a later paired difference only for the same research question."""
    fields = ("unit", "slot", "reference", "proposed", "costs")
    for item in reversed(previous):
        if all(item[k] == result[k] for k in fields):
            check(
                item["measurement"] != result["measurement"]
                and core._utc(item["known"]) < core._utc(result["known"]),
                "DUPLICATE",
            )
            return dict(
                previous=item["source"],
                earlier_difference=item["difference"],
                later_difference=result["difference"],
                change=result["difference"] - item["difference"],
                authority="NONE",
            )
    return None


def _case(store, relative):
    return core._safe(store, relative)


class Day:
    """Only indexed, confirmed parents. No cross-copy writes or clock extension."""

    def __init__(self, owner, plan, day, guard):
        self.owner, self.day, self.guard = owner, day, guard
        self.store = _store(day)
        self.key = str(day["open_ns"])
        self.earlier = {
            str(p["open_ns"]): p
            for e in plan["days"]
            if (p := e["preview"]["body"])["open_ns"] < day["open_ns"]
        }
        self.roots = {}

    def _save(self, suffix, value):
        key = self.key + "/" + suffix
        old = self.owner._get(key)
        if old is None:
            self.guard()
            self.owner._put(key, value, self.guard)
        else:
            check(old == value, "RETRY")
        return value

    def _load(self, day, kind):
        key = day + "/" + kind
        row = self.owner._get(key)
        if row is None:
            return None
        stamp = _file(self.owner.vault, key + ".json")
        check(stamp["value"] == row and self.owner.keeper.lookup(key) == dg(stamp), "PIN")
        return dict(at_ns=stamp["at_ns"], digest=dg(row))

    def _cut(self):
        cut = self.owner._get(self.key + "/forecast")
        check(cut and cut["authority"] == "NONE", "UNBOUND")
        return cut

    def _prior(self, cut, kind):
        for day, refs in cut["previous"].items():
            if kind not in refs:
                continue
            ref = refs[kind]
            check(
                day in self.earlier
                and self._load(day, kind) == ref
                and ref["at_ns"] < cut["at_ns"],
                "PREVIOUS",
            )
            item = self.owner._get(day + "/" + kind)
            check(item["origin"] == cut["origin"] and item["authority"] == "NONE", "ORIGIN")
            yield day, item, ref["at_ns"]

    def _samples(self, cut):
        samples = {str(k): [] for k in SLOTS}
        for day, old, at in self._prior(cut, "outcomes"):
            store = _store(self.earlier[day])
            for role, rows in samples.items():
                entry = old["roles"][role]
                sample = entry["sample"]
                path = _case(store, sample["case"])
                check(
                    attribution.archive_pin(path, path / "research", admission_only=True)
                    == entry["archive"]
                    and core._utc(sample["known_at"]).value <= at
                    and sample["scope"]["slot"] == int(role),
                    "ANCESTOR",
                )
                rows.append(sample)
        return samples

    def before(self, store, run, case, *, starting):
        check(
            store == self.store
            and run.sha == self.day["revision"]
            and case["run"] == run.identity()
            and case["attempt"] == run.attempt
            and case["authority"] == "NONE",
            "RUN",
        )
        origin = self.owner._get("learning-origin")
        scope = dict(native=case["native"], instrument=case["instrument"], revision=run.sha)
        if origin is None:
            check(
                starting
                and all(self.owner._get(day + "/forecast") is None for day in self.earlier),
                "LOST",
            )
            origin = dict(
                scope=scope, run=run.identity(), selection=case["selection"], authority="NONE"
            )
            self.owner._put("learning-origin", origin, self.guard)
        check(scope == origin["scope"], "INSTRUMENT")
        saved = self.owner._get(self.key + "/forecast")
        if saved is not None:
            check(saved["case"] == dg(case) and saved["origin"] == dg(origin), "REBIND")
            return saved
        check(starting and all(not (store / run.session(k)).exists() for k in SLOTS), "LATE")
        previous = {}
        for day in self.earlier:
            previous[day] = {
                k: v
                for k in ("outcomes", "research", "comparison")
                if (v := self._load(day, k)) is not None
            }
        cut = dict(
            origin=dg(origin),
            case=dg(case),
            run=run.identity(),
            previous=previous,
            at_ns=_clock(),
            authority="NONE",
        )
        rows = self._samples(cut)
        readers = {slot: _readers(history) for slot, history in rows.items()}
        for _, previous_result, _ in self._prior(cut, "outcomes"):
            for slot, item in previous_result["roles"].items():
                if item["sample"] == rows[slot][-1]:
                    check(readers[slot]["full"] == item["model_after"], "MODEL")
                    readers[slot]["full"] = item["model_after"]
        # B is a separate, prospective research comparison. Never feed B into its own MA day.
        comparisons = []
        for day, old, at in self._prior(cut, "comparison"):
            parent = _case(_store(self.earlier[day]), old["case"])
            result = old["result"]
            check(
                dg(_file(parent, "research/stunde-null-handoff/measurement.json"))
                == result["measurement"]
                and core._utc(result["known"]).value <= at,
                "COMPARISON",
            )
            comparisons.append(old)
        return self._save(
            "forecast",
            dict(
                cut,
                readers=readers,
                comparisons=[dict(source=dg(r), **r["result"]) for r in comparisons],
            ),
        )

    def returned(self, store, run, root, receipt):
        cut = self._cut()
        check(
            store == self.store
            and cut["run"] == run.identity()
            and dg(_file(root, "execution.json")) == cut["case"],
            "RETURN",
        )
        complete = _file(root, "complete.json")
        check(dg(complete) == receipt["complete"], "COMPLETE")
        old = self.owner._get(self.key + "/outcomes")
        if old is not None:
            check(old["complete"] == receipt["complete"] and old["forecast"] == dg(cut), "CLOSED")
            return old
        available = self._load(self.key, "forecast")["at_ns"]
        history = self._samples(cut)
        roles = {}
        for slot in SLOTS:
            role = str(slot)
            entry = complete["returns"][role]
            check(attribution.pin(entry["selected"]), "CASE")
            case = _case(store, run.session(slot) + "/" + entry["selected"])
            pin = attribution.archive_pin(case, case / "research", admission_only=True)
            sample = attribution.admitted_sample(case, trusted=pin)
            binding = _file(case, "admitted.json")["binding"]
            rows = history[role]
            scope = sample["scope"]
            original = self.owner._get("learning-origin")
            check(
                dg(original) == cut["origin"]
                and all(scope[k] == original["scope"][k] for k in ("native", "instrument"))
                and scope["slot"] == slot
                and binding["run"] == run.identity()
                and sample["learning_digest"] == entry["evidence"]
                and sample["decision"] == entry["decision"]
                and cut["at_ns"]
                <= available
                < core._utc(sample["decision_at"]).value
                < core._utc(sample["known_at"]).value
                <= _clock()
                and all(
                    r["scope"] == scope
                    and all(
                        r[k] != sample[k] for k in ("case", "decision", "source", "learning_digest")
                    )
                    for r in rows
                ),
                "SAMPLE",
            )
            reader = cut["readers"][role]
            check(reader == _readers(rows), "READER")
            evaluation = _compare(reader, sample)
            roles[role] = dict(
                sample=sample,
                archive=pin,
                evaluation=evaluation,
                model_after=follow._fit([*rows, sample]),
            )
        return self._save(
            "outcomes",
            dict(
                origin=cut["origin"],
                forecast=dg(cut),
                complete=receipt["complete"],
                roles=roles,
                authority="NONE",
            ),
        )

    def researched(self, work, evidence, state):
        cut = self._cut()
        result = self.owner._get(self.key + "/outcomes")
        check(
            result["forecast"] == dg(cut)
            and result["complete"] == evidence["complete"]
            and work.parents[2] == self.store,
            "RESEARCH",
        )
        case = work.parent.relative_to(self.store).as_posix()
        check(case in {r["sample"]["case"] for r in result["roles"].values()}, "CASE")
        self._save(
            "research",
            dict(
                origin=cut["origin"],
                case=case,
                archive=evidence["archive"],
                forecast=dg(cut),
                authority="NONE",
            ),
        )
        if state["status"] == "MEASURED":
            measured = _file(work, "stunde-null-handoff/measurement.json")
            check(
                dg(measured) == state["cycle"]["body"]["measurement"]
                and measured["authority"] == "NONE"
                and not measured["productive_apply_authorized"]
                and core._utc(measured["known"]).value <= _clock(),
                "MEASUREMENT",
            )
            (slot,) = (int(k) for k, v in result["roles"].items() if v["sample"]["case"] == case)
            check(
                measured["reference"]["costs"] == measured["proposed"]["costs"]
                and measured["difference"]
                == measured["proposed"]["observed"] - measured["reference"]["observed"]
                and measured["economic_acceptance"] is False,
                "PAIR",
            )
            summary = dict(
                slot=slot,
                costs=measured["reference"]["costs"],
                unit=measured["unit"],
                reference=measured["reference"]["parameters"],
                proposed=measured["proposed"]["parameters"],
                difference=measured["difference"],
                known=measured["known"],
                measurement=dg(measured),
            )
            self._save(
                "comparison",
                dict(
                    origin=cut["origin"],
                    case=case,
                    result=summary,
                    repeated=_repeat(cut["comparisons"], summary),
                    authority="NONE",
                ),
            )

    def readback(self):
        """Cold verification only. Never repair missing receipts on the reader path."""
        cut = self._cut()
        returns, research, comparison = (
            self.owner._get(self.key + "/" + k) for k in ("outcomes", "research", "comparison")
        )
        check(
            returns
            and research
            and comparison
            and returns["forecast"] == research["forecast"] == dg(cut)
            and dg(self.owner._get("learning-origin"))
            == cut["origin"]
            == returns["origin"]
            == research["origin"]
            == comparison["origin"]
            and research["case"] == comparison["case"],
            "CUSTODY",
        )
        rows = self._samples(cut)
        for k, r in returns["roles"].items():
            path = _case(self.store, r["sample"]["case"])
            check(
                attribution.archive_pin(path, path / "research", admission_only=True)
                == r["archive"]
                and cut["readers"][k] == _readers(rows[k])
                and r["evaluation"] == _compare(cut["readers"][k], r["sample"])
                and r["model_after"] == follow._fit([*rows[k], r["sample"]]),
                "READBACK",
            )
        parent = _case(self.store, research["case"])
        check(
            dg(_file(parent, "research/stunde-null-handoff/measurement.json"))
            == comparison["result"]["measurement"]
            and comparison["repeated"] == _repeat(cut["comparisons"], comparison["result"]),
            "MEASUREMENT",
        )
        self._index()

    def _index(self):
        from scripts.ops.offline_schedule_research_v1 import _archive

        cut = self._cut()
        for day, item, at in self._prior(cut, "research"):
            case = item["case"]
            path = _case(_store(self.earlier[day]), case)
            if case not in self.roots:
                check(_archive(path / "research") == item["archive"], "ARCHIVE")
                self.roots[case] = (path, at)
            check(self.roots[case] == (path, at), "DUPLICATE")
        return self.roots

    def cases(self, work, slot):
        check(work.parents[2] == self.store and slot in SLOTS, "ROOT")
        return [k for k in self._index() if k.split("/")[0].endswith(f"-s{slot}")]

    def resolve(self, store, relative):
        check(store == self.store and relative in self._index(), "PARENT")
        return self.roots[relative][0]

    def available(self, root, cutoff):
        return any(
            root == path / "research" and at < cutoff.value for path, at in self._index().values()
        )


@contextmanager
def bind(owner, plan, day, guard):
    check(core._day_history.get() is None, "NESTED")
    token = core._day_history.set(Day(owner, plan, day, guard))
    try:
        yield
    finally:
        core._day_history.reset(token)
