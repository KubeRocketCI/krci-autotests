"""The clone URL the platform derives from a GitServer."""

import pytest

from krci_testkit.git_servers import repository_url
from krci_testkit.models import GitServer


def _git_server(**spec: object) -> GitServer:
    return GitServer.model_validate(
        {
            "metadata": {"name": "git"},
            "spec": {
                "gitHost": "git.example.test",
                "httpsPort": 443,
                "secretRef": {"name": "app"},
                **spec,
            },
        }
    )


@pytest.mark.parametrize(
    ("spec", "url"),
    [
        ({}, "https://git.example.test/owner/app.git"),
        ({"httpsPort": 8443}, "https://git.example.test:8443/owner/app.git"),
        ({"httpsPort": 0}, "https://git.example.test/owner/app.git"),
    ],
    ids=["default-port", "own-port", "unset-port"],
)
def test_the_clone_url_is_https(spec: dict[str, object], url: str) -> None:
    assert repository_url(_git_server(**spec), "/owner/app") == url
