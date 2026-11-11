"""Public incident library: recalls from three sectors, normalised into one shape.

Sources (all public, no key needed):
- NHTSA vehicle recalls          (automotive)   api.nhtsa.gov
- openFDA medical device recalls (medical)      api.fda.gov
- CPSC product recalls           (energy / consumer power products)  saferproducts.gov
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
from dataclasses import asdict, dataclass
from pathlib import Path

from .regs import _get

DEFAULT_DIR = Path(__file__).resolve().parents[1] / "data" / "incidents"

# What to pull by default: technologies around battery-powered safety systems.
DEFAULT_QUERIES = {
    "nhtsa": [  # (make, model, years) of high-volume battery-electric vehicles
        ("chevrolet", "bolt ev", range(2017, 2023)),
        ("chevrolet", "bolt euv", range(2022, 2024)),
        ("tesla", "model 3", range(2018, 2025)),
        ("tesla", "model y", range(2020, 2025)),
        ("ford", "mustang mach-e", range(2021, 2025)),
        ("hyundai", "kona electric", range(2019, 2024)),
        ("hyundai", "ioniq 5", range(2022, 2025)),
        ("kia", "ev6", range(2022, 2025)),
        ("nissan", "leaf", range(2018, 2025)),
        ("volkswagen", "id.4", range(2021, 2025)),
        ("rivian", "r1t", range(2022, 2025)),
        ("bmw", "i3", range(2017, 2022)),
    ],
    "fda": ["lithium", "battery", "overheat", "charger", "software", "infusion pump", "occlusion", "alarm"],
    "cpsc": ["lithium", "battery", "power station", "solar", "charger", "e-bike", "inverter"],
}


@dataclass
class Incident:
    key: str  # source:id
    source: str  # nhtsa | fda | cpsc
    sector: str  # automotive | medical | energy
    id: str
    date: str
    title: str
    product: str
    component: str
    description: str  # what is wrong
    consequence: str  # what can happen
    url: str

    @property
    def text(self) -> str:
        """Everything known about the recall: used to decide if it concerns the project's technology."""
        return f"{self.title} {self.component} {self.description} {self.consequence}"

    @property
    def problem(self) -> str:
        """Only the text that describes what went wrong: used to tag failure themes.

        CPSC descriptions describe the product itself ("this recall involves a charger
        with a USB cable ..."), so for CPSC the defect is in the title ("... Due to Fire
        Hazard") and the hazard statement, not the description.
        """
        if self.source == "cpsc":
            # "Acme Recalls USB Chargers Due to Fire Hazard": the product name comes
            # before "Due to", the problem after it.
            parts = re.split(r"\bdue to\b", self.title, maxsplit=1, flags=re.I)
            reason = parts[1] if len(parts) == 2 else self.title
            return f"{reason} {self.consequence}"
        return f"{self.component} {self.description} {self.consequence}"


def _json(url: str) -> object:
    return json.loads(_get(url, timeout=60))


def _first(value) -> str:
    if isinstance(value, list):
        return "; ".join(str(v.get("Name", v)) if isinstance(v, dict) else str(v) for v in value)
    return str(value or "")


def fetch_nhtsa(vehicles=None, log=print) -> list[Incident]:
    out: dict[str, Incident] = {}
    for make, model, years in vehicles or DEFAULT_QUERIES["nhtsa"]:
        for year in years:
            q = urllib.parse.urlencode({"make": make, "model": model, "modelYear": year})
            try:
                data = _json(f"https://api.nhtsa.gov/recalls/recallsByVehicle?{q}")
            except urllib.error.HTTPError as exc:
                if exc.code != 400:  # 400 means no such make/model/year
                    log(f"    nhtsa {make} {model} {year}: {exc}")
                continue
            except Exception as exc:
                log(f"    nhtsa {make} {model} {year}: {exc}")
                continue
            for r in data.get("results", []):
                cid = r.get("NHTSACampaignNumber", "")
                if not cid or cid in out:
                    continue
                d = r.get("ReportReceivedDate", "")
                if len(d) == 10 and d[2] == "/":  # dd/mm/yyyy
                    d = f"{d[6:]}-{d[3:5]}-{d[:2]}"
                out[cid] = Incident(
                    key=f"nhtsa:{cid}",
                    source="nhtsa",
                    sector="automotive",
                    id=cid,
                    date=d,
                    title=f"{r.get('Make', '').title()} {r.get('Model', '').title()} recall {cid}",
                    product=f"{r.get('Make', '')} {r.get('Model', '')}".title(),
                    component=r.get("Component", ""),
                    description=r.get("Summary", ""),
                    consequence=r.get("Consequence", ""),
                    url=f"https://www.nhtsa.gov/?nhtsaId={cid}",
                )
    return list(out.values())


