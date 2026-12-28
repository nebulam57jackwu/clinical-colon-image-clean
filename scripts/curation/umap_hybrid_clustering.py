"""Two-stage Hybrid UMAP Clustering (DBSCAN Islands + KMeans Main Continent).

Stage 1: DBSCAN discovers dense structural islands vs the dominant Main Continent vs Noise (-1).
Stage 2: K-Means subdivides the Main Continent into k=2 visual regimes (Main-0 standard WLE vs
         Main-1 dark lumen/closeup/dye/misc).

Usage:
    python -m scripts.curation.umap_hybrid_clustering \
        --cache-dir ./outputs/ae_mse/cache \
        --output-dir ./outputs/clustering \
        --eps 0.22 --min-samples 20
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd


def assign_hybrid_labels(
    embeddings: np.ndarray,
    db_labels: np.ndarray,
    n_main_clusters: int = 2,
    random_state: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    """Merge DBSCAN cluster IDs with KMeans subdivision of the largest continent."""
    from sklearn.cluster import KMeans

    labels = np.asarray(db_labels, dtype=np.int64)
    non_noise = labels[labels != -1]
    if non_noise.size == 0:
        raise ValueError("DBSCAN produced zero non-noise clusters.")

    unique_labels, counts = np.unique(non_noise, return_counts=True)
    main_cluster_id = int(unique_labels[np.argmax(counts)])

    final_ids = np.zeros_like(labels)
    final_names = np.empty(len(labels), dtype=object)

    noise_mask = labels == -1
    final_ids[noise_mask] = -1
    final_names[noise_mask] = "Noise (-1)"

    main_mask = labels == main_cluster_id
    k_eff = min(n_main_clusters, int(main_mask.sum()))
    kmeans = KMeans(n_clusters=k_eff, random_state=random_state, n_init="auto")
    main_k_labels = kmeans.fit_predict(embeddings[main_mask])
    final_ids[main_mask] = main_k_labels
    for k in range(k_eff):
        final_names[main_mask & (final_ids == k)] = f"Main-{k}"

    # Sort remaining islands in descending order of cluster size for reproducible IDs
    other_ids = [int(cid) for cid in unique_labels if int(cid) != main_cluster_id]
    other_ids.sort(key=lambda cid: int((labels == cid).sum()), reverse=True)

    next_id = k_eff
    for island_num, old_id in enumerate(other_ids, start=1):
        mask = labels == old_id
        final_ids[mask] = next_id
        final_names[mask] = f"Island-{island_num}"
        next_id += 1

    return final_ids, final_names


def run_hybrid_clustering(
    embeddings: np.ndarray,
    eps: float = 0.22,
    min_samples: int = 20,
    n_main_clusters: int = 2,
    random_state: int = 42,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Run DBSCAN on 2D UMAP coordinates followed by KMeans on the largest continent."""
    from sklearn.cluster import DBSCAN

    db_labels = DBSCAN(eps=eps, min_samples=min_samples).fit_predict(embeddings)
    final_ids, final_names = assign_hybrid_labels(
        embeddings=embeddings,
        db_labels=db_labels,
        n_main_clusters=n_main_clusters,
        random_state=random_state,
    )
    return db_labels, final_ids, final_names


def sweep_dbscan_eps(
    embeddings: np.ndarray,
    eps_grid: tuple[float, ...] = (0.18, 0.20, 0.22, 0.25, 0.28, 0.30),
    min_samples: int = 20,
) -> pd.DataFrame:
    """Sweep DBSCAN eps values to inspect Main fraction, island count, and noise rate."""
    from sklearn.cluster import DBSCAN

    rows: list[dict[str, Any]] = []
    n = len(embeddings)
    for eps in eps_grid:
        labels = DBSCAN(eps=float(eps), min_samples=min_samples).fit_predict(embeddings)
        non_noise = labels[labels != -1]
        noise_n = int((labels == -1).sum())
        if non_noise.size == 0:
            rows.append(
                {
                    "eps": float(eps),
                    "n_islands": 0,
                    "main_n": 0,
                    "main_pct": 0.0,
                    "noise_n": noise_n,
                    "noise_pct": noise_n / max(n, 1) * 100.0,
                }
            )
            continue
        uniq, counts = np.unique(non_noise, return_counts=True)
        main_n = int(counts.max())
        rows.append(
            {
                "eps": float(eps),
                "n_islands": int(len(uniq) - 1),
                "main_n": main_n,
                "main_pct": main_n / max(n, 1) * 100.0,
                "noise_n": noise_n,
                "noise_pct": noise_n / max(n, 1) * 100.0,
            }
        )
    return pd.DataFrame(rows)


