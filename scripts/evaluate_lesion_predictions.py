"""Evaluate frozen frame predictions against verified pretreatment pathology linkage."""

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, logit

from validate_classification_metadata import _read_csv
from validate_pathology_linkage import add_linkage_arguments, load_linkage

PREDICTION_COLUMNS = ("image_id", "score", "latency_ms", "model_version")


def aggregate(eligible, predictions):
    """Average available scores per lesion, retaining missing scores as abstentions."""
    groups = defaultdict(list)
    score_by_image = {}
    latency = []
    versions = set()
    for row in predictions:
        image = row["image_id"]
        if image not in eligible or image in score_by_image:
            raise ValueError("prediction refers to an ineligible or repeated frame")
        score = float(row["score"]) if row["score"] else None
        duration = float(row["latency_ms"])
        if ((score is not None and not 0 <= score <= 1)
                or not np.isfinite(duration) or duration < 0):
            raise ValueError("invalid score or latency")
        score_by_image[image] = score
        latency.append(duration)
        versions.add(row["model_version"])
    if len(versions) != 1 or "" in versions:
        raise ValueError("predictions require one model version")
    for image, row in eligible.items():
        groups[row["lesion_group_id"]].append((image, row))
    lesions = []
    for lesion, frames in sorted(groups.items()):
        _, first = frames[0]
        scores = {image: score_by_image[image] for image, _ in frames
                  if score_by_image.get(image) is not None}
        devices = sorted({row["device_id"] or "unknown" for _, row in frames})
        lesions.append({
            "lesion_group_id": lesion,
            "patient_key": first["patient_key"],
            "role": first["role"],
            "site_id": first["site_id"],
            "devices": devices,
            "label": int(first["depth_label"] == "T1b"),
            "score": float(np.mean(list(scores.values()))) if scores else None,
            "representative_image_id": (
                min(scores, key=lambda image: (-scores[image], image)) if scores else None
            ),
        })
    return lesions, next(iter(versions)), dict(zip(("p50", "p95"), np.percentile(latency, [50, 95]).tolist()))


def fit_logistic(x, y, ridge):
    if len(set(y)) != 2 or np.ptp(x) == 0:
        return None

    def loss(params):
        z = params[0] + params[1] * x
        return np.mean(np.logaddexp(0, z) - y * z) + ridge * params[1] ** 2

    result = minimize(loss, [0.0, 1.0], method="BFGS")
    return result.x if result.success else None


def metrics(rows, threshold):
    scored = [row for row in rows if row["probability"] is not None]
    result = {"lesions": len(rows), "positive": sum(row["label"] for row in rows),
              "abstained": len(rows) - len(scored), "coverage": len(scored) / len(rows)}
    if not scored:
        return result
    y = np.array([row["label"] for row in scored])
    p = np.array([row["probability"] for row in scored])
    selected = p >= threshold
    tp = int(sum(selected & (y == 1)))
    tn = int(sum(~selected & (y == 0)))
    positives = int(y.sum())
    negatives = len(y) - positives
    order = np.argsort(-p)
    ranked_y = y[order]
    ranked_p = p[order]
    ends = np.r_[np.flatnonzero(ranked_p[:-1] != ranked_p[1:]), len(y) - 1]
    cumulative_tp = np.cumsum(ranked_y)[ends]
    average_precision = float(np.sum(np.diff(cumulative_tp, prepend=0) * cumulative_tp / (ends + 1)) / positives) if positives else None
    result.update(
        sensitivity=tp / positives if positives else None,
        specificity=tn / negatives if negatives else None,
        average_precision=average_precision,
        brier=float(np.mean((p - y) ** 2)),
    )
    return result


