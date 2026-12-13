"""Shared reader for the roadmap: parses docs/roadmap/<area>/<id>.md and validates the set.

Imported by check_roadmap.py, render_graph.py and sync_github.py. The header is a small `key: value` subset of YAML
(scalars, bracketed lists, `#` comments), parsed here so the tools stay stdlib only.
"""
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROADMAP_DIR = ROOT / "docs/roadmap"

CONFIG = json.loads((ROOT / "roadmap.json").read_text(encoding="utf-8-sig"))
AREAS = tuple(CONFIG["areas"])
MILESTONES = CONFIG["milestones"]
if not AREAS or len(set(AREAS)) != len(AREAS) or any(
    not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", area) for area in AREAS
):
    raise SystemExit("roadmap.json needs unique lowercase area names in kebab case")
if not MILESTONES or not all(k.strip() and v.strip() for k, v in MILESTONES.items()):
    raise SystemExit("roadmap.json needs named milestones and descriptions")
STATUSES = ("done", "partial", "planned", "blocked")
LANES = ("implementation", "validation", "release", "docs")
SIZES = ("S", "M", "L")
SIZE_HOURS = {"S": "<=1 hour", "M": "1-3 hours", "L": ">3 hours, should be split"}
ENUMS = {
    "area": AREAS, "milestone": tuple(MILESTONES), "status": STATUSES, "lane": LANES, "size": SIZES,
}
REQUIRED = ("id", "title", "area", "milestone", "status", "depends_on", "lane", "modules", "size")
OPTIONAL = ("owner_question",)
LIST_FIELDS = ("depends_on", "modules")
REQUIRED_SECTIONS = ("Goal", "Done when", "Brief")
SECTIONS = REQUIRED_SECTIONS + ("Notes",)
# Lanes whose work lands in code or assets: they need modules for the parallel-work rule to mean anything.
MODULE_LANES = ("implementation", "validation")

ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$")
QUESTION_RE = re.compile(r"^\d+\.\d+$")


@dataclass
class Feature:
    path: Path
    rel: str
    fields: dict
    sections: list = field(default_factory=list)  # [(heading, text)] in file order

    def __getattr__(self, name):
        if name in REQUIRED or name in OPTIONAL:
            return self.fields.get(name)
        raise AttributeError(name)

    def section(self, name):
        for heading, text in self.sections:
            if heading == name:
                return text
        return None


def _strip_comment(value):
    if value[:1] in "\"'":
        end = value.find(value[0], 1)
        return value if end < 0 else value[: end + 1]
    m = re.search(r"\s#", value)
    return (value[: m.start()] if m else value).strip()


