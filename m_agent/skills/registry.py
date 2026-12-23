"""List the installed skills and tools.

Skills live under the skills directory, each a folder with `skill.json`
(or a `SKILL.md`). Tools live under the tools directory, each a folder with
`tool.json`; the bundled MForce checkout (tools/mforce) is recognised as the
flagship engine. MForce's own modules are listed via the bridge, not here.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..config import get_config


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def list_skills() -> list[dict]:
    base = get_config().skills_dir
    out = []
    if not base.is_dir():
        return out
    for child in sorted(p for p in base.iterdir() if p.is_dir()):
        manifest = child / "skill.json"
        meta = _read_json(manifest) if manifest.is_file() else {}
        has_md = (child / "SKILL.md").is_file()
        if not meta and not has_md:
            continue
        out.append({
            "name": meta.get("name", child.name),
            "slug": child.name,
            "description": meta.get("description", "" if not has_md else "(SKILL.md)"),
            "enabled": bool(meta.get("enabled", True)),
            "has_instructions": bool(meta.get("instructions")) or has_md,
            "path": str(child),
        })
    return out


def get_skill(slug: str) -> dict | None:
    base = get_config().skills_dir
    child = base / slug
    if not child.is_dir():
        return None
    meta = _read_json(child / "skill.json")
    instructions = meta.get("instructions", "")
    md = child / "SKILL.md"
    if not instructions and md.is_file():
        instructions = md.read_text(encoding="utf-8", errors="replace")
    return {"name": meta.get("name", slug), "slug": slug,
            "description": meta.get("description", ""), "instructions": instructions,
            "enabled": bool(meta.get("enabled", True))}


def get_tool_meta(slug: str) -> dict | None:
    """Return the full tool.json for a tool slug (knowledge + install + usage)."""
    base = get_config().tools_dir
    child = base / slug
    if not child.is_dir():
        return None
    meta = _read_json(child / "tool.json")
    if not meta:
        return None
    meta.setdefault("slug", slug)
    return meta


def list_tools() -> list[dict]:
    base = get_config().tools_dir
    out = []
    if not base.is_dir():
        return out
    for child in sorted(p for p in base.iterdir() if p.is_dir()):
        if child.name == "mforce":
            out.append({
                "name": "MForce Enhanced Framework",
                "slug": "mforce",
                "type": "mforce",
                "description": "Bundled flagship penetration-testing framework (the engine).",
                "builtin": True,
                "path": str(child),
            })
            continue
        meta = _read_json(child / "tool.json")
        if not meta:
            continue
        out.append({
            "name": meta.get("name", child.name),
            "slug": child.name,
            "type": meta.get("type", "command"),
            "description": meta.get("description", ""),
            "command": meta.get("command") or meta.get("binary") or "",
            "builtin": False,
            "path": str(child),
        })
    return out
