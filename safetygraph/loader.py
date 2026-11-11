"""Load a project folder (YAML or CSV per artifact kind) into a Project."""

from __future__ import annotations

import csv
import re
from pathlib import Path

import yaml

from .model import KINDS, LINK_FIELDS, Artifact, Finding, Project, Result
from .sectors import get_sector

PLURAL = {"hazard": "hazards", "requirement": "requirements", "component": "components", "test": "tests"}
CORE_FIELDS = {"id", "title", "text", "integrity", "files"}


class ProjectError(Exception):
    pass


def _split(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        items = value
    else:
        items = re.split(r"[;,\n]", str(value))
    return [str(v).strip() for v in items if str(v).strip()]


def _read_yaml_list(path: Path, key: str) -> list[dict]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if isinstance(data, dict):
        data = data.get(key) or []
    if not isinstance(data, list):
        raise ProjectError(f"{path.name}: expected a list under '{key}'")
    for i, row in enumerate(data):
        if not isinstance(row, dict):
            raise ProjectError(f"{path.name}: entry {i + 1} is not a mapping")
    return data


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in row.items() if k} for row in rows]


def _rows_for(root: Path, kind: str) -> tuple[list[dict], str]:
    plural = PLURAL[kind]
    for ext in ("yaml", "yml"):
        path = root / f"{plural}.{ext}"
        if path.exists():
            return _read_yaml_list(path, plural), path.name
    path = root / f"{plural}.csv"
    if path.exists():
        return _read_csv(path), path.name
    return [], ""


def load_project(root: str | Path) -> Project:
    root = Path(root).resolve()
    meta_path = root / "project.yaml"
    if not meta_path.exists():
        raise ProjectError(f"no project.yaml in {root}")
    meta = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
    if "sector" not in meta:
        raise ProjectError("project.yaml must set 'sector' (automotive, medical or energy)")
    try:
        sector = get_sector(str(meta["sector"]))
    except ValueError as exc:
        raise ProjectError(str(exc)) from None

    artifacts: dict[str, Artifact] = {}
    findings: list[Finding] = []

    for kind in KINDS:
        rows, source = _rows_for(root, kind)
        for row in rows:
            aid = str(row.get("id", "") or "").strip()
            if not aid:
                findings.append(Finding("invalid_entry", "error", "-", f"{source}: entry without an id"))
                continue
            if aid in artifacts:
                findings.append(
                    Finding("duplicate_id", "error", aid, f"id used twice ({artifacts[aid].source} and {source})")
                )
                continue
            title = str(row.get("title", "") or "").strip()
            if not title:
                findings.append(Finding("invalid_entry", "warning", aid, "missing title"))

            integrity, level = None, None
            raw_integrity = row.get("integrity")
            if raw_integrity not in (None, ""):
                parsed = sector.parse(raw_integrity)
                if parsed is None:
                    findings.append(
                        Finding(
                            "invalid_integrity",
                            "error",
                            aid,
                            f"'{raw_integrity}' is not a {sector.label} integrity level "
                            f"(expected one of: {', '.join(sector.levels)})",
                        )
                    )
                else:
                    integrity, level = parsed

            links = {name: _split(row.get(name)) for name in LINK_FIELDS[kind]}
            attrs = {
                k: v
                for k, v in row.items()
                if k not in CORE_FIELDS and k not in LINK_FIELDS[kind] and v not in (None, "")
            }
            artifacts[aid] = Artifact(
                id=aid,
                kind=kind,
                title=title,
                text=" ".join(str(row.get("text", "") or "").split()),
                integrity=integrity,
                level=level,
                links={k: v for k, v in links.items() if v},
                files=[f.replace("\\", "/") for f in _split(row.get("files"))] if kind == "component" else [],
                attrs=attrs,
                source=source,
            )

    # Links must point at existing artifacts of the right kind.
    for art in artifacts.values():
        for name, target_kind in LINK_FIELDS[art.kind].items():
            for target in art.link(name):
                other = artifacts.get(target)
                if other is None:
                    findings.append(
                        Finding("dangling_reference", "error", art.id, f"{name} -> '{target}' does not exist")
                    )
                elif other.kind != target_kind:
                    findings.append(
                        Finding(
                            "dangling_reference",
                            "error",
                            art.id,
                            f"{name} -> '{target}' is a {other.kind}, expected a {target_kind}",
                        )
                    )

    results: list[Result] = []
    results_path = root / "results.yaml"
    if results_path.exists():
        for row in _read_yaml_list(results_path, "results"):
            test = str(row.get("test", "") or "").strip()
            status = str(row.get("status", "") or "").strip().lower()
            if test not in artifacts or artifacts[test].kind != "test":
                findings.append(Finding("dangling_reference", "error", test or "-", "result for an unknown test"))
                continue
            if status not in ("pass", "fail"):
                findings.append(Finding("invalid_entry", "error", test, f"result status '{status}' is not pass/fail"))
                continue
            results.append(
                Result(
                    test=test,
                    status=status,
                    date=str(row.get("date", "") or ""),
                    fingerprint=str(row.get("fingerprint", "") or ""),
                    note=str(row.get("note", "") or ""),
                )
            )

    return Project(
        root=root,
        name=str(meta.get("name", root.name)),
        sector=sector.key,
        artifacts=artifacts,
        results=results,
        load_findings=findings,
    )
