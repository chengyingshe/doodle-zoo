PYTHON ?= python3

.PHONY: test migrate lint
test:
	$(PYTHON) -m pytest -q

migrate:
	$(PYTHON) -m alembic upgrade head

lint:
	$(PYTHON) -m ruff check app tests alembic scripts
	$(PYTHON) scripts/check_layers.py
