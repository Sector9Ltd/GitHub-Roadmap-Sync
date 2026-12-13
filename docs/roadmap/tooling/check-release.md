---
id: check-release
title: Run the release checks
area: tooling
milestone: v1
status: planned
depends_on: [count-words, quick-start]
lane: validation
modules: [tests]
size: S
---
## Goal

Catch regressions before publishing the first version.

## Done when

The documented example and the automated tests pass on a clean checkout.

## Brief

Run the example in a temporary directory. Compare its output with the guide.