def evaluate(lesions, threshold, dca_thresholds, bootstrap=1000, seed=0, usual_care=None):
    if (not 0 < threshold < 1 or bootstrap < 1
            or any(not 0 < cutoff < 1 for cutoff in dca_thresholds)):
        raise ValueError("thresholds must be between zero and one and bootstrap must be positive")
    calibration = [r for r in lesions if r["role"] == "calibration" and r["score"] is not None]
    test = [dict(r) for r in lesions if r["role"] == "test"]
    if not calibration or not test:
        raise ValueError("calibration and test lesions are required")
    x = logit(np.clip([r["score"] for r in calibration], 1e-6, 1 - 1e-6))
    y = np.array([r["label"] for r in calibration])
    params = fit_logistic(x, y, ridge=0.001)
    if params is None or params[1] <= 0:
        raise ValueError("calibration set cannot support a positive-slope calibration")
    for row in test:
        score = row["score"]
        row["probability"] = (None if score is None else
                              float(expit(params[0] + params[1] * logit(np.clip(score, 1e-6, 1 - 1e-6)))))
    by_patient = defaultdict(list)
    domains = defaultdict(list)
    for row in test:
        by_patient[row["patient_key"]].append(row)
        domains[("site", row["site_id"])].append(row)
        for device in row["devices"]:
            domains[("device", device)].append(row)
    rng = np.random.default_rng(seed)
    patients = sorted(by_patient)
    estimates = []
    for _ in range(bootstrap):
        sample = [row for patient in rng.choice(patients, size=len(patients)) for row in by_patient[patient]]
        estimates.append(metrics(sample, threshold))
    intervals = {}
    for metric in ("sensitivity", "specificity", "average_precision", "brier", "coverage"):
        values = [entry[metric] for entry in estimates if entry.get(metric) is not None]
        intervals[metric] = {"replicates": len(values),
                             "ci95": np.percentile(values, [2.5, 97.5]).tolist() if values else None}
    scored = [r for r in test if r["probability"] is not None]
    probabilities = np.array([r["probability"] for r in scored])
    labels = np.array([r["label"] for r in scored])
    reliability = []
    for lower, upper in zip(np.linspace(0, 0.9, 10), np.linspace(0.1, 1, 10)):
        mask = (probabilities >= lower) & ((probabilities < upper) | (probabilities == upper if upper == 1 else False))
        if mask.any():
            reliability.append({"n": int(mask.sum()), "mean_probability": float(probabilities[mask].mean()),
                                "observed_rate": float(labels[mask].mean())})
    calibration_fit = (fit_logistic(logit(np.clip(probabilities, 1e-6, 1 - 1e-6)), labels, ridge=0)
                       if scored else None)
    if usual_care is not None and set(usual_care) != {r["lesion_group_id"] for r in test}:
        raise ValueError("usual care decisions must cover the evaluated test lesions exactly")
    dca = []
    for cutoff in dca_thresholds:
        # Abstention routes to manual review, so it incurs the same referral cost.
        referred = [r for r in test if r["probability"] is None or r["probability"] >= cutoff]
        prevalence = sum(r["label"] for r in test) / len(test)
        tp = sum(r["label"] for r in referred)
        penalty = cutoff / (1 - cutoff)
        point = {"threshold": cutoff, "model": (tp - penalty * (len(referred) - tp)) / len(test),
                 "review_all": prevalence - (1 - prevalence) * penalty, "review_none": 0.0}
        if usual_care is not None:
            tp_standard = sum(r["label"] for r in test if usual_care[r["lesion_group_id"]])
            point["usual_care"] = (tp_standard - penalty * (sum(usual_care.values()) - tp_standard)) / len(test)
        dca.append(point)
    return {
        "endpoint": "T1b vs Tis/T1a",
        "threshold": threshold,
        "calibrator": {"intercept": float(params[0]), "slope": float(params[1])},
        "metrics": metrics(test, threshold),
        "patient_bootstrap_ci": intervals,
        "test_calibration_intercept_slope": calibration_fit.tolist() if calibration_fit is not None else None,
        "calibration_curve": reliability,
        "domains": [{"field": field, "value": value, **metrics(rows, threshold)}
                    for (field, value), rows in sorted(domains.items())],
        "dca_scope": "observed eligible test cohort; clinical interpretation requires representative prevalence",
        "dca": dca,
        "test_lesions": test,
    }


def select_holdout(lesions, field, value):
    def matches(row):
        return row["site_id"] == value if field == "site" else value in row["devices"]

    if any(matches(row) for row in lesions if row["role"] in {"development", "calibration"}):
        raise ValueError(f"{field} holdout is present in development or calibration")
    return [row for row in lesions if row["role"] != "test" or matches(row)]


def load_usual_care(path):
    _, rows = _read_csv(path, ("lesion_group_id", "refer"))
    decisions = {}
    for row in rows:
        lesion = row["lesion_group_id"]
        if lesion in decisions or row["refer"] not in {"0", "1"}:
            raise ValueError("usual care requires one binary referral decision per lesion")
        decisions[lesion] = row["refer"] == "1"
    return decisions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_linkage_arguments(parser)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--threshold", type=float, required=True)
    parser.add_argument("--dca-thresholds", type=float, nargs="+", required=True)
    holdouts = parser.add_mutually_exclusive_group()
    holdouts.add_argument("--holdout-site")
    holdouts.add_argument("--holdout-device")
    parser.add_argument("--usual-care", type=Path)
    parser.add_argument("--bootstrap", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    try:
        input_names = ("candidates", "metadata", "linkage", "partitions")
        eligible, dispositions = load_linkage(*(getattr(args, name) for name in input_names))
        _, predictions = _read_csv(args.predictions, PREDICTION_COLUMNS)
        lesions, model, latency = aggregate(eligible, predictions)
        holdout = None
        if args.holdout_site or args.holdout_device:
            field = "site" if args.holdout_site else "device"
            value = args.holdout_site or args.holdout_device
            lesions = select_holdout(lesions, field, value)
            holdout = {"field": field, "value": value}
        usual_care = load_usual_care(args.usual_care) if args.usual_care else None
        report = evaluate(lesions, args.threshold, args.dca_thresholds, args.bootstrap, args.seed, usual_care)
        if args.usual_care:
            input_names = (*input_names, "usual_care")

        report.update(
            model_version=model,
            holdout=holdout,
            partition_version=next(iter(eligible.values()))["partition_version"],
            metadata_run_id=next(iter(eligible.values()))["run_id"],
            linkage_dispositions=[{"role": role, "state": state, "frames": n}
                                  for (role, state), n in sorted(dispositions.items())],
            frame_inference_latency_ms=latency,
            input_sha256={name: hashlib.sha256(getattr(args, name).read_bytes()).hexdigest()
                          for name in (*input_names, "predictions")},
            bootstrap_seed=args.seed,
        )
        serialized = json.dumps(report, indent=2, allow_nan=False)
        with args.output.open("x", encoding="utf-8") as output:
            output.write(serialized + "\n")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
