import json
from pathlib import Path

import pytest
import structlog

from jobbsorterer.config import Settings
from jobbsorterer.logging_setup import configure_logging


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JOBBSORTERER_NAV_TOKEN", "s3cret")
    s = Settings()
    assert s.nav_token is not None
    assert s.nav_token.get_secret_value() == "s3cret"
    assert "s3cret" not in repr(s)


def test_settings_ignores_anthropic_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert not hasattr(Settings(), "anthropic_api_key")


def test_logging_is_json_and_redacts(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO")
    structlog.get_logger().info("hello", nav_token="s3cret", count=2)
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["event"] == "hello"
    assert line["count"] == 2
    assert line["nav_token"] == "***"
