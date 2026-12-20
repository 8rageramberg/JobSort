"""Run the pre-filter over recorded NAV feed pages and print the report.

Usage: uv run python scripts/filter_report.py [feed_page.json ...]
Feed items carry no requirements text, so only title/location/company rules show here.
"""

import json
import sys
from datetime import date
from pathlib import Path

from jobbsorterer.domain.models import CleanPosting, FilterDecision, PostingRef, SourceBatch
from jobbsorterer.filter.report import render_report
from jobbsorterer.filter.rules import RuleFilter, load_filter_config
from jobbsorterer.sources.nav_feed import NavFeedSource

ROOT = Path(__file__).resolve().parent.parent


def main(paths: list[str]) -> None:
    files = [Path(p) for p in paths] or sorted(
        (ROOT / "tests/fixtures/nav").glob("feed_page_*.json")
    )
    rule_filter = RuleFilter(load_filter_config(ROOT / "config/filters.yaml"), date.today())
    results: list[tuple[PostingRef, FilterDecision]] = []
    for file in files:
        batch = SourceBatch()
        # Offline use of the page parser: no HTTP client is needed, so None stands in.
        source = NavFeedSource(None, None, lambda: "")  # type: ignore[arg-type]
        source._collect(json.loads(file.read_text()), batch)  # noqa: SLF001
        empty = CleanPosting(requirements="", language="no")
        results += [(ref, rule_filter.decide(ref, empty)) for ref in batch.new]
    print(render_report(results))


if __name__ == "__main__":
    main(sys.argv[1:])
