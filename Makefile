# Local entry points. Every target delegates to the Python package or to a script in
# scripts/, so a maintainer at a terminal and a workflow run identical code.
#
# The package is run with PYTHONPATH rather than installed, so a fresh clone needs
# nothing but a Python interpreter. Reading a schema additionally needs tenv, which
# `make tenv` installs; the container image carries both. Linting needs shellcheck and
# actionlint, which `make tools` installs at the versions .tool-versions pins —
# actionlint finds shellcheck on PATH and runs it over every `run:` block, so the two
# belong together.

PYTHON ?= python3
TFSCHEMA := PYTHONPATH=src $(PYTHON) -m tfschema

.DEFAULT_GOAL := help

.PHONY: help
help: ## Show the available targets
	@grep -hE '^[a-z][a-zA-Z0-9_-]*:.*## ' $(MAKEFILE_LIST) \
		| awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

.PHONY: check
check: lint typecheck test validate ## Everything the pull request gate runs

.PHONY: lint
lint: ## Lint Python, shell and the workflows
	ruff check src tests
	ruff format --check src tests
	@if ls scripts/*.sh >/dev/null 2>&1; then shellcheck scripts/*.sh; \
	else echo "shellcheck: no scripts yet"; fi
	actionlint .github/workflows/*.yml

.PHONY: format
format: ## Reformat Python and shell in place
	ruff format src tests
	ruff check --fix src tests
	@if ls scripts/*.sh >/dev/null 2>&1 && command -v shfmt >/dev/null 2>&1; then \
		shfmt --write --indent 2 scripts/*.sh; \
	else echo "shfmt: nothing to format, or shfmt is absent (see .tool-versions)"; fi

.PHONY: typecheck
typecheck: ## Type check in strict mode
	mypy

.PHONY: test
test: ## Run the test suite
	pytest

.PHONY: validate
validate: ## Validate providers.json and show the cells it declares
	$(TFSCHEMA) validate

.PHONY: lint-commits
lint-commits: ## Check this branch's commit messages against the grammar
	./scripts/lint-commits.sh

.PHONY: diff
diff: ## Compare two versions: make diff PROVIDER=aws FROM=6.68.0 TO=6.69.1
	@test -n "$(PROVIDER)" || { echo "set PROVIDER, e.g. make diff PROVIDER=aws FROM=6.68.0 TO=6.69.1"; exit 2; }
	@test -n "$(FROM)" || { echo "set FROM, e.g. make diff PROVIDER=aws FROM=6.68.0 TO=6.69.1"; exit 2; }
	@test -n "$(TO)" || { echo "set TO, e.g. make diff PROVIDER=aws FROM=6.68.0 TO=6.69.1"; exit 2; }
	$(TFSCHEMA) diff $(PROVIDER) $(FROM) $(TO) $(if $(LENS),--lens $(LENS),)

.PHONY: versions
versions: ## List the readable versions of a provider: make versions PROVIDER=aws
	@test -n "$(PROVIDER)" || { echo "set PROVIDER, e.g. make versions PROVIDER=aws"; exit 2; }
	$(TFSCHEMA) versions $(PROVIDER)

.PHONY: tenv
tenv: ## Install the pinned tenv, which installs each Terraform lens on demand
	./scripts/fetch-tenv.sh

.PHONY: tools
tools: ## Install the pinned linters the gate runs: shellcheck and actionlint
	./scripts/fetch-shellcheck.sh
	./scripts/fetch-actionlint.sh

.PHONY: image
image: ## Build the container image locally
	docker build --tag tfschema:dev .

.PHONY: version
version: ## Print the tool version
	$(TFSCHEMA) --version

.PHONY: clean
clean: ## Remove tooling caches
	rm -rf .mypy_cache .pytest_cache .ruff_cache build dist
	find src tests -name __pycache__ -type d -prune -exec rm -rf {} +
