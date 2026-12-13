"""Discovery and health checks against a fake GitHub API."""

from __future__ import annotations

import base64
from datetime import UTC, datetime

import httpx
import pytest

from conductor.core.config import ConductorConfig
from conductor.core.discovery import DiscoveryError, cron_interval_hours
from conductor.monitors.github import GitHubMonitor, judge_run
from conductor.reporters.weekly import compute_platform_health

NOW = datetime(2026, 12, 13, 8, 0, tzinfo=UTC)
ORG = "acme"

NIGHTLY = "on:\n  schedule:\n    - cron: '0 2 * * *'\n"
WEEKLY = "on:\n  schedule:\n    - cron: '0 18 * * 0'\n"
CI = "on:\n  push:\n"


def _b64(text: str) -> dict:
    return {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


def _wf(wid: int, name: str, path: str, state: str = "active") -> dict:
    return {"id": wid, "name": name, "path": path, "state": state}


def _runs(*runs: dict) -> dict:
    return {"workflow_runs": list(runs)}


ROUTES = {
    f"/users/{ORG}/repos": [
        {"name": "daily-ok", "default_branch": "main"},
        {"name": "weekly-ok", "default_branch": "main"},
        {"name": "stopped", "default_branch": "main"},
        {"name": "disabled", "default_branch": "main"},
        {"name": "no-agent", "default_branch": "main"},
        {"name": "unreadable", "default_branch": "main"},
        {"name": "a-fork", "fork": True},
        {"name": "old", "archived": True},
    ],
    # daily agent that ran six hours ago; CI green
    f"/repos/{ORG}/daily-ok/actions/workflows": {
        "workflows": [
            _wf(1, "Nightly agent", ".github/workflows/nightly.yml"),
            _wf(2, "CI", ".github/workflows/ci.yml"),
        ]
    },
    f"/repos/{ORG}/daily-ok/contents/.github/workflows/nightly.yml": _b64(NIGHTLY),
    f"/repos/{ORG}/daily-ok/contents/.github/workflows/ci.yml": _b64(CI),
    f"/repos/{ORG}/daily-ok/actions/workflows/1/runs": _runs(
        {"created_at": "2026-12-13T02:05:00Z", "conclusion": "success"}
    ),
    f"/repos/{ORG}/daily-ok/actions/runs": _runs(
        {"workflow_id": 2, "name": "CI", "status": "completed", "conclusion": "success"}
    ),
    # weekly agent that last ran six days ago: on time for a weekly cadence
    f"/repos/{ORG}/weekly-ok/actions/workflows": {
        "workflows": [_wf(3, "Weekly brief", ".github/workflows/weekly.yml")]
    },
    f"/repos/{ORG}/weekly-ok/contents/.github/workflows/weekly.yml": _b64(WEEKLY),
    f"/repos/{ORG}/weekly-ok/actions/workflows/3/runs": _runs(
        {"created_at": "2026-12-07T18:20:00Z", "conclusion": "success"}
    ),
    f"/repos/{ORG}/weekly-ok/actions/runs": _runs(),
    # daily agent whose last run was five days ago
    f"/repos/{ORG}/stopped/actions/workflows": {
        "workflows": [_wf(4, "Nightly agent", ".github/workflows/nightly.yml")]
    },
    f"/repos/{ORG}/stopped/contents/.github/workflows/nightly.yml": _b64(NIGHTLY),
    f"/repos/{ORG}/stopped/actions/workflows/4/runs": _runs(
        {"created_at": "2026-12-08T02:00:00Z", "conclusion": "success"}
    ),
    f"/repos/{ORG}/stopped/actions/runs": _runs(),
    # GitHub disabled the schedule after 60 days of inactivity
    f"/repos/{ORG}/disabled/actions/workflows": {
        "workflows": [
            _wf(5, "Nightly agent", ".github/workflows/nightly.yml", state="disabled_inactivity")
        ]
    },
    f"/repos/{ORG}/disabled/contents/.github/workflows/nightly.yml": _b64(NIGHTLY),
    f"/repos/{ORG}/disabled/actions/runs": _runs(),
    # CI only: not monitored
    f"/repos/{ORG}/no-agent/actions/workflows": {
        "workflows": [_wf(6, "CI", ".github/workflows/ci.yml")]
    },
    f"/repos/{ORG}/no-agent/contents/.github/workflows/ci.yml": _b64(CI),
    # scheduled, but its runs cannot be read
    f"/repos/{ORG}/unreadable/actions/workflows": {
        "workflows": [_wf(7, "Nightly agent", ".github/workflows/nightly.yml")]
    },
    f"/repos/{ORG}/unreadable/contents/.github/workflows/nightly.yml": _b64(NIGHTLY),
}


def _handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if int(request.url.params.get("page", "1")) > 1:
        return httpx.Response(200, json=[])
    if path in ROUTES:
        return httpx.Response(200, json=ROUTES[path])
    return httpx.Response(502, json={"message": "Bad gateway"})


def _monitor(handler=_handler) -> GitHubMonitor:
    config = ConductorConfig(github_token="t", org=ORG)
    return GitHubMonitor(config, transport=httpx.MockTransport(handler), now=NOW)


def _by_repo() -> dict:
    return {h.repo: h for h in _monitor().check_all_repos()}


def test_discovery_monitors_only_repos_with_scheduled_workflows() -> None:
    monitor = _monitor()
    health = monitor.check_all_repos()
    assert {h.repo for h in health} == {
        "daily-ok",
        "weekly-ok",
        "stopped",
        "disabled",
        "unreadable",
    }
    assert "no-agent" in monitor.discovery.repos  # scanned, but has nothing to watch
    assert "a-fork" not in monitor.discovery.repos
    assert "old" not in monitor.discovery.repos


def test_daily_agent_on_time_is_healthy() -> None:
    assert _by_repo()["daily-ok"].status == "healthy"


def test_weekly_agent_is_judged_on_its_own_cadence() -> None:
    weekly = _by_repo()["weekly-ok"]
    assert weekly.status == "healthy"
    assert weekly.agents[0].cadence_hours == 168


def test_stopped_and_disabled_agents_fail() -> None:
    repos = _by_repo()
    assert repos["stopped"].status == "failed"
    assert repos["stopped"].agents[0].verdict == "stopped"
    assert repos["disabled"].status == "failed"
    assert repos["disabled"].agents[0].verdict == "disabled"


def test_unreadable_repo_is_unknown_not_healthy() -> None:
    unreadable = _by_repo()["unreadable"]
    assert unreadable.status == "unknown"
    assert unreadable.source == "github"
    assert unreadable.notes


def test_platform_score_excludes_unknown_repos() -> None:
    platform = compute_platform_health(_monitor().check_all_repos(), ConductorConfig())
    assert platform.skipped_repos == 1
    assert platform.total_repos == 5
    assert platform.scheduled_agents == 4
    # healthy 100, 100; failed 20, 20 -> 60
    assert platform.platform_score == 60


def test_discovery_failure_raises_instead_of_sampling() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with pytest.raises(DiscoveryError):
        _monitor(down).check_all_repos()


def test_no_token_returns_labeled_sample() -> None:
    health = GitHubMonitor(ConductorConfig()).check_all_repos()
    assert health
    assert all(h.source == "sample" for h in health)


@pytest.mark.parametrize(
    ("expr", "hours"),
    [
        ("0 2 * * *", 24),
        ("0 18 * * 0", 168),
        ("0 */6 * * *", 6),
        ("0 9 * * 1-5", 168 / 5),
        ("0 0 1 * *", 744),
        ("15 * * * *", 1),
        ("0 9,21 * * *", 12),
    ],
)
def test_cron_cadence(expr: str, hours: float) -> None:
    assert cron_interval_hours(expr) == pytest.approx(hours)


def test_judge_run_grace_and_failure() -> None:
    assert judge_run("2026-12-12T02:00:00Z", "success", 24, NOW) == "ok"  # 30h: within 24 + 6
    assert judge_run("2026-12-11T20:00:00Z", "success", 24, NOW) == "late"  # 36h
    assert judge_run("2026-12-10T00:00:00Z", "success", 24, NOW) == "stopped"  # 80h
    assert judge_run("2026-12-13T02:00:00Z", "failure", 24, NOW) == "failed"
    assert judge_run("2026-12-13T07:00:00Z", "", 24, NOW) == "running"
