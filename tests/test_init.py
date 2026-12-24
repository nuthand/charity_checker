"""Test setup, schedule and sensors."""
import asyncio
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.charity_checker.const import refresh_delay

from .conftest import MAINTENANCE, WERVING, WERVING_NONE, collecte

W = "sensor.charity_checker_1234ab_werving"
C = "sensor.charity_checker_1234ab_collecte"


async def _setup(hass, entry):
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _go_to(hass, freezer, moment):
    freezer.move_to(moment)
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_sensors(hass, cbf, entry, caplog):
    """Both sensors work, and nobody at the door is not a warning."""
    cbf(werving=WERVING_NONE, collecte_text=collecte("Goed Doel"))
    await _setup(hass, entry)
    assert hass.states.get(W).state == "-"
    assert hass.states.get(W).attributes["status"] == "none_known"
    assert hass.states.get(C).state == "Goed Doel"
    assert hass.states.get(C).attributes["items"] == ["Goed Doel"]
    assert not [
        r for r in caplog.records
        if r.levelname in ("WARNING", "ERROR") and "charity_checker." in r.name
    ]


async def test_long_state(hass, cbf, entry):
    """A long state is shortened and kept in an attribute."""
    cbf(werving=WERVING.replace("Goed Doel", "x" * 300))
    await _setup(hass, entry)
    assert len(hass.states.get(W).state) == 255
    assert len(hass.states.get(W).attributes["full_text"]) == 300


async def test_recovers_after_failed_start(hass, cbf, entry, freezer):
    """The sensors appear by themselves once the CBF is back."""
    cbf(status=503)
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    cbf()
    await _go_to(hass, freezer, dt_util.utcnow() + timedelta(minutes=2))
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(W).state == "Goed Doel"


async def test_one_roster_fails(hass, cbf, entry, freezer):
    """The other roster still works and the failed one is retried."""
    cbf(werving=MAINTENANCE)
    await _setup(hass, entry)
    assert hass.states.get(W).state == "unavailable"
    assert hass.states.get(C).state == "-"
    cbf()
    await _go_to(hass, freezer, dt_util.utcnow() + timedelta(minutes=31))
    assert hass.states.get(W).state == "Goed Doel"


async def test_schedule(hass, cbf, entry, freezer):
    """Three refreshes a day with a delay; the neighbourhood is looked up once."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-16 07:30:00+01:00")
    await _setup(hass, entry)
    delay = refresh_delay(entry.entry_id)
    for day, requests in ((16, (2, 2, 2)), (17, (3, 2, 2))):
        for hour, expected in zip((8, 12, 16), requests, strict=True):
            mock = cbf()
            planned = datetime.fromisoformat(f"2026-12-{day} {hour:02d}:00:00+01:00")
            planned += timedelta(seconds=delay)
            await _go_to(hass, freezer, planned - timedelta(seconds=1))
            assert mock.call_count == 0
            await _go_to(hass, freezer, planned + timedelta(milliseconds=600))
            assert mock.call_count == expected
        mock = cbf()
        await _go_to(hass, freezer, planned + timedelta(hours=4))
        assert mock.call_count == 0


async def test_unload_stops_retry(hass, cbf, entry, freezer):
    """No retry stays behind if the entry is unloaded during a refresh."""
    await _setup(hass, entry)
    coordinator = entry.runtime_data.werving
    blocked, release = asyncio.Event(), asyncio.Event()

    async def _slow():
        blocked.set()
        await release.wait()
        raise TimeoutError

    coordinator._fetch = _slow
    await hass.config.async_set_time_zone("UTC")
    start = dt_util.utcnow().replace(hour=12, minute=0, second=0, microsecond=0)
    start += timedelta(days=1, seconds=refresh_delay(entry.entry_id))
    freezer.move_to(start + timedelta(milliseconds=600))
    async_fire_time_changed(hass, dt_util.utcnow())
    await asyncio.wait_for(blocked.wait(), 2)
    assert await hass.config_entries.async_unload(entry.entry_id)
    release.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    mock = cbf()
    await _go_to(hass, freezer, start + timedelta(minutes=40))
    assert mock.call_count == 0


async def test_old_names(hass, cbf, entry, freezer):
    """Stored old municipality names are translated when fetching."""
    await _setup(hass, entry)
    for stored, day, expected in (
        ("loser", "2026-12-16", "gemeente-losser"),
        ("wijdemeren", "2026-12-17", "gemeente-wijdemeren"),
        ("wijdemeren", "2027-01-04", "gemeente-hilversum"),
    ):
        freezer.move_to(f"{day} 12:00:00+00:00")
        mock = cbf()
        # A changed entry is reloaded by the integration itself
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, "gemeente": stored}, title=day
        )
        await hass.async_block_till_done()
        urls = [call[1] for call in mock.mock_calls]
        assert expected in [url.query.get("gemeente") for url in urls]


async def test_new_year(hass, cbf, entry, freezer):
    """1 January 2027 uses the 2026 roster."""
    freezer.move_to("2027-01-01 12:00:00+00:00")
    mock = cbf()
    await _setup(hass, entry)
    assert {u.query["jaar"] for _, u, *_ in mock.mock_calls if "jaar" in u.query} == {"2026"}
