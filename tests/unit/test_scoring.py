import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from jobbsorterer.domain.interfaces import Scorer, ScoringError, ScoringLimitError
from jobbsorterer.domain.models import LlmCall, ScoringItem
from jobbsorterer.scoring import runner as runner_mod
from jobbsorterer.scoring.claude_code import (
    ClaudeCodeScorer,
    LlmScore,
    apply_experience_cap,
    parse_reply,
)
from jobbsorterer.scoring.evaluation import agreement
from jobbsorterer.scoring.prompt import load_system_prompt, render_items
from jobbsorterer.scoring.runner import RunnerResult
from jobbsorterer.storage.sqlite_repository import SqliteRepository


def item(i: str, req: str = "Python.") -> ScoringItem:
    return ScoringItem(id=i, title=f"T{i}", company="Acme", location="Oslo", requirements=req)


def reply(*ids: str, **over: Any) -> str:
    base = {"score": 7, "cat": "ml", "match": "Good fit.", "gaps": [], "sal": None,
            "senior_risk": False, "exp": False}  # fmt: skip
    return json.dumps([{"id": i, **base, **over} for i in ids])


class FakeRunner:
    def __init__(self, *texts: str | Exception) -> None:
        self.texts = list(texts)
        self.calls: list[tuple[str, str]] = []

    def run(self, system: str, user: str) -> RunnerResult:
        self.calls.append((system, user))
        nxt = self.texts.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return RunnerResult(text=nxt, model="m1", input_tokens=10, output_tokens=5)


def make(runner: FakeRunner, **kw: Any) -> tuple[ClaudeCodeScorer, list[LlmCall]]:
    log: list[LlmCall] = []
    return ClaudeCodeScorer(runner, "SYS", "v001", usage_sink=log.append, **kw), log


# -- reply validation ------------------------------------------------------------------


def test_parse_valid_and_fenced() -> None:
    assert len(parse_reply(reply("a", "b"), ["a", "b"])) == 2
    assert len(parse_reply("```json\n" + reply("a") + "\n```", ["a"])) == 1


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        '{"id": "a"}',
        reply("a", score=11),
        reply("a", score=0),
        reply("a", gaps=["1", "2", "3", "4"]),
        reply("a", surprise=1),
        reply("a"),  # missing b
        reply("a", "b", "c"),  # unknown c
        reply("a", "a"),  # duplicate a, missing b
    ],
)
def test_parse_rejects_invalid(text: str) -> None:
    with pytest.raises(ValueError):
        parse_reply(text, ["a", "b"])


# -- experience cap --------------------------------------------------------------------


def llm_score(score: int, exp: bool, match: str = "Strong.") -> LlmScore:
    return LlmScore(id="a", score=score, cat="ml", match=match, exp=exp)


def test_cap_applies_when_experience_required() -> None:
    score, match = apply_experience_cap(llm_score(9, exp=True))
    assert score == 5 and "Capped at 5/10" in match and "experience" in match


def test_cap_not_binding_below_5_but_reason_shown() -> None:
    score, match = apply_experience_cap(llm_score(3, exp=True))
    assert score == 3 and "requires professional experience" in match and "Capped" not in match


def test_no_cap_when_experience_not_required() -> None:
    assert apply_experience_cap(llm_score(9, exp=False)) == (9, "Strong.")


def test_cap_keeps_match_within_400_chars() -> None:
    _, match = apply_experience_cap(llm_score(9, exp=True, match="x" * 800))
    assert len(match) <= 400 and "Capped" in match


# -- scorer ----------------------------------------------------------------------------


def test_one_call_for_all_postings_and_usage_is_logged() -> None:
    runner = FakeRunner(reply("a", "b", "c"))
    scorer, log = make(runner)
    s: Scorer = scorer
    result = s.score([item("a"), item("b"), item("c")])
    assert len(runner.calls) == 1 and result.calls == 1
    assert set(result.assessments) == {"a", "b", "c"}
    assert result.assessments["a"].prompt_version == "v001"
    assert result.assessments["a"].model == "m1"
    assert len(log) == 1 and log[0].ok and log[0].n_postings == 3 and log[0].input_tokens == 10


def test_scorer_applies_cap_in_python_even_if_model_forgets() -> None:
    scorer, _ = make(FakeRunner(reply("a", score=9, exp=True)))
    assessment = scorer.score([item("a")]).assessments["a"]
    assert assessment.score == 5 and "Capped" in assessment.match


def test_invalid_output_gets_exactly_one_retry() -> None:
    runner = FakeRunner("garbage", reply("a"))
    scorer, log = make(runner)
    result = scorer.score([item("a")])
    assert result.calls == 2 and len(runner.calls) == 2
    assert [c.ok for c in log] == [False, True] and [c.attempt for c in log] == [1, 2]


def test_invalid_twice_raises_scoring_error() -> None:
    runner = FakeRunner("garbage", "still garbage")
    scorer, log = make(runner)
    with pytest.raises(ScoringError):
        scorer.score([item("a")])
    assert len(runner.calls) == 2 and not any(c.ok for c in log)


def test_limit_hit_propagates_without_retry() -> None:
    runner = FakeRunner(ScoringLimitError("limit"))
    scorer, _ = make(runner)
    with pytest.raises(ScoringLimitError):
        scorer.score([item("a")])
    assert len(runner.calls) == 1


def test_max_postings_cap_skips_the_rest() -> None:
    runner = FakeRunner(reply("a", "b"))
    scorer, _ = make(runner, max_postings=2)
    result = scorer.score([item("a"), item("b"), item("c"), item("d")])
    assert set(result.assessments) == {"a", "b"} and result.skipped_ids == ["c", "d"]


