"""Endoscopy black sidebar removal (v6: convex hull + hole fill + four safety checks).

Usage:
    python -m scripts.curation.remove_black_sidebar --src /path/to/src --dst /path/to/dst
    python -m scripts.curation.remove_black_sidebar --src /path/to/src --in-place
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

VALID_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}

REASON_LABELS = {
    "no_component": "No main endoscopic component found",
    "fragmented_shape": "Component shape fragmented (protective skip)",
    "low_capture": "Bright-region capture ratio too low",
    "margins_not_black": "Outer margins contain bright pixels (protective skip)",
    "no_border": "No black border to crop",
    "zero_budget": "Corner zeroing fraction exceeds budget (protective skip)",
}


def read_image(img_path: str | Path) -> Optional[np.ndarray]:
    """Read an image file into a BGR uint8 numpy array (supports Unicode paths and DICOM)."""
    p = Path(img_path)
    try:
        if p.suffix.lower() == ".dcm":
            import pydicom

            ds = pydicom.dcmread(str(p))
            arr = ds.pixel_array
            if arr.ndim == 2:
                arr = np.stack([arr, arr, arr], axis=-1)
            elif arr.shape[-1] == 4:
                arr = arr[:, :, :3]
            if arr.dtype != np.uint8:
                arr = cv2.normalize(arr, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
            return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
        arr = np.fromfile(str(p), np.uint8)
        return cv2.imdecode(arr, cv2.IMREAD_COLOR)
    except Exception:
        return None


def write_image(img: np.ndarray, dest_path: str | Path) -> bool:
    """Write a BGR image to disk safely (supports Unicode paths). For .dcm writes .png."""
    p = Path(dest_path)
    if p.suffix.lower() == ".dcm":
        p = p.with_suffix(".png")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        ok, buf = cv2.imencode(p.suffix, img)
        if not ok:
            return False
        buf.tofile(str(p))
        return True
    except Exception:
        return False


def estimate_black_level(gray: np.ndarray, corner_div: int = 12) -> float:
    """Estimate background black level from the median of corner p50 intensities."""
    h, w = gray.shape
    s = max(16, min(h, w) // corner_div)
    corners = [
        gray[:s, :s],
        gray[:s, -s:],
        gray[-s:, :s],
        gray[-s:, -s:],
    ]
    p50s = [np.percentile(c, 50) for c in corners]
    return float(np.median(p50s))


def fill_holes(mask: np.ndarray) -> np.ndarray:
    """Fill interior 0-valued holes inside a binary 0/1 mask."""
    h, w = mask.shape
    inv = np.full((h + 2, w + 2), 255, np.uint8)
    inv[1:-1, 1:-1] = (1 - mask) * 255
    ff = inv.copy()
    ffmask = np.zeros((h + 4, w + 4), np.uint8)
    cv2.floodFill(ff, ffmask, (0, 0), 128)
    holes = ff[1:-1, 1:-1] == 255
    out = mask.copy()
    out[holes] = 1
    return out


def convex_wrap(mask: np.ndarray) -> np.ndarray:
    """Wrap a binary 0/1 mask with its convex hull to preserve dark-lumen notches."""
    pts = cv2.findNonZero(mask)
    if pts is None or len(pts) < 3:
        return mask
    hull = cv2.convexHull(pts)
    out = np.zeros_like(mask)
    cv2.fillConvexPoly(out, hull, 1)
    return out


def find_main_component(
    gray: np.ndarray, threshold: int, min_area_ratio: float
) -> tuple[Optional[np.ndarray], Optional[np.ndarray]]:
    """Find largest bright connected component, apply convex hull + hole filling."""
    _, nb = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY)
    kernel = np.ones((3, 3), np.uint8)
    nb = cv2.morphologyEx(nb, cv2.MORPH_OPEN, kernel)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(nb, connectivity=8)
    if n <= 1:
        return None, None
    idx = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    if stats[idx, cv2.CC_STAT_AREA] < gray.size * min_area_ratio:
        return None, None
    comp = (labels == idx).astype(np.uint8)
    comp = fill_holes(convex_wrap(comp))
    return comp, nb


def margins_mostly_black(
    gray: np.ndarray,
    bbox: tuple[int, int, int, int],
    threshold: int,
    max_bright_frac: float = 0.20,
) -> bool:
    """Ensure the cropped-away outer margins are mostly background pixels."""
    x0, y0, x1, y1 = bbox
    parts = [
        gray[:, :x0].ravel(),
        gray[:, x1:].ravel(),
        gray[:y0, x0:x1].ravel(),
        gray[y1:, x0:x1].ravel(),
    ]
    margins = np.concatenate(parts)
    if margins.size == 0:
        return False
    bright_frac = float((margins > threshold).mean())
    return bright_frac < max_bright_frac


def largest_inscribed_rect(mask: np.ndarray) -> tuple[int, int, int, int]:
    """Find the largest axis-aligned rectangle inside a binary 0/1 mask."""
    h, w = mask.shape
    left = np.full(h, w, dtype=np.int64)
    right = np.full(h, -1, dtype=np.int64)
    for y in range(h):
        xs = np.flatnonzero(mask[y])
        if xs.size:
            left[y], right[y] = xs[0], xs[-1]
    best_area = 0
    best = (0, 0, w, h)
    for a in range(h):
        lo, hi = left[a], right[a]
        if hi < lo:
            continue
        for b in range(a, h):
            lo = max(lo, left[b])
            hi = min(hi, right[b])
            if hi < lo:
                break
            area = (hi - lo + 1) * (b - a + 1)
            if area > best_area:
                best_area = area
                best = (int(lo), int(a), int(hi) + 1, int(b) + 1)
    return best


def clean_single_image(
    img: np.ndarray,
    margin: int = 8,
    min_area_ratio: float = 0.05,
    fixed_threshold: Optional[int] = None,
    inscribed: bool = False,
    min_extent: float = 0.60,
    min_capture: float = 0.80,
    max_zero_frac: float = 0.20,
    zero_corners: bool = True,
    max_threshold: int = 64,
) -> tuple[np.ndarray, bool, Optional[str]]:
    """Crop black sidebars around an endoscopic viewport with protective checks.

    Returns:
        (output_image, was_cleaned, skip_reason_or_none)
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if fixed_threshold is not None:
        threshold = fixed_threshold
    else:
        threshold = min(int(estimate_black_level(gray)) + margin, max_threshold)

    comp, nb = find_main_component(gray, threshold, min_area_ratio)
    if comp is None:
        return img, False, "no_component"

    rows = np.flatnonzero(comp.any(axis=1))
    cols = np.flatnonzero(comp.any(axis=0))

    bw = int(cols[-1]) - int(cols[0]) + 1
    bh = int(rows[-1]) - int(rows[0]) + 1
    if comp.sum() / (bw * bh) < min_extent:
        return img, False, "fragmented_shape"

    n_bright = int((nb > 0).sum())
    n_captured = int((nb[comp == 1] > 0).sum())
    if n_captured / max(n_bright, 1) < min_capture:
        return img, False, "low_capture"

    if inscribed:
        x0, y0, x1, y1 = largest_inscribed_rect(comp)
    else:
        x0 = max(int(cols[0]) - 1, 0)
        x1 = min(int(cols[-1]) + 2, gray.shape[1])
        y0 = max(int(rows[0]) - 1, 0)
        y1 = min(int(rows[-1]) + 2, gray.shape[0])

    if not inscribed and not margins_mostly_black(gray, (x0, y0, x1, y1), threshold):
        return img, False, "margins_not_black"

    if (x1 - x0) == gray.shape[1] and (y1 - y0) == gray.shape[0]:
        return img, False, "no_border"

    if zero_corners:
        comp_d = cv2.dilate(comp, np.ones((7, 7), np.uint8), iterations=1)
        zero_mask = comp_d == 0
        if zero_mask[y0:y1, x0:x1].mean() > max_zero_frac:
            return img, False, "zero_budget"
        cleaned = img.copy()
        cleaned[zero_mask] = 0
    else:
        cleaned = img

    return cleaned[y0:y1, x0:x1], True, None


