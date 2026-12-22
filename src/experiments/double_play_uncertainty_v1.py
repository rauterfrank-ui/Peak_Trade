"""Shadow diagnostics for one frozen log-return horizon. No authorization or risk bounds."""

from math import atan, erfc, exp, isfinite, pi, sin, sqrt
from statistics import mean, pstdev
from src.experiments import double_play_online_learning_v1 as online

# Research controls only. Student t5 is standardized to unit variance.
SPEC = dict(
    version="shadow_uncertainty.v1",
    history=60,
    half_life_hours=24,
    bands={
        "50": [0.674489750196082, 0.56288920878749],
        "80": [1.2815515655446, 1.14321486843035],
        "90": [1.64485362695147, 1.56084975834423],
        "95": [1.95996398454005, 1.99116412789655],
        "99": [2.5758293035489, 3.1232845249691],
    },
)
HOUR = 3600 * 10**9


def freeze(scope, at, feature, point, prior, *, original, sigma, receipt):
    """No fitting, no access to the forecast target or to independent labels."""
    rows = list(prior.values())
    online.check(
        all(r["slot"] == 1 and r["known"] <= r["admitted"] < at for r in rows), "CALIBRATION_CUTOFF"
    )
    values = {"original": original}
    before = None
    if point["status"] == "FROZEN":
        values.update(point["prediction"]["predictions"])
        values.update(point.get("context", {}).get("predictions", {}))
        current = point["checkpoint"]
        if rows:
            online.check(current == rows[-1]["after"], "CALIBRATION_VERSION")
            parent = (
                rows[-2]["after"] if len(rows) > 1 else online.initial("MARK_LOG_RETURN", scope)
            )
            online.check(current["body"]["parent"] == parent["sha256"], "CALIBRATION_LINEAGE")
            previous = online.predict(parent, feature, at)["predictions"]
            changed = {k: values[k] - previous[k] for k in previous if previous[k] != values[k]}
            before = dict(
                prior=parent["sha256"],
                current=current["sha256"],
                learned_from=rows[-1]["receipt"],
                prediction_change=changed,
            )
    models = {}
    recent = rows[-SPEC["history"] :]
    for name, value in values.items():
        online.check(isfinite(value), "POINT")
        history = [
            (row["admitted"], row["distribution"]["models"][name]["error"])
            for row in recent
            if name in row.get("distribution", {}).get("models", {})
        ]
        errors = [x for _, x in history]
        scales = {}
        if (
            point["status"] == "FROZEN"
            and name == "original"
            and sigma is not None
            and isfinite(sigma)
            and sigma > 0
        ):
            scales["supplied"] = sigma
        if len(errors) >= 2 and point["status"] == "FROZEN":
            sd = pstdev(errors)
            weights = [2 ** ((time - at) / (SPEC["half_life_hours"] * HOUR)) for time, _ in history]
            w = sum(weights)
            if sd > 0 and w > 0:
                m = sum(a * b for a, b in zip(weights, errors, strict=True)) / w
                dynamic = sqrt(
                    sum(a * (b - m) ** 2 for a, b in zip(weights, errors, strict=True)) / w
                )
                scales["rolling"] = sd
                if dynamic > 0:
                    scales["decay"] = dynamic
        models[name] = dict(
            point=value,
            scales=scales,
            bias=mean(errors) if errors else None,
            n=len(errors),
            history=online.digest(history),
            previous=recent[-1]
            .get("distribution", {})
            .get("models", {})
            .get(name, {})
            .get("outside", {})
            if recent
            else {},
        )
    return dict(
        spec=online.digest(SPEC),
        scope=scope,
        at=at,
        forecast=receipt,
        consumption=before,
        models=models,
        authority="NONE",
    )


def score(z, sd, student):
    if student:
        a = atan(z / sqrt(3))
        pit = 0.5 + (a + 2 * sin(2 * a) / 3 + sin(4 * a) / 12) / pi
        density = 8 / (3 * pi * sqrt(3)) * (1 + z * z / 3) ** -3
        crps = z * (2 * pit - 1) + (3 + z * z) * density / 2 - 35 * sqrt(3) / (36 * pi)
    else:
        pit = erfc(-z / sqrt(2)) / 2
        crps = z * (2 * pit - 1) + 2 * exp(-z * z / 2) / sqrt(2 * pi) - 1 / sqrt(pi)
    return dict(
        pit=min(1.0, max(0.0, pit)),
        crps=online.scalar(crps * sd),
        bands={
            level: dict(inside=abs(z) <= q[student], width=2 * q[student] * sd)
            for level, q in SPEC["bands"].items()
        },
    )


def measure(frozen, target, prior):
    online.check(frozen["spec"] == online.digest(SPEC) and isfinite(target), "DISTRIBUTION")
    out = {}
    for name, item in frozen["models"].items():
        error = online.scalar(target - item["point"])
        estimates = {}
        outside = {}
        for key, sd in item["scales"].items():
            online.check(isfinite(sd) and sd > 0, "SCALE")
            z = online.scalar(error / sd)
            outside[key] = abs(z) > SPEC["bands"]["95"][0]
            estimates[key] = dict(
                z=z,
                side_3sigma=-1 if z < -3 else 1 if z > 3 else 0,
                consecutive_95=outside[key] and item["previous"].get(key, False),
                gaussian=score(z, sd, False),
                student5=score(z, sd, True),
            )
        hist = [
            (row["admitted"], row["distribution"]["models"][name]["error"])
            for row in list(prior.values())[-SPEC["history"] :]
            if name in row.get("distribution", {}).get("models", {})
        ]
        online.check(online.digest(hist) == item["history"], "ERROR_HISTORY")
        e = sorted(v for _, v in hist)
        n = len(e)
        empirical = None
        if n >= 2 and "rolling" in estimates:
            empirical = (
                mean(abs(x - error) for x in e)
                - sum((2 * i + 1 - n) * x for i, x in enumerate(e)) / n**2
            )
        out[name] = dict(
            status="SCORED" if estimates else "NO_VALID_SCALE",
            error=error,
            outside=outside,
            estimates=estimates,
            empirical_crps=empirical,
        )
    return dict(
        frozen=online.digest(frozen),
        models=out,
        consumption=frozen["consumption"],
        authority="NONE",
        profitability_claim_allowed=False,
    )
