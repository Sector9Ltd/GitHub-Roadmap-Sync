# Writing roadmap cards

[Generated roadmap](graph.md) · [Setup and publishing](../../README.md)

Create one file per deliverable at `docs/roadmap/<area>/<id>.md`. For example, save this as `docs/roadmap/core/handle-empty-input.md` when using the sample configuration.

```markdown
---
id: handle-empty-input
title: Return zero for an empty file
area: core
milestone: v1
status: planned
depends_on: [read-input]
lane: implementation
modules: [counter]
size: S
---
## Goal
Users can process a blank file without a special case in their scripts.

## Done when
An empty file prints zero and exits successfully.

## Brief
Add an empty fixture and exercise the command against it.

## Notes
Keep the existing missing-file error.
```

The header accepts one field per line, simple scalar values and bracketed comma-separated lists. Use `[]` for no dependencies. Quote a title containing a space followed by a hash. This parser supports a small subset of YAML.

| Field | Rule |
|---|---|
| id | Stable, unique lowercase letters and numbers separated by hyphens. Match the filename. Keep the ID when changing the title or area. |
| title | The issue title. |
| area | A configured area matching the folder name. |
| milestone | A key from the ordered `milestones` object in [roadmap.json](../../roadmap.json). |
| status | `planned`, `partial`, `blocked` or `done`. Done closes the issue. Changing it back reopens the issue. |
| depends_on | Other card IDs. Unknown IDs and dependency cycles fail validation. |
| lane | `implementation`, `validation`, `release` or `docs`. |
| modules | Components or paths affected by this work. Check for overlapping work before parallel changes. |
| size | S for up to one hour, M for one to three hours, L for larger work. L produces a warning to consider splitting the card. |
| owner_question | Optional section reference such as `2.1`. Explain the question in Notes. Remove the field when resolved. |

Use **Goal**, **Done when** and **Brief** on every card. **Notes** is optional. Include links to tests, decisions or supporting evidence. Relative Markdown links resolve from the card folder.

A card is ready when its status is planned or partial, all prerequisites are done and it has no open owner question. Use blocked for an external constraint and describe the reason in Notes. A dependency alone already prevents work from appearing in the ready list.
