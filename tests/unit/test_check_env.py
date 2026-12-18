import check_env


def test_passes_when_key_absent() -> None:
    assert check_env.check({"PATH": "/usr/bin"}) == []


def test_fails_when_key_set() -> None:
    assert check_env.check({"ANTHROPIC_API_KEY": "x"}) != []


def test_fails_when_key_set_but_empty() -> None:
    assert check_env.check({"ANTHROPIC_API_KEY": ""}) != []
