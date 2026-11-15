"""SafetyGraph app: a local web server (127.0.0.1 only) with a JSON API and a browser UI.

Sample projects under examples/ are read-only (the demo and tests depend on them);
make a copy to edit. Your own projects live under projects/.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yaml

from .graph import TraceGraph
from .html import build_data
from .impact import analyse_impact
from .loader import PLURAL, ProjectError, load_project
from .model import KINDS, LINK_FIELDS
from .report import chain
from .sectors import SECTORS, get_sector

HOME = Path(__file__).resolve().parents[1]
SAMPLES = HOME / "examples"
MINE = HOME / "projects"
STATIC = Path(__file__).resolve().parent / "static"
DEFAULT_PORT = 8765
# Online demo mode (e.g. Vercel): any host name, view-only, no local AI.
HOSTED = os.environ.get("SAFETYGRAPH_HOSTED") == "1"
VIEW_ONLY = "The AI runs on your own computer: download the SafetyGraph app to ask it questions."

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$")


class ApiError(Exception):
    pass


class NotFound(Exception):
    pass


BROWSER_OPS = {"/api/project", "/api/impact", "/api/artifact", "/api/artifact/delete", "/api/record",
               "/api/project/copy"}
WRITE_OPS = {"/api/artifact", "/api/artifact/delete", "/api/record"}


# -- libraries are loaded once --------------------------------------------------

_cache: dict = {}
_lock = threading.Lock()


def libraries():
    with _lock:
        if "regs" not in _cache:
            from .incidents import load_library
            from .regs import RegLibrary

            _cache["regs"] = RegLibrary.load()
            _cache["incidents"] = load_library()
        return _cache["regs"], _cache["incidents"]


# -- projects ---------------------------------------------------------------------

# Online demo: a visitor's own projects live in their browser (localStorage). Each
# request carries the project's files; the server works on them in a temporary folder
# and sends the changed files back. Nothing is kept on the server.
BROWSER = "browser/"
MAX_FILES, MAX_BYTES = 300, 900_000
_SAFE_PATH = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]*(/[A-Za-z0-9_][A-Za-z0-9_.\-]*)*$")
_box = threading.local()


def _check_files(files) -> dict[str, str]:
    if not isinstance(files, dict) or not files:
        raise ApiError("project files missing")
    if len(files) > MAX_FILES or sum(len(str(v)) for v in files.values()) > MAX_BYTES:
        raise ApiError("This browser project is too large for the online demo.")
    for name, text in files.items():
        if not isinstance(name, str) or not isinstance(text, str) or not _SAFE_PATH.match(name) or len(name) > 200:
            raise ApiError("invalid file name in project")
    if "project.yaml" not in files:
        raise ApiError("project.yaml missing")
    return files


def export_files(root: Path) -> dict[str, str]:
    out = {}
    for f in sorted(root.rglob("*")):
        if f.is_file() and not f.is_symlink() and not f.name.endswith("-report.html"):
            try:
                out[f.relative_to(root).as_posix()] = f.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue  # projects are text; skip anything else
    return out


class sandbox:
    """Materialise a browser project's files in a temp folder for one request."""

    def __init__(self, files):
        self.files = _check_files(files)

    def __enter__(self) -> Path:
        self.tmp = tempfile.TemporaryDirectory(prefix="sg-")
        root = Path(self.tmp.name) / "p"
        for name, text in self.files.items():
            f = root / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, encoding="utf-8")
        _box.dir = root
        return root

    def __exit__(self, *exc):
        _box.dir = None
        self.tmp.cleanup()


def _browser_key(name: str) -> str:
    return f"{BROWSER}{_slug(name)}-{secrets.token_hex(3)}"



def list_projects() -> list[dict]:
    out = []
    for root, sample in ((SAMPLES, True), (MINE, False)):
        if not root.exists():
            continue
        for d in sorted(root.iterdir()):
            if (d / "project.yaml").is_file():
                meta = yaml.safe_load((d / "project.yaml").read_text(encoding="utf-8")) or {}
                out.append(
                    {
                        "key": f"{root.name}/{d.name}",
                        "name": str(meta.get("name", d.name)),
                        "sector": str(meta.get("sector", "")),
                        "sample": sample,
                    }
                )
    return out


def project_dir(key: str) -> tuple[Path, bool]:
    if key.startswith(BROWSER):
        d = getattr(_box, "dir", None)
        if d is None:
            raise ApiError("This project is stored in your browser; reload the page.")
        return d, False
    for p in list_projects():
        if p["key"] == key:
            root = SAMPLES if p["sample"] else MINE
            return root / key.split("/", 1)[1], p["sample"]
    raise ApiError(f"unknown project: {key}")