def _unquote(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def parse_header(lines, rel, errors, warnings):
    out = {}
    for n, line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = KEY_RE.match(line)
        if not m:
            errors.append(f"{rel}:{n}: header line is not `key: value`: {line.strip()}")
            continue
        key, raw = m.group(1), _strip_comment(m.group(2).strip())
        if key in out:
            errors.append(f"{rel}:{n}: duplicate key `{key}`")
            continue
        if key not in REQUIRED and key not in OPTIONAL:
            warnings.append(f"{rel}:{n}: unknown key `{key}`")
        if key in LIST_FIELDS:
            if not (raw.startswith("[") and raw.endswith("]")):
                errors.append(f"{rel}:{n}: `{key}` must be a bracketed list, e.g. [a, b] or []")
                out[key] = []
                continue
            out[key] = [_unquote(v) for v in raw[1:-1].split(",") if _unquote(v)]
        elif key in OPTIONAL and _unquote(raw).lower() in ("", "none", "null", "~"):
            continue
        else:
            out[key] = _unquote(raw)
    return out


def parse_sections(lines):
    sections, heading, buf, fence = [], None, [], False
    for _, line in lines:
        if line.lstrip().startswith("```"):
            fence = not fence
        m = None if fence else re.match(r"^##\s+(.+?)\s*#*\s*$", line)
        if m:
            if heading is not None:
                sections.append((heading, "\n".join(buf).strip("\n")))
            heading, buf = m.group(1), []
        elif heading is not None:
            buf.append(line.rstrip())
    if heading is not None:
        sections.append((heading, "\n".join(buf).strip("\n")))
    return sections


def parse_file(path, root, errors, warnings):
    try:
        rel = path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        rel = path.relative_to(root).as_posix()
    text = path.read_text(encoding="utf-8").lstrip("﻿").replace("\r\n", "\n")
    lines = list(enumerate(text.split("\n"), 1))
    if not lines or lines[0][1].strip() != "---":
        errors.append(f"{rel}: must start with a `---` header")
        return None
    close = next((i for i, (_, line) in enumerate(lines[1:], 1) if line.strip() == "---"), None)
    if close is None:
        errors.append(f"{rel}: header has no closing `---`")
        return None
    fields = parse_header(lines[1:close], rel, errors, warnings)
    return Feature(path, rel, fields, parse_sections(lines[close + 1 :]))


def load(root=ROADMAP_DIR):
    """Every feature file under root/<area>/*.md, sorted by path, with parse errors and warnings."""
    errors, warnings, features = [], [], []
    root = Path(root)
    for path in sorted(root.glob("*/*.md")):
        f = parse_file(path, root, errors, warnings)
        if f is not None:
            features.append(f)
    for path in sorted(root.glob("*/*/**/*.md")):
        warnings.append(f"{path.relative_to(root).as_posix()}: ignored, feature files sit at <area>/<id>.md")
    return features, errors, warnings


def _cycles(graph):
    """Strongly connected components with more than one node, or a self-loop (Tarjan)."""
    index, low, stack, on, out, counter = {}, {}, [], set(), [], [0]
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 10 * len(graph) + 100))

    def visit(v):
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on.add(v)
        for w in graph[v]:
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on.discard(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1 or v in graph[v]:
                out.append(sorted(comp))

    for v in sorted(graph):
        if v not in index:
            visit(v)
    return sorted(out)


def validate(features):
    errors, warnings = [], []
    by_id = {}
    for f in features:
        for key in REQUIRED:
            if key not in f.fields:
                errors.append(f"{f.rel}: missing `{key}`")
            elif key not in LIST_FIELDS and not f.fields[key]:
                errors.append(f"{f.rel}: `{key}` is empty")
        for key, allowed in ENUMS.items():
            v = f.fields.get(key)
            if v and v not in allowed:
                errors.append(f"{f.rel}: `{key}: {v}` is not one of {', '.join(allowed)}")
        fid = f.fields.get("id")
        if fid:
            if not ID_RE.match(fid):
                errors.append(f"{f.rel}: id `{fid}` is not lowercase kebab-case")
            if fid != f.path.stem:
                errors.append(f"{f.rel}: id `{fid}` does not match the file name")
            if fid in by_id:
                errors.append(f"{f.rel}: duplicate id `{fid}`, also {by_id[fid].rel}")
            else:
                by_id[fid] = f
        if f.fields.get("area") and f.fields["area"] != f.path.parent.name:
            errors.append(f"{f.rel}: area `{f.fields['area']}` but the file is in `{f.path.parent.name}/`")
        q = f.fields.get("owner_question")
        if q and not QUESTION_RE.match(q):
            errors.append(f"{f.rel}: owner_question `{q}` is not a section number such as 5.1")
        for name in REQUIRED_SECTIONS:
            if not f.section(name):
                errors.append(f"{f.rel}: missing or empty `## {name}` section")
        if f.fields.get("size") == "L":
            warnings.append(f"{f.rel}: size L, split it into items of 3 hours or less")
        if f.fields.get("lane") in MODULE_LANES and not f.fields.get("modules"):
            warnings.append(f"{f.rel}: lane {f.fields['lane']} with no modules, so no parallel-work check is possible")

    graph = {}
    for fid, f in by_id.items():
        deps = f.fields.get("depends_on") or []
        graph[fid] = [d for d in deps if d in by_id]
        for d in deps:
            if d not in by_id:
                errors.append(f"{f.rel}: unknown dependency `{d}`")
        if len(set(deps)) != len(deps):
            warnings.append(f"{f.rel}: depends_on lists an id twice")
    for comp in _cycles(graph):
        errors.append("dependency cycle among: " + ", ".join(comp))

    rank = {m: i for i, m in enumerate(MILESTONES)}
    for fid, f in sorted(by_id.items()):
        for d in graph[fid]:
            dep = by_id[d]
            if f.status == "done" and dep.status != "done":
                warnings.append(f"{f.rel}: done, but its dependency `{d}` is {dep.status}")
            if rank.get(dep.milestone, -1) > rank.get(f.milestone, 99):
                warnings.append(f"{f.rel}: milestone {f.milestone}, but its dependency `{d}` is at the later "
                                f"milestone {dep.milestone}")
    return errors, warnings


def load_checked(root=ROADMAP_DIR):
    features, errors, warnings = load(root)
    e, w = validate(features)
    return features, errors + e, warnings + w


def by_id(features):
    return {f.id: f for f in features}


def unmet(f, index):
    return [d for d in (f.depends_on or []) if d in index and index[d].status != "done"]


def blocked_by(f, index):
    """Text for the "Blocked by" field: unmet dependencies, then the owner question."""
    parts = list(unmet(f, index))
    if f.owner_question:
        parts.append(f"owner question {f.owner_question}")
    return ", ".join(parts)


def milestone_key(f):
    return (list(MILESTONES).index(f.milestone) if f.milestone in MILESTONES else 99, f.area or "", f.id or "")


def ready(features):
    """Not done, not blocked, no owner question, every dependency done: the parallel-work list."""
    index = by_id(features)
    out = [
        f for f in features
        if f.status in ("planned", "partial") and not f.owner_question and not unmet(f, index)
    ]
    return sorted(out, key=milestone_key)


def waiting(features):
    """Not done and held by an owner question or marked blocked."""
    out = [f for f in features if f.status != "done" and (f.owner_question or f.status == "blocked")]
    return sorted(out, key=milestone_key)


def counts(features):
    def tally(key, order):
        c = Counter(f.fields.get(key) for f in features)
        known = [(k, c[k]) for k in order if c[k]]
        other = sorted(("unset" if k is None else str(k), n) for k, n in c.items() if k not in order)
        return known + other

    return {
        "area": tally("area", AREAS),
        "status": tally("status", STATUSES),
        "milestone": tally("milestone", tuple(MILESTONES)),
        "lane": tally("lane", LANES),
        "size": tally("size", SIZES),
    }
