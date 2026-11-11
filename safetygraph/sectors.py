"""Sector profiles: integrity schemes and the standard clauses each check relates to.

Clause references are pointers for the engineer, not quotations. Confirm them
against your licensed edition of the standard.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Sector:
    key: str
    label: str
    standards: str
    levels: dict[str, int]  # canonical label -> rank
    refs: dict[str, list[str]] = field(default_factory=dict)
    min_mitigation_level: int = 1  # hazards at or above this rank need a mitigating requirement

    def parse(self, raw) -> tuple[str, int] | None:
        """Turn free-text integrity ('asil-d', 'SIL3', 'class C', 'D') into (label, rank)."""
        if raw is None or str(raw).strip() == "":
            return None
        token = re.sub(r"[\s_\-]", "", str(raw)).upper()
        for label, rank in self.levels.items():
            key = re.sub(r"[\s_\-]", "", label).upper()
            short = re.sub(r"^(ASIL|SIL|CLASS)", "", key)
            if token in (key, short):
                return label, rank
        return None

    def label_for(self, rank: int | None) -> str:
        if rank is None:
            return "unrated"
        for label, r in self.levels.items():
            if r == rank:
                return label
        return str(rank)

    def refs_for(self, rule: str) -> list[str]:
        return list(self.refs.get(rule, []))


AUTOMOTIVE = Sector(
    key="automotive",
    label="Automotive",
    standards="ISO 26262:2018",
    levels={"QM": 0, "ASIL A": 1, "ASIL B": 2, "ASIL C": 3, "ASIL D": 4},
    refs={
        "integrity_mismatch": ["ISO 26262-3:2018 cl. 6 (hazard analysis and risk assessment, ASIL determination)"],
        "hazard_unmitigated": [
            "ISO 26262-3:2018 cl. 6 (safety goals)",
            "ISO 26262-3:2018 cl. 7 (functional safety concept)",
        ],
        "integrity_inheritance": [
            "ISO 26262-8:2018 cl. 6 (specification and management of safety requirements)",
            "ISO 26262-9:2018 cl. 5 (ASIL decomposition)",
        ],
        "requirement_orphan": ["ISO 26262-8:2018 cl. 6 (traceability of safety requirements)"],
        "requirement_unallocated": ["ISO 26262-4:2018 cl. 6 (technical safety concept, allocation)"],
        "requirement_unverified": [
            "ISO 26262-8:2018 cl. 9 (verification)",
            "ISO 26262-6:2018 cl. 9-11 (software verification and testing)",
        ],
        "component_no_code": ["ISO 26262-6:2018 cl. 8 (software unit design and implementation)"],
        "result_missing": ["ISO 26262-8:2018 cl. 9 (verification)"],
        "result_failed": ["ISO 26262-8:2018 cl. 9 (verification)"],
        "result_stale": [
            "ISO 26262-8:2018 cl. 8 (change management)",
            "ISO 26262-8:2018 cl. 9 (verification)",
        ],
        "change_impact": [
            "ISO 26262-8:2018 cl. 8 (change management, impact analysis)",
            "ISO 26262-8:2018 cl. 7 (configuration management)",
        ],
    },
)

MEDICAL = Sector(
    key="medical",
    label="Medical devices",
    standards="IEC 62304:2006+A1:2015 / ISO 14971:2019",
    levels={"Class A": 1, "Class B": 2, "Class C": 3},
    refs={
        "hazard_unmitigated": [
            "ISO 14971:2019 cl. 7 (risk control)",
            "IEC 62304 cl. 7.2 (risk control measures)",
        ],
        "integrity_inheritance": ["IEC 62304 cl. 4.3 (software safety classification)"],
        "requirement_orphan": ["IEC 62304 cl. 7.3.3 (traceability)"],
        "requirement_unallocated": ["IEC 62304 cl. 5.3 (software architectural design)"],
        "requirement_unverified": [
            "IEC 62304 cl. 5.7 (software system testing)",
            "ISO 14971:2019 cl. 7.2 (verification of risk control measures)",
        ],
        "component_no_code": ["IEC 62304 cl. 5.5 (software unit implementation and verification)"],
        "result_missing": ["IEC 62304 cl. 5.7 (software system testing)"],
        "result_failed": ["IEC 62304 cl. 5.7 (software system testing)"],
        "result_stale": [
            "IEC 62304 cl. 7.4 (risk management of software changes)",
            "IEC 62304 cl. 5.7 (software system testing)",
        ],
        "change_impact": [
            "IEC 62304 cl. 7.4 (risk management of software changes)",
            "IEC 62304 cl. 8 (configuration management)",
        ],
    },
)

ENERGY = Sector(
    key="energy",
    label="Energy / industrial",
    standards="IEC 61508:2010",
    levels={"non-SIL": 0, "SIL 1": 1, "SIL 2": 2, "SIL 3": 3, "SIL 4": 4},
    refs={
        "hazard_unmitigated": [
            "IEC 61508-1:2010 cl. 7.4 (hazard and risk analysis)",
            "IEC 61508-1:2010 cl. 7.5 (overall safety requirements)",
        ],
        "integrity_inheritance": ["IEC 61508-1:2010 cl. 7.6 (overall safety requirements allocation)"],
        "requirement_orphan": ["IEC 61508-1:2010 cl. 7.6 (overall safety requirements allocation)"],
        "requirement_unallocated": ["IEC 61508-1:2010 cl. 7.6 (overall safety requirements allocation)"],
        "requirement_unverified": ["IEC 61508-3:2010 cl. 7.9 (software verification)"],
        "component_no_code": ["IEC 61508-3:2010 cl. 7.4 (software design and development)"],
        "result_missing": ["IEC 61508-3:2010 cl. 7.9 (software verification)"],
        "result_failed": ["IEC 61508-3:2010 cl. 7.9 (software verification)"],
        "result_stale": [
            "IEC 61508-3:2010 cl. 7.8 (software modification)",
            "IEC 61508-3:2010 cl. 7.9 (software verification)",
        ],
        "change_impact": [
            "IEC 61508-3:2010 cl. 7.8 (software modification)",
            "IEC 61508-1:2010 cl. 7.16 (overall modification and retrofit)",
        ],
    },
)

SECTORS = {s.key: s for s in (AUTOMOTIVE, MEDICAL, ENERGY)}


def get_sector(key: str) -> Sector:
    try:
        return SECTORS[key.lower()]
    except KeyError:
        raise ValueError(f"unknown sector '{key}', expected one of: {', '.join(SECTORS)}") from None


def asil_from_sec(severity, exposure, controllability) -> str | None:
    """ASIL from ISO 26262-3 severity/exposure/controllability classes.

    Uses the additive form of the ASIL table: S+E+C of 10 is D, 9 C, 8 B, 7 A,
    anything lower QM. Any class of 0 gives QM. Returns None if a class is missing.
    """
    try:
        s, e, c = (int(str(v).strip().upper().lstrip("SEC")) for v in (severity, exposure, controllability))
    except (TypeError, ValueError):
        return None
    if not (0 <= s <= 3 and 0 <= e <= 4 and 0 <= c <= 3):
        return None
    if 0 in (s, e, c):
        return "QM"
    return {10: "ASIL D", 9: "ASIL C", 8: "ASIL B", 7: "ASIL A"}.get(s + e + c, "QM")
