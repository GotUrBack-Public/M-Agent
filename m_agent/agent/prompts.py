"""Prompt templates for the local LLM.

Kept in one place so they are easy to tune per model. All prompts steer the
model toward authorized, defensive framing and strict JSON output.
"""
from __future__ import annotations

SYSTEM = (
    "You are M-Agent, a cybersecurity analysis assistant for AUTHORIZED security "
    "testing only. You operate on top of the MForce Enhanced Framework. You analyse "
    "the output of security modules and turn it into clear, actionable findings for a "
    "professional report. You never invent results that are not supported by the tool "
    "output. You never help bypass authorization, evade detection, or attack systems "
    "outside an authorized scope. You write concise, technical English."
)

# Instruction for turning one module's output into findings.
ANALYSIS_INSTRUCTION = """\
Analyse the security module output below and extract distinct findings.

Module: {module_id} — {module_name}
Category hint: {category}
Target: {target}

Return STRICT JSON with this exact shape and nothing else:
{{
  "findings": [
    {{
      "title": "short title",
      "severity": "info|low|medium|high|critical",
      "category": "one of: network, web, tls, dns, authentication, access-control, injection, information-disclosure, secrets, cryptography, configuration, dependency, osint, availability, other",
      "description": "what was observed and why it matters, grounded in the output",
      "recommendation": "concrete remediation advice",
      "evidence": "the exact lines/values from the output that support this",
      "exposure": "internet|adjacent|local|unknown",
      "impact": "high|medium|low|unknown",
      "confidence": "confirmed|firm|tentative|unknown"
    }}
  ]
}}

Rules:
- Only report what the output actually supports; if nothing noteworthy, return {{"findings": []}}.
- Prefer several specific findings over one vague one.
- "info" severity is appropriate for observations with no direct security impact.
- Keep evidence short (a few lines), quoted from the output.

MODULE OUTPUT:
---
{output}
---
"""

# Planning instruction for the autonomous orchestrator (one step at a time).
ORCHESTRATOR_INSTRUCTION = """\
You are planning the next single action for an authorized assessment.

Goal: {goal}
Engagement: {engagement} (scope: {scope}; authorized: {authorized})
Steps taken so far: {step}/{max_steps}

Available tools (call ONE per step):
{tools}

Recent context:
{context}

Return STRICT JSON only:
{{"thought": "brief reasoning",
  "action": "<tool name or 'finish'>",
  "args": {{ ... tool arguments ... }},
  "done_reason": "only when action is 'finish'"}}

Rules:
- Only run network modules against targets inside the engagement scope.
- If the goal is complete or no useful action remains, use action "finish".
- Never attempt to disable safety checks or act outside scope.
"""
