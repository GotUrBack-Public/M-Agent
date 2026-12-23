"""Render an engagement's findings as Markdown, JSON or a standalone HTML report.

Reports are built from M-Agent's own store (the LLM-analysed findings with their
risk index and category), grouped most-severe first.
"""
from __future__ import annotations

import html
import json

from . import risk
from .store import Store

_SEV_ORDER = list(reversed(risk.SEVERITIES))  # critical..info


def _grouped(findings: list[dict]) -> dict:
    groups = {s: [] for s in _SEV_ORDER}
    for f in findings:
        groups.setdefault(f.get("severity", "info"), []).append(f)
    return groups


def render(store: Store, engagement_id: str, fmt: str = "markdown") -> str:
    eng = store.get_engagement(engagement_id) or {"id": engagement_id, "name": engagement_id,
                                                   "client": "", "scope": [], "authorized": False}
    findings = store.list_findings(engagement_id)
    if fmt == "json":
        return json.dumps({"engagement": eng, "findings": findings,
                           "severity_counts": store.severity_counts(engagement_id),
                           "category_counts": store.category_counts(engagement_id)}, indent=2)
    if fmt in ("markdown", "md"):
        return _markdown(eng, findings, store)
    if fmt == "html":
        return _html(eng, findings, store)
    raise ValueError(f"unknown report format {fmt!r}")


def _markdown(eng: dict, findings: list[dict], store: Store) -> str:
    counts = store.severity_counts(eng["id"])
    lines = [f"# Security Assessment Report — {eng.get('name', eng['id'])}", ""]
    if eng.get("client"):
        lines.append(f"**Client:** {eng['client']}  ")
    lines.append(f"**Engagement:** `{eng['id']}`  ")
    lines.append(f"**Authorized:** {'yes' if eng.get('authorized') else 'no'}  ")
    lines.append(f"**Scope:** {', '.join(eng.get('scope', [])) or '(empty)'}")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append("| Severity | Count |")
    lines.append("|---|---|")
    for s in _SEV_ORDER:
        lines.append(f"| {s.capitalize()} | {counts.get(s, 0)} |")
    lines.append("")
    lines.append("## Findings")
    lines.append("")
    if not findings:
        lines.append("_No findings recorded._")
        return "\n".join(lines)
    for f in findings:
        lines.append(f"### [{f['severity'].upper()}] {f['title']}  —  risk {f['risk_index']}/10")
        lines.append("")
        lines.append(f"- **Category:** {f['category']}")
        lines.append(f"- **Target:** {f.get('target') or '-'}  ")
        lines.append(f"- **Module:** {f.get('module') or '-'}  ")
        lines.append(f"- **Status:** {f.get('status')}  ·  **Confidence:** {f.get('confidence')}")
        lines.append("")
        if f.get("description"):
            lines.append(f["description"]); lines.append("")
        if f.get("recommendation"):
            lines.append(f"**Recommendation:** {f['recommendation']}"); lines.append("")
        if f.get("evidence"):
            lines.append("```\n" + f["evidence"].strip() + "\n```"); lines.append("")
    return "\n".join(lines)


def _html(eng: dict, findings: list[dict], store: Store) -> str:
    counts = store.severity_counts(eng["id"])
    colors = {"critical": "#b00020", "high": "#e65100", "medium": "#f9a825",
              "low": "#2e7d32", "info": "#546e7a"}
    rows = "".join(
        f"<tr><td><span class='sev' style='background:{colors.get(s)}'></span>{s.capitalize()}</td>"
        f"<td>{counts.get(s, 0)}</td></tr>" for s in _SEV_ORDER)
    cards = []
    for f in findings:
        c = colors.get(f["severity"], "#546e7a")
        cards.append(f"""
        <div class="card" style="border-left:6px solid {c}">
          <h3>[{html.escape(f['severity'].upper())}] {html.escape(f['title'])}
            <span class="risk">risk {f['risk_index']}/10</span></h3>
          <p class="meta">Category: {html.escape(f['category'])} · Target: {html.escape(f.get('target') or '-')}
             · Module: {html.escape(f.get('module') or '-')} · Status: {html.escape(f.get('status'))}</p>
          <p>{html.escape(f.get('description') or '')}</p>
          {"<p><b>Recommendation:</b> " + html.escape(f['recommendation']) + "</p>" if f.get('recommendation') else ""}
          {"<pre>" + html.escape(f['evidence']) + "</pre>" if f.get('evidence') else ""}
        </div>""")
    if not cards:
        cards = ["<p><em>No findings recorded.</em></p>"]
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<title>Report — {html.escape(eng.get('name', eng['id']))}</title>
<style>
 body{{font-family:system-ui,Segoe UI,Roboto,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;color:#1a1a1a}}
 h1{{border-bottom:2px solid #eee;padding-bottom:.4rem}}
 table{{border-collapse:collapse;margin:1rem 0}} td{{border:1px solid #ddd;padding:.3rem .8rem}}
 .sev{{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px}}
 .card{{background:#fafafa;border-radius:8px;padding:1rem;margin:1rem 0}}
 .card h3{{margin:.2rem 0}} .risk{{float:right;font-size:.8rem;color:#666}}
 .meta{{color:#666;font-size:.85rem}} pre{{background:#272822;color:#f8f8f2;padding:.8rem;border-radius:6px;overflow:auto}}
</style></head><body>
<h1>Security Assessment Report</h1>
<p><b>{html.escape(eng.get('name', eng['id']))}</b> · Client: {html.escape(eng.get('client') or '-')}
   · Authorized: {'yes' if eng.get('authorized') else 'no'}<br>
   Scope: {html.escape(', '.join(eng.get('scope', [])) or '(empty)')}</p>
<h2>Summary</h2><table><tr><th>Severity</th><th>Count</th></tr>{rows}</table>
<h2>Findings</h2>{''.join(cards)}
<hr><p style="color:#999;font-size:.8rem">Generated by M-Agent · authorized use only</p>
</body></html>"""
