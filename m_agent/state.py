"""Mutable runtime settings, persisted to data/settings.json.

Config defaults (config/*.yaml) provide the baseline; the dashboard writes a
small set of toggles here that overlay those defaults. Keeping them separate
means an edit in the UI survives restarts without rewriting the YAML.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from .config import get_config

# Only these keys are user-settable at runtime; everything else stays in YAML.
_ALLOWED_KEYS = {
    "ollama.base_url",
    "ollama.model",
    "ollama.temperature",
    "agent.internet_enabled",
    "agent.max_steps",
    "privileged.enabled",
    "remote.allow_install",
    "scope.policy",
}


class SettingsStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._overlay: dict[str, Any] = {}
        self._load()

    def _load(self):
        if self.path.is_file():
            try:
                self._overlay = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                self._overlay = {}

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._overlay, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def effective(self, dotted: str, default: Any = None) -> Any:
        """Overlay value if set, else the config default, else *default*."""
        if dotted in self._overlay:
            return self._overlay[dotted]
        return get_config().get(dotted, default)

    def set(self, dotted: str, value: Any) -> None:
        if dotted not in _ALLOWED_KEYS:
            raise KeyError(f"setting {dotted!r} is not runtime-editable")
        with self._lock:
            self._overlay[dotted] = value
            self._save()

    def set_many(self, values: dict[str, Any]) -> dict[str, Any]:
        rejected = {}
        with self._lock:
            for key, value in values.items():
                if key in _ALLOWED_KEYS:
                    self._overlay[key] = value
                else:
                    rejected[key] = "not runtime-editable"
            self._save()
        if rejected:
            return {"rejected": rejected}
        return {}

    def snapshot(self) -> dict[str, Any]:
        """Effective values for every runtime-editable key (for the settings UI)."""
        return {key: self.effective(key) for key in sorted(_ALLOWED_KEYS)}


_store: SettingsStore | None = None


def get_settings() -> SettingsStore:
    global _store
    if _store is None:
        cfg = get_config()
        _store = SettingsStore(cfg.resolve_path("storage.database", "data/m-agent.db").parent
                               / "settings.json")
    return _store
