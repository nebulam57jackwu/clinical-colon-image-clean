# Unsupervised Curation Pipeline: Black-Sidebar v7, AE MSE, Hybrid UMAP Clustering & Binary Filter

本文件彙整針對大腸鏡影像預篩選與清理所建立之無監督分群、Autoencoder 重建誤差（MSE）評分、跨資料集特徵對齊（Joint UMAP）與二元可用性過濾（Binary Curation Filter）流程與去識別化統計結果。

> [!IMPORTANT]
> 本公開文件與倉庫**嚴格遵守去識別化與資料隔離規範**：僅包含演算法程式、聚合統計數據與不含任何臨床影像/病患個資的 UMAP/統計圖表（`docs/figures/*.png`）；所有原始影像（`.dcm` / `.png`）、模型權重（`.pth` / `.npy`）、逐圖清單（`.csv`）及含縮圖之醫師標註試算表（`.xlsx`）均於本機執行並由 `.gitignore` 阻擋。

---

> [!NOTE]
> **結果的解讀限制**（2026-12-28 補充，數字未更動）
> - 二元過濾器學的是「分群 + MSE 切點」產生的規則標籤，尚無醫師判讀作為標準答案。第 5 節的 AUROC、準確率與攔截率代表與該規則的一致程度，不是臨床正確率。
> - Old 驗證集同時用來挑選訓練輪次與判定閾值，所以該組數值偏樂觀。
> - `NewIsland-A`、`NewIsland-B` 與 `Main-0`／`Main-1` 是人工看圖後的命名。分群程式只輸出 `Island-N`，新資料須先看圖，再以 `--rename` 指定名稱。
> - 去黑邊程式只寫入獨立的輸出資料夾，不刪除也不覆寫原始影像。

---

## 1. 整體清理與資料夾劃分架構（End-to-End Curation Workflow）

1. **v6/v7 雙階段病歷共識去黑邊（Black Sidebar Removal）**：[`scripts/curation/remove_black_sidebar.py`](../scripts/curation/remove_black_sidebar.py) 與 [`scripts/curation/remove_black_sidebar_v7.py`](../scripts/curation/remove_black_sidebar_v7.py)
   - **v6 單圖法**：四角背景 p50 閾值 + 最大連通元件 + **凸包（Convex Hull）+ 填洞**，保護暗色腸腔免於缺口裁切，並設有 `margins_not_black`、`zero_budget` 等四道防呆。
   - **v7 檢查共識法（Exam-Consensus）**：以同檢查目錄與解析度 `(exam_dir, orig_w, orig_h)` 建立多數決八角形遮罩；凡單圖裁切寬或高 `< 92%` 共識視窗（斜向暗腸腔過裁）或被 `zero_budget` / `low_capture` / `fragmented_shape` 拒裁者，自動套用同檢查共識框修復；體外標籤／病理標本則完整保留不裁切。
2. **ResNet50 特徵與 Autoencoder 重建 MSE 評分**：[`scripts/curation/autoencoder_mse_scoring.py`](../scripts/curation/autoencoder_mse_scoring.py)
   - 使用 ImageNet 預訓練 `ResNet50 (IMAGENET1K_V2)` 提取 2048 維全域視覺特徵（不做微調），經 Z-score 標準化後訓練對稱 MLP Autoencoder（`2048 -> 512 -> 128 -> 32 -> 128 -> 512 -> 2048`，30 epochs，`Adam lr=1e-3`）。
   - 主流正常黏膜重建誤差低（`MSE ~ 0.3–0.6`），離群樣態如止血夾、重度出血、鏡頭污損、體外機身與標本則呈現顯著高 MSE。
3. **兩階段混合 UMAP 分群（Hybrid Clustering）**：[`scripts/curation/umap_hybrid_clustering.py`](../scripts/curation/umap_hybrid_clustering.py)
   - 第一階段以 `DBSCAN (eps=0.22)` 於 cosine UMAP（`n_neighbors=15, min_dist=0.1`）分離遠洋結構孤島（Islands）與主大陸；第二階段以 `K-Means (k=2)` 將主大陸細分為 `Main-0`（標準白光黏膜/息肉）與 `Main-1`（近距/暗腸腔/染色等）。
4. **跨資料集 Joint UMAP 對齊與重複率驗證**：[`scripts/curation/joint_umap_alignment.py`](../scripts/curation/joint_umap_alignment.py)
   - 於完全無監督條件下合併 Old 62k + New 48k（總計 `110,784` 張）投影單一 Joint UMAP，量化 `kNN-20` 跨域混合率、同類孤島質心距離及 Cosine 相似度 (`>= 0.98`) 重複稽核。
5. **二元分類過濾器與 `Usable/` / `Unusable/` 資料夾劃分**：[`scripts/curation/train_binary_curation_filter.py`](../scripts/curation/train_binary_curation_filter.py)
   - 以 patient-disjoint `StratifiedGroupKFold` 訓練 `BinaryMLP (2048 -> 512 -> 128 -> 1)`，推論後以 `export_curation_split` 建立 `Usable/` 與 `Unusable/` 符號連結（symlink / hardlink / copy）與清單（`usable_manifest.txt`、`unusable_manifest.txt`）。檔名只用流水號；symlink 仍會顯示原始路徑，需離開本機時請用 `copy`。輸出資料夾已有檔案時會停止，不會清除。
