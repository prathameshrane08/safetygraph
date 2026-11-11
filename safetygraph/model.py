"""Core data model: artifacts, test results, findings and the loaded project."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

KINDS = ("hazard", "requirement", "component", "test")

# Link fields each kind may carry, and the kind each link must point to.
LINK_FIELDS: dict[str, dict[str, str]] = {
    "hazard": {},
    "requirement": {
        "mitigates": "hazard",
        "derives_from": "requirement",
        "allocated_to": "component",
    },
    "component": {},
    "test": {"verifies": "requirement"},
}

SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


@dataclass
class Artifact:
    id: str
    kind: str
    title: str
    text: str = ""
    integrity: str | None = None  # canonical label, e.g. "ASIL D", "SIL 3", "Class C"
    level: int | None = None  # rank used for comparisons within one sector
    links: dict[str, list[str]] = field(default_factory=dict)
    files: list[str] = field(default_factory=list)  # components only, relative to project root
    attrs: dict = field(default_factory=dict)
    source: str = ""

    def link(self, name: str) -> list[str]:
        return self.links.get(name, [])

    def comparable(self) -> dict:
        """Fields that define the artifact's content (used for diffing)."""
        return {
            "kind": self.kind,
            "title": self.title,
            "text": self.text,
            "integrity": self.integrity,
            "links": {k: sorted(v) for k, v in sorted(self.links.items()) if v},
            "files": sorted(self.files),
            "attrs": self.attrs,
        }


@dataclass
class Result:
    test: str
    status: str  # "pass" or "fail"
    date: str = ""
    fingerprint: str = ""
    note: str = ""


@dataclass
class Finding:
    rule: str
    severity: str  # "error" | "warning" | "info"
    artifact: str
    message: str
    refs: list[str] = field(default_factory=list)


@dataclass
class Project:
    root: Path
    name: str
    sector: str
    artifacts: dict[str, Artifact]
    results: list[Result]
    load_findings: list[Finding] = field(default_factory=list)

    def of_kind(self, kind: str) -> list[Artifact]:
        return [a for a in self.artifacts.values() if a.kind == kind]

    def latest_result(self, test_id: str) -> Result | None:
        found = [r for r in self.results if r.test == test_id]
        return found[-1] if found else None