def fetch_fda(terms=None, limit: int = 100, log=print) -> list[Incident]:
    out: dict[str, Incident] = {}
    for term in terms or DEFAULT_QUERIES["fda"]:
        search = f'reason_for_recall:"{term}"'
        q = urllib.parse.urlencode({"search": search, "limit": limit, "sort": "event_date_initiated:desc"})
        try:
            data = _json(f"https://api.fda.gov/device/recall.json?{q}")
        except Exception as exc:
            log(f"    fda '{term}': {exc}")
            continue
        for r in data.get("results", []):
            rid = r.get("product_res_number") or r.get("cfres_id", "")
            if not rid or rid in out:
                continue
            name = (r.get("openfda") or {}).get("device_name", "")
            product = r.get("product_description", "")
            out[rid] = Incident(
                key=f"fda:{rid}",
                source="fda",
                sector="medical",
                id=rid,
                date=r.get("event_date_initiated", ""),
                title=f"{r.get('recalling_firm', '')} device recall {rid}",
                product=(name or product)[:160],
                component=r.get("root_cause_description", ""),
                description=r.get("reason_for_recall", ""),
                consequence="",
                url=f"https://www.accessdata.fda.gov/scripts/cdrh/cfdocs/cfRES/res.cfm?id={r.get('cfres_id', '')}",
            )
    return list(out.values())


def fetch_cpsc(terms=None, log=print) -> list[Incident]:
    out: dict[str, Incident] = {}
    for term in terms or DEFAULT_QUERIES["cpsc"]:
        q = urllib.parse.urlencode({"format": "json", "ProductName": term})
        try:
            data = _json(f"https://www.saferproducts.gov/RestWebServices/Recall?{q}")
        except Exception as exc:
            log(f"    cpsc '{term}': {exc}")
            continue
        for r in data if isinstance(data, list) else []:
            rid = str(r.get("RecallNumber") or r.get("RecallID") or "")
            if not rid or rid in out:
                continue
            products = r.get("Products") or []
            out[rid] = Incident(
                key=f"cpsc:{rid}",
                source="cpsc",
                sector="energy",
                id=rid,
                date=str(r.get("RecallDate", ""))[:10],
                title=r.get("Title", ""),
                product=_first(products)[:160],
                component="",
                description=r.get("Description", ""),
                consequence=_first(r.get("Hazards") or []),
                url=r.get("URL", ""),
            )
    return list(out.values())


FETCHERS = {"nhtsa": fetch_nhtsa, "fda": fetch_fda, "cpsc": fetch_cpsc}


def fetch_library(out_dir: Path = DEFAULT_DIR, sources=None, log=print) -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    for name in sources or FETCHERS:
        log(f"  fetching {name} ...")
        items = FETCHERS[name](log=log)
        if not items:
            log(f"  {name}: nothing fetched, keeping any existing file")
            continue
        items.sort(key=lambda i: (i.date, i.id), reverse=True)
        (out_dir / f"{name}.json").write_text(json.dumps([asdict(i) for i in items], indent=1), encoding="utf-8")
        counts[name] = len(items)
        log(f"  {name}: {len(items)} records")
    return counts


def load_library(directory: Path = DEFAULT_DIR) -> list[Incident]:
    items: list[Incident] = []
    if directory.exists():
        for f in sorted(directory.glob("*.json")):
            items.extend(Incident(**d) for d in json.loads(f.read_text(encoding="utf-8")))
    return items