def editable_dir(key: str) -> Path:
    path, sample = project_dir(key)
    if sample:
        raise ApiError("Sample projects are read-only. Use 'Make my own copy' to edit.")
    return path


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
    return s or "project"


def _unique_dir(base: str) -> Path:
    MINE.mkdir(parents=True, exist_ok=True)
    d, n = MINE / base, 2
    while d.exists():
        d, n = MINE / f"{base}-{n}", n + 1
    return d


def new_project(name: str, sector: str):
    name = name.strip()
    if not name:
        raise ApiError("Give the project a name.")
    if sector not in SECTORS:
        raise ApiError("Choose a sector.")
    files = {"project.yaml": yaml.safe_dump({"name": name, "sector": sector, "keywords": []}, sort_keys=False)}
    for kind in KINDS:
        files[f"{PLURAL[kind]}.yaml"] = yaml.safe_dump({PLURAL[kind]: []})
    if HOSTED:
        return {"key": _browser_key(name), "name": name, "sector": sector, "files": files}
    d = _unique_dir(_slug(name))
    d.mkdir(parents=True)
    for fname, text in files.items():
        (d / fname).write_text(text, encoding="utf-8")
    (d / "src").mkdir()
    return f"projects/{d.name}"


def _copy_name(meta: dict, fallback: str) -> str:
    base = re.sub(r"\s*\(sample\)\s*", " ", str(meta.get("name", fallback))).strip()
    base = re.sub(r"\s*\(my copy\)$", "", base)
    return f"{base} (my copy)"


