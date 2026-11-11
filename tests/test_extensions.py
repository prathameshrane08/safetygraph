import json
from pathlib import Path

import pytest

from safetygraph import llm
from safetygraph.html import build_data, build_html
from safetygraph.incidents import Incident
from safetygraph.loader import load_project
from safetygraph.regs import Clause, RegLibrary, parse_xml
from safetygraph.text import BM25, stem, tokens
from safetygraph.themes import dedupe, suggest, themes_in

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "ev-bms"

CFR_XML = b"""<?xml version="1.0"?>
<DIV5 N="999" TYPE="PART"><HEAD>PART 999 - TEST</HEAD>
<DIV8 N="999.10" TYPE="SECTION"><HEAD>\xc2\xa7 999.10 Battery controls.</HEAD>
<P>(a) <I>General.</I> Each manufacturer shall establish battery controls.</P>
<P>(1) Overcharge protection shall be provided.</P>
<P>(i) The charger shall stop at the maximum cell voltage.</P>
<P>(ii) A warning shall be given to the user.</P>
<P>(2) Records shall be kept.</P>
<P>(b) <I>Reporting</I>&#x2014;(1) Reports shall be filed within 30 days.</P>
<P>(2) Reports shall name the device.</P>
<P>(h) Last letter before i.</P>
<P>(i) This (i) is a letter, not a roman numeral.</P>
</DIV8>
<DIV8 N="999.11" TYPE="SECTION"><HEAD>\xc2\xa7 999.11 [Reserved]</HEAD></DIV8>
</DIV5>"""

FMVSS_XML = b"""<?xml version="1.0"?>
<DIV8 N="571.999" TYPE="SECTION"><HEAD>\xc2\xa7 571.999 Standard No. 999; test.</HEAD>
<P>S4. <I>Definitions.</I></P>
<P><I>High voltage</I> means more than 60 VDC.</P>
<P>S5. General requirements.</P>
<P>S5.1 Isolation resistance shall be at least 500 ohms/volt.</P>
</DIV8>"""

SRC = {"key": "t", "sectors": ["automotive"], "title": 99}


# -- text ----------------------------------------------------------------------


def test_stemming_and_tokens():
    assert stem("charging") == stem("charged") == stem("charges") == "charg"
    assert stem("batteries") == "battery"
    assert "the" not in tokens("The battery shall be charged")


def test_bm25_ranks_relevant_doc_first():
    docs = [tokens(t) for t in ["cell overvoltage protection", "door latch cable", "isolation resistance monitor"]]
    assert BM25(docs).top(tokens("overvoltage of a cell"), k=1)[0][0] == 0


# -- regulation parsing and search ----------------------------------------------


def test_cfr_nested_citations_and_context():
    clauses = parse_xml(SRC, CFR_XML)
    cites = [c.citation for c in clauses]
    assert cites == [
        "99 CFR 999.10(a)",
        "99 CFR 999.10(a)(1)",
        "99 CFR 999.10(a)(1)(i)",
        "99 CFR 999.10(a)(1)(ii)",
        "99 CFR 999.10(a)(2)",
        "99 CFR 999.10(b)(1)",
        "99 CFR 999.10(b)(2)",
        "99 CFR 999.10(h)",
        "99 CFR 999.10(i)",
    ]
    item = clauses[2]
    assert item.context.startswith("(1) Overcharge protection")  # list item keeps its parent's opening
    assert item.url.endswith("#p-999.10(a)(1)(i)")
    assert all("Reserved" not in c.heading for c in clauses)


def test_fmvss_labels_and_definitions():
    clauses = parse_xml(SRC, FMVSS_XML)
    assert [c.citation for c in clauses] == ["99 CFR 571.999 S4", "99 CFR 571.999 S4", "99 CFR 571.999 S5", "99 CFR 571.999 S5.1"]
    assert clauses[1].context.startswith("S4.")  # a definition carries its section opening
    assert clauses[3].context.startswith("S5.")
    assert len({c.key for c in clauses}) == len(clauses)  # keys stay unique


def test_library_search_and_sector_filter():
    a = Clause("k1", "c1", "s", ["automotive"], "1", "h", "isolation resistance ohms per volt", "", "u")
    b = Clause("k2", "c2", "s", ["medical"], "2", "h", "isolation of infected patients", "", "u")
    lib = RegLibrary([a, b])
    assert lib.search("isolation resistance", k=1)[0][0].key == "k1"
    assert [c.key for c, _ in lib.search("isolation", sector="medical", min_score=0)] == ["k2"]
    assert lib.search("unrelated words entirely") == []


# -- local model wrapper: citations are validated --------------------------------


def test_answer_flags_invented_citations(monkeypatch):
    hits = [Clause("k", "49 CFR 1", "s", ["automotive"], "1", "h", "text", "", "u")]
    monkeypatch.setattr(llm, "chat", lambda *a, **k: "Yes [1], also [7].")
    text, valid, invalid = llm.answer("q", hits, "m")
    assert valid == [1] and invalid == [7]


def test_explanations_only_for_known_findings(monkeypatch):
    payload = {"explanations": [{"id": "F1", "why": "w", "next_step": "n"}, {"id": "F99", "why": "x"}]}
    monkeypatch.setattr(llm, "chat", lambda *a, **k: json.dumps(payload))
    out = llm.explain_findings([{"id": "F1", "rule": "r", "artifact": "A", "message": "m", "context": ""}], "m")
    assert out == {"F1": {"why": "w", "next_step": "n"}}


def test_explanations_survive_bad_json(monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda *a, **k: "not json")
    assert llm.explain_findings([{"id": "F1", "rule": "r", "artifact": "A", "message": "m", "context": ""}], "m") == {}


