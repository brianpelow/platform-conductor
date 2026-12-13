"""Nightly health check - discovers every repo with a scheduled agent and checks each one."""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

REPO_ROOT = Path(__file__).parent.parent


def run_health_check() -> None:
    from conductor.agents.failure_detector import detect_failures, open_failure_issue
    from conductor.core.config import ConductorConfig
    from conductor.core.discovery import DiscoveryError
    from conductor.monitors.github import GitHubMonitor
    from conductor.reporters.weekly import compute_platform_health

    config = ConductorConfig.from_env()
    monitor = GitHubMonitor(config)
    try:
        repo_health = monitor.check_all_repos()
    except DiscoveryError as exc:
        # Fail the run visibly. Publishing yesterday's numbers, or sample
        # numbers, as today's would be worse than publishing nothing.
        print(f"[conductor] Discovery failed: {exc}")
        sys.exit(1)
    platform = compute_platform_health(repo_health, config)

    failures = detect_failures(repo_health)
    issues_opened = 0
    for health in failures:
        if open_failure_issue(health.repo, health, config):
            issues_opened += 1

    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "date": date.today().isoformat(),
        "platform_score": platform.platform_score,
        "healthy_repos": platform.healthy_repos,
        "failed_repos": platform.failed_repos,
        "total_repos": platform.total_repos,
        "repos_scanned": len(monitor.discovery.repos) if monitor.discovery else None,
        "scheduled_agents": platform.scheduled_agents,
        "unreadable_repos": platform.skipped_repos,
        "source": "sample" if not config.has_github else "github",
        "failures": platform.failures,
        "issues_opened": issues_opened,
        "repos": [
            {
                "repo": r.repo,
                "score": r.health_score,
                "status": r.status,
                "agent_ok": r.agent_succeeded,
                "ci_ok": r.ci_succeeded,
                "agents": [a.model_dump() for a in r.agents],
                "notes": r.notes,
            }
            for r in repo_health
        ],
    }

    if monitor.discovery:
        run_governance(monitor.discovery.repos, config.org)

    out = REPO_ROOT / "docs" / "health-report.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2))
    print(
        f"[conductor] Health check complete - score: {platform.platform_score}/100, failures: "
        f"{len(platform.failures)}"
    )
    if issues_opened:
        print(f"[conductor] Opened {issues_opened} failure issue(s)")


def run_governance(repos: list[str], org: str) -> None:
    import subprocess

    result = subprocess.run(
        [sys.executable, str(Path(__file__).parent / "governance_report.py"), org, *repos]
    )
    if result.returncode != 0:
        print("[conductor] Governance report failed; the previous report was left in place.")


if __name__ == "__main__":
    print(f"[conductor] Starting nightly health check - {date.today().isoformat()}")
    run_health_check()
    print("[conductor] Done.")
