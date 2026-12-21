"""PipelineRun fixtures: the Projects are existing ones named by KRCI_PORTAL_PROJECT and
KRCI_PORTAL_SECOND_PROJECT; the Branches and the runs are the scenario's own."""

from collections.abc import Iterator

import pytest

from krci_testkit.auth import portal_project, portal_second_project
from krci_testkit.clusters import Cluster
from krci_testkit.config import KrciConfig
from krci_testkit.portal import PortalClient
from krci_testkit.waits import Timeouts
from tests.test_data.codebase_data import BranchTestData, nested_feature_branch
from tests.test_data.pipelinerun_data import ParamChange, build_rerun_param_change
from tests.utils.portal_utils import PortalBranches, PortalRuns


@pytest.fixture
def build_project(cfg: KrciConfig) -> str:
    return portal_project(cfg)


@pytest.fixture
def second_project(cfg: KrciConfig) -> str:
    return portal_second_project(cfg)


@pytest.fixture
def rerun_branch(portal_branches: PortalBranches, build_project: str) -> Iterator[BranchTestData]:
    """The Git branch the Build rerun test creates. Teardown deletes every
    CodebaseBranch of the Project with that Git branch name and waits for them to go."""
    branch = nested_feature_branch("rrun")
    yield branch
    portal_branches.delete(build_project, branch.branch_name)
    portal_branches.wait_deleted(build_project, branch.branch_name)


@pytest.fixture
def rerun_param_change() -> ParamChange:
    return build_rerun_param_change()


@pytest.fixture
def portal_runs(
    portal: PortalClient,
    cluster: Cluster,
    timeouts: Timeouts,
    rerun_branch: BranchTestData,
) -> Iterator[PortalRuns]:
    """Requesting the Branch makes teardown stop the runs before it deletes the Branch."""
    runs = PortalRuns(portal, cluster, timeouts)
    yield runs
    runs.stop_in_progress()


@pytest.fixture
def find_branch(
    portal_branches: PortalBranches, build_project: str, second_project: str
) -> Iterator[BranchTestData]:
    branch = nested_feature_branch("find")
    yield branch
    try:
        portal_branches.delete(build_project, branch.branch_name)
        portal_branches.wait_deleted(build_project, branch.branch_name)
    finally:
        portal_branches.delete(second_project, branch.branch_name)
        portal_branches.wait_deleted(second_project, branch.branch_name)


@pytest.fixture
def find_runs(
    portal: PortalClient,
    cluster: Cluster,
    timeouts: Timeouts,
    find_branch: BranchTestData,
) -> Iterator[PortalRuns]:
    """Requesting the Branch makes teardown stop the runs before it deletes the Branches."""
    runs = PortalRuns(portal, cluster, timeouts)
    yield runs
    runs.stop_in_progress()
