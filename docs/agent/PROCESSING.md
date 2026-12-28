# 影像處理與驗證

1. 資料來源與隔離規則見 DATA_CATALOG.md。依核准 manifest 以 scripts/export_lake_manifest.py 匯出，拒絕覆寫及 symlink 越界。
2. scripts/classification_partitions.py 的凍結病人切分不可直接併入新 cohort。scripts/validate_classification_metadata.py 只驗證已提供的 v0.2 sidecar，無法核准真實標籤。
3. 分開紀錄病人／病灶交集、輸入模態、端點、彙整方法及分母。WLI 全幅、tight ROI、ROI+context 需共用凍結切分。缺實際資料時保留 unknown，合成驗證不可宣稱效能。
4. 另見 docs/08-image-classification-experiments.md。展示使用 reports/presentations/build_m2lab_journal.py，線上與封網版核對原圖雜湊、下載、手機抽屜、桌面三欄及水平溢出。
