"""ImportantMail: the ``MailChecker`` the daily run uses (rules first, then one Claude check).

Why: keeps the IMAP pass (``MailWatch``) and the Claude check (``MailTriage``) behind one
small interface, and decides what happens when the Claude check fails: rule hits are still
reported, the unsure mails are not marked seen (so the next run checks them again) and the
digest gets a warning. Errors: ``MailWatchError`` when the mailbox cannot be read.
"""

import logging

from jobbsorterer.domain.interfaces import ScoringError
from jobbsorterer.domain.models import MailFindings
from jobbsorterer.mail.triage import MailTriage
from jobbsorterer.mail.watch import MailWatch, SeenStore

log = logging.getLogger("jobbsorterer.mail")


class ImportantMail:
    """Rules + optional Claude check + seen-store, as one ``MailChecker``."""

    def __init__(self, watch: MailWatch, triage: MailTriage | None, seen: SeenStore) -> None:
        self._watch, self._triage, self._seen = watch, triage, seen

    def find(self) -> MailFindings:
        """Sort recent unseen mail; see the module docstring for failures."""
        result = self._watch.check()
        notes = list(result.important)
        checked = list(result.checked)
        warning = None
        if result.unsure and self._triage is not None:
            try:
                notes += self._triage.pick(result.unsure)
            except ScoringError as exc:  # includes limit and auth errors
                log.warning("mail check by Claude failed: %s", type(exc).__name__)
                unsure = {u.key for u in result.unsure}
                checked = [k for k in checked if k not in unsure]  # look again next run
                warning = "⚠ Could not ask Claude about some job-inbox mail; rules only today"
        return MailFindings(notes=notes, checked=checked, warning=warning)

    def mark_seen(self, findings: MailFindings) -> None:
        """Remember the mails that were looked at (hashes only)."""
        self._seen.mark_mail_seen(findings.checked)
