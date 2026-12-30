# Clinical colon image clean

GitHub repository: https://github.com/nebulam57jackwu/clinical-colon-image-clean

資料內容總覽與篩選沿革請先看 [資料目錄與分類 Menu](DATA_CATALOG.md)。它把 raw cohort、index visit、quarantine、去識別化版本和下游訓練資格分開說明，並標示每個數字的統計單位。

供學弟工程師執行大腸鏡影像整理的子專案：**影像檢索初篩 → 訓練品質審核 → 病灶分割提案 → 專家修正定稿 → 可追溯的訓練清單**。

影像由相鄰的 `clinical-image-lake` repo 提供，使用 `image_id` 和假名化 `patient_key` 串接；任務標籤、遮罩與審核紀錄留在本 repo。原始主影像維持一份，篩除是紀錄判定，不刪檔。

## 學弟從這裡開始

1. 先讀 [操作總覽與分工](docs/00-overview.md)，理解各階段何時可以往下走。
2. 按 [環境、候選清單與抽樣](docs/01-prepare.md) 完成第一次小批次匯出。
3. 與醫師依 [病灶檢索與校準](docs/02-retrieval.md) 建立範例庫，依 [影像品質判讀](docs/03-quality.md) 校準可用標準。
4. 按 [模型分割與專家修正](docs/04-segmentation-review.md) 產出遮罩，再依 [標註操作、格式轉換與多人覆核細則](docs/07-annotation-format.md) 完成往返及定稿。
5. 按 [驗收、交付與故障處理](docs/05-release-operations.md) 核對數量、版本與輸出。
6. 若要進行 CRC LST 侵入深度影像分類，先讀 [文獻導向的影像分類實驗規格](docs/08-image-classification-experiments.md)，再依資料契約補充欄位後開始 baseline。

第一次加入協作請先讀 [CONTRIBUTING.md](CONTRIBUTING.md)。它說明環境建立、Git 分支、資料邊界、驗證命令和交接方式；不要直接把臨床資料、影像、mask、DuckDB 或產出檔放進公開 repo。

要接手寫程式，另讀 [工程開發工作包](docs/06-implementation-plan.md) 和 [資料欄位契約](schemas/records.md)。每個批次複製 [批次紀錄表](templates/batch-record.md)，每次專家會議使用 [標註規範與校準表](templates/annotation-protocol.md)；分歧填 [多人覆核與裁決表](templates/review-adjudication.md)，發布前逐項填 [訓練集驗收表](templates/release-checklist.md)。本 repo 的 `make verify` 會驗證 Python 語法、exporter 安全契約測試和 whitespace；影像庫資料與模型環境需另外驗證。尚未安裝 DuckDB 時，資料連線測試會標示為 skip，但本地安全測試仍應通過。

## 協作快速入口

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
PYTHON=.venv/bin/python make verify
```

要連到影像庫時，明確指定外部 lake 路徑，並把輸出放在被忽略的 `outputs/<run_id>/`：

```bash
CLEAN_RUN=outputs/pilot-001
mkdir -p "$CLEAN_RUN"
test ! -e "$CLEAN_RUN/candidates.csv" && \
.venv/bin/python scripts/export_lake_manifest.py \
  --lake-root /path/to/clinical-image-lake \
  --source-id colon-esd-t1crc-cropped-v0.1.0 \
  --limit 100 --output "$CLEAN_RUN/candidates.csv"
