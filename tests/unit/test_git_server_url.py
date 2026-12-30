"""The clone URL and the API addresses the testkit derives from the url of a GitServer."""

from urllib.parse import urlsplit

import pytest

from krci_testkit.clients import vcs_client
from krci_testkit.git_servers import repository_url
from krci_testkit.models import GitServer
from tests.unit.vcs_mock import GerritRecorder, Recorder

_CREDENTIALS = {"username": "ci", "token": "fake-token", "user": "edp-ci", "password": "pw"}

_over_self_hosted_urls = pytest.mark.parametrize(
    "url", ["https://git.example.com", "https://git.example.com:8443"], ids=["no-port", "port"]
)


def _git_server(provider: str = "gitlab", **spec: object) -> GitServer:
    return GitServer.model_validate(
        {
            "metadata": {"name": "git"},
            "spec": {"gitProvider": provider, "secretRef": {"name": "app"}, **spec},
        }
    )


def _pinged_address(provider: str, url: str, path: str) -> str:
    recorder_type = GerritRecorder if provider == "gerrit" else Recorder
    body = {"version": "1", "login": "ci", "username": "ci"}
    rec = recorder_type({("GET", path): [(200, body)]})

    vcs_client(_git_server(provider, url=url), lambda: _CREDENTIALS, transport=rec.transport).ping()

    return str(rec.requests[0].url)


@_over_self_hosted_urls
def test_the_clone_url_starts_with_the_url_of_the_gitserver(url: str) -> None:
    assert repository_url(_git_server(url=url), "/owner/app") == f"{url}/owner/app.git"


@_over_self_hosted_urls
@pytest.mark.parametrize(
    ("provider", "path"),
    [
        ("gitlab", "/api/v4/version"),
        ("github", "/api/v3/user"),
        ("gerrit", "/a/config/server/version"),
    ],
)
def test_a_self_hosted_api_is_under_the_url_of_the_gitserver(
    provider: str, path: str, url: str
) -> None:
    assert _pinged_address(provider, url, path) == f"{url}{path}"


@pytest.mark.parametrize(
    ("provider", "url", "address"),
    [
        ("github", "https://github.com", "https://api.github.com/user"),
        ("github", "https://GitHub.com", "https://api.github.com/user"),
        ("bitbucket", "https://bitbucket.org", "https://api.bitbucket.org/2.0/user"),
    ],
)
def test_a_cloud_api_has_its_own_address(provider: str, url: str, address: str) -> None:
    assert _pinged_address(provider, url, urlsplit(address).path) == address


@pytest.mark.parametrize("spec", [{}, {"url": ""}], ids=["absent", "empty"])
def test_the_clone_url_needs_the_url_of_the_gitserver(spec: dict[str, str]) -> None:
    with pytest.raises(ValueError, match=r"GitServer/git has no spec\.url.*3\.18 or later"):
        repository_url(_git_server(**spec), "/owner/app")


@pytest.mark.parametrize("api_url", [None, "https://api.example.com"], ids=["derived", "override"])
def test_a_client_needs_the_url_of_the_gitserver(api_url: str | None) -> None:
    with pytest.raises(ValueError, match=r"GitServer/git has no spec\.url"):
        vcs_client(_git_server(), lambda: pytest.fail("the secret was read"), api_url=api_url)
