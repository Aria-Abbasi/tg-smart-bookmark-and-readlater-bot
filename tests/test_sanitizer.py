"""HTML allowlist, XSS removal, and Markdown conversion."""

from __future__ import annotations

from archiver.sanitizer import excerpt_from_text, html_to_markdown, plain_text, sanitize_html

BACKTICK = chr(96)


def test_sanitizer_strips_xss_vectors() -> None:
    dirty = (
        "<div><script>alert('x')</script><style>body{display:none}</style>"
        "<p onclick=\"steal()\">Hello <a href=\"javascript:alert(1)\" "
        "onmouseover=\"x\">link</a></p>"
        "<img src=\"data:image/svg+xml;base64,PHN2Zz4=\" onerror=\"x()\">"
        "<iframe src=\"https://evil.example\"></iframe></div>"
    )
    cleaned = sanitize_html(dirty)
    lowered = cleaned.lower()
    assert "script" not in lowered
    assert "onclick" not in lowered
    assert "onmouseover" not in lowered
    assert "onerror" not in lowered
    assert "javascript:" not in lowered
    assert "data:image" not in lowered
    assert "<iframe" not in lowered
    assert "Hello" in cleaned
    assert "link" in cleaned


def test_sanitizer_rewrites_relative_links_and_images() -> None:
    cleaned = sanitize_html(
        '<p><a href="/about">About</a><img src="pic.png" alt="Picture"></p>',
        base_url="https://example.com/articles/story",
    )
    assert 'href="https://example.com/about"' in cleaned
    assert 'src="https://example.com/articles/pic.png"' in cleaned
    assert 'alt="Picture"' in cleaned


def test_sanitizer_keeps_allowed_structure() -> None:
    fragment = (
        "<article><h2>Heading</h2><p>Text with <strong>bold</strong> and "
        "<em>italic</em>.</p><ul><li>One</li><li>Two</li></ul>"
        "<blockquote>Quote</blockquote><pre><code class=\"language-python\">x = 1</code></pre>"
        "</article>"
    )
    cleaned = sanitize_html(fragment)
    for tag in ("<h2>", "<p>", "<strong>", "<em>", "<ul>", "<li>", "<blockquote>", "<pre>", "<code"):
        assert tag in cleaned
    assert 'class="language-python"' in cleaned


def test_sanitizer_normalizes_nested_pre_tags() -> None:
    cleaned = sanitize_html("<pre><pre>print(1)</pre></pre>")
    assert cleaned.count("<pre>") == 1
    assert "<code>print(1)</code>" in cleaned


def test_sanitizer_drops_unknown_tags_but_keeps_text() -> None:
    cleaned = sanitize_html("<custom-tag>Keep this text</custom-tag>")
    assert "Keep this text" in cleaned
    assert "custom-tag" not in cleaned


def test_sanitizer_handles_empty_fragment() -> None:
    assert sanitize_html("") == ""


def test_markdown_preserves_headings_links_lists_and_code() -> None:
    fragment = (
        "<h1>Title</h1><p>Intro <a href='https://example.com/x'>link</a>.</p>"
        "<ul><li>First</li><li>Second</li></ul>"
        "<blockquote>Quoted</blockquote>"
        "<pre><code class='language-python'>print(1)</code></pre>"
        "<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>"
    )
    markdown = html_to_markdown(fragment)
    assert markdown.startswith("# Title")
    assert "[link](https://example.com/x)" in markdown
    assert "- First" in markdown
    assert "> Quoted" in markdown
    assert BACKTICK * 3 + "python" in markdown
    assert "| A | B |" in markdown
    assert "| 1 | 2 |" in markdown


def test_markdown_escapes_formatting_characters() -> None:
    markdown = html_to_markdown("<p>2 * 3 * 4 and snake_case and [brackets]</p>")
    assert "\\*" in markdown
    assert "\\_" in markdown
    assert "\\[" in markdown


def test_plain_text_and_excerpt() -> None:
    html_fragment = "<h2>Heading</h2><p>First line.</p><p>Second line.</p>"
    text = plain_text(html_fragment)
    assert "Heading" in text
    assert "First line." in text
    assert "Second line." in text
    excerpt = excerpt_from_text("word " * 80, limit=50)
    assert len(excerpt) <= 52
    assert excerpt.endswith("\u2026")


def test_sanitizer_removes_event_handlers_from_allowed_tags() -> None:
    cleaned = sanitize_html('<p style="color:red" class="x" onload="x">Text</p>')
    assert cleaned == "<p>Text</p>"
