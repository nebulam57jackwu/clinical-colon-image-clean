# Decision log — clinical-colon-image-clean

Add dated entries with context, decision, and consequences. Keep this append-oriented so future agents
do not reverse choices without understanding the tradeoffs.

## 2026-09-22 12:17 CST — Multi-agent single-writer relay

Context: The project may move among Claude Code, Codex, and a research model, or use parallel worktrees.

Decision: Claude Code reads `CLAUDE.md`; Codex reads `AGENTS.md`; both use `docs/agent/PROJECT.md`,
`HANDOVER.md`, and this decision log. Research lanes are read-only by default. Only one agent writes
to a working tree at a time.

Consequences: Every transfer refreshes `HANDOVER.md`. Parallel work uses separate branches/worktrees.
Verification and diff review are required. Checkpoint commits remain user-controlled.

## 2026-09-23 — Collaboration-readiness baseline

Context: The repository is being prepared for handoff to a junior lab engineer while the
clinical image lake remains an external, read-only dependency.

Decision: Keep this repository public-safe and code/documentation-only. Local lake-derived
manifests, clinical images, masks, model weights, databases, and generated outputs remain
ignored. Add a contributor guide, synthetic contract tests, and exporter safeguards before
starting the manual pilot.

Consequences: A new contributor can validate the repository without access to clinical data;
data-connected smoke tests remain explicitly separate and require an approved lake root.

## 2026-09-30 — Literature-guided CRC LST classification plan

Context: Related CRC invasion-depth studies use different endpoints, class distributions,
image/lesion aggregation rules, modalities and external validation designs. The user-provided
comparison and the 2023 meta-analysis show high heterogeneity; raw accuracy is not a valid
cross-paper ranking.

Decision: Add a separate classification experiment specification. The first ablation order is
patient-level split → full-frame/tight-ROI/ROI+context inputs → moderate training-only augmentation
→ focal loss or patient/lesion-level balancing → lesion-level aggregation → localization/attention
→ real paired WLI+NBI/IEE fusion. Device/time/source holdouts and fixed-specificity sensitivity,
AUROC, NPV, calibration and lesion/patient-level denominators are required for interpretation.

Decision: Keep the existing v0.1 candidate exporter unchanged. Add modality, magnification,
de-identified device, ROI provenance/coordinates, `frame_group_id`, `lesion_group_id` and label
provenance through a planned v0.2 sidecar or manifest. `lesion_group_id` must be curated or
protocol-derived; it cannot be inferred from paths or filenames.

Consequences: The repo can be shared publicly as a code/documentation collaboration surface,
while clinical images, masks, manifests, model weights and lake-derived data remain outside GitHub.
No accuracy improvement is claimed until an independent patient-level holdout is evaluated.

## 2026-10-03 — Patient-level split safety utility

Context: The first CRC LST baseline requires a frozen patient-level split, but the repository
does not yet contain a model or a classification metadata exporter. The existing v0.1 candidate
exporter must remain backward-compatible.

Decision: Add a stdlib-only `scripts/classification_partitions.py` utility that reads candidates,
optionally validates a complete classification sidecar, assigns patients deterministically from a
fixed seed, and writes only the planned `partitions.csv` patient-level contract. Require at least
three patients for the three-way baseline, reject missing/conflicting patient keys, reject
cross-patient non-empty lesion groups in the sidecar, and refuse output overwrite. Do not infer
lesion groups, modality, ROI, or labels from paths or filenames.

Consequences: The first baseline can freeze a reproducible split without adding clinical data or
model dependencies to the public repo. A sidecar-free split is patient-safe but cannot claim that
lesion-level grouping was verified; model training and the full WLI/ROI/context ablation remain
future work.

## 2026-10-03 — Freeze approved full-source patient partition

Context: The approved `colon-esd-t1crc-cropped-v0.1.0` source was checked read-only before use and
contained 43,831 images from 571 pseudonymous patients with no missing patient keys or paths. The
local `outputs/candidates-smoke.csv` and raw `index_visit_images_manifest.csv` were not valid
inputs for this freeze; the latter has raw folder fields rather than the v0.1 candidate contract.

Decision: Export the complete approved source without `--limit` and freeze
`partition_version=crc-lst-patient-20261003-v1` with seed `20260917` under the ignored runtime
directory `outputs/approved-full-20261003/`. Use the resulting patient-level assignments for the
first baseline. Do not infer `lesion_group_id` from raw folder names or filenames.

Evidence: The candidate export has 43,831 unique image rows and 571 unique patients. The frozen
partition has development/calibration/test counts 343/114/114, no patient intersections, and an
independent deterministic rebuild matches the file. No classification sidecar was available, so
lesion-level intersection and modality/ROI/device/label provenance remain unaudited.

