---
id: read-input
title: Read a UTF-8 text file
area: core
milestone: v1
status: done
depends_on: []
lane: implementation
modules: [reader]
size: S
---
## Goal

Accept one local text file as input to a word-count command.

## Done when

A fixture containing accented characters round-trips unchanged. Missing input returns a readable error.

## Brief

Read the file as UTF-8 and include a fixture with multiple lines.
