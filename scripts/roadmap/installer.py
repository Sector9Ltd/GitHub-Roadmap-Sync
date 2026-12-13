"""Install only the tooling, leaving project cards and configuration under local control."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
TOOLS = Path("scripts/roadmap")
RECEIPT = TOOLS / "installed.json"
WORKFLOW = Path(".github/workflows/roadmap.yml")
UPSTREAM = "https://github.com/Sector9Ltd/GitHub-Roadmap-Sync.git"


def git_value(target, *args):
    if not shutil.which("git"):
        return ""
    result = subprocess.run(["git", "-C", str(target), *args], text=True, capture_output=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def detect(target):
    url = git_value(target, "remote", "get-url", "origin")
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([\w.-]+/[\w.-]+?)(?:\.git)?/?", url, re.I)
    branch = git_value(target, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    return (match[1] if match else ""), branch.removeprefix("origin/") or git_value(target, "branch", "--show-current") or "main"


def digest(data):
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def check_path(target, rel):
    path = target / rel
    if path.resolve() != path or path.is_symlink():
        raise SystemExit(f"Refusing redirected install path: {path}")
    if path.exists() and not path.is_file():
        raise SystemExit(f"Expected a file at {path}")
    for parent in path.parents:
        if parent == target:
            break
        if parent.exists() and not parent.is_dir():
            raise SystemExit(f"Expected a directory at {parent}")
    return path


def install(source, target, no_ci=False, preview=False):
    source, target = source.resolve(), target.resolve(strict=True)
    if source == target or not target.is_dir():
        raise SystemExit("Choose the root of another project as the destination.")
    receipt = check_path(target, RECEIPT)
    previous = json.loads(receipt.read_text(encoding="utf-8")) if receipt.exists() else {}
    ci = previous.get("ci", not no_ci)
    paths = [p.relative_to(source) for p in (source / TOOLS).rglob("*")
             if p.is_file() and not p.is_symlink() and (p.suffix in (".py", ".json", ".md") or p.name == ".gitignore")
             and p.relative_to(source) != RECEIPT and "__pycache__" not in p.parts]
    if ci:
        paths.append(WORKFLOW)
    managed = {p: (source / p).read_bytes() for p in sorted(paths)}
    if ci:
        # The upstream-only test runs against the standalone installer.
        managed[WORKFLOW] = managed[WORKFLOW].split(b"      # Installer fixtures")[0]
    changes = {}
    for rel, data in managed.items():
        dest = check_path(target, rel)
        if dest.exists():
            current = digest(dest.read_bytes())
            if current == digest(data):
                continue
            if current != previous.get("files", {}).get(rel.as_posix()):
                raise SystemExit(f"Local file conflict at {dest}. No files changed.")
        changes[rel] = data

    def encoded(obj):
        return (json.dumps(obj, indent=2) + "\n").encode()

    state = {"ci": ci, "files": {p.as_posix(): digest(data) for p, data in managed.items()}}
    if state != previous:
        changes[RECEIPT] = encoded(state)
    config = check_path(target, Path("roadmap.json"))
    docs = Path("docs/roadmap")
    guide = check_path(target, docs / "README.md")
    graph = check_path(target, docs / "graph.md")
    if not previous and (config.exists() or graph.exists() or guide.exists()
                         or any((target / docs).glob("*/*.md"))):
        raise SystemExit("Existing roadmap data found. Install into a clean destination or merge manually.")
    if previous and not config.exists():
        raise SystemExit("Restore your missing roadmap.json before updating.")
    if not previous:
        settings = json.loads((source / "roadmap.json").read_text(encoding="utf-8"))
        repo, branch = detect(target)
        settings.update(repository=repo, branch=branch, project_number=0, project_title="")
        changes[Path("roadmap.json")] = encoded(settings)
        changes[docs / "README.md"] = (source / docs / "README.md").read_bytes().replace(
            b"(../../README.md)", b"(https://github.com/Sector9Ltd/GitHub-Roadmap-Sync#readme)")
    # Render against a staged copy so invalid cards or incompatible upgrades leave the project intact.
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for rel, data in {**managed, **changes}.items():
            (stage / rel).parent.mkdir(parents=True, exist_ok=True)
            (stage / rel).write_bytes(data)
        if previous:
            shutil.copyfile(config, stage / "roadmap.json")
            for card in (target / docs).glob("*/*.md"):
                rel = card.relative_to(target)
                check_path(target, rel)
                (stage / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(card, stage / rel)
        subprocess.run([sys.executable, "-I", "-B", str(stage / TOOLS / "render_graph.py")], check=True)
        data = (stage / docs / "graph.md").read_bytes()
        if not graph.exists() or digest(graph.read_bytes()) != digest(data):
            changes[docs / "graph.md"] = data
    for rel in changes:
        print(f"  {rel.as_posix()}")
    if preview:
        print(f"Preview only. {len(changes)} files would change.")
        return
    for rel in sorted(changes, key=lambda p: p == RECEIPT):
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(changes[rel])
    print(f"{len(changes)} files changed in {target}")
    print("Run python scripts/roadmap/manage.py --help from your project root.")


def update(target, preview):
    if not (target / RECEIPT).exists():
        raise SystemExit("Only installer-managed copies can self-update.")
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["git", "clone", "--quiet", "--depth", "1", UPSTREAM, tmp], check=True)
        print("Upstream", git_value(tmp, "rev-parse", "HEAD"))
        install(Path(tmp), target, preview=preview)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="existing project root")
    parser.add_argument("--no-ci", action="store_true", help="skip workflow on initial installation")
    parser.add_argument("--preview", action="store_true", help="list changes without installing")
    args = parser.parse_args()
    install(ROOT, args.destination, args.no_ci, args.preview)
