"""Gap checks over the traceability graph. Every finding is computed, never guessed."""

from __future__ import annotations

from dataclasses import dataclass

from .graph import TraceGraph
from .model import SEVERITY_ORDER, Finding, Project
from .sectors import asil_from_sec, get_sector


@dataclass
class Coverage:
    hazards: int
    hazards_mitigated: int
    leaf_requirements: int
    leaf_requirements_verified: int
    tests: int
    tests_current_pass: int

    @staticmethod
    def pct(part: int, whole: int) -> float:
        return 100.0 if whole == 0 else round(100.0 * part / whole, 1)


def run_checks(project: Project, graph: TraceGraph | None = None) -> list[Finding]:
    g = graph or TraceGraph(project)
    sector = get_sector(project.sector)
    out: list[Finding] = list(project.load_findings)

    def add(rule: str, severity: str, aid: str, message: str) -> None:
        out.append(Finding(rule, severity, aid, message, sector.refs_for(rule)))

    hazards = sorted(project.of_kind("hazard"), key=lambda a: a.id)
    reqs = sorted(project.of_kind("requirement"), key=lambda a: a.id)
    comps = sorted(project.of_kind("component"), key=lambda a: a.id)
    tests = sorted(project.of_kind("test"), key=lambda a: a.id)

    # Hazards ------------------------------------------------------------
    for h in hazards:
        if h.level is None:
            add("hazard_unrated", "warning", h.id, "hazard has no integrity level")
        if sector.key == "automotive" and all(k in h.attrs for k in ("severity", "exposure", "controllability")):
            computed = asil_from_sec(h.attrs["severity"], h.attrs["exposure"], h.attrs["controllability"])
            if computed is None:
                add("integrity_mismatch", "warning", h.id, "severity/exposure/controllability classes are not valid")
            elif h.integrity is not None and computed != h.integrity:
                worse = sector.levels[computed] > (h.level or 0)
                add(
                    "integrity_mismatch",
                    "error" if worse else "info",
                    h.id,
                    f"declared {h.integrity} but S{h.attrs['severity']}/E{h.attrs['exposure']}/"
                    f"C{h.attrs['controllability']} gives {computed}"
                    + ("" if worse else " (declared level is more conservative)"),
                )
        if (h.level or 0) >= sector.min_mitigation_level and not g.mitigated_by.get(h.id):
            add("hazard_unmitigated", "error", h.id, f"no requirement mitigates this {h.integrity} hazard")

    # Requirements -------------------------------------------------------
    for r in reqs:
        if not r.link("mitigates") and not g.parents.get(r.id):
            add("requirement_orphan", "warning", r.id, "traces to no hazard and no parent requirement")

        required, because = None, ""
        for hid in g.hazards_of(r.id):
            h = project.artifacts[hid]
            if h.level is not None and (required is None or h.level > required):
                required, because = h.level, f"hazard {hid}"
        for pid in g.parents.get(r.id, []):
            p = project.artifacts[pid]
            if p.level is not None and (required is None or p.level > required):
                required, because = p.level, f"parent {pid}"
        if r.level is None:
            if required is not None:
                add(
                    "integrity_inheritance",
                    "warning",
                    r.id,
                    f"no integrity level; it inherits {sector.label_for(required)} from {because}",
                )
        elif required is not None and r.level < required:
            add(
                "integrity_inheritance",
                "error",
                r.id,
                f"rated {r.integrity} but inherits {sector.label_for(required)} from {because} "
                "(a lower level needs a documented justification, such as decomposition or segregation)",
            )

        if g.is_leaf(r.id):
            if not g.allocated_to.get(r.id):
                add("requirement_unallocated", "warning", r.id, "lowest-level requirement not allocated to any component")
            if not g.verified_by.get(r.id):
                add("requirement_unverified", "error", r.id, "lowest-level requirement has no verifying test")

    # Components ---------------------------------------------------------
    for c in comps:
        if not c.files:
            add("component_no_code", "warning", c.id, "component lists no source files")
        for f in c.files:
            if not (project.root / f).is_file():
                add("component_no_code", "error", c.id, f"source file not found: {f}")
        if not g.realises.get(c.id):
            add("component_unused", "info", c.id, "no requirement is allocated to this component")

    # Tests and evidence -------------------------------------------------
    for t in tests:
        if not g.verifies.get(t.id):
            add("test_untraced", "warning", t.id, "test verifies no requirement")
            continue
        res = project.latest_result(t.id)
        if res is None:
            add("result_missing", "warning", t.id, "no recorded result")
        elif res.status == "fail":
            add("result_failed", "error", t.id, f"latest result FAILED ({res.date or 'undated'})" + (f": {res.note}" if res.note else ""))
        elif res.fingerprint != g.fingerprint(t.id):
            add(
                "result_stale",
                "error",
                t.id,
                f"passed on {res.date or 'an unknown date'}, but the code or requirements it covers changed since",
            )

    out.sort(key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.rule, f.artifact))
    return out


def coverage(project: Project, graph: TraceGraph | None = None) -> Coverage:
    g = graph or TraceGraph(project)
    sector = get_sector(project.sector)
    hazards = [h for h in project.of_kind("hazard") if (h.level or 0) >= sector.min_mitigation_level]
    leaves = [r for r in project.of_kind("requirement") if g.is_leaf(r.id)]
    tests = [t for t in project.of_kind("test") if g.verifies.get(t.id)]
    current = 0
    for t in tests:
        res = project.latest_result(t.id)
        if res and res.status == "pass" and res.fingerprint == g.fingerprint(t.id):
            current += 1
    return Coverage(
        hazards=len(hazards),
        hazards_mitigated=sum(1 for h in hazards if g.mitigated_by.get(h.id)),
        leaf_requirements=len(leaves),
        leaf_requirements_verified=sum(1 for r in leaves if g.verified_by.get(r.id)),
        tests=len(tests),
        tests_current_pass=current,
    )
