"""Weekly platform health report generator."""

from __future__ import annotations

from datetime import UTC, datetime

from conductor.core.config import ConductorConfig
from conductor.core.models import PlatformHealth, RepoHealth


def compute_platform_health(
    repo_health: list[RepoHealth], config: ConductorConfig
) -> PlatformHealth:
    """Aggregate repo health into platform-wide health."""
    healthy = [r for r in repo_health if r.status == "healthy"]
    failed = [r for r in repo_health if r.status == "failed"]
    degraded = [r for r in repo_health if r.status == "degraded"]
    unknown = [r for r in repo_health if r.status == "unknown"]
    known = [r for r in repo_health if r.status != "unknown"]

    platform_score = int(sum(r.health_score for r in known) / max(len(known), 1))

    return PlatformHealth(
        checked_at=datetime.now(UTC).isoformat(),
        total_repos=len(repo_health),
        healthy_repos=len(healthy),
        failed_repos=len(failed) + len(degraded),
        skipped_repos=len(unknown),
        scheduled_agents=sum(len(r.agents) for r in repo_health),
        platform_score=platform_score,
        repo_health=repo_health,
        failures=[r.repo for r in failed + degraded],
    )


def generate_weekly_narrative(health: PlatformHealth, config: ConductorConfig) -> str:
    """Generate weekly platform narrative."""
    if config.has_api_key:
        return _ai_narrative(health, config)
    return _template_narrative(health)


def _facts(health: PlatformHealth) -> str:
    return "\n".join(
        [
            f"- Overall score: {health.platform_score}/100 (repos that could be read)",
            f"- Repos with scheduled agents: {health.total_repos}",
            f"- Scheduled agents: {health.scheduled_agents}",
            f"- Healthy: {health.healthy_repos} ({health.health_pct}%)",
            f"- Failed or degraded: {health.failed_repos}",
            f"- Could not be read: {health.skipped_repos}",
            f"- Repos needing attention: {', '.join(health.failures) or 'none'}",
        ]
    )


def _ai_narrative(health: PlatformHealth, config: ConductorConfig) -> str:
    try:
        from openai import OpenAI

        client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=config.openrouter_api_key)
        prompt = f"""You are a platform engineering lead writing a weekly summary of the scheduled agents across an engineering portfolio.

{_facts(health)}

Write a concise 3-paragraph summary: overall health, the repos needing attention and why, and what to fix first. Use only the numbers above. Do not claim issues were opened or work was done."""

        message = client.chat.completions.create(
            model="openrouter/free",
            max_tokens=500,
            messages=[{"role": "user", "content": prompt}],
        )
        return message.choices[0].message.content
    except Exception:
        return _template_narrative(health)


def _template_narrative(health: PlatformHealth, config: ConductorConfig | None = None) -> str:
    status = (
        "healthy"
        if health.platform_score >= 80
        else "degraded"
        if health.platform_score >= 60
        else "at risk"
    )
    attention = (
        "Every scheduled agent ran on time and succeeded."
        if not health.failures
        else f"Needs attention: {', '.join(health.failures)}. See the matrix for the reason."
    )
    unread = (
        f"\n{health.skipped_repos} repo(s) could not be read and are excluded from the score."
        if health.skipped_repos
        else ""
    )
    return f"""## Weekly Platform Health Summary

Platform is **{status}** with a score of {health.platform_score}/100.
{health.healthy_repos} of {health.total_repos} repos with scheduled agents are healthy ({health.scheduled_agents} agents in all).

{attention}{unread}
"""


def format_discussion_post(health: PlatformHealth, narrative: str) -> str:
    """Format the weekly report as a GitHub Discussions post."""
    date = datetime.now(UTC).strftime("%Y-%m-%d")
    status_emoji = (
        "[OK]"
        if health.platform_score >= 80
        else "[WARN]"
        if health.platform_score >= 60
        else "[CRITICAL]"
    )
    rows = "\n".join(
        (
            f"| `{r.repo}` | {r.status} | {'[OK]' if r.agent_succeeded else '[FAIL]'} | "
            f"{'[OK]' if r.ci_succeeded else '[FAIL]'} | {'; '.join(r.notes) or '-'} |"
        )
        for r in sorted(health.repo_health, key=lambda x: (x.health_score, x.repo.lower()))
    )
    return f"""# {status_emoji} Weekly Platform Health - {date}

**Platform score**: {health.platform_score}/100 | **Repos healthy**: {health.healthy_repos}/{health.total_repos} ({health.health_pct}%) | **Scheduled agents**: {health.scheduled_agents}

---

{narrative}

---

## Repo health matrix

Repos with at least one scheduled workflow, discovered on each run. Each agent is judged against its own cron cadence.

| Repo | Status | Agents | CI | Notes |
|------|--------|--------|----|-------|
{rows}

---

*Generated by [platform-conductor](https://github.com/brianpelow/platform-conductor) - {date}*
"""
