"""Interactive menu: run `safetygraph` with no arguments and pick by number.
Also `safetygraph demo`: a guided tour of every feature, one step at a time."""

from __future__ import annotations

import subprocess
import sys
import webbrowser
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
EXAMPLES = HOME / "examples"

BOLD, DIM, RESET = ("\033[1m", "\033[2m", "\033[0m") if sys.stdout.isatty() else ("", "", "")


def _run(args: list[str]) -> None:
    from .cli import main

    print(f"{DIM}$ safetygraph {' '.join(args)}{RESET}\n")
    try:
        main(args)
    except SystemExit:
        pass


def _ask(prompt: str, default: str = "") -> str:
    try:
        value = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    except EOFError:
        value = ""
    return value or default


def _pause() -> bool:
    try:
        return input(f"\n{DIM}Press Enter to continue (q to stop) {RESET}").strip().lower() != "q"
    except EOFError:
        return False


def _projects() -> list[Path]:
    return sorted(p for p in EXAMPLES.iterdir() if (p / "project.yaml").exists()) if EXAMPLES.exists() else []


def _choose(title: str, options: list[str]) -> int | None:
    print(f"\n{BOLD}{title}{RESET}")
    for i, o in enumerate(options, 1):
        print(f"  {i}) {o}")
    raw = _ask("Number")
    if raw.isdigit() and 1 <= int(raw) <= len(options):
        return int(raw) - 1
    return None


def _pick_project() -> Path | None:
    projects = _projects()
    if not projects:
        print("no projects found under examples/")
        return None
    if len(projects) == 1:
        return projects[0]
    from .loader import load_project

    names = [f"{load_project(p).name}  ({p.name})" for p in projects]
    i = _choose("Which project?", names)
    return projects[i] if i is not None else None


def _open_report(project: Path) -> None:
    from .html import build_html
    from .loader import load_project

    out = project / "safetygraph-report.html"
    out.write_text(build_html(load_project(project)), encoding="utf-8")
    print(f"wrote {out}")
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", str(out)], check=False)
        else:
            webbrowser.open(out.as_uri())
    except OSError:
        print("open it in your browser:", out)


def _files(project: Path) -> list[str]:
    from .graph import TraceGraph
    from .loader import load_project

    return sorted(TraceGraph(load_project(project)).components_of_file)


def _ids(project: Path) -> list[str]:
    from .loader import load_project

    p = load_project(project)
    order = {"hazard": 0, "requirement": 1, "component": 2, "test": 3}
    return [f"{a.id}  {a.title}" for a in sorted(p.artifacts.values(), key=lambda a: (order[a.kind], a.id))]


MENU = [
    "Check a project for gaps",
    "See what a code change affects",
    "Trace one item (hazard, requirement, test ...)",
    "Suggest missing hazards from real recalls",
    "Ask the regulations a question",
    "Open the interactive web report",
    "Guided demo of everything",
    "Run the automatic tests",
]


def menu() -> int:
    print(f"\n{BOLD}SafetyGraph{RESET}: safety cases for cars, medical devices and energy systems")
    while True:
        i = _choose("What do you want to do?  (Enter on its own to quit)", MENU)
        if i is None:
            print("bye")
            return 0
        print()
        if i == 4:
            q = _ask("Your question", "What must the vehicle do when a battery thermal event happens?")
            print("(the local model takes 30-60 seconds)\n")
            _run(["ask", q])
            continue
        if i == 6:
            demo()
            continue
        if i == 7:
            subprocess.run([sys.executable, "-m", "pytest", "-q", str(HOME / "tests")], cwd=HOME, check=False)
            continue
        project = _pick_project()
        if project is None:
            continue
        if i == 0:
            _run(["check", str(project)])
        elif i == 1:
            files = _files(project)
            j = _choose("Which file changed?", files)
            if j is not None:
                _run(["impact", str(project), files[j]])
        elif i == 2:
            ids = _ids(project)
            j = _choose("Which item?", ids)
            if j is not None:
                _run(["trace", str(project), ids[j].split()[0]])
        elif i == 3:
            _run(["suggest", str(project)])
        elif i == 5:
            _open_report(project)


def demo(project: Path | None = None) -> int:
    project = project or (EXAMPLES / "ev-bms")
    steps = [
        ("1/5  What is missing in this safety case?",
         "The tool checks every danger has protection, every rule has a test, and every test result is still valid.",
         lambda: _run(["check", str(project)])),
        ("2/5  A programmer changed one code file. What is affected?",
         "It follows the links from the file up to the dangers it protects against, and lists the tests to re-run.",
         lambda: _run(["impact", str(project), _files(project)[0] if "ev-bms" not in project.name else "src/cell_monitor.c"])),
        ("3/5  What dangers did the team forget?",
         "Compared with real government recalls of cars, medical devices and power products.",
         lambda: _run(["suggest", str(project)])),
        ("4/5  What does the law say?",
         "A local AI model answers using only real regulation text, and cites the paragraph (30-60 seconds).",
         lambda: _run(["ask", "What must the vehicle do when a battery thermal event happens?"])),
        ("5/5  The interactive map",
         "Opens in your browser. Click any box to see what a change to it would affect.",
         lambda: _open_report(project)),
    ]
    for title, explain, action in steps:
        print(f"\n{BOLD}{'=' * 70}\n{title}{RESET}\n{explain}\n")
        action()
        if not _pause():
            break
    print("\nThat's the tour. Run `safetygraph` for the menu.")
    return 0
