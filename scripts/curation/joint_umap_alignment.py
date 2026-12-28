"""Level-2 Foundational Check: Joint UMAP Domain Alignment & Feature Overlap Verification.

Evaluates feature-space alignment across two clinical cohorts without any supervised training:
  1. Cosine similarity overlap audit (>= threshold, e.g. 0.98) for cross-cohort leakage/duplicates.
  2. Joint cosine UMAP projection of combined ResNet50 embeddings.
  3. kNN-20 cross-domain mixing ratio vs random-mixing theoretical ideal.
  4. Quantitative 2D centroid alignment distances across matching morphological islands.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

DEFAULT_ISLAND_PAIRS = [
    ("Main-0 (Standard WLE)", "Main-0", "Main-0"),
    ("Main-1 (Closeup/Dye/Misc)", "Main-1", "Main-1"),
    ("Transparent Cap / ESD", "Island-1", "Island-1"),
    ("Perianal Hair / Skin", "NewIsland-A", "Island-2"),
    ("Ex-Vivo Specimen", "Island-3", "Island-3"),
    ("Scope Exterior Tag", "Island-4", "Island-4"),
]


def compute_cross_dataset_cosine_overlap(
    feats_old: np.ndarray,
    feats_new: np.ndarray,
    threshold: float = 0.98,
    batch_size: int = 1024,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute max cosine similarity of each new sample against old features."""
    X_o = np.asarray(feats_old, dtype=np.float32)
    X_n = np.asarray(feats_new, dtype=np.float32)
    X_o_norm = X_o / np.clip(np.linalg.norm(X_o, axis=1, keepdims=True), 1e-12, None)
    X_n_norm = X_n / np.clip(np.linalg.norm(X_n, axis=1, keepdims=True), 1e-12, None)

    max_sims = np.empty(len(X_n_norm), dtype=np.float32)
    best_old_idx = np.empty(len(X_n_norm), dtype=np.int64)
    o_t = X_o_norm.T

    for start in range(0, len(X_n_norm), batch_size):
        chunk = X_n_norm[start : start + batch_size]
        sims = chunk @ o_t
        idx = np.argmax(sims, axis=1)
        best_old_idx[start : start + batch_size] = idx
        max_sims[start : start + batch_size] = sims[np.arange(len(chunk)), idx]

    is_dup = max_sims >= threshold
    return max_sims, is_dup


def compute_knn_domain_mixing(
    emb: np.ndarray,
    is_new_mask: np.ndarray,
    cluster_names: Optional[np.ndarray] = None,
    k: int = 20,
) -> dict[str, float]:
    """Compute average cross-domain neighbor fraction among k nearest UMAP neighbors."""
    coords = np.asarray(emb, dtype=np.float32)
    is_new = np.asarray(is_new_mask, dtype=bool)
    n = len(coords)
    k_eff = min(k, max(n - 1, 1))

    try:
        from sklearn.neighbors import NearestNeighbors

        nn = NearestNeighbors(n_neighbors=k_eff + 1, n_jobs=-1).fit(coords)
        _, idxs = nn.kneighbors(coords)
        nbr_idxs = idxs[:, 1:]
    except ImportError:
        diff = coords[:, None, :] - coords[None, :, :]
        dist2 = np.sum(diff * diff, axis=-1)
        np.fill_diagonal(dist2, np.inf)
        nbr_idxs = np.argsort(dist2, axis=1)[:, :k_eff]

    nbr_is_new = is_new[nbr_idxs].astype(np.float32)
    cross_frac = np.where(is_new, 1.0 - nbr_is_new.mean(axis=1), nbr_is_new.mean(axis=1))

    n_old = int((~is_new).sum())
    n_new = int(is_new.sum())
    stats: dict[str, float] = {
        "n_total": float(n),
        "old_to_new_mix": float(cross_frac[~is_new].mean()) if n_old else 0.0,
        "new_to_old_mix": float(cross_frac[is_new].mean()) if n_new else 0.0,
        "theoretical_old_to_new": float(n_new / max(n, 1)),
        "theoretical_new_to_old": float(n_old / max(n, 1)),
    }
    if cluster_names is not None:
        cn = np.asarray(cluster_names)
        main_mask = np.isin(cn, ["Main-0", "Main-1"])
        stats["old_main_to_new_mix"] = (
            float(cross_frac[(~is_new) & main_mask].mean()) if ((~is_new) & main_mask).any() else 0.0
        )
        stats["new_main_to_old_mix"] = (
            float(cross_frac[is_new & main_mask].mean()) if (is_new & main_mask).any() else 0.0
        )
    return stats


