"""GitHub Actions monitor for the portfolio's scheduled agents.

The monitored set comes from live discovery (conductor.core.discovery): every
repository with at least one scheduled workflow. Each agent is judged against
its own cron cadence using its latest scheduled run, fetched per workflow so
that a busy day of CI runs cannot hide it.

A repository the API cannot read is reported as "unknown". It is never filled
in with sample data. Sample data is used only when no token is configured, and
every sample result says so.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from conductor.core.config import SAMPLE_REPOS, ConductorConfig
from conductor.core.discovery import Discovery, DiscoveryError, ScheduledWorkflow, discover
from conductor.core.models import AgentStatus, RepoHealth

BAD_VERDICTS = {"failed", "stopped", "disabled", "never_run"}
FAILED_CONCLUSIONS = {"failure", "timed_out", "startup_failure", "cancelled"}
SCORES = {"healthy": 100, "degraded": 60, "failed": 20, "unknown": 0}


class GitHubMonitor:
    """Monitors scheduled agents and CI across the discovered portfolio."""

    BASE_URL = "https://api.github.com"

    def __init__(
        self,
        config: ConductorConfig,
        transport: httpx.BaseTransport | None = None,
        now: datetime | None = None,
    ) -> None:
        self.config = config
        self.transport = transport
        self.now = now
        self.discovery: Discovery | None = None

    def _client(self) -> httpx.Client:
        headers = {"Accept": "application/vnd.github+json"}
        if self.config.github_token:
            headers["Authorization"] = f"Bearer {self.config.github_token}"
        return httpx.Client(
            base_url=self.BASE_URL, timeout=30, headers=headers, transport=self.transport
        )

    def check_all_repos(self) -> list[RepoHealth]:
        """Discover the monitored repos and check each one.

        Raises DiscoveryError if the repository list itself cannot be read.
        """
        if not self.config.has_github:
            return [_sample_health(repo) for repo in SAMPLE_REPOS]

        with self._client() as client:
            self.discovery = discover(client, self.config.org)
            repos = self.discovery.monitored_repos
            if self.config.repos:
                repos = [r for r in repos if r in self.config.repos]
            return [self._check_repo(client, repo) for repo in repos]

    def _check_repo(self, client: httpx.Client, repo: str) -> RepoHealth:
        assert self.discovery is not None
        now = self.now or datetime.now(UTC)
        try:
            agents = [
                self._agent_status(client, wf, now) for wf in self.discovery.workflows_for(repo)
            ]
            ci_ok, ci_note = self._ci_status(client, repo)
        except (httpx.HTTPError, DiscoveryError, KeyError, ValueError) as exc:
            return RepoHealth(repo=repo, status="unknown", notes=[f"Could not read: {exc}"])

        notes = [f"{a.workflow}: {a.verdict}" for a in agents if a.verdict not in ("ok", "running")]
        if ci_note:
            notes.append(ci_note)

        if any(a.verdict in BAD_VERDICTS for a in agents):
            status = "failed"
        elif any(a.verdict == "late" for a in agents) or not ci_ok:
            status = "degraded"
        else:
            status = "healthy"

        runs = [a.last_run for a in agents if a.last_run]
        return RepoHealth(
            repo=repo,
            last_agent_run=max(runs) if runs else None,
            agent_succeeded=all(a.verdict in ("ok", "running") for a in agents),
            ci_succeeded=ci_ok,
            health_score=SCORES[status],
            status=status,
            agents=agents,
            notes=notes,
        )

    def _agent_status(
        self, client: httpx.Client, wf: ScheduledWorkflow, now: datetime
    ) -> AgentStatus:
        status = AgentStatus(
            workflow=wf.name, path=wf.path, cadence_hours=wf.interval_hours, state=wf.state
        )
        if wf.state != "active":
            status.verdict = "disabled"
            return status

        runs = _get(
            client,
            f"/repos/{self.config.org}/{wf.repo}/actions/workflows/{wf.workflow_id}/runs",
            {"event": "schedule", "per_page": 1},
        ).get("workflow_runs", [])
        if not runs:
            status.verdict = "never_run"
            return status

        run = runs[0]
        status.last_run = run.get("created_at")
        status.conclusion = run.get("conclusion") or ""
        status.verdict = judge_run(
            created_at=run["created_at"],
            conclusion=status.conclusion,
            cadence_hours=wf.interval_hours,
            now=now,
        )
        return status

    def _ci_status(self, client: httpx.Client, repo: str) -> tuple[bool, str]:
        assert self.discovery is not None
        branch = self.discovery.default_branches.get(repo, "main")
        runs = _get(
            client,
            f"/repos/{self.config.org}/{repo}/actions/runs",
            {"branch": branch, "event": "push", "per_page": 20},
        ).get("workflow_runs", [])
        scheduled_ids = {w.workflow_id for w in self.discovery.workflows_for(repo)}
        for run in runs:
            if run.get("workflow_id") in scheduled_ids:
                continue
            if run.get("status") != "completed":
                continue
            if run.get("conclusion") in FAILED_CONCLUSIONS:
                return False, f"CI failing on {branch}: {run.get('name', '')}"
            return True, ""
        return True, ""


def judge_run(created_at: str, conclusion: str, cadence_hours: float, now: datetime) -> str:
    """Verdict for an agent's latest scheduled run, given its expected cadence.

    GitHub can delay scheduled runs, so the grace period is the larger of six
    hours and a quarter of the cadence.
    """
    if conclusion in FAILED_CONCLUSIONS:
        return "failed"
    started = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    age = (now - started).total_seconds() / 3600
    grace = max(6.0, cadence_hours / 4)
    if age <= cadence_hours + grace:
        return "ok" if conclusion == "success" else "running"
    if age <= 2 * cadence_hours + grace:
        return "late"
    return "stopped"


def _get(client: httpx.Client, path: str, params: dict[str, Any]) -> Any:
    response = client.get(path, params=params)
    if response.status_code != 200:
        raise DiscoveryError(f"GitHub returned {response.status_code} for {path}")
    return response.json()


def _sample_health(repo: str) -> RepoHealth:
    """Illustrative health for one repo when no token is configured."""
    return RepoHealth(
        repo=repo,
        last_agent_run=datetime.now(UTC).isoformat(),
        agent_succeeded=True,
        ci_succeeded=True,
        health_score=100,
        status="healthy",
        source="sample",
        agents=[AgentStatus(workflow="Nightly agent", verdict="ok")],
        notes=["Sample data: no GITHUB_TOKEN is configured."],
    )
