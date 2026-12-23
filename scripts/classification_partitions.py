"""Create a deterministic patient-level partition for classification experiments.

The input candidates and optional classification sidecar are read only.  The
output contains pseudonymous patient keys and no image paths or labels.  This
module intentionally does not infer lesion groups, modalities, or labels from
file names or paths.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import math
import os
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path

ROLES = ("development", "calibration", "test")
PARTITION_COLUMNS = ("patient_key", "role", "partition_version", "seed")
UNKNOWN_GROUP_VALUES = {"", "unknown", "pending"}


def _read_csv(path: Path, required_columns: Iterable[str]) -> list[dict[str, str]]:
    if not path.is_file():
        raise FileNotFoundError(path)
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        missing = [column for column in required_columns if column not in fieldnames]
        if missing:
            raise ValueError(f"Missing required columns in {path}: {', '.join(missing)}")
        return [dict(row) for row in reader]


def _require_nonempty(value: str | None, field: str, row_number: int) -> str:
    normalized = (value or "").strip()
    if not normalized:
        raise ValueError(f"Empty {field} at CSV row {row_number}")
    return normalized


def _candidate_patients(rows: list[Mapping[str, str]]) -> dict[str, str]:
    image_to_patient: dict[str, str] = {}
    for row_number, row in enumerate(rows, start=2):
        image_id = _require_nonempty(row.get("image_id"), "image_id", row_number)
        patient_key = _require_nonempty(row.get("patient_key"), "patient_key", row_number)
        if image_id in image_to_patient:
            raise ValueError(f"Duplicate image_id in candidates: {image_id}")
        image_to_patient[image_id] = patient_key
    if not image_to_patient:
        raise ValueError("Candidates CSV is empty")
    return image_to_patient


def _validate_sidecar(
    rows: list[Mapping[str, str]],
    image_to_patient: Mapping[str, str],
) -> None:
    sidecar_patients: dict[str, str] = {}
    lesion_to_patient: dict[str, str] = {}
    for row_number, row in enumerate(rows, start=2):
        image_id = _require_nonempty(row.get("image_id"), "image_id", row_number)
        patient_key = _require_nonempty(row.get("patient_key"), "patient_key", row_number)
        if image_id in sidecar_patients:
            raise ValueError(f"Duplicate image_id in classification sidecar: {image_id}")
        if image_id not in image_to_patient:
            raise ValueError(f"Sidecar image_id is absent from candidates: {image_id}")
        if image_to_patient[image_id] != patient_key:
            raise ValueError(f"Patient mismatch for image_id: {image_id}")
        sidecar_patients[image_id] = patient_key

        lesion_group_id = (row.get("lesion_group_id") or "").strip()
        if lesion_group_id.lower() in UNKNOWN_GROUP_VALUES:
            continue
        previous_patient = lesion_to_patient.setdefault(lesion_group_id, patient_key)
        if previous_patient != patient_key:
            raise ValueError(
                f"lesion_group_id maps to multiple patient keys: {lesion_group_id}"
            )

    expected = set(image_to_patient)
    actual = set(sidecar_patients)
    if actual != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        detail: list[str] = []
        if missing:
            detail.append(f"missing image_ids={len(missing)}")
        if extra:
            detail.append(f"extra image_ids={len(extra)}")
        raise ValueError("Classification sidecar must cover candidates exactly (" + ", ".join(detail) + ")")


def _stable_patient_order(patient_keys: Iterable[str], seed: int) -> list[str]:
    return sorted(
        set(patient_keys),
        key=lambda patient_key: (
            hashlib.sha256(f"{seed}\0{patient_key}".encode()).hexdigest(),
            patient_key,
        ),
    )


def _allocate_counts(patient_count: int, fractions: Mapping[str, float]) -> dict[str, int]:
    if patient_count < len(ROLES):
        raise ValueError("At least three unique patients are required for three partitions")
    if any(not math.isfinite(fractions[role]) or fractions[role] <= 0 for role in ROLES):
        raise ValueError("All partition fractions must be finite and greater than zero")
    if not math.isclose(sum(fractions.values()), 1.0, rel_tol=0.0, abs_tol=1e-9):
        raise ValueError("Partition fractions must sum to 1.0")

    exact = {role: patient_count * fractions[role] for role in ROLES}
    counts = {role: math.floor(exact[role]) for role in ROLES}
    remaining = patient_count - sum(counts.values())

    # A three-way baseline must have all roles represented.  Use remaining
    # patients for empty roles before applying largest-remainder allocation.
    for role in sorted(ROLES, key=lambda item: (-fractions[item], ROLES.index(item))):
        if counts[role] == 0 and remaining:
            counts[role] += 1
            remaining -= 1

    remainders = {role: exact[role] - math.floor(exact[role]) for role in ROLES}
    for role in sorted(ROLES, key=lambda item: (-remainders[item], ROLES.index(item))):
        if remaining == 0:
            break
        counts[role] += 1
        remaining -= 1
    if remaining != 0 or any(counts[role] == 0 for role in ROLES):
        raise AssertionError("Could not allocate all patients to non-empty partitions")
    return counts


def build_partitions(
    candidate_rows: list[Mapping[str, str]],
    partition_version: str,
    seed: int,
    development_fraction: float = 0.6,
    calibration_fraction: float = 0.2,
    test_fraction: float = 0.2,
    classification_rows: list[Mapping[str, str]] | None = None,
) -> list[dict[str, str]]:
    """Build stable patient assignments from CSV-shaped rows."""
    partition_version = partition_version.strip()
    if not partition_version:
        raise ValueError("partition_version must not be empty")
    image_to_patient = _candidate_patients(candidate_rows)
    if classification_rows is not None:
        _validate_sidecar(classification_rows, image_to_patient)

    fractions = {
        "development": development_fraction,
        "calibration": calibration_fraction,
        "test": test_fraction,
    }
    patient_order = _stable_patient_order(image_to_patient.values(), seed)
    counts = _allocate_counts(len(patient_order), fractions)

    assignments: dict[str, str] = {}
    cursor = 0
    for role in ROLES:
        for patient_key in patient_order[cursor : cursor + counts[role]]:
            assignments[patient_key] = role
        cursor += counts[role]

    return [
        {
            "patient_key": patient_key,
            "role": assignments[patient_key],
            "partition_version": partition_version,
            "seed": str(seed),
        }
        for patient_key in sorted(assignments)
    ]


def _write_no_overwrite(output_path: Path, rows: list[Mapping[str, str]]) -> None:
    output_path = output_path.expanduser().resolve()
    if output_path.exists():
        raise FileExistsError(f"Refusing to overwrite existing output: {output_path}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            dir=output_path.parent,
            prefix=f".{output_path.name}.",
            suffix=".tmp",
            delete=False,
            newline="",
            encoding="utf-8",
        ) as handle:
            temporary_path = Path(handle.name)
            writer = csv.DictWriter(handle, fieldnames=PARTITION_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary_path, output_path)
        except FileExistsError as exc:
            raise FileExistsError(
                f"Refusing to overwrite existing output: {output_path}"
            ) from exc
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def assign_patient_partitions(
    candidates_path: Path,
    output_path: Path,
    partition_version: str,
    seed: int,
    classification_metadata_path: Path | None = None,
    development_fraction: float = 0.6,
    calibration_fraction: float = 0.2,
    test_fraction: float = 0.2,
) -> int:
    """Read candidates and write a patient partition, returning patient count."""
    candidate_rows = _read_csv(candidates_path, ("image_id", "patient_key"))
    classification_rows = None
    if classification_metadata_path is not None:
        classification_rows = _read_csv(
            classification_metadata_path, ("image_id", "patient_key")
        )
    rows = build_partitions(
        candidate_rows,
        partition_version,
        seed,
        development_fraction,
        calibration_fraction,
        test_fraction,
        classification_rows,
    )
    _write_no_overwrite(output_path, rows)
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", type=Path, required=True)
    parser.add_argument("--classification-metadata", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--partition-version", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--development-fraction", type=float, default=0.6)
    parser.add_argument("--calibration-fraction", type=float, default=0.2)
    parser.add_argument("--test-fraction", type=float, default=0.2)
    args = parser.parse_args()
    count = assign_patient_partitions(
        args.candidates,
        args.output,
        args.partition_version,
        args.seed,
        args.classification_metadata,
        args.development_fraction,
        args.calibration_fraction,
        args.test_fraction,
    )
    print(f"Assigned {count} patients to {args.output}")


if __name__ == "__main__":
    main()
