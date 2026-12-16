"""Branch flows through the Portal REST API.

The Portal names a Branch by its Project and Git branch name; the CodebaseBranch
resource behind it has a generated name. Deletion goes through the cluster: the
Portal API has no Branch delete route.
"""

import logging

from krci_testkit import labels
from krci_testkit.clusters import Cluster
from krci_testkit.models import CodebaseBranch, name_of
from krci_testkit.portal import PortalBranch, PortalClient
from krci_testkit.waits import Timeouts, wait_for, wait_gone

log = logging.getLogger(__name__)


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
