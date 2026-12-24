import pytest

from krci_testkit.models import Codebase, name_of
from tests.test_data.codebase_data import feature_branch
from tests.utils.codebase_utils import CodebaseUtils


@pytest.mark.api
def test_codebase_create_onboarding(create_onboarding: Codebase, codebase_utils: CodebaseUtils):
    """Create-strategy onboarding and a Branch, with no inbound webhook.

    Given a connected GitServer, and KRCI_CREATE_REPO naming an empty repository when
          the Git server cannot create one
    When  a create-strategy Codebase is created
    Then  Codebase and default branch become ready, which includes the push and the
          webhook registration (fixture asserts readiness)
    When  a CodebaseBranch is created
    Then  the operator creates the Git branch (timeout_codebase_ready)
    When  the CodebaseBranch and the Codebase are deleted
    Then  both CRs are fully removed (timeout_codebase_delete)

    Not asserted: webhook delivery and any PipelineRun; the repository content; a
    repository named by the environment stays, with its branches and commits.
    """
    name = name_of(create_onboarding)
    branch = feature_branch("obcr")
    codebase_utils.create_branch(name, branch)
    codebase_utils.delete_branch(name, branch.branch_name)
    codebase_utils.wait_branch_deleted(name, branch.branch_name)
    codebase_utils.delete_codebase(name)
    codebase_utils.wait_deleted(name)


@pytest.mark.api
def test_codebase_clone_onboarding(clone_onboarding: Codebase, codebase_utils: CodebaseUtils):
    """Clone-strategy onboarding and a Branch, with no inbound webhook.

    Given a connected GitServer, a public source repository, and KRCI_CLONE_REPO naming
          an empty repository when the Git server cannot create one
    When  a clone-strategy Codebase is created
    Then  Codebase and default branch become ready, which includes the push of the
          source and the webhook registration (fixture asserts readiness)
    When  a CodebaseBranch is created
    Then  the operator creates the Git branch (timeout_codebase_ready)
    When  the CodebaseBranch and the Codebase are deleted
    Then  both CRs are fully removed (timeout_codebase_delete)

    Not asserted: webhook delivery and any PipelineRun; source history fidelity; a
    repository named by the environment stays, with its branches and commits.
    """
    name = name_of(clone_onboarding)
    branch = feature_branch("obcl")
    codebase_utils.create_branch(name, branch)
    codebase_utils.delete_branch(name, branch.branch_name)
    codebase_utils.wait_branch_deleted(name, branch.branch_name)
    codebase_utils.delete_codebase(name)
    codebase_utils.wait_deleted(name)


@pytest.mark.api
def test_codebase_import_onboarding(import_onboarding: Codebase, codebase_utils: CodebaseUtils):
    """Import-strategy onboarding and a Branch, with no inbound webhook.

    Given a connected GitServer and an existing repository with a commit:
          KRCI_IMPORT_REPO, else one seeded through the provider API
    When  an import-strategy Codebase is created over its gitUrlPath
    Then  Codebase and default branch become ready, which includes the webhook
          registration (fixture asserts readiness)
    When  a CodebaseBranch is created
    Then  the operator creates the Git branch (timeout_codebase_ready)
    When  the CodebaseBranch and the Codebase are deleted
    Then  both CRs are fully removed (timeout_codebase_delete)

    Not asserted: webhook delivery and any PipelineRun; the deploy templates the
    operator pushes into a repository that lacks them; a repository named by the
    environment stays.
    """
    name = name_of(import_onboarding)
    branch = feature_branch("obim")
    codebase_utils.create_branch(name, branch)
    codebase_utils.delete_branch(name, branch.branch_name)
    codebase_utils.wait_branch_deleted(name, branch.branch_name)
    codebase_utils.delete_codebase(name)
    codebase_utils.wait_deleted(name)
