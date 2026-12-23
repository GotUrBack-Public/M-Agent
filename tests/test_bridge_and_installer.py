import io
import zipfile
from pathlib import Path

import pytest

from m_agent.mforce_bridge import MForceBridge
from m_agent.skills import installer


# -- bridge output parsing --------------------------------------------
def test_parse_run_authorized():
    out = ("using tcp401 (TCP Port Scanner)\n"
           "TARGET => 10.0.0.5\n"
           "authorized: authorized: target in scope with signed approval\n"
           "OPEN 10.0.0.5 80 1ms\n"
           "Completed: 1 probes; 1 open.\n"
           "exited with status 0\n")
    r = MForceBridge._parse_run("tcp401", out, "")
    assert r["allowed"] is True
    assert r["exit_status"] == 0
    assert "OPEN 10.0.0.5 80" in r["output"]
    assert "exited with status" not in r["output"]


def test_parse_run_refused():
    out = ("using tcp401 (TCP Port Scanner)\n"
           "TARGET => 8.8.8.8\n"
           "refused: target '8.8.8.8' is outside the authorized scope of engagement 'demo'\n")
    r = MForceBridge._parse_run("tcp401", out, "")
    assert r["allowed"] is False
    assert "outside the authorized scope" in r["reason"]
    assert r["output"] == ""


# -- installer safety --------------------------------------------------
def test_safe_slug():
    assert installer._safe_slug("../../etc/passwd") == "etc-passwd"
    assert installer._safe_slug("My Tool!!") == "My-Tool"
    assert installer._safe_slug("") == "item"


def test_zip_slip_rejected(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../evil.txt", "x")
    with pytest.raises(installer.InstallError):
        installer._safe_extract_zip(buf.getvalue(), tmp_path / "out")


def test_detect_mforce_plugin(tmp_path):
    d = tmp_path / "net" / "xyz999"
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(
        '{"id":"xyz999","name":"X","category":"net","entry":"xyz999.sh","enabled":true,'
        '"version":"1.0.0","interface":"legacy-shell-v1","permission":"local",'
        '"description":"d"}', encoding="utf-8")
    info = installer._detect(tmp_path)
    assert info["kind"] == "mforce_plugin"


def test_detect_skill(tmp_path):
    (tmp_path / "skill.json").write_text('{"name":"My Skill","description":"d"}', encoding="utf-8")
    info = installer._detect(tmp_path)
    assert info["kind"] == "skill"


def test_detect_unknown(tmp_path):
    (tmp_path / "notes.txt").write_text("hello", encoding="utf-8")
    info = installer._detect(tmp_path)
    assert info["kind"] == "unknown"
    assert info["issues"]