6. **醫師雙頁籤校準試算表產生器**：[`scripts/curation/generate_doctor_annotation_excel.py`](../scripts/curation/generate_doctor_annotation_excel.py)
   - 依 MSE 區段與多元病患抽樣原則產生「Tab 1: Main MSE 切點評分 (9 欄)」與「Tab 2: Islands Tag 命名與排除確認 (8 欄)」之本機審閱檔（含 `tempfile.TemporaryDirectory` 安全封裝）。試算表只顯示隨機病患代碼，與影像的對照存於同名 `.key.csv`，僅留本機。

---

## 2. v7 去黑邊效果比較（去識別化稽核統計）

| 資料集 | 總張數 (病患數) | v6 通過 | v7 修正過裁 (`v7_fixed_clipped`) | v7 救回拒裁 (`zero_budget` / `low_capture` / `fragmented_shape`) | 保留完整非內視鏡圖 (`margins_not_black` / `no_component`) | 成功率 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Old NTU (PNG) | 62,452 (583 patients) | 61,745 | 328 | 181 + 177 + 4 = 362 | 10 + 7 = 17 | 100.0% (62,452/62,452) |
| New DICOM (`05.大腸鏡影像`) | 48,332 (2,578 patients) | 47,585 | 434 | 169 + 134 + 7 = 310 | 2 + 1 = 3 | 100.0% (48,332/48,332) |

在 Old 62k 上，異常長寬比（`< 1.05` 或 `> 1.40`）由 v6 的 `404 (0.65%)` 降至 v7 的 `160 (0.26%)`。

---

## 3. 分群調參與兩大資料集統計總表

### 3.1 Old 62k 重分群 (`DBSCAN eps=0.30 -> 0.22, min_samples=20`)

將 DBSCAN 半徑由 `eps=0.30` 收緊至 `eps=0.22` 後，成功自 `Main-1` 邊界分離出 **814 張肛周毛髮／皮膚 (`NewIsland-A`)** 及 **138 張多發性／結節狀息肉 (`NewIsland-B`)**：

![Old 62k eps=0.30 vs eps=0.22 UMAP Comparison](figures/fig1_old62k_eps030_vs_eps022_umap.png)

| Cluster ID / 名稱 | 張數 | 佔比 | MSE 中位數 | 臨床視覺樣態與處置建議 |
| --- | ---: | ---: | ---: | --- |
| `Main-0` | 33,270 | 53.27% | 0.303 | 標準乾淨白光黏膜與息肉（`<= 1.2` 列為 Usable） |
| `Main-1` | 11,765 | 18.84% | 0.642 | 暗腸腔、近距離黏膜、部分器械/陰影（`<= 0.8` 列為 Usable） |
| `Island-1` | 11,718 | 18.76% | 0.409 | 透明帽（Transparent Cap）/ 水下視野（Unusable） |
| `Island-2` | 1,333 | 2.13% | 0.639 | 紫色染色 / NBI 黏膜影像（依需求保留） |
| `Island-3` | 1,636 | 2.62% | 0.967 | 離體大頭針固定病理標本 / 特寫黏膜（Unusable） |
| `Island-4` | 47 | 0.08% | 4.677 | 體外內視鏡機身與編號文字（Unusable） |
| `Island-5` | 1,420 | 2.27% | 0.612 | 息肉切除後創面 / 多支止血夾（Unusable） |
| `Island-6` | 87 | 0.14% | 2.061 | 全黑無效畫面 / EUS 內視鏡超音波（Unusable） |
| `NewIsland-A` *(New at eps=0.22)* | 814 | 1.30% | 0.588 | **肛周外部皮膚 / 肛周毛髮 / 肛門外景**（改列 Unusable） |
| `NewIsland-B` *(New at eps=0.22)* | 138 | 0.22% | 0.271 | 多發性 / 結節狀息肉（`<= 0.8` 列為 Usable） |
| `Noise (-1)` | 224 | 0.36% | 0.572 | 零星極端離群樣本（Unusable） |

### 3.2 New DICOM 48k 分群與 Autoencoder MSE (`N = 48,332`, 30 epochs)

全集 AE MSE 分佈：`mean = 0.5492`、`median = 0.4125`、`p95 = 1.4159`、`p99 = 2.3200`、`max = 8.6403`。主大陸（45,021 張，中位數 `0.3913`）與孤島（3,170 張，中位數 `0.7826`）之 MSE 具有極顯著差異（Mann-Whitney `U = 1.110e8, p < 1e-300`）。

