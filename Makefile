.PHONY: test verify

PYTHON ?= python3

test:
	$(PYTHON) -m unittest discover -s tests -p 'test_*.py' -v

verify:
	$(PYTHON) -m py_compile scripts/export_lake_manifest.py scripts/classification_partitions.py scripts/validate_classification_metadata.py scripts/curation/__init__.py scripts/curation/remove_black_sidebar.py scripts/curation/remove_black_sidebar_v7.py scripts/curation/autoencoder_mse_scoring.py scripts/curation/umap_hybrid_clustering.py scripts/curation/joint_umap_alignment.py scripts/curation/train_binary_curation_filter.py scripts/curation/generate_doctor_annotation_excel.py
	$(MAKE) test PYTHON="$(PYTHON)"
	git diff --check
