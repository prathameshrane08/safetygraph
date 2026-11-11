"""Compare two versions of a project: which artifacts and source files changed."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from .model import Project


@dataclass
class ProjectDiff:
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    modified: list[str] = field(default_factory=list)
    files_changed: list[str] = field(default_factory=list)
    files_added: list[str] = field(default_factory=list)
    files_removed: list[str] = field(default_factory=list)

    @property
    def changed_items(self) -> list[str]:
        """Inputs for impact analysis on the new version."""
        return [*self.modified, *self.added, *self.files_changed, *self.files_added]

    @property
    def empty(self) -> bool:
        return not (self.added or self.removed or self.modified or self.files_changed or self.files_added or self.files_removed)


def _file_hash(project: Project, rel: str) -> str | None:
    path = project.root / rel
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tracked_files(project: Project) -> set[str]:
    return {f for a in project.of_kind("component") for f in a.files}


def diff_projects(old: Project, new: Project) -> ProjectDiff:
    d = ProjectDiff()
    for aid in sorted(new.artifacts):
        if aid not in old.artifacts:
            d.added.append(aid)
        elif new.artifacts[aid].comparable() != old.artifacts[aid].comparable():
            d.modified.append(aid)
    d.removed = sorted(a for a in old.artifacts if a not in new.artifacts)

    old_files, new_files = _tracked_files(old), _tracked_files(new)
    for f in sorted(old_files | new_files):
        before = _file_hash(old, f) if f in old_files or (old.root / f).is_file() else None
        after = _file_hash(new, f)
        if before is None and after is not None:
            d.files_added.append(f)
        elif before is not None and after is None:
            d.files_removed.append(f)
        elif before != after:
            d.files_changed.append(f)
    return d
