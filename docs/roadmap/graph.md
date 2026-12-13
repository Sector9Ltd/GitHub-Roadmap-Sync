# Roadmap graph

Run `python -I scripts/roadmap/render_graph.py` after changing cards.
CI checks that this file is current. For the card format, see
[README.md](README.md).

**5 cards** · 1 done · 1 partial · 2 planned · 1 blocked

| Milestone | Done | Remaining | Total |
|---|---:|---:|---:|
| First release | 1 | 3 | 4 |
| Follow-up work | 0 | 1 | 1 |

## Ready now

Each item below has all its prerequisites in place.
Check shared modules before starting parallel work.

| Milestone | Feature | Id | Area | Lane | Size | Status | Modules |
|---|---|---|---|---|---|---|---|
| v1 | [Count words across lines](core/count-words.md) | `count-words` | core | implementation | S | partial | `counter` |
| v1 | [Document the first command](docs/quick-start.md) | `quick-start` | docs | docs | S | planned | `guide` |

## Blocked work

| Milestone | Feature | Id | Status | Owner question |
|---|---|---|---|---|
| later | [Offer machine-readable output](core/export-json.md) | `export-json` | blocked | none |

## Dependency graphs

Milestones with dependencies include a diagram. An arrow runs from a dependency to the
item that needs it. A dependency from another milestone is drawn with a dashed border. Green is done, amber partial,
white planned, red blocked.

### v1: First release

| Feature | Status | Area | Depends on |
|---|---|---|---|
| [Count words across lines](core/count-words.md) | partial | core | [Read a UTF-8 text file](core/read-input.md) |
| [Read a UTF-8 text file](core/read-input.md) | done | core | — |
| [Document the first command](docs/quick-start.md) | planned | docs | [Read a UTF-8 text file](core/read-input.md) |
| [Run the release checks](tooling/check-release.md) | planned | tooling | [Count words across lines](core/count-words.md), [Document the first command](docs/quick-start.md) |

```mermaid
flowchart LR
  classDef done fill:#2da44e,stroke:#1a7f37,color:#ffffff
  classDef partial fill:#f2cc60,stroke:#9a6700,color:#1f2328
  classDef planned fill:#ffffff,stroke:#6e7781,color:#1f2328
  classDef blocked fill:#ffebe9,stroke:#cf222e,color:#82071e,stroke-width:2px
  classDef outside stroke-dasharray:4 3
  n_check_release["Run the release checks"]
  n_count_words["Count words across lines"]
  n_quick_start["Document the first command"]
  n_read_input["Read a UTF-8 text file"]
  n_count_words --> n_check_release
  n_quick_start --> n_check_release
  n_read_input --> n_count_words
  n_read_input --> n_quick_start
  class n_read_input done
  class n_count_words partial
  class n_check_release,n_quick_start planned
```

### later: Follow-up work

| Feature | Status | Area | Depends on |
|---|---|---|---|
| [Offer machine-readable output](core/export-json.md) | blocked | core | [Run the release checks](tooling/check-release.md) |

```mermaid
flowchart LR
  classDef done fill:#2da44e,stroke:#1a7f37,color:#ffffff
  classDef partial fill:#f2cc60,stroke:#9a6700,color:#1f2328
  classDef planned fill:#ffffff,stroke:#6e7781,color:#1f2328
  classDef blocked fill:#ffebe9,stroke:#cf222e,color:#82071e,stroke-width:2px
  classDef outside stroke-dasharray:4 3
  n_export_json["Offer machine-readable output"]
  n_check_release["Run the release checks"]
  n_check_release --> n_export_json
  class n_check_release planned
  class n_export_json blocked
  class n_check_release outside
```
