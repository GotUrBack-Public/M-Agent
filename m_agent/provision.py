"""Toolkit provisioner: install the bundled security tools from official sources.

Reads each tools/<slug>/tool.json for its per-platform install command and a
presence check, reports what is installed vs missing, and installs the missing
ones on the host. On Windows, installs run inside WSL (using the Debian/Ubuntu
command set), which the Windows installer sets up.

Installing is a privileged action: it is proposed (returning the exact command
and a one-time token) and only executed when administrator mode is on and the
token is confirmed. Every install is streamed and audited.
"""
from __future__ import annotations

import asyncio
import os
import platform
import secrets
import shutil
import time

from .config import get_config
from .findings.store import get_store
from .skills import registry
from .state import get_settings

_PENDING: dict[str, dict] = {}
_TTL = 900


class ProvisionError(RuntimeError):
    pass


# -- platform ----------------------------------------------------------
def detect_platform() -> str:
    if os.name == "nt":
        return "windows"
    try:
        data = {}
        with open("/etc/os-release", encoding="utf-8") as fh:
            for line in fh:
                if "=" in line:
                    k, _, v = line.strip().partition("=")
                    data[k] = v.strip('"')
        ident = (data.get("ID", "") + " " + data.get("ID_LIKE", "")).lower()
        if any(x in ident for x in ("debian", "ubuntu", "kali", "mint")):
            return "debian"
        if any(x in ident for x in ("fedora", "rhel", "centos", "rocky")):
            return "fedora"
        if any(x in ident for x in ("arch", "manjaro")):
            return "arch"
    except OSError:
        pass
    if platform.system() == "Darwin":
        return "macos"
    for mgr, key in (("apt-get", "debian"), ("dnf", "fedora"), ("pacman", "arch"), ("brew", "macos")):
        if shutil.which(mgr):
            return key
    return "debian"


def wsl_status() -> dict:
    """On Windows: is WSL available with a distro? Elsewhere: not applicable."""
    if os.name != "nt":
        return {"applicable": False, "available": True}
    wsl = shutil.which("wsl")
    if not wsl:
        return {"applicable": True, "available": False,
                "detail": "WSL is not installed; run install.ps1 (it sets WSL up)."}
    try:
        import subprocess
        out = subprocess.run(["wsl", "-l", "-q"], capture_output=True, text=True, timeout=20)
        distros = [d.strip() for d in out.stdout.replace("\x00", "").splitlines() if d.strip()]
        return {"applicable": True, "available": bool(distros), "distros": distros}
    except Exception as exc:  # noqa: BLE001
        return {"applicable": True, "available": False, "detail": str(exc)}


def _install_platform_key(plat: str) -> str:
    # On Windows the tools run in WSL, which uses the Debian command set.
    return "debian" if plat == "windows" else plat


# -- status ------------------------------------------------------------
def status_all() -> dict:
    plat = detect_platform()
    key = _install_platform_key(plat)
    tools = registry.list_tools()
    full = []
    for t in tools:
        if t["slug"] == "mforce":
            continue
        meta = registry.get_tool_meta(t["slug"])
        if not meta:
            continue
        binary = meta.get("binary", t["slug"])
        installed = bool(shutil.which(binary)) if os.name != "nt" else None  # on win, presence is inside WSL
        full.append({
            "slug": meta["slug"], "name": meta["name"], "category": meta.get("category", ""),
            "binary": binary, "license": meta.get("license", ""),
            "description": meta.get("description", ""),
            "installed": installed,
            "install_command": meta.get("install", {}).get(key, ""),
            "authorized_use_only": meta.get("authorized_use_only", True),
        })
    return {"platform": plat, "install_key": key, "wsl": wsl_status(),
            "privileged_enabled": bool(get_settings().effective("privileged.enabled", False)),
            "tools": full}


# -- install (privileged) ---------------------------------------------
def propose(slugs: list[str]) -> dict:
    plat = detect_platform()
    key = _install_platform_key(plat)
    items = []
    for slug in slugs:
        meta = registry.get_tool_meta(slug)
        if not meta:
            raise ProvisionError(f"unknown tool {slug!r}")
        cmd = meta.get("install", {}).get(key, "")
        if not cmd:
            raise ProvisionError(f"no install command for {slug!r} on {key}")
        items.append({"slug": slug, "name": meta["name"], "command": cmd})
    if not items:
        raise ProvisionError("no tools selected")
    token = secrets.token_urlsafe(16)
    _PENDING[token] = {"items": items, "platform": plat, "created": time.time()}
    return {"token": token, "platform": plat, "items": items,
            "requires_confirmation": True,
            "privileged_enabled": bool(get_settings().effective("privileged.enabled", False)),
            "wsl": wsl_status()}


async def install(token: str, on_event=None) -> dict:
    if not bool(get_settings().effective("privileged.enabled", False)):
        raise ProvisionError("administrator mode is off; enable it in Settings first")
    proposal = _PENDING.pop(token, None)
    if proposal is None:
        raise ProvisionError("unknown or used token")
    if time.time() - proposal["created"] > _TTL:
        raise ProvisionError("token expired; propose again")
    plat = proposal["platform"]
    store = get_store()

    async def emit(ev):
        if on_event:
            await on_event(ev)

    results = []
    for item in proposal["items"]:
        cmd = item["command"]
        argv = ["wsl", "bash", "-lc", cmd] if plat == "windows" else ["bash", "-lc", cmd]
        await emit({"type": "tool_start", "slug": item["slug"], "command": cmd})
        store.add_activity("provision", summary=f"install {item['slug']}", detail={"command": cmd})
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            assert proc.stdout is not None
            async for raw in proc.stdout:
                await emit({"type": "line", "slug": item["slug"],
                            "line": raw.decode("utf-8", "replace").rstrip()})
            await proc.wait()
            rc = proc.returncode
        except Exception as exc:  # noqa: BLE001
            await emit({"type": "tool_error", "slug": item["slug"], "error": str(exc)})
            results.append({"slug": item["slug"], "ok": False, "error": str(exc)})
            continue
        ok = rc == 0
        await emit({"type": "tool_done", "slug": item["slug"], "exit_status": rc, "ok": ok})
        results.append({"slug": item["slug"], "ok": ok, "exit_status": rc})
    store.add_activity("provision", summary=f"toolkit install finished ({sum(r['ok'] for r in results)}/{len(results)})",
                       detail={"results": results})
    return {"results": results}
