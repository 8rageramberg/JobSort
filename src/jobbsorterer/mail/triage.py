"""MailTriage: one small ``claude -p`` call that picks which unsure mails are worth reading.

What: gets the mails no rule decided (sender, subject, first few hundred characters) and
returns the ones a job seeker should open today, each with a short reason.
Why: rules catch replies and known senders for free; this catches the rest (a recruiter
writing from a new address, an interview invite with an odd subject) at a small cost.
Only called when there is at least one unsure mail; capped by ``max_triage``.
Errors: ``ScoringError``/``ScoringLimitError``/``ScoringAuthError`` from the runner, and
``ScoringError`` if the reply is invalid after one retry. The caller treats any error as
"could not check" (a warning), never as a failed run.
"""

import json
import re
from collections.abc import Callable, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from jobbsorterer.domain.interfaces import ScoringError
from jobbsorterer.domain.models import LlmCall, MailNote
from jobbsorterer.mail.watch import Unsure
from jobbsorterer.scoring.runner import LlmRunner, RunnerResult

PROMPT_VERSION = "mail-v001"
SYSTEM = """You sort a job seeker's inbox. The user is a new graduate (nyutdannet) looking \
for their first tech job in Norway. You get a JSON list of emails (id, from, subject, start \
of the text). Pick only the emails the user should personally read today: replies from \
employers or recruiters, interview invitations, job offers, rejections, questions about an \
application, messages from NAV or other public bodies that need action, tokens or access \
they asked for, and personal messages from real people. Ignore newsletters, ads, job \
alerts, receipts, social media, security notices that need no action, and automatic \
"we received your application" confirmations.
Answer with JSON only: {"important": [{"id": "...", "why": "<max 8 words>"}]}. \
Use an empty list if none matter. Never invent ids."""
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")


class _Pick(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    why: str = Field(default="", max_length=200)


class _Reply(BaseModel):
    model_config = ConfigDict(extra="ignore")
    important: list[_Pick]


def parse_triage(text: str, ids: Sequence[str]) -> list[_Pick]:
    """Validate the reply; raises ``ValueError`` on bad JSON or unknown ids."""
    try:
        reply = _Reply.model_validate(json.loads(_FENCE.sub("", text.strip())))
    except (json.JSONDecodeError, ValidationError):
        raise ValueError("triage reply is not the expected JSON") from None
    known = set(ids)
    if any(p.id not in known for p in reply.important):
        raise ValueError("triage reply names an id that was not sent")
    return reply.important


class MailTriage:
    """Ask Claude which unsure mails matter. See the module docstring."""

    def __init__(self, runner: LlmRunner, usage_sink: Callable[[LlmCall], None]) -> None:
        self._runner = runner
        self._sink = usage_sink

    def pick(self, mails: Sequence[Unsure]) -> list[MailNote]:
        """The important ones among ``mails``, as notes (empty list if none)."""
        if not mails:
            return []
        by_id = {str(i): m for i, m in enumerate(mails, 1)}
        payload = json.dumps(
            [
                {"id": i, "from": f"{m.sender} <{m.address}>", "subject": m.subject,
                 "text": m.snippet}
                for i, m in by_id.items()
            ],
            ensure_ascii=False,
        )  # fmt: skip
        for attempt in (1, 2):
            result = self._runner.run(SYSTEM, payload)
            try:
                picks = parse_triage(result.text, list(by_id))
            except ValueError as exc:
                self._log(result, attempt, len(mails), len(payload), ok=False, error=str(exc))
                continue
            self._log(result, attempt, len(mails), len(payload), ok=True)
            return [
                MailNote(key=by_id[p.id].key, sender=by_id[p.id].sender,
                         subject=by_id[p.id].subject,
                         why=" ".join(p.why.split())[:80] or "worth a look")
                for p in picks
            ]  # fmt: skip
        raise ScoringError("invalid mail triage output after one retry")

    def _log(
        self,
        r: RunnerResult,
        attempt: int,
        n: int,
        chars: int,
        *,
        ok: bool,
        error: str | None = None,
    ) -> None:
        self._sink(
            LlmCall(
                purpose="mail", prompt_version=PROMPT_VERSION, model=r.model, attempt=attempt,
                ok=ok, n_postings=n, n_chars=chars, input_tokens=r.input_tokens,
                output_tokens=r.output_tokens, cache_creation_tokens=r.cache_creation_tokens,
                cache_read_tokens=r.cache_read_tokens, duration_ms=r.duration_ms,
                cost_usd_list=r.cost_usd_list, error=error,
            )
        )  # fmt: skip
