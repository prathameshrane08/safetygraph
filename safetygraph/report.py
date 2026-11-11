"""Render findings, impact reports and traces as text, Markdown or JSON."""

from __future__ import annotations

import json
from dataclasses import asdict

from .checks import Coverage
from .graph import TraceGraph
from .impact import ImpactItem, ImpactReport
from .model import Finding, Project
from .sectors import get_sector

ICON = {"error": "ERROR  ", "warning": "WARN   ", "info": "INFO   "}


def _label(a_id: str, project: Project) -> str:
    a = project.artifacts.get(a_id)
    if a is None:
        return a_id
    lvl = f" [{a.integrity}]" if a.integrity else ""
    return f"{a.id}{lvl} {a.title}"


def chain(path: list[tuple[str, str]]) -> str:
    parts: list[str] = []
    for node, relation in path:
        parts.append(f" -{relation}-> {node}" if relation else node)
    return "".join(parts)


# -- check ----------------------------------------------------------------


def check_text(project: Project, findings: list[Finding], cov: Coverage, markdown: bool = False) -> str:
    sector = get_sector(project.sector)
    counts = {s: sum(1 for f in findings if f.severity == s) for s in ("error", "warning", "info")}
    lines: list[str] = []
    h1, h2 = ("# ", "## ") if markdown else ("", "")
    lines.append(f"{h1}Safety case check: {project.name}")
    lines.append(f"Sector: {sector.label} ({sector.standards})")
    lines.append("")
    lines.append(f"{h2}Coverage")
    lines.append(
        f"- Hazards with a mitigating requirement: {cov.hazards_mitigated}/{cov.hazards} "
        f"({Coverage.pct(cov.hazards_mitigated, cov.hazards)}%)"
    )
    lines.append(
        f"- Lowest-level requirements with a test: {cov.leaf_requirements_verified}/{cov.leaf_requirements} "
        f"({Coverage.pct(cov.leaf_requirements_verified, cov.leaf_requirements)}%)"
    )
    lines.append(
        f"- Tests passing on the current version: {cov.tests_current_pass}/{cov.tests} "
        f"({Coverage.pct(cov.tests_current_pass, cov.tests)}%)"
    )
    lines.append("")
    lines.append(f"{h2}Findings: {counts['error']} errors, {counts['warning']} warnings, {counts['info']} info")
    if not findings:
        lines.append("No gaps found.")
    for f in findings:
        if markdown:
            lines.append(f"- **{f.severity.upper()}** `{f.artifact}` {f.message} _({f.rule})_")
            for r in f.refs:
                lines.append(f"  - see {r}")
        else:
            lines.append(f"{ICON.get(f.severity, '')}{f.artifact:<10} {f.message}  [{f.rule}]")
            for r in f.refs:
                lines.append(f"{'':18} see {r}")
    lines.append("")
    lines.append("Clause references are pointers; confirm them against your licensed edition.")
    return "\n".join(lines)


def check_json(project: Project, findings: list[Finding], cov: Coverage) -> str:
    return json.dumps(
        {"project": project.name, "sector": project.sector, "coverage": asdict(cov), "findings": [asdict(f) for f in findings]},
        indent=2,
    )


# -- impact ---------------------------------------------------------------


def _impact_section(title: str, items: list[ImpactItem], project: Project, markdown: bool) -> list[str]:
    if not items:
        return []
    out = [("## " if markdown else "") + f"{title} ({len(items)})"]
    for it in items:
        head = _label(it.id, project) if it.kind != "file" else it.id
        if markdown:
            out.append(f"- **{head}**: {it.note}" if it.note else f"- **{head}**")
            out.append(f"  - why: `{chain(it.path)}`")
        else:
            out.append(f"  {head}")
            if it.note:
                out.append(f"      {it.note}")
            if len(it.path) > 1:
                out.append(f"      why: {chain(it.path)}")
    out.append("")
    return out


