"""ResNet50 feature extraction + Autoencoder reconstruction MSE scoring.

Fits an Autoencoder (2048 -> 512 -> 128 -> 32 -> 128 -> 512 -> 2048) on standardized
ResNet50 (IMAGENET1K_V2) features so rare/artifactual or OOD visual frames yield higher
reconstruction MSE.

Usage:
    python -m scripts.curation.autoencoder_mse_scoring \
        --data-dir /path/to/cropped_images \
        --output-dir ./outputs/ae_mse
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

VALID_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".dcm"}


def set_seed(seed: int = 42) -> None:
    """Set numpy and torch RNG seeds."""
    np.random.seed(seed)
    try:
        import torch

        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
    except ImportError:
        pass


def standardize_features(
    features: np.ndarray,
    mean: Optional[np.ndarray] = None,
    std: Optional[np.ndarray] = None,
    eps: float = 1e-6,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Z-score normalize feature matrix column-wise."""
    feats = np.asarray(features, dtype=np.float32)
    if mean is None:
        mean = feats.mean(axis=0, keepdims=True)
    if std is None:
        std = feats.std(axis=0, keepdims=True)
    normed = (feats - mean) / (std + eps)
    return normed.astype(np.float32), mean, std


def summarize_mse_distribution(mse_values: np.ndarray) -> dict[str, float]:
    """Compute de-identified aggregate summary statistics for MSE values."""
    arr = np.asarray(mse_values, dtype=np.float64)
    return {
        "n": int(arr.size),
        "mean": float(np.mean(arr)),
        "median": float(np.median(arr)),
        "p90": float(np.percentile(arr, 90)),
        "p95": float(np.percentile(arr, 95)),
        "p99": float(np.percentile(arr, 99)),
        "max": float(np.max(arr)),
    }


def _make_autoencoder_class():
    import torch.nn as nn

    class ResNetAutoencoder(nn.Module):
        """Symmetric MLP Autoencoder for 2048-D ResNet50 feature vectors."""

        def __init__(self, input_dim: int = 2048):
            super().__init__()
            self.encoder = nn.Sequential(
                nn.Linear(input_dim, 512),
                nn.ReLU(),
                nn.Linear(512, 128),
                nn.ReLU(),
                nn.Linear(128, 32),
            )
            self.decoder = nn.Sequential(
                nn.Linear(32, 128),
                nn.ReLU(),
                nn.Linear(128, 512),
                nn.ReLU(),
                nn.Linear(512, input_dim),
            )

        def forward(self, x):
            return self.decoder(self.encoder(x))

    return ResNetAutoencoder


def build_resnet_autoencoder(input_dim: int = 2048):
    """Instantiate a ResNetAutoencoder instance (requires PyTorch)."""
    cls = _make_autoencoder_class()
    return cls(input_dim=input_dim)


def train_autoencoder_and_score(
    features: np.ndarray,
    epochs: int = 30,
    batch_size: int = 512,
    lr: float = 1e-3,
    seed: int = 42,
    device_str: Optional[str] = None,
) -> tuple[np.ndarray, Any, list[float]]:
    """Train ResNetAutoencoder on standardized features and return per-sample MSE."""
    import torch
    import torch.nn as nn
    from torch.utils.data import DataLoader, TensorDataset

    set_seed(seed)
    device = torch.device(device_str or ("cuda" if torch.cuda.is_available() else "cpu"))
    feat_norm, _, _ = standardize_features(features)
    feat_t = torch.tensor(feat_norm, dtype=torch.float32)

    loader = DataLoader(TensorDataset(feat_t), batch_size=batch_size, shuffle=True)
    model = build_resnet_autoencoder(input_dim=feat_t.shape[1]).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=lr)
    loss_fn = nn.MSELoss()

    epoch_losses: list[float] = []
    for _ in range(epochs):
        model.train()
        total_loss = 0.0
        n_samples = 0
        for (xb,) in loader:
            xb = xb.to(device)
            recon = model(xb)
            loss = loss_fn(recon, xb)
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            total_loss += float(loss.item()) * len(xb)
            n_samples += len(xb)
        epoch_losses.append(total_loss / max(n_samples, 1))

    model.eval()
    mse_chunks: list[np.ndarray] = []
    with torch.no_grad():
        for start in range(0, len(feat_t), 4096):
            xb = feat_t[start : start + 4096].to(device)
            recon = model(xb)
            per_item = ((recon - xb) ** 2).mean(dim=1).cpu().numpy()
            mse_chunks.append(per_item)

    mse = np.concatenate(mse_chunks).astype(np.float32)
    return mse, model, epoch_losses


def _load_rgb_image(path_str: str):
    from PIL import Image

    p = Path(path_str)
    if p.suffix.lower() == ".dcm":
        import pydicom

        ds = pydicom.dcmread(str(p))
        arr = ds.pixel_array
        if arr.ndim == 2:
            arr = np.stack([arr, arr, arr], axis=-1)
        elif arr.shape[-1] == 4:
            arr = arr[:, :, :3]
        if arr.dtype != np.uint8:
            arr_min, arr_max = float(arr.min()), float(arr.max())
            scale = max(arr_max - arr_min, 1e-6)
            arr = np.clip((arr - arr_min) / scale * 255.0, 0, 255).astype(np.uint8)
        return Image.fromarray(arr).convert("RGB")
    with Image.open(p) as im:
        return im.convert("RGB")


