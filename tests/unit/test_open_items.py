import importlib
from pathlib import Path

open_items = importlib.import_module("open_items").open_items

STATUS = Path("docs/STATUS.md")


def test_extracts_only_the_open_items_section() -> None:
    text = "# Status\n\n## Open items\n- a\n- b\n\n## Steps\n- c\n"
    assert open_items(text) == "## Open items\n- a\n- b"


def test_missing_section_gives_none() -> None:
    assert open_items("# Status\n- a\n") is None


def test_real_status_file_lists_steps_7_and_8() -> None:
    section = open_items(STATUS.read_text())
    assert section is not None
    assert "Step 7" in section and "Step 8" in section
    assert STATUS.read_text().index("## Open items") < STATUS.read_text().index("## Steps")