def check_separate_roots(src_root: str | Path, dst_root: str | Path) -> None:
    """Refuse an output folder that could overwrite source images."""
    src, dst = Path(src_root).resolve(), Path(dst_root).resolve()
    if src == dst or src in dst.parents or dst in src.parents:
        raise ValueError("--src and --dst must be separate folders; source images are never modified")


def process_tree(src_root: str | Path, dst_root: str | Path, args: argparse.Namespace) -> None:
    """Recursively process an image directory tree."""
    check_separate_roots(src_root, dst_root)
    src_path = Path(src_root)
    all_imgs = sorted(
        p for p in src_path.rglob("*") if p.is_file() and p.suffix.lower() in VALID_EXTS
    )
    if not all_imgs:
        print(f"No images found in {src_path}")
        return

    n_cleaned = 0
    n_copied = 0
    n_failed = 0
    skip_reasons: Counter[str] = Counter()

    for img_path in all_imgs:
        rel_path = img_path.relative_to(src_path)
        dest_path = Path(dst_root) / rel_path
        img = read_image(img_path)
        if img is None:
            n_failed += 1
            continue

        cleaned, was_cleaned, reason = clean_single_image(
            img,
            margin=args.margin,
            min_area_ratio=args.min_area_ratio,
            fixed_threshold=args.threshold,
            inscribed=args.inscribed,
            min_extent=args.min_extent,
            min_capture=args.min_capture,
            max_zero_frac=args.max_zero_frac,
            zero_corners=not args.no_zero,
        )
        if write_image(cleaned, dest_path):
            if was_cleaned:
                n_cleaned += 1
            else:
                n_copied += 1
                if reason:
                    skip_reasons[reason] += 1
        else:
            n_failed += 1

    print(
        f"[v6 Done] cleaned={n_cleaned}, copied={n_copied}, failed={n_failed}, "
        f"skip_reasons={dict(skip_reasons)}"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Remove endoscopy black sidebars (v6)")
    parser.add_argument("--src", required=True, help="Source image directory")
    parser.add_argument("--dst", required=True, help="Destination directory, separate from --src")
    parser.add_argument("--margin", type=int, default=8)
    parser.add_argument("--min-area-ratio", type=float, default=0.05)
    parser.add_argument("--threshold", type=int, default=None)
    parser.add_argument("--inscribed", action="store_true")
    parser.add_argument("--min-extent", type=float, default=0.60)
    parser.add_argument("--min-capture", type=float, default=0.80)
    parser.add_argument("--max-zero-frac", type=float, default=0.20)
    parser.add_argument("--no-zero", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    process_tree(args.src, args.dst, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
