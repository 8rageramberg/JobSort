"""Real-model eval (`make eval`, manual): scores the golden set in ONE `claude -p` call.

Inputs (both must exist):
- tests/golden/labels.yaml : your labels, no posting text (committed)
    - {id: a1, label: 7}
- data/golden/postings.yaml : the posting texts (git-ignored, keep max 30 days)
    - {id: a1, title: ..., company: ..., location: ..., requirements: ..., deadline: null}
Profile: config/profile.md (git-ignored).
Writes metrics only to docs/reports/eval-<prompt version>.md and logs the call to the DB.
"""

import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml

from jobbsorterer.config import Settings
from jobbsorterer.domain.models import ScoringItem
from jobbsorterer.scoring.claude_code import ClaudeCodeScorer
from jobbsorterer.scoring.evaluation import agreement
from jobbsorterer.scoring.prompt import load_system_prompt
from jobbsorterer.scoring.runner import ClaudeCliRunner
from jobbsorterer.storage.sqlite_repository import SqliteRepository

ROOT = Path(__file__).resolve().parent.parent
VERSION = "v001"


def main() -> int:
    labels_path = ROOT / "tests/golden/labels.yaml"
    postings_path = ROOT / "data/golden/postings.yaml"
    profile_path = ROOT / "config/profile.md"
    for path in (labels_path, postings_path, profile_path):
        if not path.exists():
            print(f"eval: missing {path.relative_to(ROOT)} (see tests/golden/README.md)")
            return 2
    labels = {str(x["id"]): int(x["label"]) for x in yaml.safe_load(labels_path.read_text())}
    items = [ScoringItem.model_validate(x) for x in yaml.safe_load(postings_path.read_text())]
    items = [i for i in items if i.id in labels]
    settings = Settings()
    repo = SqliteRepository(settings.db_path)
    system = load_system_prompt(VERSION, profile_path.read_text())
    scorer = ClaudeCodeScorer(
        ClaudeCliRunner(), system, VERSION,
        max_postings=settings.max_postings_per_call, max_chars=settings.max_chars_per_call,
        usage_sink=repo.log_llm_call,
    )  # fmt: skip
    result = scorer.score(items)
    metrics = agreement(labels, {i: a.score for i, a in result.assessments.items()})
    report = (
        f"# Scoring eval, prompt {VERSION}\n\n"
        f"Date: {datetime.now(UTC).date()} | postings: {metrics.n}"
        f" | claude -p calls: {result.calls}"
        f" | skipped by limit guard: {len(result.skipped_ids)}\n\n"
        f"- mean absolute error: {metrics.mean_abs_error}\n"
        f"- within 1 point of your label: {metrics.within_1:.0%}\n"
        f"- agreement on good (>= 7) vs not good: {metrics.binary_agreement:.0%}\n"
    )
    out = ROOT / f"docs/reports/eval-{VERSION}.md"
    out.write_text(report)
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
