"""The clone URL the platform derives from a GitServer."""

import pytest

from krci_testkit.git_servers import repository_url, scp_form
from krci_testkit.models import GitServer


def _git_server(**spec: object) -> GitServer:
    return GitServer.model_validate(
        {
            "metadata": {"name": "git"},
            "spec": {"gitHost": "git.example.test", "httpsPort": 443, **spec},
        }
    )


@pytest.mark.parametrize(
    ("spec", "url"),
    [
        ({"secretRef": {"name": "app"}}, "https://git.example.test/owner/app.git"),
        (
            {"secretRef": {"name": "app"}, "httpsPort": 8443},
            "https://git.example.test:8443/owner/app.git",
        ),
        (
            {"nameSshKeySecret": "key", "gitProvider": "gitlab", "sshPort": 32222},
            "ssh://git@git.example.test:32222/owner/app",
        ),
        (
            {"nameSshKeySecret": "key", "gitProvider": "gitlab"},
            "ssh://git@git.example.test:22/owner/app",
        ),
        (
            {"nameSshKeySecret": "key", "gitProvider": "bitbucket", "gitHost": "bitbucket.org"},
            "ssh://git@ssh.bitbucket.org:22/owner/app",
        ),
    ],
)
def test_the_field_in_use_selects_the_transport(spec: dict[str, object], url: str) -> None:
    assert repository_url(_git_server(**spec), "/owner/app") == url


@pytest.mark.parametrize(
    ("url", "form"),
    [
        ("ssh://git@git.example.test:22/owner/app", "git@git.example.test:owner/app"),
        ("ssh://edp-ci@gerrit:30003/app", "edp-ci@gerrit:app"),
        ("ssh://git@git.example.test/owner/app", "git@git.example.test:owner/app"),
        ("git@git.example.test:owner/app", "git@git.example.test:owner/app"),
        (
            "https://git.example.test:8443/owner/app.git",
            "https://git.example.test:8443/owner/app.git",
        ),
    ],
)
def test_an_ssh_url_compares_in_its_scp_form(url: str, form: str) -> None:
    assert scp_form(url) == form
