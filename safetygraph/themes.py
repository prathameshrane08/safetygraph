"""Hazard suggestions from field data.

Each recall is tagged with failure themes by fixed keyword rules (no model
involved). Themes that show up in recalls relevant to the project, but that no
hazard in the project covers, become suggestions, each backed by the recall
records that produced it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .incidents import Incident
from .model import Project

THEMES: dict[str, tuple[str, str]] = {
    # key: (label, regex)
    "thermal_runaway": ("Fire, overheating or thermal runaway",
        r"thermal runaway|\bfires?\b|overheat\w*|\bburn(s|ing|ed)?\b|smoke|\bmelt\w*|ignit\w*|flames?\b|combust\w*"),
    "electric_shock": ("Electric shock or loss of electrical isolation",
        r"electric(al)? shock|electrocut\w*|isolation (fault|resistance|loss|failure)|exposed (high[- ]voltage|live)|leakage current"),
    "loss_of_propulsion": ("Loss of drive power",
        r"loss of (drive|motive|propulsion) power|loss of propulsion|lose (drive|motive) power|reduced (motive )?power|\bstall\w*"),
    "unexpected_shutdown": ("Unexpected shutdown or loss of function",
        r"shuts? down|shutdown|stop(s|ped)? (working|functioning|operating)|power interruption|reboot\w*|unexpected(ly)? (power|turn)s? off|loss of (power|function)"),
    "internal_short": ("Internal cell short or cell manufacturing defect",
        r"internal short|separator|dendrite|cell (manufacturing )?defect|defect\w* in (the )?(battery )?cells?|folded anode|torn anode"),
    "overcharge": ("Overcharging", r"overcharg\w*"),
    "deep_discharge": ("Deep discharge or premature battery depletion",
        r"deep(ly)? discharg\w*|over-?discharg\w*|fully deplet\w*|premature(ly)? (battery )?deplet\w*|depleted battery|run ?time requirement|battery (life|runtime) (is )?(shorter|less|reduced)"),
    "battery_indicator": ("Wrong battery level or state-of-charge indication",
        r"state of charge|battery (level|indicator|gauge|status|capacity) (display|indicat|inaccura)\w*|inaccurate battery|remaining (battery|run ?time)|low[- ]battery (alarm|warning|indicator)"),
    "connector_wiring": ("Connector, wiring or busbar failure",
        r"connectors?\b|wiring|wire harness|harness|\bterminals?\b|bus ?bars?|loose (connection|bolt|nut|wire)|cable (connection|insulation|damage)|\bchaf\w*|power cords?"),
    "contactor_fuse": ("Contactor, relay or fuse failure", r"contactors?\b|\brelays?\b|pyro[- ]?fuse|\bfuses?\b"),
    "software_fault": ("Software or firmware fault",
        r"\bsoftware\b|firmware|algorithm|programming error|over[- ]the[- ]air"),
    "electrolyte_leak": ("Electrolyte leak, venting or cell swelling",
        r"electrolyte|\bventing\b|\bvent(s|ed)? (gas|smoke|flames?)|cells? vent|swell\w*|bulg\w*"),
    "cooling_failure": ("Cooling or thermal-management failure",
        r"coolant|cooling (system|pump|fan|plate)|thermal management|heat ?sink|fan failure"),
    "water_ingress": ("Water ingress or corrosion", r"water (ingress|intrusion|damage|leak\w*|entry)|moisture|ingress|corros\w*|condensation|fluid (ingress|intrusion)|submerg\w*"),
    "missing_warning": ("Missing or failed warning to the user",
        r"(no|without|fail\w* to (display|provide|activate|sound|alert)) (an? )?(warning|alarm|alert)|alarms? (may )?(fail|not)\w*|warning (light|message|chime) (may|does) not"),
    "charging_equipment": ("Charger, charging cable or power-supply fault",
        r"\bchargers?\b|charging (cable|cord|port|inlet|station|equipment)|\bevse\b|power (adapter|supply)"),
    "crash_hv": ("High-voltage hazard during or after a crash",
        r"(after|during|in) (a |the )?(crash|collision)|post-crash|crash (sensor|signal|test)"),
}
_COMPILED = {k: re.compile(p, re.I) for k, (_, p) in THEMES.items()}


_NEGATED = re.compile(r"\b(not|no|never)\b(\s+\w+){0,3}\s*$", re.I)


def _first_match(text: str, theme: str):
    """First match that is not negated ("this is not an internal cell defect")."""
    for m in _COMPILED[theme].finditer(text or ""):
        before = text[max(0, m.start() - 30) : m.start()]
        if not _NEGATED.search(before):
            return m
    return None


def themes_in(text: str) -> set[str]:
    return {k for k in _COMPILED if _first_match(text, k)}


def matched_phrase(text: str, theme: str) -> str:
    """The words that made a record count for a theme, so a reviewer can check it."""
    m = _first_match(text, theme)
    return m.group(0) if m else ""


@dataclass
class Suggestion:
    theme: str
    label: str
    status: str  # "missing" (no hazard covers it) or "covered"
    incidents: int
    by_sector: dict[str, int]
    examples: list[Incident] = field(default_factory=list)
    covered_by: list[str] = field(default_factory=list)  # hazard ids
    mentioned_in: list[str] = field(default_factory=list)  # requirement ids that mention it without a hazard
    matched: dict[str, str] = field(default_factory=dict)  # incident key -> phrase that matched

    @property
    def sectors(self) -> int:
        return sum(1 for v in self.by_sector.values() if v)


def relevant(project: Project, incidents: list[Incident], keywords: list[str] | None = None) -> list[Incident]:
    """Recalls that concern the project's technology (project.yaml `keywords`)."""
    words = keywords if keywords is not None else project_keywords(project)
    if not words:
        return list(incidents)
    rx = re.compile("|".join(rf"\b{re.escape(w)}" for w in words), re.I)
    return [i for i in incidents if rx.search(f"{i.product} {i.text}")]


