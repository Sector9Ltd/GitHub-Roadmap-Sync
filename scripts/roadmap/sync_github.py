"""Preview the roadmap sync. Pass --apply to publish changes to GitHub."""
import argparse
import json
import posixpath
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roadmap  # noqa: E402

REPO = roadmap.CONFIG["repository"]
PROJECT = roadmap.CONFIG["project_title"]
NUMBER = roadmap.CONFIG["project_number"]
BRANCH = roadmap.CONFIG["branch"]
MARKER_RE = re.compile(r"^roadmap-id: ([a-z0-9-]+)\s*$", re.M)
LABEL_PREFIXES = {
    "area": ("1d76db", "Roadmap area: product area"),
    "lane": ("0e8a16", "Roadmap lane: implementation, validation, release or docs"),
    "size": ("fbca04", "Roadmap size in hours: S <=1, M 1-3, L >3"),
}
OPTION_COLOURS = {"done": "GREEN", "partial": "YELLOW", "planned": "GRAY", "blocked": "RED"}
# (field name, attribute, options); options None is a text field.
FIELDS = (
    ("Status", "status", roadmap.STATUSES),
    ("Version", "milestone", tuple(roadmap.MILESTONES)),
    ("Area", "area", roadmap.AREAS),
    ("Lane", "lane", roadmap.LANES),
    ("Size", "size", roadmap.SIZES),
    ("Blocked by", None, None),
)
PACE_S = 1.0  # between writes: GitHub's secondary limit is 80 content-creating requests a minute
# Failures before the request is sent, so a retry cannot duplicate a write.
UNSENT = ("tls handshake timeout", "no such host", "connection refused")


class GhError(RuntimeError):
    pass


def gh(args, payload=None, write=False):
    """Run gh, return parsed JSON (or None). Retries a secondary rate limit or an unsent request twice."""
    for attempt in range(3):
        p = subprocess.run(
            ["gh", *args], input=None if payload is None else json.dumps(payload), capture_output=True,
            text=True, encoding="utf-8",
        )
        out = p.stdout.strip()
        data = json.loads(out) if out and out[0] in "[{" else None
        gql_errors = data.get("errors") if isinstance(data, dict) else None
        if p.returncode == 0 and not gql_errors:
            if write:
                time.sleep(PACE_S)
            return data
        msg = (p.stderr.strip() + " " + json.dumps(gql_errors or "")).strip()
        if "rate limit" in msg.lower() and attempt < 2:
            time.sleep(60)
            continue
        if any(s in msg.lower() for s in UNSENT) and attempt < 2:
            time.sleep(10)
            continue
        raise GhError(f"gh {' '.join(args[:3])}: {msg}")


def rest(method, path, payload=None):
    args = ["api", "--method", method, path]
    if payload is not None:
        args += ["--input", "-"]
    return gh(args, payload, write=method != "GET")


def rest_all(path):
    out, page = [], 1
    while True:
        sep = "&" if "?" in path else "?"
        batch = rest("GET", f"{path}{sep}per_page=100&page={page}")
        out += batch
        # Transferred or deleted issues leave short pages mid-list; only an empty page ends it.
        if not batch:
            return out
        page += 1


def graphql(query, write=False, **variables):
    return gh(["api", "graphql", "--input", "-"], {"query": query, "variables": variables}, write=write)["data"]


def token_scopes():
    """The classic token's scopes from X-OAuth-Scopes, or None when the token does not report them."""
    p = subprocess.run(["gh", "api", "--include", "user"], capture_output=True, text=True, encoding="utf-8")
    for line in p.stdout.splitlines():
        if line.lower().startswith("x-oauth-scopes:"):
            return {s.strip() for s in line.split(":", 1)[1].split(",") if s.strip()}
    if p.returncode != 0:
        raise GhError(f"gh api user: {p.stderr.strip()} (is gh installed and logged in?)")
    return None


# ---- desired state from the files ------------------------------------------------------------------------------

def milestone_has_open_work(repo, number):
    path = f"repos/{repo}/issues?milestone={number}&state=open&per_page=1"
    # The issue list can still show an issue closed in the preceding batch.
    # Recheck before deferring closure, never force it through open work.
    for delay in (0, 2, 6):
        if delay:
            time.sleep(delay)
        if not rest("GET", path):
            return False
    return True


