# M-Agent architecture

M-Agent is a local control layer that turns the **MForce Enhanced Framework** into
an LLM-assisted assistant for **authorized** security assessments.

```
                     ┌──────────────────────── Browser (localhost) ───────────────────────┐
                     │  Dashboard: Overview · Modules · Findings · Agent · Skills&Tools ·    │
                     │  Settings      (web/, vanilla JS, no build step)                      │
                     └───────────────▲───────────────────────────────┬──────────────────────┘
                                     │ REST + WebSocket               │
                     ┌───────────────┴───────────────────────────────▼──────────────────────┐
                     │                         FastAPI (m_agent/server.py, api/routes.py)      │
                     ├───────────────┬───────────────┬───────────────┬───────────────┬────────┤
                     │ ollama_client │ mforce_bridge │ agent/*        │ findings/*    │ skills/│
                     │ (local LLM)   │ (subprocess)  │ orchestrator,  │ store(SQLite),│ registry│
                     │               │               │ analysis,      │ risk, report  │ +install│
                     │               │               │ webtools,      │               │ provision│
                     │               │               │ privileged     │               │        │
                     └───────┬───────┴───────┬───────┴───────────────┴───────────────┴────────┘
                             │               │
                     ┌───────▼──────┐  ┌─────▼───────────────────────────┐
                     │ Ollama        │  │ tools/mforce  (the engine)      │
                     │ localhost     │  │  python3 -m src.mforce          │
                     │ :11434        │  │  catalog/describe · console gate│
                     └───────────────┘  └─────────────────────────────────┘
```

## Core flow

1. **Engagement** — created via the MForce console (gate-backed): scope + signed
   authorization live in MForce; M-Agent mirrors the id/scope/auth into its store.
2. **Run** — a module runs through MForce's authorization gate
   (`m_agent/mforce_bridge.py`). Local modules always run; network modules need the
   target in scope; active ones need signed authorization. M-Agent never relaxes this.
3. **Analyse** — module stdout is sent to the local LLM (`agent/analysis.py`) which
   returns structured findings; a deterministic heuristic is the fallback.
4. **Record** — findings are stored with a **risk index (0–10)** and **category**
   (`findings/risk.py`, `findings/store.py`) and grouped in the dashboard; reports
   render to Markdown/HTML/JSON.
5. **Autonomy** — `agent/orchestrator.py` lets the LLM plan and run modules in a
   bounded loop, streamed to the UI over a WebSocket.

## Extensibility

- **Skills** — folders under `skills/` (`skill.json` / `SKILL.md`).
- **Tools** — folders under `tools/` with `tool.json` usage knowledge; MForce plugins
  (`manifest.json`) install into the MForce tree and are validated by `doctor`.
- **Drag-and-drop / remote install** — everything is staged in quarantine, detected,
  validated and only installed after explicit approval (`skills/installer.py`).
- **Toolkit provisioner** — installs the real OSS tools (nmap, metasploit, …) from
  official sources, gated behind confirm + administrator mode (`provision.py`); on
  Windows, inside WSL.

## Safety model (by design, not optional)

- MForce's **scope + signed-authorization gate** is the single execution choke point.
- **Administrator mode** permits only a fixed, named set of elevated actions
  (dependency/tool installs), each confirmed and audited — never blanket root, never
  arbitrary commands from the autonomous loop.
- **Internet tools** (`web_search`/`web_fetch`) are explicit, logged, and off by default.
- **Remote installs** are staged and require approval; hosts are trust-flagged.
- **Audit log** records runs, installs, privileged actions and web calls.
- **Not included:** phishing / adversary-in-the-middle credential-harvesting kits.

## Roadmap

- Richer analysis prompts per module family; de-duplication of findings.
- Per-tool adapters so the agent can run selected external tools (through the gate).
- Export to common report formats; finding evidence attachments.
- Optional authentication on the dashboard for shared hosts.
