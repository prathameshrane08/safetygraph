"""Self-contained interactive HTML report: trace graph, impact explorer, findings,
hazard suggestions and related public regulations. No external files or CDNs."""

from __future__ import annotations

import html as _html
import json

from .checks import coverage, run_checks
from .graph import TraceGraph
from .impact import analyse_impact
from .model import SEVERITY_ORDER, Project
from .report import chain
from .sectors import get_sector


def _columns(project: Project, g: TraceGraph) -> dict[str, int]:
    """Column per node: hazards, requirement depth levels, components, files, tests."""
    depth: dict[str, int] = {}

    def d(r: str, stack: frozenset = frozenset()) -> int:
        if r in depth:
            return depth[r]
        ps = [p for p in g.parents.get(r, []) if p not in stack]
        depth[r] = 0 if not ps else 1 + max(d(p, stack | {r}) for p in ps)
        return depth[r]

    reqs = [a.id for a in project.of_kind("requirement")]
    for r in reqs:
        d(r)
    max_depth = max(depth.values(), default=0)
    col: dict[str, int] = {}
    for a in project.of_kind("hazard"):
        col[a.id] = 0
    for r in reqs:
        col[r] = 1 + depth[r]
    base = 2 + max_depth
    for a in project.of_kind("component"):
        col[a.id] = base
    for f in g.components_of_file:
        col[f] = base + 1
    for a in project.of_kind("test"):
        col[a.id] = base + 2
    return col


def build_data(project: Project, incidents=None, reglib=None) -> dict:
    """incidents / reglib: pass preloaded libraries to avoid reloading them (the app does)."""
    g = TraceGraph(project)
    sector = get_sector(project.sector)
    findings = run_checks(project, g)
    cov = coverage(project, g)

    worst: dict[str, str] = {}
    for f in findings:
        if f.artifact not in worst or SEVERITY_ORDER[f.severity] < SEVERITY_ORDER[worst[f.artifact]]:
            worst[f.artifact] = f.severity

    col = _columns(project, g)
    nodes = []
    for a in sorted(project.artifacts.values(), key=lambda x: x.id):
        status = ""
        if a.kind == "test":
            res = project.latest_result(a.id)
            if res is None:
                status = "no result"
            elif res.status == "fail":
                status = "failed"
            else:
                status = "pass" if res.fingerprint == g.fingerprint(a.id) else "stale"
        nodes.append(
            {
                "id": a.id,
                "kind": a.kind,
                "title": a.title,
                "text": a.text,
                "integrity": a.integrity,
                "col": col.get(a.id, 0),
                "severity": worst.get(a.id, ""),
                "status": status,
                "files": a.files,
                "links": a.links,
                "attrs": a.attrs,
            }
        )
    for f in sorted(g.components_of_file):
        exists = (project.root / f).is_file()
        nodes.append({"id": f, "kind": "file", "title": f.rsplit("/", 1)[-1], "text": f, "integrity": None,
                      "col": col[f], "severity": "" if exists else "error", "status": "" if exists else "missing", "files": []})

    edges = []
    for r, hs in g.mitigates.items():
        edges += [{"from": h, "to": r, "label": "mitigated by"} for h in hs]
    for r, ps in g.parents.items():
        edges += [{"from": p, "to": r, "label": "refined by"} for p in ps]
    for r, cs in g.allocated_to.items():
        edges += [{"from": r, "to": c, "label": "allocated to"} for c in cs]
    for c, fs in g.files_of.items():
        edges += [{"from": c, "to": f, "label": "implemented in"} for f in fs]
    for t, rs in g.verifies.items():
        edges += [{"from": r, "to": t, "label": "verified by"} for r in rs]

    impacts = {}
    for n in nodes:
        rep = analyse_impact(project, [n["id"]], g)

        def pack(items):
            return [{"id": i.id, "role": i.role, "note": i.note, "why": chain(i.path)} for i in items]

        impacts[n["id"]] = {
            "hazards": pack(rep.hazards),
            "requirements": pack(rep.requirements),
            "components": pack(rep.components),
            "tests": pack(rep.tests),
            "highest": rep.highest_integrity,
        }

    data = {
        "project": project.name,
        "sector": sector.label,
        "standards": sector.standards,
        "sector_key": sector.key,
        "levels": list(sector.levels),
        "coverage": {
            "hazards": [cov.hazards_mitigated, cov.hazards],
            "requirements": [cov.leaf_requirements_verified, cov.leaf_requirements],
            "tests": [cov.tests_current_pass, cov.tests],
        },
        "findings": [
            {"severity": f.severity, "rule": f.rule, "artifact": f.artifact, "message": f.message, "refs": f.refs}
            for f in findings
        ],
        "nodes": nodes,
        "edges": edges,
        "impacts": impacts,
        "suggestions": [],
        "related": {},
    }

    try:
        from .incidents import load_library
        from .themes import suggest

        if incidents is None:
            incidents = load_library()
        if incidents:
            for s in suggest(project, incidents):
                data["suggestions"].append(
                    {
                        "label": s.label,
                        "status": s.status,
                        "incidents": s.incidents,
                        "by_sector": s.by_sector,
                        "covered_by": s.covered_by,
                        "examples": [
                            {"source": e.source.upper(), "id": e.id, "date": e.date, "url": e.url,
                             "matched": s.matched.get(e.key, ""),
                             "text": " ".join((e.problem if e.source == "cpsc" else e.description).split())[:260]}
                            for e in s.examples
                        ],
                    }
                )
    except Exception:  # suggestions are optional
        pass

    try:
        from .regs import RegLibrary

        lib = reglib if reglib is not None else RegLibrary.load()
        if len(lib):
            for h in sorted(project.of_kind("hazard"), key=lambda a: a.id):
                hits = lib.search(f"{h.title} {h.text}", k=3, sector=project.sector, min_score=8.0)
                data["related"][h.id] = [
                    {"citation": c.citation, "heading": c.heading, "text": c.text[:400], "url": c.url} for c, _ in hits
                ]
    except Exception:
        pass
    return data


