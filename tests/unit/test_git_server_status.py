"""Unit tests for the GitServer precondition: what connected_git_server refuses and says."""

from typing import cast

import pytest

from krci_testkit.clusters import Cluster
from krci_testkit.errors import Malformed, NotFound
from krci_testkit.git_servers import connected_git_server
from krci_testkit.models import GitServer


def _cluster_with(status: dict) -> Cluster:
    git_server = GitServer.model_validate(
        {
            "metadata": {"name": "github"},
            "spec": {"url": "https://github.com", "secretRef": {"name": "app"}},
            "status": status,
        }
    )

    class _Cluster:
        def get(self, model: type, name: str) -> GitServer:
            return git_server

    return cast(Cluster, _Cluster())


@pytest.mark.parametrize("connected", [False, True])
def test_a_status_error_is_refused_with_its_message(connected: bool):
    cluster = _cluster_with({"connected": connected, "error": "secret app has no token key"})

    with pytest.raises(NotFound, match="GitServer/github.*error: secret app has no token key"):
        connected_git_server(cluster, "github")


def test_a_disconnected_server_without_an_error_is_refused():
    with pytest.raises(NotFound, match="GitServer/github exists but is not connected"):
        connected_git_server(_cluster_with({"connected": False}), "github")


def test_a_connected_server_without_an_error_is_returned():
    cluster = _cluster_with({"connected": True, "error": ""})

    assert connected_git_server(cluster, "github").spec.url == "https://github.com"


@pytest.mark.parametrize("missing", ["url", "secretRef"])
def test_a_server_without_a_required_field_is_refused_by_name(
    missing: str, monkeypatch: pytest.MonkeyPatch
):
    spec = {"url": "https://github.com", "secretRef": {"name": "app"}}
    del spec[missing]
    cluster = object.__new__(Cluster)
    monkeypatch.setattr(
        cluster, "get_raw", lambda model, name: {"metadata": {"name": name}, "spec": spec}
    )

    with pytest.raises(
        Malformed, match=rf"(?s)GitServer/github: .*spec\.{missing}\n  Field required"
    ):
        connected_git_server(cluster, "github")
