---
id: count-words
title: Count words across lines
area: core
milestone: v1
status: partial
depends_on: [read-input]
lane: implementation
modules: [counter]
size: S
---
## Goal

Report the number of whitespace-separated words.

## Done when

Empty input returns zero. Mixed spaces, tabs and newlines produce the expected count.

## Brief

Add table-driven cases for whitespace and punctuation. The single-line case already works.
