"""Configuration loading and path resolution.

Precedence (low to high): config/default.yaml < config/local.yaml < MAGENT_* env.
Env override syntax: MAGENT_<SECTION>__<KEY> (double underscore separates nesting),
e.g. MAGENT_OLLAMA__MODEL=qwen2.5:7b or MAGENT_SERVER__PORT=9000.
"""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

# project root = parent of the m_agent package directory
ROOT = Path(__file__).resolve().parent.parent


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _coerce(value: str) -> Any:
    low = value.lower()
    if low in ("true", "false"):
        return low == "true"
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        pass
    return value


def _apply_env(data: dict) -> dict:
    out = copy.deepcopy(data)
    for env_key, env_val in os.environ.items():
        if not env_key.startswith("MAGENT_"):
            continue
        path = env_key[len("MAGENT_"):].lower().split("__")
        node = out
        for part in path[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                break
        else:
            node[path[-1]] = _coerce(env_val)
    return out


class Config:
    """Read-only view over the merged configuration with helpers."""

    def __init__(self, data: dict):
        self._data = data

    # -- loading --------------------------------------------------------
    @classmethod
    def load(cls) -> "Config":
        default_path = ROOT / "config" / "default.yaml"
        data: dict = {}
        if default_path.is_file():
            data = yaml.safe_load(default_path.read_text(encoding="utf-8")) or {}
        local_path = ROOT / "config" / "local.yaml"
        if local_path.is_file():
            local = yaml.safe_load(local_path.read_text(encoding="utf-8")) or {}
            data = _deep_merge(data, local)
        data = _apply_env(data)
        return cls(data)

    # -- access ---------------------------------------------------------
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def section(self, name: str) -> dict:
        value = self._data.get(name, {})
        return value if isinstance(value, dict) else {}

    def as_dict(self) -> dict:
        return copy.deepcopy(self._data)

    # -- paths ----------------------------------------------------------
    def resolve_path(self, dotted: str, default: str = "") -> Path:
        raw = str(self.get(dotted, default))
        p = Path(raw).expanduser()
        return p if p.is_absolute() else (ROOT / p)

    @property
    def mforce_root(self) -> Path:
        return self.resolve_path("mforce.root", "vendor/mforce")

    @property
    def database_path(self) -> Path:
        return self.resolve_path("storage.database", "data/m-agent.db")

    @property
    def skills_dir(self) -> Path:
        return self.resolve_path("storage.skills_dir", "skills")

    @property
    def tools_dir(self) -> Path:
        return self.resolve_path("storage.tools_dir", "tools")

    @property
    def quarantine_dir(self) -> Path:
        return self.resolve_path("storage.quarantine_dir", "data/quarantine")


# Module-level singleton, loaded lazily.
_config: Config | None = None


def get_config(reload: bool = False) -> Config:
    global _config
    if _config is None or reload:
        _config = Config.load()
    return _config
