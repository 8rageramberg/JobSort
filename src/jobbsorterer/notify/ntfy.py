"""NtfyNotifier: phone push through ntfy.sh, sent only via ``PolicyHttpClient.post``.

Why: a push is the fastest way to see the day's best postings and any broken run. It is
published as JSON to the server root, so the secret topic (from ``.env``) sits in the body, not
in a URL that could be logged. Content: counts, ``score  title · company · location``, a short
why-line and "Open <company>" buttons; no posting text, no personal data.
Errors: ``OSError`` if delivery fails, ``PolicyViolation`` if the server is not allowlisted.
"""

import json
from typing import Any

from pydantic import SecretStr

from jobbsorterer.domain.interfaces import HttpPoster
from jobbsorterer.domain.models import DailyReport, HealthAlert
from jobbsorterer.notify.format import (
    APP_NAME,
    STRONG_MIN,
    link,
    score_of,
    scored,
    title_only,
    where,
    why,
)

TOP_N = 3  # items in the push, and ntfy allows at most 3 action buttons
HIGH_SCORE = 9
LOW, DEFAULT, HIGH = 2, 3, 4  # ntfy priorities (1 min .. 5 max)


class NtfyNotifier:
    """``Notifier`` that pushes to a private ntfy topic."""

    def __init__(
        self,
        client: HttpPoster,
        topic: SecretStr,
        server: str = "https://ntfy.sh",
        min_score: int = STRONG_MIN,
        digest_in_mail: bool = True,
    ) -> None:
        self._client = client
        self._topic = topic
        self._server = server.rstrip("/")
        self._min_score = min_score
        self._digest_in_mail = digest_in_mail

    def render(self, report: DailyReport) -> dict[str, Any]:
        """The push as ntfy JSON fields (without the topic)."""
        ranked = scored(report)
        strong = [i for i in ranked if score_of(i) >= self._min_score]
        n = len(strong)
        if report.unscored:
            title, priority = f"{APP_NAME} · {len(report.items)} new, not scored", DEFAULT
        elif n == 0 and report.mail and not report.items:
            m = len(report.mail)
            title, priority = f"{APP_NAME} · {m} mail{'s' if m != 1 else ''} to read", DEFAULT
        elif n == 0:
            title, priority = f"{APP_NAME} · no strong matches today", LOW
        else:
            title = f"{APP_NAME} · {n} strong match{'es' if n != 1 else ''}"
            priority = HIGH if any(score_of(i) >= HIGH_SCORE for i in strong) else DEFAULT
        lines: list[str] = [f"⚠ {p}" for p in report.problems]  # one push carries everything
        if report.problems:
            priority = max(priority, DEFAULT)
        actions: list[dict[str, str]] = []
        for item in strong[:TOP_N]:
            lines.append(f"{score_of(item)}  {where(item)}")
            if item.assessment and item.assessment.match.strip():
                tag = " (title only)" if title_only(item, report) else ""
                lines.append(f"   {why(item.assessment.match)}{tag}")
            if url := link(item):
                label = f"Open {item.ref.company}"
                actions.append({"action": "view", "label": label[:30], "url": url})
        lines += report.warnings
        if report.mail:  # count only: subjects and senders stay out of the push (ntfy.sh)
            m = len(report.mail)
            lines.append(f"📬 {m} mail{'s' if m != 1 else ''} in your job inbox worth reading")
            if report.items:
                priority = max(priority, DEFAULT)
        footer = f"{len(ranked)} scored · {report.n_dropped} filtered"
        lines.append(footer + (" · digest in mail" if self._digest_in_mail else ""))
        payload: dict[str, Any] = {
            "title": title,
            "message": "\n".join(lines),
            "priority": priority,
        }
        if actions:
            payload["actions"] = actions
        return payload

    def notify(self, report: DailyReport) -> None:
        """Push the daily summary."""
        self._send(self.render(report))

    def alert(self, alert: HealthAlert) -> None:
        """Push a health alert (high priority), also when there are no postings."""
        self._send(
            {
                "title": f"{APP_NAME} problem",
                "message": "\n".join(f"⚠ {p}" for p in alert.problems),
                "priority": HIGH,
                "tags": ["warning"],
            }
        )

    def send_test(self) -> None:
        """Push a neutral test message (not a health alert)."""
        self._send(
            {
                "title": f"{APP_NAME} test",
                "message": "Test push. Nothing is wrong.",
                "priority": LOW,
                "tags": ["white_check_mark"],
            }
        )

    def _send(self, payload: dict[str, Any]) -> None:
        body = json.dumps({"topic": self._topic.get_secret_value(), **payload}, ensure_ascii=False)
        self._client.post(self._server + "/", body, {"Content-Type": "application/json"})