def build_html(project: Project) -> str:
    data = json.dumps(build_data(project)).replace("</", "<\\/")
    return TEMPLATE.replace("__TITLE__", _html.escape(project.name)).replace("__DATA__", data)


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SafetyGraph report</title>
<style>
:root {
  --bg: #f7f7f5; --panel: #ffffff; --ink: #1d1d1b; --muted: #6b6b66; --line: #d9d9d4;
  --accent: #2257d6; --error: #c4321f; --warn: #b77a00; --ok: #23824a; --stale: #8a4fc4;
  --hazard: #fbe9e5; --req: #e8eefb; --comp: #eef5ea; --file: #f2f2ef; --test: #f6effb;
  --dim: 0.18;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #151614; --panel: #1e1f1d; --ink: #ececea; --muted: #9a9a94; --line: #34352f;
    --accent: #7aa2ff; --error: #ff7a66; --warn: #f0b443; --ok: #5cc98a; --stale: #c79bff;
    --hazard: #3a2420; --req: #1f2a40; --comp: #22301f; --file: #2a2a27; --test: #2e2438;
  }
}
:root[data-theme="dark"] {
  --bg: #151614; --panel: #1e1f1d; --ink: #ececea; --muted: #9a9a94; --line: #34352f;
  --accent: #7aa2ff; --error: #ff7a66; --warn: #f0b443; --ok: #5cc98a; --stale: #c79bff;
  --hazard: #3a2420; --req: #1f2a40; --comp: #22301f; --file: #2a2a27; --test: #2e2438;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, sans-serif; }
header { padding: 20px 16px 8px; max-width: 1400px; margin: 0 auto; }
h1 { font-size: 20px; margin: 0 0 4px; font-weight: 650; }
.sub { color: var(--muted); }
.stats { display: flex; gap: 12px; flex-wrap: wrap; margin: 14px 0 6px; }
.stat { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 14px; min-width: 170px; }
.stat b { font-size: 20px; display: block; }
.stat span { color: var(--muted); font-size: 12px; }
nav { display: flex; gap: 4px; padding: 0 16px; max-width: 1400px; margin: 8px auto 0; border-bottom: 1px solid var(--line); overflow-x: auto; }
nav button { background: none; border: 0; padding: 10px 12px; color: var(--muted); font: inherit; cursor: pointer; border-bottom: 2px solid transparent; white-space: nowrap; }
nav button.on { color: var(--ink); border-bottom-color: var(--accent); font-weight: 600; }
main { max-width: 1400px; margin: 0 auto; padding: 16px; }
.tab { display: none; } .tab.on { display: block; }
.graphwrap { display: grid; grid-template-columns: minmax(0, 1fr) 360px; gap: 16px; }
@media (max-width: 900px) { .graphwrap { grid-template-columns: 1fr; } }
.canvas { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; overflow: auto; max-height: 78vh; }
.side { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 14px; max-height: 78vh; overflow: auto; }
.side h3 { margin: 0 0 6px; font-size: 15px; }
.side h4 { margin: 14px 0 4px; font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); }
.why { font: 11px/1.4 ui-monospace, Menlo, monospace; color: var(--muted); word-break: break-word; }
.item { padding: 6px 0; border-top: 1px solid var(--line); }
.item:first-of-type { border-top: 0; }
svg text { fill: var(--ink); font-size: 11px; pointer-events: none; }
svg .colhead { fill: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: .05em; }
.node rect { stroke: var(--line); stroke-width: 1; cursor: pointer; }
.node.hazard rect { fill: var(--hazard); } .node.requirement rect { fill: var(--req); }
.node.component rect { fill: var(--comp); } .node.file rect { fill: var(--file); } .node.test rect { fill: var(--test); }
.node.sev-error rect { stroke: var(--error); stroke-width: 2; }
.node.sev-warning rect { stroke: var(--warn); stroke-width: 2; }
.node.sel rect { stroke: var(--accent); stroke-width: 3; }
.node.hit rect { stroke: var(--accent); stroke-width: 2; }
.edge { fill: none; stroke: var(--line); stroke-width: 1.2; }
.edge.hit { stroke: var(--accent); stroke-width: 2; }
.dimmed .node:not(.hit):not(.sel), .dimmed .edge:not(.hit) { opacity: var(--dim); }
.pill { display: inline-block; font-size: 11px; padding: 1px 7px; border-radius: 999px; border: 1px solid var(--line); margin-left: 4px; }
.pill.error { color: var(--error); border-color: var(--error); } .pill.warning { color: var(--warn); border-color: var(--warn); }
.pill.info { color: var(--muted); } .pill.pass { color: var(--ok); border-color: var(--ok); }
.pill.stale { color: var(--stale); border-color: var(--stale); } .pill.failed { color: var(--error); border-color: var(--error); }
.card { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; margin-bottom: 10px; }
.card .refs { color: var(--muted); font-size: 12px; margin-top: 4px; }
a { color: var(--accent); }
.legend { display: flex; flex-wrap: wrap; gap: 12px; color: var(--muted); font-size: 12px; margin: 0 0 10px; }
.sw { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 4px; vertical-align: -1px; border: 1px solid var(--line); }
.hint { color: var(--muted); font-size: 13px; }
.bar { height: 6px; background: var(--line); border-radius: 3px; overflow: hidden; margin-top: 6px; }
.bar i { display: block; height: 100%; background: var(--accent); }
.themebtn { float: right; background: var(--panel); border: 1px solid var(--line); color: var(--ink); border-radius: 8px; padding: 4px 10px; cursor: pointer; font: inherit; font-size: 12px; }
</style>
</head>
<body>
<header>
  <button class="themebtn" id="themebtn" type="button">Theme</button>
  <h1>__TITLE__</h1>
  <div class="sub" id="sub"></div>
  <div class="stats" id="stats"></div>
