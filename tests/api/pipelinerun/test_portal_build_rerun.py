from http import HTTPStatus

import pytest

from krci_testkit.platform import PortalErrorReason
from krci_testkit.portal import PortalError
from tests.test_data.codebase_data import BranchTestData
from tests.test_data.pipelinerun_data import ParamChange
from tests.utils.portal_utils import PortalBranches, PortalRuns


@pytest.mark.api
def test_portal_build_rerun(
    portal_branches: PortalBranches,
    portal_runs: PortalRuns,
    build_project: str,
    rerun_branch: BranchTestData,
    rerun_param_change: ParamChange,
):
    """Rerun of a Build run through the Portal REST API, with the Caller's token.

    Given a Branch created through the Portal on an existing Project, available
          (timeout_codebase_ready)
    And   a Build run of that Branch started through the Portal, ended
          (timeout_build_success)
    When  the Build run is run again with one changed param that the Build Pipeline declares
    Then  the Portal answers 201 with a new run whose `rerunOf` is the Source run
    When  the Source run is run again while the Rerun is in progress
    Then  the Portal answers 409 `build_in_progress`, naming the Rerun
    And   the Rerun carries the changed param and every other param of the Source run
    When  the Rerun has ended (timeout_build_success)
    Then  the Portal read of the Rerun reports `rerunOf` as the Source run
    When  the Source run is run again while a newer Build run of the Branch exists
    Then  the Portal answers 409 `rerun_superseded`, naming the Rerun

    Not asserted: the end status of either run; the commit the Rerun builds; the
    Branch deletion in teardown, which removes the CodebaseBranch and leaves the Git
    branch in the repository.
    """
    branch = rerun_branch.branch_name
    portal_branches.create(build_project, branch)
    portal_branches.wait_available(build_project, branch)

    source = portal_runs.start_build(build_project, branch)
    source_params = portal_runs.params_of(source.name)
    portal_runs.wait_ended(source.name)

    rerun = portal_runs.rerun(source.name, {rerun_param_change.name: rerun_param_change.value})
    assert rerun.rerunOf == source.name

    with pytest.raises(PortalError) as in_progress:
        portal_runs.rerun(source.name)
    assert in_progress.value.status == HTTPStatus.CONFLICT
    assert in_progress.value.reason == PortalErrorReason.BUILD_IN_PROGRESS
    assert rerun.name in str(in_progress.value)

    assert portal_runs.params_of(rerun.name) == {
        **source_params,
        rerun_param_change.name: rerun_param_change.value,
    }

    portal_runs.wait_ended(rerun.name)
    assert portal_runs.read(rerun.name).rerunOf == source.name

    with pytest.raises(PortalError) as superseded:
        portal_runs.rerun(source.name)
    assert superseded.value.status == HTTPStatus.CONFLICT
    assert superseded.value.reason == PortalErrorReason.RERUN_SUPERSEDED
    assert rerun.name in str(superseded.value)