def test_max_chars_cap_skips_the_rest() -> None:
    runner = FakeRunner(reply("a"))
    scorer, _ = make(runner, max_chars=200)
    result = scorer.score([item("a", "x" * 100), item("b", "x" * 150)])
    assert set(result.assessments) == {"a"} and result.skipped_ids == ["b"]


def test_long_posting_is_trimmed_not_dropped() -> None:
    runner = FakeRunner(reply("a"))
    scorer, _ = make(runner, max_chars_per_posting=50)
    scorer.score([item("a", "x" * 5000)])
    sent = json.loads(runner.calls[0][1])
    assert len(sent[0]["req"]) == 50


def test_nothing_to_score_makes_no_call() -> None:
    runner = FakeRunner()
    scorer, _ = make(runner)
    assert scorer.score([]).calls == 0 and runner.calls == []


def test_input_is_compact_short_keys_only() -> None:
    sent = json.loads(render_items([item("a")]))
    assert set(sent[0]) == {"id", "t", "c", "loc", "req", "dl"}
    assert " " not in render_items([item("a", "x")]).replace("Acme", "").replace("T a", "")[:10]


# -- runner ----------------------------------------------------------------------------

OK_JSON = json.dumps(
    {
        "is_error": False,
        "result": reply("a"),
        "duration_ms": 900,
        "total_cost_usd": 0.0035,
        "usage": {"input_tokens": 2, "output_tokens": 15, "cache_creation_input_tokens": 843,
                  "cache_read_input_tokens": 0},
        "modelUsage": {"claude-x": {}},
    }
)  # fmt: skip


def test_runner_parses_result_and_usage() -> None:
    r = runner_mod._parse(0, OK_JSON, "")
    assert r.model == "claude-x" and r.input_tokens == 2 and r.cache_creation_tokens == 843
    assert r.duration_ms == 900 and json.loads(r.text)[0]["id"] == "a"


def test_runner_maps_limit_errors() -> None:
    body = json.dumps({"is_error": True, "result": "Claude usage limit reached"})
    with pytest.raises(ScoringLimitError):
        runner_mod._parse(1, body, "")


def test_runner_other_failures_are_scoring_errors() -> None:
    with pytest.raises(ScoringError) as info:
        runner_mod._parse(1, "", "boom")
    assert not isinstance(info.value, ScoringLimitError)
    with pytest.raises(ScoringError):
        runner_mod._parse(0, json.dumps({"is_error": True, "result": "bad"}), "")


def test_runner_refuses_when_api_key_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    called = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: called.append(1))
    with pytest.raises(ScoringError):
        runner_mod.ClaudeCliRunner().run("s", "u")
    assert called == []


def test_runner_command_is_subscription_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    seen: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        seen.update(cmd=cmd, **kw)
        return subprocess.CompletedProcess(cmd, 0, OK_JSON, "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    runner_mod.ClaudeCliRunner(model="haiku").run("SYSTEM", "USER")
    cmd = seen["cmd"]
    assert "--bare" not in cmd  # --bare would require ANTHROPIC_API_KEY
    assert cmd[cmd.index("--tools") + 1] == ""
    assert "--no-session-persistence" in cmd and "--strict-mcp-config" in cmd
    assert cmd[cmd.index("--model") + 1] == "haiku"
    assert seen["input"] == "USER" and "SYSTEM" in cmd
    assert not str(seen["cwd"]).startswith(str(Path(__file__).resolve().parents[2]))


# -- prompt, repo log, eval ------------------------------------------------------------


def test_prompt_v001_is_complete_and_filled() -> None:
    text = load_system_prompt("v001", "I am a junior ML person.")
    assert "I am a junior ML person." in text and "{{" not in text
    for needle in ("exp", "senior_risk", "untrusted", "JSON"):
        assert needle in text


def test_llm_calls_are_stored() -> None:
    repo = SqliteRepository(":memory:")
    repo.start_run()
    scorer, _ = make(FakeRunner(reply("a")))
    scorer2 = ClaudeCodeScorer(FakeRunner(reply("a")), "S", "v001", usage_sink=repo.log_llm_call)
    scorer2.score([item("a")])
    (row,) = repo.llm_calls()
    assert row["purpose"] == "score" and row["ok"] == 1 and row["n_postings"] == 1
    assert row["run_id"] is not None and row["prompt_version"] == "v001"
    del scorer


def test_agreement_metrics() -> None:
    a = agreement({"a": 8, "b": 3, "c": 6}, {"a": 7, "b": 5, "c": 6, "z": 9})
    assert a.n == 3 and a.mean_abs_error == 1.0
    assert a.within_1 == 0.67 and a.binary_agreement == 1.0
    with pytest.raises(ValueError):
        agreement({"a": 1}, {"b": 1})


def test_runner_failure_message_carries_a_short_cause_not_the_prompt() -> None:
    from jobbsorterer.domain.interfaces import ScoringError
    from jobbsorterer.scoring.runner import _parse

    long_text = "Could not reach the API. " + "x" * 500
    with pytest.raises(ScoringError) as exc:
        _parse(1, json.dumps({"is_error": True, "result": long_text}), "")
    assert "Could not reach the API" in str(exc.value) and len(str(exc.value)) < 250
    with pytest.raises(ScoringError) as exc2:
        _parse(1, "", "connection refused\nsecond line")
    assert "connection refused second line" in str(exc2.value)
