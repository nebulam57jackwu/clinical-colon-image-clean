import csv
import json
import tempfile
import unittest
from pathlib import Path

from scripts.validate_classification_metadata import (
    COLUMNS,
    _read_csv,
    validate_metadata_files,
    validate_metadata_rows,
)


class ClassificationMetadataTests(unittest.TestCase):
    def setUp(self) -> None:
        self.candidates = [
            {
                "schema_version": "0.1",
                "image_id": f"IMG-{index}",
                "patient_key": f"PAT-{index // 2}",
                "width": "100",
                "height": "80",
            }
            for index in range(6)
        ]

    def metadata_row(self, index: int, **overrides: str) -> dict[str, str]:
        row = {
            "schema_version": "0.2",
            "run_id": "synthetic-run",
            "image_id": f"IMG-{index}",
            "patient_key": f"PAT-{index // 2}",
            "lesion_group_id": "LESION-0" if index < 2 else "unknown",
            "frame_group_id": "FRAME-0" if index < 2 else "pending",
            "modality": "WLI",
            "magnification": "non_magnified",
            "device_id": "DEVICE-SYNTHETIC",
            "roi_source": "expert_box",
            "roi_box_xyxy": json.dumps([10, 10, 90, 70]),
            "quality_status": "usable",
            "quality_reason_codes": "[]",
            "depth_label": "pending",
            "label_source": "pending",
            "label_revision": "pending",
        }
        row.update(overrides)
        return row

    def test_valid_sidecar_covers_every_candidate(self) -> None:
        rows = [self.metadata_row(index) for index in range(6)]
        self.assertEqual(validate_metadata_rows(rows, self.candidates), 6)

    def test_blank_public_template_has_schema_header_only(self) -> None:
        template = Path(__file__).parents[1] / "templates/classification_metadata.csv.example"
        with template.open(newline="", encoding="utf-8") as handle:
            reader = csv.reader(handle)
            self.assertEqual(next(reader), list(COLUMNS))
            self.assertIsNone(next(reader, None))

    def test_missing_or_extra_image_ids_fail_exact_coverage(self) -> None:
        rows = [self.metadata_row(index) for index in range(5)]
        with self.assertRaisesRegex(ValueError, "cover candidates exactly"):
            validate_metadata_rows(rows, self.candidates)

        rows = [self.metadata_row(index) for index in range(6)]
        rows[-1]["image_id"] = "IMG-EXTRA"
        with self.assertRaisesRegex(ValueError, "not present in candidates"):
            validate_metadata_rows(rows, self.candidates)

    def test_patient_join_and_duplicate_image_id_fail(self) -> None:
        rows = [self.metadata_row(index) for index in range(6)]
        rows[1]["patient_key"] = "PAT-WRONG"
        with self.assertRaisesRegex(ValueError, "does not match candidates"):
            validate_metadata_rows(rows, self.candidates)

        rows = [self.metadata_row(index) for index in range(6)]
        rows[1]["image_id"] = rows[0]["image_id"]
        with self.assertRaisesRegex(ValueError, "duplicate image_id"):
            validate_metadata_rows(rows, self.candidates)

    def test_real_lesion_group_cannot_cross_patients(self) -> None:
        rows = [self.metadata_row(index) for index in range(6)]
        rows[2]["lesion_group_id"] = "LESION-0"
        with self.assertRaisesRegex(ValueError, "lesion_group_id maps to multiple"):
            validate_metadata_rows(rows, self.candidates)

    def test_real_frame_group_cannot_cross_patients(self) -> None:
        rows = [self.metadata_row(index) for index in range(6)]
        rows[2]["frame_group_id"] = "FRAME-0"
        with self.assertRaisesRegex(ValueError, "frame_group_id maps to multiple"):
            validate_metadata_rows(rows, self.candidates)

    def test_unknown_and_pending_states_are_legal(self) -> None:
        rows = [
            self.metadata_row(
                index,
                lesion_group_id="unknown",
                frame_group_id="pending",
                modality="unknown",
                magnification="pending",
                device_id="unknown",
                roi_source="unknown",
                roi_box_xyxy="",
                quality_status="pending",
                quality_reason_codes="pending",
                depth_label="unknown",
                label_source="unknown",
                label_revision="unknown",
            )
            for index in range(6)
        ]
        self.assertEqual(validate_metadata_rows(rows, self.candidates), 6)

    def test_invalid_enum_and_quality_reason_codes_fail(self) -> None:
        rows = [self.metadata_row(index) for index in range(6)]
        rows[0]["modality"] = "guessed_from_filename"
        with self.assertRaisesRegex(ValueError, "invalid value"):
            validate_metadata_rows(rows, self.candidates)

        rows = [self.metadata_row(index) for index in range(6)]
        rows[0]["quality_reason_codes"] = "not-json"
        with self.assertRaisesRegex(ValueError, "JSON array"):
            validate_metadata_rows(rows, self.candidates)

    def test_roi_format_source_and_bounds_are_enforced(self) -> None:
        rows = [self.metadata_row(index) for index in range(6)]
        rows[0]["roi_box_xyxy"] = "[1, 2, 3]"
        with self.assertRaisesRegex(ValueError, "four numbers"):
            validate_metadata_rows(rows, self.candidates)

        rows = [self.metadata_row(index) for index in range(6)]
        rows[0]["roi_box_xyxy"] = "[10, 10, 101, 70]"
        with self.assertRaisesRegex(ValueError, "image bounds"):
            validate_metadata_rows(rows, self.candidates)

        rows = [self.metadata_row(index) for index in range(6)]
        rows[0]["roi_source"] = "full_fov"
        rows[0]["roi_box_xyxy"] = "[10, 10, 90, 70]"
        with self.assertRaisesRegex(ValueError, "must be blank"):
            validate_metadata_rows(rows, self.candidates)

        rows = [self.metadata_row(index) for index in range(6)]
        rows[0]["roi_box_xyxy"] = "[0, 0, 100, 80]"
        self.assertEqual(validate_metadata_rows(rows, self.candidates), 6)

        for invalid_box, message in (
            ("[-1, 0, 50, 50]", "non-negative"),
            ("[NaN, 0, 50, 50]", "finite"),
            ("[0, 0, Infinity, 50]", "finite"),
        ):
            rows = [self.metadata_row(index) for index in range(6)]
            rows[0]["roi_box_xyxy"] = invalid_box
            with self.subTest(invalid_box=invalid_box):
                with self.assertRaisesRegex(ValueError, message):
                    validate_metadata_rows(rows, self.candidates)

    def test_candidate_schema_and_dimensions_are_checked(self) -> None:
        candidates = [dict(row) for row in self.candidates]
        candidates[0]["schema_version"] = "0.2"
        with self.assertRaisesRegex(ValueError, "must be '0.1'"):
            validate_metadata_rows([self.metadata_row(index) for index in range(6)], candidates)

        for field, value in (("width", "0"), ("height", "-1"), ("width", "not-an-integer")):
            candidates = [dict(row) for row in self.candidates]
            candidates[0][field] = value
            with self.subTest(field=field, value=value):
                with self.assertRaisesRegex(ValueError, "positive integer"):
                    validate_metadata_rows(
                        [self.metadata_row(index) for index in range(6)], candidates
                    )

    def test_label_provenance_is_required_for_real_labels(self) -> None:
        rows = [self.metadata_row(index) for index in range(6)]
        rows[0]["depth_label"] = "T1b"
        rows[0]["label_source"] = "pending"
        rows[0]["label_revision"] = "pending"
        with self.assertRaisesRegex(ValueError, "real provenance"):
            validate_metadata_rows(rows, self.candidates)

        rows = [self.metadata_row(index) for index in range(6)]
        rows[0]["depth_label"] = "T1b"
        rows[0]["label_source"] = "pathology"
        rows[0]["label_revision"] = "path-v1"
        self.assertEqual(validate_metadata_rows(rows, self.candidates), 6)

    def test_file_validator_requires_exact_schema_columns(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            candidates_path = root / "candidates.csv"
            metadata_path = root / "metadata.csv"
            with candidates_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=self.candidates[0].keys())
                writer.writeheader()
                writer.writerows(self.candidates)
            with metadata_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(COLUMNS) + ["unexpected"])
                writer.writeheader()
                for index in range(6):
                    row = self.metadata_row(index)
                    row["unexpected"] = ""
                    writer.writerow(row)
            with self.assertRaisesRegex(ValueError, "exactly"):
                validate_metadata_files(metadata_path, candidates_path)

    def test_csv_reader_rejects_dictreader_extra_and_missing_fields(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            extra_path = root / "extra.csv"
            missing_path = root / "missing.csv"
            row = self.metadata_row(0)
            with extra_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(COLUMNS)
                writer.writerow([row[column] for column in COLUMNS] + ["unexpected"])
            with self.assertRaisesRegex(ValueError, "unexpected extra fields"):
                _read_csv(extra_path, COLUMNS, exact_columns=True)

            with missing_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(COLUMNS)
                writer.writerow([row[column] for column in COLUMNS[:-1]])
            with self.assertRaisesRegex(ValueError, "missing fields"):
                _read_csv(missing_path, COLUMNS, exact_columns=True)


if __name__ == "__main__":
    unittest.main()