# -- hazard suggestions ----------------------------------------------------------


def inc(key, sector, desc, product="lithium battery pack"):
    source = key.split(":")[0]
    if source == "cpsc":  # CPSC states the problem in the title and hazard statement
        return Incident(key, source, sector, key, "2026-01-01", "Acme Recalls Packs Due to Hazard", product, "",
                        "This recall involves a product.", desc, "u")
    return Incident(key, source, sector, key, "2026-01-01", "t", product, "", desc, "", "u")


def test_theme_tagging():
    assert {"thermal_runaway", "charging_equipment"} <= themes_in("The charger may overheat and catch fire")
    assert "loss_of_propulsion" in themes_in("can cause a loss of drive power")
    assert themes_in("door handle cable too long") == set()  # a cable alone is not an electrical fault


def test_suggestions_split_missing_and_covered():
    project = load_project(SAMPLE)
    incidents = [
        inc("nhtsa:1", "automotive", "The battery may overheat, increasing the risk of fire."),
        inc("fda:1", "medical", "Battery pack can overheat during use."),
        inc("cpsc:1", "energy", "The power bank charger can overheat."),
        inc("cpsc:2", "energy", "Battery charger cord can fail."),
        inc("fda:2", "medical", "Battery charger firmware can fail."),
        inc("fda:3", "medical", "Infusion pump door hinge is weak.", product="infusion pump"),  # not relevant
    ]
    out = {s.theme: s for s in suggest(project, incidents)}
    assert out["thermal_runaway"].status == "covered"
    assert set(out["thermal_runaway"].covered_by) >= {"H-01", "H-02"}
    assert out["charging_equipment"].status == "missing"
    assert out["charging_equipment"].by_sector == {"automotive": 0, "medical": 1, "energy": 2}
    first = suggest(project, incidents)[0]
    assert first.status == "missing"


def test_dedupe_same_event():
    a = inc("fda:1", "medical", "Same reason.")
    b = inc("fda:2", "medical", "Same  reason.")
    c = inc("cpsc:3", "energy", "Same reason.")
    assert [i.key for i in dedupe([a, b, c])] == ["fda:1", "cpsc:3"]


# -- HTML report -------------------------------------------------------------------


def test_html_report_data():
    project = load_project(SAMPLE)
    data = build_data(project)
    ids = {n["id"] for n in data["nodes"]}
    assert {"H-01", "SWR-01", "COMP-CELLMON", "src/cell_monitor.c", "T-01"} <= ids
    assert all(e["from"] in ids and e["to"] in ids for e in data["edges"])
    imp = data["impacts"]["src/cell_monitor.c"]
    assert {t["id"] for t in imp["tests"]} == {"T-01", "T-05"}
    assert imp["highest"] == "ASIL D"
    status = {n["id"]: n["status"] for n in data["nodes"]}
    assert status["T-01"] == "stale" and status["T-04"] == "failed" and status["T-02"] == "pass"
    cols = {n["id"]: n["col"] for n in data["nodes"]}
    assert cols["H-01"] < cols["SG-01"] < cols["FSR-01"] < cols["SWR-01"] < cols["COMP-CELLMON"] < cols["src/cell_monitor.c"] < cols["T-01"]


def test_html_is_self_contained_and_escapes_script_end():
    project = load_project(SAMPLE)
    project.artifacts["H-01"].text = "evil </script><script>alert(1)</script>"
    page = build_html(project)
    assert page.count("</script>") == 2  # only the data block and the app script close
    assert 'src="http' not in page and "<link" not in page


def test_negated_and_consequence_phrases_do_not_count():
    assert themes_in("This is not an internal battery cell defect.") == set()
    assert "crash_hv" not in themes_in("A loss of drive power increases the risk of a crash.")
    assert "crash_hv" in themes_in("Contactors may stay closed after a crash.")
    assert "electrolyte_leak" not in themes_in("The fuel tank vent line may rub against a sleeve.")


def test_cpsc_problem_text_excludes_product_name():
    i = Incident("cpsc:1", "cpsc", "energy", "1", "2026-01-01",
                 "Acme Recalls Battery Chargers Due to Ingestion Hazard", "charger", "",
                 "This recall involves battery chargers with a USB cable.", "Children can swallow the coin cells.", "u")
    assert "charging_equipment" not in themes_in(i.problem)
    assert "Ingestion" in i.problem


def test_suggestion_shows_matched_phrase():
    project = load_project(SAMPLE)
    incidents = [inc("fda:1", "medical", "The charger may fail."), inc("fda:2", "medical", "A second charger may fail.")]
    s = next(x for x in suggest(project, incidents) if x.theme == "charging_equipment")
    assert set(s.matched.values()) == {"charger"}


def test_medical_example_has_its_planted_gaps():
    from safetygraph.checks import run_checks

    project = load_project(SAMPLE.parent / "infusion-pump")
    got = {(f.rule, f.artifact) for f in run_checks(project) if f.severity == "error"}
    assert got == {
        ("hazard_unmitigated", "H-05"),
        ("integrity_inheritance", "SWR-04"),
        ("requirement_unverified", "SWR-06"),
        ("result_stale", "T-03"),
    }
    refs = [r for f in run_checks(project) for r in f.refs]
    assert refs and all("IEC 62304" in r or "ISO 14971" in r for r in refs)


def test_menu_quits_cleanly_without_input(monkeypatch, capsys):
    from safetygraph.cli import main

    monkeypatch.setattr("builtins.input", lambda *_: "")
    assert main([]) == 0
    assert "What do you want to do?" in capsys.readouterr().out
