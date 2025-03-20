"""Deterministic keyword-based topic tagging with no external AI services."""

from __future__ import annotations

import re
from collections.abc import Sequence
from urllib.parse import urlsplit

TOPIC_KEYWORDS: dict[str, Sequence[str]] = {
    "ai": (
        "ai",
        "artificial intelligence",
        "llm",
        "language model",
        "neural network",
        "openai",
        "chatbot",
        "generative",
        "machine learning",
        "deep learning",
    ),
    "business": (
        "business",
        "startup",
        "company",
        "market",
        "entrepreneur",
        "revenue",
        "ceo",
    ),
    "culture": ("culture", "art", "history", "philosophy", "literature", "book review"),
    "data": (
        "sqlite",
        "database",
        "sql",
        "data",
        "analytics",
        "dataset",
        "postgres",
        "mysql",
        "fts5",
    ),
    "design": ("design", "ux", "ui", "typography", "color palette", "illustration", "accessibility"),
    "devops": (
        "devops",
        "docker",
        "kubernetes",
        "deployment",
        "server",
        "linux",
        "infrastructure",
        "nginx",
    ),
    "education": ("education", "learn", "learning", "tutorial", "course", "guide", "teaching"),
    "environment": ("climate", "environment", "energy", "carbon", "sustainability", "renewable"),
    "film": ("film", "movie", "cinema", "director", "documentary"),
    "finance": ("finance", "money", "invest", "stock", "crypto", "bitcoin", "budget", "economy"),
    "food": ("food", "recipe", "cooking", "restaurant", "cuisine"),
    "gaming": ("gaming", "video game", "playstation", "xbox", "nintendo"),
    "health": ("health", "sleep", "exercise", "nutrition", "mental health", "medicine", "fitness"),
    "music": ("music", "song", "album", "musician", "concert"),
    "photography": ("photography", "camera", "lens", "photo"),
    "politics": ("politics", "election", "government", "policy", "law"),
    "productivity": (
        "productivity",
        "workflow",
        "focus",
        "habit",
        "time management",
        "note taking",
        "task",
    ),
    "programming": (
        "python",
        "javascript",
        "typescript",
        "rust",
        "golang",
        "java",
        "kotlin",
        "code",
        "coding",
        "developer",
        "api",
        "framework",
        "django",
        "flask",
        "aiogram",
        "compiler",
        "software",
    ),
    "science": ("science", "research", "physics", "biology", "chemistry", "astronomy", "space"),
    "security": (
        "security",
        "privacy",
        "encryption",
        "vulnerability",
        "malware",
        "password",
        "hacking",
        "cve",
        "ssrf",
        "xss",
    ),
    "sports": ("sport", "football", "soccer", "basketball", "tennis", "olympics"),
    "technology": (
        "telegram",
        "bot",
        "smartphone",
        "gadget",
        "technology",
        "iphone",
        "android",
        "browser",
        "internet",
        "cloud",
    ),
    "travel": ("travel", "tourism", "destination", "hotel"),
    "web": ("web", "html", "css", "frontend", "http", "website"),
    "writing": ("writing", "writer", "essay", "blog", "journalism", "newsletter"),
}

DOMAIN_TOPICS: dict[str, str] = {
    "arxiv.org": "science",
    "bbc.com": "culture",
    "dev.to": "programming",
    "github.com": "programming",
    "gitlab.com": "programming",
    "huggingface.co": "ai",
    "medium.com": "writing",
    "nature.com": "science",
    "nytimes.com": "culture",
    "openai.com": "ai",
    "sqlite.org": "data",
    "stackoverflow.com": "programming",
    "substack.com": "writing",
    "techcrunch.com": "technology",
    "theverge.com": "technology",
    "wired.com": "technology",
}

HASHTAG_PATTERN = re.compile(r"(?<![\w#])#([A-Za-z0-9][A-Za-z0-9_-]{0,31})")
TAG_PATTERN = re.compile(r"[^\w\s-]+", re.UNICODE)


def normalize_tag(value: str) -> str:
    """Normalize a user or derived tag into a compact lowercase slug."""
    cleaned = TAG_PATTERN.sub("", value.strip().lower())
    cleaned = re.sub(r"[\s_]+", "-", cleaned)
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")
    return cleaned[:24]


def extract_hashtags(text: str, limit: int = 5) -> list[str]:
    if not text:
        return []
    tags: list[str] = []
    seen: set[str] = set()
    for match in HASHTAG_PATTERN.finditer(text):
        tag = normalize_tag(match.group(1))
        if not tag or tag in seen:
            continue
        seen.add(tag)
        tags.append(tag)
        if len(tags) >= limit:
            break
    return tags


def _keyword_hits(haystack: str, keyword: str) -> int:
    if not haystack:
        return 0
    if " " in keyword:
        return haystack.count(keyword)
    return len(re.findall(rf"\b{re.escape(keyword)}\b", haystack))


def _domain_bonus(host: str, topic: str) -> int:
    if not host:
        return 0
    for domain, mapped in DOMAIN_TOPICS.items():
        if mapped != topic:
            continue
        if host == domain or host.endswith(f".{domain}"):
            return 8
    return 0


def suggest_tags(
    title: str,
    headings: Sequence[str],
    text: str,
    site: str | None = None,
    extra_tags: Sequence[str] = (),
    limit: int = 3,
) -> list[str]:
    """Rank topics by keyword evidence and return at most three normalized tags."""
    title_l = (title or "").lower()
    headings_l = " ".join(headings or ()).lower()
    body_l = (text or "").lower()
    host = ""
    if site:
        host = urlsplit(site if "://" in site else f"https://{site}").hostname or site
        host = host.lower().rstrip(".")

    scores: dict[str, int] = {}
    for topic, keywords in TOPIC_KEYWORDS.items():
        score = 0
        for keyword in keywords:
            score += 6 * (1 if _keyword_hits(title_l, keyword) else 0)
            score += 3 * (1 if _keyword_hits(headings_l, keyword) else 0)
            score += min(_keyword_hits(body_l, keyword), 3)
        score += _domain_bonus(host, topic)
        if score >= 3:
            scores[topic] = score

    ordered = [topic for topic, _score in sorted(scores.items(), key=lambda item: (-item[1], item[0]))]
    result: list[str] = []
    for raw in [*extra_tags, *ordered]:
        tag = normalize_tag(str(raw))
        if tag and tag not in result:
            result.append(tag)
        if len(result) >= limit:
            break
    return result
