import pytest

from tests.test_data.codebase_data import BranchTestData
from tests.utils.portal_utils import PortalBranches, PortalRuns


@pytest.mark.api
def test_portal_branch_find_by_git_name(
    portal_branches: PortalBranches,
    find_runs: PortalRuns,
    build_project: str,
    second_project: str,
    find_branch: BranchTestData,
):
    """Branch find by Git branch name through the Portal REST API, with the Caller's token.

    Given a Branch with a `feature/` Git branch name created through the Portal on two
          existing Projects, both available (timeout_codebase_ready)
    And   a Build run of the Branch of the first Project started through the Portal, ended
          (timeout_build_success)
    When  the Branches are listed by that Git branch name
    Then  the list has no further page
    And   its items are the two Projects, sorted by Project name
    And   the item of the first Project holds the Branch of that Git branch name
    And   its `lastBuildRun` equals the `basic` view of the Portal read of the Build run
    And   the item of the second Project has `lastBuildRun` null
    And   every other Project of the namespace has no item

    Not asserted: the end status of the Build run; the other fields of the Branch objects,
    which the operator updates; the `archive` state of the run history; the Git branch
    removal in teardown, which deletes the CodebaseBranches and leaves the Git branches in
    the repositories.
    """
    branch = find_branch.branch_name
    portal_branches.create(build_project, branch)
    portal_branches.create(second_project, branch)
    portal_branches.wait_available(build_project, branch)
    portal_branches.wait_available(second_project, branch)

    run = find_runs.start_build(build_project, branch)
    find_runs.wait_ended(run.name)

    found = portal_branches.find(branch)

    assert found.nextCursor is None
    assert found.projects == sorted([build_project, second_project])
    built = found.by_project[build_project]
    assert built.name == branch
    assert built.lastBuildRun == find_runs.read(run.name)
    assert found.by_project[second_project].lastBuildRun is None