def extract_resnet50_features(
    data_dir: str | Path,
    cache_dir: str | Path,
    device_str: Optional[str] = None,
    batch_size: int = 128,
) -> tuple[np.ndarray, list[str]]:
    """Extract (or load cached) 2048-D ResNet50 IMAGENET1K_V2 embeddings."""
    import torch
    import torch.nn as nn
    import torchvision.models as models
    import torchvision.transforms as transforms

    cache_path = Path(cache_dir) / "features_cache.npy"
    paths_cache = Path(cache_dir) / "paths_cache.json"
    skipped_cache = Path(cache_dir) / "skipped_paths.json"

    all_paths = sorted(
        str(p) for p in Path(data_dir).rglob("*") if p.is_file() and p.suffix.lower() in VALID_EXTS
    )
    if cache_path.exists() and paths_cache.exists():
        cached_paths = json.loads(paths_cache.read_text(encoding="utf-8"))
        skipped = json.loads(skipped_cache.read_text(encoding="utf-8")) if skipped_cache.exists() else []
        if set(cached_paths) | set(skipped) != set(all_paths):
            raise ValueError("Cached features belong to a different image set; use a new output folder")
        return np.load(cache_path), cached_paths

    device = torch.device(device_str or ("cuda" if torch.cuda.is_available() else "cpu"))
    backbone = models.resnet50(weights=models.ResNet50_Weights.IMAGENET1K_V2)
    backbone.fc = nn.Identity()
    backbone = backbone.to(device).eval()

    transform = transforms.Compose(
        [
            transforms.Resize(256),
            transforms.CenterCrop(224),
            transforms.ToTensor(),
            transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
        ]
    )

    feats: list[np.ndarray] = []
    valid_paths: list[str] = []

    with torch.no_grad():
        for start in range(0, len(all_paths), batch_size):
            batch_tensors = []
            batch_paths = []
            for p_str in all_paths[start : start + batch_size]:
                try:
                    batch_tensors.append(transform(_load_rgb_image(p_str)))
                    batch_paths.append(p_str)
                except Exception:
                    continue
            if not batch_tensors:
                continue
            xb = torch.stack(batch_tensors, dim=0).to(device)
            emb = backbone(xb).cpu().numpy()
            feats.append(emb)
            valid_paths.extend(batch_paths)

    features = np.vstack(feats).astype(np.float32) if feats else np.zeros((0, 2048), np.float32)
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    np.save(cache_path, features)
    paths_cache.write_text(json.dumps(valid_paths), encoding="utf-8")
    skipped_paths = sorted(set(all_paths) - set(valid_paths))
    skipped_cache.write_text(json.dumps(skipped_paths), encoding="utf-8")
    if skipped_paths:
        print(f"[Features] {len(skipped_paths)} unreadable image(s) left out; see {skipped_cache.name}")
    return features, valid_paths


def plot_mse_umap_heatmap(embedding: np.ndarray, mse: np.ndarray, output_path: str | Path) -> None:
    """Save non-PHI 2D UMAP scatter plot colored by reconstruction MSE."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(11, 9))
    vmax = float(np.percentile(mse, 99)) if len(mse) else 1.0
    scatter = ax.scatter(
        embedding[:, 0],
        embedding[:, 1],
        c=np.clip(mse, 0.0, vmax),
        cmap="turbo",
        s=5,
        alpha=0.65,
        edgecolor="none",
    )
    cbar = plt.colorbar(scatter, ax=ax)
    cbar.set_label("Autoencoder Reconstruction MSE (clipped at p99)", rotation=270, labelpad=15)
    ax.set_title("UMAP Colored by Autoencoder MSE", fontsize=15, fontweight="bold")
    ax.set_xlabel("UMAP 1")
    ax.set_ylabel("UMAP 2")
    fig.tight_layout()
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300)
    plt.close(fig)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Autoencoder MSE scoring on ResNet50 features")
    parser.add_argument("--data-dir", required=True, help="Directory of cropped endoscopy images")
    parser.add_argument("--output-dir", default="./outputs/ae_mse", help="Local output directory")
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--batch-size", type=int, default=512)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    out_dir = Path(args.output_dir)
    cache_dir = out_dir / "cache"
    out_dir.mkdir(parents=True, exist_ok=True)

    features, valid_paths = extract_resnet50_features(args.data_dir, cache_dir)
    mse, _, losses = train_autoencoder_and_score(
        features,
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        seed=args.seed,
    )
    summary = summarize_mse_distribution(mse)
    summary["final_train_loss"] = losses[-1] if losses else 0.0
    (out_dir / "mse_summary_stats.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    # Save local per-image scores (gitignored outside public tracked tree)
    pd.DataFrame({"path": valid_paths, "mse": mse}).to_csv(
        out_dir / "mse_scores_local.csv", index=False
    )
    print(f"[AE MSE] summary={summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
