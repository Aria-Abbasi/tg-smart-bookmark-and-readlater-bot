"""Deterministic keyword tagger and hashtag extraction."""

from __future__ import annotations

from archiver.tagger import extract_hashtags, normalize_tag, suggest_tags


def test_normalize_tag_slugifies() -> None:
    assert normalize_tag("  Hello World! ") == "hello-world"
    assert normalize_tag("C++ & Rust") == "c-rust"
    assert normalize_tag("---") == ""
    assert len(normalize_tag("a" * 60)) == 24


def test_tag_suggestions_are_deterministic() -> None:
    first = suggest_tags(
        "Python, SQLite and Telegram bots",
        ["Introduction", "Why snapshots matter"],
        "A Python article about SQLite storage and Telegram bots.",
    )
    second = suggest_tags(
        "Python, SQLite and Telegram bots",
        ["Introduction", "Why snapshots matter"],
        "A Python article about SQLite storage and Telegram bots.",
    )
    assert first == second
    assert first[0] in {"data", "programming", "technology"}
    assert len(first) <= 3


def test_extra_hashtags_are_kept_first_and_limited() -> None:
    tags = suggest_tags(
        "A note about reading",
        [],
        "Generic text with no strong topic evidence.",
        extra_tags=("newsletter", "weekly"),
        limit=3,
    )
    assert tags == ["newsletter", "weekly"]


def test_domain_hint_scores_a_topic() -> None:
    tags = suggest_tags(
        "A study of page structure",
        [],
        "A fairly generic abstract about methods and results.",
        site="arxiv.org",
    )
    assert tags[0] == "science"


def test_no_evidence_yields_no_tags() -> None:
    assert suggest_tags("", [], "", site=None) == []


def test_extract_hashtags_deduplicates_and_normalizes() -> None:
    text = "Save this #Python and #python #Read-Later #python!"
    assert extract_hashtags(text) == ["python", "read-later"]


def test_extract_hashtags_respects_limit() -> None:
    assert extract_hashtags("#a #b #c #d", limit=2) == ["a", "b"]


def test_extract_hashtags_ignores_embedded_hashes() -> None:
    assert extract_hashtags("C# and a#b are not tags, but #dotnet is") == ["dotnet"]
