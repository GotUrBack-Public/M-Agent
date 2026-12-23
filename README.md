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

## Status

Early scaffold. See `docs/ARCHITECTURE.md` for the design and the roadmap.

## License

MIT — see [LICENSE](LICENSE).
