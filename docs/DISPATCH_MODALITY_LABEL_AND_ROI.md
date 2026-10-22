# 分派單：NBI/IEE 來源標註、分組與 ROI 框

對象：臨床助理（放射師）。

## 參考

- Schema：`schemas/classification_metadata.md`（v0.2）
- 範本：`templates/classification_metadata.csv.example`
- 驗證器：`scripts/validate_classification_metadata.py`
- 16 欄：schema_version, run_id, image_id, patient_key, lesion_group_id, frame_group_id, modality, magnification, device_id, roi_source, roi_box_xyxy, quality_status, quality_reason_codes, depth_label, label_source, label_revision

## 硬性規則

- NBI／IEE 只能依原始紀錄（內視鏡報告、設備紀錄）判定。**不得由路徑、檔名或資料夾名稱推斷。**
- 影像不得複製出受限環境；輸出只含表格與 ROI 座標檔。

## 子任務

| # | 子任務 | 做法 | 輸出欄位 | 完成條件 |
|---|---|---|---|---|
| 1 | modality 來源標註 | 依原始紀錄判定 WLI／NBI／IEE／chromo／unknown／pending | `modality`, `label_source`（原始紀錄識別碼） | 非 unknown 者皆有 `label_source`；無來源填 `unknown`；來源衝突填 `pending` 並列入醫師清單 |
| 2 | 病灶與畫面分組 | 同病灶同 `lesion_group_id`；同批連續畫面同 `frame_group_id` | `lesion_group_id`, `frame_group_id` | 同病灶 ID 一致；跨病人無共用 ID |
| 3 | ROI 框 | 半開區間 `[x1,y1,x2,y2]`，需在影像邊界內 | `roi_box_xyxy`, `roi_source` | `roi_source` ∈ {full_fov, expert_box, model_proposal, unknown, pending}；model_proposal 不得自動升級為 expert_box |
| 4 | 品質 | 判定品質與原因 | `quality_status`, `quality_reason_codes` | 每列皆有值 |
| 5 | ROI 檔 | 依 schema 輸出 | ROI 檔 | 與 CSV 的 `image_id` 一一對應 |

每批填寫 `run_id` 與 `label_revision`。`depth_label` 一律填 `pending`。

## 驗收（可執行）

```
python scripts/validate_classification_metadata.py <輸出CSV>   # exit 0
head -1 <輸出CSV> | diff - <(head -1 templates/classification_metadata.csv.example)   # 無差異
```

另以 python csv 模組確認：modality 不是 unknown／pending 的列，`label_source` 非空。

## 醫師保留

`depth_label`（Tis／T1a／T1b）、來源衝突或不確定的標籤、所有 `expert_box` 的確認。
