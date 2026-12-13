"""Tests for ConductorConfig."""

from conductor.core.config import SAMPLE_REPOS, ConductorConfig


def test_config_defaults() -> None:
    config = ConductorConfig()
    assert config.org == "brianpelow"
    assert config.industry == "fintech"
    assert config.repos == []  # empty means every discovered repo


def test_sample_repos_are_only_for_tokenless_runs() -> None:
    assert 0 < len(SAMPLE_REPOS) < 10


def test_has_github_false() -> None:
    assert ConductorConfig().has_github is False


def test_has_github_true() -> None:
    assert ConductorConfig(github_token="test-token").has_github is True


def test_has_api_key_false() -> None:
    assert ConductorConfig().has_api_key is False
