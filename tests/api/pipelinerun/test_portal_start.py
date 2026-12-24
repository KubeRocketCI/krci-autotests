from http import HTTPStatus

import pytest

from krci_testkit.clients import VCSProvider, credential_secrets
from krci_testkit.clusters import Cluster
from krci_testkit.git_servers import repository_url, scp_form
from krci_testkit.models import (
    Codebase,
    GitServer,
    default_branch_of,
    git_url_path_of,
    name_of,
)
from krci_testkit.platform import PortalErrorReason, PortalRunStatus, RunParam, RunResult
from krci_testkit.portal import PortalClient, PortalError
from krci_testkit.waits import Timeouts
from tests.test_data.codebase_data import BranchTestData
from tests.utils.deploy_utils import wait_stream_entry
from tests.utils.portal_utils import PortalBranches, PortalRuns, git_secret_in, params_in


@pytest.mark.api
def test_portal_start_build(
    portal_branches: PortalBranches,
    start_runs: PortalRuns,
    build_project: str,
    project_codebase: Codebase,
    start_branch: BranchTestData,
    git_server: GitServer,
    vcs: VCSProvider,
    cluster: Cluster,
    timeouts: Timeouts,
):
    """A Build run started through the Portal with the Project and the Branch only.

    Given a Branch created through the Portal on an existing Project of the GitServer
          under test, available (timeout_codebase_ready)
    When  a Build of the Branch is started through the Portal
    Then  the Portal answers 201
    When  a second Build of the Branch is started while that run is in progress
    Then  the Portal answers 409 `build_in_progress`, naming the run
    And   the run carries the CodebaseBranch name, the clone URL of the GitServer and
          its Secret
    When  the run has ended (timeout_build_success)
    Then  it has Succeeded
    And   the Git tag it reports exists in the repository
    And   the image stream of the Branch carries a tag

    Not asserted: the SSH port of the clone URL; the commit statuses; the image in the
    registry; the Git branch and the Git tag stay in the repository.
    """
    name = start_branch.branch_name
    portal_branches.create(build_project, name)
    portal_branches.wait_available(build_project, name)
    [branch] = portal_branches.branch_resources(build_project, name)

    run = start_runs.start_build(build_project, name)
    with pytest.raises(PortalError) as in_progress:
        start_runs.start_build(build_project, name)
    assert in_progress.value.status == HTTPStatus.CONFLICT
    assert in_progress.value.reason == PortalErrorReason.BUILD_IN_PROGRESS
    assert run.name in str(in_progress.value)

    params = start_runs.params_of(run.name)
    repository = git_url_path_of(project_codebase)
    assert params[RunParam.CODEBASE_BRANCH_NAME] == name_of(branch)
    assert scp_form(params[RunParam.GIT_SOURCE_URL]) == scp_form(
        repository_url(git_server, repository)
    )
    assert start_runs.git_secret_of(run.name) == credential_secrets(git_server)[0]

    assert start_runs.wait_ended(run.name).status == PortalRunStatus.SUCCEEDED
    assert vcs.tag_exists(repository, start_runs.result_of(run.name, RunResult.VCS_TAG))
    wait_stream_entry(cluster, timeouts, name_of(branch))


@pytest.mark.api
@pytest.mark.usefixtures("start_contract")
def test_portal_start_fills_git_source(
    portal: PortalClient,
    portal_branches: PortalBranches,
    build_project: str,
    project_codebase: Codebase,
    git_server: GitServer,
    cluster: Cluster,
):
    """The Portal start API takes the Git source of a Build run from the Project.

    Given an existing Project whose default Branch is available, and Build Pipelines
          that leave the Git Secret to the caller (edp-tekton 0.31.0 and later)
    When  its Build Pipeline is rendered by the start API with `CODEBASE_NAME` and
          `git-source-revision`
    Then  the run binds the Secret of the GitServer
    And   it carries the clone URL of the GitServer

    Not asserted: a run, because the request is a dry run; the SSH port of the clone
    URL; the Branch params and labels, which the start API leaves to the caller.
    """
    branch = default_branch_of(project_codebase)
    pipeline = portal_branches.wait_available(build_project, branch).buildPipeline
    assert pipeline

    manifest = portal.render_pipeline_run(
        pipeline,
        namespace=cluster.namespace,
        params={RunParam.CODEBASE_NAME: build_project, RunParam.GIT_SOURCE_REVISION: branch},
    )

    url = repository_url(git_server, git_url_path_of(project_codebase))
    assert scp_form(params_in(manifest)[RunParam.GIT_SOURCE_URL]) == scp_form(url)
    assert git_secret_in(manifest) == credential_secrets(git_server)[0]
