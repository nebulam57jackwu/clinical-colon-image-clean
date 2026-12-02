import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from validate_pathology_linkage import validate_linkage


class LinkageTests(unittest.TestCase):
    def setUp(self):
        self.roles = [{"patient_key": "p1", "role": "test", "partition_version": "v1"},
                      {"patient_key": "p2", "role": "calibration", "partition_version": "v1"}]
        self.links = []
        self.metadata = []
        for i, patient in enumerate(("p1", "p1", "p2"), 1):
            row = dict(image_id=f"i{i}", patient_key=patient, exam_id=f"e{patient}",
                       lesion_group_id=f"l{i}", procedure_id=f"t{patient}", specimen_id=f"s{i}",
                       frame_at="2025-01-01T09:00:00+08:00", procedure_at="2025-01-01T09:10:00+08:00",
                       pathology_at="2025-01-03T09:00:00+08:00", depth_label="T1b",
                       label_revision="v1", link_status="verified", site_id="site1",
                       duplicate_group_id=f"d{i}")
            self.links.append(row)
            self.metadata.append(dict(row, label_source="pathology", quality_status="usable",
                                      device_id="host1", run_id="r1"))

    def test_two_lesions_same_exam_require_distinct_specimen_associations(self):
        eligible, _ = validate_linkage(self.metadata, self.links, self.roles)
        self.assertEqual(len(eligible), 3)
        self.links[1]["specimen_id"] = self.links[0]["specimen_id"]
        with self.assertRaisesRegex(ValueError, "specimen"):
            validate_linkage(self.metadata, self.links, self.roles)

    def test_post_procedure_frame_cannot_be_verified(self):
        self.links[0]["frame_at"] = "2025-01-01T09:11:00+08:00"
        with self.assertRaisesRegex(ValueError, "chronology"):
            validate_linkage(self.metadata, self.links, self.roles)
        self.links[0]["link_status"] = "post_procedure"
        eligible, counts = validate_linkage(self.metadata, self.links, self.roles)
        self.assertNotIn("i1", eligible)
        self.assertEqual(counts["test", "post_procedure"], 1)

    def test_inadequate_specimen_is_counted_and_withheld(self):
        self.links[0].update(specimen_id="", link_status="inadequate")
        eligible, counts = validate_linkage(self.metadata, self.links, self.roles)
        self.assertNotIn("i1", eligible)
        self.assertEqual(counts["test", "inadequate"], 1)

    def test_duplicate_group_cannot_cross_partitions(self):
        self.links[2]["duplicate_group_id"] = self.links[0]["duplicate_group_id"]
        with self.assertRaisesRegex(ValueError, "duplicate group partition"):
            validate_linkage(self.metadata, self.links, self.roles)

    def test_cross_site_patient_cannot_be_declared_in_two_roles(self):
        self.roles.append(dict(self.roles[0], role="development"))
        with self.assertRaisesRegex(ValueError, "repeated patient"):
            validate_linkage(self.metadata, self.links, self.roles)


if __name__ == "__main__":
    unittest.main()
