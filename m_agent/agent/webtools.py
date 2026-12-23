"""Explicit, logged internet tools for the agent.

The local LLM never reaches the network itself; only these two functions do, and
only when `agent.internet_enabled` is on. Every call is written to the activity
log so there is always a record of what left the machine. Intended for defensive
research — CVE/advisory lookups, vendor docs — not for interacting with targets.
"""
from __future__ import annotations

import html
import re
from urllib.parse import quote_plus, urlparse

import httpx

from ..findings.store import get_store
from ..state import get_settings

_UA = "M-Agent/0.1 (+local security research assistant)"
_MAX_CHARS = 8000


class InternetDisabled(RuntimeError):
    pass


def _require_internet():
    if not bool(get_settings().effective("agent.internet_enabled", False)):
        raise InternetDisabled(
            "internet access is disabled; enable it in Settings to let the agent use the web")


def _strip_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


async def web_fetch(url: str, *, engagement_id: str = "") -> dict:
    """Fetch a URL and return readable text (truncated). Logged."""
    _require_internet()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return {"ok": False, "error": "only http(s) URLs are allowed", "url": url}
    store = get_store()
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True,
                                     headers={"User-Agent": _UA}) as client:
            resp = await client.get(url)
        ctype = resp.headers.get("content-type", "")
        body = resp.text
        text = _strip_html(body) if "html" in ctype else body
        text = text[:_MAX_CHARS]
        store.add_activity("web_fetch", summary=f"GET {url} ({resp.status_code})",
                           engagement_id=engagement_id,
                           detail={"url": url, "status": resp.status_code, "bytes": len(body)})
        return {"ok": True, "url": url, "status": resp.status_code,
                "content_type": ctype, "text": text}
    except httpx.HTTPError as exc:
        store.add_activity("web_fetch", summary=f"GET {url} FAILED",
                           engagement_id=engagement_id, detail={"url": url, "error": str(exc)})
        return {"ok": False, "error": str(exc), "url": url}


async def web_search(query: str, *, limit: int = 6, engagement_id: str = "") -> dict:
    """Search the web via DuckDuckGo's keyless HTML endpoint. Logged."""
    _require_internet()
    store = get_store()
    url = "https://html.duckduckgo.com/html/"
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True,
                                     headers={"User-Agent": _UA}) as client:
            resp = await client.post(url, data={"q": query})
        results = _parse_ddg(resp.text, limit)
        store.add_activity("web_search", summary=f"search: {query} ({len(results)} hits)",
                           engagement_id=engagement_id,
                           detail={"query": query, "count": len(results)})
        return {"ok": True, "query": query, "results": results}
    except httpx.HTTPError as exc:
        store.add_activity("web_search", summary=f"search FAILED: {query}",
                           engagement_id=engagement_id, detail={"query": query, "error": str(exc)})
        return {"ok": False, "error": str(exc), "query": query}


_RESULT_RE = re.compile(
    r'result__a[^>]*href="(?P<url>[^"]+)"[^>]*>(?P<title>.*?)</a>', re.IGNORECASE | re.DOTALL)
_SNIPPET_RE = re.compile(r'result__snippet[^>]*>(?P<snip>.*?)</a>', re.IGNORECASE | re.DOTALL)


def _parse_ddg(body: str, limit: int) -> list[dict]:
    titles = _RESULT_RE.findall(body)
    snippets = _SNIPPET_RE.findall(body)
    out = []
    for i, (url, title) in enumerate(titles[:limit]):
        out.append({
            "title": _strip_html(title),
            "url": html.unescape(url),
            "snippet": _strip_html(snippets[i]) if i < len(snippets) else "",
        })
    return out
