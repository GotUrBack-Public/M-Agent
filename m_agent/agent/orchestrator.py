"""The autonomous agent loop.

Given a goal and an engagement, the local LLM plans one tool call at a time; the
orchestrator executes it, feeds the result back, and repeats up to a hard step
cap. Tools are a small, safe set: discover and run MForce modules (always through
the authorization gate), optionally use the internet tools, and record findings.

Every step is emitted via an `on_event` callback so the dashboard can stream the
agent's reasoning and actions live. The loop never performs privileged actions on
its own — it can only *propose* them for a human to confirm.
"""
from __future__ import annotations

import json
from typing import Awaitable, Callable

from ..findings.store import get_store
from ..mforce_bridge import MForceError, get_bridge
from ..ollama_client import OllamaError, client_from_config
from ..config import get_config
from ..state import get_settings
from . import analysis, prompts, webtools

EventCb = Callable[[dict], Awaitable[None]]

_TOOLS_DOC = """\
- list_modules: list available MForce modules. args: {"category": optional}
- describe_module: details of one module. args: {"id": "tcp401"}
- run_module: run a module through the authorization gate and analyse the output into
  findings. args: {"id": "tcp401", "options": {"TARGET": "203.0.113.10"}}
- web_search: search the web (only if internet is enabled). args: {"query": "..."}
- web_fetch: fetch a URL as text (only if internet is enabled). args: {"url": "https://..."}
- finish: stop. args: {}"""


class Orchestrator:
    def __init__(self, cfg=None):
        self.cfg = cfg or get_config()
        self.bridge = get_bridge()
        self.store = get_store()
        self.settings = get_settings()

    def _ollama(self):
        client = client_from_config(self.cfg)
        model = self.settings.effective("ollama.model", client.model)
        base = self.settings.effective("ollama.base_url", client.base_url)
        client.model = model
        client.base_url = base.rstrip("/")
        return client

    async def run(self, goal: str, engagement_id: str, on_event: EventCb | None = None,
                  max_steps: int | None = None) -> dict:
        async def emit(ev: dict):
            if on_event:
                await on_event(ev)

        max_steps = int(max_steps or self.settings.effective("agent.max_steps", 12))
        internet = bool(self.settings.effective("agent.internet_enabled", False))
        eng = self.store.get_engagement(engagement_id)
        if eng is None:
            raise MForceError(f"unknown engagement {engagement_id!r}")

        ollama = self._ollama()
        context: list[str] = []
        transcript: list[dict] = []
        await emit({"type": "start", "goal": goal, "engagement": engagement_id,
                    "max_steps": max_steps, "internet": internet})
        self.store.add_activity("agent_start", summary=goal, engagement_id=engagement_id)

        for step in range(1, max_steps + 1):
            instruction = prompts.ORCHESTRATOR_INSTRUCTION.format(
                goal=goal, engagement=eng["name"], scope=", ".join(eng["scope"]) or "(empty)",
                authorized=eng["authorized"], step=step, max_steps=max_steps,
                tools=_TOOLS_DOC, context="\n".join(context[-12:]) or "(nothing yet)")
            try:
                plan = await ollama.chat_json([
                    {"role": "system", "content": prompts.SYSTEM},
                    {"role": "user", "content": instruction},
                ])
            except OllamaError as exc:
                await emit({"type": "error", "step": step, "error": f"LLM error: {exc}"})
                return self._finish(goal, engagement_id, transcript,
                                    f"stopped: the local model is unavailable ({exc})")

            action = str(plan.get("action", "")).strip()
            args = plan.get("args") if isinstance(plan.get("args"), dict) else {}
            thought = str(plan.get("thought", ""))
            await emit({"type": "thought", "step": step, "thought": thought,
                        "action": action, "args": args})
            transcript.append({"step": step, "thought": thought, "action": action, "args": args})

            if action == "finish" or not action:
                reason = plan.get("done_reason") or "agent reported the goal complete"
                return self._finish(goal, engagement_id, transcript, reason)

            try:
                result = await self._dispatch(action, args, engagement_id, internet, ollama)
            except (MForceError, webtools.InternetDisabled) as exc:
                result = {"ok": False, "error": str(exc)}
            except Exception as exc:  # noqa: BLE001 - keep the loop alive, surface it
                result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

            await emit({"type": "observation", "step": step, "action": action, "result": result})
            transcript[-1]["result"] = result
            context.append(f"[step {step}] action={action} args={json.dumps(args)[:200]} "
                           f"-> {json.dumps(result)[:500]}")

        return self._finish(goal, engagement_id, transcript, "reached the step limit")

    async def _dispatch(self, action: str, args: dict, engagement_id: str,
                        internet: bool, ollama) -> dict:
        if action == "list_modules":
            mods = await self.bridge.catalog(category=args.get("category"), enabled_only=True)
            return {"ok": True, "modules": [{"id": m["id"], "name": m["name"],
                    "category": m["category"], "risk": m.get("risk"),
                    "permission": m["permission"]} for m in mods]}

        if action == "describe_module":
            mod = await self.bridge.describe(str(args.get("id", "")))
            return {"ok": True, "module": mod}

        if action == "run_module":
            mid = str(args.get("id", ""))
            options = args.get("options") if isinstance(args.get("options"), dict) else {}
            module = await self.bridge.describe(mid)
            run = await self.bridge.run_module(engagement_id, mid, options)
            if not run["allowed"]:
                return {"ok": False, "refused": True, "reason": run["reason"]}
            findings = await analysis.analyze_module_output(
                module=module, target=str(options.get("TARGET", "")), output=run["output"],
                store=self.store, engagement_id=engagement_id, ollama=ollama)
            return {"ok": True, "exit_status": run["exit_status"],
                    "findings_added": len(findings),
                    "findings": [{"title": f["title"], "severity": f["severity"],
                                  "risk_index": f["risk_index"], "category": f["category"]}
                                 for f in findings],
                    "output_preview": run["output"][:800]}

        if action == "web_search":
            if not internet:
                return {"ok": False, "error": "internet is disabled"}
            return await webtools.web_search(str(args.get("query", "")),
                                             engagement_id=engagement_id)

        if action == "web_fetch":
            if not internet:
                return {"ok": False, "error": "internet is disabled"}
            return await webtools.web_fetch(str(args.get("url", "")),
                                            engagement_id=engagement_id)

        return {"ok": False, "error": f"unknown action {action!r}"}

    def _finish(self, goal: str, engagement_id: str, transcript: list[dict],
                reason: str) -> dict:
        counts = self.store.severity_counts(engagement_id)
        self.store.add_activity("agent_finish", summary=reason, engagement_id=engagement_id,
                                detail={"steps": len(transcript)})
        return {"goal": goal, "engagement": engagement_id, "reason": reason,
                "steps": len(transcript), "transcript": transcript, "severity_counts": counts}