| Cluster ID / 名稱 | 張數 | 佔比 | MSE 中位數 | 主要組成樣態 |
| --- | ---: | ---: | ---: | --- |
| `Main-0` | 29,178 | 60.37% | 0.304 | 標準清晰大腸白光黏膜與病灶 |
| `Main-1` | 15,843 | 32.78% | 0.626 | 深暗腸腔、皺摺、水泡與局部器械干擾 |
| `Island-1` | 1,998 | 4.13% | 0.701 | 透明帽（Cap）/ ESD 創面與止血夾 |
| `Island-2` | 690 | 1.43% | 0.725 | **肛周皮膚 / 肛周毛髮** |
| `Island-3` | 393 | 0.81% | 1.887 | 離體固定病理標本 |
| `Island-4` | 89 | 0.18% | 3.343 | 體外機身編號 / 非內視鏡畫面 |
| `Noise (-1)` | 141 | 0.29% | 0.792 | UMAP 邊界雜訊與嚴重模糊影像 |

![New 48k Side-by-Side UMAP Clusters vs AE MSE](figures/fig2_new05_side_by_side_cluster_vs_mse.png)

![New 48k Cluster MSE Distribution Analysis](figures/fig3_new05_cluster_mse_distribution_analysis.png)

---

## 4. 聯合特徵空間對齊檢驗與跨集重複率（Joint UMAP Alignment）

合併 Old 62,452 + New 48,332 共 **110,784 張** 投影於同一共享 Joint UMAP：
- **kNN-20 跨域混合率**：於 Main 區域中，Old → New 鄰居混合率為 **43.9%**（以全體張數比例計算的隨機混合期望值為 **43.6%**），New → Old 混合率為 **44.6%**，顯示兩資料集在 ResNet50 空間大幅重疊，但不能排除批次偏移（Batch Effect）：New → Old 的同法期望值為 56.4%，實測較低；UMAP 二維投影也不適合單獨作為檢定依據。
- **對應孤島 2D 質心距離**：
  - 體外機身標籤（`Island-4` vs `Island-4`）：`0.131`
  - **肛周毛髮／皮膚**（`NewIsland-A` vs `Island-2`）：**`0.197`**
  - 離體標本（`Island-3` vs `Island-3`）：`0.403`
  - 標準白光黏膜（`Main-0` vs `Main-0`）：`0.460`
  - 透明帽/ESD（`Island-1` vs `Island-1`）：`1.292`
  - 近距/混合黏膜（`Main-1` vs `Main-1`）：`1.804`
- **跨資料集重複影像稽核（Cosine Similarity >= 0.98）**：僅偵測到 `682 / 48,332 (1.41%)` 跨越 36 位去識別病患重疊；排除這 36 位病患的全部影像後，餘 **47,617 張（98.52%，2,542 位病患）**，視為未見樣本；相似度稽核無法取代以病患識別碼比對。

![Joint UMAP Domain Overlay](figures/fig1_joint_umap_domain_overlay.png)

![Joint UMAP Islands Centroid Alignment](figures/fig2_joint_umap_islands_alignment.png)

---

## 5. 二元分類器跨集驗證與資料夾劃分結果

- **Old 62k Patient-Disjoint 驗證集 (`N = 12,486`, 115 位獨立病患)**：
  - `AUROC = 0.9908`、`PR-AUC = 0.9951`、`Accuracy = 95.57%`、`Macro-F1 = 95.01%` (`thr = 0.25`)，`NewIsland-A`（肛周毛）攔截率達 `89.0%`。
- **New DICOM 48k 零微調跨集推論與劃分結果 (`N = 48,332`)**：
  - 劃分產出：**`Usable = 39,493 張 (81.71%)`** vs **`Unusable = 8,839 張 (18.29%)`**（被判為 `Unusable` 者有 `86.99%` 正好落於原 New UMAP 孤島/雜訊 `3,080` 或主大陸高 MSE 區段 `4,609`）。
  - 肛周毛／皮膚 (`Island-2`) 攔截率由未分拆前 `46.1%` 躍升至 **`91.3% (630/690)`**；離體標本 (`Island-3`) **`100.0%`**、體外標籤 (`Island-4`) **`100.0%`**、透明帽/ESD (`Island-1`) **`94.2%`**；正常低誤差 `Main-0 (<= 1.2)` 保留率 **`98.6%`**。
  - 相對於 New UMAP+MSE 規則標籤（與訓練標籤同一套方法，並非獨立標準），跨集 `AUROC = 0.9796`（嚴格排除重複病患 `47,617` 張亦為 `0.9797`，肛周毛攔截 `91.39%`）。

![Cross-Dataset Binary Curation Summary](figures/fig4_report_ready_cross_dataset_summary.png)

---

## 6. 後續醫師 v3 盲測門檻與 Pipeline 規劃

細分 18 區（Main 9 K-Means + Islands + Noise）之醫師 v3 標註門檻整理、MSE 分界矛盾分析與三方案（空間映射 / 二元分類 / 多元分類 + MSE）流程規劃，見 [`docs/10-doctor-v3-thresholds-and-pipeline-plan.md`](10-doctor-v3-thresholds-and-pipeline-plan.md) 與 [`docs/curation_pipeline_weekly_briefing.html`](curation_pipeline_weekly_briefing.html)。
