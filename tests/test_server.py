import http.client
import json
import shutil
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from safetygraph import server
from safetygraph.checks import run_checks
from safetygraph.loader import load_project

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    samples, mine = tmp_path / "examples", tmp_path / "projects"
    shutil.copytree(EXAMPLES / "ev-bms", samples / "ev-bms", ignore=shutil.ignore_patterns("*-report.html"))
    monkeypatch.setattr(server, "SAMPLES", samples)
    monkeypatch.setattr(server, "MINE", mine)
    monkeypatch.setitem(server._cache, "regs", _empty_regs())
    monkeypatch.setitem(server._cache, "incidents", [])
    return samples, mine


def _empty_regs():
    from safetygraph.regs import RegLibrary

    return RegLibrary([])


def test_samples_are_read_only(dirs):
    with pytest.raises(server.ApiError, match="read-only"):
        server.record_result("examples/ev-bms", "T-01", "pass")
    with pytest.raises(server.ApiError, match="read-only"):
        server.save_artifact("examples/ev-bms", "hazard", {"id": "H-9", "title": "x"}, True)


def test_copy_then_edit_and_record(dirs):
    key = server.copy_project("examples/ev-bms")
    assert key == "projects/ev-bms-copy"
    assert any(p["key"] == key and not p["sample"] for p in server.list_projects())

    server.save_artifact(key, "hazard", {"id": "H-07", "title": "Charger fault", "integrity": "ASIL B"}, True)
    server.save_artifact(key, "requirement", {"id": "SG-06", "title": "Limit inlet temp", "integrity": "ASIL B",
                                              "mitigates": ["H-07"], "allocated_to": ["COMP-THERMAL"]}, True)
    server.record_result(key, "T-01", "pass", "rerun")
    root = dirs[1] / "ev-bms-copy"
    errors = {(f.rule, f.artifact) for f in run_checks(load_project(root)) if f.severity == "error"}
    assert ("requirement_unverified", "SG-06") in errors  # new requirement needs a test
    assert ("result_stale", "T-01") not in errors  # re-recorded result is current again
    # the sample itself is untouched
    assert "H-07" not in load_project(dirs[0] / "ev-bms").artifacts


def test_edit_keeps_unshown_attributes_and_delete_removes_links(dirs):
    key = server.copy_project("examples/ev-bms")
    server.save_artifact(key, "hazard", {"id": "H-01", "title": "Renamed", "integrity": "ASIL D",
                                          "attrs": {"severity": "3", "exposure": "4", "controllability": "3"}}, False)
    h = load_project(dirs[1] / "ev-bms-copy").artifacts["H-01"]
    assert h.title == "Renamed" and h.attrs["exposure"] == "4"

    server.delete_artifact(key, "SWR-01")
    p = load_project(dirs[1] / "ev-bms-copy")
    assert "SWR-01" not in p.artifacts
    assert "SWR-01" not in p.artifacts["T-01"].link("verifies")
    assert not [f for f in p.load_findings if f.rule == "dangling_reference"]


@pytest.mark.parametrize(
    "kind,data,message",
    [
        ("hazard", {"id": "../x", "title": "t"}, "ID must"),
        ("hazard", {"id": "H-1", "title": ""}, "Title"),
        ("hazard", {"id": "H-1", "title": "t", "integrity": "SIL 3"}, "not a valid level"),
        ("component", {"id": "C-1", "title": "t", "files": "../../etc/passwd"}, "inside the project"),
        ("component", {"id": "C-1", "title": "t", "files": "/etc/passwd"}, "inside the project"),
        ("hazard", {"id": "H-01", "title": "dup"}, "already exists"),
    ],
)
def test_invalid_edits_are_rejected(dirs, kind, data, message):
    key = server.copy_project("examples/ev-bms")
    with pytest.raises(server.ApiError, match=message):
        server.save_artifact(key, kind, data, True)


def test_new_project_and_unknown_project(dirs):
    key = server.new_project("E-bike controller", "energy")
    p = load_project(dirs[1] / key.split("/")[1])
    assert p.sector == "energy" and not p.artifacts
    with pytest.raises(server.ApiError):
        server.project_dir("projects/../../etc")
    with pytest.raises(server.ApiError):
        server.new_project("x", "aviation")


def test_project_payload_and_impact(dirs):
    data = server.project_payload("examples/ev-bms")
    assert data["sample"] is True and "T-01" in data["results"]
    imp = server.impact_payload("examples/ev-bms", ["src/cell_monitor.c"])
    assert {t["id"] for t in imp["tests"]} == {"T-01", "T-05"} and imp["highest"] == "ASIL D"


def test_http_api_and_host_guard(dirs):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        def req(method, path, body=None, host=f"127.0.0.1:{port}", ctype="application/json"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            headers = {"Host": host}
            if body is not None:
                headers["Content-Type"] = ctype
            c.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
            r = c.getresponse()
            return r.status, r.read()

        status, body = req("GET", "/")
        assert status == 200 and b"SafetyGraph" in body
        status, body = req("GET", "/api/projects")
        assert status == 200 and json.loads(body)[0]["key"] == "examples/ev-bms"
        status, _ = req("GET", "/api/projects", host="attacker.example")
        assert status == 400
        status, body = req("POST", "/api/record", {"key": "examples/ev-bms", "test": "T-01", "status": "pass"})
        assert status == 400 and b"read-only" in body
        status, _ = req("POST", "/api/impact", {"key": "examples/ev-bms"}, ctype="text/plain")
        assert status == 400
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_copy_name_drops_sample_label(dirs):
    key = server.copy_project("examples/ev-bms")
    name = next(p["name"] for p in server.list_projects() if p["key"] == key)
    assert "sample" not in name.lower() and name.endswith("(my copy)")


def test_hosted_mode_is_view_only(dirs, monkeypatch):
    monkeypatch.setattr(server, "HOSTED", True)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        def req(method, path, body=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            headers = {"Host": "safetygraph.example.app", "Content-Type": "application/json"}
            c.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
            r = c.getresponse()
            return r.status, r.read()

        status, body = req("GET", "/api/status")
        assert status == 200 and json.loads(body)["hosted"] is True
        status, body = req("POST", "/api/project/copy", {"key": "examples/ev-bms"})
        assert status == 400 and b"view-only" in body
        status, body = req("POST", "/api/impact", {"key": "examples/ev-bms", "changed": ["src/cell_monitor.c"]})
        assert status == 200 and json.loads(body)["highest"] == "ASIL D"
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert not dirs[1].exists()
