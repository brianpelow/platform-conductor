# ADR 0001: Health is judged against each agent's own schedule

**Status:** Accepted
**Date:** 2026-12-30

## Context

One staleness limit for every agent made weekly agents look broken six days out of seven, and hid nightly agents that had stopped.

## Decision

1. The schedule is read from each repository's workflow file.
2. An agent is late when it misses its own next run.
3. A dry run reports what it would do and counts no issue as opened.

## Consequences

A schedule this tool cannot read is reported as unknown.
