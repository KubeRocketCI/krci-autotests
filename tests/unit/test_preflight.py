"""Unit tests for preflight's checks of the GitServer and of the repositories the
onboarding scenarios are told to use."""

from types import SimpleNamespace
from typing import cast

import pytest

from krci_testkit.clients import VCSProvider
from krci_testkit.clusters import Cluster
from krci_testkit.config import KrciConfig
from krci_testkit.errors import Malformed
from scripts import preflight
from scripts.preflight import repository_failures


class _Vcs:
    def __init__(self, repositories: dict[str, bool]):
        """`repositories` maps each existing path to whether it has a commit."""
        self.repositories = repositories

    def repo_exists(self, path: str) -> bool:
        return path in self.repositories

    def has_commits(self, path: str) -> bool:
        return self.repositories[path]


def _failures(repositories: dict[str, bool]) -> list[str]:
    # Every field is passed so a configured checkout's .env cannot decide what is under test.
    cfg = KrciConfig(
        git_server="github",
        git_group="grp",
        namespace="krci",
        create_repo="new",
        clone_repo="copy",
        import_repo="existing",
    )
    return repository_failures(cast(VCSProvider, _Vcs(repositories)), cfg)


def test_repositories_in_the_state_each_scenario_needs_pass():
    assert _failures({"/grp/new": False, "/grp/copy": False, "/grp/existing": True}) == []


def test_an_import_repository_without_a_commit_fails():
    failures = _failures({"/grp/new": False, "/grp/copy": False, "/grp/existing": False})

    assert failures == [
        "repository /grp/existing has no commit: KRCI_IMPORT_REPO needs one, such as a README"
    ]


@pytest.mark.parametrize("missing", ["/grp/new", "/grp/copy", "/grp/existing"])
def test_a_named_repository_that_does_not_exist_fails(missing: str):
    repositories = {"/grp/new": False, "/grp/copy": False, "/grp/existing": True}
    del repositories[missing]

    assert _failures(repositories) == [f"repository {missing} does not exist"]


def test_a_git_server_that_does_not_fit_the_model_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    def refuse(cluster: Cluster, name: str) -> None:
        raise Malformed(f"GitServer/{name}: refused")

    cluster = SimpleNamespace(
        namespace="krci", ping=lambda: None, unreadable_kinds=lambda models: []
    )
    cfg = KrciConfig(
        git_server="github",
        git_group="grp",
        namespace="krci",
        portal_url=None,
        portal_token=None,
        portal_project=None,
        portal_second_project=None,
        github_token=None,
    )
    monkeypatch.setattr(preflight, "load_config", lambda: cfg)
    monkeypatch.setattr(preflight, "Cluster", lambda cfg: cluster)
    monkeypatch.setattr(preflight, "connected_git_server", refuse)

    assert preflight.main() == 1
    assert "FAIL gitserver selection failed: GitServer/github: refused" in capsys.readouterr().out