</header>
<nav id="tabs">
  <button data-tab="graph" class="on">Trace graph &amp; impact</button>
  <button data-tab="findings">Findings</button>
  <button data-tab="suggest">Suggested hazards</button>
  <button data-tab="regs">Related regulations</button>
</nav>
<main>
  <section class="tab on" id="tab-graph">
    <div class="legend">
      <span><i class="sw" style="background:var(--hazard)"></i>Hazard</span>
      <span><i class="sw" style="background:var(--req)"></i>Requirement</span>
      <span><i class="sw" style="background:var(--comp)"></i>Component</span>
      <span><i class="sw" style="background:var(--file)"></i>Source file</span>
      <span><i class="sw" style="background:var(--test)"></i>Test</span>
      <span><i class="sw" style="border:2px solid var(--error)"></i>Has an error</span>
      <span>Click any node to see what a change to it would affect.</span>
    </div>
    <div class="graphwrap">
      <div class="canvas"><svg id="svg"></svg></div>
      <aside class="side" id="side"><p class="hint">Select a hazard, requirement, component, file or test.</p></aside>
    </div>
  </section>
  <section class="tab" id="tab-findings"></section>
  <section class="tab" id="tab-suggest"></section>
  <section class="tab" id="tab-regs"></section>
</main>
<script id="data" type="application/json">__DATA__</script>
<script>
(function () {
  const D = JSON.parse(document.getElementById('data').textContent);
  const byId = Object.fromEntries(D.nodes.map(n => [n.id, n]));
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

  // theme toggle (remembered per viewer, optional)
  const root = document.documentElement;
  try { const t = localStorage.getItem('sg-theme'); if (t) root.dataset.theme = t; } catch (e) {}
  document.getElementById('themebtn').onclick = () => {
    const dark = root.dataset.theme ? root.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
    root.dataset.theme = dark ? 'light' : 'dark';
    try { localStorage.setItem('sg-theme', root.dataset.theme); } catch (e) {}
  };

  // header
  document.getElementById('sub').textContent = D.sector + ' · ' + D.standards;
  const pct = (a, b) => b ? Math.round(100 * a / b) : 100;
  const errs = D.findings.filter(f => f.severity === 'error').length;
  const stats = [
    ['Hazards mitigated', D.coverage.hazards],
    ['Lowest-level requirements tested', D.coverage.requirements],
    ['Tests passing on current version', D.coverage.tests],
  ].map(([l, [a, b]]) => `<div class="stat"><b>${a}/${b}</b><span>${l}</span><div class="bar"><i style="width:${pct(a, b)}%"></i></div></div>`);
  stats.push(`<div class="stat"><b style="color:var(--error)">${errs}</b><span>Errors in the safety case</span></div>`);
  document.getElementById('stats').innerHTML = stats.join('');

  // tabs
  document.querySelectorAll('#tabs button').forEach(b => b.onclick = () => {
    document.querySelectorAll('#tabs button').forEach(x => x.classList.toggle('on', x === b));
    document.querySelectorAll('.tab').forEach(t => t.classList.toggle('on', t.id === 'tab-' + b.dataset.tab));
  });

  // ---- graph layout: columns, ordered to reduce crossings ----
  const W = 168, H = 34, GX = 64, GY = 12, TOP = 34, LEFT = 14;
  const cols = {};
  D.nodes.forEach(n => (cols[n.col] = cols[n.col] || []).push(n));
  const colKeys = Object.keys(cols).map(Number).sort((a, b) => a - b);
  const nbrs = {};
  D.edges.forEach(e => { (nbrs[e.to] = nbrs[e.to] || []).push(e.from); (nbrs[e.from] = nbrs[e.from] || []).push(e.to); });
  const pos = {};
  colKeys.forEach((c, ci) => {
    const list = cols[c];
    if (ci > 0) {
      list.forEach(n => {
        const ys = (nbrs[n.id] || []).filter(m => pos[m]).map(m => pos[m].y);
        n._bary = ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : 1e9;
      });
      list.sort((a, b) => a._bary - b._bary || a.id.localeCompare(b.id));
    } else list.sort((a, b) => a.id.localeCompare(b.id));
    list.forEach((n, i) => pos[n.id] = { x: LEFT + ci * (W + GX), y: TOP + i * (H + GY) });
  });
  const maxRows = Math.max(...colKeys.map(c => cols[c].length));
  const svgW = LEFT * 2 + colKeys.length * (W + GX) - GX, svgH = TOP + maxRows * (H + GY) + 10;
  const svg = document.getElementById('svg');
  svg.setAttribute('width', svgW); svg.setAttribute('height', svgH); svg.setAttribute('viewBox', `0 0 ${svgW} ${svgH}`);
  const kindName = { hazard: 'Hazards', requirement: 'Requirements', component: 'Components', file: 'Source files', test: 'Tests' };
  let out = '';
  colKeys.forEach((c, ci) => {
    const k = cols[c][0].kind;
    const reqLevel = k === 'requirement' ? ` L${c}` : '';
    out += `<text class="colhead" x="${LEFT + ci * (W + GX)}" y="18">${kindName[k]}${reqLevel}</text>`;
  });
  D.edges.forEach((e, i) => {
    const a = pos[e.from], b = pos[e.to]; if (!a || !b) return;
    const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x, y2 = b.y + H / 2, mx = (x1 + x2) / 2;
    out += `<path class="edge" data-from="${esc(e.from)}" data-to="${esc(e.to)}" d="M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}"><title>${esc(e.from + ' ' + e.label + ' ' + e.to)}</title></path>`;
  });
  D.nodes.forEach(n => {
    const p = pos[n.id];
    const label = n.kind === 'file' ? n.title : n.id;
    const tag = n.integrity ? ' · ' + n.integrity : (n.status ? ' · ' + n.status : '');
    const sub = (n.kind === 'file' ? '' : n.title).slice(0, 26);
    out += `<g class="node ${n.kind} ${n.severity ? 'sev-' + n.severity : ''}" data-id="${esc(n.id)}" transform="translate(${p.x},${p.y})" tabindex="0" role="button">
      <rect width="${W}" height="${H}" rx="7"></rect>
      <text x="8" y="14" style="font-weight:600">${esc(label + tag)}</text>
      <text x="8" y="27" style="fill:var(--muted)">${esc(sub)}</text><title>${esc(n.id + ': ' + n.title)}</title></g>`;
  });
  svg.innerHTML = out;

  const side = document.getElementById('side');
  function pill(n) {
    if (n.status) return `<span class="pill ${n.status === 'pass' ? 'pass' : n.status === 'stale' ? 'stale' : 'failed'}">${esc(n.status)}</span>`;
    if (n.severity) return `<span class="pill ${n.severity}">${esc(n.severity)}</span>`;
    return '';
  }
  function list(title, items) {
    if (!items.length) return '';
    return `<h4>${title} (${items.length})</h4>` + items.map(i => {
      const n = byId[i.id] || { id: i.id, title: '' };
      return `<div class="item"><a href="#" data-go="${esc(i.id)}">${esc(i.id)}</a> ${esc(n.title)} ${n.integrity ? '<span class="pill">' + esc(n.integrity) + '</span>' : ''} ${pill(n)}
        ${i.note ? `<div class="hint">${esc(i.note)}</div>` : ''}<div class="why">${esc(i.why)}</div></div>`;
    }).join('');
  }
  function select(id) {
    const n = byId[id]; if (!n) return;
    const imp = D.impacts[id];
    const hit = new Set([id, ...imp.hazards, ...imp.requirements, ...imp.components, ...imp.tests].map(x => x.id || x));
    // files of affected components light up too
    svg.classList.add('dimmed');
    svg.querySelectorAll('.node').forEach(g => {
      g.classList.toggle('sel', g.dataset.id === id);
      g.classList.toggle('hit', hit.has(g.dataset.id) && g.dataset.id !== id);
    });
    svg.querySelectorAll('.edge').forEach(p => p.classList.toggle('hit', hit.has(p.dataset.from) && hit.has(p.dataset.to)));
    const findings = D.findings.filter(f => f.artifact === id);
    side.innerHTML = `<h3>${esc(n.kind === 'file' ? n.text : n.id + ' ' + n.title)} ${n.integrity ? '<span class="pill">' + esc(n.integrity) + '</span>' : ''} ${pill(n)}</h3>
      ${n.text && n.kind !== 'file' ? `<p>${esc(n.text)}</p>` : ''}
      ${findings.map(f => `<div class="card"><span class="pill ${f.severity}">${f.severity}</span> ${esc(f.message)}<div class="refs">${f.refs.map(esc).join('<br>')}</div></div>`).join('')}
      <h4>If this changes${imp.highest ? ' · highest level touched: ' + esc(imp.highest) : ''}</h4>
      ${list('Hazards affected', imp.hazards)}${list('Requirements to review', imp.requirements)}
      ${list('Components to re-inspect', imp.components)}${list('Tests to re-run', imp.tests)}
      ${!(imp.hazards.length + imp.requirements.length + imp.components.length + imp.tests.length) ? '<p class="hint">Nothing else in the safety case depends on this.</p>' : ''}
      <p><a href="#" id="clear">Clear selection</a></p>`;
    document.getElementById('clear').onclick = ev => { ev.preventDefault(); clear(); };
    side.querySelectorAll('[data-go]').forEach(a => a.onclick = ev => { ev.preventDefault(); select(a.dataset.go); });
  }
  function clear() {
    svg.classList.remove('dimmed');
    svg.querySelectorAll('.sel,.hit').forEach(x => x.classList.remove('sel', 'hit'));
    side.innerHTML = '<p class="hint">Select a hazard, requirement, component, file or test.</p>';
  }
  svg.addEventListener('click', ev => { const g = ev.target.closest('.node'); if (g) select(g.dataset.id); });
  // deep link: report.html#SWR-01 opens with that node selected
  const fromHash = () => { const id = decodeURIComponent(location.hash.slice(1)); if (byId[id]) select(id); };
  window.addEventListener('hashchange', fromHash); fromHash();
  svg.addEventListener('keydown', ev => { const g = ev.target.closest('.node'); if (g && (ev.key === 'Enter' || ev.key === ' ')) { ev.preventDefault(); select(g.dataset.id); } });

  // ---- findings ----
  const F = document.getElementById('tab-findings');
  F.innerHTML = D.findings.length ? D.findings.map(f => `<div class="card"><span class="pill ${f.severity}">${f.severity}</span>
      <a href="#" data-go="${esc(f.artifact)}">${esc(f.artifact)}</a> ${esc(f.message)} <span class="hint">(${esc(f.rule)})</span>
      <div class="refs">${f.refs.map(esc).join('<br>')}</div></div>`).join('') + '<p class="hint">Clause references are pointers; confirm them against your licensed edition.</p>'
    : '<p>No gaps found.</p>';
  F.querySelectorAll('[data-go]').forEach(a => a.onclick = ev => {
    ev.preventDefault();
    if (!byId[a.dataset.go]) return;
    document.querySelector('#tabs button[data-tab="graph"]').click(); select(a.dataset.go);
  });

  // ---- suggestions ----
  const S = document.getElementById('tab-suggest');
  if (!D.suggestions.length) S.innerHTML = '<p class="hint">No recall library loaded. Run <code>safetygraph library fetch</code> and rebuild the report.</p>';
  else {
    const miss = D.suggestions.filter(s => s.status === 'missing'), cov = D.suggestions.filter(s => s.status === 'covered');
    const sectors = s => Object.entries(s.by_sector).filter(([, v]) => v).map(([k, v]) => `${k} ${v}`).join(' · ');
    S.innerHTML = `<p class="hint">Failure themes found in public recalls (NHTSA, FDA, CPSC) for this project's technology. Each is a question for the hazard analysis, not a verdict.</p>
      <h3>Not covered by any hazard (${miss.length})</h3>` +
      miss.map(s => `<div class="card"><b>${esc(s.label)}</b> <span class="hint">${s.incidents} recalls: ${esc(sectors(s))}</span>
        ${s.examples.map(e => `<div class="item"><a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.source)} ${esc(e.id)}</a> <span class="hint">${esc(e.date)}${e.matched ? ' \u00b7 matched \u201c' + esc(e.matched) + '\u201d' : ''}</span><div>${esc(e.text)}</div></div>`).join('')}</div>`).join('') +
      `<h3>Covered, and confirmed by field data (${cov.length})</h3>` +
      cov.map(s => `<div class="card"><b>${esc(s.label)}</b>: ${s.covered_by.map(h => `<a href="#" data-go="${esc(h)}">${esc(h)}</a>`).join(', ')} <span class="hint">${s.incidents} recalls: ${esc(sectors(s))}</span></div>`).join('');
    S.querySelectorAll('[data-go]').forEach(a => a.onclick = ev => { ev.preventDefault(); document.querySelector('#tabs button[data-tab="graph"]').click(); select(a.dataset.go); });
  }

  // ---- related regulations ----
  const R = document.getElementById('tab-regs');
  const keys = Object.keys(D.related);
  R.innerHTML = !keys.length ? '<p class="hint">No regulation library loaded. Run <code>safetygraph regs fetch</code> and rebuild the report.</p>'
    : '<p class="hint">Public regulation clauses (eCFR) most related to each hazard, by keyword relevance. An engineer decides whether each applies.</p>' +
      keys.map(h => `<div class="card"><b><a href="#" data-go="${esc(h)}">${esc(h)}</a> ${esc(byId[h] ? byId[h].title : '')}</b>
        ${D.related[h].length ? D.related[h].map(c => `<div class="item"><a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.citation)}</a> <span class="hint">${esc(c.heading)}</span><div>${esc(c.text)}</div></div>`).join('') : '<div class="hint">No clearly related clause.</div>'}</div>`).join('');
  R.querySelectorAll('[data-go]').forEach(a => a.onclick = ev => { ev.preventDefault(); document.querySelector('#tabs button[data-tab="graph"]').click(); select(a.dataset.go); });
})();
</script>
</body>
</html>
"""
