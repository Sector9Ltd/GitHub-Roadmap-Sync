"""Run the roadmap tools against the fixtures: a valid pair, a cycle and a missing dependency.

python -I scripts/roadmap/tests/run_tests.py

Also checks the renderer writes the same bytes twice and its --check, and that the GitHub sync's offline planner
finds nothing to change when the issues already match (no network). Exit status 1 on any failure.
"""
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch
from pathlib import Path

HERE = Path(__file__).resolve().parent
sandbox = tempfile.TemporaryDirectory()
root = Path(sandbox.name)
TOOLS = root / "scripts/roadmap"
shutil.copytree(HERE.parent, TOOLS, ignore=shutil.ignore_patterns("__pycache__"))
shutil.copyfile(HERE / "fixtures/roadmap.json", root / "roadmap.json")
HERE = TOOLS / "tests"
FIX = HERE / "fixtures"
sys.path.insert(0, str(TOOLS))
import roadmap  # noqa: E402
import sync_github  # noqa: E402

failures = []


def expect(name, cond, detail=""):
    print(f"{'ok  ' if cond else 'FAIL'} {name}")
    if not cond:
        failures.append(name)
        if detail:
            print("     " + detail.strip().replace("\n", "\n     "))


def run(script, *args):
    p = subprocess.run([sys.executable, "-I", str(TOOLS / script), *map(str, args)], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


code, out = run("check_roadmap.py", "--root", FIX / "valid")
expect("valid pair passes", code == 0 and "2 features" in out, out)
expect("size L warns", "size L" in out and "0 errors, 1 warnings" in out, out)

code, out = run("check_roadmap.py", "--root", FIX / "cycle")
expect("cycle fails", code == 1 and "dependency cycle among: a, b" in out, out)

code, out = run("check_roadmap.py", "--root", FIX / "missing_dep")
expect("missing dependency fails", code == 1 and "unknown dependency `ghost`" in out, out)

with tempfile.TemporaryDirectory() as tmp:
    graph = Path(tmp) / "graph.md"
    run("render_graph.py", "--root", FIX / "valid", "--out", graph)
    first = graph.read_bytes()
    run("render_graph.py", "--root", FIX / "valid", "--out", graph)
    expect("renderer is deterministic", graph.read_bytes() == first)
    text = first.decode("utf-8")
    expect("graph has the edge and a milestone subgraph", "n_alpha --> n_beta" in text and "### v1: " in text, text)
    expect("beta is ready now", "| later | [Beta depends on alpha]" in text, text)
    check = ("render_graph.py", "--root", FIX / "valid", "--out", graph, "--check")
    expect("--check passes when current", run(*check)[0] == 0)
    graph.write_bytes(first + b"\n")
    expect("--check fails when stale", run(*check)[0] == 1)
    code, _ = run("render_graph.py", "--root", FIX / "cycle", "--out", graph)
    expect("renderer refuses a broken roadmap", code == 1)

features, errors, _ = roadmap.load_checked(FIX / "valid")
repo = "example/repo"
plan, orphans = sync_github.plan_issues(features, [], repo)
expect("sync plans one create per file", [p[3] for p in plan] == [["create"], ["create"]])
alpha = next(p[1] for p in plan if p[0].id == "alpha")
expect("issue body carries the marker, link and absolute links",
       alpha["body"].endswith("roadmap-id: alpha\n") and f"https://github.com/{repo}/blob/main/" in alpha["body"]
       and "scripts/roadmap/tests/fixtures/README.md" in alpha["body"] and alpha["state"] == "closed", alpha["body"])
existing = [
    {"number": n, "title": w["title"], "body": w["body"].replace("\n", "\r\n"), "state": w["state"],
     "labels": [{"name": l} for l in w["labels"]] + [{"name": "bug"}], "milestone": {"title": w["milestone"]}}
    for n, (_, w, _, _) in enumerate(plan, 1)
] + [{"number": 9, "title": "Gone", "body": "x\n\nroadmap-id: ghost", "state": "open", "labels": []}]
plan2, orphans = sync_github.plan_issues(features, existing, repo)
expect("second sync changes nothing", all(not p[3] for p in plan2), str([p[3] for p in plan2]))
expect("orphan reported", [o[0] for o in orphans] == ["ghost"])
expect("milestones use the configured prefix", sorted(w["milestone"] for _, w, _, _ in plan) == ["Roadmap later", "Roadmap v1"])

reopened = dict(existing[0], state="open")
expect("completion requests a close", sync_github.issue_changes(alpha, reopened) == ["close"])
expect("a reopened card restores its issue", sync_github.issue_changes(dict(alpha, state="open"), existing[0]) == ["reopen"])
index = roadmap.by_id(features)
index["alpha"].fields["status"] = "partial"
expect("unmet dependencies block readiness", roadmap.ready(features) == [index["alpha"]]
       and sync_github.desired_fields(index["beta"], index)["Blocked by"] == "alpha")
index["alpha"].fields["status"] = "done"
try:
    sync_github.plan_issues(features, existing + [dict(existing[0], number=10)], repo)
except sync_github.GhError:
    expect("duplicate markers fail safely", True)
else:
    expect("duplicate markers fail safely", False)
fields = {"Blocked by": {"id": "b", "dataType": "TEXT"},
          "Status": {"id": "s", "dataType": "SINGLE_SELECT", "options": [{"name": "done", "id": "d"}]}}
ops = sync_github.item_mutations("p", "i", fields, {"Blocked by": "", "Status": "done"})
expect("clear dependency and set status", len(ops) == 2 and "clearProject" in ops[0] and '"d"' in ops[1])
with patch.object(sync_github.time, "sleep"), patch.object(
        sync_github, "project_items", side_effect=[{}, {42: ("card", {})}]) as fetch:
    cards = sync_github.indexed_items("project", repo, {42})
    expect("wait for newly added project cards", fetch.call_count == 2 and 42 in cards)
with patch.object(sync_github.time, "sleep"), patch.object(
        sync_github, "rest", side_effect=[[{"number": 1}]] * 4 + [[]]) as query:
    expect("keep a milestone with unrelated open work", sync_github.milestone_has_open_work(repo, 3))
    expect("close only after the final issue disappears", not sync_github.milestone_has_open_work(repo, 3))
    query.assert_called_with("GET", f"repos/{repo}/issues?milestone=3&state=open&per_page=1")
with patch.object(sync_github, "rest", side_effect=AssertionError("network access")):
    try:
        sync_github.verify_target()
    except sync_github.GhError:
        expect("empty target fails before network access", True)
    else:
        expect("empty target fails before network access", False)
with patch.multiple(sync_github, REPO="team/example", PROJECT="Sample", NUMBER=7):
    with patch.object(sync_github, "rest", return_value={"full_name": "team/example", "has_issues": True, "private": True}), \
         patch.object(sync_github, "graphql", return_value={"repositoryOwner": {"projectV2": {"title": "Sample", "public": True}}}):
        try:
            sync_github.verify_target()
        except sync_github.GhError:
            expect("private repository cannot publish to a public project", True)
        else:
            expect("private repository cannot publish to a public project", False)
print(f"{len(failures)} failures")
sandbox.cleanup()
sys.exit(1 if failures else 0)
