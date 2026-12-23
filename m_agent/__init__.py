"""M-Agent — a local, Ollama-powered cybersecurity agent built on the
MForce Enhanced Framework.

M-Agent is a control layer around MForce for *authorized* security assessments:
it drives MForce's read-only catalog and its authorization-gated console, feeds
module output to a local LLM for structured analysis, and records findings with
a risk index and category in a local store, all behind a local web dashboard.

It never bypasses MForce's safety checks (scope, signed authorization, audit).
"""

__version__ = "0.1.0"