def milestone_title(ms):
    return f"{roadmap.CONFIG['milestone_prefix']} {ms}".strip()


def milestone_description(ms):
    return f"{roadmap.MILESTONES[ms]}. Tracked in docs/roadmap."


def labels_for(f):
    return sorted(f"{p}:{getattr(f, p)}" for p in LABEL_PREFIXES if getattr(f, p))


def absolutise_links(text, rel, repo):
    """Relative Markdown links in a file point at blob URLs in the issue."""
    base = posixpath.dirname(rel)

    def fix(m):
        target = m.group(2)
        if re.match(r"^(?:[a-z]+:|#|/)", target):
            return m.group(0)
        path = posixpath.normpath(posixpath.join(base, target))
        return f"{m.group(1)}(https://github.com/{repo}/blob/{BRANCH}/{path})"

    return re.sub(r"(\]\s?)\(([^)\s]+)\)", fix, text)


def issue_body(f, repo):
    parts = [f"## {h}\n\n{t}" if t else f"## {h}" for h, t in f.sections]
    body = absolutise_links("\n\n".join(parts), f.rel, repo)
    deps = ", ".join(f"`{d}`" for d in f.depends_on) or "none"
    footer = [
        "---",
        f"Depends on: {deps}",
    ]
    if f.owner_question:
        footer.append(f"Owner question: {f.owner_question}")
    footer += [
        f"Source: [{f.rel}](https://github.com/{repo}/blob/{BRANCH}/{f.rel}). Edit the Markdown file. "
        "Sync replaces this body and keeps comments.",
        "",
        f"roadmap-id: {f.id}",
    ]
    return body + "\n\n" + "\n".join(footer) + "\n"


def desired_issue(f, repo):
    return {
        "title": f.title,
        "body": issue_body(f, repo),
        "labels": labels_for(f),
        "milestone": milestone_title(f.milestone),
        "state": "closed" if f.status == "done" else "open",
    }


def desired_fields(f, index):
    out = {}
    for name, attr, _ in FIELDS:
        out[name] = (getattr(f, attr) or "") if attr else roadmap.blocked_by(f, index)
    return out


def norm(text):
    return (text or "").replace("\r\n", "\n").strip()


def managed(labels):
    return sorted(n for n in labels if n.split(":", 1)[0] in LABEL_PREFIXES and ":" in n)


def issue_changes(want, have):
    """Fields of an existing issue that differ from the file; empty means unchanged."""
    ch = []
    if have["title"] != want["title"]:
        ch.append("title")
    if norm(have.get("body")) != norm(want["body"]):
        ch.append("body")
    if managed(l["name"] for l in have.get("labels", [])) != want["labels"]:
        ch.append("labels")
    if ((have.get("milestone") or {}).get("title")) != want["milestone"]:
        ch.append("milestone")
    if have["state"] != want["state"]:
        ch.append("close" if want["state"] == "closed" else "reopen")
    return ch


def plan_issues(features, issues, repo):
    """[(feature, want, existing issue or None, changes)] and the orphan issues."""
    by_marker = {}
    for iss in sorted(issues, key=lambda i: i["number"]):
        for mid in MARKER_RE.findall(iss.get("body") or ""):
            if mid in by_marker or len(MARKER_RE.findall(iss["body"])) != 1:
                raise GhError(f"ambiguous roadmap marker {mid} in issue #{iss['number']}")
            by_marker[mid] = iss
    plan = []
    for f in sorted(features, key=roadmap.milestone_key):
        want = desired_issue(f, repo)
        have = by_marker.get(f.id)
        plan.append((f, want, have, ["create"] if have is None else issue_changes(want, have)))
    ids = {f.id for f in features}
    orphans = [(mid, iss) for mid, iss in sorted(by_marker.items()) if mid not in ids]
    return plan, orphans


# ---- GitHub project (GraphQL) ----------------------------------------------------------------------------------

FIELDS_FRAGMENT = """
fields(first: 50) { nodes {
  ... on ProjectV2Field { id name dataType }
  ... on ProjectV2IterationField { id name dataType }
  ... on ProjectV2SingleSelectField { id name dataType options { id name color description } }
} }"""

