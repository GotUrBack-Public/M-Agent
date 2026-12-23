"""Bridge to the bundled MForce Enhanced Framework.

M-Agent never reimplements MForce and never bypasses its safety model. It only
drives the two blessed interfaces MForce exposes:

* the read-only developer CLI for discovery (``catalog``/``describe``/``doctor``);
* the operator ``console`` for everything stateful (workspaces, scope, signed
  authorization and running a module through the authorization gate).

All MForce runtime state (engagements, audit trail) is redirected into M-Agent's
own data directory via ``MFORCE_HOME`` so a single, auditable store backs both.
Standard library + asyncio only here.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path

from .config import Config, get_config


class MForceError(RuntimeError):
    pass


_CREATED_RE = re.compile(r"created and selected engagement '([^']+)'")


class MForceBridge:
    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or get_config()
        self.root = self.cfg.mforce_root
        self.python = str(self.cfg.get("mforce.python", "python3"))
        self.operator = str(self.cfg.get("mforce.operator", "m-agent"))
        self.state_home = self.cfg.database_path.parent / "mforce-home"

    # -- availability ---------------------------------------------------
    def available(self) -> bool:
        return (self.root / "src" / "mforce" / "cli.py").is_file()

    def _env(self) -> dict:
        env = dict(os.environ)
        self.state_home.mkdir(parents=True, exist_ok=True)
        env["MFORCE_HOME"] = str(self.state_home)
        env.setdefault("NO_COLOR", "1")  # keep parseable, uncoloured output
        return env

    async def _exec(self, args: list[str], timeout: float = 300.0) -> tuple[int, str, str]:
        if not self.available():
            raise MForceError(f"MForce not found at {self.root}")
        argv = [self.python, "-m", "src.mforce", *args]
        proc = await asyncio.create_subprocess_exec(
            *argv, cwd=str(self.root), env=self._env(),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise MForceError(f"MForce command timed out after {timeout}s: {' '.join(args)}")
        return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")

    async def _console(self, commands: list[str], timeout: float = 300.0) -> tuple[int, str, str]:
        args = ["console", "--operator", self.operator]
        for cmd in commands:
            args += ["-x", cmd]
        return await self._exec(args, timeout=timeout)

    # -- discovery (read-only) -----------------------------------------
    async def version(self) -> str:
        _, out, _ = await self._exec(["version"], timeout=30)
        return out.strip()

    async def catalog(self, category: str | None = None, enabled_only: bool = False) -> list[dict]:
        args = ["catalog", "--json"]
        if category:
            args += ["--category", category]
        if enabled_only:
            args.append("--enabled-only")
        rc, out, err = await self._exec(args, timeout=60)
        if rc != 0:
            raise MForceError(err.strip() or "catalog failed")
        return json.loads(out)

    async def describe(self, module_id: str) -> dict:
        rc, out, err = await self._exec(["describe", module_id, "--json"], timeout=60)
        if rc != 0:
            raise MForceError(err.strip() or f"unknown module {module_id}")
        return json.loads(out)

    async def doctor(self, runtime: bool = False) -> dict:
        args = ["doctor", "--json"]
        if runtime:
            args.append("--runtime")
        _, out, _ = await self._exec(args, timeout=120)
        return json.loads(out)

    async def deps(self) -> dict:
        rc, out, err = await self._exec(["deps", "--json"], timeout=60)
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            raise MForceError(err.strip() or "deps failed")

    # -- workspaces / engagements --------------------------------------
    async def list_workspaces(self) -> list[dict]:
        _, out, _ = await self._console(["workspace list"], timeout=60)
        items = []
        for line in out.splitlines():
            line = line.rstrip()
            m = re.match(r"\s*([* ])\s+([a-z0-9][a-z0-9-]*)\s*$", line)
            if m:
                items.append({"id": m.group(2), "active": m.group(1) == "*"})
        return items

    async def create_engagement(self, name: str, client: str = "") -> str:
        cmd = f'workspace new "{name}"' + (f' "{client}"' if client else "")
        rc, out, err = await self._console([cmd], timeout=60)
        m = _CREATED_RE.search(out)
        if m:
            return m.group(1)
        if "already exists" in out or "already exists" in err:
            raise MForceError(f"engagement for {name!r} already exists")
        raise MForceError((err or out).strip() or "could not create engagement")

    async def add_scope(self, eid: str, entry: str) -> str:
        cmd = f'workspace scope add {entry}'
        _, out, _ = await self._console([f'workspace use {eid}', cmd], timeout=60)
        return out.strip()

    async def remove_scope(self, eid: str, entry: str) -> str:
        _, out, _ = await self._console([f'workspace use {eid}',
                                         f'workspace scope remove {entry}'], timeout=60)
        return out.strip()

    async def authorize(self, eid: str, authorized_by: str, reference: str, note: str = "") -> str:
        cmd = f'workspace authorize "{authorized_by}" "{reference}"' + (f' "{note}"' if note else "")
        _, out, _ = await self._console([f'workspace use {eid}', cmd], timeout=60)
        return out.strip()

    async def workspace_info(self, eid: str) -> dict:
        _, out, _ = await self._console([f'workspace use {eid}', 'workspace info'], timeout=60)
        info: dict = {"id": eid, "raw": out}
        for line in out.splitlines():
            if ":" not in line:
                continue
            key, _, value = line.partition(":")
            key = key.strip().lower()
            value = value.strip()
            if key in ("engagement", "client", "operator", "authorized", "scope", "findings"):
                info[key] = value
        return info

    # -- run a module through the gate ---------------------------------
    async def run_module(self, eid: str, module_id: str, options: dict | None = None,
                         timeout: float = 600.0) -> dict:
        """Run *module_id* against the engagement. Returns a structured result.

        options is a mapping like {"TARGET": "203.0.113.10", "ALLOW_PUBLIC": "true"}.
        The authorization gate inside MForce decides allow/deny; we surface it.
        """
        commands = [f'workspace use {eid}', f'use {module_id}']
        for name, value in (options or {}).items():
            commands.append(f'set {name} {value}')
        commands.append("run")
        rc, out, err = await self._console(commands, timeout=timeout)
        return self._parse_run(module_id, out, err)

    @staticmethod
    def _parse_run(module_id: str, out: str, err: str) -> dict:
        lines = out.splitlines()
        allowed = None
        reason = ""
        exit_status = None
        decision_idx = None
        for i, line in enumerate(lines):
            s = line.strip()
            if s.startswith("refused:"):
                allowed = False
                reason = s[len("refused:"):].strip()
                decision_idx = i
            elif s.startswith("authorized:"):
                allowed = True
                reason = s[len("authorized:"):].strip()
                decision_idx = i
            elif s.startswith("exited with status"):
                try:
                    exit_status = int(s.rsplit(None, 1)[-1])
                except ValueError:
                    pass
        # module output = lines after the decision, excluding the status line
        output = ""
        if allowed and decision_idx is not None:
            body = []
            for line in lines[decision_idx + 1:]:
                if line.strip().startswith("exited with status"):
                    break
                body.append(line)
            output = "\n".join(body).strip()
        return {
            "module": module_id,
            "allowed": bool(allowed),
            "reason": reason or (err.strip() if allowed is None else ""),
            "exit_status": exit_status,
            "output": output,
            "raw": out,
            "stderr": err.strip(),
        }


_bridge: MForceBridge | None = None


def get_bridge() -> MForceBridge:
    global _bridge
    if _bridge is None:
        _bridge = MForceBridge()
    return _bridge
