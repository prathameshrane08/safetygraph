"""Public regulation library: fetch eCFR text, split it into citable clauses, search it.

US federal regulations are public domain, so their full text can be stored and
quoted. Licensed standards (ISO, IEC) are only ever referenced by clause number.
"""

from __future__ import annotations

import gzip
import json
import re
import ssl
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path

from .text import BM25, tokens

USER_AGENT = "safetygraph/0.1 (regulation research tool)"
ECFR = "https://www.ecfr.gov/api/versioner/v1"
DEFAULT_DIR = Path(__file__).resolve().parents[1] / "data" / "regs"

SOURCES = [
    {"key": "fmvss-305", "sectors": ["automotive"], "title": 49, "part": "571", "section": "571.305",
     "name": "FMVSS 305: electric vehicles, electrolyte spillage and electrical shock protection"},
    {"key": "fmvss-305a", "sectors": ["automotive"], "title": 49, "part": "571", "section": "571.305a",
     "name": "FMVSS 305a: electric-powered vehicles, electric powertrain integrity"},
    {"key": "49cfr173-185", "sectors": ["automotive", "energy", "medical"], "title": 49, "part": "173", "section": "173.185",
     "name": "49 CFR 173.185: lithium cells and batteries"},
    {"key": "21cfr820", "sectors": ["medical"], "title": 21, "part": "820",
     "name": "21 CFR 820: quality management system regulation"},
    {"key": "21cfr803", "sectors": ["medical"], "title": 21, "part": "803",
     "name": "21 CFR 803: medical device reporting"},
    {"key": "21cfr806", "sectors": ["medical"], "title": 21, "part": "806",
     "name": "21 CFR 806: reports of corrections and removals"},
    {"key": "29cfr1910-269", "sectors": ["energy"], "title": 29, "part": "1910", "section": "1910.269",
     "name": "29 CFR 1910.269: electric power generation, transmission and distribution"},
]


@dataclass
class Clause:
    key: str  # unique within the corpus
    citation: str  # e.g. "49 CFR 571.305 S5.3" or "21 CFR 820.10(c)(2)"
    source: str
    sectors: list[str]
    section: str
    heading: str
    text: str
    context: str  # opening of the parent paragraph, so list items keep their meaning
    url: str


# -- fetching -----------------------------------------------------------------


def ssl_context() -> ssl.SSLContext:
    """Verified TLS context. python.org builds on macOS ship without CA roots, so
    use certifi when installed, else the system bundle."""
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        for path in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
            if Path(path).exists():
                return ssl.create_default_context(cafile=path)
        return ssl.create_default_context()


def _get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as resp:
        data = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            data = gzip.decompress(data)
    return data


def latest_date(title: int) -> str:
    data = json.loads(_get(f"{ECFR}/titles.json"))
    for t in data["titles"]:
        if t["number"] == title:
            return t["latest_issue_date"]
    raise RuntimeError(f"title {title} not found on eCFR")


def fetch_source(src: dict) -> tuple[str, bytes]:
    date = latest_date(src["title"])
    params = {"part": src["part"]}
    if "section" in src:
        params["section"] = src["section"]
    url = f"{ECFR}/full/{date}/title-{src['title']}.xml?{urllib.parse.urlencode(params)}"
    return date, _get(url, timeout=120)


# -- parsing ------------------------------------------------------------------

_ROMAN = re.compile(r"^(?=[ivxl]+$)l?x{0,3}(ix|iv|v?i{0,3})$")
_FMVSS_LABEL = re.compile(r"^(S\d+(?:\.\d+)*)\.?(?=\s|$)")
_CFR_LABEL = re.compile(r"^\((\w{1,5})\)")
_INNER_LABEL = re.compile(r"^\(\w{1,5}\)\s*[^()]{0,160}?[—-]\s*\((\w{1,5})\)")


def _text(el) -> str:
    return " ".join("".join(el.itertext()).split())


def _cfr_level(label: str, stack: list[str]) -> int:
    if label.isdigit():
        return 2
    if label.isupper():
        return 4
    if _ROMAN.match(label):
        if len(stack) >= 2:
            return 3
        if stack and len(label) == 1 and ord(label) == ord(stack[0][-1]) + 1:
            return 1  # (h) followed by (i): a letter, not roman one
        if len(label) > 1:
            return 3
    return 1


