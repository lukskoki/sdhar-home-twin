# Offline tasks of the backend (the services run with docker compose). Python setup: docs/backend.md.
#   make baselines         learn the twin's limits and routine windows from days 1-40
#   make eval-validation   alert rules on the validation days 41-47 (as often as needed)
#   make eval-test         alert rules on the test days 48-62: once per frozen rule version (guarded)
#   make test              all unit tests
PY ?= python
TRAIN_DATA ?= data/train-only
VALIDATION_DATA ?= data/validation
TEST_DATA ?= data

.PHONY: baselines eval-validation eval-test test

baselines:
	DTE_DATA_DIR=$(TRAIN_DATA) $(PY) -m backend.baselines

eval-validation:
	DTE_DATA_DIR=$(VALIDATION_DATA) $(PY) -m backend.evaluate

eval-test:
	DTE_DATA_DIR=$(TEST_DATA) $(PY) -m backend.evaluate --final

test:
	$(PY) -m pytest backend/tests replay/tests ml/tests
