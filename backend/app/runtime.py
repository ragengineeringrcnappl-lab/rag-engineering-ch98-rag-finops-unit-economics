"""Dependency container for the data plane. Built once at startup and passed to every agent."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Deps:
    settings: Any
    flags: dict[str, bool]
    pool: Any
    embedder: Any
    answerer: Any
    retriever: Any
    budget_client: Any
    audit: Any
