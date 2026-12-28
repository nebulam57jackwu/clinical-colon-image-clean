"""Synthetic unit tests for black-sidebar removal, AE MSE, UMAP clustering, and curation split."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

try:
    import cv2
    import numpy as np
    import pandas as pd
except ImportError as exc:  # optional curation packages, see requirements.txt
    raise unittest.SkipTest(f"curation tests need {exc.name}") from exc

from scripts.curation.autoencoder_mse_scoring import (
    standardize_features,
    summarize_mse_distribution,
)
from scripts.curation.generate_doctor_annotation_excel import sample_diverse_by_mse
from scripts.curation.joint_umap_alignment import (
    compute_cross_dataset_cosine_overlap,
    compute_island_centroid_distances,
    compute_knn_domain_mixing,
)
from scripts.curation.remove_black_sidebar import clean_single_image, write_image
from scripts.curation.remove_black_sidebar_v7 import run_v7_pipeline
from scripts.curation.train_binary_curation_filter import (
    check_old_cluster_names,
    export_curation_split,
    make_new_ref_usable_label,
    make_old_usable_label,
    make_subgroup_label,
)
from scripts.curation.umap_hybrid_clustering import (
    assign_hybrid_labels,
    align_mse,
    compute_cluster_summary,
    compute_or_load_umap,
    rename_clusters,
    run_hybrid_clustering,
    sweep_dbscan_eps,
)

HAS_TORCH = importlib.util.find_spec("torch") is not None
HAS_SKLEARN = importlib.util.find_spec("sklearn") is not None
HAS_XLSXWRITER = importlib.util.find_spec("xlsxwriter") is not None


def _make_synthetic_endoscopy_frame(
    height: int = 240,
    width: int = 320,
    left_bar: int = 60,
    right_bar: int = 40,
    dark_right_half: bool = False,
) -> np.ndarray:
    """Create a bright octagonal/rectangular viewport flanked by black sidebars."""
    img = np.zeros((height, width, 3), dtype=np.uint8)
    x0, x1 = left_bar, width - right_bar
    y0, y1 = 16, height - 16
    img[y0:y1, x0:x1] = (110, 140, 180)
    if dark_right_half:
        # Simulate dark colonic lumen spanning the full right edge so v6 clips width to ~75%
        mid_x = x0 + ((x1 - x0) * 3) // 4
        img[y0:y1, mid_x:x1] = 2
    return img


class TestSidebarRemoval(unittest.TestCase):
    def test_v6_crops_black_sidebars_and_preserves_bright_full_frame(self) -> None:
        frame = _make_synthetic_endoscopy_frame()
        cropped, was_cleaned, reason = clean_single_image(frame)
        self.assertTrue(was_cleaned, msg=f"unexpected skip reason={reason}")
        self.assertIsNone(reason)
        self.assertLess(cropped.shape[1], frame.shape[1])
        self.assertGreater(cropped.shape[1], 200)

        # Full bright photo (non-endoscopic specimen/tag) must not be cropped
        full_bright = np.full((200, 260, 3), 160, dtype=np.uint8)
        out, cleaned2, reason2 = clean_single_image(full_bright)
        self.assertFalse(cleaned2)
        self.assertIn(reason2, ("no_border", "margins_not_black"))
        self.assertEqual(out.shape, full_bright.shape)

    def test_v7_exam_consensus_rescues_clipped_dark_lumen_frame(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = Path(tmp) / "src" / "exam_001"
            dst_dir = Path(tmp) / "dst"
            clean_a = _make_synthetic_endoscopy_frame(dark_right_half=False)
            clean_b = _make_synthetic_endoscopy_frame(dark_right_half=False)
            dark_lumen = _make_synthetic_endoscopy_frame(dark_right_half=True)

            self.assertTrue(write_image(clean_a, src_dir / "01.png"))
            self.assertTrue(write_image(clean_b, src_dir / "02.png"))
            self.assertTrue(write_image(dark_lumen, src_dir / "03.png"))

            audit_csv = Path(tmp) / "audit.csv"
            df_audit = run_v7_pipeline(
                Path(tmp) / "src", dst_dir, workers=1, audit_csv=audit_csv
            )
            self.assertEqual(len(df_audit), 3)
            self.assertEqual(int(df_audit["ok"].sum()), 3)
            row_dark = df_audit[df_audit["path"].str.endswith("03.png")].iloc[0]
            self.assertEqual(row_dark["reason"], "v7_fixed_clipped")
            self.assertGreater(int(row_dark["crop_w"]), 200)


    def test_v7_never_writes_over_source_images(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            write_image(_make_synthetic_endoscopy_frame(), src / "e" / "01.png")
            before = (src / "e" / "01.png").read_bytes()
            for dst in (src, src / "out", Path(tmp)):
                with self.assertRaises(ValueError):
                    run_v7_pipeline(src, dst, workers=1)
            (src / "e" / "01.dcm").write_bytes(b"x")  # would also be written as 01.png
            with self.assertRaises(ValueError):
                run_v7_pipeline(src, Path(tmp) / "dst", workers=1)
            self.assertEqual((src / "e" / "01.png").read_bytes(), before)


class TestPureNumpyCurationPipeline(unittest.TestCase):
    def test_reviewed_names_and_mse_alignment(self) -> None:
        names = np.array(["Main-0", "Main-1", "Island-1", "Island-7"], dtype=object)
        got = rename_clusters(names, ["Island-7=NewIsland-A", "Main-0=Main-1", "Main-1=Main-0"])
        self.assertEqual(got.tolist(), ["Main-1", "Main-0", "Island-1", "NewIsland-A"])
        for bad in (["Island-9=X"], ["Island-7=Island-1"], ["Island-7"]):
            with self.assertRaises(ValueError):
                rename_clusters(names, bad)

        with self.assertRaises(ValueError):
            check_old_cluster_names(pd.DataFrame({"cluster_name": ["Main-0", "Island-7", "Island-8"]}))
        check_old_cluster_names(pd.DataFrame({"cluster_name": ["Main-0", "NewIsland-A", "NewIsland-B"]}))

        table = pd.DataFrame({"path": ["b", "a"], "mse": [2.0, 1.0]})
        self.assertEqual(align_mse(pd.Series(["a", "b"]), table).tolist(), [1.0, 2.0])
        with self.assertRaises(ValueError):
            align_mse(pd.Series(["a", "c"]), table)

    def test_umap_cache_of_other_data_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            np.save(Path(tmp) / "umap_2d_cache.npy", np.zeros((3, 2)))
            with self.assertRaises(ValueError):
                compute_or_load_umap(np.zeros((4, 8)), cache_dir=tmp)

    def test_standardize_and_mse_summary(self) -> None:
        rng = np.random.default_rng(7)
        feats = rng.normal(loc=3.0, scale=2.0, size=(32, 16)).astype(np.float32)
        normed, mean, std = standardize_features(feats)
        self.assertEqual(normed.shape, (32, 16))
        self.assertTrue(np.allclose(normed.mean(axis=0), 0.0, atol=1e-5))
        self.assertEqual(mean.shape, (1, 16))
        self.assertEqual(std.shape, (1, 16))

        summary = summarize_mse_distribution(np.linspace(0.1, 2.0, 20))
        self.assertEqual(summary["n"], 20)
        self.assertAlmostEqual(summary["max"], 2.0)

    def test_joint_alignment_mixing_cosine_overlap_and_centroids(self) -> None:
        rng = np.random.default_rng(42)
        feats_old = rng.normal(size=(20, 32)).astype(np.float32)
        feats_new = rng.normal(size=(15, 32)).astype(np.float32)
        feats_new[0] = feats_old[3]  # exact cross-dataset duplicate

        sims, dup_mask = compute_cross_dataset_cosine_overlap(feats_old, feats_new, threshold=0.98)
        self.assertTrue(bool(dup_mask[0]))
        self.assertGreaterEqual(float(sims[0]), 0.999)

        emb = rng.uniform(-1.0, 1.0, size=(40, 2)).astype(np.float32)
        is_new = np.array([False] * 24 + [True] * 16)
        cnames = np.array(["Main-0"] * 40)
        mix = compute_knn_domain_mixing(emb, is_new, cluster_names=cnames, k=10)
        self.assertAlmostEqual(mix["theoretical_old_to_new"], 16 / 40)
        self.assertEqual(mix["old_to_new_mix"], mix["old_main_to_new_mix"])

        df_joint = pd.DataFrame(
            {
                "dataset": ["Old", "Old", "New", "New"],
                "cluster_name": ["NewIsland-A", "Island-4", "Island-2", "Island-4"],
                "joint_x": [1.0, 5.0, 1.3, 5.0],
                "joint_y": [2.0, -1.0, 2.4, -1.0],
            }
        )
        cd = compute_island_centroid_distances(df_joint)
        self.assertEqual(len(cd), 2)
        perianal_row = cd[cd["old_cluster"] == "NewIsland-A"].iloc[0]
        self.assertAlmostEqual(float(perianal_row["centroid_dist"]), 0.5, places=5)

    def test_binary_rules_and_folder_splitting(self) -> None:
        df = pd.DataFrame(
            {
                "cluster_name": ["Main-0", "Main-0", "Main-1", "Main-1", "Island-2", "NewIsland-A", "NewIsland-B"],
                "mse": [0.5, 1.5, 0.7, 0.9, 1.1, 0.4, 0.3],
            }
        )
        y_old = make_old_usable_label(df)
        self.assertEqual(y_old.tolist(), [1, 0, 1, 0, 1, 0, 1])

        y_new_ref = make_new_ref_usable_label(df)
        self.assertEqual(y_new_ref.tolist(), [1, 0, 1, 0, 0, 0, 0])

        sub = make_subgroup_label(df)
        self.assertIn("NewIsland-A", sub.tolist())

        with tempfile.TemporaryDirectory() as tmp:
            raw_dir = Path(tmp) / "raw"
            raw_dir.mkdir()
            img_paths = []
            for i in range(4):
                p = raw_dir / f"img_{i}.png"
                cv2.imwrite(str(p), np.full((32, 32, 3), 100 + i, dtype=np.uint8))
                img_paths.append(str(p))

            df_pred = pd.DataFrame({"path": img_paths, "pred_usable": [1, 0, 1, 0]})
            split_dir = Path(tmp) / "split"
            summary = export_curation_split(df_pred, split_dir, link_mode="symlink")
            self.assertEqual(summary["usable_count"], 2)
            self.assertEqual(summary["unusable_count"], 2)
            self.assertEqual(len(list((split_dir / "Usable").iterdir())), 2)
            self.assertEqual(len(list((split_dir / "Unusable").iterdir())), 2)
            self.assertTrue((split_dir / "usable_manifest.txt").exists())
            parsed = json.loads((split_dir / "split_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(parsed["total"], 4)
            self.assertEqual(
                sorted(p.name for p in (split_dir / "Usable").iterdir()), ["000000.png", "000002.png"]
            )
            with self.assertRaises(FileExistsError):
                export_curation_split(df_pred, split_dir, link_mode="symlink")
            self.assertEqual(len(list((split_dir / "Usable").iterdir())), 2)

    def test_diverse_sampling_and_cluster_summary(self) -> None:
        df = pd.DataFrame(
            {
                "cluster_name": ["Main-0"] * 10 + ["NewIsland-A"] * 4,
                "mse": np.linspace(0.1, 1.0, 10).tolist() + [0.4, 0.5, 0.6, 0.7],
                "patient_id": [f"P{i//2}" for i in range(14)],
            }
        )
        sampled = sample_diverse_by_mse(df[df["cluster_name"] == "Main-0"], k=4)
        self.assertEqual(len(sampled), 4)
        self.assertEqual(sampled["patient_id"].nunique(), 4)

        summary = compute_cluster_summary(df)
        self.assertEqual(summary.iloc[0]["cluster_name"], "Main-0")
        self.assertEqual(int(summary.iloc[0]["count"]), 10)


@unittest.skipUnless(HAS_SKLEARN, "scikit-learn is required for DBSCAN/KMeans clustering tests")
class TestSklearnHybridClustering(unittest.TestCase):
    def test_hybrid_clustering_and_eps_sweep(self) -> None:
        rng = np.random.default_rng(123)
        main_pts = rng.normal(loc=[0.0, 0.0], scale=0.05, size=(60, 2))
        island_pts = rng.normal(loc=[5.0, 5.0], scale=0.04, size=(20, 2))
        noise_pts = np.array([[20.0, 20.0], [-20.0, -20.0]])
        emb = np.vstack([main_pts, island_pts, noise_pts])

        db_labels, final_ids, final_names = run_hybrid_clustering(
            emb, eps=0.25, min_samples=10, n_main_clusters=2
        )
        self.assertIn("Main-0", set(final_names))
        self.assertIn("Main-1", set(final_names))
        self.assertIn("Island-1", set(final_names))
        self.assertEqual(final_names[-1], "Noise (-1)")
        self.assertEqual(int(final_ids[-1]), -1)

        # Deterministic assign_hybrid_labels check
        _, names2 = assign_hybrid_labels(emb, db_labels, n_main_clusters=2, random_state=42)
        self.assertEqual(list(final_names), list(names2))

        sweep_df = sweep_dbscan_eps(emb, eps_grid=(0.20, 0.25), min_samples=10)
        self.assertEqual(len(sweep_df), 2)
        self.assertGreaterEqual(int(sweep_df.iloc[1]["n_islands"]), 1)


@unittest.skipUnless(HAS_TORCH and HAS_SKLEARN, "PyTorch & scikit-learn required for AE and MLP tests")
class TestTorchModelsSynthetic(unittest.TestCase):
    def test_autoencoder_scoring_and_binary_mlp_cpu(self) -> None:
        from scripts.curation.autoencoder_mse_scoring import train_autoencoder_and_score
        from scripts.curation.train_binary_curation_filter import infer_probs, train_binary_model

        rng = np.random.default_rng(0)
        feats = rng.normal(size=(40, 64)).astype(np.float32)
        # Re-test AE with small input_dim by using 2048 dim on small synthetic tensor
        feats_2k = rng.normal(size=(24, 2048)).astype(np.float32)
        mse, _, losses = train_autoencoder_and_score(
            feats_2k, epochs=2, batch_size=8, device_str="cpu"
        )
        self.assertEqual(mse.shape, (24,))
        self.assertEqual(len(losses), 2)
        self.assertTrue(np.all(mse >= 0.0))

        X = rng.normal(size=(36, 128)).astype(np.float32)
        y = np.array([1] * 18 + [0] * 18, dtype=np.int64)
        X[:18, :8] += 2.0  # linearly separable signal
        model, val_probs, auc = train_binary_model(
            X[:24], y[:24], X[24:], y[24:], epochs=4, batch_size=12, device_str="cpu"
        )
        self.assertEqual(val_probs.shape, (12,))
        self.assertGreater(auc, 0.7)
        preds = infer_probs(model, X[24:], device_str="cpu")
        self.assertEqual(preds.shape, (12,))


@unittest.skipUnless(HAS_XLSXWRITER, "xlsxwriter required for Excel template generation test")
class TestDoctorAnnotationWorkbook(unittest.TestCase):
    def test_build_annotation_workbook_2_tabs(self) -> None:
        import openpyxl
        from scripts.curation.generate_doctor_annotation_excel import build_annotation_workbook

        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "sample.png"
            cv2.imwrite(str(img_path), np.full((64, 64, 3), 120, dtype=np.uint8))
            df = pd.DataFrame(
                {
                    "path": [str(img_path)] * 6,
                    "cluster_name": ["Main-0", "Main-0", "Main-1", "Main-1", "NewIsland-A", "Island-1"],
                    "mse": [0.2, 0.5, 0.4, 1.3, 0.6, 0.7],
                    "patient_id": ["RAW_PID_1", "RAW_PID_2", "RAW_PID_3", "RAW_PID_4", "RAW_PID_5", "RAW_PID_6"],
                }
            )
            out_xlsx = Path(tmp) / "test_sheet.xlsx"
            build_annotation_workbook(df, out_xlsx, anonymize_ids=True)
            self.assertTrue(out_xlsx.exists())

            wb = openpyxl.load_workbook(out_xlsx)
            self.assertEqual(wb.sheetnames, ["1_Main_MSE切點評分", "2_Islands_Tag命名"])
            ws1_text = " ".join(
                str(v) for row in wb["1_Main_MSE切點評分"].iter_rows(values_only=True) for v in row if v is not None
            )
            self.assertNotIn("RAW_PID_1", ws1_text)
            self.assertNotIn("sample.png", ws1_text)
            key = pd.read_csv(Path(tmp) / "test_sheet.key.csv")
            self.assertEqual(sorted(key["raw_patient_id"]), [f"RAW_PID_{i}" for i in range(1, 7)])
            self.assertTrue(key["sample_id"].is_unique)


if __name__ == "__main__":
    unittest.main()
