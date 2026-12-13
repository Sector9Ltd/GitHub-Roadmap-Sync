"""Create cards, connect a GitHub Project, validate, publish or update the roadmap tools."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import installer
import roadmap
import sync_github as api


def run(script, *flags):
    subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).with_name(script + ".py")), *flags], check=True)


def new_card(args):
    if not roadmap.ID_RE.fullmatch(args.id) or not args.title.strip() or any(c in args.title for c in '\r\n"'):
        raise SystemExit("Use a lowercase kebab-case ID and a one-line title without double quotes.")
    features, errors, _ = roadmap.load_checked()
    ids = roadmap.by_id(features)
    if errors:
        raise SystemExit("Fix existing cards first with manage.py check")
    if args.id in ids or not set(args.depends_on).issubset(ids):
        raise SystemExit("The ID must be new and every dependency must already exist.")
    folder = roadmap.ROADMAP_DIR / args.area
    if folder.resolve() != folder:
        raise SystemExit("Refusing redirected card directory")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (args.id + ".md")
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(f"""---
id: {args.id}
title: "{args.title.strip()}"
area: {args.area}
milestone: {args.milestone}
status: planned
depends_on: [{", ".join(args.depends_on)}]
lane: {args.lane}
modules: [{args.area}]
size: M
---
## Goal

{args.title.strip()}

## Done when

Describe a test or observable result here.

## Brief

Describe the work and link relevant files here.
""")
    print(f"Edit the acceptance criteria and brief in {path}")
    run("render_graph")


def connect(args):
    repo = args.repo or api.REPO or installer.detect(roadmap.ROOT)[0]
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise SystemExit("Supply --repo OWNER/REPOSITORY or configure a GitHub origin.")
    if api.NUMBER and (args.create_project or repo != api.REPO or args.project != api.NUMBER):
        raise SystemExit("Already connected. Review roadmap.json before changing the target.")
    info = api.rest("GET", f"repos/{repo}")
    if not info["has_issues"] or info["full_name"].lower() != repo.lower():
        raise SystemExit("Check the destination name and enable GitHub Issues.")
    title = info["name"] + " Roadmap"
    if args.create_project:
        project = api.graphql(
            "mutation($i:CreateProjectV2Input!){createProjectV2(input:$i){projectV2{number title url public}}}",
            write=True, i={"ownerId": info["owner"]["node_id"], "repositoryId": info["node_id"], "title": title}
        )["createProjectV2"]["projectV2"]
        print("Created", project["url"], flush=True)
    else:
        result = api.graphql(api.Q_PROJECT, login=info["owner"]["login"], number=args.project)
        project = (result.get("repositoryOwner") or {}).get("projectV2")
    if not project or (info["private"] and project["public"]):
        raise SystemExit("Check the project number, visibility and your permissions.")
    config = dict(roadmap.CONFIG, repository=info["full_name"], branch=info["default_branch"],
                  project_title=project["title"], project_number=project["number"])
    (roadmap.ROOT / "roadmap.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print(f"Connected {repo} to {project['url']}. Review and commit roadmap.json.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("new", help="create a planned card and rebuild the graph")
    new.add_argument("id")
    new.add_argument("title")
    for name, values in (("area", roadmap.AREAS), ("milestone", tuple(roadmap.MILESTONES)), ("lane", roadmap.LANES)):
        new.add_argument("--" + name, choices=values, default=values[0])
    new.add_argument("--depends-on", nargs="+", default=[])
    commands.add_parser("check", help="validate cards and check graph freshness")
    commands.add_parser("render", help="regenerate the graph")
    commands.add_parser("test", help="run the offline fixtures")
    setup = commands.add_parser("connect", help="save GitHub settings in roadmap.json")
    setup.add_argument("--repo", help="OWNER/REPOSITORY (defaults to detected origin)")
    choice = setup.add_mutually_exclusive_group(required=True)
    choice.add_argument("--project", type=int, help="existing project number under the repository owner")
    choice.add_argument("--create-project", action="store_true", help="create and link a dedicated GitHub Project")
    sync = commands.add_parser("sync", help="preview by default, publish only with --apply")
    for flag in ("--apply", "--verbose", "--allow-option-reset"):
        sync.add_argument(flag, action="store_true")
    upgrade = commands.add_parser("update", help="refresh installer-managed tooling from upstream")
    upgrade.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    if args.command == "new":
        new_card(args)
    elif args.command == "check":
        run("check_roadmap")
        run("render_graph", "--check")
    elif args.command == "render":
        run("render_graph")
    elif args.command == "test":
        run("check_roadmap")
        subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).parent / "tests/run_tests.py")], check=True)
    elif args.command == "connect":
        connect(args)
    elif args.command == "sync":
        run("sync_github", *sys.argv[2:])
    elif args.command == "update":
        installer.update(roadmap.ROOT, args.preview)


if __name__ == "__main__":
    try:
        main()
    except (api.GhError, OSError) as exc:
        sys.exit(str(exc))
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
