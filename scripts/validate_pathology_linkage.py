"""Validate controlled image-to-specimen evidence against metadata and frozen partitions."""

from collections import Counter
from datetime import datetime
from pathlib import Path

from validate_classification_metadata import COLUMNS, _read_csv, validate_metadata_rows

LINK_COLUMNS = (
    "image_id", "patient_key", "exam_id", "lesion_group_id", "procedure_id",
    "frame_at", "procedure_at", "specimen_id", "pathology_at", "depth_label",
    "label_revision", "link_status", "site_id", "duplicate_group_id",
)
LINK_STATES = {"verified", "pending", "ambiguous", "post_procedure", "inadequate"}
ROLES = {"development", "calibration", "test"}


def timestamp(value):
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return result


def validate_linkage(metadata, links, partitions):
    roles = {}
    versions = set()
    for row in partitions:
        patient = row["patient_key"]
        if not patient.strip() or patient in roles or row["role"] not in ROLES:
            raise ValueError("invalid or repeated patient in frozen partition")
        roles[patient] = row["role"]
        versions.add(row["partition_version"])
    if len(versions) != 1 or "" in versions:
        raise ValueError("expected one frozen partition version")
    images = {row["image_id"]: row for row in metadata}
    if {row["patient_key"] for row in metadata} != roles.keys():
        raise ValueError("partition and metadata must cover the same patients")
    seen = set()
    identities = {}
    eligible = {}
    counts = Counter()

    def bind(field, key, value):
        if identities.setdefault((field, key), value) != value:
            raise ValueError(f"inconsistent {field} linkage")

    for row in links:
        image_id = row["image_id"]
        if image_id not in images or image_id in seen:
            raise ValueError("unknown or repeated linkage image")
        seen.add(image_id)
        meta = images[image_id]
        patient = row["patient_key"]
        if patient != meta["patient_key"] or row["lesion_group_id"] != meta["lesion_group_id"]:
            raise ValueError("linkage does not match metadata patient and lesion")
        role = roles[patient]
        duplicate = row["duplicate_group_id"]
        if duplicate not in {"", "unknown", "pending"}:
            bind("duplicate group partition", duplicate, role)
        state = row["link_status"]
        if state not in LINK_STATES:
            raise ValueError("invalid linkage disposition")
        counts[(role, state)] += 1
        if state != "verified":
            continue
        if any(row[field].strip().lower() in {"", "unknown", "pending"} for field in LINK_COLUMNS):
            raise ValueError("verified linkage requires complete source evidence")
        if not timestamp(row["frame_at"]) < timestamp(row["procedure_at"]) <= timestamp(row["pathology_at"]):
            raise ValueError("verified linkage has inconsistent clinical chronology")
        exam = row["exam_id"]
        lesion = row["lesion_group_id"]
        procedure = row["procedure_id"]
        specimen = row["specimen_id"]
        bind("exam", exam, (patient, row["site_id"]))
        bind("lesion", lesion, (patient, exam))
        bind("procedure", procedure, (patient, timestamp(row["procedure_at"])))
        bind("specimen", specimen, (lesion, procedure))
        bind("specimen revision", (specimen, row["label_revision"]),
             (row["depth_label"], timestamp(row["pathology_at"])))
        bind("lesion endpoint", lesion, row["depth_label"])
        if (meta["label_source"] not in {"pathology", "adjudication"}
                or row["depth_label"] not in {"Tis", "T1a", "T1b"}
                or any(row[k] != meta[k] for k in ("depth_label", "label_revision"))):
            raise ValueError("verified linkage disagrees with the pathology endpoint or version")
        if meta["quality_status"] == "usable":
            eligible[image_id] = {**row, "role": role, "partition_version": next(iter(versions)),
                                  "device_id": meta["device_id"], "run_id": meta["run_id"]}
    if seen != images.keys():
        raise ValueError("linkage requires a disposition for every candidate image")
    return eligible, counts


def load_linkage(candidates: Path, metadata: Path, linkage: Path, partitions: Path):
    _, candidates_rows = _read_csv(candidates, ("schema_version", "image_id", "patient_key", "width", "height"))
    _, metadata_rows = _read_csv(metadata, COLUMNS, exact_columns=True)
    validate_metadata_rows(metadata_rows, candidates_rows)
    _, links = _read_csv(linkage, LINK_COLUMNS)
    _, roles = _read_csv(partitions, ("patient_key", "role", "partition_version"))
    return validate_linkage(metadata_rows, links, roles)


def add_linkage_arguments(parser):
    for name in ("candidates", "metadata", "linkage", "partitions"):
        parser.add_argument(f"--{name}", required=True, type=Path)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    add_linkage_arguments(parser)
    args = parser.parse_args()
    try:
        eligible, counts = load_linkage(**vars(args))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    for (role, state), count in sorted(counts.items()):
        print(f"{role} {state} {count}")
    print(f"Eligible frames {len(eligible)}")
