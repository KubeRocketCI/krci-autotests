"""Branch fixtures: the onboarding strategy and versioning scheme are what each
scenario needs, so the data lives with the scenario."""

from collections.abc import Callable, Iterator

import pytest

from krci_testkit.clusters import Cluster
from krci_testkit.models import Codebase, name_of
from krci_testkit.platform import VersioningType
from krci_testkit.portal import PortalClient
from krci_testkit.waits import Timeouts
from tests.conftest import OwnedCodebase, OwnedImportedCodebase
from tests.test_data.codebase_data import (
    BranchTestData,
    cloned_codebase,
    created_codebase,
    imported_codebase,
    nested_feature_branch,
)
from tests.test_data.deploy_data import CDPipelineTestData
from tests.test_data.stacks import HELM_LIBRARY, PY_FASTAPI
from tests.utils.cdpipeline_utils import CDPipelineUtils
from tests.utils.portal_utils import PortalBranches


@pytest.fixture
def branch_codebase(owned_codebase: OwnedCodebase):
    """Owned by the feature-branch lifecycle test."""
    return owned_codebase(created_codebase(HELM_LIBRARY, "brch"))


@pytest.fixture
def portal_codebase(owned_codebase: OwnedCodebase):
    """Owned by the Portal Branch lifecycle test."""
    return owned_codebase(created_codebase(HELM_LIBRARY, "prtl"))


@pytest.fixture
def portal_branches(portal: PortalClient, cluster: Cluster, timeouts: Timeouts) -> PortalBranches:
    return PortalBranches(portal, cluster, timeouts)


@pytest.fixture
def portal_branch_data(
    portal_branches: PortalBranches, portal_codebase: Codebase
) -> Iterator[BranchTestData]:
    """The Git branch the Portal Branch lifecycle test creates. Teardown deletes
    every CodebaseBranch of the Project with that Git branch name."""
    branch = nested_feature_branch("prtl")
    yield branch
    portal_branches.delete(name_of(portal_codebase), branch.branch_name)


@pytest.fixture
def semver_codebase(owned_codebase: OwnedCodebase):
    """A ready semver-versioned codebase (release branches require semver versioning)."""
    return owned_codebase(created_codebase(HELM_LIBRARY, "vhelm", versioning=VersioningType.SEMVER))


@pytest.fixture
def cloned_semver_codebase(owned_codebase: OwnedCodebase):
    """Clone-strategy + semver codebase: one codebase covering both dimensions."""
    return owned_codebase(cloned_codebase(HELM_LIBRARY, "csl", versioning=VersioningType.SEMVER))


@pytest.fixture
def imported_fastapi_codebase(owned_imported_codebase: OwnedImportedCodebase):
    """Import-strategy fastapi application over a repo seeded from the stack's
    public source repo — an existing repo the platform did not shape."""
    return owned_imported_codebase(
        PY_FASTAPI.template_repo_url, imported_codebase(PY_FASTAPI, "pysd")
    )


# Published beside the factory that produces it, the way the root conftest
# publishes OwnedCodebase — a consumer annotates this name, not a bare Callable.
OwnedPipeline = Callable[[CDPipelineTestData], CDPipelineTestData]


@pytest.fixture
def owned_pipeline(cd_utils: CDPipelineUtils) -> Iterator[OwnedPipeline]:
    """Factory for CD pipelines created mid-test (e.g. over a branch stream that
    does not exist until the test builds it). Teardown is an assertion-free
    safety net — happy paths assert deletion inside the test; cleanup_cdpipeline
    waits for full deletion so later codebase teardown cannot race the Stage
    finalizer."""
    created: list[CDPipelineTestData] = []

    def _create(data: CDPipelineTestData) -> CDPipelineTestData:
        cd_utils.create_cdpipeline(data)
        created.append(data)
        return data

    yield _create
    for data in created:
        cd_utils.cleanup_cdpipeline(data)
