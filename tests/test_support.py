"""Test the repair notice and the diagnostics."""
from datetime import timedelta
import json

import aiohttp
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest

from custom_components.charity_checker.coordinator import async_refresh_all
from custom_components.charity_checker.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .conftest import DONATION, MAINTENANCE, SEARCH, WERVING, collecte


async def _setup(hass, entry):
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _refresh_after(entry, freezer, **delta):
    freezer.move_to(dt_util.utcnow() + timedelta(**delta))
    await async_refresh_all(entry.runtime_data.coordinators)


def _issues(hass):
    return [i for i in ir.async_get(hass).issues.values() if i.domain == "charity_checker"]


async def test_notice(hass, cbf, entry, freezer):
    """The notice appears after 2 days and disappears by itself."""
    await _setup(hass, entry)
    cbf(werving=MAINTENANCE)
    await _refresh_after(entry, freezer, hours=1)
    await _refresh_after(entry, freezer, hours=47)
    assert not _issues(hass)
    await _refresh_after(entry, freezer, hours=1)
    (issue,) = _issues(hass)
    assert issue.translation_placeholders == {"roster": "Werving"}
    cbf()
    await _refresh_after(entry, freezer, hours=1)
    assert not _issues(hass)

    # Short maintenance does not count towards the next time
    cbf(werving=MAINTENANCE)
    await _refresh_after(entry, freezer, hours=1)
    assert not _issues(hass)


async def test_no_notice_for_outage(hass, cbf, entry, freezer):
    """There is nothing to do about an outage."""
    await _setup(hass, entry)
    cbf(status=503)
    for _ in range(5):
        await _refresh_after(entry, freezer, days=1)
    assert not _issues(hass)


async def test_notice_if_both_pages_changed_at_start(hass, cbf, entry, freezer):
    """The integration stays loaded, so the notices can appear."""
    cbf(werving=MAINTENANCE, collecte_text=MAINTENANCE)
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    await _refresh_after(entry, freezer, days=3)
    assert len(_issues(hass)) == 2
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not _issues(hass)


async def test_page_gone(hass, cbf, entry, freezer):
    """A removed page (404) is a change and not an outage."""
    await _setup(hass, entry)
    cbf(status=404)
    await _refresh_after(entry, freezer, days=1)
    await _refresh_after(entry, freezer, days=3)
    assert len(_issues(hass)) == 2


@pytest.mark.parametrize(
    ("problem", "error"),
    [
        (None, None),
        ({"text": MAINTENANCE}, "CBF: the recruitment page has an unknown layout"),
        ({"status": 500}, "CBF: HTTP status 500 from https://wervingsrooster.cbf.nl"),
        ({"exc": aiohttp.ClientError("https://cbf.nl?query=1234AB")}, "ClientError"),
        ({"exc": TimeoutError("BU00000000-0")}, "TimeoutError"),
        ({"exc": ValueError("gemeente-delft 1234AB")}, "ValueError"),
    ],
)
async def test_diagnostics(hass, cbf, entry, aioclient_mock, problem, error):
    """The diagnostics are useful and have no personal data."""
    hass.config_entries.async_update_entry(entry, title="Charity Checker - 1234AB (Delft)")
    cbf(collecte_text=collecte("Goed Doel"))
    await _setup(hass, entry)
    if problem:
        aioclient_mock.clear_requests()
        aioclient_mock.get(DONATION, **problem)
        await entry.runtime_data.werving.async_refresh()
    result = await async_get_config_entry_diagnostics(hass, entry)

    assert len(result["refresh_times"]) == 3
    assert result["collecte"]["value"] == "Goed Doel"
    assert result["werving"]["available"] is (problem is None)
    assert result["werving"]["last_success"]
    if error:
        assert result["werving"]["last_error"].startswith(error)
    else:
        assert result["werving"]["last_error"] is None
    text = json.dumps(result).lower()
    for secret in ("1234ab", "1234 ab", "delft", "bu0000"):
        assert secret not in text


async def test_diagnostics_not_started(hass, cbf, entry):
    """The diagnostics also work if the CBF is down at startup."""
    cbf(status=503)
    await _setup(hass, entry)
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["state"] == "setup_retry"
    assert "werving" not in result


async def test_gemeente_notice(hass, cbf, entry, freezer):
    """The sensor keeps working, and there is a notice after 2 days."""
    national = "<div>Landelijk collecterooster</div>" + collecte("Goed Doel")
    cbf(collecte_text=national)
    await _setup(hass, entry)
    await _refresh_after(entry, freezer, hours=47)
    assert not _issues(hass)
    await _refresh_after(entry, freezer, hours=2)
    (issue,) = _issues(hass)
    assert issue.translation_key == "gemeente_unknown"
    # Home Assistant adds the notices to the diagnostics
    assert "delft" not in str(issue).lower()
    assert hass.states.get("sensor.charity_checker_1234ab_collecte").state == "Goed Doel"
    cbf()
    await _refresh_after(entry, freezer, hours=1)
    assert not _issues(hass)


async def test_renamed_search_fields(hass, cbf, entry, freezer):
    """Renamed fields give a notice; an unknown postal code does not."""
    cbf(search_text="[]")
    await _setup(hass, entry)
    await _refresh_after(entry, freezer, days=3)
    await _refresh_after(entry, freezer, days=3)
    assert not _issues(hass)
    cbf(search_text='[{"code": "1234AB"}]')
    await _refresh_after(entry, freezer, days=1)
    await _refresh_after(entry, freezer, days=3)
    assert [i.translation_key for i in _issues(hass)] == ["page_changed"]


@pytest.mark.parametrize(
    ("problem", "works"),
    [
        ({"status": 500}, True),
        ({"exc": TimeoutError()}, True),
        ({"exc": aiohttp.ClientError()}, True),
        ({"text": "[]"}, False),
        ({"text": MAINTENANCE}, False),
    ],
)
async def test_search_down(hass, cbf, entry, freezer, aioclient_mock, problem, works):
    """The neighbourhood of yesterday is used if the search is down."""
    await _setup(hass, entry)
    aioclient_mock.clear_requests()
    aioclient_mock.get(SEARCH, **problem)
    aioclient_mock.get(DONATION, text=WERVING.replace("Goed Doel", "Nieuw Doel"))
    freezer.move_to(dt_util.utcnow() + timedelta(days=1))
    for _ in range(2):
        await entry.runtime_data.werving.async_refresh()
    state = hass.states.get("sensor.charity_checker_1234ab_werving").state
    assert state == ("Nieuw Doel" if works else "unavailable")
    searches = [c for c in aioclient_mock.mock_calls if "SearchMuncipality" in str(c[1])]
    assert len(searches) == 2  # the search is tried again every time


async def test_diagnostics_after_recovery(hass, cbf, entry, freezer):
    """An old error has a time, which is before the last success."""
    await _setup(hass, entry)
    cbf(status=500)
    await _refresh_after(entry, freezer, hours=1)
    cbf()
    await _refresh_after(entry, freezer, hours=1)
    werving = (await async_get_config_entry_diagnostics(hass, entry))["werving"]
    assert werving["available"]
    assert werving["last_failure"] < werving["last_success"]
    assert werving["problems_since"] == {}