def compute_island_centroid_distances(
    df_joint: pd.DataFrame,
    pairs: list[tuple[str, str, str]] = DEFAULT_ISLAND_PAIRS,
) -> pd.DataFrame:
    """Measure Euclidean centroid offsets between matched morphological islands in Joint UMAP."""
    df_o = df_joint[df_joint["dataset"] == "Old"]
    df_n = df_joint[df_joint["dataset"] == "New"]
    rows: list[dict[str, Any]] = []

    for label, old_cluster, new_cluster in pairs:
        sub_o = df_o[df_o["cluster_name"] == old_cluster]
        sub_n = df_n[df_n["cluster_name"] == new_cluster]
        if sub_o.empty or sub_n.empty:
            continue
        ox, oy = float(sub_o["joint_x"].mean()), float(sub_o["joint_y"].mean())
        nx, ny = float(sub_n["joint_x"].mean()), float(sub_n["joint_y"].mean())
        rows.append(
            {
                "label": label,
                "old_cluster": old_cluster,
                "new_cluster": new_cluster,
                "old_n": int(len(sub_o)),
                "new_n": int(len(sub_n)),
                "old_cx": ox,
                "old_cy": oy,
                "new_cx": nx,
                "new_cy": ny,
                "centroid_dist": float(np.hypot(ox - nx, oy - ny)),
            }
        )
    return pd.DataFrame(rows)


def fit_joint_umap(features_all: np.ndarray) -> np.ndarray:
    """Fit a joint cosine UMAP on concatenated Old+New 2048-D feature matrices."""
    import umap

    reducer = umap.UMAP(n_neighbors=15, min_dist=0.1, metric="cosine", random_state=42)
    return reducer.fit_transform(features_all)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Joint UMAP domain alignment verification")
    parser.add_argument("--old-csv", required=True)
    parser.add_argument("--old-feats", required=True)
    parser.add_argument("--new-csv", required=True)
    parser.add_argument("--new-feats", required=True)
    parser.add_argument("--output-dir", default="./outputs/joint_umap")
    parser.add_argument("--cos-threshold", type=float, default=0.98)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    df_old = pd.read_csv(args.old_csv)
    df_new = pd.read_csv(args.new_csv)
    X_old = np.load(args.old_feats)
    X_new = np.load(args.new_feats)
    if len(df_old) != len(X_old) or len(df_new) != len(X_new):
        raise ValueError("Each CSV must have one row per feature vector, in the same order")

    max_sims, is_dup = compute_cross_dataset_cosine_overlap(
        X_old, X_new, threshold=args.cos_threshold
    )
    print(f"[Cosine Overlap >= {args.cos_threshold}] {int(is_dup.sum()):,}/{len(df_new):,}")

    X_all = np.vstack([X_old, X_new]).astype(np.float32)
    umap_cache = out_dir / "joint_umap.npy"
    emb = np.load(umap_cache) if umap_cache.exists() else fit_joint_umap(X_all)
    if len(emb) != len(X_all):
        raise ValueError("joint_umap.npy belongs to other data; use a new output folder")
    if not umap_cache.exists():
        np.save(umap_cache, emb)

    n_old = len(df_old)
    n_new = len(df_new)
    df_joint = pd.DataFrame(
        {
            "dataset": ["Old"] * n_old + ["New"] * n_new,
            "cluster_name": df_old["cluster_name"].tolist() + df_new["cluster_name"].tolist(),
            "joint_x": emb[:, 0],
            "joint_y": emb[:, 1],
        }
    )
    is_new_mask = (df_joint["dataset"] == "New").to_numpy()
    mix_stats = compute_knn_domain_mixing(
        emb, is_new_mask, cluster_names=df_joint["cluster_name"].to_numpy()
    )
    centroid_df = compute_island_centroid_distances(df_joint)
    centroid_df.to_csv(out_dir / "joint_centroid_alignment.csv", index=False)
    print("[kNN-20 Mixing]", mix_stats)
    print(centroid_df[["label", "old_n", "new_n", "centroid_dist"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
