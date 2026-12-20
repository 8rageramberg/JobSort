.PHONY: nav-sync nav-categories check test doctor schemas eval run launchd-plist

check:
	uv run python scripts/check_env.py
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run pytest

test:
	uv run pytest

doctor:
	uv run python scripts/open_items.py
	uv run python scripts/check_env.py
	uv run python scripts/doctor.py

schemas:
	uv run python scripts/export_schemas.py

eval:
	uv run python scripts/eval_scoring.py

run:
	uv run python -m jobbsorterer.run --force

launchd-plist:
	uv run python scripts/make_launchd_plist.py

nav-sync:
	uv run python scripts/nav_sync.py

nav-categories:
	uv run python scripts/nav_categories.py
