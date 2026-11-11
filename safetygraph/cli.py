"""Command line interface: safetygraph <command> ..."""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

import yaml

from . import report
from .checks import coverage, run_checks
from .diff import diff_projects
from .graph import TraceGraph
from .impact import analyse_impact
from .loader import ProjectError, load_project


def _emit(text: str, out: str | None) -> None:
    if out:
        Path(out).write_text(text, encoding="utf-8")
        print(f"wrote {out}")
    else:
        print(text)


def cmd_check(args) -> int:
    project = load_project(args.project)
    g = TraceGraph(project)
    findings = run_checks(project, g)
    cov = coverage(project, g)
    if args.format == "json":
        _emit(report.check_json(project, findings, cov), args.out)
    else:
        _emit(report.check_text(project, findings, cov, markdown=args.format == "md"), args.out)
    if args.explain:
        _explain(project, findings, args.model)
    errors = sum(1 for f in findings if f.severity == "error")
    return 1 if errors and args.strict else 0


def _explain(project, findings, model_name) -> None:
    from . import llm

    try:
        model = llm.pick_model(model_name)
    except llm.LLMUnavailable as exc:
        print(f"\n(explanations skipped: {exc})")
        return
    items = []
    for n, f in enumerate(findings, 1):
        a = project.artifacts.get(f.artifact)
        items.append(
            {
                "id": f"F{n}",
                "rule": f.rule,
                "artifact": f.artifact,
                "message": f.message,
                "context": f"{a.kind}: {a.title}. {a.text}".strip() if a else "",
            }
        )
    print(f"\nExplanations (local model {model}; the findings above are computed and authoritative)")
    explained = llm.explain_findings(items, model)
    for it in items:
        e = explained.get(it["id"])
        if not e:
            print(f"  {it['artifact']}: (no explanation returned)")
            continue
        print(f"  {it['artifact']}: {e['why']}")
        if e["next_step"]:
            print(f"      next step: {e['next_step']}")


def cmd_regs_fetch(args) -> int:
    from .regs import fetch_all

    print("fetching public regulations from eCFR ...")
    done = fetch_all(only=args.only or None)
    return 0 if done else 1


def _library():
    from .regs import RegLibrary

    lib = RegLibrary.load()
    if not len(lib):
        print("regulation library is empty: run `safetygraph regs fetch` first", file=sys.stderr)
    return lib


def cmd_regs_search(args) -> int:
    lib = _library()
    if not len(lib):
        return 2
    hits = lib.search(" ".join(args.query), k=args.k, sector=args.sector)
    if not hits:
        print("no matching clauses")
    for c, s in hits:
        print(f"{c.citation}  (score {s:.1f})  {c.heading}")
        if c.context:
            print(f"    part of: {c.context[:140]}")
        print(f"    {c.text[:300]}")
        print(f"    {c.url}")
    return 0


def cmd_regs_related(args) -> int:
    lib = _library()
    if not len(lib):
        return 2
    project = load_project(args.project)
    ids = [args.id] if args.id else sorted(a.id for a in project.of_kind("hazard"))
    related = {}
    for hid in ids:
        a = project.artifacts.get(hid)
        if a is None:
            print(f"unknown id: {hid}", file=sys.stderr)
            return 2
        related[hid] = lib.search(f"{a.title} {a.text}", k=args.k, sector=project.sector, min_score=args.min_score)
    print(report.related_text(project, related))
    return 0


def cmd_ask(args) -> int:
    from . import llm

    lib = _library()
    if not len(lib):
        return 2
    question = " ".join(args.question)
    hits = [c for c, _ in lib.search(question, k=args.k, sector=args.sector)]
    if not hits:
        print("NOT FOUND: no clause in the regulation library matches this question.")
        return 0
    if not args.no_llm:
        try:
            model = llm.pick_model(args.model)
            text, valid, invalid = llm.answer(question, hits, model)
            print(text)
            if invalid:
                print(f"\n(warning: the model cited passages that were not provided: {invalid})")
            print(f"\nSources (answer by local model {model}, grounded only in these clauses):")
            shown = set()
            for n in valid:
                c = hits[n - 1]
                if c.citation not in shown:
                    shown.add(c.citation)
                    print(f"  [{n}] {c.citation}  {c.url}")
            if not valid:
                print("  (none cited)")
            return 0
        except llm.LLMUnavailable as exc:
            print(f"(model unavailable: {exc}; showing the matching clauses instead)\n")
    for n, c in enumerate(hits, 1):
        print(f"[{n}] {c.citation}: {c.text[:300]}")
        print(f"    {c.url}")
    return 0