def impact_text(project: Project, rep: ImpactReport, markdown: bool = False) -> str:
    lines: list[str] = [("# " if markdown else "") + f"Change impact: {project.name}", ""]
    if rep.empty:
        lines.append("Nothing in the safety case is affected by the given changes.")
    if rep.highest_integrity:
        lines.append(f"Highest integrity level touched: {rep.highest_integrity}")
        lines.append("")
    lines += _impact_section("Changed", rep.changed, project, markdown)
    lines += _impact_section("Hazards whose safety argument is affected", rep.hazards, project, markdown)
    lines += _impact_section("Requirements to review", rep.requirements, project, markdown)
    lines += _impact_section("Components to re-inspect", rep.components, project, markdown)
    lines += _impact_section("Tests to re-run", rep.tests, project, markdown)
    if rep.untraced:
        lines.append(("## " if markdown else "") + "Untraced changes")
        for f in rep.untraced:
            lines.append(f"  {f}: belongs to no component, so its safety relevance is unknown")
        lines.append("")
    if rep.removed:
        lines.append(("## " if markdown else "") + "Removed artifacts")
        for a in rep.removed:
            lines.append(f"  {a}: deleted; check nothing relied on it")
        lines.append("")
    if rep.unknown:
        lines.append(("## " if markdown else "") + "Not found in the project")
        for u in rep.unknown:
            lines.append(f"  {u}")
        lines.append("")
    if rep.refs and not rep.empty:
        lines.append("Process references: " + "; ".join(rep.refs))
    return "\n".join(lines).rstrip() + "\n"


def impact_json(project: Project, rep: ImpactReport) -> str:
    data = asdict(rep)
    return json.dumps({"project": project.name, **data}, indent=2)


# -- trace ----------------------------------------------------------------


def trace_text(project: Project, g: TraceGraph, aid: str) -> str:
    a = project.artifacts[aid]
    lines: list[str] = []

    def result_tag(t: str) -> str:
        res = project.latest_result(t)
        if res is None:
            return "no result"
        if res.status == "fail":
            return "FAILED"
        return "pass" if res.fingerprint == g.fingerprint(t) else "pass, STALE"

    def down(req: str, depth: int, seen: set[str]) -> None:
        pad = "  " * depth
        for c in g.allocated_to.get(req, []):
            files = ", ".join(g.files_of.get(c, [])) or "no files"
            lines.append(f"{pad}allocated to {_label(c, project)} ({files})")
        for t in g.verified_by.get(req, []):
            lines.append(f"{pad}verified by {_label(t, project)} [{result_tag(t)}]")
        for ch in g.children.get(req, []):
            if ch in seen:
                continue
            seen.add(ch)
            lines.append(f"{pad}refined by {_label(ch, project)}")
            down(ch, depth + 1, seen)

    def up(req: str) -> None:
        for anc in [req, *g.ancestors(req)]:
            for h in g.mitigates.get(anc, []):
                lines.append(f"  serves hazard {_label(h, project)} (via {anc})")
        for p in g.ancestors(req):
            lines.append(f"  refines {_label(p, project)}")

    lines.append(_label(aid, project) + f"  ({a.kind})")
    if a.text:
        lines.append(f"  \"{a.text}\"")
    if a.kind == "hazard":
        for r in g.mitigated_by.get(aid, []):
            lines.append(f"  mitigated by {_label(r, project)}")
            down(r, 2, {r})
        if not g.mitigated_by.get(aid):
            lines.append("  NOT MITIGATED by any requirement")
    elif a.kind == "requirement":
        up(aid)
        down(aid, 1, {aid})
    elif a.kind == "component":
        for f in g.files_of.get(aid, []):
            lines.append(f"  file {f}")
        for r in g.realises.get(aid, []):
            lines.append(f"  realises {_label(r, project)}")
            for h in g.hazards_of(r):
                lines.append(f"    serves hazard {_label(h, project)}")
    elif a.kind == "test":
        lines.append(f"  result: {result_tag(aid)}")
        for r in g.verifies.get(aid, []):
            lines.append(f"  verifies {_label(r, project)}")
            for h in g.hazards_of(r):
                lines.append(f"    serves hazard {_label(h, project)}")
    return "\n".join(lines)


# -- export ---------------------------------------------------------------


