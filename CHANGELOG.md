# Changelog

## [Unreleased]

## 2026-12-30

### Fixed
- A LICENSE file counted as valid whatever it contained.
- A placeholder in the ADR directory counted as a decision record.
- Sample mode counted issues as opened.

### Added
- First architecture decision record: health is judged against each agent's own schedule.
- Security policy.

### Security
- GitHub Actions are pinned to commit hashes, and workflows run with read-only tokens unless a job needs more.
- The dependency lock file is committed, checked in CI and refreshed.

## [0.2.0] - 2026-12-13

### Changed
- The monitored set is discovered on every run: every non-fork, non-archived repo with a scheduled workflow. The fixed list of 15 repos is gone.
- Each agent is judged against its own cron cadence from its latest scheduled run. A weekly agent is no longer reported missing six days out of seven, and a busy day of CI runs can no longer push the agent run out of view.
- The governance report scores every discovered repo from a fresh shallow clone, nightly. It had last been generated on May 1 from local clones.
- Workflows pass `OPENROUTER_API_KEY`, which is the key the code reads. They passed `ANTHROPIC_API_KEY`.

### Fixed
- API errors returned sample runs that all succeeded, so an unreadable repo was reported healthy. It is now reported unknown and left out of the score; a discovery failure fails the run.
- A repo whose agent had not run in 26 hours still scored 80 and counted as healthy.
- Governance gave repos it could not read a placeholder score. They are now listed as not scored.
- The failure detector opened a new issue every night for the same failure. It now skips repos with one already open.
- The weekly summary said issues had been opened whether or not any were. The failure column showed mojibake.
- The README documented a `discuss` command that does not exist.

## [0.1.0] - 2026-04-17

### Added
- GitHub Actions workflow monitor across all 15 portfolio repos
- Failure detector with automatic GitHub issue creation
- Weekly health reporter with GitHub Discussions integration
- Platform health scorer aggregating signals across all repos
- AI narrative synthesis for weekly summaries
- CLI with status, report, and discuss commands
- Weekly orchestration workflow (Monday 08:00 UTC)
- Nightly health check workflow (03:00 UTC daily)