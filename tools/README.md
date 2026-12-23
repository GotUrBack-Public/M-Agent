# Tools

This directory holds the toolkit M-Agent ships with.

- **`mforce/`** — the bundled MForce Enhanced Framework, the flagship engine the
  agent drives through its authorization gate. See `../docs/MFORCE_USAGE.md`.
- **`<tool>/tool.json`** — a usage knowledge file for a popular open-source
  security tool (the Kali flagships: nmap, metasploit, nuclei, sqlmap, hydra,
  hashcat, …). Each file describes, concisely: what the tool is, how to install
  it per platform, how to check it is present, and concrete command recipes
  (task → command). These feed both the local LLM (so it knows exactly how to use
  each tool) and you (as a reference).

## How the tools get installed

Binaries are **not** committed here — they are large, platform-specific, and
some have redistribution limits. Instead the **provisioner** installs the real
tools from their official sources on your system at setup time (and on Windows,
inside WSL). Run it from the dashboard (Skills & Tools → Toolkit) or via the
installer. Every install goes through the confirm-gated privileged flow.

## `tool.json` schema

```json
{
  "slug": "nmap",
  "name": "Nmap",
  "type": "command",
  "binary": "nmap",
  "category": "network",
  "license": "NPSL (GPLv2-based)",
  "homepage": "https://nmap.org",
  "description": "one line",
  "authorized_use_only": true,
  "install": { "debian": "...", "fedora": "...", "arch": "...", "macos": "...", "windows": "..." },
  "check": "nmap --version",
  "usage": [ { "task": "...", "command": "..." } ],
  "tips": ["..."],
  "notes": ""
}
```

## Authorized use only

Every tool here is for assessments you are **authorized** to run. Dual-use tools
(sqlmap, hydra, metasploit, hashcat, aircrack-ng, …) are documented with standard,
authorized usage and placeholder targets only. Phishing / credential-harvesting
kits are intentionally **not** included.