def copy_project(key: str):
    src, _ = project_dir(key)
    if HOSTED:
        files = export_files(src)
        meta = yaml.safe_load(files.get("project.yaml", "")) or {}
        meta["name"] = _copy_name(meta, src.name)
        files["project.yaml"] = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True)
        return {"key": _browser_key(meta["name"]), "name": meta["name"], "sector": str(meta.get("sector", "")),
                "files": files}
    d = _unique_dir(f"{src.name}-copy")
    shutil.copytree(src, d, ignore=shutil.ignore_patterns("*-report.html"))
    meta_path = d / "project.yaml"
    meta = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
    meta["name"] = _copy_name(meta, src.name)
    meta_path.write_text(yaml.safe_dump(meta, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return f"projects/{d.name}"


# -- editing artifacts --------------------------------------------------------------


def _kind_file(root: Path, kind: str) -> Path:
    plural = PLURAL[kind]
    if (root / f"{plural}.csv").exists() and not (root / f"{plural}.yaml").exists():
        raise ApiError(f"{plural} are kept in a CSV file; edit that file in a spreadsheet.")
    return root / f"{plural}.yaml"


def _read_rows(path: Path, plural: str) -> list[dict]:
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    rows = data.get(plural) if isinstance(data, dict) else data
    return list(rows or [])


def _write_rows(path: Path, plural: str, rows: list[dict]) -> None:
    path.write_text(yaml.safe_dump({plural: rows}, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")


def save_artifact(key: str, kind: str, data: dict, is_new: bool) -> str:
    root = editable_dir(key)
    if kind not in KINDS:
        raise ApiError("unknown kind")
    aid = str(data.get("id", "")).strip()
    if not _ID.match(aid):
        raise ApiError("ID must start with a letter or digit and use only letters, digits, '-', '_' or '.'")
    if not str(data.get("title", "")).strip():
        raise ApiError("Title is required.")
    project = load_project(root)
    if is_new and aid in project.artifacts:
        raise ApiError(f"{aid} already exists.")
    if not is_new and (aid not in project.artifacts or project.artifacts[aid].kind != kind):
        raise ApiError(f"{aid} not found.")

    row: dict = {"id": aid, "title": str(data["title"]).strip()}
    if str(data.get("text", "")).strip():
        row["text"] = str(data["text"]).strip()
    if data.get("integrity"):
        if get_sector(project.sector).parse(data["integrity"]) is None:
            raise ApiError(f"'{data['integrity']}' is not a valid level for this sector.")
        row["integrity"] = data["integrity"]
    for link in LINK_FIELDS[kind]:
        values = [v for v in (data.get(link) or []) if v]
        if values:
            row[link] = values
    if kind == "component":
        files = [f.strip() for f in re.split(r"[,\n]", str(data.get("files", ""))) if f.strip()]
        for f in files:
            if f.startswith("/") or ".." in Path(f).parts:
                raise ApiError("File paths must be inside the project folder, e.g. src/monitor.c")
        if files:
            row["files"] = files
    for k, v in (data.get("attrs") or {}).items():
        if re.match(r"^[a-z_]{1,30}$", str(k)) and str(v).strip():
            row[k] = str(v).strip()

    path = _kind_file(root, kind)
    rows = _read_rows(path, PLURAL[kind])
    for i, r in enumerate(rows):
        if str(r.get("id")) == aid:
            rows[i] = row
            break
    else:
        rows.append(row)
    _write_rows(path, PLURAL[kind], rows)
    return aid


def delete_artifact(key: str, aid: str) -> None:
    root = editable_dir(key)
    project = load_project(root)
    art = project.artifacts.get(aid)
    if art is None:
        raise ApiError(f"{aid} not found.")
    for kind in KINDS:
        path = root / f"{PLURAL[kind]}.yaml"
        if not path.exists():
            continue
        rows = _read_rows(path, PLURAL[kind])
        changed = False
        kept = []
        for r in rows:
            if str(r.get("id")) == aid:
                changed = True
                continue
            for link in LINK_FIELDS[kind]:  # remove references to the deleted item
                vals = r.get(link)
                if isinstance(vals, list) and aid in vals:
                    r[link] = [v for v in vals if v != aid]
                    if not r[link]:
                        del r[link]
                    changed = True
            kept.append(r)
        if changed:
            _write_rows(path, PLURAL[kind], kept)
    results = root / "results.yaml"
    if art.kind == "test" and results.exists():
        rows = [r for r in _read_rows(results, "results") if str(r.get("test")) != aid]
        _write_rows(results, "results", rows)


def record_result(key: str, test: str, status: str, note: str = "") -> str:
    root = editable_dir(key)
    if status not in ("pass", "fail"):
        raise ApiError("status must be pass or fail")
    project = load_project(root)
    if test not in project.artifacts or project.artifacts[test].kind != "test":
        raise ApiError(f"unknown test {test}")
    fp = TraceGraph(project).fingerprint(test)
    path = root / "results.yaml"
    rows = _read_rows(path, "results")
    entry = {"test": test, "status": status, "date": dt.date.today().isoformat(), "fingerprint": fp}
    if note.strip():
        entry["note"] = note.strip()
    rows.append(entry)
    _write_rows(path, "results", rows)
    return fp


# -- read endpoints -------------------------------------------------------------------


def project_payload(key: str) -> dict:
    path, sample = project_dir(key)
    regs, incidents = libraries()
    data = build_data(load_project(path), incidents=incidents, reglib=regs)
    data["key"] = key
    data["sample"] = sample
    data["results"] = {}
    project = load_project(path)
    for t in project.of_kind("test"):
        hist = [r for r in project.results if r.test == t.id]
        data["results"][t.id] = [{"status": r.status, "date": r.date, "note": r.note} for r in hist[-5:]]
    return data


def impact_payload(key: str, changed: list[str]) -> dict:
    path, _ = project_dir(key)
    project = load_project(path)
    rep = analyse_impact(project, changed)

    def pack(items):
        return [{"id": i.id, "kind": i.kind, "title": i.title, "integrity": i.integrity, "role": i.role,
                 "note": i.note, "why": chain(i.path)} for i in items]

    return {
        "hazards": pack(rep.hazards),
        "requirements": pack(rep.requirements),
        "components": pack(rep.components),
        "tests": pack(rep.tests),
        "untraced": rep.untraced,
        "unknown": rep.unknown,
        "highest": rep.highest_integrity,
        "refs": rep.refs,
    }


def regs_search(q: str, sector: str | None) -> list[dict]:
    regs, _ = libraries()
    return [
        {"citation": c.citation, "heading": c.heading, "context": c.context, "text": c.text, "url": c.url,
         "score": round(s, 1)}
        for c, s in regs.search(q, k=10, sector=sector or None)
    ]


def ask(question: str, sector: str | None) -> dict:
    from . import llm

    regs, _ = libraries()
    hits = [c for c, _ in regs.search(question, k=6, sector=sector or None)]
    sources = [{"n": i, "citation": c.citation, "text": c.text, "url": c.url} for i, c in enumerate(hits, 1)]
    if not hits:
        return {"answer": "", "note": "No clause in the regulation library matches this question.", "sources": []}
    try:
        model = llm.pick_model()
        text, valid, invalid = llm.answer(question, hits, model)
    except llm.LLMUnavailable as exc:
        return {"answer": "", "note": f"The local AI model is not running ({exc}). Showing the matching clauses.",
                "sources": sources}
    return {"answer": text, "model": model, "cited": valid, "invalid": invalid, "sources": sources}


def status() -> dict:
    from . import llm

    regs, incidents = libraries()
    model = None
    if not HOSTED:
        try:
            model = llm.pick_model()
        except llm.LLMUnavailable:
            pass
    return {"model": model, "hosted": HOSTED, "clauses": len(regs), "recalls": len(incidents),
            "sectors": {k: {"label": s.label, "levels": list(s.levels)} for k, s in SECTORS.items()}}


# -- HTTP ------------------------------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    server_version = "SafetyGraph"

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            raise ApiError("request too large")
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            raise ApiError("invalid JSON") from None

    def _guard(self) -> None:
        # Only accept requests addressed to this machine (blocks DNS-rebinding style access).
        host = (self.headers.get("Host") or "").split(":")[0]
        if HOSTED:
            return
        if host not in ("127.0.0.1", "localhost"):
            raise ApiError("forbidden host")

    def do_GET(self):
        try:
            self._guard()
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path in ("/", "/index.html"):
                self._send(200, (STATIC / "app.html").read_bytes(), "text/html; charset=utf-8")
            elif url.path == "/api/status":
                self._json(status())
            elif url.path == "/api/projects":
                self._json(list_projects())
            elif url.path == "/api/project":
                self._json(project_payload(q.get("key", "")))
            elif url.path == "/api/regs/search":
                self._json(regs_search(q.get("q", ""), q.get("sector")))
            else:
                self._json({"error": "not found"}, 404)
        except (ApiError, ProjectError, ValueError) as exc:
            self._json({"error": str(exc)}, 400)

    def do_POST(self):
        try:
            self._guard()
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                raise ApiError("expected JSON")
            body = self._body()
            path = urlparse(self.path).path
            key = str(body.get("key", ""))
            if HOSTED and path in ("/api/ask", "/api/quit"):
                raise ApiError(VIEW_ONLY)
            if HOSTED and key.startswith(BROWSER) and path in BROWSER_OPS:
                with sandbox(body.get("files")) as root:
                    out = self._post(path, body)
                    if path in WRITE_OPS:
                        out["files"] = export_files(root)
                self._json(out)
                return
            self._json(self._post(path, body))
        except NotFound:
            self._json({"error": "not found"}, 404)
        except (ApiError, ProjectError, ValueError, yaml.YAMLError) as exc:
            self._json({"error": str(exc)}, 400)

    def _post(self, path: str, body: dict) -> dict:
        key = str(body.get("key", ""))
        if path == "/api/project":
            return project_payload(key)
        if path == "/api/impact":
            return impact_payload(key, [str(c) for c in (body.get("changed") or [])])
        if path == "/api/ask":
            return ask(str(body.get("question", "")), body.get("sector"))
        if path == "/api/artifact":
            return {"ok": True, "id": save_artifact(key, str(body.get("kind", "")), body.get("data") or {},
                                                    bool(body.get("is_new")))}
        if path == "/api/artifact/delete":
            delete_artifact(key, str(body.get("id", "")))
            return {"ok": True}
        if path == "/api/record":
            return {"ok": True, "fingerprint": record_result(key, str(body.get("test", "")),
                                                             str(body.get("status", "")), str(body.get("note", "")))}
        if path in ("/api/project/new", "/api/project/copy"):
            r = (new_project(str(body.get("name", "")), str(body.get("sector", "")))
                 if path == "/api/project/new" else copy_project(key))
            return {"ok": True, **r} if isinstance(r, dict) else {"ok": True, "key": r}
        if path == "/api/quit":
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return {"ok": True}
        raise NotFound()

def serve(port: int = DEFAULT_PORT, open_browser: bool = True) -> int:
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        url = f"http://127.0.0.1:{port}/"
        print(f"SafetyGraph is already running: {url}")
        if open_browser:
            webbrowser.open(url)
        return 0
    url = f"http://127.0.0.1:{port}/"
    print(f"SafetyGraph is running at {url}  (close with Quit in the app, or Ctrl+C here)")
    threading.Thread(target=libraries, daemon=True).start()  # warm the libraries
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    httpd.server_close()
    return 0
