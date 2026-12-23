PYTHON ?= $(shell command -v python3.13 || command -v python3)
BIN := .venv/bin

.PHONY: demo test lint bench check-results mutation record clean

.venv/runtime: requirements.txt
	test -d .venv || $(PYTHON) -m venv .venv
	$(BIN)/python -m pip install --quiet --disable-pip-version-check -r requirements.txt
	touch $@

.venv/dev: .venv/runtime requirements-dev.txt
	$(BIN)/python -m pip install --quiet --disable-pip-version-check -r requirements-dev.txt
	$(BIN)/python -m playwright install chromium
	touch $@

demo: .venv/runtime            ## open the app on a free port, with a throwaway database
	$(BIN)/python scripts/demo.py $(DEMO_ARGS)

test: .venv/dev                ## every test, including the browser
	$(BIN)/python -m pytest -q

lint: .venv/dev                ## check only, changes nothing
	$(BIN)/python -m ruff check .
	$(BIN)/python scripts/tables.py --check

bench: .venv/dev               ## evaluation and latency, then refresh the tables
	$(BIN)/python evals/run_eval.py
	$(BIN)/python scripts/bench_latency.py
	$(BIN)/python scripts/tables.py

check-results: .venv/dev       ## rerun the evaluation and compare with the committed file
	$(BIN)/python evals/run_eval.py --check

mutation: .venv/dev            ## break each access rule and check that a test notices
	$(BIN)/python scripts/mutation_check.py
	$(BIN)/python scripts/tables.py

record: .venv/dev              ## video, GIF, screenshots and replay from a real run
	$(BIN)/python scripts/record_demo.py

clean:
	rm -rf .venv .pytest_cache .ruff_cache