```

exporter 會唯讀開啟 DuckDB、檢查影像路徑仍在 lake root 內，並拒絕覆寫既有輸出。這 100 筆是依 `image_id` 排序的連通性 smoke test，不是研究抽樣。

## 給學弟的 GitHub 協作入口

本專案的公開 GitHub repository 是：<https://github.com/nebulam57jackwu/clinical-colon-image-clean>。

```bash
git clone git@github.com:nebulam57jackwu/clinical-colon-image-clean.git
cd clinical-colon-image-clean
git switch -c feat/<your-short-task>
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
PYTHON=.venv/bin/python make verify
```

協作規則、PR 前檢查、資料隱私邊界與 handoff 流程見 [`CONTRIBUTING.md`](CONTRIBUTING.md)。公開 repo 只放程式、契約與說明；臨床影像、lake、mask、DuckDB、模型權重、generated manifests 和 `outputs/` 不得上傳。

多代理交接位置由 [manifest](.dual-agent-kit.json) 指向 [HANDOVER.md](HANDOVER.md)；開始實質修改前確認 writer 已釋放、檢查 Git 狀態並執行 `./scripts/verify.sh`。研究週誌依中央 `research-weekly-progress` 登記與單一 writer 流程按需更新；本專案沒有自動週報排程。

影像分類研究的唯一入口是 [`docs/08-image-classification-experiments.md`](docs/08-image-classification-experiments.md)，其中固定 endpoint、patient/lesion split、ROI/context、class imbalance、lesion-level aggregation、WLI/NBI/IEE 配對與外部設備驗證的順序。

## 已能執行與尚待開發

| 功能 | 目前狀態 |
|---|---|
| 讀取 lake 並匯出假名化候選清單 | **已實作**：`scripts/export_lake_manifest.py`；曾以 3 筆索引冒煙測試 |
| CRC LST patient-level partition | **已實作第一步**：`scripts/classification_partitions.py`；只用假名化 patient key，支援 optional v0.2 sidecar 驗證 |
| Classification metadata sidecar contract | **已實作契約與唯讀 validator**：[`schemas/classification_metadata.md`](schemas/classification_metadata.md)、[`templates/classification_metadata.csv.example`](templates/classification_metadata.csv.example)、`scripts/validate_classification_metadata.py`；尚未產生真實 sidecar |
| Walsh–Hadamard / KS 模糊分數 | **lake repo 已有**：`../clinical-image-lake/scripts/blur_detection/detect_blur.py`；門檻仍須針對本任務校準 |
| 患者抽樣與完整性驗證 | **待開發**：patient-level split safety utility 已有；完整抽樣、影像解碼與雜湊驗證仍按手冊實作 |
| Encoder、向量索引、檢索排序與閾值校準 | **部分實作（無監督特徵對齊流程）**：`scripts/curation/autoencoder_mse_scoring.py`、`scripts/curation/umap_hybrid_clustering.py` 與 `scripts/curation/joint_umap_alignment.py`（ResNet50 2048-D 特徵、Joint UMAP 對齊與 Cosine 重複稽核）；下游檢索排序仍在開發中 |
| 污物、曝光、反光指標與綜合品質決策 | **已有程式，待醫師標註驗證（無監督 AE MSE + 雙階段分群 + 二元過濾與資料夾劃分）**：`scripts/curation/remove_black_sidebar*.py`（v6/v7 去黑邊）、`scripts/curation/train_binary_curation_filter.py`（`Usable/` vs `Unusable/` 劃分）、`scripts/curation/generate_doctor_annotation_excel.py`；詳見 [`docs/09-unsupervised-curation-and-mse.md`](docs/09-unsupervised-curation-and-mse.md) 與最新門檻/Pipeline 規劃 [`docs/10-doctor-v3-thresholds-and-pipeline-plan.md`](docs/10-doctor-v3-thresholds-and-pipeline-plan.md)（流程圖：[`docs/curation_pipeline_weekly_briefing.html`](docs/curation_pipeline_weekly_briefing.html)） |
| SAM adapter、標註工具匯入匯出、專家定稿閘門 | **待開發** |
| 訓練集版本化匯出與全流程自動驗收 | **待開發** |

手冊是完整實作與操作規劃，**目前不是已能一鍵跑完的 pipeline**。`configs/pipeline.yaml` 是規劃設定，現有匯出 CLI 不會讀取它；設定中的 `null` 表示尚未選型或校準，不能當作 0 或已通過。

## 第一個可執行命令

以下命令在這個子 repo 根目錄執行。它預設尋找同一層的 `../clinical-image-lake/`；若 lake 在其他位置，使用 `--lake-root` 或設定 `CLINICAL_IMAGE_LAKE_ROOT`。第一次先檢查目標檔不存在，以免既有 CLI 覆寫舊清單：

```bash
CLEAN_RUN=outputs/pilot-001
mkdir -p "$CLEAN_RUN"
test ! -e "$CLEAN_RUN/candidates.csv" && \
.venv/bin/python scripts/export_lake_manifest.py \
  --source-id colon-esd-t1crc-cropped-v0.1.0 \
  --limit 100 --output "$CLEAN_RUN/candidates.csv"
```

這是依 `image_id` 排序的 100 筆連通性測試，不是隨機研究樣本。正式抽樣要按患者分組，詳見第 1 章。MacBook 可作 SSH 操作端；候選圖與模型推論在有 lake 路徑和計算環境的伺服器上處理。

模型資料查核日期：2026-09-17。靜態影像比較 SAM 2.1、SAM 3 image 與適合的醫療候選；SAM 3.1 的 Object Multiplex 屬影片追蹤更新，不能只依版本號宣稱其為本地大腸鏡病灶分割 SOTA。來源及選型方法見第 4 章。

## CRC LST baseline 的第一個可執行步驟

先對足夠的候選清單建立 patient-level 三分法；不要把 3 筆連通性 smoke test 當研究資料。輸出放在被忽略的 runtime 目錄，並以新的 `partition_version` 凍結：

```bash
.venv/bin/python scripts/classification_partitions.py \
  --candidates outputs/pilot-001/candidates.csv \
  --output outputs/pilot-001/partitions.csv \
  --partition-version crc-lst-patient-v0.1 \
  --seed 20260917
```

工具按固定 seed 對 pseudonymous `patient_key` 做 deterministic assignment，輸出 `development/calibration/test` 的 `partitions.csv`；不從路徑、檔名或 label 推測分組。若有完整的 classification sidecar，可另加 `--classification-metadata`；工具會檢查 image 覆蓋、patient key 一致性，以及非空 `lesion_group_id` 不得跨患者。既有輸出不會被覆寫。這是 split safety utility，不是已完成的模型或 accuracy 評估。

Classification metadata 必須遵守 [v0.2 sidecar schema](schemas/classification_metadata.md)，可用唯讀 validator 檢查：

```bash
python3 scripts/validate_classification_metadata.py \
  --candidates outputs/<run_id>/candidates.csv \
  --metadata /controlled/runtime/classification_metadata.csv
```

公開 repo 只提供 [header-only blank template](templates/classification_metadata.csv.example)；測試使用 synthetic fixtures，不會生成真實 sidecar。
