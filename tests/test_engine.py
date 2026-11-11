import shutil
from pathlib import Path

import pytest
import yaml

from safetygraph.checks import coverage, run_checks
from safetygraph.cli import main
from safetygraph.diff import diff_projects
from safetygraph.graph import TraceGraph
from safetygraph.impact import analyse_impact
from safetygraph.loader import ProjectError, load_project
from safetygraph.sectors import AUTOMOTIVE, ENERGY, MEDICAL, asil_from_sec

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "ev-bms"


@pytest.fixture
def sample(tmp_path) -> Path:
    dst = tmp_path / "ev-bms"
    shutil.copytree(SAMPLE, dst)
    return dst


def write(root: Path, name: str, data) -> None:
    (root / name).write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def mini(tmp_path: Path, sector="automotive", **kinds) -> Path:
    root = tmp_path / "mini"
    root.mkdir()
    write(root, "project.yaml", {"name": "mini", "sector": sector})
    for plural, rows in kinds.items():
        write(root, f"{plural}.yaml", {plural: rows})
    return root


def rules(findings, severity=None):
    return {(f.rule, f.artifact) for f in findings if severity is None or f.severity == severity}


# -- sectors ----------------------------------------------------------------


@pytest.mark.parametrize(
    "sector,raw,expected",
    [
        (AUTOMOTIVE, "asil-d", "ASIL D"),
        (AUTOMOTIVE, "B", "ASIL B"),
        (AUTOMOTIVE, "qm", "QM"),
        (ENERGY, "SIL3", "SIL 3"),
        (ENERGY, "non-sil", "non-SIL"),
        (MEDICAL, "class C", "Class C"),
        (MEDICAL, "b", "Class B"),
    ],
)
def test_integrity_parsing(sector, raw, expected):
    assert sector.parse(raw)[0] == expected


def test_integrity_parsing_rejects_other_schemes():
    assert AUTOMOTIVE.parse("SIL 3") is None
    assert MEDICAL.parse("ASIL D") is None


@pytest.mark.parametrize(
    "s,e,c,expected",
    [(3, 4, 3, "ASIL D"), (3, 3, 3, "ASIL C"), (2, 4, 2, "ASIL B"), (1, 4, 2, "ASIL A"), (1, 1, 1, "QM"), (0, 4, 3, "QM"), ("S3", "E4", "C3", "ASIL D")],
)
def test_asil_table(s, e, c, expected):
    assert asil_from_sec(s, e, c) == expected


def test_asil_table_rejects_out_of_range():
    assert asil_from_sec(4, 4, 3) is None
    assert asil_from_sec(None, 1, 1) is None


# -- sample project -----------------------------------------------------------


def test_sample_findings_are_exactly_the_planted_gaps():
    project = load_project(SAMPLE)
    findings = run_checks(project)
    assert rules(findings, "error") == {
        ("hazard_unmitigated", "H-06"),
        ("integrity_inheritance", "SWR-04"),
        ("requirement_unverified", "TSR-05"),
        ("result_failed", "T-04"),
        ("result_stale", "T-01"),
        ("result_stale", "T-05"),
    }
    assert all(f.refs for f in findings), "every sample finding should cite a clause"


def test_sample_coverage():
    cov = coverage(load_project(SAMPLE))
    assert (cov.hazards_mitigated, cov.hazards) == (5, 6)
    assert (cov.leaf_requirements_verified, cov.leaf_requirements) == (6, 7)
    assert (cov.tests_current_pass, cov.tests) == (4, 7)


def test_rerecording_clears_stale_evidence(sample):
    assert main(["record", str(sample), "T-01", "pass"]) == 0
    assert main(["record", str(sample), "T-05", "pass"]) == 0
    stale = [f for f in run_checks(load_project(sample)) if f.rule == "result_stale"]
    assert stale == []


def test_editing_requirement_text_makes_its_evidence_stale(sample):
    reqs = yaml.safe_load((sample / "requirements.yaml").read_text())
    for r in reqs["requirements"]:
        if r["id"] == "SWR-03":
            r["text"] += " Updated."
    write(sample, "requirements.yaml", reqs)
    stale = {f.artifact for f in run_checks(load_project(sample)) if f.rule == "result_stale"}
    assert "T-03" in stale


# -- impact -------------------------------------------------------------------


def test_impact_of_code_change():
    project = load_project(SAMPLE)
    rep = analyse_impact(project, ["src/cell_monitor.c"])
    assert [i.id for i in rep.hazards] == ["H-01"]
    assert {i.id for i in rep.requirements} == {"SWR-01", "FSR-01", "SG-01"}
    assert {i.id for i in rep.tests} == {"T-01", "T-05"}
    assert rep.highest_integrity == "ASIL D"
    h01 = rep.hazards[0]
    assert [n for n, _ in h01.path] == ["src/cell_monitor.c", "COMP-CELLMON", "SWR-01", "FSR-01", "SG-01", "H-01"]


def test_impact_tests_match_stale_evidence(sample):
    """The tests impact analysis asks to re-run are exactly those whose evidence goes stale."""
    project = load_project(sample)
    rep = analyse_impact(project, ["src/thermal_monitor.c"])
    (sample / "src" / "thermal_monitor.c").write_text("/* changed */\n", encoding="utf-8")
    after = load_project(sample)
    g = TraceGraph(after)
    newly_stale = {
        t.id
        for t in after.of_kind("test")
        if (r := after.latest_result(t.id)) and r.status == "pass" and r.fingerprint != g.fingerprint(t.id)
    } - {"T-01", "T-05"}
    assert {i.id for i in rep.tests} == newly_stale == {"T-03"}


