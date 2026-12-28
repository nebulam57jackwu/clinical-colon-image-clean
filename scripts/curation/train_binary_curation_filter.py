"""Binary Curation Filter (Usable vs Unusable) & Folder-Splitting / Symlink Exporter.

Trains a lightweight MLP on standardized ResNet50 features using pseudo-labels derived from
Hybrid UMAP Clustering (eps=0.22) + Autoencoder MSE cutoffs:
  Usable (1):   (Main-0, MSE <= 1.2) + (Main-1, MSE <= 0.8) + Island-2 (Purple/NBI)
                + (NewIsland-B, MSE <= 0.8)
  Unusable (0): NewIsland-A (Perianal Hair/Skin) + Island-1,3,4,5,6 + Noise (-1)
                + high-MSE tails above cutoff

Supports patient-disjoint StratifiedGroupKFold validation, cross-cohort evaluation, and
folder-splitting (`Usable/` vs `Unusable/`) via symlinks, hardlinks, copies, or manifests.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd


OLD_CLUSTER_NAMES = {
    "Main-0", "Main-1", "Noise (-1)", "NewIsland-A", "NewIsland-B",
    *(f"Island-{i}" for i in range(1, 7)),
}


def check_old_cluster_names(df: pd.DataFrame) -> None:
    """Stop if the clusters were not given the reviewed names these rules are written for."""
    found = set(df["cluster_name"])
    problems = sorted(found - OLD_CLUSTER_NAMES) + sorted({"NewIsland-A", "NewIsland-B"} - found)
    if problems:
        raise ValueError(
            "Name the reviewed clusters first (umap_hybrid_clustering.py --rename OLD=NEW); "
            f"unexpected or missing: {', '.join(problems)}"
        )


def check_split_dir(out_dir: str | Path) -> None:
    """Never replace an earlier split: its folders may hold copies or reviewed files."""
    for name in ("Usable", "Unusable"):
        folder = Path(out_dir) / name
        if folder.exists() and any(folder.iterdir()):
            raise FileExistsError(f"{folder} already has files; choose a new --split-dir")


def make_old_usable_label(
    df: pd.DataFrame,
    main0_max_mse: float = 1.2,
    main1_max_mse: float = 0.8,
    new_island_b_max_mse: float = 0.8,
    keep_clusters: tuple[str, ...] = ("Island-2",),
) -> np.ndarray:
    """Assign binary Usable (1) vs Unusable (0) pseudo-labels on clustered Old 62k data."""
    cn = df["cluster_name"].to_numpy()
    mse = df["mse"].to_numpy(dtype=np.float64)
    usable = (
        ((cn == "Main-0") & (mse <= main0_max_mse))
        | ((cn == "Main-1") & (mse <= main1_max_mse))
        | np.isin(cn, list(keep_clusters))
        | ((cn == "NewIsland-B") & (mse <= new_island_b_max_mse))
    )
    return usable.astype(np.int64)


def make_new_ref_usable_label(
    df: pd.DataFrame,
    main0_max_mse: float = 1.2,
    main1_max_mse: float = 0.8,
) -> np.ndarray:
    """Reference pseudo-labels on New cohort where Island-2 is Perianal Skin/Hair (Unusable)."""
    cn = df["cluster_name"].to_numpy()
    mse = df["mse"].to_numpy(dtype=np.float64)
    usable = ((cn == "Main-0") & (mse <= main0_max_mse)) | (
        (cn == "Main-1") & (mse <= main1_max_mse)
    )
    return usable.astype(np.int64)


def make_subgroup_label(
    df: pd.DataFrame,
    main0_max_mse: float = 1.2,
    main1_max_mse: float = 0.8,
    new_island_b_max_mse: float = 0.8,
) -> np.ndarray:
    """Create fine-grained strata for StratifiedGroupKFold so every island appears in each fold."""
    cn = df["cluster_name"].to_numpy()
    mse = df["mse"].to_numpy(dtype=np.float64)
    out = []
    for c, m in zip(cn, mse):
        if c == "Main-0":
            out.append(f"Main-0 (<={main0_max_mse})" if m <= main0_max_mse else f"Main-0 (>{main0_max_mse})")
        elif c == "Main-1":
            out.append(f"Main-1 (<={main1_max_mse})" if m <= main1_max_mse else f"Main-1 (>{main1_max_mse})")
        elif c == "NewIsland-B":
            out.append(
                f"NewIsland-B (<={new_island_b_max_mse})"
                if m <= new_island_b_max_mse
                else f"NewIsland-B (>{new_island_b_max_mse})"
            )
        else:
            out.append(str(c))
    return np.array(out, dtype=object)


def build_binary_mlp(in_dim: int = 2048):
    """Construct the BinaryMLP curation classifier (2048 -> 512 -> 128 -> 1)."""
    import torch.nn as nn

    class BinaryMLP(nn.Module):
        def __init__(self, dim: int = 2048):
            super().__init__()
            self.net = nn.Sequential(
                nn.Linear(dim, 512),
                nn.BatchNorm1d(512),
                nn.ReLU(inplace=True),
                nn.Dropout(0.35),
                nn.Linear(512, 128),
                nn.BatchNorm1d(128),
                nn.ReLU(inplace=True),
                nn.Dropout(0.25),
                nn.Linear(128, 1),
            )

        def forward(self, x):
            return self.net(x).squeeze(1)

    return BinaryMLP(dim=in_dim)


def train_binary_model(
    X_tr: np.ndarray,
    y_tr: np.ndarray,
    X_va: np.ndarray,
    y_va: np.ndarray,
    epochs: int = 35,
    batch_size: int = 512,
    lr: float = 1e-3,
    weight_decay: float = 2e-4,
    seed: int = 42,
    device_str: Optional[str] = None,
) -> tuple[Any, np.ndarray, float]:
    """Train BinaryMLP with pos_weight BCEWithLogitsLoss and CosineAnnealingLR."""
    import torch
    import torch.nn as nn
    from sklearn.metrics import roc_auc_score
    from torch.utils.data import DataLoader, TensorDataset

    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)

    device = torch.device(device_str or ("cuda" if torch.cuda.is_available() else "cpu"))
    n_pos = max(float((y_tr == 1).sum()), 1.0)
    n_neg = max(float((y_tr == 0).sum()), 1.0)
    pos_weight = torch.tensor([n_neg / n_pos], dtype=torch.float32, device=device)

    model = build_binary_mlp(in_dim=X_tr.shape[1]).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(epochs, 1))
    criterion = nn.BCEWithLogitsLoss(pos_weight=pos_weight)

    tr_loader = DataLoader(
        TensorDataset(torch.tensor(X_tr, dtype=torch.float32), torch.tensor(y_tr, dtype=torch.float32)),
        batch_size=min(batch_size, max(len(X_tr), 1)),
        shuffle=True,
        drop_last=len(X_tr) > 1 and (len(X_tr) % batch_size == 1),
    )
    X_va_t = torch.tensor(X_va, dtype=torch.float32, device=device)

    best_auc = -1.0
    best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}
    best_probs = np.zeros(len(y_va), dtype=np.float32)

    for _ in range(epochs):
        model.train()
        for xb, yb in tr_loader:
            if len(xb) < 2:
                continue
            xb, yb = xb.to(device), yb.to(device)
            opt.zero_grad()
            loss = criterion(model(xb), yb)
            loss.backward()
            opt.step()
        sched.step()

        model.eval()
        with torch.no_grad():
            probs = torch.sigmoid(model(X_va_t)).cpu().numpy()
            if len(np.unique(y_va)) > 1:
                auc = float(roc_auc_score(y_va, probs))
            else:
                auc = 1.0
            if auc > best_auc:
                best_auc = auc
                best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}
                best_probs = probs

    model.load_state_dict(best_state)
    return model, best_probs, best_auc


def infer_probs(model: Any, X_norm: np.ndarray, device_str: Optional[str] = None) -> np.ndarray:
    """Run batched inference to produce Usable probability scores in [0, 1]."""
    import torch

    device = torch.device(device_str or ("cuda" if torch.cuda.is_available() else "cpu"))
    model = model.to(device).eval()
    chunks = []
    with torch.no_grad():
        for start in range(0, len(X_norm), 4096):
            xb = torch.tensor(X_norm[start : start + 4096], dtype=torch.float32, device=device)
            chunks.append(torch.sigmoid(model(xb)).cpu().numpy())
    return np.concatenate(chunks) if chunks else np.zeros((0,), dtype=np.float32)


def export_curation_split(
    df_pred: pd.DataFrame,
    out_dir: str | Path,
    link_mode: str = "symlink",
    pred_col: str = "pred_usable",
    anonymize_link_names: bool = True,
) -> dict[str, Any]:
    """Split curated predictions into Usable/ and Unusable/ folders plus text manifests.

    Args:
        df_pred: DataFrame containing at least ``path`` and ``pred_col`` (0/1).
        out_dir: Output root directory where ``Usable/`` and ``Unusable/`` are created.
        link_mode: One of ``symlink``, ``hardlink``, ``copy``, or ``manifest_only``.
        pred_col: Binary prediction column name (1 = Usable, 0 = Unusable).
        anonymize_link_names: Use the row number only, with no file or folder name. A symlink
            still shows its target path, so use ``copy`` for anything that leaves this machine.
    """
    valid_modes = {"symlink", "hardlink", "copy", "manifest_only"}
    if link_mode not in valid_modes:
        raise ValueError(f"Unsupported link_mode={link_mode!r}; expected one of {valid_modes}")

    out_path = Path(out_dir)
    usable_dir = out_path / "Usable"
    unusable_dir = out_path / "Unusable"
    if link_mode != "manifest_only":
        check_split_dir(out_path)
    out_path.mkdir(parents=True, exist_ok=True)
    if link_mode != "manifest_only":
        for folder in (usable_dir, unusable_dir):
            folder.mkdir(parents=True, exist_ok=True)

    usable_entries: list[str] = []
    unusable_entries: list[str] = []

    for idx, row in enumerate(df_pred.itertuples(index=False)):
        src = Path(getattr(row, "path"))
        is_usable = int(getattr(row, pred_col)) == 1
        target_dir = usable_dir if is_usable else unusable_dir

        if anonymize_link_names:
            link_name = f"{idx:06d}{src.suffix}"
        else:
            link_name = f"{idx:06d}_{src.name}"

        if link_mode != "manifest_only":
            dst = target_dir / link_name
            if link_mode == "symlink":
                os.symlink(src.resolve(), dst)
            elif link_mode == "hardlink":
                os.link(src, dst)
            elif link_mode == "copy":
                shutil.copy2(src, dst)

        entry = f"{link_name}\t{int(is_usable)}"
        if is_usable:
            usable_entries.append(entry)
        else:
            unusable_entries.append(entry)

    (out_path / "usable_manifest.txt").write_text("\n".join(usable_entries) + "\n", encoding="utf-8")
    (out_path / "unusable_manifest.txt").write_text("\n".join(unusable_entries) + "\n", encoding="utf-8")

    summary = {
        "total": int(len(df_pred)),
        "usable_count": int(len(usable_entries)),
        "unusable_count": int(len(unusable_entries)),
        "usable_pct": float(len(usable_entries) / max(len(df_pred), 1) * 100.0),
        "link_mode": link_mode,
        "anonymized_names": bool(anonymize_link_names),
    }
    (out_path / "split_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train binary curation filter & export Usable/Unusable split")
    parser.add_argument("--old-csv", required=True)
    parser.add_argument("--old-feats", required=True)
    parser.add_argument("--new-csv", required=True)
    parser.add_argument("--new-feats", required=True)
    parser.add_argument("--output-dir", default="./outputs/binary_curation")
    parser.add_argument("--split-dir", default="./outputs/curation_links")
    parser.add_argument("--link-mode", default="symlink", choices=["symlink", "hardlink", "copy", "manifest_only"])
    parser.add_argument("--epochs", type=int, default=35)
    parser.add_argument("--threshold", type=float, default=None, help="Fixed decision threshold; defaults to Val Macro-F1 optimum")
    return parser.parse_args()


def main() -> int:
    from sklearn.metrics import accuracy_score, average_precision_score, f1_score, roc_auc_score
    from sklearn.model_selection import StratifiedGroupKFold

    args = parse_args()
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.link_mode != "manifest_only":
        check_split_dir(args.split_dir)
    df_old = pd.read_csv(args.old_csv)
    check_old_cluster_names(df_old)
    X_old = np.load(args.old_feats)
    df_new = pd.read_csv(args.new_csv)
    X_new = np.load(args.new_feats)

    y_usable = make_old_usable_label(df_old)
    subgroups = make_subgroup_label(df_old)
    groups = (
        df_old["patient_id"].to_numpy()
        if "patient_id" in df_old.columns
        else np.array([Path(p).parts[-3] if len(Path(p).parts) >= 3 else p for p in df_old["path"]])
    )

    print(f"[Groups] {len(np.unique(groups)):,} patient groups; check this against the known patient count")
    sgkf = StratifiedGroupKFold(n_splits=5)
    tr_idx, va_idx = next(sgkf.split(X_old, subgroups, groups))
    feat_mean = X_old[tr_idx].mean(axis=0, keepdims=True)
    feat_std = X_old[tr_idx].std(axis=0, keepdims=True) + 1e-6

    X_tr = (X_old[tr_idx] - feat_mean) / feat_std
    X_va = (X_old[va_idx] - feat_mean) / feat_std
    model, val_probs, val_auc = train_binary_model(
        X_tr, y_usable[tr_idx], X_va, y_usable[va_idx], epochs=args.epochs
    )

    best_thr = args.threshold
    if best_thr is None:
        best_thr, best_mf1 = 0.5, -1.0
        for t in np.linspace(0.20, 0.80, 61):
            mf1 = float(f1_score(y_usable[va_idx], (val_probs >= t).astype(int), average="macro"))
            if mf1 > best_mf1:
                best_mf1 = mf1
                best_thr = float(t)

    val_pred = (val_probs >= best_thr).astype(int)
    val_metrics = {
        "note": "Agreement with cluster+MSE pseudo-labels, not physician review. The epoch"
        + ("" if args.threshold is not None else " and threshold")
        + " were chosen on this same fold, so these values are optimistic.",
        "val_n": int(len(va_idx)),
        "auroc": float(val_auc),
        "pr_auc": float(average_precision_score(y_usable[va_idx], val_probs)),
        "accuracy": float(accuracy_score(y_usable[va_idx], val_pred)),
        "macro_f1": float(f1_score(y_usable[va_idx], val_pred, average="macro")),
        "threshold": float(best_thr),
    }

    X_new_norm = (X_new - feat_mean) / feat_std
    new_probs = infer_probs(model, X_new_norm)
    df_new = df_new.copy()
    df_new["pred_prob_usable"] = new_probs
    df_new["pred_usable"] = (new_probs >= best_thr).astype(int)

    split_summary = export_curation_split(df_new, args.split_dir, link_mode=args.link_mode)
    val_metrics["new_split_summary"] = split_summary
    (out_dir / "curation_metrics.json").write_text(json.dumps(val_metrics, indent=2), encoding="utf-8")
    df_new.to_csv(out_dir / "new_predictions_local.csv", index=False)
    print("[Binary Curation Metrics]", json.dumps(val_metrics, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
