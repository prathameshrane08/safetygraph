# SafetyGraph

**Try it online:** https://safetygraph.vercel.app (no install; your edits stay in your browser)  
**Install it:** [free download](#install-on-your-computer) for Mac, Windows and Linux; your data stays on your computer.

**A live safety case for safety-critical engineering.** SafetyGraph links hazards → safety requirements → components → source code → tests → evidence. It tells you what is missing and what a change breaks, with the trace path behind every answer.

One engine for three industries built on the same functional-safety lineage:

| Sector | Standard | Integrity levels |
|---|---|---|
| Automotive | ISO 26262:2018 | QM, ASIL A–D |
| Energy / industrial | IEC 61508:2010 | SIL 1–4 |
| Medical devices | IEC 62304 / ISO 14971 | Class A–C |

![Clicking a source file shows the hazards, requirements and tests a change to it affects](docs/impact-view.png)

## The problem

Every EV maker, battery and charger supplier, grid equipment vendor and medical device company has to keep a traceable safety case before it can ship. In practice this lives in spreadsheets, or in requirements tools that store links but don't reason about them. When one line of code or one requirement changes, engineers spend days working out by hand which hazards, requirements and tests are affected. Test evidence quietly goes out of date without anyone noticing.

## What it does

- **Gap check.** Unmitigated hazards, integrity levels that don't inherit correctly, unverified or unallocated requirements, missing code, failed tests. Each finding cites the relevant standard clause. The command can gate CI with `--strict`.
- **Evidence that knows when it's stale.** Each recorded test result carries a fingerprint of the requirements and source files it vouches for. Edit the code or the requirement text, and the result stops counting as evidence automatically.
- **Change impact analysis.** Give it changed files, changed artifact ids, or a whole previous version (`--baseline`). It returns the hazards whose safety argument is affected, the requirements to review, the components to re-inspect and the tests to re-run, each with the path that explains why.
- **Integrity checks.** For automotive, it recomputes the ASIL from severity/exposure/controllability and flags under-rated hazards. Requirements must inherit the highest level of the hazards and parents they serve.
- **Untraced change detection.** A changed file that belongs to no component is reported, because its safety relevance is unknown.
- **Spreadsheet friendly.** Every artifact kind can be YAML or CSV.
- **Hazard suggestions from real recalls.** Pulls public recalls from NHTSA (vehicles), FDA (medical devices) and CPSC (consumer power products). Tags each with failure themes using fixed keyword rules, then shows which themes appear in recalls of the project's technology but in none of its hazards. Every suggestion links to the recall records behind it. Each example shows the exact words that matched, so a reviewer can check it, and negated phrases ("not a cell defect") don't count. Example: the sample battery project has no hazard for charger faults, though 95 recalls across all three sectors involve one.
- **Public regulation library.** 2,000+ clause-level passages from eCFR (FMVSS 305/305a for EV electrical safety, 49 CFR 173.185 for lithium batteries, 21 CFR 820/803/806 for medical devices, 29 CFR 1910.269 for power utilities), with nested citations like `21 CFR 803.20(b)(3)(i)`. `ask` answers questions using only retrieved clauses. Citations are checked, and when the passages don't cover the question it says "not found".
- **Interactive HTML report.** One self-contained file: a layered trace graph where clicking any node highlights everything a change to it would affect (with the reason), plus findings, suggested hazards and related regulations.

Design rule: **code computes every fact.** Nothing in a finding or impact report is guessed. A language model may later *explain* results, but it never decides them.

## Install on your computer

Your projects stay on your own machine: nothing is uploaded. You need [Python 3.10+](https://www.python.org/downloads/).

1. Download: the green **Code** button above → **Download ZIP**, then unzip it (or `git clone` this repository).
2. Install and start:
   - **Mac:** double-click **Install SafetyGraph (Mac).command**. If macOS says it is from an unidentified developer, right-click it → **Open**. It adds SafetyGraph to your Applications.
   - **Windows:** double-click **SafetyGraph (Windows).bat** (it installs the first time, then starts the app).
   - **Linux / by hand:**
     ```bash
     python3 -m venv .venv && .venv/bin/pip install -e .
     .venv/bin/safetygraph app
     ```

## Use the app

Then open **SafetyGraph** from Launchpad or Spotlight. It runs on your computer only (127.0.0.1) and opens in the browser:

| Page | What you do there |
|---|---|
| Overview | coverage scores, problems to fix, dangers you may have missed |
| Trace map | the whole safety case as a map; click any box to see what a change to it affects; add, edit and delete items with forms |
| Change impact | tick what changed (files, requirements, hazards...) and get everything affected, with the reason |
| Findings | every gap, with the standard clause it relates to |
| Suggested hazards | failure types from real recalls that no hazard covers; turn one into a hazard with one click |
| Tests | record a pass or fail; results that the code has moved past show as outdated |
| Regulations & AI | search 2,000+ clauses of US regulations or ask a question; the local AI answers only from the law text and cites it |

Sample projects are read-only (the demo and tests depend on them); **Make my own copy** gives you an editable one. **+ New project** starts from scratch.

**Online demo:** https://safetygraph.vercel.app runs the same app. Copies and new projects made there are kept only in the visitor's browser (each request sends the project to a stateless server function, which works on it in a temporary folder and returns the changed files). The AI assistant needs the local install.

## Command line


```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
source .venv/bin/activate

safetygraph                                                # numbered menu: pick what to do
safetygraph demo                                           # guided tour of every feature

safetygraph check  examples/ev-bms                         # gaps + coverage
safetygraph impact examples/ev-bms src/cell_monitor.c      # what does this change touch?
safetygraph impact examples/ev-bms H-02 --format md        # impact of revising a hazard
safetygraph trace  examples/ev-bms H-01                    # full trace tree of one hazard
safetygraph impact NEW_VERSION_DIR --baseline OLD_VERSION_DIR      # compare two versions
safetygraph record examples/ev-bms T-01 pass               # record evidence with a fingerprint
safetygraph export examples/ev-bms --out graph.mmd         # Mermaid diagram

# public data (already included under data/; re-run to refresh)
safetygraph regs fetch                                      # regulations from eCFR
safetygraph library fetch                                   # recalls from NHTSA, FDA, CPSC

safetygraph suggest examples/ev-bms                         # hazards the project may be missing
safetygraph regs related examples/ev-bms                    # public clauses related to each hazard
safetygraph regs search isolation resistance --sector automotive
safetygraph ask "What must the vehicle do when a battery thermal event happens?"
safetygraph check examples/ev-bms --explain                 # plain-English notes from a local model
safetygraph html examples/ev-bms --out report.html          # interactive report
pytest -q
```

### Two sample projects

| Folder | Product | Sector | Planted gaps |
|---|---|---|---|
| `examples/ev-bms` | Electric-vehicle battery management system | Automotive (ISO 26262, ASIL) | 6 |
| `examples/infusion-pump` | Large-volume infusion pump | Medical (IEC 62304 / ISO 14971, Class A-C) | 4 |

Both are synthetic and use the same engine; only `sector:` in `project.yaml` differs.

### Example: one line of code changed

`src/cell_monitor.c` had its overvoltage debounce shortened from 3 samples to 2 after testing:

```
Hazards whose safety argument is affected (1)
  H-01 [ASIL D] Thermal runaway from cell overcharge
      why: src/cell_monitor.c -is part of-> COMP-CELLMON -realises-> SWR-01 -refines-> FSR-01 -refines-> SG-01 -mitigates-> H-01

Tests to re-run (2)
  T-01 Overvoltage injection on single cell
      why: src/cell_monitor.c -is part of-> COMP-CELLMON -realises-> SWR-01 -verified by-> T-01
  T-05 Overcharge scenario on HIL rig
      why: ... -refines-> SG-01 -verified by-> T-05
```

`check` independently reports T-01 and T-05 as stale evidence, so the two analyses agree. A test asserts this agreement.

## Project format

A project is a folder:

```
project.yaml        name, sector (automotive | medical | energy)
hazards.yaml        id, title, text, integrity, [severity, exposure, controllability]
requirements.yaml   id, title, text, integrity, mitigates, derives_from, allocated_to
components.yaml     id, title, files (paths relative to the project folder)
tests.yaml          id, title, text, verifies
results.yaml        written by `safetygraph record`
```

Any of the four artifact files may be a `.csv` instead (link columns separated by `;` or `,`). Extra columns are kept as attributes.

## Architecture

```
server.py    local web app: JSON API + static/app.html (127.0.0.1 only, Host-checked); samples read-only
loader ──> Project ──> TraceGraph ──┬─> checks   (findings + coverage)
 (YAML/CSV)                         ├─> impact   (affected set + explanation paths)
                                    ├─> fingerprint (evidence freshness)
diff (two versions) ────────────────┘
report: text | Markdown | JSON | Mermaid | HTML (html.py, self-contained)
sectors: integrity schemes + clause references for ISO 26262, IEC 62304/ISO 14971, IEC 61508

regs.py      eCFR fetch -> clause parser (nested (a)(1)(i) and FMVSS S5.1 labels) -> BM25 search (text.py)
incidents.py NHTSA / openFDA / CPSC recalls -> one Incident shape
themes.py    keyword rules tag failure themes -> missing vs covered against the project's hazards
llm.py       Ollama (local): answers only from given clauses, explains computed findings; citations validated
```

The language model is optional and never decides anything. Findings, impact sets, suggestions and retrieved clauses are all computed by code, and the model only writes explanations of them.

## Roadmap

1. ~~Core engine: graph, gap checks, evidence fingerprints, change impact, CLI~~ (done)
2. ~~Standards assistant: public regulation library, clause-cited answers, local-model explanations~~ (done)
3. ~~Cross-sector hazard suggestions from NHTSA, FDA and CPSC recalls~~ (done)
4. ~~Interactive HTML report, numbered menu and guided demo, medical example~~ (done)
5. **Adverse-event data.** Add FDA MAUDE device reports and NHTSA complaints (far larger than recalls) for richer suggestions.
6. **Git and CI integration.** Impact report on every pull request; block merges that leave stale evidence on ASIL C/D / SIL 3+ / Class C items.
7. **Audit export.** Safety case document generated from the graph, every claim cited.
8. **Evaluation.** Measured recall of impact analysis against hand-labelled change sets.

## Notes

- `examples/ev-bms` and `examples/infusion-pump` are **synthetic** samples, invented for demonstration. They are not real products' safety cases.
- Clause references point you to the relevant part of a standard. They are not quotations. Confirm them against your licensed edition.
- Public data under `data/` is US federal regulation text (public domain) and public recall records. Refresh it with the fetch commands.
- ASIL determination uses the additive form of the ISO 26262-3 table (S+E+C: 10→D, 9→C, 8→B, 7→A, otherwise QM).

## License

MIT, see [LICENSE](LICENSE).
