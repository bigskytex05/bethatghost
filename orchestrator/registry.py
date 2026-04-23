from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_registry(path: str) -> list[dict[str, Any]]:
    """
    Expected scheduler.json format:
    {
      "tasks": [
        {
          "id": "task-123",
          "manifest_id": "m-001",
          "intent_id": "i-001",
          "run_at": "2026-04-22T15:45:00+00:00",
          "max_attempts": 5,
          "payload": {...}
        }
      ]
    }
    """
    file_path = Path(path)
    if not file_path.exists():
        return []
    data = json.loads(file_path.read_text())
    return list(data.get("tasks", []))
