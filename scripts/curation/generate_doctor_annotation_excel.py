"""Generate 2-tab Clinical Review Workbook (Main MSE Cutoff + Island Tag Naming).

Creates a two-sheet Excel template locally for clinician calibration:
  Tab 1 (1_Main_MSE切點評分): 100 stratified images across 10 MSE tiers (Main-0 / Main-1).
  Tab 2 (2_Islands_Tag命名): 50 stratified images across discovered DBSCAN islands.

Important privacy rule: generated `.xlsx` files embed clinical thumbnails and must remain
local/gitignored (never committed to git).
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from PIL import Image, ImageOps

DEFAULT_MAIN_TIERS = [
    (0.0, 0.3, "[0.0, 0.3)", 3, "極低誤差 (最乾淨白光黏膜與息肉)"),
    (0.3, 0.6, "[0.3, 0.6)", 4, "標準乾淨白光 / 輕微血管紋理"),
    (0.6, 0.8, "[0.6, 0.8)", 5, "黏膜皺摺 / 水泡 / 局部染色"),
    (0.8, 1.0, "[0.8, 1.0)", 6, "較暗腸腔 / 導管或陰影干擾初現"),
    (1.0, 1.2, "[1.0, 1.2)", 6, "過渡區前段 (圈套器 / 反光)"),
    (1.2, 1.4, "[1.2, 1.4)", 7, "★臨界前段 (倒轉鏡身 / 止血夾初現)"),
    (1.4, 1.6, "[1.4, 1.6)", 7, "★臨界後段 (出血 / ESD染色 / 多止血夾)"),
    (1.6, 2.0, "[1.6, 2.0)", 5, "高誤差 (金屬反光 / 術後潰瘍創面)"),
    (2.0, 2.6, "[2.0, 2.6)", 4, "重度異常 (紗布 / 大量鮮血遮擋)"),
    (2.6, 100.0, "≥ 2.6", 3, "極端離群 (鏡頭塗抹 / 完全失焦)"),
]

DEFAULT_ISLAND_CONFIGS = [
    ("Island-1", 10, "透明帽 (Transparent Cap) / 水下視野 / 正常黏膜"),
    ("Island-3", 8, "特寫黏膜 / 離體大頭針固定病理標本"),
    ("Island-4", 5, "灰階畫面 / 體外內視鏡機身與編號文字"),
    ("Island-5", 8, "息肉切除後創面 / 多支止血夾 / 疤痕組織"),
    ("Island-6", 5, "全黑無效畫面 / EUS 內視鏡超音波介面"),
    ("NewIsland-A", 8, "★新分出孤島：肛周外部皮膚 / 肛周毛髮 / 肛門外景"),
    ("NewIsland-B", 6, "★新分出孤島：多發性 / 結節狀息肉 (建議確認是否保留)"),
]


def _patient_codes(raw_ids: pd.Series) -> pd.Series:
    """Give each patient a random code; a hash of the ID could be reversed by guessing."""
    unique = raw_ids.unique()
    codes = np.random.default_rng().permutation(len(unique)) + 1
    return raw_ids.map({raw: f"P_{code:05d}" for raw, code in zip(unique, codes)})


def sample_diverse_by_mse(
    sub_df: pd.DataFrame,
    k: int,
    patient_col: str = "patient_id",
    mse_col: str = "mse",
) -> pd.DataFrame:
    """Sample k items evenly across MSE quantiles while maximizing unique patients."""
    if len(sub_df) <= k or k <= 0:
        return sub_df.sort_values(mse_col).reset_index(drop=True)

    sub_sorted = sub_df.sort_values(mse_col).reset_index(drop=True)
    n = len(sub_sorted)
    targets = np.linspace(0.05, 0.95, k)
    used_indices: set[int] = set()
    used_patients: set[str] = set()
    chosen_rows = []

    has_pid = patient_col in sub_sorted.columns

    for q in targets:
        target_pos = int(round(q * (n - 1)))
        best_idx: Optional[int] = None
        for radius in range(n):
            for cand in (target_pos + radius, target_pos - radius):
                if 0 <= cand < n and cand not in used_indices:
                    pid = str(sub_sorted.loc[cand, patient_col]) if has_pid else str(cand)
                    if pid not in used_patients:
                        best_idx = cand
                        break
            if best_idx is not None:
                break

        if best_idx is None:
            for radius in range(n):
                for cand in (target_pos + radius, target_pos - radius):
                    if 0 <= cand < n and cand not in used_indices:
                        best_idx = cand
                        break
                if best_idx is not None:
                    break

        assert best_idx is not None
        used_indices.add(best_idx)
        if has_pid:
            used_patients.add(str(sub_sorted.loc[best_idx, patient_col]))
        chosen_rows.append(sub_sorted.loc[best_idx])

    return pd.DataFrame(chosen_rows).sort_values(mse_col).reset_index(drop=True)


def prepare_thumbnail(img_path: str, thumb_dir: Path, prefix: str, size: tuple[int, int] = (180, 180)) -> Path:
    """Render a fixed-size JPEG thumbnail for Excel embedding."""
    out_path = thumb_dir / f"{prefix}.jpg"
    try:
        with Image.open(img_path) as im:
            im_fit = ImageOps.fit(im.convert("RGB"), size, method=Image.Resampling.LANCZOS)
            im_fit.save(out_path, format="JPEG", quality=88)
    except Exception:
        blank = Image.new("RGB", size, (235, 235, 235))
        blank.save(out_path, format="JPEG", quality=85)
    return out_path


def build_annotation_workbook(
    df: pd.DataFrame,
    out_xlsx: str | Path,
    anonymize_ids: bool = True,
    patient_col: str = "patient_id",
) -> Path:
    """Create the 2-tab Doctor Annotation workbook from a clustered+MSE DataFrame."""
    import xlsxwriter

    df = df.copy()
    if patient_col not in df.columns:
        df[patient_col] = [f"case_{i:06d}" for i in range(len(df))]
    df["_raw_patient"] = df[patient_col]
    if anonymize_ids:
        df[patient_col] = _patient_codes(df[patient_col].astype(str))
    left_out = set(df["cluster_name"]) - {"Main-0", "Main-1"} - {c[0] for c in DEFAULT_ISLAND_CONFIGS}
    if left_out:
        print(f"[Workbook] Clusters not sampled: {', '.join(sorted(left_out))}")

    m_all = df[df["cluster_name"].isin(["Main-0", "Main-1"])]
    total_main_pop = max(len(m_all), 1)
    main_samples = []
    tier_pop_stats = []

    for l_bound, r_bound, tier_str, k_each, desc in DEFAULT_MAIN_TIERS:
        m0_sub = df[(df["cluster_name"] == "Main-0") & (df["mse"] >= l_bound) & (df["mse"] < r_bound)]
        m1_sub = df[(df["cluster_name"] == "Main-1") & (df["mse"] >= l_bound) & (df["mse"] < r_bound)]
        tier_pop_stats.append(
            {
                "tier": tier_str,
                "tot_pop": len(m0_sub) + len(m1_sub),
                "pct_pop": (len(m0_sub) + len(m1_sub)) / total_main_pop,
                "k_each": k_each,
                "desc": desc,
            }
        )

    for cname, prefix in [("Main-0", "M0"), ("Main-1", "M1")]:
        idx_counter = 1
        for l_bound, r_bound, tier_str, k_each, _desc in DEFAULT_MAIN_TIERS:
            sub = df[(df["cluster_name"] == cname) & (df["mse"] >= l_bound) & (df["mse"] < r_bound)]
            picked = sample_diverse_by_mse(sub, k_each, patient_col=patient_col)
            for _, row in picked.iterrows():
                main_samples.append(
                    {
                        "sample_id": f"{prefix}-{idx_counter:02d}",
                        "cluster_name": cname,
                        "tier": tier_str,
                        "mse": float(row["mse"]),
                        "patient_id": str(row[patient_col]),
                        "raw_patient_id": str(row["_raw_patient"]),
                        "filename": "" if anonymize_ids else Path(str(row["path"])).name,
                        "path": str(row["path"]),
                    }
                )
                idx_counter += 1

    main_sample_df = pd.DataFrame(main_samples)

    island_samples = []
    island_pop_stats = []
    total_all = max(len(df), 1)
    for cname, k_pick, ai_hint in DEFAULT_ISLAND_CONFIGS:
        sub = df[df["cluster_name"] == cname]
        if sub.empty:
            continue
        island_pop_stats.append(
            {
                "cluster_name": cname,
                "total_n": len(sub),
                "pct_all": len(sub) / total_all,
                "mse_min": float(sub["mse"].min()),
                "mse_med": float(sub["mse"].median()),
                "mse_max": float(sub["mse"].max()),
                "k_pick": k_pick,
                "ai_hint": ai_hint,
            }
        )
        picked = sample_diverse_by_mse(sub, k_pick, patient_col=patient_col)
        short_code = (
            cname.replace("Island-", "I").replace("NewIsland-A", "NA").replace("NewIsland-B", "NB")
        )
        n_p = max(len(picked), 1)
        for i, (_, row) in enumerate(picked.iterrows()):
            q_lbl = "Low MSE" if i < n_p / 3 else ("Mid MSE" if i < 2 * n_p / 3 else "High MSE")
            island_samples.append(
                {
                    "sample_id": f"{short_code}-{i+1:02d}",
                    "cluster_name": cname,
                    "quantile_tier": q_lbl,
                    "mse": float(row["mse"]),
                    "patient_id": str(row[patient_col]),
                    "raw_patient_id": str(row["_raw_patient"]),
                    "filename": "" if anonymize_ids else Path(str(row["path"])).name,
                    "path": str(row["path"]),
                }
            )
    island_sample_df = pd.DataFrame(island_samples)

    out_path = Path(out_xlsx)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # Keep temporary thumbnails alive until wb.close() completes zip packaging.
    with tempfile.TemporaryDirectory(prefix="endo_thumbs_") as tmp_str:
        tmp_dir = Path(tmp_str)
        wb = xlsxwriter.Workbook(str(out_path))
        font_name = "Microsoft JhengHei"

        fmt_title = wb.add_format({"bold": True, "font_size": 14, "font_color": "#FFFFFF", "bg_color": "#1F4E78", "align": "center", "valign": "vcenter", "font_name": font_name})
        fmt_subtitle = wb.add_format({"font_size": 10, "font_color": "#333333", "bg_color": "#D9E1F2", "align": "left", "valign": "vcenter", "text_wrap": True, "border": 1, "font_name": font_name})
        fmt_hdr = wb.add_format({"bold": True, "font_size": 11, "font_color": "#FFFFFF", "bg_color": "#2F5597", "align": "center", "valign": "vcenter", "text_wrap": True, "border": 1, "font_name": font_name})
        fmt_hdr_yellow = wb.add_format({"bold": True, "font_size": 11, "font_color": "#000000", "bg_color": "#FFD966", "align": "center", "valign": "vcenter", "text_wrap": True, "border": 1, "font_name": font_name})
        fmt_hdr_sum = wb.add_format({"bold": True, "font_size": 10.5, "font_color": "#FFFFFF", "bg_color": "#305496", "align": "center", "valign": "vcenter", "text_wrap": True, "border": 1, "font_name": font_name})
        fmt_cell = wb.add_format({"font_size": 10.5, "align": "center", "valign": "vcenter", "border": 1, "text_wrap": True, "font_name": font_name})
        fmt_cell_left = wb.add_format({"font_size": 10, "align": "left", "valign": "vcenter", "border": 1, "text_wrap": True, "font_name": font_name})
        fmt_num = wb.add_format({"font_size": 10.5, "align": "right", "valign": "vcenter", "border": 1, "num_format": "#,##0", "font_name": font_name})
        fmt_mse = wb.add_format({"font_size": 10.5, "align": "center", "valign": "vcenter", "border": 1, "num_format": "0.000", "font_name": font_name})
        fmt_pct = wb.add_format({"font_size": 10.5, "align": "center", "valign": "vcenter", "border": 1, "num_format": "0.0%", "font_name": font_name})
        fmt_input = wb.add_format({"font_size": 11, "align": "center", "valign": "vcenter", "bg_color": "#FFF9DB", "border": 1, "border_color": "#BF9000", "text_wrap": True, "font_name": font_name})
        fmt_input_left = wb.add_format({"font_size": 10.5, "align": "left", "valign": "vcenter", "bg_color": "#FFF9DB", "border": 1, "border_color": "#BF9000", "text_wrap": True, "font_name": font_name})

        # Tab 1: 1_Main_MSE切點評分 (9 cols A..I)
        ws1 = wb.add_worksheet("1_Main_MSE切點評分")
        for c_i, w in enumerate([13, 13, 14, 11, 29, 18, 18, 25, 30]):
            ws1.set_column(c_i, c_i, w)
        ws1.merge_range("A1:I1", "大腸鏡 SSL 訓練集清理 — Main 主大陸 MSE 切點醫師評分表", fmt_title)
        ws1.merge_range("A2:I2", "由第 18 列起檢視抽樣影像，於 F~H 欄進行評估，上方統計區自動彙整各區段可用率。", fmt_subtitle)
        ws1.merge_range("A3:I3", "第一部分：Main 各 MSE 區段可用率即時統計總表", fmt_hdr_sum)
        sum_h1 = ["MSE 區段", "母體張數", "佔 Main 比例", "抽樣數", "視覺特徵參考", "Main-0 保留數", "Main-1 保留數", "區段可用率 (%)", "已評張數狀態"]
        for c_i, h_txt in enumerate(sum_h1):
            ws1.write(3, c_i, h_txt, fmt_hdr_sum)

        t1_data_start = 17
        xl_s1 = t1_data_start + 1
        xl_e1 = t1_data_start + max(len(main_sample_df), 1)
        for t_i, st in enumerate(tier_pop_stats):
            r_s = 4 + t_i
            r_xl = r_s + 1
            ws1.write(r_s, 0, st["tier"], fmt_cell)
            ws1.write(r_s, 1, st["tot_pop"], fmt_num)
            ws1.write(r_s, 2, st["pct_pop"], fmt_pct)
            ws1.write(r_s, 3, f"{st['k_each']*2} 張", fmt_cell)
            ws1.write(r_s, 4, st["desc"], fmt_cell_left)
            ws1.write_formula(r_s, 5, f'=COUNTIFS($B${xl_s1}:$B${xl_e1},"Main-0",$C${xl_s1}:$C${xl_e1},A{r_xl},$F${xl_s1}:$F${xl_e1},"保留 (可用)")', fmt_cell, value=0)
            ws1.write_formula(r_s, 6, f'=COUNTIFS($B${xl_s1}:$B${xl_e1},"Main-1",$C${xl_s1}:$C${xl_e1},A{r_xl},$F${xl_s1}:$F${xl_e1},"保留 (可用)")', fmt_cell, value=0)
            ws1.write_formula(r_s, 7, f'=IFERROR((F{r_xl}+G{r_xl})/COUNTIFS($C${xl_s1}:$C${xl_e1},A{r_xl},$F${xl_s1}:$F${xl_e1},"<>"),"尚無評分")', fmt_pct, value="尚無評分")
            ws1.write_formula(r_s, 8, f'="保留 "&(F{r_xl}+G{r_xl})&" / 剔除 "&COUNTIFS($C${xl_s1}:$C${xl_e1},A{r_xl},$F${xl_s1}:$F${xl_e1},"剔除 (不可用)")', fmt_cell, value="保留 0 / 剔除 0")

        bot_h1 = ["編號", "分群", "MSE 區段", "MSE 值", "影像預覽 (180×180)", "是否保留 (可用)", "品質評分 (1-5)", "主要問題 Tag", "去識別 ID / 檔名"]
        for c_i, h_txt in enumerate(bot_h1):
            ws1.write(16, c_i, h_txt, fmt_hdr_yellow if c_i in (5, 6, 7) else fmt_hdr)

        for idx, row in main_sample_df.iterrows():
            r_xl = t1_data_start + idx
            ws1.set_row(r_xl, 142)
            ws1.write(r_xl, 0, row["sample_id"], fmt_cell)
            ws1.write(r_xl, 1, row["cluster_name"], fmt_cell)
            ws1.write(r_xl, 2, row["tier"], fmt_cell)
            ws1.write(r_xl, 3, row["mse"], fmt_mse)
            thumb = prepare_thumbnail(row["path"], tmp_dir, f"t1_{row['sample_id']}")
            ws1.insert_image(r_xl, 4, str(thumb), {"x_offset": 8, "y_offset": 4, "x_scale": 1.0, "y_scale": 1.0, "object_position": 1})
            ws1.write(r_xl, 5, "", fmt_input)
            ws1.write(r_xl, 6, "", fmt_input)
            ws1.write(r_xl, 7, "", fmt_input_left)
            ws1.write(r_xl, 8, f"{row['patient_id']}\n{row['filename']}".strip(), fmt_cell_left)

        if not main_sample_df.empty:
            ws1.data_validation(t1_data_start, 5, t1_data_start + len(main_sample_df) - 1, 5, {"validate": "list", "source": ["保留 (可用)", "剔除 (不可用)"]})

        # Tab 2: 2_Islands_Tag命名 (8 cols A..H)
        ws2 = wb.add_worksheet("2_Islands_Tag命名")
        for c_i, w in enumerate([15, 19, 17, 11, 32, 20, 24, 34]):
            ws2.set_column(c_i, c_i, w)
        n_islands = max(len(island_pop_stats), 1)
        is_start_row = 4 + n_islands + 2
        xl_is_s = is_start_row + 1
        xl_is_e = is_start_row + max(len(island_sample_df), 1)

        ws2.merge_range("A1:H1", "孤島群臨床 Tag 命名與排除確認表", fmt_title)
        ws2.merge_range("A2:H2", "請檢視代表樣本後於 G~H 欄確認整群處置與臨床說明。", fmt_subtitle)
        ws2.merge_range("A3:H3", "第一部分：孤島群最終處置確認", fmt_hdr_sum)
        sum_h2 = ["Island 編號", "資料集總張數", "MSE 中位數 (範圍)", "抽樣數", "視覺觀察參考", "抽樣確認進度", "最終處置確認", "臨床補充說明"]
        for c_i, h_txt in enumerate(sum_h2):
            ws2.write(3, c_i, h_txt, fmt_hdr_yellow if c_i == 6 else fmt_hdr_sum)

        for i_idx, ist in enumerate(island_pop_stats):
            r_i = 4 + i_idx
            r_xl = r_i + 1
            ws2.write(r_i, 0, ist["cluster_name"], fmt_cell)
            ws2.write(r_i, 1, f"{ist['total_n']:,} 張 ({ist['pct_all']*100:.2f}%)", fmt_cell)
            ws2.write(r_i, 2, f"{ist['mse_med']:.2f} ({ist['mse_min']:.2f}~{ist['mse_max']:.2f})", fmt_cell)
            ws2.write(r_i, 3, f"{ist['k_pick']} 張", fmt_cell)
            ws2.write(r_i, 4, ist["ai_hint"], fmt_cell_left)
            ws2.write_formula(r_i, 5, f'="排除 "&COUNTIFS($B${xl_is_s}:$B${xl_is_e},A{r_xl},$F${xl_is_s}:$F${xl_is_e},"確認排除")&" / 可用 "&COUNTIFS($B${xl_is_s}:$B${xl_is_e},A{r_xl},$F${xl_is_s}:$F${xl_is_e},"其實可用")', fmt_cell, value="排除 0 / 可用 0")
            ws2.write(r_i, 6, "", fmt_input)
            ws2.write(r_i, 7, "", fmt_input_left)

        bot_h2 = ["編號", "Island 編號", "MSE 層級", "MSE 值", "影像預覽 (180×180)", "單張確認排除?", "單張備註", "去識別 ID / 檔名"]
        hdr_row_t2 = 4 + n_islands + 1
        for c_i, h_txt in enumerate(bot_h2):
            ws2.write(hdr_row_t2, c_i, h_txt, fmt_hdr_yellow if c_i == 5 else fmt_hdr)

        for idx, row in island_sample_df.iterrows():
            r_xl = is_start_row + idx
            ws2.set_row(r_xl, 142)
            ws2.write(r_xl, 0, row["sample_id"], fmt_cell)
            ws2.write(r_xl, 1, row["cluster_name"], fmt_cell)
            ws2.write(r_xl, 2, row["quantile_tier"], fmt_cell)
            ws2.write(r_xl, 3, row["mse"], fmt_mse)
            thumb = prepare_thumbnail(row["path"], tmp_dir, f"t2_{row['sample_id']}")
            ws2.insert_image(r_xl, 4, str(thumb), {"x_offset": 8, "y_offset": 4, "x_scale": 1.0, "y_scale": 1.0, "object_position": 1})
            ws2.write(r_xl, 5, "", fmt_input)
            ws2.write(r_xl, 6, "", fmt_input_left)
            ws2.write(r_xl, 7, f"{row['patient_id']}\n{row['filename']}".strip(), fmt_cell_left)

        wb.close()

    # The workbook shows codes only; this local file links each sample back to its image.
    key_cols = ["sample_id", "patient_id", "raw_patient_id", "path"]
    pd.DataFrame(main_samples + island_samples, columns=key_cols).to_csv(
        out_path.with_suffix(".key.csv"), index=False
    )
    return out_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate Doctor Annotation Excel Workbook")
    parser.add_argument("--input-csv", required=True, help="Local clustered + MSE CSV path")
    parser.add_argument("--output-xlsx", default="./outputs/NTU_Endoscopy_Doctor_Annotation.xlsx")
    parser.add_argument("--no-anonymize", action="store_true", help="Show real patient IDs and file names")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    df = pd.read_csv(args.input_csv)
    out = build_annotation_workbook(df, args.output_xlsx, anonymize_ids=not args.no_anonymize)
    print(f"[Saved Workbook] {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
