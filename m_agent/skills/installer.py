"""Drag-and-drop and remote installation of skills, tools and MForce plugins.

Flow: every upload or download lands in a per-request quarantine directory, is
inspected to detect what it is, and is validated. Nothing is installed into the
live tree until it is explicitly approved. MForce plugins are additionally
validated by MForce's own `doctor` after placement, and rolled back if it fails.

Security: names are sanitised, zip extraction is protected against path
traversal (zip-slip), and remote installs are gated behind `remote.allow_install`
with host-trust flagging.
"""
from __future__ import annotations

import io
import json
import re
import secrets
import shutil
import zipfile
from pathlib import Path
from urllib.parse import urlparse

import httpx

from ..config import get_config
from ..findings.store import get_store
from ..state import get_settings

# MForce manifest required fields (mirrors catalog loader REQUIRED).
_MF_REQUIRED = {"id", "name", "category", "entry", "enabled", "version",
                "interface", "permission", "description"}
_SLUG_RE = re.compile(r"[^a-zA-Z0-9._-]+")

# token -> staged descriptor
_STAGED: dict[str, dict] = {}


class InstallError(RuntimeError):
    pass


def _safe_slug(name: str, fallback: str = "item") -> str:
    name = _SLUG_RE.sub("-", (name or "").strip()).strip("-._")
    name = name[:64]
    return name or fallback


def _quarantine_base() -> Path:
    base = get_config().quarantine_dir
    base.mkdir(parents=True, exist_ok=True)
    return base


