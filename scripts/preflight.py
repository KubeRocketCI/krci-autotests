"""Pre-pytest environment verification.

Every check failing here would otherwise surface as a confusing mid-test error.
Run via `make preflight` locally and as the first step of any in-cluster runner.
"""

import sys
from functools import partial

import httpx

from krci_testkit.auth import portal_token_identity
from krci_testkit.clients import VCSProvider, vcs_client
from krci_testkit.clusters import Cluster
from krci_testkit.config import KrciConfig, load_config
from krci_testkit.git_servers import connected_git_server, git_credentials
from krci_testkit.models import CDPipeline, Codebase, PipelineRun, Stage, name_of
from krci_testkit.naming import repo_path
from krci_testkit.portal import REQUIRED_CONTRACT, contract_supports, portal_client
from krci_testkit.waits import reconciled


def repository_failures(client: VCSProvider, cfg: KrciConfig) -> list[str]:
    failures: list[str] = []
    for repo in filter(None, (cfg.create_repo, cfg.clone_repo, cfg.import_repo)):
        path = repo_path(cfg.git_group, repo)
        if not client.repo_exists(path):
            failures.append(f"repository {path} does not exist")
        elif repo == cfg.import_repo and not client.has_commits(path):
            failures.append(
                f"repository {path} has no commit: KRCI_IMPORT_REPO needs one, such as a README"
            )
        else:
            print(f"OK   repository: {path} exists")
    return failures


def main() -> int:
    failures: list[str] = []
    cfg = load_config()

    try:
        cluster = Cluster(cfg)
        cluster.ping()
    except Exception as exc:  # noqa: BLE001 - each failed check must be reported, not raised
        print(f"FAIL cluster: cannot reach API server ({exc})")
        return 1

    try:
        git_server = connected_git_server(cluster, cfg.git_server)
        print(
            f"OK   gitserver: {name_of(git_server)} "
            f"({git_server.spec.gitProvider.value}) connected [KRCI_GIT_SERVER]"
        )
        try:
            client = vcs_client(
                git_server,
                partial(git_credentials, cluster, git_server),
                api_url=cfg.git_api_url,
                verify=cfg.httpx_verify,
            )
            print(f"OK   vcs: API authenticated ({client.ping()})")
            failures.extend(repository_failures(client, cfg))
        except Exception as exc:  # noqa: BLE001
            failures.append(f"vcs API check failed: {exc}")
    except Exception as exc:  # noqa: BLE001
        failures.append(f"gitserver selection failed: {exc}")

    unreadable = cluster.unreadable_kinds([Codebase, CDPipeline, Stage, PipelineRun])
    if unreadable:
        failures.append("namespaced CR access failed:\n       " + "\n       ".join(unreadable))
    else:
        print(f"OK   rbac: test CR kinds readable in namespace '{cluster.namespace}'")

    # The portal checks gate the UI and Portal API tests alone. An API-only run leaves KRCI_PORTAL_*
    # unset, and reporting that as a failure would train the reader to ignore the
    # verdict — so an unset value is announced as a skip and the exit code stays clean.
    if cfg.portal_url is None:
        print("SKIP portal: KRCI_PORTAL_URL unset (UI and Portal API tests cannot run)")
    else:
        try:
            resp = httpx.get(
                cfg.portal_url, verify=cfg.httpx_verify, follow_redirects=True, timeout=30
            )
            resp.raise_for_status()
            print(f"OK   portal: {cfg.portal_url} -> {resp.status_code}")
        except Exception as exc:  # noqa: BLE001
            failures.append(f"portal check failed: {exc}")

    # The import seed fetches template tarballs from api.github.com. Anonymous
    # access is capped (~60/hour/IP) — enough for a few cases, not for a catalog
    # sweep — so unset is a skip with the consequence named, and a set token that
    # GitHub rejects must fail HERE, not as a mid-sweep 403 that reads like a
    # network fault.
    if cfg.github_token is None:
        print(
            "SKIP github token: KRCI_GITHUB_TOKEN unset "
            "(anonymous tarball fetches, ~60/hour — too few for import-matrix)"
        )
    else:
        try:
            resp = httpx.get(
                "https://api.github.com/rate_limit",
                headers={"Authorization": f"Bearer {cfg.github_token.get_secret_value()}"},
                timeout=30,
            )
            resp.raise_for_status()
            remaining = resp.json()["resources"]["core"]["remaining"]
            print(f"OK   github token: accepted ({remaining} API calls remaining)")
        except Exception as exc:  # noqa: BLE001
            failures.append(f"github token check failed: {exc}")

    if cfg.portal_token is None:
        print("SKIP portal token: KRCI_PORTAL_TOKEN unset (UI and Portal API tests cannot run)")
    else:
        try:
            # Reachability above says nothing about the token, and the token is what
            # every UI test logs in with — an expired one must fail HERE, not mid-suite.
            identity = portal_token_identity(cfg, cluster.api_server, verify=cluster.api_server_ca)
            print(f"OK   portal token: accepted as '{identity}'")
        except Exception as exc:  # noqa: BLE001
            failures.append(f"portal token check failed: {exc}")

    if cfg.portal_url is not None and cfg.portal_token is not None:
        try:
            version = portal_client(cfg, request_timeout=30).contract_version()
            if contract_supports(version, REQUIRED_CONTRACT):
                print(f"OK   portal api: contract {version}")
            else:
                failures.append(
                    f"portal api: contract {version} does not serve the Portal API tests "
                    f"(needs {REQUIRED_CONTRACT} or a later minor of its major)"
                )
        except Exception as exc:  # noqa: BLE001
            failures.append(f"portal api check failed: {exc}")

    if not cfg.portal_project:
        print(
            "SKIP portal project: KRCI_PORTAL_PROJECT unset "
            "(Portal scenarios that start runs cannot run)"
        )
    else:
        try:
            if reconciled(cluster.get(Codebase, cfg.portal_project)):
                print(f"OK   portal project: {cfg.portal_project} is available")
            else:
                failures.append(f"portal project: Codebase '{cfg.portal_project}' is not available")
        except Exception as exc:  # noqa: BLE001
            failures.append(f"portal project check failed: {exc}")

    if not cfg.portal_second_project:
        print(
            "SKIP portal second project: KRCI_PORTAL_SECOND_PROJECT unset "
            "(Portal scenarios that need two Projects cannot run)"
        )
    elif cfg.portal_second_project == cfg.portal_project:
        failures.append(
            "portal second project: KRCI_PORTAL_SECOND_PROJECT equals KRCI_PORTAL_PROJECT"
        )
    else:
        try:
            if reconciled(cluster.get(Codebase, cfg.portal_second_project)):
                print(f"OK   portal second project: {cfg.portal_second_project} is available")
            else:
                failures.append(
                    f"portal second project: Codebase '{cfg.portal_second_project}' "
                    "is not available"
                )
        except Exception as exc:  # noqa: BLE001
            failures.append(f"portal second project check failed: {exc}")

    for failure in failures:
        print(f"FAIL {failure}")
    print("preflight:", "FAILED" if failures else "OK")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