Consequences: The patient-level split is reproducible and locally frozen, while the runtime files
remain outside GitHub. A curated classification sidecar and integrity/quality review are required
before training or any lesion-level claim.

## 2026-10-20 — Formal classification metadata sidecar and validator

Context: The frozen patient partition is available, but the exporter does not emit modality,
device, ROI, frame/lesion grouping, or depth-label provenance. A public contract is needed before
controlled operators create metadata, without fabricating clinical labels or reading pathology data.

Decision: Define the exact v0.2 sidecar in `schemas/classification_metadata.md` with a header-only
public template at `templates/classification_metadata.csv.example`. Add the stdlib-only,
read-only `scripts/validate_classification_metadata.py`. It requires exact image coverage against
v0.1 candidates, matching pseudonymous patient keys, no real lesion/frame group crossing patients,
explicit legal `unknown`/`pending` states, bounded JSON ROI boxes, and label provenance that agrees
with `Tis/T1a/T1b` versus unknown/pending labels.

Consequences: Future controlled sidecars can be checked reproducibly while v0.1 remains unchanged.
The public repo contains no real metadata rows, labels, images, masks, or pathology data; a valid
schema and synthetic tests do not constitute clinical annotation or model evidence.

## 2026-12-01 — Pretreatment linkage and offline evaluation

Preserve the candidate export, metadata contract and frozen partition formats.
Add a controlled image-to-specimen linkage file that records disposition,
chronology and pathology revision. Offline evaluation requires verified,
usable linked frames and uses calibration-partition lesion scores only to fit
the calibrator. A missing lesion score routes to manual review in DCA. Use
held-out domain options only with a separately verified training inventory.


## 2026-12-05 — Unsupervised Curation, Hybrid UMAP (eps=0.22), AE MSE & Binary Folder Split

- **Context**: Integrate black-sidebar v7 exam-consensus cropping, ResNet50 + Autoencoder reconstruction MSE scoring, two-stage Hybrid UMAP clustering (`DBSCAN + KMeans`), Joint UMAP cross-cohort domain alignment, binary curation filtering (`Usable/` vs `Unusable/` folder-splitting), and the 2-tab Doctor Annotation workbook generator into the public repository without exposing any patient data, images, per-image CSVs, or weights.
- **Decisions**:
  1. Tighten Old-cohort DBSCAN radius from `eps=0.30` to `eps=0.22` (`min_samples=20`) so `NewIsland-A` (814 Perianal Hair/Skin frames) separates cleanly from `Main-1` and trains the binary filter to lift cross-cohort Perianal catch rate from `46.1%` to `91.3%`.
  2. Harden `.gitignore` to ignore all raw images, DICOMs, `.7z`/archives, `.xlsx` workbooks, `.npy`/`.pth` artifacts, and local CSVs, while narrowly allowing only verified non-PHI statistical plots under `docs/figures/*.png`.
  3. Keep all `scripts/curation/` modules path-parameterized with lazy optional ML imports (`torch`, `sklearn`, `umap`, `xlsxwriter`) so `./scripts/verify.sh` remains runnable in lightweight Python 3 environments as well as full GPU Conda environments.

## 2026-12-28 — Curation pipeline safety before merging

- Cropping never deletes or overwrites source images: `--delete-src` and `--in-place` were removed, and source and output folders must be separate.
- Split export stops when the output already holds files. Exported names are row numbers; workbook patient codes are random, with a local `.key.csv`.
- Reviewed cluster names are given explicitly with `--rename`; the filter stops if they are missing.
- Published numbers are unchanged. The docs now state that filter metrics measure agreement with rule labels.

## 2026-12-30 — Publish de-identified Doctor v3 threshold summary and pipeline briefing

- **Context**: Publish the 18-region Doctor v3 threshold table, aggregate UMAP threshold/heatmap figure, MSE non-monotonicity analysis, and 3-pipeline comparison briefing HTML on a dedicated feature branch.
- **Decisions**:
  1. Upload only de-identified aggregate artifacts: `docs/10-doctor-v3-thresholds-and-pipeline-plan.md`, `docs/curation_pipeline_weekly_briefing.html`, and `docs/figures/fig5_umap_18regions_doctor_v3_thresholds.png`.
  2. Keep clinical thumbnail galleries (`fig2_mse_contradiction_gallery.jpg`, `check_doctor_criteria.jpg`), the base64-embedded clinician workbench (`NTU_Endoscopy_Doctor_Annotation_v3.html`), and all unblinded/backend CSVs strictly offline outside GitHub.
  3. Document the frozen Autoencoder contract for both Pipeline 1 (UMAP mapping + MSE) and Pipeline 2B (Multi-class classifier + MSE), and flag the lesion-centric vs SSL-mucosa criterion caveat before supplemental boundary annotation.
