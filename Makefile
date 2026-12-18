.PHONY: check test doctor schemas eval

check:
	uv run python scripts/check_env.py
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run pytest

test:
	uv run pytest

doctor:
	uv run python scripts/check_env.py
	uv run python scripts/doctor.py

schemas:
	uv run python scripts/export_schemas.py

eval:
	uv run python scripts/eval_scoring.py