Q_PROJECT = """
query($login: String!, $number: Int!) {
  repositoryOwner(login: $login) { ... on ProjectV2Owner {
    projectV2(number: $number) { id number title url public %s } }
  }
}""" % FIELDS_FRAGMENT

Q_ITEMS = """
query($id: ID!, $after: String) {
  node(id: $id) { ... on ProjectV2 {
    items(first: 100, after: $after) {
      pageInfo { hasNextPage endCursor }
      nodes { id
        content { ... on Issue { number repository { nameWithOwner } } }
        fieldValues(first: 30) { nodes {
          ... on ProjectV2ItemFieldSingleSelectValue { name field { ... on ProjectV2FieldCommon { name } } }
          ... on ProjectV2ItemFieldTextValue { text field { ... on ProjectV2FieldCommon { name } } }
        } }
      }
    }
  } }
}"""


def find_project():
    """Resolve the project by owner and number, then verify its title."""
    owner = graphql(Q_PROJECT, login=REPO.split("/")[0], number=NUMBER)["repositoryOwner"]
    project = (owner or {}).get("projectV2")
    if not project or project["title"] != PROJECT:
        raise GhError("check project_number, project_title and your GitHub permissions")
    return project


def verify_target():
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", REPO) or not PROJECT.strip() or type(NUMBER) is not int or NUMBER < 1:
        raise GhError("configure repository, project_number and project_title in roadmap.json first")
    repo = rest("GET", f"repos/{REPO}")
    if repo["full_name"].lower() != REPO.lower() or not repo["has_issues"]:
        raise GhError("check the repository name and enable Issues")
    if not BRANCH.strip():
        raise GhError("configure branch in roadmap.json")
    project = find_project()
    if repo["private"] and project["public"]:
        raise GhError("use a private project for a private repository")
    return project


def project_items(project_id, repo):
    """{issue number: (item id, {field name: value})} for this repo's issues in the project."""
    out, after = {}, None
    while True:
        page = graphql(Q_ITEMS, id=project_id, after=after)["node"]["items"]
        for it in page["nodes"]:
            c = it.get("content") or {}
            if c.get("repository", {}).get("nameWithOwner", "").lower() != repo.lower():
                continue
            vals = {}
            for v in it["fieldValues"]["nodes"]:
                if v and v.get("field"):
                    vals[v["field"]["name"]] = v.get("name", v.get("text"))
            out[c["number"]] = (it["id"], vals)
        if not page["pageInfo"]["hasNextPage"]:
            return out
        after = page["pageInfo"]["endCursor"]


def indexed_items(project_id, repo, expected):
    """Allow GitHub to index new cards before assigning their project fields."""
    for delay in (1, 2, 4, 8, 16):
        time.sleep(delay)
        items = project_items(project_id, repo)
        if expected.issubset(items):
            return items
    raise GhError(f"project still indexing issues {sorted(expected.difference(items))}, rerun sync")


def option_specs(name, options):
    def desc(v):
        if name == "Version":
            return roadmap.MILESTONES[v]
        if name == "Size":
            return roadmap.SIZE_HOURS[v]
        return ""

    colour = (lambda v: OPTION_COLOURS[v]) if name == "Status" else (lambda v: "GRAY")
    return [{"name": v, "color": colour(v), "description": desc(v)} for v in options]


def field_plan(project):
    """[(name, action, field or None)] with action create, options or ok; a type clash raises."""
    have = {fl["name"]: fl for fl in (project["fields"]["nodes"] if project else []) if fl}
    out = []
    for name, _, options in FIELDS:
        fl = have.get(name)
        kind = "TEXT" if options is None else "SINGLE_SELECT"
        if fl is None:
            out.append((name, "create", None))
        elif fl["dataType"] != kind:
            raise GhError(f'project field "{name}" is {fl["dataType"]}, the sync needs {kind}: rename or delete it')
        elif options is not None and [o["name"] for o in fl["options"]] != list(options):
            out.append((name, "options", fl))
        else:
            out.append((name, "ok", fl))
    return out