def _within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _safe_extract_zip(data: bytes, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for member in zf.namelist():
            target = dest / member
            if not _within(target, dest):
                raise InstallError(f"unsafe path in archive: {member}")
        zf.extractall(dest)


def _write_files(files: list[tuple[str, bytes]], dest: Path) -> None:
    """Write uploaded (relative_path, bytes) pairs under dest, safely."""
    for rel, data in files:
        rel = rel.replace("\\", "/").lstrip("/")
        parts = [p for p in rel.split("/") if p not in ("", ".", "..")]
        if not parts:
            continue
        target = dest / Path(*parts)
        if not _within(target, dest):
            raise InstallError(f"unsafe upload path: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


# -- detection ---------------------------------------------------------
def _find_first(root: Path, filename: str) -> Path | None:
    if (root / filename).is_file():
        return root / filename
    for p in sorted(root.rglob(filename)):
        if p.is_file():
            return p
    return None


def _detect(root: Path) -> dict:
    """Classify the staged content. Returns {kind, item_root, meta, issues}."""
    issues: list[str] = []

    manifest = _find_first(root, "manifest.json")
    if manifest is not None:
        try:
            meta = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            meta = {}
            issues.append(f"manifest.json unreadable: {exc}")
        if isinstance(meta, dict) and _MF_REQUIRED.issubset(set(meta)):
            missing = _MF_REQUIRED - set(meta)
            if missing:
                issues.append(f"manifest missing: {sorted(missing)}")
            return {"kind": "mforce_plugin", "item_root": manifest.parent,
                    "meta": meta, "issues": issues}

    skill_json = _find_first(root, "skill.json")
    if skill_json is not None:
        try:
            meta = json.loads(skill_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = {}
        return {"kind": "skill", "item_root": skill_json.parent, "meta": meta, "issues": issues}

    skill_md = _find_first(root, "SKILL.md")
    if skill_md is not None:
        return {"kind": "skill", "item_root": skill_md.parent,
                "meta": {"name": skill_md.parent.name}, "issues": issues}

    tool_json = _find_first(root, "tool.json")
    if tool_json is not None:
        try:
            meta = json.loads(tool_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = {}
        return {"kind": "tool", "item_root": tool_json.parent, "meta": meta, "issues": issues}

    issues.append("no manifest.json (MForce plugin), skill.json/SKILL.md (skill) "
                  "or tool.json (tool) found")
    return {"kind": "unknown", "item_root": root, "meta": {}, "issues": issues}


# -- staging -----------------------------------------------------------
def _stage(files: list[tuple[str, bytes]], source: str, origin: str = "") -> dict:
    token = secrets.token_urlsafe(12)
    work = _quarantine_base() / token
    payload = work / "payload"
    payload.mkdir(parents=True, exist_ok=True)

    # A single zip is extracted; otherwise files are written as-is.
    if len(files) == 1 and files[0][0].lower().endswith(".zip"):
        _safe_extract_zip(files[0][1], payload)
    else:
        _write_files(files, payload)

    detected = _detect(payload)
    descriptor = {
        "token": token,
        "source": source,            # "upload" | "remote"
        "origin": origin,
        "kind": detected["kind"],
        "meta": detected["meta"],
        "issues": detected["issues"],
        "item_root": str(detected["item_root"]),
        "work": str(work),
        "file_count": sum(1 for _ in payload.rglob("*") if _.is_file()),
        "installable": detected["kind"] != "unknown",
    }
    _STAGED[token] = descriptor
    get_store().add_activity("stage", summary=f"staged {detected['kind']} from {source}",
                             detail={"origin": origin, "kind": detected["kind"],
                                     "issues": detected["issues"]})
    return _public(descriptor)


def stage_upload(files: list[tuple[str, bytes]]) -> dict:
    if not files:
        raise InstallError("no files uploaded")
    return _stage(files, source="upload")


async def stage_remote(url: str) -> dict:
    if not bool(get_settings().effective("remote.allow_install", False)):
        raise InstallError("remote install is disabled; enable it in Settings first")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise InstallError("only http(s) URLs are allowed")
    trusted = parsed.netloc.lower() in set(get_config().get("remote.trusted_hosts", []) or [])
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True,
                                 headers={"User-Agent": "M-Agent/0.1"}) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.content
    name = Path(parsed.path).name or "download.bin"
    if name.lower().endswith(".zip") or resp.headers.get("content-type", "").startswith("application/zip"):
        files = [(name if name.lower().endswith(".zip") else name + ".zip", data)]
    else:
        files = [(name, data)]
    descriptor = _stage(files, source="remote", origin=url)
    descriptor["trusted_origin"] = trusted
    _STAGED[descriptor["token"]]["trusted_origin"] = trusted
    return descriptor


# -- approve / reject --------------------------------------------------
def list_pending() -> list[dict]:
    return [_public(d) for d in _STAGED.values()]


def reject(token: str) -> dict:
    descriptor = _STAGED.pop(token, None)
    if descriptor is None:
        raise InstallError("unknown staging token")
    shutil.rmtree(descriptor["work"], ignore_errors=True)
    get_store().add_activity("reject", summary=f"rejected staged {descriptor['kind']}")
    return {"token": token, "rejected": True}


def approve(token: str, *, name: str | None = None) -> dict:
    descriptor = _STAGED.get(token)
    if descriptor is None:
        raise InstallError("unknown staging token")
    if descriptor["kind"] == "unknown":
        raise InstallError("content type could not be detected; cannot install")
    item_root = Path(descriptor["item_root"])
    kind = descriptor["kind"]
    try:
        if kind == "mforce_plugin":
            result = _install_mforce_plugin(item_root, descriptor["meta"])
        elif kind == "skill":
            result = _install_dir(item_root, get_config().skills_dir,
                                  name or descriptor["meta"].get("name") or item_root.name)
            result["kind"] = "skill"
        else:  # tool
            result = _install_dir(item_root, get_config().tools_dir,
                                  name or descriptor["meta"].get("name") or item_root.name)
            result["kind"] = "tool"
    finally:
        pass
    shutil.rmtree(descriptor["work"], ignore_errors=True)
    _STAGED.pop(token, None)
    get_store().add_activity("install", summary=f"installed {kind}: {result.get('installed_as','')}",
                             detail=result)
    return result


def _install_dir(item_root: Path, base: Path, name: str) -> dict:
    slug = _safe_slug(name, fallback="item")
    dest = base / slug
    if not _within(dest, base):
        raise InstallError("refusing to install outside the target directory")
    base.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(item_root, dest)
    return {"installed": True, "installed_as": slug, "path": str(dest)}


def _install_mforce_plugin(item_root: Path, meta: dict) -> dict:
    cfg = get_config()
    mforce_root = cfg.mforce_root
    category = _safe_slug(str(meta.get("category", "")), fallback="")
    mid = _safe_slug(str(meta.get("id", "")), fallback="")
    entry = str(meta.get("entry", ""))
    if not category or not mid:
        raise InstallError("MForce plugin manifest needs a valid id and category")
    plugins_dir = mforce_root / "src" / "plugins" / category / mid
    functions_dir = mforce_root / "src" / "functions"
    if not _within(plugins_dir, mforce_root) or not _within(functions_dir, mforce_root):
        raise InstallError("refusing to write outside the MForce tree")

    # Record what we create so we can roll back on doctor failure.
    created: list[Path] = []
    try:
        plugins_dir.mkdir(parents=True, exist_ok=True)
        created.append(plugins_dir)
        (plugins_dir / "manifest.json").write_text(
            json.dumps(meta, indent=2), encoding="utf-8")
        # Copy any bundled entry script(s) into src/functions/.
        entry_src = item_root / entry
        entry_dst = None
        if entry and entry_src.is_file():
            functions_dir.mkdir(parents=True, exist_ok=True)
            entry_dst = functions_dir / Path(entry).name
            shutil.copy2(entry_src, entry_dst)
            created.append(entry_dst)

        # Validate the whole framework with MForce's own doctor.
        ok, report = _run_doctor(mforce_root, cfg)
        if not ok:
            raise InstallError(f"MForce doctor rejected the plugin: {report}")
        return {"installed": True, "kind": "mforce_plugin", "id": mid,
                "category": category, "path": str(plugins_dir),
                "entry_installed": bool(entry_dst), "doctor_ok": True}
    except Exception:
        # roll back anything we created
        for p in reversed(created):
            if p.is_file():
                p.unlink(missing_ok=True)
            elif p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
        raise


def _run_doctor(mforce_root: Path, cfg) -> tuple[bool, str]:
    import subprocess
    try:
        proc = subprocess.run(
            [str(cfg.get("mforce.python", "python3")), "-m", "src.mforce", "doctor", "--json"],
            cwd=str(mforce_root), capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"doctor could not run: {exc}"
    try:
        data = json.loads(proc.stdout)
        return bool(data.get("ok")), json.dumps(data.get("errors", data))[:1500]
    except json.JSONDecodeError:
        return proc.returncode == 0, (proc.stdout or proc.stderr)[:1500]


def _public(descriptor: dict) -> dict:
    """The view safe to send to the dashboard (no absolute internal paths)."""
    d = dict(descriptor)
    d.pop("work", None)
    d.pop("item_root", None)
    return d
