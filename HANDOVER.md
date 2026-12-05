# Project Handover Status — clinical-colon-image-clean

Updated: 2026-12-05T16:45:00+08:00
From: Antigravity — feature branch curation/UMAP/MSE integration
To: Codex or Claude Code
Mode: solo
Writer: RELEASED
Checkpoint: feat/curation-umap-mse-pipeline (branched from 42e0f1a)
Expected tree: clean tracked state after feat/curation-umap-mse-pipeline commit; zero images, weights, or PHI CSV/xlsx tracked

## 2026-12-01 — 實驗紀錄補登

Run v1 保存於 `reports/experiments/20261201-pathology-linkage-evaluation-smoke/`，包含 Markdown、內嵌 HTML、DOCX 與彙總分享稿。
Project Hub 專案索引及報告路由已讀回，1280px 與 390px 瀏覽器皆可載入。
來源事件 `e1f3ebfe-dc3a-5c05-a0ae-8e5b1457fff9` 已收件並核對中央 inbox。
Drive 讀回既定 Experiment Reports 資料夾，連線寫入遭 403，原同步器另遇配額，
逐筆摘要及累積 HTML 待同步。Notion W49 缺可用工作區連線，待逐筆補登。
11/26 Google 成果摘要為歷史快照。正式週誌另依期間維護。

## Active refactor — 2026-12-01

Added a controlled pretreatment lesion/specimen linkage validator and a lesion-level
prediction evaluation CLI. Verified synthetic linkage, calibration, abstention and
decision curves with the lake virtual environment (27 tests). Expected working tree:
this handoff, decisions, requirements, schema notes, two scripts and their tests.
No commit or push was requested. Next action: use an approved clinical linkage CSV
and verified metadata to run the validator, then supply frozen baseline predictions
and an independently verified external test inventory. Real model validation and
reader study remain pending.

## Active feature integration — 2026-12-05 (`feat/curation-umap-mse-pipeline`)

Integrated the unsupervised endoscopy curation pipeline into `scripts/curation/` with synthetic
unit tests (`tests/test_curation_pipeline.py`), hardened `.gitignore` privacy filters,
de-identified methodology documentation (`docs/09-unsupervised-curation-and-mse.md`), and
6 verified non-PHI UMAP/MSE/cross-dataset figures (`docs/figures/*.png`). All checks passed
under both system `python3` and Conda `lejepa-ssl` Python.

## 1. Current State

### 2026-09-22 — Split repository initialized

Moved the task project out of `clinical-image-lake` into this standalone repository. The lake is an external read-only dependency; set `--lake-root /home/a01949/projects/clinical-image-lake` or `CLINICAL_IMAGE_LAKE_ROOT` when running the exporter. The project contains documentation, review contracts, templates, and a read-only candidate exporter. No clinical images, generated CSV outputs, or model weights are committed.

### Publication objective (2026-11-07)

Review all unpublished work, correct dispatch/schema inconsistencies, verify, commit and push main to origin/main. The publication review began from one unpublished commit with no additional staged, unstaged, or untracked changes; fetch confirmed ahead 1 / behind 0.

### Objective and acceptance

Prepare the repository for safe handoff to a junior lab engineer: a new contributor can
find the setup, privacy, branching, verification, and first-task instructions without
guessing; the exporter refuses accidental overwrite; and the verification command covers
the safety behavior with local synthetic data only.

### Completed with evidence

