"""Unit tests for the Portal REST client (mock transport, no network)."""

import json

import pytest
from pydantic import SecretStr

from krci_testkit.config import KrciConfig
from krci_testkit.errors import NotFound, Unavailable
from krci_testkit.platform import PortalErrorReason, PortalRunStatus
from krci_testkit.portal import (
    REQUIRED_CONTRACT,
    PortalClient,
    PortalError,
    contract_supports,
    portal_client,
)
from tests.unit.vcs_mock import Recorder, raw_transport

_PORTAL = "https://portal.test"


def _branch(name: str, *, available: bool = False, project: str = "app") -> dict:
    return {
        "name": name,
        "project": project,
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


def _run(name: str, *, status: str = "Pending", rerun_of: str | None = None) -> dict:
    return {
        "name": name,
        "namespace": "krci",
        "project": "app",
        "branch": "feature/x",
        "type": "build",
        "status": status,
        "rerunOf": rerun_of,
        "startTime": None,
        "completionTime": None,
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


def _found(*items: dict, next_cursor: str | None = None) -> dict:
    return {"items": list(items), "nextCursor": next_cursor, "archive": "ready"}


def test_find_branches_reads_the_branches_with_one_git_name_and_their_last_build_run() -> None:
    items = [
        {**_branch("feature/x", project="app-a"), "lastBuildRun": _run("b-1", status="Succeeded")},
        {**_branch("feature/x", project="app-b"), "lastBuildRun": None},
    ]
    recorder = Recorder({("GET", "/rest/v1/branches"): [(200, _found(*items))]})

    page = _client(recorder).find_branches("feature/x", namespace="krci")

    request = recorder.requests[0]
    assert request.url.params["name"] == "feature/x"
    assert request.url.params["namespace"] == "krci"
    assert request.headers["Authorization"] == "Bearer tok"
    assert page.projects == ["app-a", "app-b"]
    built, unbuilt = page.items
    assert built.name == "feature/x"
    assert built.lastBuildRun is not None
    assert built.lastBuildRun.name == "b-1"
    assert built.lastBuildRun.status == PortalRunStatus.SUCCEEDED
    assert unbuilt.lastBuildRun is None
    assert page.nextCursor is None


def test_the_items_of_a_page_are_addressed_by_their_project() -> None:
    items = [
        {**_branch("feature/x", project="app-a"), "lastBuildRun": None},
        {**_branch("feature/x", project="app-b"), "lastBuildRun": None},
    ]
    recorder = Recorder({("GET", "/rest/v1/branches"): [(200, _found(*items))]})

    page = _client(recorder).find_branches("feature/x", namespace="krci")

    assert list(page.by_project) == ["app-a", "app-b"]
    assert page.by_project["app-b"].project == "app-b"


def test_find_branches_without_a_right_of_the_caller_carries_the_status_and_reason() -> None:
    envelope = {
        "error": {
            "code": "FORBIDDEN",
            "reason": "permission_denied",
            "message": "No permission to list Branches in namespace krci",
        }
    }
    recorder = Recorder({("GET", "/rest/v1/branches"): [(403, envelope)]})

    with pytest.raises(PortalError) as raised:
        _client(recorder).find_branches("feature/x", namespace="krci")

    assert raised.value.status == 403
    assert raised.value.reason == "permission_denied"


def test_a_run_of_the_list_equals_the_basic_read_only_when_every_field_is_equal() -> None:
    """The model declares the fields the suite reads; the comparison covers every field
    the Portal sent."""
    basic = {**_run("b-1", status="Failed"), "commitSha": "a" * 40, "message": "failed"}
    listed = {**_branch("feature/x"), "lastBuildRun": basic}
    other = {**_branch("feature/x"), "lastBuildRun": {**basic, "commitSha": "b" * 40}}
    recorder = Recorder(
        {
            ("GET", "/rest/v1/branches"): [(200, _found(listed)), (200, _found(other))],
            ("GET", "/rest/v1/pipelineruns/b-1"): [(200, basic)],
        }
    )
    client = _client(recorder)
    read = client.get_pipeline_run("b-1", namespace="krci")

    assert client.find_branches("feature/x", namespace="krci").items[0].lastBuildRun == read
    assert client.find_branches("feature/x", namespace="krci").items[0].lastBuildRun != read


def test_start_build_posts_to_the_branch_builds_route_and_returns_the_new_run() -> None:
    path = "/rest/v1/projects/app/branches/feature/x/builds"
    recorder = Recorder({("POST", path): [(201, {"kind": "created", "pipelineRun": _run("b-1")})]})

    run = _client(recorder).start_build("app", "feature/x", namespace="krci")

    request = recorder.requests[0]
    assert request.url.raw_path == b"/rest/v1/projects/app/branches/feature%2Fx/builds"
    assert json.loads(request.content) == {"namespace": "krci"}
    assert (run.name, run.status, run.rerunOf) == ("b-1", PortalRunStatus.PENDING, None)


def test_start_build_sends_the_given_params() -> None:
    path = "/rest/v1/projects/app/branches/main/builds"
    recorder = Recorder({("POST", path): [(201, {"kind": "created", "pipelineRun": _run("b-1")})]})

    _client(recorder).start_build("app", "main", namespace="krci", params={"A": "1"})

    assert json.loads(recorder.requests[0].content) == {"namespace": "krci", "params": {"A": "1"}}


def test_rerun_posts_the_params_to_the_source_run_and_reads_rerun_of() -> None:
    path = "/rest/v1/pipelineruns/b-1/reruns"
    created = {"kind": "created", "pipelineRun": _run("r-b-1-x1y2", rerun_of="b-1")}
    recorder = Recorder({("POST", path): [(201, created)]})

    run = _client(recorder).rerun("b-1", namespace="krci", params={"COMMIT_MESSAGE": "again"})

    assert json.loads(recorder.requests[0].content) == {
        "namespace": "krci",
        "params": {"COMMIT_MESSAGE": "again"},
    }
    assert (run.name, run.rerunOf) == ("r-b-1-x1y2", "b-1")


@pytest.mark.parametrize(
    ("status", "kind"), [(200, "created"), (201, "dryRun")], ids=["status-200", "kind-dry-run"]
)
def test_a_start_that_is_not_a_201_created_is_a_contract_violation(status: int, kind: str) -> None:
    recorder = Recorder(
        {("POST", "/rest/v1/pipelineruns/b-1/reruns"): [(status, {"kind": kind, "manifest": {}})]}
    )

    with pytest.raises(PortalError, match="expected 201 with kind created"):
        _client(recorder).rerun("b-1", namespace="krci")


def test_a_contract_violation_names_the_status_and_the_kind() -> None:
    answer = {"kind": "created", "pipelineRun": _run("b-1")}
    recorder = Recorder({("POST", "/rest/v1/pipelineruns/b-1/reruns"): [(200, answer)]})

    with pytest.raises(PortalError, match="status 200, kind created"):
        _client(recorder).rerun("b-1", namespace="krci")


def test_a_start_answer_that_is_not_json_is_a_portal_error() -> None:
    client = PortalClient(
        _PORTAL,
        "tok",
        verify=False,
        request_timeout=5,
        transport=raw_transport(b"<html>OK</html>", expect_path="/rest/v1/pipelineruns/b-1/reruns"),
    )

    with pytest.raises(PortalError, match="not a JSON object"):
        client.rerun("b-1", namespace="krci")


def test_the_required_contract_serves_the_branch_find_route_and_the_basic_run_view() -> None:
    """The `view` query of the run read comes with 4.8.0, the Branch find route with 4.9.0."""
    assert contract_supports("4.9.0", REQUIRED_CONTRACT)
    assert not contract_supports("4.8.0", REQUIRED_CONTRACT)


def test_a_refused_rerun_carries_the_reason_tag_and_the_run_it_names() -> None:
    envelope = {
        "error": {
            "code": "CONFLICT",
            "reason": "rerun_superseded",
            "message": "A newer Build run of this Branch exists: the PipelineRun b-2",
        }
    }
    recorder = Recorder({("POST", "/rest/v1/pipelineruns/b-1/reruns"): [(409, envelope)]})

    with pytest.raises(PortalError) as raised:
        _client(recorder).rerun("b-1", namespace="krci")

    assert raised.value.status == 409
    assert raised.value.reason == PortalErrorReason.RERUN_SUPERSEDED
    assert "b-2" in str(raised.value)


def test_get_pipeline_run_reads_the_basic_view() -> None:
    answer = _run("b-1", status="Failed")
    recorder = Recorder({("GET", "/rest/v1/pipelineruns/b-1"): [(200, answer)]})

    run = _client(recorder).get_pipeline_run("b-1", namespace="krci")

    assert recorder.requests[0].url.params["view"] == "basic"
    assert recorder.requests[0].url.params["namespace"] == "krci"
    assert run.status == PortalRunStatus.FAILED
    assert run.status.in_progress is False


@pytest.mark.parametrize(
    ("status", "in_progress"),
    [
        (PortalRunStatus.PENDING, True),
        (PortalRunStatus.RUNNING, True),
        (PortalRunStatus.CANCELLING, True),
        (PortalRunStatus.SUCCEEDED, False),
        (PortalRunStatus.FAILED, False),
        (PortalRunStatus.TIMEOUT, False),
        (PortalRunStatus.CANCELLED, False),
        (PortalRunStatus.UNKNOWN, False),
    ],
)
def test_a_run_status_says_whether_the_run_is_in_progress(
    status: PortalRunStatus, in_progress: bool
) -> None:
    """The contract: Pending, Running and Cancelling mean in progress; the other
    values are end statuses."""
    assert status.in_progress is in_progress


def test_stop_pipeline_run_patches_the_stopped_state() -> None:
    answer = {"namespace": "krci", "name": "b-1", "result": "stopping"}
    recorder = Recorder({("PATCH", "/rest/v1/pipelineruns/b-1"): [(200, answer)]})

    _client(recorder).stop_pipeline_run("b-1", namespace="krci")

    assert json.loads(recorder.requests[0].content) == {"namespace": "krci", "state": "stopped"}


def test_a_stop_the_portal_could_not_make_is_a_portal_error() -> None:
    """The Portal answers 200 and tells the failure in the body."""
    answer = {"namespace": "krci", "name": "b-1", "result": "failed", "reason": "forbidden"}
    recorder = Recorder({("PATCH", "/rest/v1/pipelineruns/b-1"): [(200, answer)]})

    with pytest.raises(PortalError, match="not stopped: forbidden"):
        _client(recorder).stop_pipeline_run("b-1", namespace="krci")


@pytest.mark.parametrize(
    "answer",
    [
        {"result": "skipped", "reason": "already_done"},
        {"result": "failed", "reason": "not_found"},
    ],
    ids=["already-done", "gone"],
)
def test_a_run_that_needs_no_stop_is_left_as_it_is(answer: dict[str, str]) -> None:
    body = {"namespace": "krci", "name": "b-1", **answer}
    recorder = Recorder({("PATCH", "/rest/v1/pipelineruns/b-1"): [(200, body)]})

    _client(recorder).stop_pipeline_run("b-1", namespace="krci")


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


def test_render_pipeline_run_asks_for_a_dry_run_and_returns_the_manifest() -> None:
    path = "/rest/v1/pipelineruns"
    answer = {"kind": "dryRun", "manifest": {"kind": "PipelineRun"}}
    recorder = Recorder({("POST", path): [(201, answer)]})

    manifest = _client(recorder).render_pipeline_run("build", namespace="krci", params={"A": "1"})

    assert manifest == {"kind": "PipelineRun"}
    assert json.loads(recorder.requests[0].content)["dryRun"] is True


def test_a_refused_start_carries_the_reason() -> None:
    refusal = {"error": {"reason": "invalid_input", "message": "no Project"}}
    recorder = Recorder({("POST", "/rest/v1/pipelineruns"): [(400, refusal)]})

    with pytest.raises(PortalError) as refused:
        _client(recorder).render_pipeline_run("build", namespace="krci", params={})

    assert refused.value.reason == "invalid_input"
