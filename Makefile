# Local checks. Same commands as .github/workflows/ci.yml.
# Setup once:  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-test.txt -e .
# Tools are taken from .venv when it exists, otherwise from PATH.
BIN := $(if $(wildcard .venv/bin/python),.venv/bin/,)

.PHONY: check lint test fmt hooks

check: lint test ## everything CI runs, plus the unit tests

lint: ## pylint and pyflakes at the versions pinned in requirements-test.txt
	$(BIN)pylint pve_exporter
	$(BIN)pyflakes src/pve_exporter

test: ## unit tests (stdlib unittest, no network)
	$(BIN)python -m unittest discover -s tests

fmt: ## the project has no code formatter; follow the surrounding style
	@echo "No formatter is configured for this project. Run 'make lint'."

hooks: ## run the lint before every git push
	git config core.hooksPath .githooks