def apply_fields(project_id, plan):
    """Create missing fields and set option lists; return {name: field} with options."""
    for name, action, fl in plan:
        options = dict((n, o) for n, _, o in FIELDS)[name]
        if action == "create":
            inp = {"projectId": project_id, "name": name, "dataType": "TEXT" if options is None else "SINGLE_SELECT"}
            if options is not None:
                inp["singleSelectOptions"] = option_specs(name, options)
            graphql("mutation($i: CreateProjectV2FieldInput!) { createProjectV2Field(input: $i) "
                    "{ projectV2Field { ... on ProjectV2FieldCommon { id } } } }", write=True, i=inp)
        elif action == "options":
            # Keep the ids of options that survive so items holding them keep their values.
            ids = {o["name"]: o["id"] for o in fl["options"]}
            opts = [dict(o, id=ids[o["name"]]) if o["name"] in ids else o for o in option_specs(name, options)]
            graphql("mutation($i: UpdateProjectV2FieldInput!) { updateProjectV2Field(input: $i) "
                    "{ projectV2Field { ... on ProjectV2FieldCommon { id } } } }", write=True,
                    i={"fieldId": fl["id"], "singleSelectOptions": opts})


def item_mutations(project_id, item_id, fields_by_name, values):
    """Return the field mutations for an item, ready for batching."""
    parts = []
    for name, value in sorted(values.items()):
        fl = fields_by_name[name]
        if not value:
            parts.append(f'clearProjectV2ItemFieldValue(input: {{projectId: "{project_id}", itemId: '
                         f'"{item_id}", fieldId: "{fl["id"]}"}}) {{ clientMutationId }}')
            continue
        if fl["dataType"] == "TEXT":
            val = "{text: %s}" % json.dumps(value)
        else:
            opt = next(o["id"] for o in fl["options"] if o["name"] == value)
            val = '{singleSelectOptionId: "%s"}' % opt
        parts.append(f'updateProjectV2ItemFieldValue(input: {{projectId: "{project_id}", itemId: "{item_id}", '
                     f'fieldId: "{fl["id"]}", value: {val}}}) {{ clientMutationId }}')
    return parts


def mutate(parts, batch_size=12):
    """Group independent, idempotent project changes into small GraphQL requests."""
    for start in range(0, len(parts), batch_size):
        batch = parts[start:start + batch_size]
        fields = [f"a{i}: {field}" for i, field in enumerate(batch)]
        graphql("mutation {\n" + "\n".join(fields) + "\n}", write=True)


