"""Portal REST client — the ONLY module that speaks the Portal REST API (`/rest/v1`).

The Portal authenticates the ServiceAccount token as a bearer and acts on the
cluster with it, so Kubernetes RBAC of that token decides every call.
"""

import logging

import httpx
from pydantic import BaseModel, ConfigDict

from krci_testkit.auth import portal_token, portal_url
from krci_testkit.clients.protocol import http_client, path_segment
from krci_testkit.config import KrciConfig
from krci_testkit.errors import NotFound, Unavailable

log = logging.getLogger(__name__)

# Lowest contract version that serves every route this client calls.
REQUIRED_CONTRACT = "3.1.0"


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
