"""Export JSON Schema for all domain models to ``schemas/`` (``make schemas``)."""

import json
from pathlib import Path

from jobbsorterer.domain.models import ALL_MODELS

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"


def render() -> dict[str, str]:
    """Return ``{filename: json text}`` for every model."""
    return {
        f"{m.__name__}.schema.json": json.dumps(m.model_json_schema(), indent=2, sort_keys=True)
        + "\n"
        for m in ALL_MODELS
    }


def main() -> None:
    SCHEMA_DIR.mkdir(exist_ok=True)
    for name, text in render().items():
        (SCHEMA_DIR / name).write_text(text)


if __name__ == "__main__":
    main()