- [x] Multi-agent relay initialized.
- [x] Moved out of the parent lake repo and committed as standalone Git repository.
- [x] `make verify`, `./scripts/verify.sh`, and a 3-row exporter smoke test using `--lake-root /home/a01949/projects/clinical-image-lake` passed.
- [x] Created and pushed public GitHub remote `https://github.com/nebulam57jackwu/clinical-colon-image-clean` on `main`.
- [x] Added `DATA_CATALOG.md` with source cohorts, index-date selection, quarantine, processing lineage, quality/task states, and explicit statistic denominators.
- [x] Added `CONTRIBUTING.md`, filled stable project context, and added local data/privacy ignore rules for junior-engineer onboarding.
- [x] Added synthetic exporter contract tests and made the exporter reject existing outputs and symlink escapes.
- [x] Added `docs/08-image-classification-experiments.md` with the literature table, five processing priorities, ablation order, evaluation guardrails, and public-safe metadata contract.
- [x] Updated README, CONTRIBUTING, implementation plan, schema, PROJECT, DECISIONS, and preparation guidance so a junior collaborator can start from the public GitHub repository.
- [x] Added the stdlib-only `scripts/classification_partitions.py` patient-level split utility without changing the v0.1 exporter contract.
- [x] Added synthetic tests for deterministic/disjoint three-way partitions, complete sidecar validation, lesion-group patient consistency, and no-overwrite output behavior.
- [x] Confirmed the approved full source `colon-esd-t1crc-cropped-v0.1.0` has 43,831 images, 571 pseudonymous patients, and no missing patient keys or paths.
- [x] Exported the complete non-smoke v0.1 candidates and froze `partition_version=crc-lst-patient-20261003-v1` with seed `20260917` in `outputs/approved-full-20261003/`.
- [x] Audited the frozen partition: 43,831 unique images, 571 unique patients, role counts development/calibration/test = 343/114/114, no patient intersections, and deterministic rebuild match.
- [x] Defined the formal v0.2 classification metadata sidecar in `schemas/classification_metadata.md` and added the header-only public template `templates/classification_metadata.csv.example`.
- [x] Added read-only `scripts/validate_classification_metadata.py` and synthetic tests for exact image coverage, patient joins, cross-patient groups, unknown/pending states, ROI format/bounds, and label provenance.
- [x] Address reviewer-required coverage gaps only: frame-group cross-patient failure, malformed CSV row rejection, and candidate/ROI boundary/negative/non-finite cases.

### Touched paths and symbols

- Collaboration guide, stable project context, README onboarding, ignore rules, and local test entry point.
- `docs/08-image-classification-experiments.md` and `schemas/records.md` classification metadata extension.
- `scripts/export_lake_manifest.py:export_manifest` overwrite/path safety.
- `tests/test_export_lake_manifest.py` synthetic exporter contract tests.
- `scripts/classification_partitions.py` deterministic patient-level partitioning and optional sidecar checks.
- `tests/test_classification_partitions.py` synthetic partition contract tests.
- `schemas/classification_metadata.md` formal sidecar schema and `templates/classification_metadata.csv.example` blank template.
- `scripts/validate_classification_metadata.py` read-only validator and `tests/test_validate_classification_metadata.py` synthetic contract tests.

## 2. Next Steps

1. In the controlled runtime, populate a real sidecar only from approved metadata and label sources; never infer fields from paths or filenames.
2. Run `validate_classification_metadata.py` and complete integrity/quality review before model input preparation.
3. Use the frozen partition with WLI/full-frame, tight-ROI, and ROI+context inputs in the controlled runtime; model training and accuracy evaluation remain future work.

### Exact next action

- [x] Export the full approved `colon-esd-t1crc-cropped-v0.1.0` source without `--limit`, run `classification_partitions.py`, and audit patient counts/intersections. Frozen output: `outputs/approved-full-20261003/partitions.csv`.
- [x] Add and verify the formal classification metadata schema, blank template, validator, and synthetic fixtures without generating a real sidecar.
- [x] Add reviewer-required tests without changing quality-reason allowlist, run_id format, or real provenance policy.
- [x] Review unpublished dispatch commit `26f23a8`, remove its external session URL, correct schema inconsistencies, and prepare the safe publication commit.

### Known bugs or risks

- The exporter still depends on the external lake's DuckDB schema and runtime; this repository does not contain a complete environment lock or the lake data.
- The local data snapshot under `data/` is ignored and must never be committed or uploaded with the public repository.
- The v0.2 classification sidecar contract, template and validator exist; modality, device, ROI and `lesion_group_id` are still not emitted by the exporter.
- The partition utility does not yet merge a newly added cohort into an existing frozen partition; append-stability needs a versioned previous-partition workflow before formal longitudinal use.
- No WLI/full-frame, tight-ROI or ROI+context model has been implemented or evaluated; no accuracy improvement is claimed.
- No classification sidecar was available for this run, so lesion-level intersection, modality, ROI, device and label provenance remain unaudited; the raw index manifest was intentionally not used as a substitute.
- The new validator checks future sidecars but does not generate, infer, or approve clinical metadata; a passing synthetic test is not clinical annotation evidence.