def compute_cluster_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Compute de-identified per-cluster counts and MSE summary quantiles."""
    total = max(len(df), 1)
    has_mse = "mse" in df.columns
    rows: list[dict[str, Any]] = []
    for cname, grp in df.groupby("cluster_name", sort=False):
        rec: dict[str, Any] = {
            "cluster_name": cname,
            "count": int(len(grp)),
            "pct": float(len(grp) / total * 100.0),
        }
        if has_mse:
            vals = grp["mse"].to_numpy(dtype=np.float64)
            rec.update(
                {
                    "mse_min": float(np.min(vals)),
                    "mse_median": float(np.median(vals)),
                    "mse_mean": float(np.mean(vals)),
                    "mse_p95": float(np.percentile(vals, 95)),
                    "mse_max": float(np.max(vals)),
                }
            )
        rows.append(rec)
    return pd.DataFrame(rows).sort_values("count", ascending=False).reset_index(drop=True)


def compute_main_vs_islands_mannwhitney(df: pd.DataFrame) -> dict[str, float]:
    """Compare Autoencoder MSE distributions between Main and Island clusters."""
    from scipy.stats import mannwhitneyu

    main_mse = df[df["cluster_name"].astype(str).str.startswith("Main-")]["mse"].to_numpy()
    isl_mse = df[
        df["cluster_name"].astype(str).str.startswith(("Island-", "NewIsland-"))
    ]["mse"].to_numpy()
    if len(main_mse) == 0 or len(isl_mse) == 0:
        raise ValueError("Both Main and Island samples are required for Mann-Whitney U test.")
    stat = mannwhitneyu(main_mse, isl_mse, alternative="two-sided")
    return {
        "main_n": int(len(main_mse)),
        "islands_n": int(len(isl_mse)),
        "main_median_mse": float(np.median(main_mse)),
        "islands_median_mse": float(np.median(isl_mse)),
        "u_statistic": float(stat.statistic),
        "p_value": float(stat.pvalue),
    }


def rename_clusters(names: np.ndarray, renames: list[str]) -> np.ndarray:
    """Apply reviewed OLD=NEW cluster names, e.g. Island-7=NewIsland-A.

    Island numbers follow cluster size and Main-0/Main-1 come from K-Means, so a new run
    must be looked at before its names are used by the curation rules.
    """
    pairs = [r.split("=", 1) for r in renames]
    if any(len(p) != 2 or not p[0] or not p[1] for p in pairs):
        raise ValueError("--rename needs OLD=NEW")
    mapping = dict(pairs)
    present = set(names)
    missing = set(mapping) - present
    if missing:
        raise ValueError(f"No such cluster: {', '.join(sorted(missing))}")
    if len({mapping.get(n, n) for n in present}) != len(present):
        raise ValueError("--rename would merge two clusters")
    return np.array([mapping.get(n, n) for n in names], dtype=object)


def align_mse(paths: pd.Series, mse_df: pd.DataFrame) -> np.ndarray:
    """Match MSE values to images by path, never by row order."""
    if mse_df["path"].duplicated().any():
        raise ValueError("MSE table lists an image more than once")
    mse = paths.map(mse_df.set_index("path")["mse"])
    if mse.isna().any():
        raise ValueError(f"MSE is missing for {int(mse.isna().sum())} image(s)")
    return mse.to_numpy()


def compute_or_load_umap(features: np.ndarray, cache_dir: Optional[str | Path] = None) -> np.ndarray:
    """Compute or load cached cosine UMAP 2D coordinates."""
    if cache_dir is not None:
        cache_file = Path(cache_dir) / "umap_2d_cache.npy"
        if cache_file.exists():
            cached = np.load(cache_file)
            if len(cached) != len(features):
                raise ValueError(f"{cache_file.name} has {len(cached)} rows, features have {len(features)}; use a new cache folder")
            return cached
    import umap

    reducer = umap.UMAP(n_neighbors=15, min_dist=0.1, metric="cosine", random_state=42)
    emb = reducer.fit_transform(features)
    if cache_dir is not None:
        Path(cache_dir).mkdir(parents=True, exist_ok=True)
        np.save(Path(cache_dir) / "umap_2d_cache.npy", emb)
    return emb


def plot_cluster_map(df: pd.DataFrame, output_path: str | Path) -> None:
    """Save non-PHI 2D UMAP hybrid cluster map."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(12, 9))
    noise = df[df["cluster_name"] == "Noise (-1)"]
    if not noise.empty:
        ax.scatter(
            noise["umap_x"],
            noise["umap_y"],
            c="lightgray",
            s=6,
            alpha=0.5,
            label="Noise (-1)",
        )
    non_noise = df[df["cluster_name"] != "Noise (-1)"]
    for cname, grp in non_noise.groupby("cluster_name"):
        ax.scatter(grp["umap_x"], grp["umap_y"], s=6, alpha=0.65, label=f"{cname} (n={len(grp):,})")
    ax.set_title("Hybrid UMAP Clustering (DBSCAN Islands + KMeans Main)", fontsize=15, fontweight="bold")
    ax.set_xlabel("UMAP 1")
    ax.set_ylabel("UMAP 2")
    ax.legend(bbox_to_anchor=(1.02, 1), loc="upper left", markerscale=2, fontsize=8)
    fig.tight_layout()
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Two-stage Hybrid UMAP Clustering")
    parser.add_argument("--cache-dir", required=True, help="Directory with features_cache.npy & paths_cache.json")
    parser.add_argument("--mse-csv", default=None, help="Optional CSV with path and mse columns")
    parser.add_argument("--output-dir", default="./outputs/clustering")
    parser.add_argument("--eps", type=float, default=0.22)
    parser.add_argument("--min-samples", type=int, default=20)
    parser.add_argument("--n-main-clusters", type=int, default=2)
    parser.add_argument("--rename", action="append", default=[], metavar="OLD=NEW",
                        help="Reviewed cluster name, repeatable, e.g. Island-7=NewIsland-A")
    parser.add_argument("--sweep-eps", action="store_true", help="Also write eps sensitivity sweep table")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    cache_dir = Path(args.cache_dir)
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    features = np.load(cache_dir / "features_cache.npy")
    paths = json.loads((cache_dir / "paths_cache.json").read_text(encoding="utf-8"))
    emb = compute_or_load_umap(features, cache_dir=cache_dir)

    if args.sweep_eps:
        sweep_df = sweep_dbscan_eps(emb, min_samples=args.min_samples)
        sweep_df.to_csv(out_dir / "dbscan_eps_sweep_summary.csv", index=False)

    db_labels, final_ids, final_names = run_hybrid_clustering(
        emb,
        eps=args.eps,
        min_samples=args.min_samples,
        n_main_clusters=args.n_main_clusters,
    )
    final_names = rename_clusters(final_names, args.rename)
    df = pd.DataFrame(
        {
            "path": paths,
            "umap_x": emb[:, 0],
            "umap_y": emb[:, 1],
            "dbscan_id": db_labels,
            "cluster": final_ids,
            "cluster_name": final_names,
        }
    )
    if args.mse_csv:
        df["mse"] = align_mse(df["path"], pd.read_csv(args.mse_csv))

    summary_df = compute_cluster_summary(df)
    summary_df.to_csv(out_dir / "cluster_summary_deidentified.csv", index=False)
    df.to_csv(out_dir / "clustering_local.csv", index=False)
    plot_cluster_map(df, out_dir / "umap_hybrid_clusters.png")
    print(summary_df.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
