import pytest

from krci_testkit.clusters import Cluster
from krci_testkit.git_servers import repository_url
from krci_testkit.models import Codebase, GitServer, git_url_path_of, name_of
from krci_testkit.platform import PortalRunStatus
from krci_testkit.waits import Timeouts
from tests.api.deploy.conftest import OwnedDeployPipeline
from tests.test_data.codebase_data import BranchTestData
from tests.test_data.deploy_data import stream_pipeline
from tests.utils.cdpipeline_utils import CDPipelineUtils
from tests.utils.deploy_utils import apps_payload, render_deploy_run, wait_stream_entry
from tests.utils.pipelinerun_utils import PipelineRuns, deploy_labels
from tests.utils.portal_utils import PortalBranches, PortalRuns


@pytest.mark.api
def test_project_deploy(
    portal_branches: PortalBranches,
    deploy_runs: PortalRuns,
    deploy_project: str,
    deploy_project_codebase: Codebase,
    deploy_branch: BranchTestData,
    owned_deploy_pipeline: OwnedDeployPipeline,
    git_server: GitServer,
    cd_utils: CDPipelineUtils,
    pipeline_runs: PipelineRuns,
    cluster: Cluster,
    timeouts: Timeouts,
):
    """Build and manual deploy of an existing application Project, with no inbound webhook.

    Given a Branch created through the Portal on an existing Project of the GitServer
          under test, and a Build run of it started through the Portal that Succeeded
    And   a CD pipeline with one Manual stage over the image stream of that Branch
          (the CD pipeline and Stage become available)
    When  a deploy PipelineRun is rendered from the stage's TriggerTemplate as the
          Portal does
    Then  the deploy PipelineRun succeeds (timeout_deploy_success)
    And   the ArgoCD Application is Synced+Healthy running the built image tag
    And   its source is the clone URL of the GitServer, read with the credential
          ArgoCD holds for it
    When  the stages and pipeline are deleted
    Then  the CRs and the stage namespace are fully removed

    Not asserted: promotion; the ArgoCD credential itself, an environment
    prerequisite whose absence fails the sync; the Git branch and the Git tag stay
    in the repository.
    """
    name = deploy_branch.branch_name
    portal_branches.create(deploy_project, name)
    portal_branches.wait_available(deploy_project, name)
    [branch] = portal_branches.branch_resources(deploy_project, name)

    build = deploy_runs.start_build(deploy_project, name)
    assert deploy_runs.wait_ended(build.name).status == PortalRunStatus.SUCCEEDED
    tag = wait_stream_entry(cluster, timeouts, name_of(branch))["name"]

    pipeline = stream_pipeline(deploy_project, name_of(branch))
    owned_deploy_pipeline(pipeline)
    stage = pipeline.stages[0]
    labels = deploy_labels(pipeline.name)
    seen = pipeline_runs.baseline_for(labels)
    render_deploy_run(
        cluster,
        pipeline=pipeline.name,
        stage=stage,
        apps_payload=apps_payload(deploy_project, tag),
    )
    pipeline_runs.wait_success_for(
        labels,
        since=seen,
        timeout=timeouts.deploy_success,
        describe_what=f"deploy for {pipeline.name}/{stage.name}",
    )
    application = cd_utils.wait_app_healthy(
        pipeline.name, stage.name, deploy_project, image_tag=tag
    )
    assert application.spec.source
    assert application.spec.source.repoURL == repository_url(
        git_server, git_url_path_of(deploy_project_codebase)
    )
    cd_utils.delete_cdpipeline(pipeline)
    cd_utils.wait_cdpipeline_deleted(pipeline)
