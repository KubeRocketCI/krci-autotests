"""Portal REST client — the ONLY module that speaks the Portal REST API (`/rest/v1`).

The Portal authenticates the ServiceAccount token as a bearer and acts on the
cluster with it, so Kubernetes RBAC of that token decides every call.
"""

import logging
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict

from krci_testkit.auth import portal_token, portal_url
from krci_testkit.clients.protocol import http_client, path_segment
from krci_testkit.config import KrciConfig
from krci_testkit.errors import NotFound, Unavailable
from krci_testkit.platform import PortalRunStatus

log = logging.getLogger(__name__)

# Lowest contract version that serves every route this client calls.
REQUIRED_CONTRACT = "4.9.0"
# Lowest contract version whose start route fills the Git source.
START_CONTRACT = "4.12.0"


def contract_supports(version: str, required: str) -> bool:
    """Whether a Portal contract version serves a client written for `required`:
    the same major, and a minor and patch not below it."""
    have = tuple(int(part) for part in version.split("."))
    need = tuple(int(part) for part in required.split("."))
    return have[0] == need[0] and have >= need


class PortalError(Exception):
    """A non-2xx answer of the Portal REST API.

    reason is the contract's tag (`error.reason`), None when the answer has none:
    a 5xx answer carries only the status phrase."""

    def __init__(self, method: str, path: str, status: int, reason: str | None, message: str):
        super().__init__(f"{method} {path} -> {status} {reason or '-'}: {message}")
        self.status = status
        self.reason = reason


class PortalNotFound(PortalError, NotFound):
    """A 404 answer. Also a testkit NotFound, so the waits apply their not-found policy."""


class PortalUnavailable(PortalError, Unavailable):
    """A 502, 503 or 504 answer. Also a testkit Unavailable, so the waits retry it."""


_UNAVAILABLE = frozenset(
    {httpx.codes.BAD_GATEWAY, httpx.codes.SERVICE_UNAVAILABLE, httpx.codes.GATEWAY_TIMEOUT}
)


def _error_class(status: int) -> type[PortalError]:
    if status == httpx.codes.NOT_FOUND:
        return PortalNotFound
    if status in _UNAVAILABLE:
        return PortalUnavailable
    return PortalError


def _reason_and_message(resp: httpx.Response) -> tuple[str | None, str]:
    """The envelope's tag and text. A body that is not the envelope (a proxy page,
    the web server's own 404 for an unknown route) gives no tag and its raw text."""
    try:
        error = resp.json().get("error")
    except ValueError, AttributeError:
        error = None
    if isinstance(error, dict) and isinstance(error.get("message"), str):
        return error.get("reason"), error["message"]
    return None, resp.text or resp.reason_phrase


def _raise_for_error(resp: httpx.Response) -> None:
    if resp.is_success:
        return
    reason, message = _reason_and_message(resp)
    error_cls = _error_class(resp.status_code)
    raise error_cls(resp.request.method, resp.request.url.path, resp.status_code, reason, message)


class PortalBranch(BaseModel):
    """The Branch object of the Branch read route; the create route answers the same.

    Unknown fields are ignored: the contract adds response fields in minor versions."""

    model_config = ConfigDict(frozen=True)

    name: str
    project: str
    default: bool
    release: bool
    version: str | None
    buildPipeline: str | None
    reviewPipeline: str | None
    securityPipeline: str | None
    lastSuccessfulBuild: str | None
    status: str | None
    message: str | None
    available: bool
    stale: bool
    portalUrl: str | None


class PortalPipelineRun(BaseModel):
    """The PipelineRun fields the suite reads; the start routes and the basic read answer
    them and more. Unknown fields are kept: two runs are equal only when every field the
    Portal sent is equal."""

    model_config = ConfigDict(frozen=True, extra="allow")

    name: str
    namespace: str
    project: str | None
    branch: str | None
    type: str | None
    status: PortalRunStatus
    rerunOf: str | None


class PortalBranchWithRun(PortalBranch):
    """An item of the Branch find route. `lastBuildRun` is null for a Branch with no Build run."""

    lastBuildRun: PortalPipelineRun | None


class PortalBranchPage(BaseModel):
    """One page of the Branch find route, sorted by Project name."""

    model_config = ConfigDict(frozen=True)

    items: list[PortalBranchWithRun]
    nextCursor: str | None

    @property
    def projects(self) -> list[str]:
        return [item.project for item in self.items]

    @property
    def by_project(self) -> dict[str, PortalBranchWithRun]:
        return {item.project: item for item in self.items}


def _created_run(resp: httpx.Response) -> PortalPipelineRun:
    _raise_for_error(resp)
    body = _json_object(resp)
    if resp.status_code != httpx.codes.CREATED or body.get("kind") != "created":
        raise _unexpected_answer(
            resp,
            f"expected 201 with kind created, got status {resp.status_code}, "
            f"kind {body.get('kind')}",
        )
    return PortalPipelineRun.model_validate(body["pipelineRun"])


def _unexpected_answer(resp: httpx.Response, message: str) -> PortalError:
    return PortalError(resp.request.method, resp.request.url.path, resp.status_code, None, message)


