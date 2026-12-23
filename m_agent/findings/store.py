"""SQLite persistence for engagements, findings and the activity log.

This is M-Agent's own source of truth for the dashboard. It is intentionally
independent of MForce's engagement JSON (which the gate reads): M-Agent mirrors
the engagement id here and records the richer, LLM-analysed findings with their
risk index and category. One local file, no server, easy to back up.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import risk

_SCHEMA = """
CREATE TABLE IF NOT EXISTS engagements (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    client      TEXT DEFAULT '',
    operator    TEXT DEFAULT '',
    scope       TEXT DEFAULT '[]',
    authorized  INTEGER DEFAULT 0,
    created_at  TEXT NOT NULL,
    meta        TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS findings (
    id             TEXT PRIMARY KEY,
    engagement_id  TEXT NOT NULL,
    module         TEXT DEFAULT '',
    target         TEXT DEFAULT '',
    title          TEXT NOT NULL,
    severity       TEXT NOT NULL,
    risk_index     REAL DEFAULT 0,
    category       TEXT DEFAULT 'other',
    description    TEXT DEFAULT '',
    recommendation TEXT DEFAULT '',
    evidence       TEXT DEFAULT '',
    confidence     TEXT DEFAULT 'unknown',
    exposure       TEXT DEFAULT 'unknown',
    impact         TEXT DEFAULT 'unknown',
    status         TEXT DEFAULT 'open',
    source         TEXT DEFAULT 'llm',
    created_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activity (
    id             TEXT PRIMARY KEY,
    engagement_id  TEXT DEFAULT '',
    kind           TEXT NOT NULL,
    summary        TEXT DEFAULT '',
    detail         TEXT DEFAULT '{}',
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_findings_eng ON findings(engagement_id);
CREATE INDEX IF NOT EXISTS idx_activity_eng ON activity(engagement_id);
"""


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Store:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    # -- engagements ----------------------------------------------------
    def upsert_engagement(self, eid: str, name: str, client: str = "", operator: str = "",
                          scope: list[str] | None = None, authorized: bool = False,
                          meta: dict | None = None) -> dict:
        with self._lock:
            existing = self._conn.execute(
                "SELECT created_at FROM engagements WHERE id=?", (eid,)).fetchone()
            created = existing["created_at"] if existing else _now()
            self._conn.execute(
                """INSERT INTO engagements(id,name,client,operator,scope,authorized,created_at,meta)
                   VALUES(?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name, client=excluded.client,
                     operator=excluded.operator, scope=excluded.scope,
                     authorized=excluded.authorized, meta=excluded.meta""",
                (eid, name, client, operator, json.dumps(scope or []),
                 1 if authorized else 0, created, json.dumps(meta or {})))
            self._conn.commit()
        return self.get_engagement(eid)

    def list_engagements(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM engagements ORDER BY created_at DESC").fetchall()
        return [self._engagement_row(r) for r in rows]

    def get_engagement(self, eid: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM engagements WHERE id=?", (eid,)).fetchone()
        return self._engagement_row(row) if row else None

    def _engagement_row(self, row: sqlite3.Row) -> dict:
        d = dict(row)
        d["scope"] = json.loads(d.get("scope") or "[]")
        d["meta"] = json.loads(d.get("meta") or "{}")
        d["authorized"] = bool(d.get("authorized"))
        d["counts"] = self.severity_counts(d["id"])
        return d

    # -- findings -------------------------------------------------------
    def add_finding(self, engagement_id: str, title: str, severity: str, *,
                    module: str = "", target: str = "", category: str = "other",
                    description: str = "", recommendation: str = "", evidence: str = "",
                    confidence: str = "unknown", exposure: str = "unknown",
                    impact: str = "unknown", status: str = "open",
                    source: str = "llm", risk_index: float | None = None) -> dict:
        severity = risk.normalize_severity(severity)
        category = risk.normalize_category(category)
        if risk_index is None:
            risk_index = risk.risk_index(severity, exposure=exposure, impact=impact,
                                         confidence=confidence)
        fid = uuid.uuid4().hex
        created = _now()
        with self._lock:
            self._conn.execute(
                """INSERT INTO findings(id,engagement_id,module,target,title,severity,
                   risk_index,category,description,recommendation,evidence,confidence,
                   exposure,impact,status,source,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (fid, engagement_id, module, target, title, severity, risk_index, category,
                 description, recommendation, evidence, confidence, exposure, impact,
                 status, source, created))
            self._conn.commit()
        return self.get_finding(fid)

    def get_finding(self, fid: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM findings WHERE id=?", (fid,)).fetchone()
        return dict(row) if row else None

    def list_findings(self, engagement_id: str | None = None, *, category: str | None = None,
                      severity: str | None = None, status: str | None = None) -> list[dict]:
        clauses, params = [], []
        if engagement_id:
            clauses.append("engagement_id=?"); params.append(engagement_id)
        if category:
            clauses.append("category=?"); params.append(category)
        if severity:
            clauses.append("severity=?"); params.append(severity)
        if status:
            clauses.append("status=?"); params.append(status)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM findings{where} ORDER BY risk_index DESC, created_at DESC",
                params).fetchall()
        return [dict(r) for r in rows]

    def update_finding_status(self, fid: str, status: str) -> dict | None:
        with self._lock:
            self._conn.execute("UPDATE findings SET status=? WHERE id=?", (status, fid))
            self._conn.commit()
        return self.get_finding(fid)

    def delete_finding(self, fid: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM findings WHERE id=?", (fid,))
            self._conn.commit()

    def severity_counts(self, engagement_id: str) -> dict:
        counts = {s: 0 for s in risk.SEVERITIES}
        with self._lock:
            rows = self._conn.execute(
                "SELECT severity, COUNT(*) c FROM findings WHERE engagement_id=? GROUP BY severity",
                (engagement_id,)).fetchall()
        for r in rows:
            if r["severity"] in counts:
                counts[r["severity"]] = r["c"]
        return counts

    def category_counts(self, engagement_id: str) -> dict:
        with self._lock:
            rows = self._conn.execute(
                "SELECT category, COUNT(*) c FROM findings WHERE engagement_id=? GROUP BY category",
                (engagement_id,)).fetchall()
        return {r["category"]: r["c"] for r in rows}

    # -- activity log ---------------------------------------------------
    def add_activity(self, kind: str, summary: str = "", engagement_id: str = "",
                     detail: dict | None = None) -> dict:
        aid = uuid.uuid4().hex
        created = _now()
        with self._lock:
            self._conn.execute(
                "INSERT INTO activity(id,engagement_id,kind,summary,detail,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (aid, engagement_id, kind, summary, json.dumps(detail or {}), created))
            self._conn.commit()
        return {"id": aid, "kind": kind, "summary": summary,
                "engagement_id": engagement_id, "detail": detail or {}, "created_at": created}

    def list_activity(self, engagement_id: str | None = None, limit: int = 100) -> list[dict]:
        clause = " WHERE engagement_id=?" if engagement_id else ""
        params: list[Any] = [engagement_id] if engagement_id else []
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM activity{clause} ORDER BY created_at DESC LIMIT ?",
                [*params, limit]).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["detail"] = json.loads(d.get("detail") or "{}")
            out.append(d)
        return out


_store: Store | None = None


def get_store() -> Store:
    global _store
    if _store is None:
        from ..config import get_config
        _store = Store(get_config().database_path)
    return _store
