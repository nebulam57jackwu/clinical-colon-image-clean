# Classification metadata sidecar v0.2

This sidecar joins the existing v0.1 `candidates.csv` by `image_id`. It is a
metadata contract only; it does not contain images, masks, pathology reports,
private lineage, or generated labels. The sidecar must not change the v0.1
candidate column order.

## File contract

- UTF-8 CSV with standard quoting and exactly the columns below, in this order.
- One row per candidate `image_id`; no duplicate image IDs.
- `schema_version` is the literal `0.2` and `run_id` is a non-empty identifier
  shared by every row.
- The validator requires exact `image_id` coverage against the supplied v0.1
  candidates file. Missing or extra rows are errors.
- `patient_key` must exactly match the candidates file and must not be blank,
  `unknown`, or `pending`.
- Blank optional identifiers mean that the metadata was not collected. The
  explicit values `unknown` and `pending` are legal where listed below; they
  must not be silently converted to a negative class or a usable quality state.

## Columns

| Column | Required values and rules |
|---|---|
| `schema_version` | Literal `0.2`. |
| `run_id` | Non-empty run identifier; identical for all rows in one sidecar. |
| `image_id` | Candidate image primary key; exact one-to-one coverage. |
| `patient_key` | Exact pseudonymous key from candidates; never a name, MRN, or private lineage. |
| `lesion_group_id` | Blank, `unknown`, `pending`, or a curated/protocol-derived stable ID. A non-empty real ID may map to only one patient. Never infer it from paths, filenames, or frame order. |
| `frame_group_id` | Blank, `unknown`, `pending`, or a stable acquisition/video group ID. A real ID may map to only one patient. |
| `modality` | One of `WLI`, `NBI`, `IEE`, `chromo`, `unknown`, `pending`. Do not infer modality from filenames. |
| `magnification` | One of `non_magnified`, `magnified`, `unknown`, `pending`. |
| `device_id` | Blank, `unknown`, `pending`, or a de-identified stable device token. Never a serial number or private device lineage. |
| `roi_source` | One of `full_fov`, `expert_box`, `model_proposal`, `unknown`, `pending`. |
| `roi_box_xyxy` | Blank for `full_fov`, `unknown`, or `pending`; otherwise a JSON array of four finite numbers `[x1,y1,x2,y2]` in original-image pixels, half-open, with `0 <= x1 < x2 <= width` and `0 <= y1 < y2 <= height`. `width` and `height` come from candidates. |
| `quality_status` | One of `usable`, `exclude`, `uncertain`, `unknown`, `pending`. `exclude` requires a non-empty JSON-array `quality_reason_codes`. |
| `quality_reason_codes` | Blank, `unknown`, `pending`, or a JSON array of non-empty strings. Keep task scope and code definitions in the review contract. |
| `depth_label` | One of `Tis`, `T1a`, `T1b`, `unknown`, `pending`; this endpoint must be fixed in the experiment record. |
| `label_source` | For a real depth label: `pathology`, `expert_review`, or `adjudication`. For `unknown`/`pending`: use `unknown` or `pending`. |
| `label_revision` | For a real depth label: non-empty revision token, never `unknown`/`pending`. For `unknown`/`pending`: use `unknown` or `pending`. |

## Label provenance gate

The validator requires provenance to agree with the label state:

- `Tis`, `T1a`, or `T1b` requires a real `label_source` and a real
  `label_revision`.
- `unknown` or `pending` requires `label_source` and `label_revision` to also
  be `unknown` or `pending`.
- No validator or exporter infers a negative class from a missing, unknown, or
  pending value.

## Blank template and validation

The public blank template is [`templates/classification_metadata.csv.example`](../templates/classification_metadata.csv.example).
It contains the header only and intentionally has no real sidecar rows.

Validate a sidecar against a v0.1 candidate file with:

```bash
python3 scripts/validate_classification_metadata.py \
  --candidates outputs/<run_id>/candidates.csv \
  --metadata /controlled/runtime/classification_metadata.csv
```

The validator is read-only. It checks exact image coverage, patient-key joins,
duplicate IDs, cross-patient lesion/frame groups, enum and unknown/pending
states, ROI JSON/bounds, quality reason-code shape, and label provenance.

## Pretreatment pathology linkage and evaluation

Keep the existing metadata schema and frozen partition files. Supply a separate
controlled CSV with one disposition per candidate image:

```csv
image_id,patient_key,exam_id,lesion_group_id,procedure_id,frame_at,procedure_at,specimen_id,pathology_at,depth_label,label_revision,link_status,site_id,duplicate_group_id
```

Use a canonical pseudonymous patient key across sources and approved linkage to
populate exam, lesion, procedure and specimen keys. Use the time of the first
intervention that could change the lesion appearance for `procedure_at`, and
timezone-aware ISO 8601 timestamps for all events. `verified` requires complete
evidence, a matching pathology or adjudication revision, and a pretreatment
frame. Use `pending`, `ambiguous`, `post_procedure` or `inadequate` for cases
awaiting review or unsuitable as reference evidence. Use a verified singleton
duplicate group key where duplicate review found no peers. Prepare domain
holdouts by assigning whole patients before training and calibration.

Run `scripts/validate_pathology_linkage.py` with `--candidates`, `--metadata`,
`--linkage` and `--partitions`. The checker reports candidate dispositions and
eligible frame count. Clinical reviewers must establish the source linkage,
timing and specimen adequacy before marking evidence verified.

Run `scripts/evaluate_lesion_predictions.py` with the same four inputs and a
`--predictions` CSV containing `image_id,score,latency_ms,model_version`. Score
is the uncalibrated T1b probability. Missing or blank scores can produce a
lesion-level abstention. Pass the prespecified `--threshold` and
`--dca-thresholds` and a new controlled JSON path as `--output`. The output
contains pseudonymous test lesion and frame references. Keep it in the
controlled runtime. The reported latency is supplied frame inference latency.
If available, pass `--usual-care` with `lesion_group_id,refer` and the binary
referral decision recorded before AI for each evaluated test lesion.
`--holdout-site` or `--holdout-device` checks isolation from development and
calibration within the supplied eligible cohort and evaluates the selected
domain. Confirm isolation independently against the model training inventory.
Interpret DCA clinically only when the eligible test cohort reflects the
intended population.
