"""Shared test data. The postal codes and neighbourhood codes are made up."""
import re

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

# Import this "custom_components" before Home Assistant finds the one of the test plugin
import custom_components.charity_checker  # noqa: F401

SEARCH = re.compile(r"https://wervingsrooster\.cbf\.nl/Home/.*")
DONATION = re.compile(r"https://wervingsrooster\.cbf\.nl/DonationInfo/.*")
COLLECTE = re.compile(r"https://cbf\.nl/collecterooster.*")

TABLE = "<table><tr><td>Gemeente</td><td></td></tr><tr><td>Buurt</td><td></td></tr></table>"
WERVING = (
    "<div class='row'><p>Deze week kan er in deze buurt worden aangebeld door:</p>"
    f"<h5>Goed Doel</h5></div>{TABLE}"
)
WERVING_NONE = (
    "<div class='row'><p>Het is niet bekend of er een werving van donateurs "
    f"plaatsvindt.</p></div>{TABLE}"
)
MAINTENANCE = "<html><body><h5>Onderhoud</h5></body></html>"


def search(postal_code: str = "1234AB") -> str:
    """Return the answer of the postal code search."""
    return f'[{{"POSTAL_CODE": "{postal_code}", "QUARTER_CODE": "BU00000000-0"}}]'


def collecte(value: str = "-") -> str:
    """Return the collection roster."""
    return (
        "<div class='flex'><span>Huidige collecte</span>"
        f"<span>{value}</span><span>13 t/m 19 december</span></div>"
    )


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    """Enable custom integrations in all tests."""


@pytest.fixture
def cbf(aioclient_mock):
    """Return a function that sets the answers of the CBF."""

    def _set(
        search_text=search(), werving=WERVING, collecte_text=collecte(), status=200
    ):
        aioclient_mock.clear_requests()
        aioclient_mock.get(SEARCH, text=search_text, status=status)
        aioclient_mock.get(DONATION, text=werving, status=status)
        aioclient_mock.get(COLLECTE, text=collecte_text, status=status)
        return aioclient_mock

    _set()
    return _set


@pytest.fixture
def entry(hass):
    """Return a config entry as version 1.8.0 stored it."""
    result = MockConfigEntry(
        domain="charity_checker",
        unique_id="1234AB",
        data={"postal_code": "1234AB", "gemeente": "delft"},
    )
    result.add_to_hass(hass)
    return result
