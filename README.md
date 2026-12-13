# GitHub Roadmap Sync

Manage a roadmap in Markdown and publish it to GitHub Issues, Milestones and Projects. Review changes in a pull request, see what is ready to start, and keep the discussion on GitHub.

[Example roadmap](docs/roadmap/graph.md) · [Card format](docs/roadmap/README.md) · [Configuration](roadmap.json)

Each Markdown card maps to one issue and one project item. The sync runs **one way from Markdown to GitHub**. GitHub Actions validates changes with read-only permissions. Publishing is an explicit maintainer command.

## Try it locally

Choose **Use this template** on GitHub and clone your new repository. To adopt it in an existing repository, copy `roadmap.json`, `scripts/roadmap/`, `docs/roadmap/` and `.github/workflows/roadmap.yml`. Review any paths you already have before copying.

Run from the repository root with Python 3.10 or newer. No packages or credentials are needed for the local demo.

```sh
python -I scripts/roadmap/check_roadmap.py
python -I scripts/roadmap/render_graph.py
python -I scripts/roadmap/tests/run_tests.py
python -I scripts/roadmap/sync_github.py
```

The sample tracks a fictional word-count utility. It has five cards and two ready tasks. With an empty repository setting, the last command previews the cards offline. Try changing [Count words across lines](docs/roadmap/core/count-words.md) and [Document the first command](docs/roadmap/docs/quick-start.md) to `done`, regenerate the graph, and see **Run the release checks** become ready.

## Connect your own GitHub project

1. Replace the five example cards with [your own cards](docs/roadmap/README.md). Keep at least one. Files under `scripts/roadmap/tests/fixtures/` are isolated test data.
2. Enable Issues in your destination repository. Install the GitHub CLI and sign in as a maintainer with permission to manage repository issues and organization or personal projects.
3. Create a dedicated, empty GitHub Project under the same owner as the repository. Link it to the repository. You can do this in GitHub or with the commands below. Substitute your own owner, repository and project number. Skip creation if you already have a dedicated project.

```sh
gh auth login
gh auth refresh -h github.com -s repo,project
gh project create --owner example-org --title "Example roadmap"
gh project link 7 --owner example-org --repo example-app
```

4. Edit [roadmap.json](roadmap.json). The project number comes from its URL, for example `/orgs/example-org/projects/7`. Match the title exactly. The branch is used for source links. Keep credentials in the GitHub CLI credential store.

```json
{
  "repository": "example-org/example-app",
  "branch": "main",
  "project_number": 7,
  "project_title": "Example roadmap",
  "milestone_prefix": "Example",
  "areas": ["core", "tooling", "docs"],
  "milestones": {
    "v1": "First release",
    "later": "Follow-up work"
  }
}
```

Milestone keys become project versions in the order shown. The example creates milestones named **Example v1** and **Example later**. Use a unique prefix because matching milestone names are managed by the sync. Use a private project for a private repository.

## Publish and maintain

Run the local checks again after editing cards. Commit the configuration, cards and regenerated graph to the destination branch so source links resolve. Preview the exact changes before applying them.

```sh
python -I scripts/roadmap/sync_github.py --verbose
python -I scripts/roadmap/sync_github.py --apply
python -I scripts/roadmap/sync_github.py
```

A new GitHub Project usually has default status options. If the preview lists options to remove, confirm that the board is dedicated to this roadmap and those values can be discarded. Then run `python -I scripts/roadmap/sync_github.py --apply --allow-option-reset` for that change. **Removing options can clear existing field values for other items on the project.**

The final preview should show no pending changes. In GitHub, add a board grouped by **Status** and a table showing **Version**, **Area**, **Lane**, **Size** and **Blocked by**. Layouts and filters stay under your control.

| Resource | Managed by the sync |
|---|---|
| Issues | Title, body, milestone, open or completed state. Comments, assignees and unrelated labels are preserved. |
| Labels | The `area:`, `lane:` and `size:` prefixes. |
| Milestones | Names from the configuration, descriptions and completion. Unrelated open work prevents closure. Existing dates are preserved. |
| Project items | Status, Version, Area, Lane, Size and Blocked by. Dependencies are displayed as text. |
| Local graph | Milestone progress, ready tasks, blocked work and Mermaid diagrams. |

## Operating notes

- Keep the final `roadmap-id` line in every managed issue. Deleting the marker can cause a duplicate. Duplicate markers stop the sync. Cards removed from the repository leave their issues intact and are reported as orphans.
- Run one publisher at a time from a trusted checkout. If interrupted, wait for GitHub indexing, run a preview and resume. An apply can partially complete.
- If the preview cannot find a project, check the authenticated user, project owner, title, number and access. For missing CLI scopes, run the refresh command above.
- If CI reports an outdated graph, run `python -I scripts/roadmap/render_graph.py` and commit the result. Use `--check` to verify it without rewriting.
- Keep confidential details out of cards destined for a public repository. Review scripts and configuration before running a publishing command with write access.
