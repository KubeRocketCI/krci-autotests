"""Identity of the GitServer under test.

A cluster may host several GitServer CRs (one per provider). This module carries
WHO the suite talks to — nothing that provisions it: selection is always explicit
by CR name, so a multi-provider cluster can never silently test an arbitrary
provider. A disconnected server is a platform state tests must observe, not one
they repair.
"""

import re

from krci_testkit.clients import credential_secrets
from krci_testkit.clusters import Cluster
from krci_testkit.errors import NotFound
from krci_testkit.models import GitProvider, GitServer

_SSH_URL = re.compile(r"^ssh://([^/@]+@[^/:]+)(?::\d+)?/")


def connected_git_server(cluster: Cluster, name: str) -> GitServer:
    """The GitServer under test — the suite's ONE provider-selection point.

    name comes from KRCI_GIT_SERVER (required) and picks the GitServer by CR name.
    Raises NotFound when the server exists but reports a status error (the message
    carries it) or reports itself disconnected."""
    git_server = cluster.get(GitServer, name)
    status = git_server.status
    if status and status.error:
        raise NotFound(f"GitServer/{name} has a status error: {status.error}")
    if not (status and status.connected):
        raise NotFound(f"GitServer/{name} exists but is not connected")
    return git_server


def repository_url(git_server: GitServer, git_url_path: str) -> str:
    """The clone URL the platform derives for a repository: HTTPS with secretRef,
    SSH with nameSshKeySecret."""
    spec = git_server.spec
    path = git_url_path.strip("/")
    if spec.secretRef:
        port = "" if spec.httpsPort == 443 else f":{spec.httpsPort}"
        return f"https://{spec.gitHost}{port}/{path}.git"
    host = spec.gitHost
    if spec.gitProvider == GitProvider.bitbucket and host.lower() == "bitbucket.org":
        host = "ssh.bitbucket.org"
    return f"ssh://{spec.gitUser}@{host}:{spec.sshPort or 22}/{path}"


def scp_form(clone_url: str) -> str:
    """`ssh://user@host:port/path` as `user@host:path`; another URL as it is. A run can
    carry an SSH clone URL in either form, so compare them in this one."""
    return _SSH_URL.sub(r"\1:", clone_url)


def git_credentials(cluster: Cluster, git_server: GitServer) -> dict[str, str]:
    """Every credential the provider's client needs, merged in read order.

    WHICH secrets those are is the clients package's knowledge, because it owns
    provider dispatch; reading them is the cluster's. Most providers name their
    only secret on the GitServer itself and this reads exactly that one. Not
    cached: each call reads the cluster."""
    credentials: dict[str, str] = {}
    for secret in credential_secrets(git_server):
        credentials |= cluster.get_secret(secret)
    return credentials
