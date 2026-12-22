"""ClaudeCliRunner: the only place that starts ``claude -p``.

What: one non-interactive call on the user's subscription, no tools, no MCP servers,
minimal system prompt, run from an empty temp directory so no CLAUDE.md is loaded.
Why: CLAUDE.md "Subscription, not API". ``--bare`` is deliberately NOT used: it ties
authentication strictly to ANTHROPIC_API_KEY and would bill the API.
Errors: ``ScoringLimitError`` if the subscription limit is hit, ``ScoringError`` on any
other failure, including a set ANTHROPIC_API_KEY.
"""

import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from typing import Any, Protocol

from jobbsorterer.domain.interfaces import ScoringAuthError, ScoringError, ScoringLimitError

_AUTH = re.compile(
    r"not logged in|please run /login|invalid api key|authentication_error|oauth token",
    re.IGNORECASE,
)
_LIMIT = re.compile(r"usage limit|rate limit|limit reached|quota|too many requests", re.IGNORECASE)


@dataclass(frozen=True)
class RunnerResult:
    """Raw outcome of one call."""

    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_tokens: int = 0
    cache_read_tokens: int = 0
    duration_ms: int = 0
    cost_usd_list: float = 0.0


class LlmRunner(Protocol):
    """Runs one prompt and returns the reply text plus usage."""

    def run(self, system: str, user: str) -> RunnerResult:
        """Raises ``ScoringLimitError`` or ``ScoringError``."""
        ...


class ClaudeCliRunner:
    """Runs ``claude -p --output-format json`` with no tools."""

    def __init__(self, model: str | None = None, timeout_s: int = 600) -> None:
        self._model = model
        self._timeout = timeout_s

    def run(self, system: str, user: str) -> RunnerResult:
        """Call the CLI; the posting list goes in on stdin."""
        if "ANTHROPIC_API_KEY" in os.environ:
            raise ScoringError("ANTHROPIC_API_KEY is set: refusing to run (it would bill the API)")
        cmd = [
            "claude", "-p", "--output-format", "json", "--tools", "",
            "--no-session-persistence", "--disable-slash-commands", "--strict-mcp-config",
            "--system-prompt", system,
        ]  # fmt: skip
        if self._model:
            cmd += ["--model", self._model]
        with tempfile.TemporaryDirectory() as empty_dir:
            try:
                proc = subprocess.run(
                    cmd, input=user, capture_output=True, text=True,
                    timeout=self._timeout, cwd=empty_dir, check=False,
                )  # fmt: skip
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise ScoringError(f"claude -p failed to run: {type(exc).__name__}") from None
        return _parse(proc.returncode, proc.stdout, proc.stderr)


def _parse(returncode: int, stdout: str, stderr: str) -> RunnerResult:
    try:
        data: dict[str, Any] = json.loads(stdout)
    except json.JSONDecodeError:
        _raise_failure(
            f"{stdout}\n{stderr}",
            f"claude -p returned no JSON (exit {returncode}): {_reason(stdout, stderr)}",
        )
    if data.get("is_error") or returncode != 0:
        _raise_failure(
            str(data.get("result", "")) + stderr,
            f"claude -p error (exit {returncode}): {_reason(str(data.get('result', '')), stderr)}",
        )
    usage: dict[str, Any] = data.get("usage") or {}
    models: dict[str, Any] = data.get("modelUsage") or {}
    return RunnerResult(
        text=str(data.get("result", "")),
        model=next(iter(models), "unknown"),
        input_tokens=int(usage.get("input_tokens", 0)),
        output_tokens=int(usage.get("output_tokens", 0)),
        cache_creation_tokens=int(usage.get("cache_creation_input_tokens", 0)),
        cache_read_tokens=int(usage.get("cache_read_input_tokens", 0)),
        duration_ms=int(data.get("duration_ms", 0)),
        cost_usd_list=float(data.get("total_cost_usd", 0.0)),
    )


def _reason(first: str, second: str) -> str:
    """A short one-line cause for logs and alerts (the CLI's own error text, never the prompt)."""
    text = " ".join((first.strip() or second.strip() or "no message").split())
    return text[:160]


def _raise_failure(detail: str, message: str) -> None:
    if _AUTH.search(detail):
        raise ScoringAuthError("claude -p is not logged in (run `claude`, then /login)")
    if _LIMIT.search(detail):
        raise ScoringLimitError("Claude subscription limit reached")
    raise ScoringError(message)
