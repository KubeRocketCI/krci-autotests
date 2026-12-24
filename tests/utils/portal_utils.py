"""Branch and run flows through the Portal REST API.

The Portal names a Branch by its Project and Git branch name; the CodebaseBranch
resource behind it has a generated name. Deletion goes through the cluster: the
Portal API has no Branch delete route.
"""

import logging
from typing import Any

from krci_testkit import labels
from krci_testkit.clusters import Cluster
from krci_testkit.errors import NotFound, Unavailable
from krci_testkit.models import CodebaseBranch, PipelineRun, name_of
from krci_testkit.platform import RunWorkspace
from krci_testkit.portal import (
    PortalBranch,
    PortalBranchPage,
    PortalClient,
    PortalError,
    PortalPipelineRun,
)
from krci_testkit.waits import Timeouts, wait_for, wait_gone

log = logging.getLogger(__name__)


def params_in(manifest: dict[str, Any]) -> dict[str, Any]:
    """The params of a PipelineRun manifest."""
    return {param["name"]: param.get("value") for param in manifest["spec"].get("params", [])}


def git_secret_in(manifest: dict[str, Any]) -> str:
    """The Secret a PipelineRun manifest binds to the Git credentials workspace."""
    workspaces = manifest["spec"]["workspaces"]
    bound = next(w for w in workspaces if w["name"] == RunWorkspace.GIT_CREDENTIALS)
    return bound["secret"]["secretName"]


class PortalBranches:
    def __init__(self, portal: PortalClient, cluster: Cluster, timeouts: Timeouts):
        self.portal = portal
        self.cluster = cluster
        self.timeouts = timeouts

    def create(self, project: str, name: str) -> PortalBranch:
        return self.portal.create_branch(project, name, namespace=self.cluster.namespace)

    def wait_available(self, project: str, name: str) -> PortalBranch:
        return wait_for(
            lambda: self.portal.get_branch(project, name, namespace=self.cluster.namespace),
            lambda branch: branch.available,
            timeout=self.timeouts.codebase_ready,
            interval=self.timeouts.poll_interval,
            describe=f"branch {name} of project {project} available in the portal",
            not_found="fail",
        )

    def find(self, name: str) -> PortalBranchPage:
        return self.portal.find_branches(name, namespace=self.cluster.namespace)

    def branch_resources(self, project: str, name: str) -> list[CodebaseBranch]:
        """Every CodebaseBranch of the Project with this Git branch name."""
        return [
            branch
            for branch in self.cluster.list(CodebaseBranch, labels={labels.CODEBASE: project})
            if branch.spec.branchName == name
        ]

    def delete(self, project: str, name: str) -> None:
        """Delete every CodebaseBranch of the Project with this Git branch name;
        a no-op when there is none."""
        for branch in self.branch_resources(project, name):
            log.info("deleting codebasebranch %s", name_of(branch))
            self.cluster.delete(CodebaseBranch, name_of(branch))

    def wait_deleted(self, project: str, name: str) -> None:
        """Assert the platform's deletion path: every CodebaseBranch of the Project
        with this Git branch name goes away."""
        for cr_name in [name_of(branch) for branch in self.branch_resources(project, name)]:
            wait_gone(
                lambda cr_name=cr_name: self.cluster.get_raw(CodebaseBranch, cr_name),
                timeout=self.timeouts.codebase_delete,
                interval=self.timeouts.poll_interval,
                describe=f"codebasebranch {cr_name} deleted",
            )


class PortalRuns:
    """PipelineRuns started through the Portal API. `stop_in_progress` is the
    teardown: it stops every run this object started that has not ended."""

    def __init__(self, portal: PortalClient, cluster: Cluster, timeouts: Timeouts):
        self.portal = portal
        self.cluster = cluster
        self.timeouts = timeouts
        self._started: list[str] = []

    def start_build(self, project: str, branch: str) -> PortalPipelineRun:
        run = self.portal.start_build(project, branch, namespace=self.cluster.namespace)
        self._started.append(run.name)
        return run

    def rerun(self, source: str, params: dict[str, str] | None = None) -> PortalPipelineRun:
        run = self.portal.rerun(source, namespace=self.cluster.namespace, params=params)
        self._started.append(run.name)
        return run

    def read(self, name: str) -> PortalPipelineRun:
        return self.portal.get_pipeline_run(name, namespace=self.cluster.namespace)

    def params_of(self, name: str) -> dict[str, Any]:
        """The params of a run on the cluster. The Portal object carries none, and Tekton
        Results can remove a run from the cluster after it ends."""
        spec = self.cluster.get(PipelineRun, name).spec
        return {param.name: param.value.root for param in (spec.params if spec else None) or []}

    def result_of(self, name: str, result: str) -> str:
        """A result of an ended run on the cluster."""
        status = self.cluster.get(PipelineRun, name).status
        results = {r.name: r.value.root for r in (status.results if status else None) or []}
        return results[result]

    def git_secret_of(self, name: str) -> str:
        """The Secret bound to the run's Git credentials workspace."""
        return git_secret_in(self.cluster.get_raw(PipelineRun, name))

    def wait_ended(self, name: str) -> PortalPipelineRun:
        return wait_for(
            lambda: self.read(name),
            lambda run: not run.status.in_progress,
            timeout=self.timeouts.build_success,
            interval=self.timeouts.poll_interval,
            describe=f"pipelinerun {name} ended",
        )

    def stop_in_progress(self) -> None:
        """Every run is tried; the errors are raised together after the last one."""
        errors: list[Exception] = []
        for name in self._started:
            try:
                self._stop_if_in_progress(name)
            except NotFound:
                continue
            except (PortalError, Unavailable) as exc:
                errors.append(exc)
        if errors:
            raise ExceptionGroup("runs left in progress", errors)

    def _stop_if_in_progress(self, name: str) -> None:
        if self.read(name).status.in_progress:
            log.info("stopping pipelinerun %s", name)
            self.portal.stop_pipeline_run(name, namespace=self.cluster.namespace)
