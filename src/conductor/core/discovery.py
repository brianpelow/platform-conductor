"""Live discovery of the repos and scheduled agents the conductor monitors.

The monitored set is not a list in this repo. On every run the conductor lists
the account's repositories through the GitHub API, reads each repository's
workflow files, and keeps every workflow that declares a schedule. A repo with
no scheduled workflow is not monitored, because there is no agent to watch.

Each schedule's expected cadence comes from its cron expression, so a weekly
agent is not reported missing six days out of seven.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

_CRON = re.compile(r"""cron:\s*["']([^"']+)["']""")


class DiscoveryError(RuntimeError):
    """Raised when the GitHub API cannot be read. Never answered with sample data."""


@dataclass(frozen=True)
class ScheduledWorkflow:
    """A workflow that runs on a schedule: one agent the conductor watches."""

    repo: str
    workflow_id: int
    name: str
    path: str
    crons: tuple[str, ...]
    state: str  # GitHub workflow state: active, disabled_inactivity, disabled_manually, ...

    @property
    def interval_hours(self) -> float:
        return min(cron_interval_hours(c) for c in self.crons)


@dataclass
class Discovery:
    """Everything one discovery pass found."""

    repos: list[str] = field(default_factory=list)  # every non-fork, non-archived repo
    default_branches: dict[str, str] = field(default_factory=dict)
    scheduled: list[ScheduledWorkflow] = field(default_factory=list)

    @property
    def monitored_repos(self) -> list[str]:
        return sorted({w.repo for w in self.scheduled}, key=str.lower)

    def workflows_for(self, repo: str) -> list[ScheduledWorkflow]:
        return [w for w in self.scheduled if w.repo == repo]


def cron_interval_hours(expr: str) -> float:
    """Expected hours between runs for a five-field cron expression.

    Conservative: when the expression is unusual, assume daily.
    """
    fields = expr.split()
    if len(fields) != 5:
        return 24.0
    minute, hour, dom, month, dow = fields
    if dom != "*" and dom != "?":
        return 24.0 * 31  # monthly
    if dow not in ("*", "?"):
        days = _count_values(dow, 7)
        return 24.0 * 7 / max(days, 1)
    if hour == "*":
        return 1.0
    step = re.fullmatch(r"\*/(\d+)", hour)
    if step:
        return float(step.group(1))
    hours = _count_values(hour, 24)
    return 24.0 / max(hours, 1)


def _count_values(spec: str, size: int) -> int:
    count = 0
    for part in spec.split(","):
        step = re.fullmatch(r"(?:\*|(\d+)-(\d+))/(\d+)", part)
        rng = re.fullmatch(r"(\d+)-(\d+)", part)
        if step:
            lo = int(step.group(1) or 0)
            hi = int(step.group(2) or size - 1)
            count += len(range(lo, hi + 1, int(step.group(3))))
        elif rng:
            count += int(rng.group(2)) - int(rng.group(1)) + 1
        else:
            count += 1
    return count


def discover(client: httpx.Client, org: str, max_pages: int = 5) -> Discovery:
    """List repositories and their scheduled workflows. Raises DiscoveryError on API failure."""
    found = Discovery()
    for page in range(1, max_pages + 1):
        batch = _get(
            client, f"/users/{org}/repos", {"type": "owner", "per_page": 100, "page": page}
        )
        for repo in batch:
            if repo.get("fork") or repo.get("archived"):
                continue
            found.repos.append(repo["name"])
            found.default_branches[repo["name"]] = repo.get("default_branch") or "main"
        if len(batch) < 100:
            break
    found.repos.sort(key=str.lower)

    for repo in found.repos:
        workflows = _get(client, f"/repos/{org}/{repo}/actions/workflows", {"per_page": 100})
        for wf in workflows.get("workflows", []):
            path = wf.get("path", "")
            if not path.startswith(".github/workflows/"):
                continue  # dynamic workflows (Pages, Dependabot) have no file to read
            text = _file(client, org, repo, path, found.default_branches[repo])
            crons = tuple(_CRON.findall(text))
            if crons:
                found.scheduled.append(
                    ScheduledWorkflow(
                        repo=repo,
                        workflow_id=wf["id"],
                        name=wf.get("name", path),
                        path=path,
                        crons=crons,
                        state=wf.get("state", "unknown"),
                    )
                )
    return found


def _get(client: httpx.Client, path: str, params: dict[str, Any] | None = None) -> Any:
    try:
        response = client.get(path, params=params)
    except httpx.HTTPError as exc:
        raise DiscoveryError(f"GitHub request failed for {path}: {exc}") from exc
    if response.status_code != 200:
        raise DiscoveryError(f"GitHub returned {response.status_code} for {path}")
    return response.json()


def _file(client: httpx.Client, org: str, repo: str, path: str, ref: str) -> str:
    data = _get(client, f"/repos/{org}/{repo}/contents/{path}", {"ref": ref})
    if data.get("encoding") != "base64":
        return ""
    return base64.b64decode(data.get("content", "")).decode("utf-8", errors="replace")
