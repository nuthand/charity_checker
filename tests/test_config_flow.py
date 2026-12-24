"""Test the config and options flow."""
import pytest
from homeassistant.helpers import entity_registry as er

from .conftest import search

INPUT = {"postal_code": "1234 ab", "gemeente": "bergen-nh"}


async def _start(hass):
    return await hass.config_entries.flow.async_init(
        "charity_checker", context={"source": "user"}
    )


async def _submit(hass, data):
    flow = await _start(hass)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], data)
    await hass.async_block_till_done()
    return result


async def test_create(hass, cbf):
    """A valid postal code creates an entry."""
    result = await _submit(hass, INPUT)
    assert result["type"] == "create_entry"
    assert result["title"] == "Charity Checker - 1234AB (Bergen (NH.))"
    assert result["data"] == {"postal_code": "1234AB", "gemeente": "bergen-nh"}
    assert (await _submit(hass, INPUT))["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("postal_code", "answer", "errors"),
    [
        ("", {}, {"postal_code": "postal_code_required"}),
        ("0234AB", {}, {"postal_code": "invalid_postal_code"}),
        ("1234AB", {"search_text": "[]"}, {"postal_code": "postal_code_unknown"}),
        ("1234AB", {"status": 503}, {"base": "cannot_connect"}),
    ],
)
async def test_errors(hass, cbf, postal_code, answer, errors):
    """Errors are shown in the form, and it can be submitted again."""
    cbf(**answer)
    result = await _submit(hass, {**INPUT, "postal_code": postal_code})
    assert result["errors"] == errors
    cbf()
    result = await hass.config_entries.flow.async_configure(result["flow_id"], INPUT)
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()


async def test_options(hass, cbf, entry):
    """Changing the postal code renames the entities and reloads once."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    mock = cbf(search_text=search("5678CD"))
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    data = {"postal_code": "5678CD", "gemeente": "losser", "update_time": "25:00"}
    result = await hass.config_entries.options.async_configure(flow["flow_id"], data)
    assert result["errors"] == {"update_time": "invalid_update_time"}
    before = mock.call_count
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {**data, "update_time": "07:30"}
    )
    await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    assert entry.options == {"update_time": "07:30"}
    assert entry.unique_id == "5678CD"
    assert hass.states.get("sensor.charity_checker_5678cd_werving").state == "Goed Doel"
    assert len(er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)) == 2
    assert mock.call_count - before == 4  # 1 check + 1 reload of 3 requests


async def test_options_while_offline(hass, cbf, entry):
    """The time can be changed while the CBF is down."""
    await hass.config_entries.async_setup(entry.entry_id)
    cbf(status=503)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {"postal_code": "1234AB", "gemeente": "delft", "update_time": "09:00"},
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
