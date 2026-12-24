"""Unit tests for the teardown of the runs a scenario started through the Portal
(mock transport, no cluster)."""

from types import SimpleNamespace
from typing import cast

import pytest

from krci_testkit.clusters import Cluster
from krci_testkit.portal import PortalClient
from krci_testkit.waits import Timeouts
from tests.unit.vcs_mock import Recorder
from tests.utils.portal_utils import PortalRuns, git_secret_in, params_in

_RUN = "/rest/v1/pipelineruns"


def _run(name: str, status: str) -> dict:
    return {
        "name": name,
        "namespace": "krci",
        "project": "app",
        "branch": "main",
        "type": "build",
        "status": status,
        "rerunOf": None,
    }


def _stopped(name: str) -> dict:
    return {"namespace": "krci", "name": name, "result": "stopping"}


def _runs(recorder: Recorder, *started: str) -> PortalRuns:
    portal = PortalClient(
        "https://portal.test", "tok", verify=False, request_timeout=5, transport=recorder.transport
    )
    runs = PortalRuns(portal, cast(Cluster, SimpleNamespace(namespace="krci")), Timeouts())
    for name in started:
        created = {"kind": "created", "pipelineRun": _run(name, "Pending")}
        recorder.responses[("POST", f"{_RUN}/{name}/reruns")] = [(201, created)]
        runs.rerun(name)
    recorder.requests.clear()
    return runs


def _stop_targets(recorder: Recorder) -> list[str]:
    return [r.url.path for r in recorder.requests if r.method == "PATCH"]


def test_only_the_started_runs_that_have_not_ended_are_stopped() -> None:
    recorder = Recorder({})
    runs = _runs(recorder, "a", "b", "c")
    recorder.responses.update(
        {
            ("GET", f"{_RUN}/a"): [(200, _run("a", "Running"))],
            ("GET", f"{_RUN}/b"): [(200, _run("b", "Succeeded"))],
            ("GET", f"{_RUN}/c"): [(200, _run("c", "Pending"))],
            ("PATCH", f"{_RUN}/a"): [(200, _stopped("a"))],
            ("PATCH", f"{_RUN}/c"): [(200, _stopped("c"))],
        }
    )

    runs.stop_in_progress()

    assert _stop_targets(recorder) == [f"{_RUN}/a", f"{_RUN}/c"]


def test_a_failed_read_does_not_leave_the_later_runs_running() -> None:
    """A teardown that gives up at the first error leaves the other runs building."""
    recorder = Recorder({})
    runs = _runs(recorder, "a", "b")
    unavailable = {"error": {"code": "SERVICE_UNAVAILABLE", "message": "down"}}
    recorder.responses.update(
        {
            ("GET", f"{_RUN}/a"): [(503, unavailable)],
            ("GET", f"{_RUN}/b"): [(200, _run("b", "Running"))],
            ("PATCH", f"{_RUN}/b"): [(200, _stopped("b"))],
        }
    )

    with pytest.raises(ExceptionGroup, match="left in progress") as raised:
        runs.stop_in_progress()

    assert _stop_targets(recorder) == [f"{_RUN}/b"]
    assert len(raised.value.exceptions) == 1


def test_a_run_that_the_portal_no_longer_knows_is_skipped() -> None:
    recorder = Recorder({})
    runs = _runs(recorder, "a")
    gone = {"error": {"code": "NOT_FOUND", "reason": "pipelinerun_not_found", "message": "gone"}}
    recorder.responses[("GET", f"{_RUN}/a")] = [(404, gone)]

    runs.stop_in_progress()

    assert _stop_targets(recorder) == []


def test_the_params_and_git_secret_of_a_rendered_run_are_read_from_its_manifest() -> None:
    manifest = {
        "spec": {
            "params": [{"name": "git-source-url", "value": "git@host:app"}],
            "workspaces": [{"name": "git-creds", "secret": {"secretName": "ci-git"}}],
        }
    }

    assert params_in(manifest) == {"git-source-url": "git@host:app"}
    assert git_secret_in(manifest) == "ci-git"


def test_the_result_and_git_secret_of_a_run_are_read_from_the_cluster() -> None:
    manifest = {
        "apiVersion": "tekton.dev/v1",
        "kind": "PipelineRun",
        "metadata": {"name": "s"},
        "spec": {
            "workspaces": [
                {"name": "shared-workspace", "emptyDir": {}},
                {"name": "git-creds", "secret": {"secretName": "ci-git"}},
            ]
        },
        "status": {"results": [{"name": "VCS_TAG", "value": "main-1"}]},
    }
    cluster = SimpleNamespace(
        namespace="krci",
        get=lambda model, name: model.model_validate(manifest),
        get_raw=lambda model, name: manifest,
    )
    runs = PortalRuns(cast(PortalClient, None), cast(Cluster, cluster), Timeouts())

    assert runs.result_of("s", "VCS_TAG") == "main-1"
    assert runs.git_secret_of("s") == "ci-git"
