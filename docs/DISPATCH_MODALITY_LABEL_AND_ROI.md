# 分派單：NBI/IEE 來源標註、分組與 ROI 框

對象：臨床助理（放射師）。

## 參考

- Schema：`schemas/classification_metadata.md`（v0.2）
- 範本：`templates/classification_metadata.csv.example`
- 驗證器：`scripts/validate_classification_metadata.py`
- 16 欄：schema_version, run_id, image_id, patient_key, lesion_group_id, frame_group_id, modality, magnification, device_id, roi_source, roi_box_xyxy, quality_status, quality_reason_codes, depth_label, label_source, label_revision

## 硬性規則

- NBI／IEE 只能依原始紀錄（內視鏡報告、設備紀錄）判定。**不得由路徑、檔名或資料夾名稱推斷。**
- 影像不得複製出受限環境；表格與 ROI 座標同樣屬受控資料，僅存於受限環境，不得提交公開 Git。來源識別碼與原始紀錄對照另存受控審核紀錄。

## 子任務

| # | 子任務 | 做法 | 輸出欄位 | 完成條件 |
|---|---|---|---|---|
| 1 | modality 來源標註 | 依原始紀錄判定 WLI／NBI／IEE／chromo／unknown／pending | `modality`；來源依據另存受控審核紀錄 | 已確認 modality 皆有可追溯的受控來源依據；無來源填 `unknown`；來源衝突填 `pending` 並列入醫師清單 |
| 2 | 病灶與畫面分組 | 依核准原始紀錄或協議分組；同病灶同 `lesion_group_id`，同 acquisition/video group 同 `frame_group_id`；不可由路徑、檔名或畫面順序推斷病灶 | `lesion_group_id`, `frame_group_id` | 同病灶 ID 一致；跨病人無共用 ID |
| 3 | ROI 框 | expert_box/model_proposal 使用半開區間 JSON `[x1,y1,x2,y2]`，需在影像邊界內；full_fov/unknown/pending 的座標留空 | `roi_box_xyxy`, `roi_source` | `roi_source` ∈ {full_fov, expert_box, model_proposal, unknown, pending}；model_proposal 不得自動升級為 expert_box |
| 4 | 品質 | 判定品質與原因 | `quality_status`, `quality_reason_codes` | `quality_status` 每列皆有合法值；`exclude` 必須提供非空 JSON 原因陣列，其餘依 schema 允許空白、unknown 或 pending |
| 5 | ROI 交付 | 座標以 sidecar CSV 的 `roi_box_xyxy` 為準，v0.2 不要求額外 ROI 檔 | sidecar CSV | 與 candidates 的 `image_id` 一一對應 |

每批填寫一致且非空的 `run_id`。本分派的 `depth_label`、`label_source`、`label_revision` 一律填 `pending`；`label_source` 與 `label_revision` 專屬深度標籤，不可填 modality 的來源識別碼。`magnification` 與 `device_id` 亦依 schema 填寫，未確認時保留 unknown/pending。

## 驗收（可執行）

```
python3 scripts/validate_classification_metadata.py \
  --candidates /controlled/runtime/candidates.csv \
  --metadata /controlled/runtime/classification_metadata.csv   # exit 0
head -1 /controlled/runtime/classification_metadata.csv | diff - <(head -1 templates/classification_metadata.csv.example)   # 無差異
```

另人工核對：modality 不是 unknown／pending 的列均有受控來源依據。驗證器不檢查這份外部來源紀錄，通過 CSV 驗證不代表臨床標註已核准。

## 醫師保留

`depth_label`（Tis／T1a／T1b）、來源衝突或不確定的標籤、所有 `expert_box` 的確認。
