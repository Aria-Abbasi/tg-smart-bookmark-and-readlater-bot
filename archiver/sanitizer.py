"""Allowlist HTML sanitizing and HTML-to-Markdown conversion for snapshots."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

ALLOWED_TAGS = frozenset(
    {
        "a",
        "b",
        "blockquote",
        "br",
        "code",
        "dd",
        "div",
        "dl",
        "dt",
        "em",
        "figcaption",
        "figure",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "hr",
        "i",
        "img",
        "li",
        "ol",
        "p",
        "pre",
        "s",
        "strong",
        "sub",
        "sup",
        "table",
        "tbody",
        "td",
        "th",
        "thead",
        "tr",
        "u",
        "ul",
    }
)
DROP_TAGS = frozenset(
    {
        "script",
        "style",
        "iframe",
        "object",
        "embed",
        "noscript",
        "template",
        "svg",
        "math",
        "form",
        "input",
        "button",
        "select",
        "textarea",
        "canvas",
        "video",
        "audio",
        "source",
        "link",
        "meta",
    }
)
ALLOWED_ATTRS = {
    "a": frozenset({"href", "title"}),
    "img": frozenset({"src", "alt", "title"}),
    "td": frozenset({"colspan", "rowspan"}),
    "th": frozenset({"colspan", "rowspan"}),
    "code": frozenset({"class"}),
}
SAFE_SCHEMES = frozenset({"http", "https"})
LANGUAGE_CLASS = re.compile(r"^language-[A-Za-z0-9_+#.-]{1,24}$")


def _safe_url(value: str, base_url: str | None) -> str | None:
    cleaned = value.strip()
    if not cleaned or cleaned.startswith("#"):
        return None
    if any(character.isspace() or ord(character) < 32 for character in cleaned):
        return None
    joined = urljoin(base_url, cleaned) if base_url else cleaned
    try:
        parts = urlsplit(joined)
    except ValueError:
        return None
    if parts.scheme.lower() not in SAFE_SCHEMES:
        return None
    if not parts.netloc or parts.username or parts.password:
        return None
    return joined


def _clean_attributes(tag: Tag, base_url: str | None) -> None:
    allowed = ALLOWED_ATTRS.get(tag.name, frozenset())
    cleaned: dict[str, str] = {}
    for attribute, raw_value in tag.attrs.items():
        if attribute not in allowed:
            continue
        value = (
            " ".join(str(item) for item in raw_value)
            if isinstance(raw_value, list)
            else str(raw_value)
        ).strip()
        if not value:
            continue
        if attribute in {"href", "src"}:
            safe = _safe_url(value, base_url)
            if safe is None:
                continue
            cleaned[attribute] = safe
        elif attribute == "class":
            if LANGUAGE_CLASS.match(value):
                cleaned[attribute] = value
        elif attribute in {"colspan", "rowspan"}:
            if value.isdigit() and 1 <= int(value) <= 50:
                cleaned[attribute] = value
        else:
            cleaned[attribute] = value[:200]
    tag.attrs = cleaned


def _unwrap_disallowed(root: Tag) -> None:
    for tag in list(root.find_all(True)):
        if tag.name in ALLOWED_TAGS or tag.name in {"html", "body"}:
            continue
        if tag.name in DROP_TAGS:
            tag.decompose()
            continue
        tag.unwrap()


def _normalize_pre(root: Tag) -> None:
    for pre in root.find_all("pre"):
        for inner in pre.find_all("pre"):
            inner.unwrap()
        if pre.find("code") is None:
            code = BeautifulSoup("", "html.parser").new_tag("code")
            code.string = pre.get_text()
            pre.clear()
            pre.append(code)


def sanitize_html(fragment: str, base_url: str | None = None) -> str:
    """Return an allowlisted, script-free HTML fragment safe for the reader."""
    if not fragment:
        return ""
    soup = BeautifulSoup(fragment, "html.parser")
    root = soup.body if soup.body is not None else soup
    for comment in list(root.find_all(string=lambda value: isinstance(value, Comment))):
        comment.extract()
    for tag in list(root.find_all(DROP_TAGS)):
        tag.decompose()
    _unwrap_disallowed(root)
    for tag in root.find_all(True):
        if tag.name in ALLOWED_TAGS:
            _clean_attributes(tag, base_url)
    _normalize_pre(root)
    for paragraph in list(root.find_all(["p", "div", "figure"])):
        if not paragraph.get_text(strip=True) and paragraph.find(["img", "hr"]) is None:
            paragraph.decompose()
    rendered = "".join(str(child) for child in root.children)
    return re.sub(r"\n{3,}", "\n\n", rendered).strip()


def _escape_markdown(text: str) -> str:
    return re.sub(r"([\\\x60*_\[\]])", r"\\\1", text)


def _inline(node: Tag | NavigableString) -> str:
    if isinstance(node, NavigableString):
        return _escape_markdown(str(node)).replace("\n", " ")
    name = node.name
    if name == "br":
        return "\n"
    if name == "img":
        source = node.get("src", "")
        alt = _escape_markdown(str(node.get("alt", "")))
        return f"![{alt}]({source})" if source else ""
    if name == "a":
        href = node.get("href")
        label = "".join(_inline(child) for child in node.children).strip()
        if not label:
            return ""
        if href:
            return f"[{label}]({href})"
        return label
    children = "".join(_inline(child) for child in node.children)
    if name in {"strong", "b"}:
        return f"**{children}**" if children.strip() else children
    if name in {"em", "i"}:
        return f"*{children}*" if children.strip() else children
    if name in {"s", "del", "strike"}:
        return f"~~{children}~~" if children.strip() else children
    if name == "code":
        return "\x60" + node.get_text() + "\x60"
    return children


def _render_list(tag: Tag, depth: int = 0) -> str:
    lines: list[str] = []
    ordered = tag.name == "ol"
    for index, item in enumerate(tag.find_all("li", recursive=False), start=1):
        inline_parts: list[str] = []
        nested_lists: list[Tag] = []
        for child in item.children:
            if isinstance(child, Tag) and child.name in {"ul", "ol"}:
                nested_lists.append(child)
            else:
                inline_parts.append(_inline(child))
        text = " ".join("".join(inline_parts).split())
        marker = f"{index}. " if ordered else "- "
        lines.append(f"{'  ' * depth}{marker}{text}".rstrip())
        for nested in nested_lists:
            rendered = _render_list(nested, depth + 1).rstrip()
            if rendered:
                lines.append(rendered)
    return "\n".join(lines) + "\n\n"


def _render_table(tag: Tag) -> str:
    rows: list[str] = []
    has_header = False
    for row in tag.find_all("tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        if not cells:
            continue
        values = []
        for cell in cells:
            value = " ".join(_inline(cell).split()).replace("|", "\\|")
            values.append(value or " ")
            if cell.name == "th":
                has_header = True
        rows.append("| " + " | ".join(values) + " |")
        if has_header and len(rows) == 1:
            rows.append("| " + " | ".join("---" for _ in cells) + " |")
    return ("\n".join(rows) + "\n\n") if rows else ""


def _render_block(tag: Tag) -> str:
    name = tag.name
    if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
        level = int(name[1])
        text = " ".join(_inline(tag).split())
        return f"{'#' * level} {text}\n\n" if text else ""
    if name == "p":
        text = "".join(_inline(child) for child in tag.children).strip()
        return f"{text}\n\n" if text else ""
    if name == "blockquote":
        inner = _render_children(tag).strip()
        if not inner:
            return ""
        quoted = "\n".join(f"> {line}" if line else ">" for line in inner.splitlines())
        return f"{quoted}\n\n"
    if name == "pre":
        code_tag = tag.find("code")
        code_text = (code_tag or tag).get_text()
        language = ""
        if code_tag is not None:
            classes = code_tag.get("class") or []
            for value in classes:
                if isinstance(value, str) and value.startswith("language-"):
                    language = value.removeprefix("language-")
                    break
        fence = "\x60\x60\x60"
        return f"{fence}{language}\n{code_text.rstrip()}\n{fence}\n\n"
    if name in {"ul", "ol"}:
        return _render_list(tag)
    if name == "table":
        return _render_table(tag)
    if name == "hr":
        return "---\n\n"
    if name == "br":
        return "\n"
    return _inline(tag) + "\n\n"


def _render_children(parent: Tag) -> str:
    parts: list[str] = []
    for child in parent.children:
        if isinstance(child, Tag):
            parts.append(_render_block(child))
        elif isinstance(child, NavigableString):
            text = str(child).strip()
            if text:
                parts.append(_escape_markdown(text) + "\n\n")
    return "".join(parts)


def html_to_markdown(fragment: str) -> str:
    """Convert an allowlisted HTML fragment into readable Markdown."""
    if not fragment:
        return ""
    soup = BeautifulSoup(fragment, "html.parser")
    root = soup.body if soup.body is not None else soup
    markdown = _render_children(root) if isinstance(root, Tag) else ""
    markdown = re.sub(r"[ \t]+\n", "\n", markdown)
    markdown = re.sub(r"\n{3,}", "\n\n", markdown)
    return markdown.strip()


def plain_text(fragment: str) -> str:
    if not fragment:
        return ""
    soup = BeautifulSoup(fragment, "html.parser")
    text = soup.get_text("\n")
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def excerpt_from_text(text: str, limit: int = 240) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    cut = collapsed[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:-")
    return f"{cut}\u2026"