def parse_xml(src: dict, xml: bytes) -> list[Clause]:
    root = ET.fromstring(xml)
    sections = [root] if root.tag == "DIV8" else list(root.iter("DIV8"))
    clauses: list[Clause] = []
    seen: dict[str, int] = {}
    title = src["title"]
    for sec in sections:
        number = sec.get("N", "")
        head_el = sec.find("HEAD")
        heading = _text(head_el) if head_el is not None else number
        if "[Reserved]" in heading:
            continue
        stack: list[str] = []
        openings: dict[str, str] = {}  # label path -> opening text
        fmvss_label = ""
        for p in sec.iter():
            if p.tag not in ("P", "FP"):
                continue
            text = _text(p)
            if not text:
                continue
            m = _FMVSS_LABEL.match(text)
            if m:
                fmvss_label = m.group(1)
                path = fmvss_label
                parent = fmvss_label.rsplit(".", 1)[0] if "." in fmvss_label else ""
                context = openings.get(parent, "")
                openings[path] = text[:240]
                citation = f"{title} CFR {number} {fmvss_label}"
                anchor = ""
            elif fmvss_label:
                path = fmvss_label
                context = openings.get(fmvss_label, "")
                citation = f"{title} CFR {number} {fmvss_label}"
                anchor = ""
            else:
                m2 = _CFR_LABEL.match(text)
                if m2:
                    labels = [m2.group(1)]
                    inner = _INNER_LABEL.match(text)
                    if inner:
                        labels.append(inner.group(1))
                    for lbl in labels:
                        lvl = _cfr_level(lbl, stack)
                        stack = stack[: lvl - 1] + [lbl] if lvl - 1 <= len(stack) else stack + [lbl]
                path = "".join(f"({x})" for x in stack)
                parent_path = "".join(f"({x})" for x in stack[:-1])
                context = openings.get(parent_path, "") if stack else ""
                if m2:
                    openings[path] = text[:240]
                citation = f"{title} CFR {number}{path}"
                anchor = f"#p-{number}{path}" if path else ""
            n = seen.get(citation, 0) + 1
            seen[citation] = n
            clauses.append(
                Clause(
                    key=f"{citation}#{n}",
                    citation=citation,
                    source=src["key"],
                    sectors=list(src["sectors"]),
                    section=number,
                    heading=heading,
                    text=text,
                    context=context if context and not text.startswith(context[:60]) else "",
                    url=f"https://www.ecfr.gov/current/title-{title}/section-{number}{anchor}",
                )
            )
    return clauses


# -- corpus -------------------------------------------------------------------


def fetch_all(out_dir: Path = DEFAULT_DIR, only: list[str] | None = None, log=print) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    done = []
    for src in SOURCES:
        if only and src["key"] not in only:
            continue
        try:
            date, xml = fetch_source(src)
            clauses = parse_xml(src, xml)
        except Exception as exc:  # network or format problem: report and continue
            log(f"  {src['key']}: FAILED ({exc})")
            continue
        payload = {"source": src, "date": date, "clauses": [asdict(c) for c in clauses]}
        (out_dir / f"{src['key']}.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
        log(f"  {src['key']}: {len(clauses)} clauses (eCFR {date})")
        done.append(src["key"])
    return done


class RegLibrary:
    def __init__(self, clauses: list[Clause], dates: dict[str, str] | None = None):
        self.clauses = clauses
        self.dates = dates or {}
        self.index = BM25([tokens(f"{c.heading} {c.context} {c.text}") for c in clauses]) if clauses else None

    @classmethod
    def load(cls, directory: Path = DEFAULT_DIR) -> "RegLibrary":
        clauses: list[Clause] = []
        dates: dict[str, str] = {}
        if directory.exists():
            for f in sorted(directory.glob("*.json")):
                data = json.loads(f.read_text(encoding="utf-8"))
                dates[data["source"]["key"]] = data.get("date", "")
                clauses.extend(Clause(**c) for c in data["clauses"])
        return cls(clauses, dates)

    def __len__(self) -> int:
        return len(self.clauses)

    def search(self, query: str, k: int = 5, sector: str | None = None, min_score: float = 0.5) -> list[tuple[Clause, float]]:
        if not self.index:
            return []
        hits = []
        for i, s in self.index.top(tokens(query), k=len(self.clauses), min_score=min_score):
            c = self.clauses[i]
            if sector and sector not in c.sectors:
                continue
            hits.append((c, s))
            if len(hits) >= k:
                break
        return hits
