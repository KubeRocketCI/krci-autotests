"""Unit tests for the Portal REST client (mock transport, no network)."""

import json

import pytest
from pydantic import SecretStr

from krci_testkit.config import KrciConfig
from krci_testkit.errors import NotFound, Unavailable
from krci_testkit.platform import PortalErrorReason
from krci_testkit.portal import PortalClient, PortalError, contract_supports, portal_client
from tests.unit.vcs_mock import Recorder, raw_transport

_PORTAL = "https://portal.test"


def _branch(name: str, *, available: bool = False) -> dict:
    return {
        "name": name,
        "project": "app",
        "default": False,
        "release": False,
        "version": None,
        "buildPipeline": "gitlab-helm-dep-build-default",
        "reviewPipeline": "gitlab-helm-dep-review",
        "securityPipeline": None,
        "lastSuccessfulBuild": None,
        "status": "created" if available else None,
        "message": None,
        "available": available,
        "stale": False,
        "portalUrl": None,
    }


def _client(recorder: Recorder) -> PortalClient:
    return PortalClient(
        _PORTAL, "tok", verify=False, request_timeout=5, transport=recorder.transport
    )


def test_create_branch_posts_the_name_and_namespace_with_the_bearer_token() -> None:
    recorder = Recorder({("POST", "/rest/v1/projects/app/branches"): [(201, _branch("feature/x"))]})
    branch = _client(recorder).create_branch("app", "feature/x", namespace="krci")

    request = recorder.requests[0]
    assert request.headers["Authorization"] == "Bearer tok"
    assert json.loads(request.content) == {"name": "feature/x", "namespace": "krci"}
    assert branch.name == "feature/x"
    assert branch.available is False


def test_an_error_answer_raises_with_its_status_and_reason_tag() -> None:
    envelope = {
        "error": {
            "code": "CONFLICT",
            "reason": "branch_exists",
            "message": "Branch feature/x already exists in project app",
        }
    }
    recorder = Recorder({("POST", "/rest/v1/projects/app/branches"): [(409, envelope)]})

    with pytest.raises(PortalError) as raised:
        _client(recorder).create_branch("app", "feature/x", namespace="krci")

    assert raised.value.status == 409
    assert raised.value.reason == PortalErrorReason.BRANCH_EXISTS
    assert "already exists" in str(raised.value)


def test_read_branch_sends_each_slash_of_the_name_as_one_path_segment() -> None:
    """The route takes the Git branch name as one path segment: a raw slash
    would address another route."""
    recorder = Recorder(
        {("GET", "/rest/v1/projects/app/branches/release/0.4.3"): [(200, _branch("release/0.4.3"))]}
    )
    branch = _client(recorder).get_branch("app", "release/0.4.3", namespace="krci")

    request = recorder.requests[0]
    assert request.url.raw_path == b"/rest/v1/projects/app/branches/release%2F0.4.3?namespace=krci"
    assert branch.name == "release/0.4.3"


def test_an_unknown_branch_is_not_found() -> None:
    envelope = {"error": {"code": "NOT_FOUND", "reason": "branch_not_found", "message": "gone"}}
    recorder = Recorder({("GET", "/rest/v1/projects/app/branches/x"): [(404, envelope)]})

    with pytest.raises(NotFound):
        _client(recorder).get_branch("app", "x", namespace="krci")


def test_an_error_page_without_an_envelope_keeps_the_status_and_body() -> None:
    """A proxy in front of the Portal answers with its own page, not the envelope."""
    path = "/rest/v1/projects/app/branches/x"
    client = PortalClient(
        _PORTAL,
        "tok",
        verify=False,
        request_timeout=5,
        transport=raw_transport(b"<html>Bad Gateway</html>", expect_path=path, status=502),
    )

    with pytest.raises(PortalError, match="502 -: <html>Bad Gateway</html>") as raised:
        client.get_branch("app", "x", namespace="krci")

    assert raised.value.reason is None


def test_a_404_of_an_unknown_route_is_not_found() -> None:
    """The web server answers an unregistered route with its own body: `error`
    is a string there, not the envelope object."""
    body = {"statusCode": 404, "error": "Not Found", "message": "Route GET:/x not found"}
    recorder = Recorder({("GET", "/rest/v1/config"): [(404, body)]})

    with pytest.raises(NotFound, match="Route GET:/x not found"):
        _client(recorder).contract_version()


@pytest.mark.parametrize("status", [502, 503, 504])
def test_a_gateway_or_unavailable_answer_is_retryable(status: int) -> None:
    envelope = {"error": {"code": "SERVICE_UNAVAILABLE", "message": "Service Unavailable"}}
    recorder = Recorder({("GET", "/rest/v1/projects/app/branches/x"): [(status, envelope)]})

    with pytest.raises(Unavailable):
        _client(recorder).get_branch("app", "x", namespace="krci")


def test_an_internal_error_is_not_retryable() -> None:
    envelope = {"error": {"code": "INTERNAL_SERVER_ERROR", "message": "Internal Server Error"}}
    recorder = Recorder({("GET", "/rest/v1/projects/app/branches/x"): [(500, envelope)]})

    with pytest.raises(PortalError) as raised:
        _client(recorder).get_branch("app", "x", namespace="krci")

    assert not isinstance(raised.value, Unavailable)


def test_contract_version_is_read_from_the_portal_config() -> None:
    config = {
        "clusterName": "kind",
        "defaultNamespace": "krci",
        "sonarWebUrl": "",
        "dependencyTrackWebUrl": "",
        "contractVersion": "3.1.0",
    }
    recorder = Recorder({("GET", "/rest/v1/config"): [(200, config)]})

    assert _client(recorder).contract_version() == "3.1.0"


def test_a_config_without_a_contract_version_is_named() -> None:
    config = {"clusterName": "kind", "defaultNamespace": "krci"}
    recorder = Recorder({("GET", "/rest/v1/config"): [(200, config)]})

    with pytest.raises(PortalError, match="no contractVersion"):
        _client(recorder).contract_version()


@pytest.mark.parametrize(
    ("version", "supported"),
    [
        ("3.1.0", True),
        ("3.4.2", True),
        ("3.0.9", False),
        ("2.9.0", False),
        ("4.0.0", False),
    ],
)
def test_a_contract_serves_the_suite_within_its_major_from_the_required_minor(
    version: str, supported: bool
) -> None:
    """A minor version only adds; a new major can remove or change a route."""
    assert contract_supports(version, "3.1.0") is supported


@pytest.mark.parametrize(
    ("portal_url", "token", "missing"),
    [(None, "tok", "KRCI_PORTAL_URL"), ("https://portal.test", None, "KRCI_PORTAL_TOKEN")],
)
def test_a_client_from_config_names_the_missing_portal_setting(
    portal_url: str | None, token: str | None, missing: str
) -> None:
    cfg = KrciConfig(
        portal_url=portal_url,
        portal_token=SecretStr(token) if token else None,
        git_server="gitlab",
        git_group="grp",
        namespace="krci",
    )
    with pytest.raises(ValueError, match=f"{missing} is required to run UI and Portal API tests"):
        portal_client(cfg, request_timeout=5)