def mermaid(project: Project, g: TraceGraph) -> str:
    def nid(x: str) -> str:
        return "n_" + "".join(ch if ch.isalnum() else "_" for ch in x)

    shapes = {"hazard": ("{{", "}}"), "requirement": ("[", "]"), "component": ("[[", "]]"), "test": ("([", "])")}
    lines = ["flowchart LR"]
    for a in sorted(project.artifacts.values(), key=lambda x: x.id):
        o, c = shapes[a.kind]
        lvl = f"<br/>{a.integrity}" if a.integrity else ""
        lines.append(f'  {nid(a.id)}{o}"{a.id}{lvl}"{c}')
    for r, hs in g.mitigates.items():
        for h in hs:
            lines.append(f"  {nid(r)} -->|mitigates| {nid(h)}")
    for r, ps in g.parents.items():
        for p in ps:
            lines.append(f"  {nid(r)} -->|refines| {nid(p)}")
    for r, cs in g.allocated_to.items():
        for c in cs:
            lines.append(f"  {nid(r)} -->|allocated to| {nid(c)}")
    for t, rs in g.verifies.items():
        for r in rs:
            lines.append(f"  {nid(t)} -->|verifies| {nid(r)}")
    return "\n".join(lines) + "\n"


# -- hazard suggestions ---------------------------------------------------


def suggestions_text(project: Project, suggestions, markdown: bool = False, show_covered: bool = True) -> str:
    h1, h2 = ("# ", "## ") if markdown else ("", "")
    missing = [s for s in suggestions if s.status == "missing"]
    covered = [s for s in suggestions if s.status == "covered"]
    lines = [f"{h1}Hazard suggestions from public recalls: {project.name}", ""]
    lines.append(
        f"{len(missing)} failure themes appear in relevant recalls but in none of the project's hazards. "
        "Each is a question for the hazard analysis, not a verdict."
    )
    lines.append("")

    def block(s) -> None:
        sectors = ", ".join(f"{k} {v}" for k, v in s.by_sector.items() if v)
        lines.append(f"{h2}{s.label}  ({s.incidents} recalls: {sectors})")
        if s.covered_by:
            lines.append(f"  covered by hazards: {', '.join(s.covered_by)}")
        elif s.mentioned_in:
            lines.append(f"  mentioned in requirements {', '.join(s.mentioned_in)} but in no hazard")
        for e in s.examples:
            desc = " ".join((e.problem if e.source == "cpsc" else e.description).split())
            desc = desc[:180] + ("..." if len(desc) > 180 else "")
            why = s.matched.get(e.key, "")
            tag = f' (matched "{why}")' if why else ""
            if markdown:
                lines.append(f"- [{e.source.upper()} {e.id}]({e.url}) ({e.date}){tag} {desc}")
            else:
                lines.append(f"  - [{e.source.upper()} {e.id}, {e.date}]{tag} {desc}")
                lines.append(f"    {e.url}")
        lines.append("")

    if missing:
        lines.append(f"{h2}Not covered by any hazard" if markdown else "NOT COVERED BY ANY HAZARD")
        lines.append("")
        for s in missing:
            block(s)
    if show_covered and covered:
        lines.append(f"{h2}Covered, and confirmed by field data" if markdown else "COVERED, AND CONFIRMED BY FIELD DATA")
        lines.append("")
        for s in covered:
            sectors = ", ".join(f"{k} {v}" for k, v in s.by_sector.items() if v)
            lines.append(f"  {s.label}: {', '.join(s.covered_by)}  ({s.incidents} recalls: {sectors})")
    return "\n".join(lines).rstrip() + "\n"


def suggestions_json(project: Project, suggestions) -> str:
    out = []
    for s in suggestions:
        d = asdict(s)
        d["examples"] = [asdict(e) for e in s.examples]
        out.append(d)
    return json.dumps({"project": project.name, "suggestions": out}, indent=2)


# -- related public regulations ---------------------------------------------


def related_text(project: Project, related: dict[str, list]) -> str:
    lines = [f"Public regulation clauses related to each hazard: {project.name}", ""]
    for hid, hits in related.items():
        lines.append(_label(hid, project))
        if not hits:
            lines.append("  (no clearly related clause in the library)")
        for c, score in hits:
            text = c.text[:160] + ("..." if len(c.text) > 160 else "")
            lines.append(f"  {c.citation}  (score {score:.1f})")
            lines.append(f"      {text}")
            lines.append(f"      {c.url}")
        lines.append("")
    lines.append("Retrieved by keyword relevance; an engineer decides whether each clause applies.")
    return "\n".join(lines)
