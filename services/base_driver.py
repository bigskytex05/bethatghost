from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class DriverResult:
    ok: bool
    status_code: int
    error_type: str | None
    diagnostic: str


class BaseDriver(ABC):
    @property
    @abstractmethod
    def modality(self) -> str:
        ...

    @abstractmethod
    async def send(self, data: dict[str, Any]) -> DriverResult:
        ...
