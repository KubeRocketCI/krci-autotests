from http import HTTPStatus

import pytest

from krci_testkit.models import Codebase, name_of
from krci_testkit.platform import PortalErrorReason
from krci_testkit.portal import PortalError
from tests.test_data.codebase_data import BranchTestData
from tests.utils.portal_utils import PortalBranches


@pytest.mark.api
def test_portal_branch_lifecycle(
    portal_branches: PortalBranches,
    portal_codebase: Codebase,
    portal_branch_data: BranchTestData,
):
    """Branch create through the Portal REST API, onboarded by the codebase operator.

    Given a ready default-versioned Codebase (a Project of the Portal)
    When  a Branch with a `feature/` Git branch name is created through the Portal
    Then  the Portal read of that Branch reports it available
          (timeout_codebase_ready)
    When  a Branch with the same Git branch name is created through the Portal again
    Then  the Portal answers 409 `branch_exists`
    And   the cluster holds one CodebaseBranch with that Git branch name
    When  the CodebaseBranch is deleted through the cluster
    Then  it is fully removed (timeout_codebase_delete)

    Not asserted: the defaults the Portal resolves for the Branch (pipelines,
    version, start source); the 201 body, which the Portal sends before the
    operator acts; Git branch removal in the VCS (the operator does not delete
    remote branches).
    """
    project = name_of(portal_codebase)
    name = portal_branch_data.branch_name
    portal_branches.create(project, name)
    portal_branches.wait_available(project, name)

    with pytest.raises(PortalError) as duplicate:
        portal_branches.create(project, name)
    assert duplicate.value.status == HTTPStatus.CONFLICT
    assert duplicate.value.reason == PortalErrorReason.BRANCH_EXISTS
    assert len(portal_branches.branch_resources(project, name)) == 1

    portal_branches.delete(project, name)
    portal_branches.wait_deleted(project, name)
