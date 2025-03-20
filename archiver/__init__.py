"""Article archival pipeline: URL policy, fetching, extraction, sanitizing, tagging.

Submodules are imported lazily through module attributes so the persistence layer can
use the tagger without pulling the whole archival service into memory.
"""

from __future__ import annotations

import importlib

_EXPORTS = {
    "ArchiveOutcome": "archiver.service",
    "Archiver": "archiver.service",
    "FetchError": "archiver.fetch",
    "FetchResult": "archiver.fetch",
    "Fetcher": "archiver.fetch",
    "InvalidUrlError": "archiver.urls",
    "SSRFGuard": "archiver.fetch",
    "canonicalize_url": "archiver.urls",
    "extract_urls": "archiver.urls",
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = importlib.import_module(_EXPORTS[name])
    return getattr(module, name)
