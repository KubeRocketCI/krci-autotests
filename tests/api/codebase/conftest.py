"""Codebase-suite fixtures. Each scenario declares its own test data here — the
onboarding strategy under test IS the scenario, so it belongs next to it rather
than in the root conftest. Distinct unique_name prefixes keep the codebases from
colliding inside one run (the owned_codebase factory enforces it)."""

import pytest

from krci_testkit.clients import MergeStrategy, VCSProvider
from krci_testkit.config import KrciConfig
from krci_testkit.models import Codebase, GitServer
from tests.conftest import OwnedCodebase, OwnedImportedCodebase
from tests.test_data.codebase_data import (
    cloned_codebase,
    created_codebase,
    imported_codebase,
    on_repository,
)
from tests.test_data.stacks import HELM_LIBRARY


@pytest.fixture
def squash_codebase(owned_codebase: OwnedCodebase, vcs: VCSProvider, git_server: GitServer):
    """Owned by the squash-merge test."""
    if MergeStrategy.SQUASH not in vcs.merge_strategies:
        pytest.skip(
            f"{git_server.spec.gitProvider.value} cannot land a change as a "
            f"'{MergeStrategy.SQUASH}' merge (its client lands: "
            f"{', '.join(sorted(vcs.merge_strategies))})"
        )
    return owned_codebase(created_codebase(HELM_LIBRARY, "sqsh"))


@pytest.fixture
def create_onboarding(owned_codebase: OwnedCodebase, cfg: KrciConfig) -> Codebase:
    """Create strategy into KRCI_CREATE_REPO, else into a repository the platform creates."""
    data = created_codebase(HELM_LIBRARY, "obcr")
    return owned_codebase(on_repository(data, cfg.git_group, cfg.create_repo))


@pytest.fixture
def clone_onboarding(owned_codebase: OwnedCodebase, cfg: KrciConfig) -> Codebase:
    """Clone strategy into KRCI_CLONE_REPO, else into a repository the platform creates."""
    data = cloned_codebase(HELM_LIBRARY, "obcl")
    return owned_codebase(on_repository(data, cfg.git_group, cfg.clone_repo))


@pytest.fixture
def import_onboarding(
    owned_codebase: OwnedCodebase,
    owned_imported_codebase: OwnedImportedCodebase,
    cfg: KrciConfig,
) -> Codebase:
    """Import of KRCI_IMPORT_REPO, else of a repository seeded through the provider API."""
    data = imported_codebase(HELM_LIBRARY, "obim")
    if cfg.import_repo:
        return owned_codebase(on_repository(data, cfg.git_group, cfg.import_repo))
    return owned_imported_codebase(HELM_LIBRARY.template_repo_url, data)
