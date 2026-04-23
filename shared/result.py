from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ExecutionResult:
    ok: bool
    summary: str
