import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))


@unittest.skipUnless(importlib.util.find_spec("scipy"), "evaluation requires SciPy")
class LesionEvaluationTests(unittest.TestCase):
    def test_calibration_aggregation_abstention_and_net_benefit(self):
        from evaluate_lesion_predictions import aggregate, evaluate

        eligible = {}
        predictions = []
        for role in ("calibration", "test"):
            for j, score in enumerate((0.1, 0.2, 0.45, 0.55, 0.8, 0.9)):
                lesion = f"{role}-{j}"
                eligible[lesion] = dict(
                    lesion_group_id=lesion, patient_key=lesion, role=role,
                    site_id="site", device_id="device", depth_label="T1b" if j >= 3 else "T1a",
                )
                if role != "test" or j != 5:
                    predictions.append(dict(image_id=lesion, score=str(score), latency_ms="3",
                                            model_version="synthetic"))
        eligible["extra-view"] = eligible["test-4"]
        predictions.append(dict(image_id="extra-view", score="0.9", latency_ms="4",
                                model_version="synthetic"))
        lesions, model, latency = aggregate(eligible, predictions)
        report = evaluate(lesions, 0.5, [0.5], bootstrap=20)
        self.assertEqual(model, "synthetic")
        self.assertGreaterEqual(latency["p95"], 3)
        self.assertEqual(report["metrics"]["lesions"], 6)
        self.assertEqual(report["metrics"]["abstained"], 1)
        self.assertEqual(report["dca"][0]["model"], 0.5)
        self.assertEqual(report["test_lesions"][4]["representative_image_id"], "extra-view")
        self.assertAlmostEqual(report["test_lesions"][4]["score"], 0.85)
