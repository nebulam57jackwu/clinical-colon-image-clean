import csv
import tempfile
import unittest
from pathlib import Path

from scripts.classification_partitions import (
    assign_patient_partitions,
    build_partitions,
)


class ClassificationPartitionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.candidate_rows = [
            {"image_id": f"IMG-{index}", "patient_key": f"PAT-{index // 2}"}
            for index in range(12)
        ]

    def test_deterministic_patient_disjoint_three_way_partition(self) -> None:
        first = build_partitions(self.candidate_rows, "split-v1", 20260917)
        second = build_partitions(self.candidate_rows, "split-v1", 20260917)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 6)

        by_role = {
            role: {row["patient_key"] for row in first if row["role"] == role}
            for role in ("development", "calibration", "test")
        }
        self.assertEqual(set().union(*by_role.values()), {f"PAT-{i}" for i in range(6)})
        self.assertEqual(sum(len(patients) for patients in by_role.values()), 6)
        for left_role, left_patients in by_role.items():
            for right_role, right_patients in by_role.items():
                if left_role != right_role:
                    self.assertTrue(left_patients.isdisjoint(right_patients))

    def test_sidecar_validates_lesion_group_patient_consistency(self) -> None:
        sidecar = [
            {**row, "lesion_group_id": "LESION-0" if row["patient_key"] == "PAT-0" else ""}
            for row in self.candidate_rows
        ]
        rows = build_partitions(
            self.candidate_rows,
            "split-v1",
            20260917,
            classification_rows=sidecar,
        )
        self.assertEqual(len(rows), 6)

        sidecar[2]["lesion_group_id"] = "LESION-0"
        with self.assertRaises(ValueError):
            build_partitions(
                self.candidate_rows,
                "split-v1",
                20260917,
                classification_rows=sidecar,
            )

    def test_sidecar_must_cover_candidates_exactly(self) -> None:
        with self.assertRaisesRegex(ValueError, "cover candidates exactly"):
            build_partitions(
                self.candidate_rows,
                "split-v1",
                20260917,
                classification_rows=[self.candidate_rows[0]],
            )

    def test_writer_refuses_overwrite_and_writes_contract_columns(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            candidates = root / "candidates.csv"
            output = root / "partitions.csv"
            with candidates.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=("image_id", "patient_key"))
                writer.writeheader()
                writer.writerows(self.candidate_rows)

            count = assign_patient_partitions(
                candidates,
                output,
                "split-v1",
                20260917,
            )
            self.assertEqual(count, 6)
            with output.open(newline="", encoding="utf-8") as handle:
                reader = csv.DictReader(handle)
                self.assertEqual(reader.fieldnames, [
                    "patient_key", "role", "partition_version", "seed"
                ])
                rows = list(reader)
            self.assertEqual(len(rows), 6)
            with self.assertRaises(FileExistsError):
                assign_patient_partitions(candidates, output, "split-v2", 20260918)


if __name__ == "__main__":
    unittest.main()
