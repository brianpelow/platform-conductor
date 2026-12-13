# platform-conductor

> Meta-orchestrator for the brianpelow platform. It finds every repo with a scheduled agent, checks each agent against its own schedule, and publishes weekly health summaries.

![CI](https://github.com/brianpelow/platform-conductor/actions/workflows/ci.yml/badge.svg)
![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)
![Python](https://img.shields.io/badge/python-3.12+-green.svg)

## Overview

`platform-conductor` watches the scheduled agents across the portfolio. It does not keep a list of repos. On every run it lists the account's repositories through the GitHub API, reads each repository's workflow files, and monitors every workflow that declares a `schedule`. A repo with no scheduled workflow has no agent to watch and is not monitored.

## What it checks

Each scheduled workflow is judged against its own cron cadence, using its latest scheduled run:

| Verdict | Meaning |
|---------|---------|
| ok | Last scheduled run succeeded within one cadence plus a grace period (the larger of 6 hours and a quarter of the cadence) |
| running | Last scheduled run is in progress and on time |
| late | Last run is older than one cadence plus grace, but within two |
| stopped | Last run is older than two cadences plus grace |
| failed | Last scheduled run failed, timed out or was cancelled |
| disabled | GitHub has disabled the workflow, for example after 60 days without repository activity |
| never_run | The workflow has a schedule but no scheduled run on record |

A repo is **failed** if any agent is failed, stopped, disabled or never ran; **degraded** if an agent is late or CI is failing on the default branch; otherwise **healthy**. A repo the API cannot read is **unknown** and is left out of the platform score. It is never filled in with sample data. If the repository list itself cannot be read, the nightly run fails instead of publishing.

## Schedule

**Nightly (03:00 UTC)**
- Discovers the monitored repos and checks every scheduled agent
- Writes `docs/health-report.json`, with each agent's cadence, last run and verdict
- Shallow-clones every discovered repo and writes `docs/governance-report.json`. A repo that cannot be cloned is listed as not scored
- Tries to open one issue per failing repo, and skips repos that already have one open. The default Actions token cannot open issues in other repositories, so this needs a token with that access

**Weekly (Monday 08:00 UTC)**
- Runs the same check and writes a summary to `docs/reports/`
- Posts it to GitHub Discussions when the token allows

## Commands

```bash
conductor status           # Health of every repo with a scheduled agent
conductor report           # Write the weekly report (add --post to post it to Discussions)
conductor issues           # Open issues for failing repos
```

Without `GITHUB_TOKEN`, every command uses a small set of sample repos and labels each result as sample data.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Apache 2.0