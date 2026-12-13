"""Governance report: scores every discovered repo from a fresh shallow clone.

Usage: governance_report.py <org> <repo> [<repo> ...]

The repo list comes from live discovery in the nightly health check. Each repo
is cloned at depth 1 into a temporary directory and scored. A repo that cannot
be cloned is listed as not scored; it is never given a placeholder score.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

REPO_ROOT = Path(__file__).parent.parent


def run_governance_report(org: str, repos: list[str]) -> None:
    from conductor.governance.scorecard import compute_platform_governance

    not_scored: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        repo_paths = []
        for repo in repos:
            dest = Path(tmp) / repo
            cloned = subprocess.run(
                [
                    "git",
                    "clone",
                    "--quiet",
                    "--depth",
                    "1",
                    f"https://github.com/{org}/{repo}",
                    str(dest),
                ],
                capture_output=True,
            )
            if cloned.returncode == 0:
                repo_paths.append((repo, dest))
            else:
                not_scored.append(repo)
        report = compute_platform_governance(repo_paths)

    out = REPO_ROOT / "docs" / "governance-report.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "generated_at": report.generated_at,
                "date": date.today().isoformat(),
                "avg_score": report.avg_score,
                "governance_level": report.governance_level,
                "governance_level_name": report.governance_level_name,
                "repo_count": report.repo_count,
                "not_scored": not_scored,
                "fully_compliant": report.fully_compliant,
                "mostly_compliant": report.mostly_compliant,
                "non_compliant": report.non_compliant,
                "top_gaps": report.top_gaps,
                "repos": [
                    {
                        "repo": r.repo,
                        "score": r.total,
                        "level": r.level,
                        "passed": len(r.checks_passed),
                        "failed": r.checks_failed,
                    }
                    for r in report.repo_scores
                ],
            },
            indent=2,
        )
        + "\n"
    )
    print(
        f"[governance] {report.repo_count} repos scored, {len(not_scored)} not scored, "
        f"average {report.avg_score}"
    )


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit("usage: governance_report.py <org> <repo> [<repo> ...]")
    run_governance_report(sys.argv[1], sys.argv[2:])
