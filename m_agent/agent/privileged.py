"""Scoped privileged ("administrator") operations.

The dashboard's administrator toggle flips `privileged.enabled`. That alone does
nothing: it only *permits* a fixed, named set of elevated actions. Each action is
first *proposed* (returning the exact command and a one-time confirm token), and
only *executed* when privileged mode is on, the action is allow-listed, and the
caller passes the matching token. Every execution is written to the audit log.

This is deliberately NOT blanket root and NOT arbitrary command execution: the
autonomous agent can propose, but a human confirms anything that runs elevated.
"""
from __future__ import annotations

import asyncio
import secrets
import shutil
import time

from ..config import get_config
from ..findings.store import get_store
from ..state import get_settings

# token -> proposal (kept in memory; tokens are single-use and short-lived)
_PENDING: dict[str, dict] = {}
_TOKEN_TTL = 600  # seconds


class PrivilegedError(RuntimeError):
    pass


def _allowed_actions() -> set[str]:
    actions = get_config().get("privileged.allowed_actions", []) or []
    return set(actions)


def _detect_pkg_manager() -> tuple[str, list[str]] | None:
    for mgr, install in (
        ("apt-get", ["apt-get", "install", "-y"]),
        ("dnf", ["dnf", "install", "-y"]),
        ("pacman", ["pacman", "-S", "--noconfirm"]),
        ("brew", ["brew", "install"]),
        ("pkg", ["pkg", "install", "-y"]),
    ):
        if shutil.which(mgr):
            return mgr, install
    return None


def _needs_sudo() -> bool:
    import os
    is_root = hasattr(os, "geteuid") and os.geteuid() == 0
    return not is_root and bool(shutil.which("sudo"))


def propose(action: str, params: dict | None = None) -> dict:
    """Validate an action and return a proposal with the exact command + a token."""
    params = params or {}
    if action not in _allowed_actions():
        raise PrivilegedError(f"action {action!r} is not in the allow-list")

    if action == "install_dependencies":
        cfg = get_config()
        argv = [str(cfg.get("mforce.python", "python3")), "-m", "src.mforce", "deps", "--install"]
        cwd = str(cfg.mforce_root)
        human = "Install MForce's missing system dependencies via the package manager."
    elif action == "install_system_tool":
        name = str(params.get("package", "")).strip()
        if not name or not all(c.isalnum() or c in "-_+.:" for c in name):
            raise PrivilegedError("invalid package name")
        pm = _detect_pkg_manager()
        if not pm:
            raise PrivilegedError("no supported package manager detected")
        argv = (["sudo"] if _needs_sudo() else []) + pm[1] + [name]
        cwd = None
        human = f"Install external tool '{name}' with {pm[0]}."
    else:  # pragma: no cover - guarded above
        raise PrivilegedError(f"unknown action {action!r}")

    token = secrets.token_urlsafe(16)
    _PENDING[token] = {"action": action, "argv": argv, "cwd": cwd,
                       "human": human, "created": time.time(), "params": params}
    return {"action": action, "command": " ".join(argv), "description": human,
            "requires_confirmation": True, "token": token,
            "privileged_enabled": bool(get_settings().effective("privileged.enabled", False))}


def _pop_valid(token: str) -> dict:
    proposal = _PENDING.pop(token, None)
    if proposal is None:
        raise PrivilegedError("unknown or already-used confirmation token")
    if time.time() - proposal["created"] > _TOKEN_TTL:
        raise PrivilegedError("confirmation token expired; propose the action again")
    return proposal


async def execute(token: str) -> dict:
    """Execute a previously proposed action after confirmation."""
    if not bool(get_settings().effective("privileged.enabled", False)):
        raise PrivilegedError("privileged mode is off; enable it in Settings first")
    proposal = _pop_valid(token)
    store = get_store()
    store.add_activity("privileged", summary=f"RUN {proposal['action']}: {proposal['human']}",
                       detail={"command": " ".join(proposal["argv"]) , "action": proposal["action"]})
    proc = await asyncio.create_subprocess_exec(
        *proposal["argv"], cwd=proposal["cwd"],
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=1800)
    except asyncio.TimeoutError:
        proc.kill()
        raise PrivilegedError("privileged command timed out")
    output = out.decode("utf-8", "replace")
    result = {"action": proposal["action"], "exit_status": proc.returncode,
              "output": output[-8000:], "command": " ".join(proposal["argv"])}
    store.add_activity("privileged",
                       summary=f"DONE {proposal['action']} (exit {proc.returncode})",
                       detail={"exit_status": proc.returncode})
    return result
