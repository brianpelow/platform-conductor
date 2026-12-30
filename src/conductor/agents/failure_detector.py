"""Failure detector - opens GitHub issues when agent runs fail."""

from __future__ import annotations

import httpx

from conductor.core.config import ConductorConfig
from conductor.core.models import RepoHealth


def detect_failures(repo_health: list[RepoHealth]) -> list[RepoHealth]:
    """Return repos with failed or degraded agent runs."""
    return [r for r in repo_health if r.status in ("failed", "degraded")]


def open_failure_issue(repo: str, health: RepoHealth, config: ConductorConfig) -> bool:
    """Open a GitHub issue for a failed nightly agent run."""
    if not config.has_github:
        print(f"[sample] Would open issue on {repo}: agent run failed")
        return False
    title = f"[platform-conductor] Scheduled agent failure detected - {repo}"
    headers = {
        "Authorization": f"Bearer {config.github_token}",
        "Accept": "application/vnd.github+json",
    }
    try:
        with httpx.Client(timeout=30, headers=headers) as client:
            existing = client.get(
                f"https://api.github.com/repos/{config.org}/{repo}/issues",
                params={"state": "open", "labels": "agent-failure", "per_page": 50},
            )
            if existing.status_code == 200 and any(
                i.get("title") == title for i in existing.json()
            ):
                return False  # already open; do not open a duplicate every night
        findings = "\n".join(f"- {n}" for n in health.notes) or "- (no detail recorded)"
        body = f"""## Scheduled agent failure

The platform-conductor checked each scheduled workflow in this repository against its own cron cadence.

**Repository**: `{config.org}/{repo}`
**Status**: {health.status}
**Last scheduled run**: {health.last_agent_run or "none found"}
**CI passing on the default branch**: {health.ci_succeeded}

### What it found

{findings}

### Recommended actions

1. Check the [Actions tab](https://github.com/{config.org}/{repo}/actions) for error details
2. If a workflow is disabled, re-enable it; GitHub disables schedules after 60 days without repository activity
3. Check that required secrets are set
4. Re-run the workflow manually if needed

---
*Opened automatically by [platform-conductor](https://github.com/{config.org}/platform-conductor)*
"""
        with httpx.Client(timeout=30, headers=headers) as client:
            response = client.post(
                f"https://api.github.com/repos/{config.org}/{repo}/issues",
                json={"title": title, "body": body, "labels": ["agent-failure", "automated"]},
            )
            return response.status_code == 201
    except Exception:
        return False
