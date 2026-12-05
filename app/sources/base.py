from dataclasses import dataclass, field
from typing import Literal

from ..evidence import Evidence


class SkipSource(Exception):
    """Raised when a source can't run (no key, no relevant input). Pipeline reports it as 'skipped'."""


@dataclass
class SourceResult:
    key: str
    state: Literal["done", "skipped", "failed"]
    evidence: list[Evidence] = field(default_factory=list)
    count: int = 0
    note: str = ""
    extra: dict = field(default_factory=dict)
