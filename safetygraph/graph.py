"""Traceability graph over a project: hazards, requirements, components, code files, tests."""

from __future__ import annotations

import hashlib
from collections import defaultdict, deque

from .model import Artifact, Project


class TraceGraph:
    def __init__(self, project: Project):
        self.project = project
        self.art = project.artifacts
        self.parents: dict[str, list[str]] = defaultdict(list)  # req -> parent reqs
        self.children: dict[str, list[str]] = defaultdict(list)
        self.mitigates: dict[str, list[str]] = defaultdict(list)  # req -> hazards
        self.mitigated_by: dict[str, list[str]] = defaultdict(list)
        self.allocated_to: dict[str, list[str]] = defaultdict(list)  # req -> components
        self.realises: dict[str, list[str]] = defaultdict(list)  # component -> reqs
        self.files_of: dict[str, list[str]] = defaultdict(list)  # component -> files
        self.components_of_file: dict[str, list[str]] = defaultdict(list)
        self.verifies: dict[str, list[str]] = defaultdict(list)  # test -> reqs
        self.verified_by: dict[str, list[str]] = defaultdict(list)

        def ok(target: str, kind: str) -> bool:
            return target in self.art and self.art[target].kind == kind

        for a in sorted(self.art.values(), key=lambda x: x.id):
            if a.kind == "requirement":
                for p in a.link("derives_from"):
                    if ok(p, "requirement") and p != a.id:
                        self.parents[a.id].append(p)
                        self.children[p].append(a.id)
                for h in a.link("mitigates"):
                    if ok(h, "hazard"):
                        self.mitigates[a.id].append(h)
                        self.mitigated_by[h].append(a.id)
                for c in a.link("allocated_to"):
                    if ok(c, "component"):
                        self.allocated_to[a.id].append(c)
                        self.realises[c].append(a.id)
            elif a.kind == "component":
                for f in a.files:
                    self.files_of[a.id].append(f)
                    self.components_of_file[f].append(a.id)
            elif a.kind == "test":
                for r in a.link("verifies"):
                    if ok(r, "requirement"):
                        self.verifies[a.id].append(r)
                        self.verified_by[r].append(a.id)

    # -- traversal -------------------------------------------------------

    @staticmethod
    def _closure(start: str, step: dict[str, list[str]]) -> list[str]:
        """Nodes reachable from start (excluded), breadth first. Safe on cycles."""
        out: list[str] = []
        visited = {start}
        queue = deque([start])
        while queue:
            node = queue.popleft()
            for nxt in step.get(node, []):
                if nxt not in visited:
                    visited.add(nxt)
                    out.append(nxt)
                    queue.append(nxt)
        return out

    def ancestors(self, req: str) -> list[str]:
        return self._closure(req, self.parents)

    def descendants(self, req: str) -> list[str]:
        return self._closure(req, self.children)

    def is_leaf(self, req: str) -> bool:
        return not self.children.get(req)

    def hazards_of(self, req: str) -> list[str]:
        """Hazards a requirement serves, directly or through its parents."""
        out: list[str] = []
        for r in [req, *self.ancestors(req)]:
            for h in self.mitigates.get(r, []):
                if h not in out:
                    out.append(h)
        return out

    def get(self, aid: str) -> Artifact | None:
        return self.art.get(aid)

    # -- evidence fingerprints ------------------------------------------

    def fingerprint(self, test_id: str) -> str:
        """Hash of everything a test result vouches for.

        Covers the test itself, the requirements it verifies (and everything
        refined from them), and the source files of the components those
        requirements are allocated to. If any of that changes, the stored
        result no longer matches and the evidence is stale.
        """
        test = self.art[test_id]
        reqs: set[str] = set()
        for r in self.verifies.get(test_id, []):
            reqs.add(r)
            reqs.update(self.descendants(r))
        h = hashlib.sha256()
        h.update(f"test|{test.id}|{test.title}|{test.text}\n".encode())
        files: set[str] = set()
        for rid in sorted(reqs):
            r = self.art[rid]
            h.update(f"req|{r.id}|{r.title}|{r.text}|{r.integrity}\n".encode())
            for c in self.allocated_to.get(rid, []):
                files.update(self.files_of.get(c, []))
        for f in sorted(files):
            path = self.project.root / f
            h.update(f"file|{f}\n".encode())
            h.update(path.read_bytes() if path.is_file() else b"<missing>")
        return h.hexdigest()[:16]
