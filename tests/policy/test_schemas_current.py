import sys
from pathlib import Path

import export_schemas

ROOT = Path(__file__).resolve().parent.parent.parent


def test_committed_schemas_match_models() -> None:
    assert "export_schemas" in sys.modules
    for name, text in export_schemas.render().items():
        path = ROOT / "schemas" / name
        assert path.exists(), f"{name} missing: run `make schemas`"
        assert path.read_text() == text, f"{name} is stale: run `make schemas`"