def cmd_library_fetch(args) -> int:
    from .incidents import fetch_library

    print("fetching public recall data ...")
    counts = fetch_library(sources=args.source or None)
    return 0 if counts else 1


def cmd_suggest(args) -> int:
    from .incidents import load_library
    from .themes import suggest

    incidents = load_library()
    if not incidents:
        print("incident library is empty: run `safetygraph library fetch` first", file=sys.stderr)
        return 2
    project = load_project(args.project)
    sugg = suggest(project, incidents, min_incidents=args.min)
    if args.format == "json":
        _emit(report.suggestions_json(project, sugg), args.out)
    else:
        _emit(report.suggestions_text(project, sugg, markdown=args.format == "md"), args.out)
    return 0


def cmd_html(args) -> int:
    from .html import build_html

    project = load_project(args.project)
    out = args.out or str(Path(args.project) / "safetygraph-report.html")
    Path(out).write_text(build_html(project), encoding="utf-8")
    print(f"wrote {out}")
    return 0


def cmd_impact(args) -> int:
    project = load_project(args.project)
    changed = list(args.changed or [])
    removed: list[str] = []
    if args.baseline:
        d = diff_projects(load_project(args.baseline), project)
        changed += d.changed_items
        removed = d.removed + d.files_removed
    if not changed and not removed:
        print("nothing to analyse: pass changed files/ids, or --baseline OLD_PROJECT_DIR", file=sys.stderr)
        return 2
    rep = analyse_impact(project, changed)
    rep.removed = removed
    if args.format == "json":
        _emit(report.impact_json(project, rep), args.out)
    else:
        _emit(report.impact_text(project, rep, markdown=args.format == "md"), args.out)
    return 0


def cmd_diff(args) -> int:
    d = diff_projects(load_project(args.old), load_project(args.new))
    if d.empty:
        print("no differences")
        return 0
    for label, items in (
        ("added", d.added),
        ("removed", d.removed),
        ("modified", d.modified),
        ("source changed", d.files_changed),
        ("source added", d.files_added),
        ("source removed", d.files_removed),
    ):
        for i in items:
            print(f"{label:<15} {i}")
    return 0


def cmd_trace(args) -> int:
    project = load_project(args.project)
    if args.id not in project.artifacts:
        print(f"unknown id: {args.id}", file=sys.stderr)
        return 2
    print(report.trace_text(project, TraceGraph(project), args.id))
    return 0


def cmd_record(args) -> int:
    project = load_project(args.project)
    t = project.artifacts.get(args.test)
    if t is None or t.kind != "test":
        print(f"unknown test: {args.test}", file=sys.stderr)
        return 2
    fp = TraceGraph(project).fingerprint(args.test)
    path = project.root / "results.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None
    rows = (data.get("results") if isinstance(data, dict) else data) or []
    entry = {"test": args.test, "status": args.status, "date": args.date or dt.date.today().isoformat(), "fingerprint": fp}
    if args.note:
        entry["note"] = args.note
    rows.append(entry)
    path.write_text(yaml.safe_dump({"results": rows}, sort_keys=False, allow_unicode=True), encoding="utf-8")
    print(f"recorded {args.test} {args.status} (fingerprint {fp})")
    return 0


