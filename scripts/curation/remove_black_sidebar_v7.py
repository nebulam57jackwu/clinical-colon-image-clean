"""Exam-Consensus Viewport Mask black sidebar removal (v7).

Improvements over v6:
  1. Two-pass exam-level consensus grouping frames by (exam_dir, orig_w, orig_h).
  2. Builds a dilated majority-vote viewport mask (>= 0.40 consensus + 7x7 dilation)
     and median bounding box from clean full-size sibling frames.
  3. Fixes diagonal/narrow clipping on dark-lumen frames whose v6 crop is < 92% of
     the exam's consensus viewport dimensions.
  4. Rescues dark-lumen frames rejected by v6 (zero_budget / low_capture / fragmented_shape)
     via exam consensus or global resolution fallback.
  5. Keeps non-endoscopic full-frame photos untouched (margins_not_black / no_component).
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np
import pandas as pd

try:
    from .remove_black_sidebar import (
        VALID_EXTS,
        clean_single_image,
        estimate_black_level,
        find_main_component,
        read_image,
        write_image,
    )
except ImportError:  # pragma: no cover - direct script execution
    from remove_black_sidebar import (
        VALID_EXTS,
        clean_single_image,
        estimate_black_level,
        find_main_component,
        read_image,
        write_image,
    )

V7_EXTS = VALID_EXTS | {".dcm"}

_G_SRC: Optional[Path] = None
_G_DST: Optional[Path] = None
_G_DELETE_SRC: bool = False
_G_MASKS: dict[str, np.ndarray] = {}


def _scan_one_v6(path_str: str) -> dict[str, Any]:
    img = read_image(path_str)
    if img is None:
        return {
            "path": path_str,
            "exam_dir": str(Path(path_str).parent),
            "orig_w": 0,
            "orig_h": 0,
            "v6_cleaned": 0,
            "v6_reason": "read_error",
            "v6_w": 0,
            "v6_h": 0,
        }
    oh, ow = img.shape[:2]
    cl, was_cleaned, reason = clean_single_image(img)
    ch, cw = cl.shape[:2] if was_cleaned else (oh, ow)
    return {
        "path": path_str,
        "exam_dir": str(Path(path_str).parent),
        "orig_w": ow,
        "orig_h": oh,
        "v6_cleaned": int(was_cleaned),
        "v6_reason": reason or "",
        "v6_w": cw,
        "v6_h": ch,
    }


def build_consensus_mask(
    sample_paths: list[str], target_ow: int, target_oh: int
) -> Optional[tuple[int, int, int, int, np.ndarray]]:
    """Build dilated majority-vote viewport mask and median bbox from sibling frames."""
    masks: list[np.ndarray] = []
    bboxes: list[tuple[int, int, int, int]] = []
    for p in sample_paths:
        img = read_image(p)
        if img is None or img.shape[1] != target_ow or img.shape[0] != target_oh:
            continue
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        thr = min(int(estimate_black_level(gray)) + 8, 64)
        comp, _ = find_main_component(gray, thr, 0.05)
        if comp is None:
            continue
        rows = np.flatnonzero(comp.any(axis=1))
        cols = np.flatnonzero(comp.any(axis=0))
        x0 = max(int(cols[0]) - 1, 0)
        x1 = min(int(cols[-1]) + 2, target_ow)
        y0 = max(int(rows[0]) - 1, 0)
        y1 = min(int(rows[-1]) + 2, target_oh)
        masks.append(comp)
        bboxes.append((x0, y0, x1, y1))
    if not masks:
        return None
    u_mask = (np.mean(np.stack(masks, axis=0), axis=0) >= 0.4).astype(np.uint8)
    u_mask = cv2.dilate(u_mask, np.ones((7, 7), np.uint8), iterations=1)
    ex_x0 = int(np.median([b[0] for b in bboxes]))
    ex_y0 = int(np.median([b[1] for b in bboxes]))
    ex_x1 = int(np.median([b[2] for b in bboxes]))
    ex_y1 = int(np.median([b[3] for b in bboxes]))
    return (ex_x0, ex_y0, ex_x1, ex_y1, u_mask)


def build_v7_plan(
    scan_rows: list[dict[str, Any]],
) -> tuple[list[tuple[str, str, Optional[tuple[int, int, int, int]], Optional[str], str]], dict[str, np.ndarray], Counter]:
    """Build Pass-2 cropping tasks, consensus masks dict, and plan counters."""
    groups: dict[tuple[str, int, int], list[dict[str, Any]]] = defaultdict(list)
    for r in scan_rows:
        if r["orig_w"] > 0:
            groups[(r["exam_dir"], r["orig_w"], r["orig_h"])].append(r)

    global_samples: dict[tuple[int, int], list[str]] = defaultdict(list)
    for (_exam_dir, ow, oh), rows in groups.items():
        clean_rows = [r for r in rows if r["v6_cleaned"] == 1]
        if not clean_rows:
            continue
        ref_w = float(np.percentile([r["v6_w"] for r in clean_rows], 90))
        ref_h = float(np.percentile([r["v6_h"] for r in clean_rows], 90))
        full_rows = [
            r for r in clean_rows if r["v6_w"] >= 0.92 * ref_w and r["v6_h"] >= 0.92 * ref_h
        ]
        for r in full_rows[:2]:
            if len(global_samples[(ow, oh)]) < 30:
                global_samples[(ow, oh)].append(r["path"])

    masks_dict: dict[str, np.ndarray] = {}
    global_consensus: dict[tuple[int, int], tuple[tuple[int, int, int, int], str]] = {}
    for (ow, oh), spaths in global_samples.items():
        res = build_consensus_mask(spaths, ow, oh)
        if res is not None:
            gkey = f"GLOBAL_{ow}_{oh}"
            masks_dict[gkey] = res[4]
            global_consensus[(ow, oh)] = (res[:4], gkey)

    tasks: list[tuple[str, str, Optional[tuple[int, int, int, int]], Optional[str], str]] = []
    plan_stats: Counter = Counter()

    for (exam_dir, ow, oh), rows in groups.items():
        clean_rows = [r for r in rows if r["v6_cleaned"] == 1]
        ex_cons = None
        if clean_rows:
            ref_w = float(np.percentile([r["v6_w"] for r in clean_rows], 90))
            ref_h = float(np.percentile([r["v6_h"] for r in clean_rows], 90))
            full_rows = [
                r for r in clean_rows if r["v6_w"] >= 0.92 * ref_w and r["v6_h"] >= 0.92 * ref_h
            ]
            if full_rows:
                res = build_consensus_mask([r["path"] for r in full_rows[:8]], ow, oh)
                if res is not None:
                    ekey = f"{exam_dir}__{ow}_{oh}"
                    masks_dict[ekey] = res[4]
                    ex_cons = (res[:4], ekey)

        for r in rows:
            p = r["path"]
            if r["v6_cleaned"] == 1 and ex_cons is not None:
                bbox, mkey = ex_cons
                ex_w, ex_h = bbox[2] - bbox[0], bbox[3] - bbox[1]
                if r["v6_w"] < 0.92 * ex_w or r["v6_h"] < 0.92 * ex_h:
                    tasks.append((p, "consensus", bbox, mkey, "v7_fixed_clipped"))
                    plan_stats["v7_fixed_clipped"] += 1
                else:
                    tasks.append((p, "v6", None, None, "v6_ok"))
                    plan_stats["v6_ok"] += 1
            elif r["v6_cleaned"] == 0 and r["v6_reason"] in (
                "zero_budget",
                "low_capture",
                "fragmented_shape",
            ):
                cons = ex_cons if ex_cons is not None else global_consensus.get((ow, oh))
                if cons is not None:
                    bbox, mkey = cons
                    rsn = f"v7_rescued_{r['v6_reason']}"
                    tasks.append((p, "consensus", bbox, mkey, rsn))
                    plan_stats[rsn] += 1
                else:
                    tasks.append((p, "v6", None, None, r["v6_reason"]))
                    plan_stats[f"kept_{r['v6_reason']}"] += 1
            else:
                rsn = r["v6_reason"] or "v6_ok"
                tasks.append((p, "v6", None, None, rsn))
                plan_stats["v6_ok" if r["v6_cleaned"] == 1 else f"kept_{rsn}"] += 1

    return tasks, masks_dict, plan_stats


def _init_worker(src_root: str, dst_root: str, delete_src: bool, masks_dict: dict[str, np.ndarray]) -> None:
    global _G_SRC, _G_DST, _G_DELETE_SRC, _G_MASKS
    _G_SRC = Path(src_root)
    _G_DST = Path(dst_root)
    _G_DELETE_SRC = delete_src
    _G_MASKS = masks_dict


def _process_one_v7(task: tuple[str, str, Optional[tuple[int, int, int, int]], Optional[str], str]):
    assert _G_SRC is not None and _G_DST is not None
    p_str, mode, bbox, mask_key, reason = task
    src_path = Path(p_str)
    rel = src_path.relative_to(_G_SRC)
    dst_path = _G_DST / rel
    if dst_path.suffix.lower() == ".dcm":
        dst_path = dst_path.with_suffix(".png")

    img = read_image(src_path)
    if img is None:
        return (p_str, 0, 0, "read_error", 0, 0, 0, 0)

    oh, ow = img.shape[:2]
    if mode == "consensus" and bbox is not None and mask_key is not None:
        x0, y0, x1, y1 = bbox
        u_mask = _G_MASKS[mask_key]
        out_img = img.copy()
        out_img[u_mask == 0] = 0
        out_img = out_img[y0:y1, x0:x1]
        was_cleaned = 1
        final_reason = reason
    else:
        out_img, wc, rsn = clean_single_image(img)
        was_cleaned = int(wc)
        final_reason = rsn or "v6_ok"

    ch, cw = out_img.shape[:2]
    ok = write_image(out_img, dst_path)
    if ok and _G_DELETE_SRC and dst_path.exists() and dst_path.stat().st_size > 0:
        try:
            src_path.unlink()
        except Exception:
            pass
    return (p_str, int(ok), was_cleaned, final_reason, ow, oh, cw, ch)


def run_v7_pipeline(
    src_root: str | Path,
    dst_root: str | Path,
    workers: int = 1,
    delete_src: bool = False,
    audit_csv: Optional[str | Path] = None,
) -> pd.DataFrame:
    """Execute full two-pass v7 exam-consensus black-sidebar removal."""
    src_path = Path(src_root)
    dst_path = Path(dst_root)
    dst_path.mkdir(parents=True, exist_ok=True)

    all_imgs = sorted(
        str(p) for p in src_path.rglob("*") if p.is_file() and p.suffix.lower() in V7_EXTS
    )
    if not all_imgs:
        return pd.DataFrame(
            columns=["path", "ok", "was_cleaned", "reason", "orig_w", "orig_h", "crop_w", "crop_h"]
        )

    t0 = time.time()
    if workers <= 1:
        scan_rows = [_scan_one_v6(p) for p in all_imgs]
    else:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            scan_rows = list(ex.map(_scan_one_v6, all_imgs, chunksize=64))

    tasks, masks_dict, plan_stats = build_v7_plan(scan_rows)
    print(f"[v7 Plan] total={len(all_imgs):,} stats={dict(plan_stats)}")

    if workers <= 1:
        _init_worker(str(src_path), str(dst_path), delete_src, masks_dict)
        results = [_process_one_v7(t) for t in tasks]
    else:
        with ProcessPoolExecutor(
            max_workers=workers,
            initializer=_init_worker,
            initargs=(str(src_path), str(dst_path), delete_src, masks_dict),
        ) as ex:
            results = list(ex.map(_process_one_v7, tasks, chunksize=32))

    df_audit = pd.DataFrame(
        results,
        columns=["path", "ok", "was_cleaned", "reason", "orig_w", "orig_h", "crop_w", "crop_h"],
    )
    if audit_csv:
        Path(audit_csv).parent.mkdir(parents=True, exist_ok=True)
        df_audit.to_csv(audit_csv, index=False)

    print(f"[v7 Done] elapsed={time.time()-t0:.1f}s ok={int(df_audit['ok'].sum()):,}/{len(df_audit):,}")
    return df_audit


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Remove black sidebar v7 (Exam-Consensus)")
    parser.add_argument("--src", required=True, help="Source root directory")
    parser.add_argument("--dst", required=True, help="Destination root directory")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument(
        "--delete-src",
        action="store_true",
        help="Delete source image after successful cropped write",
    )
    parser.add_argument("--audit-csv", type=str, default=None)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    run_v7_pipeline(
        src_root=args.src,
        dst_root=args.dst,
        workers=args.workers,
        delete_src=args.delete_src,
        audit_csv=args.audit_csv,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
