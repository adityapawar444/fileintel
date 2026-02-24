from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class SessionStore:
    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            path = Path("/tmp/fileintel/last_state.json")
        self._path = path

    def load(self) -> dict[str, Any]:
        if not self._path.exists():
            return {}
        try:
            content = self._path.read_text(encoding="utf-8")
            data = json.loads(content)
        except (OSError, json.JSONDecodeError):
            return {}
        if isinstance(data, dict):
            return data
        return {}

    def save_payload(self, command: str, payload: dict[str, Any]) -> None:
        state = self.load()
        state[command] = payload
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(state, indent=2, default=str), encoding="utf-8")
        except OSError:
            return None