### Out of scope

- Record adjacent work here instead of expanding the active objective.

## 3. Key Decisions and Contracts

- Preserve unrelated user changes.
- Keep one writer per working tree; use separate branches/worktrees for parallel writers.
- Add project-specific invariants from `docs/agent/PROJECT.md`.
- Treat endpoint, patient/lesion split, aggregation and denominator as part of every classification experiment identity.
- Never synthesize NBI/IEE or infer lesion groups from paths; keep unknown and pending values explicit.

## 4. Verification Evidence

2026-12-05 `feat/curation-umap-mse-pipeline` integration:

- `./scripts/verify.sh` (system `python3`): 36 tests ran, 31 passed, 5 optional skipped (`xlsxwriter`, `sklearn`, `torch`, `duckdb`, `scipy`); `py_compile` across all `scripts/` & `scripts/curation/` + `git diff --check` PASS.
- `PYTHON=/home/leo/miniconda3/envs/lejepa-ssl/bin/python ./scripts/verify.sh`: 36 tests ran, 35 passed, 1 optional skipped (`duckdb`); `py_compile` + `git diff --check` PASS.
- Privacy audit (`git status --short --ignored`, `git ls-files`): confirmed zero `.dcm`, `.png`/`.jpg` clinical datasets, `.pth`/`.npy` model weights, `.xlsx` thumbnails, or raw hospital `.csv` manifests are tracked. Only 6 non-PHI statistical plots exist under `docs/figures/*.png`.

2026-11-07 requested review and publication:

- Reviewed the complete unpublished commit `26f23a8`, staged/unstaged diffs, untracked inventory, and ignored clinical/runtime outputs; no secrets or clinical data are included in publication content.
- Corrected dispatch invocation to use required --candidates/--metadata flags; modality provenance stays in controlled audit records rather than depth-label fields.
- Clarified controlled CSV/ROI handling, unknown/pending states, grouping, quality reasons and optional ROI artifacts against the existing schema.
- Baseline system Python verification PASS: 21 tests run, 20 passed and 1 optional DuckDB test skipped.
- Full verification using `PYTHON=../clinical-image-lake/.venv/bin/python ./scripts/verify.sh` PASS: all 21 tests passed, no skips; compilation and whitespace checks passed.
- Source-side correction event: `reports/progress-events/45fe7ffd-e2a6-41aa-b377-65f8f4889aef.json`; pending central intake (central writer not claimed; no cloud sync claimed).
- Release verification PASS with the DuckDB environment via `scripts/agent-handoff.sh`; all 21 tests passed with no skips, compilation and whitespace checks passed, and the writer was released before publication commit.


2026-09-23 collaboration-readiness pass:

- `make verify` PASS with system Python; 3 local safety tests PASS and 1 DuckDB test SKIP because system Python has no DuckDB.
- `PYTHON=../clinical-image-lake/.venv/bin/python make verify` PASS; all 4 tests PASS.
- External-lake smoke export PASS with explicit `--lake-root` and `--limit 3`; output was written to a temporary directory outside the repository.
- Markdown local-link check PASS; `git diff --check` PASS.
- The ignored lake-derived CSV under `data/` was preserved and not added to Git.

2026-09-30 literature-guided collaboration update:

- `./scripts/verify.sh` PASS; local safety tests PASS and DuckDB-backed test SKIP under system Python because DuckDB is optional.
- `git diff --check` PASS.
- New documentation was checked for required local targets; no clinical or lake-derived artifact is included.
- Checkpoint commit `2ad659d` contains the public collaboration and classification documentation changes.
- `git push origin main` completed; the public repository is synchronized before this final handoff refresh.

2026-10-03 patient-split baseline utility (finalized 12:12 CST):

