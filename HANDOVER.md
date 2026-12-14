# Handoff — clinical-colon-image-clean

Updated: 2026-12-14 Asia/Taipei
Writer: RELEASED
Mode: solo
From: Codex
To: next project maintainer
Checkpoint: local context maintenance only

## 1. Current State

12/11 m2lab 首頁範圍已更正並恢復三欄，收錄 37 分頁、22 張聚合表和 13 個有日期週次。123 個圖像位置中 77 張聚合圖已核對 SHA，46 個含原圖或疊字的畫廊受限。這是展示工作，未新增臨床實驗。

## 2. Next Steps

先取得核准的病灶與標本 linkage CSV、真實 sidecar 及可驗證的來源，再驗證 lesion 分組、凍結 baseline 預測與獨立外部測試清冊。實際模型、外部驗證及 reader study 尚待完成。m2lab 分母、版本和日期待核。Google／Notion 分享須另查核准範圍及既有內容。

## 3. Key Decisions and Contracts

data/ 留本機。禁止由檔名推論病灶、裝置、ROI 或標籤，禁止合成 NBI/IEE。來源庫唯讀。m2lab 與工程驗證不可假設同一群病人或分母。詳見 [處理流程](docs/agent/PROCESSING.md)。

參閱 [常見問題](docs/agent/PITFALLS.md) 和 [歷史索引](docs/agent/HISTORY/README.md)。只在需要時查閱歷史。保留單一入口，不把舊快照當作現況。

## 4. Verification Evidence

2026-12-14 已分離歷史，逐位元重建原文通過。./scripts/verify.sh 通過（Ran 27 tests）。僅驗證本機程式與文件，未驗收正式資料或線上服務。

## 5. Working Tree and Recovery

本次限交接、規則與驗證支援。舊修改仍保留，接手先查 git status --short、manifest 和最新 HEAD。未授權不提交、不推送、不變更排程或雲端資料。

## 6. Direct Command for the Next Agent

先跑 ./scripts/verify.sh，確認 writer 已釋放。寫入前：python3 scripts/agent-workflow.py claim --owner <session>。執行 workflow verify、更新交接、context-check.py --strict，再以原 owner release。最後執行 ./scripts/agent-handoff.sh。
