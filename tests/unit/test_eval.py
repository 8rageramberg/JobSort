import json
from pathlib import Path

import pytest

import eval_scoring
from jobbsorterer.domain.models import Assessment, ScoringItem
from jobbsorterer.scoring.evaluation import agreement, largest_disagreements
from jobbsorterer.scoring.prompt import render_items


def test_within_2_and_top5_overlap() -> None:
    labels = {"a": 9, "b": 8, "c": 7, "d": 3, "e": 2, "f": 1}
    scores = {"a": 8, "b": 4, "c": 7, "d": 5, "e": 2, "f": 1}
    a = agreement(labels, scores)
    assert a.within_2 == pytest.approx(0.83, abs=0.01)  # only b is off by 4
    assert a.top_k == 5 and a.top_k_overlap == 5 - 0  # same five ids, different order
    assert agreement({"a": 9, "b": 8}, {"a": 1, "b": 2}).top_k == 2  # k shrinks with n


def test_top5_overlap_detects_disagreement() -> None:
    labels = {f"x{i}": 10 - i for i in range(8)}  # x0..x4 are the top 5
    scores = {f"x{i}": i + 1 for i in range(8)}  # reversed: x7..x3 are the top 5
    assert agreement(labels, scores).top_k_overlap == 2  # x3 and x4


def test_largest_disagreements_sorted() -> None:
    labels = {"a": 9, "b": 5, "c": 1}
    scores = {"a": 2, "b": 5, "c": 4}
    assert largest_disagreements(labels, scores, k=2) == [("a", 9, 2), ("c", 1, 4)]


def test_about_is_sent_as_ab_only_when_present_and_trimmed() -> None:
    plain = ScoringItem(id="a", title="T", company="C", requirements="r")
    rich = ScoringItem(id="b", title="T", company="C", requirements="r", about="x" * 2000)
    rows = json.loads(render_items([plain, rich]))
    assert "ab" not in rows[0] and len(rows[1]["ab"]) == 600


def test_labels_both_formats(tmp_path: Path) -> None:
    new = tmp_path / "new.yaml"
    new.write_text("a:\n  score: 6\n  by: suggested\nb:\n  score: 8\n  by: user\n")
    old = tmp_path / "old.yaml"
    old.write_text("- {id: a, label: 7}\n")
    assert eval_scoring.load_labels(new)["b"]["by"] == "user"
    assert eval_scoring.load_labels(old)["a"] == {"score": 7, "by": "user"}


def test_postings_loader_survives_yaml_norway_problem(tmp_path: Path) -> None:
    f = tmp_path / "p.yaml"
    f.write_text(
        "- id: a\n  title: T\n  company: C\n  location: Oslo\n  requirements: r\n"
        "  language: no\n  text_quality: full\n  status: provisional\n  deadline: null\n"
        "  source_url: https://x.example\n"
    )
    items, meta = eval_scoring.load_postings(f)  # `language: no` parses as False; ignored
    assert items[0].id == "a" and meta["a"] == {"text_quality": "full", "status": "provisional"}


def test_slices_and_report_separate_user_labels() -> None:
    labels = {"a": {"score": 8, "by": "user"}, "b": {"score": 2, "by": "suggested"}}
    meta = {"a": {"text_quality": "full", "status": "confirmed"},
            "b": {"text_quality": "summary", "status": "provisional"}}  # fmt: skip
    s = eval_scoring.slices(labels, meta)
    assert s["label by=user"] == {"a"} and s["status=confirmed"] == {"a"}
    assert s["text_quality=full"] == {"a"} and s["all"] == {"a", "b"}
    assess = {
        i: Assessment(score=sc, category="ml", match="Because.", prompt_version="v001", model="m")
        for i, sc in {"a": 7, "b": 3}.items()
    }
    text = eval_scoring.render("v001", labels, meta, assess, calls=1, skipped=0)
    assert "| label by=user | 1 | 100% |" in text and "Model said: Because." in text
    empty = eval_scoring.render("v001", {"b": labels["b"]}, {"b": meta["b"]}, assess, 1, 0)
    assert "| status=confirmed | 0 | n/a |" in empty
