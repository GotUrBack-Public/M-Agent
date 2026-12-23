from pathlib import Path

from m_agent.findings.store import Store


def _store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def test_engagement_and_findings(tmp_path):
    s = _store(tmp_path)
    eng = s.upsert_engagement("demo", "Demo", client="Acme", scope=["10.0.0.0/8"], authorized=True)
    assert eng["authorized"] is True
    assert eng["scope"] == ["10.0.0.0/8"]

    f = s.add_finding("demo", "Open port 80", "low", module="tcp401", target="10.0.0.5",
                      category="network", exposure="internet", impact="medium", confidence="confirmed")
    assert f["risk_index"] > 0
    assert f["category"] == "network"

    counts = s.severity_counts("demo")
    assert counts["low"] == 1 and counts["critical"] == 0

    s.add_finding("demo", "Weak TLS", "high", category="tls")
    assert s.category_counts("demo") == {"network": 1, "tls": 1}

    rows = s.list_findings("demo", category="tls")
    assert len(rows) == 1 and rows[0]["title"] == "Weak TLS"


def test_status_update_and_delete(tmp_path):
    s = _store(tmp_path)
    s.upsert_engagement("e", "E")
    f = s.add_finding("e", "x", "info")
    s.update_finding_status(f["id"], "false-positive")
    assert s.get_finding(f["id"])["status"] == "false-positive"
    s.delete_finding(f["id"])
    assert s.get_finding(f["id"]) is None


def test_activity_log(tmp_path):
    s = _store(tmp_path)
    s.add_activity("run", summary="ran tcp401", engagement_id="e", detail={"ok": True})
    acts = s.list_activity("e")
    assert acts and acts[0]["kind"] == "run" and acts[0]["detail"]["ok"] is True
