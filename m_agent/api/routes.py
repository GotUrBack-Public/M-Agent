"""REST + WebSocket endpoints backing the dashboard.

Everything the UI does goes through here: status/settings, Ollama, MForce module
discovery, engagements (mirrored from MForce's gate-backed workspaces), running
modules, findings + reports, the activity log, skills/tools install, privileged
ops, and the streaming agent.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import PlainTextResponse, HTMLResponse
from pydantic import BaseModel

from ..config import get_config
from ..state import get_settings
from ..ollama_client import client_from_config
from ..mforce_bridge import MForceError, get_bridge
from ..findings import report as report_mod
from ..findings.store import get_store
from ..skills import registry, installer
from ..agent import analysis, privileged
from ..agent.orchestrator import Orchestrator
from ..ollama_client import OllamaError
from .. import provision

router = APIRouter()


def _ollama():
    cfg = get_config()
    client = client_from_config(cfg)
    s = get_settings()
    client.model = s.effective("ollama.model", client.model)
    client.base_url = str(s.effective("ollama.base_url", client.base_url)).rstrip("/")
    return client


# -- status / settings -------------------------------------------------
@router.get("/status")
async def status():
    bridge = get_bridge()
    mforce_ok = bridge.available()
    mforce_version = None
    if mforce_ok:
        try:
            mforce_version = await bridge.version()
        except MForceError:
            mforce_ok = False
    return {
        "ollama": await _ollama().health(),
        "mforce": {"available": mforce_ok, "version": mforce_version, "root": str(bridge.root)},
        "settings": get_settings().snapshot(),
    }


class SettingsBody(BaseModel):
    values: dict[str, Any]


@router.get("/settings")
async def get_settings_ep():
    return get_settings().snapshot()


@router.post("/settings")
async def set_settings_ep(body: SettingsBody):
    rejected = get_settings().set_many(body.values)
    get_store().add_activity("settings", summary="settings updated",
                             detail={"keys": list(body.values)})
    return {"settings": get_settings().snapshot(), **(rejected or {})}


# -- ollama ------------------------------------------------------------
@router.get("/ollama/models")
async def ollama_models():
    try:
        return {"models": await _ollama().list_models()}
    except OllamaError as exc:
        raise HTTPException(502, str(exc))


# -- mforce modules ----------------------------------------------------
@router.get("/modules")
async def modules(category: str | None = None, enabled_only: bool = False):
    try:
        return {"modules": await get_bridge().catalog(category, enabled_only)}
    except MForceError as exc:
        raise HTTPException(500, str(exc))


@router.get("/modules/{module_id}")
async def module_detail(module_id: str):
    try:
        return await get_bridge().describe(module_id)
    except MForceError as exc:
        raise HTTPException(404, str(exc))


@router.get("/doctor")
async def doctor(runtime: bool = False):
    try:
        return await get_bridge().doctor(runtime=runtime)
    except MForceError as exc:
        raise HTTPException(500, str(exc))


# -- engagements -------------------------------------------------------
class EngagementBody(BaseModel):
    name: str
    client: str = ""
    scope: list[str] = []
    authorized_by: str = ""
    reference: str = ""
    note: str = ""


async def _sync_engagement(eid: str, name: str = "", client: str = "") -> dict:
    """Read MForce workspace state and mirror it into the M-Agent store."""
    bridge = get_bridge()
    info = await bridge.workspace_info(eid)
    scope_str = info.get("scope", "")
    scope = [] if scope_str in ("", "(empty)") else [s.strip() for s in scope_str.split(",") if s.strip()]
    authorized = info.get("authorized", "no").lower().startswith("yes")
    disp_name = name or info.get("engagement", eid)
    return get_store().upsert_engagement(eid, disp_name, client=client,
                                         scope=scope, authorized=authorized)


@router.get("/engagements")
async def list_engagements():
    return {"engagements": get_store().list_engagements()}


@router.post("/engagements")
async def create_engagement(body: EngagementBody):
    bridge = get_bridge()
    try:
        eid = await bridge.create_engagement(body.name, body.client)
        for entry in body.scope:
            await bridge.add_scope(eid, entry)
        if body.authorized_by and body.reference:
            await bridge.authorize(eid, body.authorized_by, body.reference, body.note)
        eng = await _sync_engagement(eid, name=body.name, client=body.client)
    except MForceError as exc:
        raise HTTPException(400, str(exc))
    get_store().add_activity("engagement", summary=f"created engagement {eid}", engagement_id=eid)
    return eng


@router.get("/engagements/{eid}")
async def get_engagement(eid: str):
    eng = get_store().get_engagement(eid)
    if not eng:
        raise HTTPException(404, "unknown engagement")
    return eng


class ScopeBody(BaseModel):
    entry: str


@router.post("/engagements/{eid}/scope")
async def add_scope(eid: str, body: ScopeBody):
    try:
        await get_bridge().add_scope(eid, body.entry)
        return await _sync_engagement(eid)
    except MForceError as exc:
        raise HTTPException(400, str(exc))


class AuthorizeBody(BaseModel):
    authorized_by: str
    reference: str
    note: str = ""


@router.post("/engagements/{eid}/authorize")
async def authorize(eid: str, body: AuthorizeBody):
    try:
        await get_bridge().authorize(eid, body.authorized_by, body.reference, body.note)
        return await _sync_engagement(eid)
    except MForceError as exc:
        raise HTTPException(400, str(exc))


class RunBody(BaseModel):
    module_id: str
    options: dict[str, Any] = {}
    analyze: bool = True


@router.post("/engagements/{eid}/run")
async def run_module(eid: str, body: RunBody):
    bridge = get_bridge()
    store = get_store()
    try:
        module = await bridge.describe(body.module_id)
        options = {str(k): str(v) for k, v in body.options.items()}
        run = await bridge.run_module(eid, body.module_id, options)
    except MForceError as exc:
        raise HTTPException(400, str(exc))
    store.add_activity("run", summary=f"ran {body.module_id} ({'allowed' if run['allowed'] else 'refused'})",
                       engagement_id=eid,
                       detail={"module": body.module_id, "allowed": run["allowed"],
                               "reason": run["reason"], "exit_status": run["exit_status"]})
    findings = []
    if run["allowed"] and body.analyze and run["output"]:
        findings = await analysis.analyze_module_output(
            module=module, target=str(options.get("TARGET", "")), output=run["output"],
            store=store, engagement_id=eid, ollama=_ollama())
    return {"run": run, "findings": findings}


# -- findings / reports ------------------------------------------------
@router.get("/engagements/{eid}/findings")
async def list_findings(eid: str, category: str | None = None,
                        severity: str | None = None, status: str | None = None):
    store = get_store()
    return {"findings": store.list_findings(eid, category=category, severity=severity, status=status),
            "severity_counts": store.severity_counts(eid),
            "category_counts": store.category_counts(eid)}


class FindingStatusBody(BaseModel):
    status: str


@router.patch("/findings/{fid}")
async def update_finding(fid: str, body: FindingStatusBody):
    row = get_store().update_finding_status(fid, body.status)
    if not row:
        raise HTTPException(404, "unknown finding")
    return row


@router.delete("/findings/{fid}")
async def delete_finding(fid: str):
    get_store().delete_finding(fid)
    return {"deleted": True}


@router.get("/engagements/{eid}/report")
async def get_report(eid: str, format: str = "markdown"):
    store = get_store()
    try:
        text = report_mod.render(store, eid, format)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if format == "html":
        return HTMLResponse(text)
    if format == "json":
        return PlainTextResponse(text, media_type="application/json")
    return PlainTextResponse(text, media_type="text/markdown")


# -- activity ----------------------------------------------------------
@router.get("/activity")
async def activity(engagement_id: str | None = None, limit: int = 100):
    return {"activity": get_store().list_activity(engagement_id, limit)}


# -- skills / tools ----------------------------------------------------
@router.get("/skills")
async def skills():
    return {"skills": registry.list_skills()}


@router.get("/tools")
async def tools():
    return {"tools": registry.list_tools()}


@router.get("/tools/{slug}")
async def tool_detail(slug: str):
    meta = registry.get_tool_meta(slug)
    if not meta:
        raise HTTPException(404, "unknown tool")
    return meta


# -- toolkit provisioner ----------------------------------------------
@router.get("/toolkit")
async def toolkit_status():
    return provision.status_all()


class ToolkitBody(BaseModel):
    slugs: list[str]


@router.post("/toolkit/propose")
async def toolkit_propose(body: ToolkitBody):
    try:
        return provision.propose(body.slugs)
    except provision.ProvisionError as exc:
        raise HTTPException(400, str(exc))


@router.websocket("/ws/toolkit-install")
async def ws_toolkit_install(ws: WebSocket):
    await ws.accept()
    try:
        data = await ws.receive_json()
        token = str(data.get("token", ""))

        async def on_event(ev: dict):
            await ws.send_json(ev)

        result = await provision.install(token, on_event)
        await ws.send_json({"type": "done", "result": result})
    except WebSocketDisconnect:
        return
    except provision.ProvisionError as exc:
        try:
            await ws.send_json({"type": "error", "error": str(exc)})
        except Exception:
            pass
    except Exception as exc:  # noqa: BLE001
        try:
            await ws.send_json({"type": "error", "error": f"{type(exc).__name__}: {exc}"})
        except Exception:
            pass
    finally:
        try:
            await ws.close()
        except Exception:
            pass


@router.post("/install/upload")
async def install_upload(files: list[UploadFile] = File(...),
                         paths: list[str] = Form(default=[])):
    pairs = []
    for i, uf in enumerate(files):
        rel = paths[i] if i < len(paths) else (uf.filename or f"file{i}")
        pairs.append((rel, await uf.read()))
    try:
        return installer.stage_upload(pairs)
    except installer.InstallError as exc:
        raise HTTPException(400, str(exc))


class RemoteBody(BaseModel):
    url: str


@router.post("/install/remote")
async def install_remote(body: RemoteBody):
    try:
        return await installer.stage_remote(body.url)
    except installer.InstallError as exc:
        raise HTTPException(400, str(exc))


@router.get("/install/pending")
async def install_pending():
    return {"pending": installer.list_pending()}


class ApproveBody(BaseModel):
    name: str | None = None


@router.post("/install/{token}/approve")
async def install_approve(token: str, body: ApproveBody):
    try:
        return installer.approve(token, name=body.name)
    except installer.InstallError as exc:
        raise HTTPException(400, str(exc))


@router.post("/install/{token}/reject")
async def install_reject(token: str):
    try:
        return installer.reject(token)
    except installer.InstallError as exc:
        raise HTTPException(400, str(exc))


# -- privileged --------------------------------------------------------
class ProposeBody(BaseModel):
    action: str
    params: dict[str, Any] = {}


@router.post("/privileged/propose")
async def privileged_propose(body: ProposeBody):
    try:
        return privileged.propose(body.action, body.params)
    except privileged.PrivilegedError as exc:
        raise HTTPException(400, str(exc))


class ExecBody(BaseModel):
    token: str


@router.post("/privileged/execute")
async def privileged_execute(body: ExecBody):
    try:
        return await privileged.execute(body.token)
    except privileged.PrivilegedError as exc:
        raise HTTPException(400, str(exc))


# -- quick chat --------------------------------------------------------
class ChatBody(BaseModel):
    messages: list[dict]


@router.post("/chat")
async def chat(body: ChatBody):
    try:
        content = await _ollama().chat(body.messages)
    except OllamaError as exc:
        raise HTTPException(502, str(exc))
    return {"content": content}


# -- websockets --------------------------------------------------------
@router.websocket("/ws/agent")
async def ws_agent(ws: WebSocket):
    await ws.accept()
    try:
        data = await ws.receive_json()
        goal = str(data.get("goal", "")).strip()
        eid = str(data.get("engagement_id", "")).strip()
        if not goal or not eid:
            await ws.send_json({"type": "error", "error": "goal and engagement_id are required"})
            await ws.close()
            return
        orch = Orchestrator()

        async def on_event(ev: dict):
            await ws.send_json(ev)

        result = await orch.run(goal, eid, on_event)
        await ws.send_json({"type": "done", "result": result})
    except WebSocketDisconnect:
        return
    except Exception as exc:  # noqa: BLE001
        try:
            await ws.send_json({"type": "error", "error": f"{type(exc).__name__}: {exc}"})
        except Exception:
            pass
    finally:
        try:
            await ws.close()
        except Exception:
            pass


@router.websocket("/ws/pull")
async def ws_pull(ws: WebSocket):
    await ws.accept()
    try:
        data = await ws.receive_json()
        name = str(data.get("name", "")).strip()
        if not name:
            await ws.send_json({"error": "model name required"})
            await ws.close()
            return
        async for progress in _ollama().pull(name):
            await ws.send_json(progress)
        await ws.send_json({"status": "done"})
    except WebSocketDisconnect:
        return
    except Exception as exc:  # noqa: BLE001
        try:
            await ws.send_json({"error": f"{type(exc).__name__}: {exc}"})
        except Exception:
            pass
    finally:
        try:
            await ws.close()
        except Exception:
            pass
