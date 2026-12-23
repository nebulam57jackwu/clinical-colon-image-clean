"""Validate a classification metadata v0.2 sidecar against v0.1 candidates."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path

SCHEMA_VERSION = "0.2"
CANDIDATE_SCHEMA_VERSION = "0.1"
COLUMNS = (
    "schema_version",
    "run_id",
    "image_id",
    "patient_key",
    "lesion_group_id",
    "frame_group_id",
    "modality",
    "magnification",
    "device_id",
    "roi_source",
    "roi_box_xyxy",
    "quality_status",
    "quality_reason_codes",
    "depth_label",
    "label_source",
    "label_revision",
)

UNKNOWN_PENDING = {"unknown", "pending"}
MODALITIES = {"WLI", "NBI", "IEE", "chromo", *UNKNOWN_PENDING}
MAGNIFICATIONS = {"non_magnified", "magnified", *UNKNOWN_PENDING}
ROI_SOURCES = {"full_fov", "expert_box", "model_proposal", *UNKNOWN_PENDING}
QUALITY_STATUSES = {"usable", "exclude", "uncertain", *UNKNOWN_PENDING}
DEPTH_LABELS = {"Tis", "T1a", "T1b", *UNKNOWN_PENDING}
REAL_DEPTH_LABELS = {"Tis", "T1a", "T1b"}
REAL_LABEL_SOURCES = {"pathology", "expert_review", "adjudication"}
LABEL_SOURCES = REAL_LABEL_SOURCES | UNKNOWN_PENDING


def _clean(value: str | None) -> str:
    return (value or "").strip()


def _error(field: str, row_number: int, message: str) -> ValueError:
    return ValueError(f"row {row_number} {field}: {message}")


def _read_csv(path: Path, required_columns: Iterable[str], exact_columns: bool = False) -> tuple[list[str], list[dict[str, str]]]:
    if not path.is_file():
        raise FileNotFoundError(path)
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        if len(fieldnames) != len(set(fieldnames)):
            raise ValueError(f"Duplicate CSV columns in {path}")
        required = set(required_columns)
        missing = sorted(required - set(fieldnames))
        if missing:
            raise ValueError(f"Missing columns in {path}: {', '.join(missing)}")
        if exact_columns and fieldnames != list(required_columns):
            raise ValueError(
                f"Classification metadata columns must be exactly: {','.join(COLUMNS)}"
            )
        rows: list[dict[str, str]] = []
        for row_number, row in enumerate(reader, start=2):
            if None in row:
                raise ValueError(
                    f"Malformed CSV row {row_number} in {path}: unexpected extra fields"
                )
            missing_values = [column for column in fieldnames if row.get(column) is None]
            if missing_values:
                raise ValueError(
                    f"Malformed CSV row {row_number} in {path}: missing fields"
                )
            rows.append(dict(row))
        return fieldnames, rows


def _required(row: Mapping[str, str], field: str, row_number: int) -> str:
    value = _clean(row.get(field))
    if not value:
        raise _error(field, row_number, "must not be blank")
    return value


def _optional_identifier(row: Mapping[str, str], field: str, row_number: int) -> str:
    value = _clean(row.get(field))
    if value in UNKNOWN_PENDING or not value:
        return value
    if any(character.isspace() or ord(character) < 32 for character in value):
        raise _error(field, row_number, "identifier must not contain whitespace/control characters")
    return value


def _enum(row: Mapping[str, str], field: str, allowed: set[str], row_number: int) -> str:
    value = _required(row, field, row_number)
    if value not in allowed:
        raise _error(field, row_number, f"invalid value {value!r}")
    return value


def _positive_dimension(value: str | None, field: str, row_number: int) -> int | None:
    value = _clean(value)
    if not value:
        return None
    try:
        dimension = int(value)
    except ValueError as exc:
        raise _error(field, row_number, "must be a positive integer") from exc
    if dimension <= 0 or str(dimension) != value:
        raise _error(field, row_number, "must be a positive integer")
    return dimension


def _parse_roi_box(value: str, width: int | None, height: int | None, row_number: int) -> list[float]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise _error("roi_box_xyxy", row_number, "must be a JSON array of four numbers") from exc
    if not isinstance(parsed, list) or len(parsed) != 4:
        raise _error("roi_box_xyxy", row_number, "must be a JSON array of four numbers")
    if any(isinstance(item, bool) or not isinstance(item, (int, float)) for item in parsed):
        raise _error("roi_box_xyxy", row_number, "coordinates must be numbers")
    box = [float(item) for item in parsed]
    if not all(math.isfinite(item) for item in box):
        raise _error("roi_box_xyxy", row_number, "coordinates must be finite")
    x1, y1, x2, y2 = box
    if not (0 <= x1 < x2 and 0 <= y1 < y2):
        raise _error("roi_box_xyxy", row_number, "must satisfy x1<x2 and y1<y2 within non-negative pixels")
    if width is None or height is None:
        raise _error("roi_box_xyxy", row_number, "candidate width and height are required for bounds checking")
    if x2 > width or y2 > height:
        raise _error("roi_box_xyxy", row_number, "must be within candidate image bounds")
    return box


def _validate_reason_codes(row: Mapping[str, str], status: str, row_number: int) -> None:
    value = _clean(row.get("quality_reason_codes"))
    if value in {"", *UNKNOWN_PENDING}:
        if status == "exclude":
            raise _error("quality_reason_codes", row_number, "exclude requires a non-empty JSON array")
        return
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise _error("quality_reason_codes", row_number, "must be a JSON array of strings") from exc
    if not isinstance(parsed, list) or any(not isinstance(item, str) or not item.strip() for item in parsed):
        raise _error("quality_reason_codes", row_number, "must be a JSON array of non-empty strings")
    if status == "exclude" and not parsed:
        raise _error("quality_reason_codes", row_number, "exclude requires a non-empty JSON array")


def _validate_label_provenance(row: Mapping[str, str], row_number: int) -> None:
    depth_label = _enum(row, "depth_label", DEPTH_LABELS, row_number)
    label_source = _enum(row, "label_source", LABEL_SOURCES, row_number)
    label_revision = _required(row, "label_revision", row_number)
    if depth_label in REAL_DEPTH_LABELS:
        if label_source not in REAL_LABEL_SOURCES:
            raise _error("label_source", row_number, "real depth labels require real provenance")
        if label_revision in UNKNOWN_PENDING:
            raise _error("label_revision", row_number, "real depth labels require a real revision")
    else:
        if label_source not in UNKNOWN_PENDING or label_revision not in UNKNOWN_PENDING:
            raise _error(
                "label_source",
                row_number,
                "unknown/pending depth labels require unknown/pending provenance",
            )


def _validate_candidates(rows: list[Mapping[str, str]]) -> dict[str, dict[str, str]]:
    if not rows:
        raise ValueError("Candidates CSV is empty")
    by_image: dict[str, dict[str, str]] = {}
    for row_number, row in enumerate(rows, start=2):
        image_id = _required(row, "image_id", row_number)
        if image_id in by_image:
            raise _error("image_id", row_number, f"duplicate image_id {image_id!r}")
        if _clean(row.get("schema_version")) != CANDIDATE_SCHEMA_VERSION:
            raise _error("schema_version", row_number, f"must be {CANDIDATE_SCHEMA_VERSION!r}")
        patient_key = _required(row, "patient_key", row_number)
        if patient_key in UNKNOWN_PENDING:
            raise _error("patient_key", row_number, "must be a real pseudonymous candidate key")
        _positive_dimension(row.get("width"), "width", row_number)
        _positive_dimension(row.get("height"), "height", row_number)
        by_image[image_id] = dict(row)
    return by_image


def validate_metadata_rows(
    metadata_rows: list[Mapping[str, str]],
    candidate_rows: list[Mapping[str, str]],
) -> int:
    """Validate rows and return the number of covered candidate images."""
    candidates = _validate_candidates(candidate_rows)
    if not metadata_rows:
        raise ValueError("Classification metadata is empty and cannot cover candidates")

    metadata_ids: set[str] = set()
    lesion_to_patients: dict[str, set[str]] = defaultdict(set)
    frame_to_patients: dict[str, set[str]] = defaultdict(set)
    run_ids: set[str] = set()
    for row_number, row in enumerate(metadata_rows, start=2):
        schema_version = _required(row, "schema_version", row_number)
        if schema_version != SCHEMA_VERSION:
            raise _error("schema_version", row_number, f"must be {SCHEMA_VERSION!r}")
        run_ids.add(_required(row, "run_id", row_number))
        image_id = _required(row, "image_id", row_number)
        if image_id in metadata_ids:
            raise _error("image_id", row_number, f"duplicate image_id {image_id!r}")
        metadata_ids.add(image_id)
        if image_id not in candidates:
            raise _error("image_id", row_number, "is not present in candidates")

        patient_key = _required(row, "patient_key", row_number)
        if patient_key in UNKNOWN_PENDING:
            raise _error("patient_key", row_number, "must be a real pseudonymous candidate key")
        candidate_patient = _required(candidates[image_id], "patient_key", row_number)
        if patient_key != candidate_patient:
            raise _error("patient_key", row_number, "does not match candidates")

        lesion_group_id = _optional_identifier(row, "lesion_group_id", row_number)
        if lesion_group_id not in {"", *UNKNOWN_PENDING}:
            lesion_to_patients[lesion_group_id].add(patient_key)
        frame_group_id = _optional_identifier(row, "frame_group_id", row_number)
        if frame_group_id not in {"", *UNKNOWN_PENDING}:
            frame_to_patients[frame_group_id].add(patient_key)
        _optional_identifier(row, "device_id", row_number)

        _enum(row, "modality", MODALITIES, row_number)
        _enum(row, "magnification", MAGNIFICATIONS, row_number)
        roi_source = _enum(row, "roi_source", ROI_SOURCES, row_number)
        roi_box = _clean(row.get("roi_box_xyxy"))
        if roi_source in {"full_fov", *UNKNOWN_PENDING}:
            if roi_box:
                raise _error("roi_box_xyxy", row_number, "must be blank when roi_source has no box")
        elif not roi_box:
            raise _error("roi_box_xyxy", row_number, "is required for a boxed ROI source")
        else:
            width = _positive_dimension(candidates[image_id].get("width"), "width", row_number)
            height = _positive_dimension(candidates[image_id].get("height"), "height", row_number)
            _parse_roi_box(roi_box, width, height, row_number)

        quality_status = _enum(row, "quality_status", QUALITY_STATUSES, row_number)
        _validate_reason_codes(row, quality_status, row_number)
        _validate_label_provenance(row, row_number)

    if len(run_ids) != 1:
        raise ValueError("run_id must be identical for every metadata row")
    missing = set(candidates) - metadata_ids
    extra = metadata_ids - set(candidates)
    if missing or extra:
        details = []
        if missing:
            details.append(f"missing image_ids={len(missing)}")
        if extra:
            details.append(f"extra image_ids={len(extra)}")
        raise ValueError("Classification metadata must cover candidates exactly (" + ", ".join(details) + ")")
    for field, groups in (("lesion_group_id", lesion_to_patients), ("frame_group_id", frame_to_patients)):
        cross_patient = [group_id for group_id, patients in groups.items() if len(patients) > 1]
        if cross_patient:
            raise ValueError(f"{field} maps to multiple patient keys: {len(cross_patient)} group(s)")
    return len(metadata_ids)


def validate_metadata_files(metadata_path: Path, candidates_path: Path) -> int:
    _, candidate_rows = _read_csv(
        candidates_path,
        ("schema_version", "image_id", "patient_key", "width", "height"),
    )
    fieldnames, metadata_rows = _read_csv(metadata_path, COLUMNS, exact_columns=True)
    if fieldnames != list(COLUMNS):
        raise ValueError("Unexpected classification metadata column order")
    return validate_metadata_rows(metadata_rows, candidate_rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    args = parser.parse_args()
    try:
        count = validate_metadata_files(args.metadata, args.candidates)
    except (FileNotFoundError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Validated classification metadata for {count} candidate images")


if __name__ == "__main__":
    main()