def _json_object(resp: httpx.Response) -> dict[str, Any]:
    try:
        body = resp.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise _unexpected_answer(resp, f"the answer is not a JSON object: {resp.text[:200]}")
    return body


def _run_body(namespace: str, params: dict[str, str] | None) -> dict[str, object]:
    body: dict[str, object] = {"namespace": namespace}
    if params:
        body["params"] = params
    return body


class PortalClient:
    def __init__(
        self,
        portal_url: str,
        token: str,
        *,
        verify: bool | str,
        request_timeout: float,
        transport: httpx.BaseTransport | None = None,
    ):
        self._http = http_client(
            f"{portal_url.rstrip('/')}/rest/v1",
            {"Authorization": f"Bearer {token}"},
            verify=verify,
            transport=transport,
            request_timeout=request_timeout,
        )

    def create_branch(self, project: str, name: str, *, namespace: str) -> PortalBranch:
        """Create a Branch of a Project. The Portal answers at once; the Branch
        becomes available later."""
        log.info("creating branch %s of project %s through the portal", name, project)
        resp = self._http.post(
            f"/projects/{path_segment(project)}/branches",
            json={"name": name, "namespace": namespace},
        )
        _raise_for_error(resp)
        return PortalBranch.model_validate(resp.json())

    def get_branch(self, project: str, name: str, *, namespace: str) -> PortalBranch:
        """Read a Branch of a Project by its Git branch name."""
        resp = self._http.get(
            f"/projects/{path_segment(project)}/branches/{path_segment(name)}",
            params={"namespace": namespace},
        )
        _raise_for_error(resp)
        return PortalBranch.model_validate(resp.json())

    def find_branches(self, name: str, *, namespace: str) -> PortalBranchPage:
        """The Branches of every Project of the namespace with this Git branch name,
        sorted by Project name. One page: `nextCursor` is set when more follow."""
        resp = self._http.get("/branches", params={"name": name, "namespace": namespace})
        _raise_for_error(resp)
        return PortalBranchPage.model_validate(resp.json())

    def start_build(
        self,
        project: str,
        branch: str,
        *,
        namespace: str,
        params: dict[str, str] | None = None,
    ) -> PortalPipelineRun:
        """Start a Build run of a Branch, named by its Git branch name."""
        log.info("starting a build run of branch %s of project %s via the portal", branch, project)
        resp = self._http.post(
            f"/projects/{path_segment(project)}/branches/{path_segment(branch)}/builds",
            json=_run_body(namespace, params),
        )
        return _created_run(resp)

    def render_pipeline_run(
        self, pipeline: str, *, namespace: str, params: dict[str, str]
    ) -> dict[str, Any]:
        """The manifest the start route would create; nothing is created."""
        body = {**_run_body(namespace, params), "pipeline": pipeline, "dryRun": True}
        resp = self._http.post("/pipelineruns", json=body)
        _raise_for_error(resp)
        return _json_object(resp)["manifest"]

    def rerun(
        self, name: str, *, namespace: str, params: dict[str, str] | None = None
    ) -> PortalPipelineRun:
        """Run the Source run `name` again; `params` overlay its params by name."""
        log.info("rerunning pipelinerun %s through the portal", name)
        resp = self._http.post(
            f"/pipelineruns/{path_segment(name)}/reruns", json=_run_body(namespace, params)
        )
        return _created_run(resp)

    def get_pipeline_run(self, name: str, *, namespace: str) -> PortalPipelineRun:
        """Read a PipelineRun, live or archived, in the basic view."""
        resp = self._http.get(
            f"/pipelineruns/{path_segment(name)}", params={"namespace": namespace, "view": "basic"}
        )
        _raise_for_error(resp)
        return PortalPipelineRun.model_validate(resp.json())

    def stop_pipeline_run(self, name: str, *, namespace: str) -> None:
        """Ask for the PipelineRun to stop. A run that has ended or is gone is left as
        it is. Any other stop the Portal could not make is a PortalError: it answers
        200 and tells the failure in the body."""
        log.info("stopping pipelinerun %s through the portal", name)
        resp = self._http.patch(
            f"/pipelineruns/{path_segment(name)}", json={"namespace": namespace, "state": "stopped"}
        )
        _raise_for_error(resp)
        body = _json_object(resp)
        if body.get("result") == "failed" and body.get("reason") != "not_found":
            raise _unexpected_answer(resp, f"the run was not stopped: {body.get('reason')}")

    def contract_version(self) -> str:
        """The contract version (major.minor.patch) this Portal serves."""
        resp = self._http.get("/config")
        _raise_for_error(resp)
        version = resp.json().get("contractVersion")
        if not isinstance(version, str):
            raise PortalError(
                "GET", resp.request.url.path, resp.status_code, None, "no contractVersion"
            )
        return version


def portal_client(cfg: KrciConfig, *, request_timeout: float) -> PortalClient:
    """The Portal client of the configured target, authenticated with the portal token."""
    return PortalClient(
        portal_url(cfg),
        portal_token(cfg),
        verify=cfg.httpx_verify,
        request_timeout=request_timeout,
    )
