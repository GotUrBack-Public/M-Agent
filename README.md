# M-Agent

A local, **Ollama-powered cybersecurity agent** built on top of the
[MForce Enhanced Framework](https://github.com/GotUrBack-Public/MForce-Enhanced-Framework).

M-Agent is a control layer for **authorized** security assessments. It drives
MForce's read-only catalog and its authorization-gated console, feeds module
output to a **local LLM** (via Ollama) for structured analysis, and records
findings with a **risk index** and **category** in a local store — all behind a
local web dashboard.

> ⚠️ **Authorized use only.** M-Agent runs MForce, which only acts against
> systems you own or are explicitly authorized to test. M-Agent never bypasses
> MForce's scope checks, signed-authorization requirement or audit trail.

## What it does

- **Local LLM** — connects to your local Ollama server (`localhost:11434`); no
  prompts or results leave your machine unless you explicitly enable internet tools.
- **MForce as the engine** — a copy of MForce is bundled in `tools/mforce/`. The
  agent discovers modules (`catalog`) and runs them through MForce's console and
  authorization gate.
- **Findings with a risk index** — module output is analysed into structured
  findings: severity (info→critical), a 0–10 risk index, a category, description,
  recommendation and evidence; stored and grouped in the dashboard.
- **Tools & Skills, drag-and-drop** — drop files/folders into the dashboard to add
  MForce plugins (validated by `doctor`) or agent skills. Optional install from a URL,
  staged in quarantine and installed only after you approve.
- **Controlled internet & privileged mode** — explicit, logged web tools for the
  agent, and a scoped "administrator" mode for dependency installs — each with
  confirmation and an audit entry. No silent remote-code execution, no blanket root.

## Quickstart

### Linux / macOS
```bash
./install.sh --ollama --model llama3.1:8b   # venv + deps + MForce; optional Ollama + model
source .venv/bin/activate
python -m m_agent                            # opens http://127.0.0.1:8077/
```

### Windows 11
```powershell
.\install.ps1 -SetupWsl -Ollama             # venv + deps; checks/enables WSL; optional Ollama
.\.venv\Scripts\Activate.ps1
python -m m_agent
```
The security toolkit (nmap, metasploit, …) runs inside **WSL** on Windows; the
installer sets WSL up.

### Docker (Ollama + M-Agent together)
```bash
docker compose up -d
docker compose exec ollama ollama pull llama3.1:8b
# open http://127.0.0.1:8077/
```

### Installing the toolkit
Open the dashboard → **Skills & Tools → Toolkit**, enable **administrator mode**
in Settings, select the tools and confirm. Each install command is shown before it
runs and recorded in the audit log.

## Development
```bash
pip install -r requirements-dev.txt
pytest -q
```

See `docs/ARCHITECTURE.md` for the design and `docs/MFORCE_USAGE.md` for how the
engine is driven.

## Scope of the toolkit

M-Agent bundles usage knowledge for the popular open-source offensive/defensive
tools (the Kali flagships) and provisions them from official sources. It does **not**
include phishing or adversary-in-the-middle credential-harvesting kits — those build
a real credential/session-theft capability against third parties, which is out of
scope for this project regardless of framing.

## License

MIT — see [LICENSE](LICENSE).
