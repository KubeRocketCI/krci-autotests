"""Unit tests for the provider-neutral code every VCS client shares
(krci_testkit.clients.protocol)."""

import pytest

from krci_testkit.clients.protocol import (
    ForeignPageAddress,
    HeaderAuth,
    http_client,
    normalize_ci_state,
    paginate,
)
from krci_testkit.platform import CIStatus
from tests.unit.vcs_mock import Recorder, raising_frame


def test_unrecognised_ci_state_maps_to_unknown_without_raising():
    """An unrecognised provider state must never masquerade as a pass (or any
    other known status), and the lookup itself must not raise — a status listing
    is diagnostic input, not an assertion."""
    assert (
        normalize_ci_state("some-new-provider-state", {"success": CIStatus.SUCCESS})
        == CIStatus.UNKNOWN
    )


def test_recognised_native_state_maps_via_the_provider_table():
    assert normalize_ci_state("SUCCESSFUL", {"SUCCESSFUL": CIStatus.SUCCESS}) == CIStatus.SUCCESS


def _walk(base_url: str, following: str) -> tuple[list[dict], Recorder]:
    """The items of a two-page listing whose first answer names `following` as the next page."""
    rec = Recorder(
        {
            ("GET", "/v2/items"): [(200, {"items": [{"n": 1}], "next": following})],
            ("GET", "/v2/more"): [(200, {"items": [{"n": 2}]})],
        }
    )
    client = http_client(
        base_url,
        {},
        auth=HeaderAuth("Authorization", lambda: "Bearer fake-token"),
        verify=True,
        transport=rec.transport,
        request_timeout=1,
    )

    items = list(
        paginate(
            client,
            ("/items", None),
            next_request=lambda resp: (
                (resp.json()["next"], None) if "next" in resp.json() else None
            ),
            items=lambda resp: resp.json()["items"],
        )
    )
    return items, rec


@pytest.mark.parametrize(
    ("base_url", "following"),
    [
        ("https://api.example.com/v2", "https://api.example.com/v2/more"),
        ("https://api.example.com/v2", "https://api.example.com:443/v2/more"),
        ("https://api.example.com:443/v2", "https://api.example.com/v2/more"),
        ("https://api.example.com/v2", "https://API.example.com/v2/more"),
        ("http://api.example.com:8080/v2", "http://api.example.com:8080/v2/more"),
        ("https://api.example.com/v2", "/more"),
    ],
)
def test_a_next_page_on_the_api_is_read_with_the_credential(base_url: str, following: str):
    items, rec = _walk(base_url, following)

    assert items == [{"n": 1}, {"n": 2}]
    assert [r.headers["Authorization"] for r in rec.requests] == ["Bearer fake-token"] * 2


def test_a_refused_next_page_names_the_two_hosts_only():
    with pytest.raises(ForeignPageAddress) as refused:
        _walk(
            "https://api.example.com/v2",
            "http://user:fake-password@other.invalid:8080/v2/more?cursor=fake-cursor",
        )

    assert str(refused.value) == (
        "refused the next page on http://other.invalid:8080: "
        "the credential goes only to https://api.example.com"
    )
    assert "fake" not in raising_frame(refused)


@pytest.mark.parametrize(
    "following",
    ["https://api.example.com:fake-port/v2/more", "https://api.example.com/v2/more?c=\n"],
)
def test_a_next_page_address_that_is_not_valid_is_refused(following: str):
    with pytest.raises(ForeignPageAddress, match="^refused a next page address that is not valid"):
        _walk("https://api.example.com/v2", following)
