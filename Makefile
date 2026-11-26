PY ?= python
IN ?= docs/requirements.md
OUT ?= reports/report.md

.PHONY: install run offline test eval lint
install:
	$(PY) -m pip install -r requirements-dev.txt && $(PY) -m pip install -e .
run:
	$(PY) -m reqvalidator --input $(IN) --output $(OUT)
offline:
	$(PY) -m reqvalidator --input $(IN) --output $(OUT) --offline
test:
	$(PY) -m pytest -q
eval:
	$(PY) -m reqvalidator.evaluation
lint:
	ruff check src tests
