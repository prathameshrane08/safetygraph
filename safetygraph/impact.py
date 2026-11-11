"""Change impact analysis: what a change touches, and why.

Given changed source files or artifact ids, walk the traceability graph and
report the requirements to review, components to re-inspect, hazards whose
safety argument is affected and tests to re-run. Every item carries the trace
path that put it on the list.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .graph import TraceGraph
from .model import Project
from .sectors import get_sector


@dataclass
class ImpactItem:
    id: str
    kind: str
    title: str
    integrity: str | None
    role: str  # changed | review | context | at_risk | rerun
    path: list[tuple[str, str]]  # [(node, relation from previous node)], first relation is ""
    note: str = ""


@dataclass
class ImpactReport:
    changed: list[ImpactItem] = field(default_factory=list)
    requirements: list[ImpactItem] = field(default_factory=list)
    components: list[ImpactItem] = field(default_factory=list)
    hazards: list[ImpactItem] = field(default_factory=list)
    tests: list[ImpactItem] = field(default_factory=list)
    untraced: list[str] = field(default_factory=list)  # files that belong to no component
    unknown: list[str] = field(default_factory=list)  # ids/paths that are not in the project
    removed: list[str] = field(default_factory=list)  # artifacts deleted (baseline diffs)
    highest_integrity: str | None = None
    refs: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.changed or self.untraced or self.removed)


def _resolve(project: Project, g: TraceGraph, item: str) -> tuple[str, str] | None:
    """Return (node, kind) for an artifact id or a file path, else None."""
    if item in project.artifacts:
        return item, project.artifacts[item].kind
    candidates: list[str] = []
    p = Path(item)
    try:  # absolute, or relative to the current directory
        candidates.append(p.resolve().relative_to(project.root).as_posix())
    except ValueError:
        pass
    if not p.is_absolute():  # relative to the project root
        candidates.append(item.replace("\\", "/").removeprefix("./"))
    for c in candidates:
        if c in g.components_of_file:
            return c, "file"
    for c in candidates:
        if (project.root / c).is_file():
            return c, "untraced"
    return None


def analyse_impact(project: Project, changed: list[str], graph: TraceGraph | None = None) -> ImpactReport:
    g = graph or TraceGraph(project)
    sector = get_sector(project.sector)
    report = ImpactReport(refs=sector.refs_for("change_impact"))

    pred: dict[str, tuple[str, str] | None] = {}

    def visit(node: str, prev: str | None, relation: str) -> None:
        if node not in pred:
            pred[node] = (prev, relation) if prev is not None else None

    def path_to(node: str) -> list[tuple[str, str]]:
        steps: list[tuple[str, str]] = []
        cur: str | None = node
        guard = 0
        while cur is not None and guard < 1000:
            link = pred.get(cur)
            steps.append((cur, link[1] if link else ""))
            cur = link[0] if link else None
            guard += 1
        steps.reverse()
        return steps

    direct: list[str] = []  # requirements directly affected, in discovery order
    test_seeds: list[str] = []
    seeds: list[tuple[str, str]] = []

    for raw in changed:
        resolved = _resolve(project, g, raw)
        if resolved is None:
            report.unknown.append(raw)
            continue
        node, kind = resolved
        if kind == "untraced":
            if node not in report.untraced:
                report.untraced.append(node)
            continue
        if node in pred:
            continue
        visit(node, None, "")
        seeds.append((node, kind))

    def add_direct(req: str) -> None:
        if req not in direct:
            direct.append(req)

    def add_with_descendants(req: str) -> None:
        add_direct(req)
        for d in g.descendants(req):
            # record the chain parent -> child for explanation
            for p in g.parents.get(d, []):
                if p in pred:
                    visit(d, p, "refined by")
                    break
            add_direct(d)

    for node, kind in seeds:
        if kind == "file":
            for c in g.components_of_file[node]:
                visit(c, node, "is part of")
                for r in g.realises.get(c, []):
                    visit(r, c, "realises")
                    add_direct(r)
        elif kind == "component":
            for r in g.realises.get(node, []):
                visit(r, node, "realises")
                add_direct(r)
        elif kind == "requirement":
            add_with_descendants(node)
        elif kind == "hazard":
            for r in g.mitigated_by.get(node, []):
                visit(r, node, "mitigated by")
                add_with_descendants(r)
        elif kind == "test":
            test_seeds.append(node)
            for r in g.verifies.get(node, []):
                visit(r, node, "verifies")

    # Parents of directly affected requirements: their argument rests on the change.
    upward: list[str] = list(direct)
    queue = list(direct)
    while queue:
        r = queue.pop(0)
        for p in g.parents.get(r, []):
            visit(p, r, "refines")
            if p not in upward:
                upward.append(p)
                queue.append(p)

    hazards: list[str] = []
    for node, kind in seeds:
        if kind == "hazard":
            hazards.append(node)
    for r in upward:
        for h in g.mitigates.get(r, []):
            visit(h, r, "mitigates")
            if h not in hazards:
                hazards.append(h)

    components: list[str] = []
    for node, kind in seeds:
        if kind == "component":
            components.append(node)
        elif kind == "file":
            components.extend(c for c in g.components_of_file[node] if c not in components)
    for r in direct:
        for c in g.allocated_to.get(r, []):
            visit(c, r, "allocated to")
            if c not in components:
                components.append(c)

    tests: list[str] = list(test_seeds)
    for r in upward:
        for t in g.verified_by.get(r, []):
            visit(t, r, "verified by")
            if t not in tests:
                tests.append(t)

    seed_ids = {n for n, _ in seeds}

    def item(aid: str, role: str, note: str = "") -> ImpactItem:
        a = project.artifacts[aid]
        return ImpactItem(aid, a.kind, a.title, a.integrity, role, path_to(aid), note)

    for node, kind in seeds:
        if kind == "file":
            report.changed.append(ImpactItem(node, "file", "", None, "changed", [(node, "")]))
        else:
            report.changed.append(item(node, "changed"))

    direct_set = set(direct)
    for r in upward:
        if r in seed_ids:
            continue
        if r in direct_set:
            report.requirements.append(item(r, "review", "directly affected: re-check it still holds"))
        else:
            report.requirements.append(item(r, "context", "parent: confirm the refinement still satisfies it"))
    for c in components:
        if c not in seed_ids:
            report.components.append(item(c, "review", "re-inspect design/implementation against its requirements"))
    for h in hazards:
        if h not in seed_ids:
            report.hazards.append(item(h, "at_risk", "safety argument depends on the change"))
    for t in tests:
        res = project.latest_result(t)
        if res is None:
            note = "no result recorded yet"
        elif res.status == "fail":
            note = f"last result FAILED ({res.date or 'undated'})"
        else:
            note = f"last passed {res.date or 'undated'}; result will no longer count as evidence"
        it = item(t, "rerun", note)
        report.tests.append(it)

    levels = [
        project.artifacts[i].level
        for i in [*seed_ids, *direct, *hazards]
        if i in project.artifacts and project.artifacts[i].level is not None
    ]
    if levels:
        report.highest_integrity = sector.label_for(max(levels))
    return report
