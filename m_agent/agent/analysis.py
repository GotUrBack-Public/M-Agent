"""Turn raw module output into structured, stored findings.

Primary path: ask the local LLM for strict-JSON findings. Fallback path: a small
set of deterministic heuristics so the pipeline still produces useful findings
when no model is available (and so tests do not need a running Ollama).
"""
from __future__ import annotations

import re

from ..findings import risk
from ..findings.store import Store
from ..ollama_client import OllamaClient, OllamaError
from . import prompts

_MAX_OUTPUT_CHARS = 12000


async def analyze_module_output(*, module: dict, target: str, output: str,
                                store: Store, engagement_id: str,
                                ollama: OllamaClient | None) -> list[dict]:
    """Analyse *output* and persist findings; return the stored finding rows."""
    output = (output or "").strip()
    if not output:
        return []
    raw_findings: list[dict] = []
    used = "heuristic"
    if ollama is not None:
        try:
            raw_findings = await _llm_findings(module, target, output, ollama)
            used = "llm"
        except OllamaError:
            raw_findings = []
    if not raw_findings and used != "llm":
        raw_findings = _heuristic_findings(module, target, output)

    stored = []
    for f in raw_findings:
        severity = risk.normalize_severity(f.get("severity", "info"))
        category = risk.normalize_category(f.get("category") or module.get("category", "other"))
        row = store.add_finding(
            engagement_id=engagement_id,
            title=(f.get("title") or "Untitled finding").strip()[:200],
            severity=severity,
            module=module.get("id", ""),
            target=target,
            category=category,
            description=(f.get("description") or "").strip(),
            recommendation=(f.get("recommendation") or "").strip(),
            evidence=(f.get("evidence") or "").strip()[:4000],
            confidence=(f.get("confidence") or "unknown"),
            exposure=(f.get("exposure") or "unknown"),
            impact=(f.get("impact") or "unknown"),
            source=used,
        )
        stored.append(row)
    return stored


async def _llm_findings(module: dict, target: str, output: str,
                        ollama: OllamaClient) -> list[dict]:
    instruction = prompts.ANALYSIS_INSTRUCTION.format(
        module_id=module.get("id", "?"),
        module_name=module.get("name", ""),
        category=module.get("category", "other"),
        target=target or "(local)",
        output=output[:_MAX_OUTPUT_CHARS],
    )
    data = await ollama.chat_json([
        {"role": "system", "content": prompts.SYSTEM},
        {"role": "user", "content": instruction},
    ])
    findings = data.get("findings")
    if not isinstance(findings, list):
        return []
    return [f for f in findings if isinstance(f, dict) and (f.get("title") or f.get("description"))]


# -- deterministic fallbacks -------------------------------------------
_OPEN_PORT_RE = re.compile(r"^\s*OPEN\s+(\S+)\s+(\d+)", re.MULTILINE)


def _heuristic_findings(module: dict, target: str, output: str) -> list[dict]:
    mid = module.get("id", "")
    cat = module.get("category", "other")

    # TCP port scanner: report open ports as a network finding.
    open_ports = [m.group(2) for m in _OPEN_PORT_RE.finditer(output)]
    if open_ports:
        ports = ", ".join(sorted(set(open_ports), key=int))
        return [{
            "title": f"{len(set(open_ports))} open TCP port(s) on {target}",
            "severity": "low" if len(set(open_ports)) <= 3 else "medium",
            "category": "network",
            "description": f"The scan reported these reachable TCP ports: {ports}. "
                           "Each exposed service widens the attack surface and should be "
                           "confirmed as intended and kept patched.",
            "recommendation": "Confirm every exposed service is required; restrict access "
                              "with a firewall/allow-list and keep services updated.",
            "evidence": "\n".join(l for l in output.splitlines() if l.strip().startswith("OPEN"))[:1000],
            "exposure": "internet",
            "impact": "medium",
            "confidence": "confirmed",
        }]

    # Generic: record an informational observation so the run is never silent.
    snippet = "\n".join(output.splitlines()[:8])
    return [{
        "title": f"Output recorded from {module.get('name', mid)}",
        "severity": "info",
        "category": cat,
        "description": "Module completed; no automated heuristic matched. Review the "
                       "evidence and classify manually, or enable the LLM for analysis.",
        "recommendation": "Review the module output and record findings as appropriate.",
        "evidence": snippet[:1000],
        "exposure": "unknown",
        "impact": "unknown",
        "confidence": "tentative",
    }]
