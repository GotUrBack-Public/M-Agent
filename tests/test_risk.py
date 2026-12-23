from m_agent.findings import risk


def test_severities_match_mforce():
    assert risk.SEVERITIES == ("info", "low", "medium", "high", "critical")


def test_risk_index_in_range_and_ordered():
    low = risk.risk_index("low", exposure="local", impact="low", confidence="tentative")
    crit = risk.risk_index("critical", exposure="internet", impact="high", confidence="confirmed")
    assert 0.0 <= low <= 10.0
    assert 0.0 <= crit <= 10.0
    assert crit > low


def test_normalize_severity_aliases():
    assert risk.normalize_severity("Informational") == "info"
    assert risk.normalize_severity("CRITICAL") == "critical"
    assert risk.normalize_severity("bogus") == "info"


def test_normalize_category_aliases():
    assert risk.normalize_category("xss") == "injection"
    assert risk.normalize_category("misconfiguration") == "configuration"
    assert risk.normalize_category("totally-unknown") == "other"


def test_band_for_index():
    assert risk.band_for_index(9.5) == "critical"
    assert risk.band_for_index(7.5) == "high"
    assert risk.band_for_index(4.0) == "medium"
    assert risk.band_for_index(1.5) == "low"
    assert risk.band_for_index(0.2) == "info"
