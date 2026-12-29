"""Unit tests for the Git credentials of a GitServer: the secret named by secretRef and
the client built from it."""

from typing import cast

import pytest

from krci_testkit.clients import MissingCredential, VCSProvider, vcs_client
from krci_testkit.clusters import Cluster
from krci_testkit.git_servers import git_credentials
from krci_testkit.models import GitServer
from tests.unit.vcs_mock import Recorder, raising_frame


def _git_server(*, secret_ref: bool = True) -> GitServer:
    return GitServer.model_validate(
        {
            "apiVersion": "v2.edp.epam.com/v1",
            "kind": "GitServer",
            "metadata": {"name": "github"},
            "spec": {
                "gitHost": "github.com",
                "gitProvider": "github",
                "httpsPort": 443,
                **({"secretRef": {"name": "ci-github-app"}} if secret_ref else {}),
            },
        }
    )


class _Secrets:
    """The cluster's Secrets; a test rewrites one to rotate its token."""

    def __init__(self, **data: dict[str, str]):
        self.data = data

    def get_secret(self, name: str) -> dict[str, str]:
        return dict(self.data[name])


def _client(git_server: GitServer, secrets: _Secrets, recorder: Recorder) -> VCSProvider:
    cluster = cast(Cluster, secrets)
    return vcs_client(
        git_server,
        lambda: git_credentials(cluster, git_server),
        transport=recorder.transport,
    )


def _sent(recorder: Recorder) -> list[str]:
    return [request.headers["Authorization"] for request in recorder.requests]


def test_client_sends_the_token_of_the_secret_named_by_secret_ref():
    secrets = _Secrets(**{"ci-github-app": {"username": "x-access-token", "token": "tok-1"}})
    recorder = Recorder({("GET", "/repos/grp/app"): [(200, {})] * 2})
    client = _client(_git_server(), secrets, recorder)

    client.repo_exists("grp/app")
    secrets.data["ci-github-app"]["token"] = "tok-2"
    client.repo_exists("grp/app")

    assert _sent(recorder) == ["Bearer tok-1", "Bearer tok-2"]


def test_white_space_around_the_token_is_not_sent():
    data = {"username": "x-access-token", "token": " fake-token\r\n"}
    secrets = _Secrets(**{"ci-github-app": data})
    recorder = Recorder({("GET", "/repos/grp/app"): [(200, {})]})

    _client(_git_server(), secrets, recorder).repo_exists("grp/app")

    assert _sent(recorder) == ["Bearer fake-token"]


@pytest.mark.parametrize("token", ["fake\ntoken", "fake\x00token", "fake\u2019token"])
def test_a_token_that_no_header_can_carry_is_refused_without_its_value(token: str):
    secrets = _Secrets(**{"ci-github-app": {"username": "x-access-token", "token": token}})
    client = _client(_git_server(), secrets, Recorder({}))

    with pytest.raises(ValueError, match="the Authorization header cannot carry") as refused:
        client.repo_exists("grp/app")

    assert "fake" not in raising_frame(refused)


@pytest.mark.parametrize("missing", ["username", "token"])
def test_secret_needs_username_and_token(missing: str):
    data = {"username": "x-access-token", "token": "tok"}
    del data[missing]

    with pytest.raises(MissingCredential, match=f"no '{missing}' key.*ci-github-app"):
        _client(_git_server(), _Secrets(**{"ci-github-app": data}), Recorder({}))


def test_app_installation_token_passes_the_ping():
    """An installation token has no user: GitHub answers GET /user with 403."""
    secrets = _Secrets(**{"ci-github-app": {"username": "x-access-token", "token": "tok"}})
    recorder = Recorder(
        {
            ("GET", "/user"): [(403, {"message": "Resource not accessible by integration"})],
            ("GET", "/installation/repositories"): [(200, {"total_count": 4})],
        }
    )

    client = _client(_git_server(), secrets, recorder)

    assert client.ping() == "app installation, 4 repositories"


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_token_fails_the_ping(status: int):
    secrets = _Secrets(**{"ci-github-app": {"username": "x-access-token", "token": "tok"}})
    recorder = Recorder(
        {
            ("GET", "/user"): [(status, {})],
            ("GET", "/installation/repositories"): [(403, {})],
        }
    )

    with pytest.raises(Exception, match=f"Client error '{status}"):
        _client(_git_server(), secrets, recorder).ping()


def test_git_server_without_secret_ref_is_refused():
    with pytest.raises(MissingCredential, match="GitServer/github names no secretRef"):
        _client(_git_server(secret_ref=False), _Secrets(), Recorder({}))
