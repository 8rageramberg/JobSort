"""Real-model eval (`make eval`, manual): scores the golden set in ONE `claude -p` call.

Inputs (formats in tests/golden/README.md):
- labels:   tests/golden/labels.yaml (falls back to data/golden/labels.yaml)
- postings: data/golden/postings.yaml (git-ignored; refused if older than 30 days)
- profile:  config/profile.md (git-ignored)
Reports three slices: all, text_quality=full, status=confirmed, plus labels by=user.
Only metrics, ids and the model's own reasoning go to docs/reports/eval-<version>.md.
`--dry-run` validates the files and makes no LLM call.
"""

import sys
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from jobbsorterer.config import Settings
from jobbsorterer.domain.models import Assessment, ScoringItem
from jobbsorterer.scoring.claude_code import ClaudeCodeScorer
from jobbsorterer.scoring.evaluation import agreement, largest_disagreements
from jobbsorterer.scoring.prompt import load_system_prompt
from jobbsorterer.scoring.runner import ClaudeCliRunner
from jobbsorterer.storage.sqlite_repository import SqliteRepository

ROOT = Path(__file__).resolve().parent.parent
VERSION = "v001"
MAX_TEXT_AGE_DAYS = 30  # CLAUDE.md: employer text is cached locally for at most 30 days


def load_labels(path: Path) -> dict[str, dict[str, Any]]:
    """Read labels: ``{id: {score, by, tags, note}}`` (or a list of ``{id, label}``)."""
    raw = yaml.safe_load(path.read_text())
    if isinstance(raw, list):
        raw = {str(x["id"]): {"score": x["label"], "by": "user"} for x in raw}
    return {str(k): dict(v) for k, v in raw.items()}


def load_postings(path: Path) -> tuple[list[ScoringItem], dict[str, dict[str, Any]]]:
    """Read postings; return scorer inputs and per-id metadata (quality, status)."""
    items, meta = [], {}
    for x in yaml.safe_load(path.read_text()):
        items.append(
            ScoringItem(
                id=str(x["id"]),
                title=x["title"],
                company=x["company"],
                location=x.get("location"),
                requirements=x["requirements"],
                about=x.get("about") or "",
                deadline=x.get("deadline"),
            )
        )
        meta[str(x["id"])] = {"text_quality": x.get("text_quality"), "status": x.get("status")}
    return items, meta


def slices(
    labels: Mapping[str, dict[str, Any]], meta: Mapping[str, dict[str, Any]]
) -> dict[str, set[str]]:
    """Id sets for each reported slice."""
    ids = set(labels) & set(meta)
    return {
        "all": ids,
        "text_quality=full": {i for i in ids if meta[i]["text_quality"] == "full"},
        "status=confirmed": {i for i in ids if meta[i]["status"] == "confirmed"},
        "label by=user": {i for i in ids if labels[i].get("by") == "user"},
    }


def render(
    version: str,
    labels: Mapping[str, dict[str, Any]],
    meta: Mapping[str, dict[str, Any]],
    assessments: Mapping[str, Assessment],
    calls: int,
    skipped: int,
) -> str:
    """Markdown report: metrics per slice and the 5 largest disagreements."""
    scores = {i: a.score for i, a in assessments.items()}
    label_scores = {i: int(v["score"]) for i, v in labels.items()}
    lines = [
        f"# Scoring eval, prompt {version}",
        "",
        f"Date: {datetime.now(UTC).date()} | claude -p calls: {calls} | skipped by limit guard: "
        f"{skipped}",
        "",
        "Targets: within +-2 of label >= 80 %, top-5 overlap >= 3. The `status=confirmed` and "
        "`label by=user` slices are the ones that count.",
        "",
        "| Slice | n | within +-2 | top-5 overlap | mean abs error |",
        "|---|---|---|---|---|",
    ]
    for name, ids in slices(labels, meta).items():
        if not ids & set(scores):
            lines.append(f"| {name} | 0 | n/a | n/a | n/a |")
            continue
        a = agreement({i: label_scores[i] for i in ids}, scores)
        lines.append(
            f"| {name} | {a.n} | {a.within_2:.0%} | {a.top_k_overlap}/{a.top_k} | "
            f"{a.mean_abs_error} |"
        )
    lines += ["", "## 5 largest disagreements (all slice)", ""]
    for i, label, score in largest_disagreements(label_scores, scores):
        lines.append(f"- {i}: label {label}, model {score}. Model said: {assessments[i].match}")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    labels_path = ROOT / "tests/golden/labels.yaml"
    if not labels_path.exists():
        labels_path = ROOT / "data/golden/labels.yaml"
    postings_path = ROOT / "data/golden/postings.yaml"
    profile_path = ROOT / "config/profile.md"
    needed = [labels_path, postings_path] + ([] if "--dry-run" in argv else [profile_path])
    for path in needed:
        if not path.exists():
            print(f"eval: missing {path.relative_to(ROOT)} (see tests/golden/README.md)")
            return 2
    age_days = (time.time() - postings_path.stat().st_mtime) / 86400
    if age_days > MAX_TEXT_AGE_DAYS:
        print(
            f"eval: {postings_path.name} is {age_days:.0f} days old; employer text may only be "
            f"kept {MAX_TEXT_AGE_DAYS} days. Refresh or delete it."
        )
        return 2
    labels = load_labels(labels_path)
    items, meta = load_postings(postings_path)
    missing = {i.id for i in items} ^ set(labels)
    if missing:
        print(f"eval: ids without a label or posting: {sorted(missing)}")
        return 2
    counts = {name: len(ids) for name, ids in slices(labels, meta).items()}
    print(f"eval: {len(items)} postings, slices {counts}")
    if counts["label by=user"] == 0:
        print("eval: NOTE no label has by=user yet; the gate needs the user's own labels")
    if "--dry-run" in argv:
        return 0
    settings = Settings()
    repo = SqliteRepository(settings.db_path)
    system = load_system_prompt(VERSION, profile_path.read_text())
    scorer = ClaudeCodeScorer(
        ClaudeCliRunner(), system, VERSION,
        max_postings=settings.max_postings_per_call, max_chars=settings.max_chars_per_call,
        usage_sink=repo.log_llm_call,
    )  # fmt: skip
    result = scorer.score(items)
    report = render(
        VERSION, labels, meta, result.assessments, result.calls, len(result.skipped_ids)
    )
    (ROOT / f"docs/reports/eval-{VERSION}.md").write_text(report)
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