# ---- main ------------------------------------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="perform the plan (default: dry run)")
    ap.add_argument("--allow-option-reset", action="store_true", help="allow removing project field options")
    ap.set_defaults(repo=REPO)
    ap.set_defaults(project=PROJECT)
    ap.add_argument("--root", type=Path, default=roadmap.ROADMAP_DIR, help="roadmap folder (default docs/roadmap)")
    ap.add_argument("-v", "--verbose", action="store_true", help="also list unchanged issues and field values")
    args = ap.parse_args()
    mode = "apply" if args.apply else "dry run, pass --apply to perform it"

    features, errors, _ = roadmap.load_checked(args.root)
    if errors:
        print(f"{len(errors)} roadmap errors; run python -I scripts/roadmap/check_roadmap.py first", file=sys.stderr)
        return 1
    if args.apply and args.root.resolve() != roadmap.ROADMAP_DIR.resolve():
        raise GhError("only docs/roadmap can be applied")
    if args.apply and any(f.section("Done when").strip() == "Describe a test or observable result here."
                          or f.section("Brief").strip() == "Describe the work and link relevant files here."
                          for f in features):
        raise GhError("replace the placeholder acceptance criteria and briefs before publishing")
    if args.apply and any(MARKER_RE.search(text) for f in features for _, text in f.sections):
        raise GhError("card text cannot contain a roadmap-id marker")
    if args.apply:
        from render_graph import render
        graph = args.root / "graph.md"
        if not graph.exists() or graph.read_text(encoding="utf-8") != render(features, args.root):
            raise GhError("regenerate graph.md before applying changes")
    if not features:
        raise GhError("empty roadmap")
    index = roadmap.by_id(features)

    if (not REPO or not NUMBER) and not args.apply:
        print("Offline preview. Configure roadmap.json for a GitHub comparison.")
        for f in sorted(features, key=roadmap.milestone_key):
            print(f"{f.id} [{f.status}] {milestone_title(f.milestone)} / {f.title}")
        return 0
    if not REPO or not NUMBER:
        raise GhError("configure roadmap.json before applying")
    print(f"Roadmap sync to {REPO} ({mode}) with {len(features)} cards")
    # Verify the destination before changing issues.
    scopes = token_scopes()
    need = {"project"} if args.apply else {"project", "read:project"}
    if scopes is not None and not scopes & need:
        print(f'project "{args.project}": unavailable, the token lacks the `project` scope (has: '
              f"{', '.join(sorted(scopes))}). The owner runs: gh auth refresh -s project")
        print(f"  would sync per item: {', '.join(n for n, _, _ in FIELDS)} for {len(features)} items")
        return 2
    project = verify_target()
    fplan = field_plan(project)
    for name, action, field in fplan:
        if action == "options":
            wanted = next(opts for key, _, opts in FIELDS if key == name)
            removed = sorted({o["name"] for o in field["options"]} - set(wanted))
            if removed:
                print(f"Project field {name} will lose options {removed}")
                if args.apply and not args.allow_option_reset:
                    raise GhError("review the preview and use --allow-option-reset on a dedicated project")

    # Labels and milestones.
    have_labels = {l["name"] for l in rest_all(f"repos/{args.repo}/labels")}
    want_labels = sorted({n for f in features for n in labels_for(f)})
    new_labels = [n for n in want_labels if n not in have_labels]
    print(f"labels: {len(new_labels)} to create, {len(want_labels) - len(new_labels)} present"
          + (f": {', '.join(new_labels)}" if new_labels else ""))
    milestones = {m["title"]: m for m in rest_all(f"repos/{args.repo}/milestones?state=all")}
    ms_create, ms_update = [], []
    for ms in roadmap.MILESTONES:
        m = milestones.get(milestone_title(ms))
        if m is None:
            ms_create.append(ms)
        elif (m.get("description") or "") != milestone_description(ms):
            ms_update.append(ms)
    print(f"milestones: {len(ms_create)} to create, {len(ms_update)} to update (description)"
          + "".join(f"\n  create  {milestone_title(g)}" for g in ms_create)
          + "".join(f"\n  update  {milestone_title(g)}" for g in ms_update))

    # Issues.
    # Only maintainers' issues can claim a roadmap id, so an outsider's marker can't hijack a feature's issue.
    issues = [i for i in rest_all(f"repos/{args.repo}/issues?state=all")
              if "pull_request" not in i and i.get("author_association") in ("OWNER", "MEMBER", "COLLABORATOR")]
    plan, orphans = plan_issues(features, issues, args.repo)
    n_create = sum(1 for p in plan if p[3] == ["create"])
    n_update = sum(1 for p in plan if p[3] and p[3] != ["create"])
    n_closed = sum(1 for p in plan if p[1]["state"] == "closed" and (p[2] is None or p[2]["state"] != "closed"))
    print(f"issues: {n_create} to create, {n_update} to update, {len(plan) - n_create - n_update} unchanged, "
          f"{n_closed} to close as done")
    for f, want, have, ch in plan:
        if not ch and not args.verbose:
            continue
        where = "new" if have is None else f"#{have['number']}"
        what = ", ".join(ch) or "unchanged"
        print(f"  {where:>5}  {f.id:32} {what:24} {want['milestone']} [{' '.join(want['labels'])}]"
              + (" closed" if want["state"] == "closed" else ""))
    print(f"orphans (marker but no file, left alone): {len(orphans) or 'none'}")
    for mid, iss in orphans:
        print(f"  #{iss['number']}  {mid}  {iss['title']}")

    if args.apply:
        for n in new_labels:
            colour, desc = LABEL_PREFIXES[n.split(":", 1)[0]]
            rest("POST", f"repos/{args.repo}/labels", {"name": n, "color": colour, "description": desc})
        for g in ms_create:
            m = rest("POST", f"repos/{args.repo}/milestones",
                     {"title": milestone_title(g), "description": milestone_description(g)})
            milestones[m["title"]] = m
        for g in ms_update:
            m = milestones[milestone_title(g)]
            rest("PATCH", f"repos/{args.repo}/milestones/{m['number']}",
                 {"description": milestone_description(g)})
        # GitHub may refuse assignment to a closed milestone during a backfill.
        reopening = {want["milestone"] for _, want, have, changes in plan
                     if have is None or "milestone" in changes or "reopen" in changes}
        for title in sorted(reopening):
            m = milestones[title]
            if m["state"] == "closed":
                milestones[title] = rest("PATCH", f"repos/{args.repo}/milestones/{m['number']}", {"state": "open"})
        updated, closures = [], []
        for f, want, have, ch in plan:
            fields = {"title": want["title"], "body": want["body"],
                      "milestone": milestones[want["milestone"]]["number"]}
            if have is None:
                have = rest("POST", f"repos/{args.repo}/issues", dict(fields, labels=want["labels"]))
                print(f"created #{have['number']} {f.id}", flush=True)
                ch = issue_changes(want, have)
            if ch == ["close"]:
                closures.append(f'closeIssue(input: {{issueId: "{have["node_id"]}", stateReason: COMPLETED}}) {{ clientMutationId }}')
                ch = []
            if ch:
                keep = [l["name"] for l in have.get("labels", []) if l["name"] not in managed([l["name"]])]
                patch = dict(fields, labels=sorted(keep) + want["labels"], state=want["state"])
                if want["state"] == "closed":
                    patch["state_reason"] = "completed"
                have = rest("PATCH", f"repos/{args.repo}/issues/{have['number']}", patch)
            updated.append((f, have))
        mutate(closures, 5)
        print(f"applied: {len(new_labels)} labels, {len(ms_create) + len(ms_update)} milestones, "
              f"{n_create + n_update} issues")
    else:
        updated = [(f, have) for f, _, have, _ in plan]

    # The milestone summary can lag the final issue closure. Query actual
    # open issues (including unrelated work and PRs) before closing it.
    for ms in roadmap.MILESTONES:
        cards = [f for f in features if f.milestone == ms]
        m = milestones.get(milestone_title(ms))
        state = "closed" if cards and all(f.status == "done" for f in cards) else "open"
        if m is None or m["state"] == state:
            continue
        if state == "closed" and args.apply and milestone_has_open_work(args.repo, m["number"]):
            print(f"milestone {ms} still reports open issues, keeping it open")
            continue
        if args.apply:
            rest("PATCH", f"repos/{args.repo}/milestones/{m['number']}", {"state": state})
        print(f"milestone {ms} -> {state}")

    items = project_items(project["id"], args.repo)
    adds, sets = 0, 0
    item_changes = []
    for f, have in updated:
        number = have["number"] if have else None
        item = items.get(number)
        want = desired_fields(f, index)
        cur = item[1] if item else {}
        diff = {k: v for k, v in want.items() if (cur.get(k) or "") != v}
        adds += item is None
        sets += len(diff)
        item_changes.append((f, have, item, diff))
    print(f'project "{args.project}": {project["url"]}')
    print("  fields: " + ", ".join(f"{n} {a}" for n, a, _ in fplan))
    print(f"  items: {adds} to add, {sum(1 for c in item_changes if c[3])} with field changes ({sets} values)")
    if args.verbose:
        for f, _, _, diff in item_changes:
            if diff:
                print(f"    {f.id:32} " + "; ".join(f"{k}={v or '(clear)'}" for k, v in sorted(diff.items())))
    if not args.apply:
        return 0

    apply_fields(project["id"], fplan)
    project = find_project()
    fields_by_name = {fl["name"]: fl for fl in project["fields"]["nodes"] if fl}
    additions = [
        f'addProjectV2ItemById(input: {{projectId: "{project["id"]}", contentId: "{have["node_id"]}"}}) {{ item {{ id }} }}'
        for _, have, item, _ in item_changes if item is None
    ]
    if additions:
        mutate(additions, 5)
        items = indexed_items(project["id"], args.repo, {have["number"] for _, have in updated})
    changes = []
    for f, have, _, _ in item_changes:
        if have["number"] not in items:
            raise GhError(f"project still indexing #{have['number']}, rerun sync")
        item_id, cur = items[have["number"]]
        diff = {k: v for k, v in desired_fields(f, index).items() if (cur.get(k) or "") != v}
        changes.extend(item_mutations(project["id"], item_id, fields_by_name, diff))
    mutate(changes)
    print(f"applied: project {project['url']}, {adds} items added, {sets} values set")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GhError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)
