"""Filter report: what was dropped and why, so rules can be judged and tuned."""

from collections import Counter
from collections.abc import Sequence

from jobbsorterer.domain.models import FilterDecision, PostingRef


def render_report(
    results: Sequence[tuple[PostingRef, FilterDecision]], examples_per_rule: int = 5
) -> str:
    """Markdown summary: totals, counts per rule, and a few examples of each drop."""
    total = len(results)
    kept = sum(1 for _, d in results if d.keep)
    by_rule = Counter(d.rule for _, d in results)
    pct = f"{100 * kept / total:.0f}%" if total else "n/a"
    lines = [
        "# Pre-filter report",
        "",
        f"Postings: {total} | kept: {kept} ({pct}) | dropped: {total - kept}",
        "",
        "| Rule | Count |",
        "|---|---|",
        *[f"| {rule} | {n} |" for rule, n in by_rule.most_common()],
    ]
    for rule, _ in by_rule.most_common():
        if rule == "pass":
            continue
        lines += ["", f"## {rule}"]
        shown = [(r, d) for r, d in results if d.rule == rule][:examples_per_rule]
        lines += [f"- {r.title} ({r.location or 'no location'}): {d.reason}" for r, d in shown]
    return "\n".join(lines) + "\n"
