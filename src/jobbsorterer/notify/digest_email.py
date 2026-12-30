"""DigestEmailPublisher: the daily digest by email (derived data only, no posting text).

Why: the digest is the full list; the push is the nudge. Layout: warnings on top (only if
any), then Strong (7+), Maybe (5-6), a one-line count of the rest, and a note at the bottom.
Errors: ``OSError`` if the mail cannot be sent; the recipient always comes from the mailer's
own configuration, so ``PolicyViolation`` cannot happen here.
"""

from html import escape

from jobbsorterer.domain.models import DailyReport, HealthAlert, ScoredPosting
from jobbsorterer.notify.format import (
    APP_NAME,
    MAYBE_MIN,
    STRONG_MIN,
    coverage_note,
    link,
    score_of,
    scored,
    sentences,
    title_only,
)
from jobbsorterer.notify.smtp_mailer import SmtpMailer


def _facts(item: ScoredPosting, report: DailyReport) -> str:
    parts = [item.ref.company]
    if item.ref.location:
        parts.append(item.ref.location)
    if item.assessment and item.assessment.deadline:
        parts.append(f"deadline {item.assessment.deadline}")
    if title_only(item, report):
        parts.append("title only")
    return " · ".join(parts)


def _item_lines(item: ScoredPosting, report: DailyReport) -> list[str]:
    out = [f"{score_of(item) or '-'}  {item.ref.title}", f"   {_facts(item, report)}"]
    if item.assessment:
        out.append(f"   {sentences(item.assessment.match, 2)}")
        if item.assessment.gaps:
            out.append(f"   Gaps: {'; '.join(item.assessment.gaps)}")
    if url := link(item):
        out.append(f"   {url}")
    if item.ad_url:
        out.append(f"   Ad: {item.ad_url}")
    return out


def _item_html(item: ScoredPosting, report: DailyReport) -> str:
    url = link(item)
    title = escape(item.ref.title)
    head = f'<b>{score_of(item) or "-"}</b> <a href="{escape(url)}">{title}</a>' if url else title
    html = f"{head}<br><small>{escape(_facts(item, report))}</small>"
    if item.assessment:
        html += f"<br>{escape(sentences(item.assessment.match, 2))}"
        if item.assessment.gaps:
            html += f"<br><i>Gaps: {escape('; '.join(item.assessment.gaps))}</i>"
    if item.ad_url:
        html += f'<br><a href="{escape(item.ad_url)}">Full ad</a>'
    return f"<li>{html}</li>"


class DigestEmailPublisher:
    """``Notifier`` that emails the digest to the one configured address."""

    def __init__(self, mailer: SmtpMailer, min_score: int = STRONG_MIN) -> None:
        self._mailer = mailer
        self._strong = min_score

    def render(self, report: DailyReport) -> tuple[str, str, str]:
        """Return ``(subject, text, html)`` for a report."""
        ranked = scored(report)
        strong = [i for i in ranked if score_of(i) >= self._strong]
        maybe = [i for i in ranked if MAYBE_MIN <= score_of(i) < self._strong]
        rest = [i for i in ranked if score_of(i) < MAYBE_MIN]
        unscored = [i for i in report.items if i.assessment is None]
        if report.unscored:
            headline = f"{len(report.items)} new, not scored"
        elif strong:
            headline = f"{len(strong)} strong match{'es' if len(strong) != 1 else ''}"
        else:
            headline = "no strong matches today"
        if report.mail:
            n = len(report.mail)
            headline += f" · {n} mail{'s' if n != 1 else ''} to read"
        subject = f"{APP_NAME} {report.run_date}: {headline}"
        warnings = [*report.problems, *report.warnings]
        if report.unscored:
            warnings.insert(0, "Scoring failed today; the postings below are not scored.")
        sections = [
            (f"Strong ({self._strong}+)", strong),
            (f"Maybe ({MAYBE_MIN}-{self._strong - 1})", maybe),
        ]
        if report.unscored:
            sections.append(("Not scored", unscored))
        summary = f"{len(rest)} more scored below {MAYBE_MIN} · {report.n_dropped} filtered"
        if unscored and not report.unscored:
            summary += f" · {len(unscored)} not scored (size cap)"

        text = [subject, ""]
        html = [f"<h2>{escape(subject)}</h2>"]
        if warnings:
            text += [f"⚠ {w.lstrip('⚠ ')}" for w in warnings] + [""]
            html.append(
                "<ul>" + "".join(f"<li>⚠ {escape(w.lstrip('⚠ '))}</li>" for w in warnings) + "</ul>"
            )
        if report.mail:
            text += [f"JOB INBOX: WORTH READING ({len(report.mail)})", ""]
            text += [f"- {m.sender}: {m.subject} ({m.why})" for m in report.mail] + [""]
            html.append(f"<h3>Job inbox: worth reading ({len(report.mail)})</h3><ul>")
            html += [
                f"<li><b>{escape(m.sender)}</b>: {escape(m.subject)} <i>({escape(m.why)})</i></li>"
                for m in report.mail
            ]
            html.append("</ul>")
        for name, items in sections:
            if not items:
                continue
            text += [f"{name.upper()} ({len(items)})", ""]
            html.append(f"<h3>{escape(name)} ({len(items)})</h3><ol>")
            for item in items:
                text += [*_item_lines(item, report), ""]
                html.append(_item_html(item, report))
            html.append("</ol>")
        text += [summary, "", coverage_note(report)]
        html += [
            f"<p>{escape(summary)}</p>",
            f"<p><small>{escape(coverage_note(report))}</small></p>",
        ]
        return subject, "\n".join(text), "".join(html)

    def notify(self, report: DailyReport) -> None:
        """Email the digest."""
        subject, text, html = self.render(report)
        self._mailer.send(self._mailer.recipient, subject, text, html)

    def alert(self, alert: HealthAlert) -> None:
        """Email a health alert."""
        body = "\n".join(f"⚠ {p}" for p in alert.problems)
        self._mailer.send(self._mailer.recipient, f"{APP_NAME} problem", body)
