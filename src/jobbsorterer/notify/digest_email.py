"""DigestEmailPublisher: the daily digest by email (derived data only, no posting text).

Why: the digest is the full list; the push is the nudge. Items are sorted by score, with
truncation warnings and a note when scoring used email metadata only or failed.
Errors: ``OSError`` if the mail cannot be sent; ``PolicyViolation`` is impossible here because
the recipient always comes from the mailer's own configuration.
"""

from html import escape

from jobbsorterer.domain.models import DailyReport, HealthAlert, ScoredPosting
from jobbsorterer.notify.format import METADATA_NOTE, line, link, scored
from jobbsorterer.notify.smtp_mailer import SmtpMailer


class DigestEmailPublisher:
    """``Notifier`` that emails the digest to the one configured address."""

    def __init__(self, mailer: SmtpMailer, min_score: int = 7) -> None:
        self._mailer = mailer
        self._min_score = min_score

    def render(self, report: DailyReport) -> tuple[str, str, str]:
        """Return ``(subject, text, html)`` for a report."""
        ranked = scored(report)
        unscored = [i for i in report.items if i.assessment is None]
        good = sum(1 for i in ranked if i.assessment and i.assessment.score >= self._min_score)
        subject = f"Jobbsorterer {report.run_date}: {len(report.items)} new, " + (
            "not scored" if report.unscored else f"{good} scored {self._min_score}+"
        )
        notes = list(report.warnings)
        if report.unscored:
            notes.insert(0, "⚠ Scoring failed today; postings below are unscored.")
        else:
            notes.append(METADATA_NOTE)
        if report.n_dropped:
            notes.append(f"{report.n_dropped} new postings removed by the pre-filter.")
        text_lines = [subject, "", *notes, ""]
        html_rows: list[str] = []
        for item in [*ranked, *unscored]:
            text_lines += self._text(item)
            html_rows.append(self._html(item))
        if not report.items:
            text_lines.append("No new postings today.")
        html = (
            f"<h2>{escape(subject)}</h2><ul>"
            + "".join(f"<li>{escape(n)}</li>" for n in notes)
            + "</ul><ol>"
            + "".join(html_rows)
            + "</ol>"
        )
        return subject, "\n".join(text_lines), html

    @staticmethod
    def _text(item: ScoredPosting) -> list[str]:
        out = [line(item, max_title=200)]
        if item.assessment:
            out.append(f"   {item.assessment.match}")
        if item.ref.location:
            out.append(f"   {item.ref.location}")
        if url := link(item):
            out.append(f"   {url}")
        return [*out, ""]

    @staticmethod
    def _html(item: ScoredPosting) -> str:
        url = link(item)
        title = escape(line(item, max_title=200))
        head = f'<a href="{escape(url)}">{title}</a>' if url else title
        match = f"<br>{escape(item.assessment.match)}" if item.assessment else ""
        loc = f"<br><small>{escape(item.ref.location)}</small>" if item.ref.location else ""
        return f"<li>{head}{match}{loc}</li>"

    def notify(self, report: DailyReport) -> None:
        """Email the digest."""
        subject, text, html = self.render(report)
        self._mailer.send(self._mailer.recipient, subject, text, html)

    def alert(self, alert: HealthAlert) -> None:
        """Email a health alert."""
        body = "\n".join(f"⚠ {p}" for p in alert.problems)
        self._mailer.send(self._mailer.recipient, "Jobbsorterer problem", body)
