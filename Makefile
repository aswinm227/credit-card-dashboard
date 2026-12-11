.PHONY: install dev run test lint
install:
	python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
dev:
	python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
run:
	.venv/bin/python run.py
test:
	.venv/bin/python -m pytest
lint:
	.venv/bin/ruff check . --exclude migrations
