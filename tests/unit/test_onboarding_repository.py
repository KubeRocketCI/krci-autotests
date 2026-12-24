"""Onboarding into a repository that exists before the run (KRCI_*_REPO)."""

from tests.test_data.codebase_data import created_codebase, on_repository
from tests.test_data.stacks import HELM_LIBRARY
from tests.utils.codebase_utils import remove_repository


class Repositories:
    """The one VCS verb teardown uses, recording what it was asked to remove."""

    def __init__(self) -> None:
        self.removed: list[str] = []

    def delete_repo(self, git_url_path: str) -> None:
        self.removed.append(git_url_path)


def test_a_named_repository_pins_the_path_and_is_kept() -> None:
    data = on_repository(created_codebase(HELM_LIBRARY, "obcr"), "owner", "prepared-empty")

    assert data.git_url_path == "/owner/prepared-empty"
    assert data.keep_repository


def test_without_a_named_repository_the_platform_creates_one_to_remove() -> None:
    data = on_repository(created_codebase(HELM_LIBRARY, "obcr"), "owner", None)

    assert data.git_url_path is None
    assert not data.keep_repository


def test_teardown_leaves_a_named_repository() -> None:
    repositories = Repositories()
    data = on_repository(created_codebase(HELM_LIBRARY, "obcr"), "owner", "prepared-empty")

    remove_repository(repositories, data, "/owner/prepared-empty")

    assert repositories.removed == []


def test_teardown_removes_a_repository_the_platform_created() -> None:
    repositories = Repositories()
    data = created_codebase(HELM_LIBRARY, "obcr")

    remove_repository(repositories, data, "/owner/generated")

    assert repositories.removed == ["/owner/generated"]
