"""NtfyNotifier: phone push through ntfy.sh, sent only via ``PolicyHttpClient.post``.

Why: a push is the fastest way to see the day's best postings and any broken run. The topic is
a secret (anyone who knows it can read the pushes): it comes from ``.env``, is never logged and
never appears in error messages. Content: counts, ``score · title · company`` and a link; no
posting text, no personal data. Errors: ``OSError`` if delivery fails, ``PolicyViolation`` if
the configured server is not allowlisted.
"""

from pydantic import SecretStr

from jobbsorterer.domain.interfaces import HttpPoster
from jobbsorterer.domain.models import DailyReport, HealthAlert
from jobbsorterer.notify.format import line, link, scored

TOP_N = 3


class NtfyNotifier:
    """``Notifier`` that pushes to a private ntfy topic."""

    def __init__(
        self, client: HttpPoster, topic: SecretStr, server: str = "https://ntfy.sh",
        min_score: int = 7,
    ) -> None:  # fmt: skip
        self._client = client
        self._topic = topic
        self._server = server.rstrip("/")
        self._min_score = min_score

    def render(self, report: DailyReport) -> str:
        """The push text for a daily report."""
        ranked = scored(report)
        good = [i for i in ranked if i.assessment and i.assessment.score >= self._min_score]
        if report.unscored:
            head = f"{len(report.items)} new postings, NOT scored today"
        else:
            head = (
                f"{len(good)} new postings scored {self._min_score}+ (of {len(report.items)} new)"
            )
        lines = [head]
        for n, item in enumerate(good[:TOP_N], start=1):
            lines.append(f"{n}. {line(item)}")
            if url := link(item):
                lines.append(f"   {url}")
        lines += report.warnings
        return "\n".join(lines)

    def notify(self, report: DailyReport) -> None:
        """Push the daily summary. The top link opens when the push is tapped."""
        good = [i for i in scored(report) if i.assessment and i.assessment.score >= self._min_score]
        headers = {"Title": "Jobbsorterer", "Priority": "default"}
        if good and (url := link(good[0])):
            headers["Click"] = url
        self._send(self.render(report), headers)

    def alert(self, alert: HealthAlert) -> None:
        """Push a health alert (high priority), also when there are no postings."""
        body = "\n".join(f"⚠ {p}" for p in alert.problems)
        self._send(body, {"Title": "Jobbsorterer problem", "Priority": "high", "Tags": "warning"})

    def send_test(self) -> None:
        """Push a neutral test message (not a health alert)."""
        self._send(
            "Test push from Jobbsorterer. Nothing is wrong.",
            {"Title": "Jobbsorterer test", "Priority": "low", "Tags": "white_check_mark"},
        )

    def _send(self, body: str, headers: dict[str, str]) -> None:
        url = f"{self._server}/{self._topic.get_secret_value()}"
        self._client.post(url, body, headers)