def test_impact_of_hazard_reaches_shared_requirements():
    rep = analyse_impact(load_project(SAMPLE), ["H-02"])
    reqs = {i.id for i in rep.requirements}
    assert {"SG-02", "FSR-02", "SWR-02", "SWR-03"} <= reqs
    # SWR-02 also serves the overcharge goal, so H-01 is affected too
    assert "H-01" in {i.id for i in rep.hazards}


def test_impact_of_test_change_and_unknowns():
    rep = analyse_impact(load_project(SAMPLE), ["T-04", "src/bms.h", "missing.c"])
    assert [i.id for i in rep.tests] == ["T-04"]
    assert rep.untraced == ["src/bms.h"]
    assert rep.unknown == ["missing.c"]


def test_impact_accepts_absolute_paths():
    rep = analyse_impact(load_project(SAMPLE), [str(SAMPLE / "src" / "contactor.c")])
    assert {i.id for i in rep.requirements} >= {"SWR-02", "TSR-05", "SWR-06"}


# -- loader and robustness ----------------------------------------------------


def test_dangling_and_wrong_kind_links(tmp_path):
    root = mini(
        tmp_path,
        hazards=[{"id": "H-1", "title": "h", "integrity": "B"}],
        requirements=[
            {"id": "R-1", "title": "r", "integrity": "B", "mitigates": ["H-9"]},
            {"id": "R-2", "title": "r", "integrity": "B", "derives_from": "H-1"},
        ],
    )
    msgs = [f.message for f in load_project(root).load_findings if f.rule == "dangling_reference"]
    assert any("H-9" in m and "does not exist" in m for m in msgs)
    assert any("is a hazard, expected a requirement" in m for m in msgs)


def test_duplicate_ids_and_bad_integrity(tmp_path):
    root = mini(
        tmp_path,
        hazards=[{"id": "X", "title": "a", "integrity": "SIL 2"}],
        requirements=[{"id": "X", "title": "b"}],
    )
    got = rules(load_project(root).load_findings)
    assert ("duplicate_id", "X") in got
    assert ("invalid_integrity", "X") in got


def test_requirement_cycle_does_not_hang(tmp_path):
    root = mini(
        tmp_path,
        hazards=[{"id": "H-1", "title": "h", "integrity": "C"}],
        requirements=[
            {"id": "A", "title": "a", "integrity": "C", "mitigates": ["H-1"], "derives_from": ["B"]},
            {"id": "B", "title": "b", "integrity": "C", "derives_from": ["A"]},
        ],
    )
    project = load_project(root)
    run_checks(project)
    rep = analyse_impact(project, ["A"])
    assert {i.id for i in rep.requirements} == {"B"}


def test_csv_input_and_missing_integrity_inherits(tmp_path):
    root = mini(tmp_path, sector="energy", hazards=[{"id": "H-1", "title": "Overpressure", "integrity": "SIL 3"}])
    (root / "requirements.csv").write_text(
        "ID,Title,Integrity,Mitigates,Derives_from\nR-1,Relief valve trip,SIL 3,H-1,\nR-2,Pressure read,,,R-1\n",
        encoding="utf-8",
    )
    project = load_project(root)
    assert project.artifacts["R-2"].link("derives_from") == ["R-1"]
    got = run_checks(project)
    assert ("integrity_inheritance", "R-2") in rules(got, "warning")
    assert ("requirement_unverified", "R-2") in rules(got, "error")


def test_medical_sector_flags_any_unmitigated_hazard(tmp_path):
    root = mini(tmp_path, sector="medical", hazards=[{"id": "H-1", "title": "Overdose", "integrity": "Class A"}])
    assert ("hazard_unmitigated", "H-1") in rules(run_checks(load_project(root)), "error")


def test_asil_mismatch_direction(tmp_path):
    root = mini(
        tmp_path,
        hazards=[
            {"id": "LOW", "title": "under-rated", "integrity": "A", "severity": 3, "exposure": 4, "controllability": 3},
            {"id": "HIGH", "title": "conservative", "integrity": "D", "severity": 1, "exposure": 4, "controllability": 2},
        ],
    )
    got = run_checks(load_project(root))
    assert ("integrity_mismatch", "LOW") in rules(got, "error")
    assert ("integrity_mismatch", "HIGH") in rules(got, "info")


def test_missing_project_file(tmp_path):
    with pytest.raises(ProjectError):
        load_project(tmp_path)


# -- diff and CLI -------------------------------------------------------------


def test_diff_and_baseline_impact(sample, tmp_path, capsys):
    new = tmp_path / "v2"
    shutil.copytree(sample, new)
    (new / "src" / "isolation_monitor.c").write_text("/* new isolation logic */\n", encoding="utf-8")
    reqs = yaml.safe_load((new / "requirements.yaml").read_text())
    reqs["requirements"] = [r for r in reqs["requirements"] if r["id"] != "SWR-06"]
    write(new, "requirements.yaml", reqs)

    d = diff_projects(load_project(sample), load_project(new))
    assert d.files_changed == ["src/isolation_monitor.c"]
    assert d.removed == ["SWR-06"]

    assert main(["impact", str(new), "--baseline", str(sample), "--format", "json"]) == 0
    out = capsys.readouterr().out
    assert '"H-04"' in out and '"SWR-06"' in out


def test_cli_strict_exit_code(capsys):
    assert main(["check", str(SAMPLE), "--strict"]) == 1
    assert main(["check", str(SAMPLE)]) == 0
    assert main(["trace", str(SAMPLE), "NOPE"]) == 2
    capsys.readouterr()