def cmd_export(args) -> int:
    project = load_project(args.project)
    _emit(report.mermaid(project, TraceGraph(project)), args.out)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="safetygraph", description="Traceability and change impact for safety-critical projects.")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="find gaps in the safety case")
    c.add_argument("project")
    c.add_argument("--format", choices=["text", "md", "json"], default="text")
    c.add_argument("--out")
    c.add_argument("--strict", action="store_true", help="exit 1 when there are errors (for CI)")
    c.add_argument("--explain", action="store_true", help="add plain-English explanations from a local model (Ollama)")
    c.add_argument("--model", help="Ollama model (default qwen3:8b, else the first installed)")
    c.set_defaults(func=cmd_check)

    rg = sub.add_parser("regs", help="public regulation library (eCFR)")
    rsub = rg.add_subparsers(dest="regs_command", required=True)
    rf = rsub.add_parser("fetch", help="download regulations into data/regs")
    rf.add_argument("--only", nargs="*", help="source keys to fetch")
    rf.set_defaults(func=cmd_regs_fetch)
    rs = rsub.add_parser("search", help="find clauses by keywords")
    rs.add_argument("query", nargs="+")
    rs.add_argument("--sector", choices=["automotive", "medical", "energy"])
    rs.add_argument("-k", type=int, default=5)
    rs.set_defaults(func=cmd_regs_search)
    rr = rsub.add_parser("related", help="public clauses related to each hazard of a project")
    rr.add_argument("project")
    rr.add_argument("id", nargs="?")
    rr.add_argument("-k", type=int, default=3)
    rr.add_argument("--min-score", type=float, default=8.0)
    rr.set_defaults(func=cmd_regs_related)

    a = sub.add_parser("ask", help="ask a question about the public regulations; answers cite clauses")
    a.add_argument("question", nargs="+")
    a.add_argument("--sector", choices=["automotive", "medical", "energy"])
    a.add_argument("-k", type=int, default=6)
    a.add_argument("--model")
    a.add_argument("--no-llm", action="store_true", help="only list the matching clauses")
    a.set_defaults(func=cmd_ask)

    lb = sub.add_parser("library", help="public recall library (NHTSA, FDA, CPSC)")
    lsub = lb.add_subparsers(dest="library_command", required=True)
    lf = lsub.add_parser("fetch", help="download recalls into data/incidents")
    lf.add_argument("--source", nargs="*", choices=["nhtsa", "fda", "cpsc"])
    lf.set_defaults(func=cmd_library_fetch)

    sg = sub.add_parser("suggest", help="hazards the project may be missing, from public recalls")
    sg.add_argument("project")
    sg.add_argument("--min", type=int, default=2, help="minimum recalls for a theme")
    sg.add_argument("--format", choices=["text", "md", "json"], default="text")
    sg.add_argument("--out")
    sg.set_defaults(func=cmd_suggest)

    h = sub.add_parser("html", help="interactive HTML report: trace graph, impact explorer, findings")
    h.add_argument("project")
    h.add_argument("--out")
    h.set_defaults(func=cmd_html)

    i = sub.add_parser("impact", help="what a change touches: hazards, requirements, components, tests")
    i.add_argument("project")
    i.add_argument("changed", nargs="*", help="changed source files and/or artifact ids")
    i.add_argument("--baseline", help="previous version of the project; changes are detected automatically")
    i.add_argument("--format", choices=["text", "md", "json"], default="text")
    i.add_argument("--out")
    i.set_defaults(func=cmd_impact)

    d = sub.add_parser("diff", help="list what changed between two project versions")
    d.add_argument("old")
    d.add_argument("new")
    d.set_defaults(func=cmd_diff)

    t = sub.add_parser("trace", help="show everything linked to one artifact")
    t.add_argument("project")
    t.add_argument("id")
    t.set_defaults(func=cmd_trace)

    r = sub.add_parser("record", help="record a test result with an evidence fingerprint")
    r.add_argument("project")
    r.add_argument("test")
    r.add_argument("status", choices=["pass", "fail"])
    r.add_argument("--date")
    r.add_argument("--note")
    r.set_defaults(func=cmd_record)

    e = sub.add_parser("export", help="export the trace graph as a Mermaid diagram")
    e.add_argument("project")
    e.add_argument("--out")
    e.set_defaults(func=cmd_export)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:  # no command: show the numbered menu
        from .menu import menu

        return menu()
    if argv[0] == "app":
        from .server import DEFAULT_PORT, serve

        return serve(port=DEFAULT_PORT, open_browser="--no-browser" not in argv)
    if argv[0] == "demo":
        from .menu import demo

        return demo(Path(argv[1]).resolve() if len(argv) > 1 else None)
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except ProjectError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
