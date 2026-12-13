"""Render the roadmap's dependency graph and the ready-now list to docs/roadmap/graph.md.

python -I scripts/roadmap/render_graph.py [--check] [--root DIR] [--out FILE]

A Mermaid flowchart with one subgraph per milestone and nodes styled by status, then the items whose dependencies are
all done (the parallel-work list) and the items waiting on an owner question. A re-run writes the same bytes.
--check writes nothing and exits 1 if the file is out of date. Refuses to render while the checker finds errors.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roadmap  # noqa: E402

CLASSES = {
    "done": "fill:#2da44e,stroke:#1a7f37,color:#ffffff",
    "partial": "fill:#f2cc60,stroke:#9a6700,color:#1f2328",
    "planned": "fill:#ffffff,stroke:#6e7781,color:#1f2328",
    "blocked": "fill:#ffebe9,stroke:#cf222e,color:#82071e,stroke-width:2px",
}


def node(fid):
    # Prefixed and underscored: Mermaid reads `-` next to arrows and some bare words (end, o, x) as syntax.
    return "n_" + fid.replace("-", "_")


def label(text):
    return text.replace('"', "#quot;").replace("<", "#lt;").replace(">", "#gt;")


def cell(text):
    return text.replace("|", "\\|")


def link(f, root):
    # Relative to the roadmap folder, where graph.md lives.
    rel = Path(f.path).resolve().relative_to(root.resolve()).as_posix()
    return f"[{cell(f.title)}]({rel})"


def render(features, root):
    feats = sorted(features, key=roadmap.milestone_key)
    c = roadmap.counts(features)
    lines = [
        "# Roadmap graph",
        "",
        "Run `python -I scripts/roadmap/render_graph.py` after changing cards.",
        "CI checks that this file is current. For the card format, see",
        "[README.md](README.md).",
        "",
        f"**{len(features)} cards** · " + (" · ".join(f"{n} {k}" for k, n in c["status"]) or "none"),
        "",
        "| Milestone | Done | Remaining | Total |",
        "|---|---:|---:|---:|",
    ]
    for ms, description in roadmap.MILESTONES.items():
        cards = [f for f in feats if f.milestone == ms]
        if cards:
            done = sum(f.status == "done" for f in cards)
            lines.append(f"| {description} | {done} | {len(cards)-done} | {len(cards)} |")
    lines += [
        "",
        "## Ready now",
        "",
        "Each item below has all its prerequisites in place.",
        "Check shared modules before starting parallel work.",
        "",
    ]
    ready = roadmap.ready(features)
    if ready:
        lines += ["| Milestone | Feature | Id | Area | Lane | Size | Status | Modules |", "|---" * 8 + "|"]
        for f in ready:
            mods = ", ".join(f"`{m}`" for m in f.modules) or "none"
            lines.append(
                f"| {f.milestone} | {link(f, root)} | `{f.id}` | {f.area} | {f.lane} | {f.size} "
                f"| {f.status} | {mods} |"
            )
    else:
        lines.append("Nothing is ready.")
    lines += ["", "## Blocked work", ""]
    waiting = roadmap.waiting(features)
    if waiting:
        lines += ["| Milestone | Feature | Id | Status | Owner question |", "|---|---|---|---|---|"]
        for f in waiting:
            lines.append(f"| {f.milestone} | {link(f, root)} | `{f.id}` | {f.status} | {f.owner_question or 'none'} |")
    else:
        lines.append("Nothing is waiting on the owner.")
    lines += [
        "",
        "## Dependency graphs",
        "",
        "Milestones with dependencies include a diagram. An arrow runs from a dependency to the",
        "item that needs it. A dependency from another milestone is drawn with a dashed border. Green is done, amber partial,",
        "white planned, red blocked.",
        "",
    ]
    if not feats:
        lines += ["No feature files yet.", ""]
        return "\n".join(lines)
    index = roadmap.by_id(features)
    for ms, name in roadmap.MILESTONES.items():
        members = [f for f in feats if f.milestone == ms]
        if members:
            lines += [f"### {ms}: {name}", "", "| Feature | Status | Area | Depends on |", "|---|---|---|---|"]
            for f in members:
                deps = ", ".join(link(index[d], root) for d in f.depends_on)
                lines.append(f"| {link(f, root)} | {f.status} | {f.area} | {deps or '—'} |")
            if any(f.depends_on for f in members):
                lines += ["", "```mermaid", *milestone_graph(members, index), "```"]
            lines.append("")
    return "\n".join(lines)


def milestone_graph(members, index):
    lines = ["flowchart LR"] + [f"  classDef {k} {v}" for k, v in CLASSES.items()]
    lines.append("  classDef outside stroke-dasharray:4 3")
    inside = {f.id for f in members}
    outside = sorted({d for f in members for d in f.depends_on if d in index and d not in inside})
    shown = sorted(members, key=lambda f: f.id) + [index[d] for d in outside]
    lines += [f'  {node(f.id)}["{label(f.title)}"]' for f in shown]
    for f in sorted(members, key=lambda f: f.id):
        lines += [f"  {node(d)} --> {node(f.id)}" for d in sorted(f.depends_on) if d in index]
    for status in roadmap.STATUSES:
        ids = sorted(node(f.id) for f in shown if f.status == status)
        if ids:
            lines.append(f"  class {','.join(ids)} {status}")
    if outside:
        lines.append(f"  class {','.join(node(d) for d in outside)} outside")
    return lines

def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=roadmap.ROADMAP_DIR, help="roadmap folder (default docs/roadmap)")
    ap.add_argument("--out", type=Path, help="output file (default <root>/graph.md)")
    ap.add_argument("--check", action="store_true", help="exit 1 if the output file is out of date; write nothing")
    args = ap.parse_args()
    out = args.out or args.root / "graph.md"

    features, errors, _ = roadmap.load_checked(args.root)
    if errors:
        print(f"{len(errors)} roadmap errors; run python -I scripts/roadmap/check_roadmap.py", file=sys.stderr)
        return 1
    text = render(features, args.root)
    if args.check:
        # A Windows checkout may hold CRLF; the content is what must match.
        have = out.read_text(encoding="utf-8").replace("\r\n", "\n") if out.exists() else None
        if have != text:
            print(f"{out.as_posix()} is out of date: run python -I scripts/roadmap/render_graph.py", file=sys.stderr)
            return 1
        print(f"{out.as_posix()} is up to date ({len(features)} features)")
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print(f"wrote {out.as_posix()} ({len(features)} features, {len(roadmap.ready(features))} ready now)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
