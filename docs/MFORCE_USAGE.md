# Driving MForce from M-Agent

MForce is the engine. M-Agent never reimplements it — it calls two interfaces.

## 1. Discovery (read-only, JSON)

Run from the MForce root (`tools/mforce`):

```bash
python3 -m src.mforce catalog --json            # all modules
python3 -m src.mforce catalog --json --enabled-only --category network
python3 -m src.mforce describe tcp401 --json    # one module (options, risk, permission)
python3 -m src.mforce doctor --json             # integrity check
python3 -m src.mforce stats --json
```

A module record looks like:

```json
{ "id": "tcp401", "name": "TCP Port Scanner", "category": "offensive",
  "permission": "authorized-network", "risk": "medium",
  "requires_authorization": true, "options": [ { "name": "TARGET", "required": true } ] }
```

Permissions decide the gate:
- `local` / `maintenance` → always allowed (no target).
- `passive-network` → needs an active engagement with the target **in scope**.
- `authorized-network` or `requires_authorization: true` → additionally needs a
  **signed authorization** recorded on the engagement.

## 2. Execution (through the authorization gate, with audit)

Everything stateful goes through the console. M-Agent runs it non-interactively
with repeated `-x` commands in one invocation:

```bash
python3 -m src.mforce console --operator m-agent \
  -x 'workspace new "Acme external" "Acme Corp"' \
  -x 'workspace scope add 203.0.113.0/24' \
  -x 'workspace authorize "CISO" ROE-2026-01' \
  -x 'use tcp401' \
  -x 'set TARGET 203.0.113.10' \
  -x 'run'
```

Console verbs M-Agent uses: `workspace new|use|scope add|authorize|info`,
`use <id>`, `set <OPT> <value>`, `run`, `findings`, `report <fmt>`, `audit`.

The gate prints its decision as a line beginning `authorized:` or `refused:`,
then the module output, then `exited with status N`. M-Agent parses exactly that
(see `m_agent/mforce_bridge.py`).

## 3. What M-Agent adds

MForce modules print human-readable output. M-Agent:
1. captures that output,
2. asks the local LLM (or a heuristic fallback) to turn it into structured
   findings — severity, **risk index (0–10)**, **category**, description,
   recommendation, evidence,
3. stores them (SQLite) and shows them grouped in the dashboard, and
4. can also run the whole thing autonomously (see `m_agent/agent/orchestrator.py`).

All MForce runtime state (engagements, audit trail) is redirected into
`data/mforce-home/` via the `MFORCE_HOME` environment variable, so one auditable
store backs both tools.
