"""Risk index and category taxonomy for findings.

Severity bands match MForce (info/low/medium/high/critical). On top of the band
we compute a 0.0-10.0 *risk index* from a few CVSS-like factors so findings sort
and triage consistently. The local LLM proposes severity + factors; this module
turns that into a deterministic number and keeps everything in valid ranges.
"""
from __future__ import annotations

SEVERITIES = ("info", "low", "medium", "high", "critical")
_SEVERITY_RANK = {name: i for i, name in enumerate(SEVERITIES)}

# Anchor score for each band; factors nudge within/near the band.
_BAND_ANCHOR = {"info": 1.0, "low": 3.0, "medium": 5.5, "high": 8.0, "critical": 9.5}

# Finding categories (stable slugs the dashboard groups by).
CATEGORIES = (
    "network",              # open ports, exposed services, segmentation
    "web",                  # web-app/server misconfig and behaviour
    "tls",                  # certificates, protocols, ciphers
    "dns",                  # dns records, zone, resolution issues
    "authentication",       # auth, session, credentials handling
    "access-control",       # authorization / exposure of restricted paths
    "injection",            # xss/sqli/command/etc. (lab-identified)
    "information-disclosure",   # leaks, verbose errors, metadata
    "secrets",              # exposed keys/tokens/credentials
    "cryptography",         # weak crypto, hashing, randomness
    "configuration",        # hardening, headers, flags, defaults
    "dependency",           # outdated/vulnerable components
    "osint",                # externally observable intelligence
    "availability",         # rate-limit / resilience signals
    "other",
)

# Factor multipliers.
_EXPOSURE = {"internet": 1.0, "adjacent": 0.75, "local": 0.5, "unknown": 0.8}
_IMPACT = {"high": 1.0, "medium": 0.7, "low": 0.4, "unknown": 0.6}
_CONFIDENCE = {"confirmed": 1.0, "firm": 0.85, "tentative": 0.65, "unknown": 0.75}


def clamp(x: float, lo: float = 0.0, hi: float = 10.0) -> float:
    return max(lo, min(hi, x))


def severity_rank(severity: str) -> int:
    return _SEVERITY_RANK.get(severity, 0)


def normalize_severity(value: str) -> str:
    value = (value or "").strip().lower()
    aliases = {"informational": "info", "none": "info", "moderate": "medium",
               "severe": "high", "crit": "critical"}
    value = aliases.get(value, value)
    return value if value in _SEVERITY_RANK else "info"


def normalize_category(value: str) -> str:
    value = (value or "").strip().lower().replace("_", "-").replace(" ", "-")
    aliases = {
        "info-disclosure": "information-disclosure",
        "infoleak": "information-disclosure",
        "disclosure": "information-disclosure",
        "authz": "access-control",
        "authorization": "access-control",
        "authn": "authentication",
        "auth": "authentication",
        "crypto": "cryptography",
        "config": "configuration",
        "misconfiguration": "configuration",
        "deps": "dependency",
        "component": "dependency",
        "dos": "availability",
        "rate-limit": "availability",
        "xss": "injection",
        "sqli": "injection",
        "ssl": "tls",
    }
    value = aliases.get(value, value)
    return value if value in CATEGORIES else "other"


def risk_index(severity: str, *, exposure: str = "unknown", impact: str = "unknown",
               confidence: str = "unknown") -> float:
    """Return a 0.0-10.0 risk index from a severity band and CVSS-like factors."""
    severity = normalize_severity(severity)
    anchor = _BAND_ANCHOR[severity]
    e = _EXPOSURE.get((exposure or "unknown").lower(), 0.8)
    im = _IMPACT.get((impact or "unknown").lower(), 0.6)
    c = _CONFIDENCE.get((confidence or "unknown").lower(), 0.75)
    # Weighted nudge of up to ~1.5 points around the band anchor.
    factor = (0.5 * e + 0.35 * im + 0.15 * c)   # 0..1
    adjusted = anchor + (factor - 0.75) * 2.0   # center near the anchor
    return round(clamp(adjusted), 1)


def band_for_index(index: float) -> str:
    if index >= 9.0:
        return "critical"
    if index >= 7.0:
        return "high"
    if index >= 4.0:
        return "medium"
    if index >= 1.0:
        return "low"
    return "info"