def dedupe(incidents: list[Incident]) -> list[Incident]:
    """One recall event can be listed once per affected product (FDA does this).
    Count it once: same source and same problem statement means same event."""
    seen: set[tuple[str, str]] = set()
    out = []
    for i in incidents:
        key = (i.source, " ".join(i.problem.lower().split())[:300])
        if key not in seen:
            seen.add(key)
            out.append(i)
    return out


def project_keywords(project: Project) -> list[str]:
    import yaml

    meta = yaml.safe_load((project.root / "project.yaml").read_text(encoding="utf-8")) or {}
    kw = meta.get("keywords") or []
    return [str(k).strip() for k in kw if str(k).strip()]


def suggest(project: Project, incidents: list[Incident], min_incidents: int = 2, examples: int = 3) -> list[Suggestion]:
    pool = dedupe(relevant(project, incidents))
    hazard_themes = {h.id: themes_in(f"{h.title} {h.text}") for h in project.of_kind("hazard")}
    req_themes = {r.id: themes_in(f"{r.title} {r.text}") for r in project.of_kind("requirement")}

    tagged: dict[str, list[Incident]] = {k: [] for k in THEMES}
    for inc in pool:
        for t in themes_in(inc.problem):
            tagged[t].append(inc)

    out: list[Suggestion] = []
    for key, items in tagged.items():
        if len(items) < min_incidents:
            continue
        by_sector = {s: sum(1 for i in items if i.sector == s) for s in ("automotive", "medical", "energy")}
        covered = sorted(h for h, ts in hazard_themes.items() if key in ts)
        mentioned = sorted(r for r, ts in req_themes.items() if key in ts) if not covered else []
        ordered = sorted(items, key=lambda i: i.date, reverse=True)
        picks: list[Incident] = []
        for sector in ("automotive", "medical", "energy"):  # one per sector first, then most recent
            picks += [i for i in ordered if i.sector == sector][:1]
        picks += [i for i in ordered if i not in picks]
        out.append(
            Suggestion(
                theme=key,
                label=THEMES[key][0],
                status="covered" if covered else "missing",
                incidents=len(items),
                by_sector=by_sector,
                examples=picks[:examples],
                covered_by=covered,
                mentioned_in=mentioned,
                matched={i.key: matched_phrase(i.problem, key) for i in picks[:examples]},
            )
        )
    out.sort(key=lambda s: (s.status != "missing", -s.sectors, -s.incidents, s.theme))
    return out