- `./scripts/verify.sh` PASS at 2026-10-03 12:10 CST; 8 tests PASS and 1 optional DuckDB-backed test SKIP under system Python because DuckDB is not installed there.
- `python3 -m py_compile scripts/export_lake_manifest.py scripts/classification_partitions.py` PASS.
- `git diff --check` PASS.
- Tests use temporary synthetic CSVs only; no clinical image, lake-derived manifest, model artifact or output was written to the repository.

2026-10-03 approved full candidate partition (finalized 21:05 CST):

- Source: `colon-esd-t1crc-cropped-v0.1.0`; full export, no `--limit`; 43,831 candidate rows and 571 unique pseudonymous patients.
- Candidate checks: unique `image_id`, source ID consistent, schema version `0.1`, no missing patient key/path.
- Frozen partition: `crc-lst-patient-20261003-v1`, seed `20260917`, role counts `development=343`, `calibration=114`, `test=114`; patient intersections none; deterministic rebuild match.
- `candidates.csv` SHA-256: `0c7521cae8462eccfee98886c7c715ee8aef985ae39acbaa25259f1aef57618f`.
- `partitions.csv` SHA-256: `fe9231d880caafafb634e7d0d75a6ec49790c4221b443c7228f07e80ddff2f52`.
- Lesion-level audit: unavailable because no complete classification sidecar exists; no lesion group was inferred from raw folder names.

2026-10-20 classification metadata contract (finalized 18:38 CST):

- `./scripts/verify.sh` PASS; 18 tests PASS and 1 optional DuckDB-backed test SKIP under system Python.
- `python3 -m py_compile scripts/export_lake_manifest.py scripts/classification_partitions.py scripts/validate_classification_metadata.py` PASS.
- Formal schema: `schemas/classification_metadata.md`; blank template has header only and no real rows.
- Synthetic validator coverage: exact image coverage, patient-key join, duplicate IDs, lesion/frame groups not crossing patients, legal unknown/pending states, ROI JSON and image bounds, quality reason-code shape, and label provenance.
- No controlled candidate, pathology record, image, mask, real label, or real sidecar was read or written for this objective.

2026-10-20 reviewer gap closure (finalized 23:33 CST):

- Added synthetic failure coverage for real `frame_group_id` values crossing patients.
- `_read_csv` now rejects `DictReader` rows with `None` extra fields or missing field values; both malformed-row cases are tested.
- Added candidate `schema_version`/width/height failures and ROI tests for inclusive image boundaries, negative coordinates, `NaN`, and `Infinity`.
- `./scripts/verify.sh` PASS: 21 tests PASS and 1 optional DuckDB-backed test SKIP; no quality-reason allowlist, run_id format, or real provenance policy changes.

2026-10-21 requested commit preparation (finalized 20:59 CST):

- `dfd22d6 Add classification metadata validator` contains the reviewed implementation, schema,
  template, tests, documentation, and this handoff's active-claim state.
- Pre-push verification remains PASS: 21 tests PASS, 1 optional DuckDB-backed test SKIP, and
  `git diff --cached --check` PASS.

## 5. Working Tree and Recovery

- The source directory was moved from the parent repository. The parent repository must record the deletion and pointer update separately.
- `outputs/` and clinical artifacts are ignored; recover source from this Git repository after the initial commit.

- Branch: `feat/curation-umap-mse-pipeline` (branched from `main` at `42e0f1a`)
- Starting checkpoint: `26f23a8`
- Staged changes: none after commit
- Unstaged changes: none after commit
- Untracked files: none after commit
- Ignored runtime outputs: `outputs/approved-full-20261003/candidates.csv`, `outputs/approved-full-20261003/partitions.csv`
- Recovery: preserve unknown changes; never reset or discard them without user approval.

Expected changed paths after publication commit: none; ignored runtime outputs remain outside Git.
- The publication correction and source-side progress event are committed after this release state; see `git log` for the resulting SHA.

## 6. Direct Command for the Next Agent

> Read `.dual-agent-kit.json` and this Handover, confirm `Writer: RELEASED`, inspect Git state, and run
> `./scripts/verify.sh`. Before any controlled sidecar is used, run
> `validate_classification_metadata.py` against the frozen candidates and the approved metadata
> source. Preserve the v0.1 exporter and public-data boundary. Do not commit unless the user
> explicitly asks.
