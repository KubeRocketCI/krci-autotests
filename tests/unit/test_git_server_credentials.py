"""Unit tests for the Git credentials of a GitServer: the secret named by the field in
use (secretRef or nameSshKeySecret) and the client built from it."""

from typing import cast

import pytest

from krci_testkit.clients import MissingCredential, VCSProvider, vcs_client
from krci_testkit.clusters import Cluster
from krci_testkit.git_servers import git_credentials
from krci_testkit.models import GitServer
from tests.unit.vcs_mock import Recorder

_SECRET_REF = {"secretRef": {"name": "ci-github-app"}}
_LEGACY = {"nameSshKeySecret": "ci-github", "sshPort": 22}


def _git_server(secret_field: dict) -> GitServer:
    return GitServer.model_validate(
        {
            "apiVersion": "v2.edp.epam.com/v1",
            "kind": "GitServer",
            "metadata": {"name": "github"},
            "spec": {
                "gitHost": "github.com",
                "gitProvider": "github",
                "httpsPort": 443,
                **secret_field,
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


@pytest.mark.parametrize(
    ("secret_field", "secret_name"),
    [(_SECRET_REF, "ci-github-app"), (_LEGACY, "ci-github")],
    ids=["secretRef", "nameSshKeySecret"],
)
def test_client_sends_the_token_of_the_secret_named_by_the_field_in_use(
    secret_field: dict, secret_name: str
):
    secrets = _Secrets(**{secret_name: {"username": "x-access-token", "token": "tok-1"}})
    recorder = Recorder({("GET", "/repos/grp/app"): [(200, {})] * 2})
    client = _client(_git_server(secret_field), secrets, recorder)

    client.repo_exists("grp/app")
    secrets.data[secret_name]["token"] = "tok-2"
    client.repo_exists("grp/app")

    assert _sent(recorder) == ["Bearer tok-1", "Bearer tok-2"]


@pytest.mark.parametrize("missing", ["username", "token"])
def test_secret_ref_secret_needs_username_and_token(missing: str):
    data = {"username": "x-access-token", "token": "tok"}
    del data[missing]

    with pytest.raises(MissingCredential, match=f"no '{missing}' key.*ci-github-app"):
        _client(_git_server(_SECRET_REF), _Secrets(**{"ci-github-app": data}), Recorder({}))


def test_app_installation_token_passes_the_ping():
    """An installation token has no user: GitHub answers GET /user with 403."""
    secrets = _Secrets(**{"ci-github-app": {"username": "x-access-token", "token": "tok"}})
    recorder = Recorder(
        {
            ("GET", "/user"): [(403, {"message": "Resource not accessible by integration"})],
            ("GET", "/installation/repositories"): [(200, {"total_count": 4})],
        }
    )

    client = _client(_git_server(_SECRET_REF), secrets, recorder)

    assert client.ping() == "app installation, 4 repositories"


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_token_fails_the_ping(status: int):
    secrets = _Secrets(**{"ci-github": {"token": "tok"}})
    recorder = Recorder(
        {
            ("GET", "/user"): [(status, {})],
            ("GET", "/installation/repositories"): [(403, {})],
        }
    )

    with pytest.raises(Exception, match=f"Client error '{status}"):
        _client(_git_server(_LEGACY), secrets, recorder).ping()


def test_legacy_secret_needs_no_username():
    client = _client(_git_server(_LEGACY), _Secrets(**{"ci-github": {"token": "t"}}), Recorder({}))

    assert isinstance(client, VCSProvider)


def test_git_server_that_names_no_secret_is_refused():
    with pytest.raises(MissingCredential, match="neither secretRef nor nameSshKeySecret"):
        _client(_git_server({}), _Secrets(), Recorder({}))
