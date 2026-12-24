"""Test that an unreadable page is useful and has no personal data."""
import json

from homeassistant.util import dt as dt_util
from lxml import html
import pytest

from custom_components.charity_checker.api import describe_collecte
from custom_components.charity_checker.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.charity_checker.excerpt import (
    MAX_LENGTH,
    json_shape,
    outline,
    redact,
)

SECRETS = ("1234ab", "1234 ab", "bu0000", "gm0000", "delft", "voorhof")


def _outline(page):
    return outline(html.fromstring(page))


def test_outline():
    """Structure, classes and texts are kept; other attributes are not."""
    page = (
        "<div id='BU00000000' class='row'><!-- 1234AB --><p data-x='1234AB'>Door:</p>"
        "<script>1234AB</script><select><option>Delft</option></select>"
        "<h4> Goed\n Doel </h4> tail</div>"
    )
    assert _outline(page) == (
        '<div class="row"><p>Door:</p><h4>Goed Doel</h4>tail</div>'
    )


@pytest.mark.parametrize(
    "page",
    [
        "<table><tr><td>Gemeente</td><td>Delft</td></tr>"
        "<tr><td>Buurt</td><td><b>Voorhof</b></td></tr></table>",
        "<dl><dt>Buurt:</dt><dd>Voorhof</dd></dl>",
        "<p>Buurt: Voorhof</p>",
        "<p><b>Buurt</b> Voorhof</p>",
    ],
)
def test_names_of_places(page):
    """The value of a label is masked."""
    result = _outline(page)
    assert "voorhof" not in result.lower()
    assert "Buurt" in result
    assert "***" in result


def test_empty_cells():
    """Without a value, the text after the table is kept."""
    page = (
        "<div><table><tr><td>Gemeente</td><td></td></tr><tr><td>Buurt</td><td></td>"
        "</tr></table><h4>Goed Doel</h4></div>"
    )
    assert "Goed Doel" in _outline(page)
    assert "***" not in _outline(page)


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        ("delft", "Delft"),
        ("bergen-nh", "Bergen (NH.)"),
        ("s-gravenhage", "'s-Gravenhage"),
        ("sudwest-fryslan", "Súdwest-Fryslân"),
        ("noardeast-fryslan", "Noardeast-Fryslân"),
        ("nuenen-gerwen-en-nederwetten", "Nuenen, Gerwen en Nederwetten"),
    ],
)
def test_redact_gemeente(stored, shown):
    """The municipality is masked as in the address and as on the page."""
    for name in (stored, shown, shown.upper()):
        result = redact(f"Collecterooster {name}!", "1234AB", [stored])
        assert result.replace("'", "") in ("Collecterooster ***!", "Collecterooster ***.)!")


def test_redact():
    """All codes are masked, and shortening does not leave half a code."""
    text = "1234AB 1234 ab 9999XX BU00000000-2 GM0000 2026 t/m 26 december"
    assert redact(text, "1234AB", []) == "*** *** *** *** *** 2026 t/m 26 december"
    long = redact("x" * (MAX_LENGTH - 3) + " 1234AB 1234AB", "1234AB", [])
    assert len(long) == MAX_LENGTH
    assert "1" not in long


def test_json_shape():
    """Only names and types, and equal records once."""
    record = {"code": "1234AB", "n": 1, "x": None}
    assert json_shape([record, record]) == "[{code: str, n: int, x: NoneType}]"
    assert json_shape("1234AB") == "str"


def test_describe_collecte():
    """The part around the label, or else the start of the roster."""
    menu = "<nav>Menu</nav>"
    near = "<article><h2>Titel</h2><div><p><b>Huidige Collecte:</b> Doel</p></div></article>"
    assert describe_collecte(menu + near) == (
        "<div><p><b>Huidige Collecte:</b>Doel</p></div>"
    )
    gone = "<article><h2>Titel</h2><div>Nu: Doel</div></article>"
    assert describe_collecte(menu + gone) == gone


@pytest.mark.parametrize(
    ("answer", "roster", "expected"),
    [
        (
            {
                "werving": "<div class='new'><p>Deze week in Delft (1234 AB):</p>"
                "<h4>Goed Doel</h4><p>Buurt: Voorhof BU00000000-0</p></div>"
            },
            "werving",
            "<h4>Goed Doel</h4>",
        ),
        (
            {"search_text": '[{"postcode": "1234AB", "buurt": "BU00000000"}]'},
            "werving",
            "[{postcode: str, buurt: str}]",
        ),
        ({"search_text": '{"1234AB": "BU00000000"}'}, "werving", "{***: str}"),
        (
            {"search_text": "<html><body><h1>Onderhoud Delft</h1></body></html>"},
            "werving",
            "<h1>Onderhoud ***</h1>",
        ),
        (
            {
                "collecte_text": "<article><h2>Collecterooster Delft</h2>"
                "<div>Deze week: Goed Doel</div></article>"
            },
            "collecte",
            "<h2>Collecterooster ***</h2><div>Deze week: Goed Doel</div>",
        ),
    ],
)
async def test_diagnostics(hass, cbf, entry, caplog, answer, roster, expected):
    """The page is in the diagnostics until the next success."""
    cbf(**answer)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = getattr(entry.runtime_data, roster)
    await coordinator.async_refresh()

    result = await async_get_config_entry_diagnostics(hass, entry)
    assert expected in result[roster]["last_unreadable_page"]
    text = json.dumps(result, ensure_ascii=False).lower()
    assert not [secret for secret in SECRETS if secret in text]

    # One line in the log, also without personal data
    lines = [r.getMessage() for r in caplog.records if "not understood" in r.getMessage()]
    assert len(lines) == 1
    logged = " ".join(
        r.getMessage().lower()
        for r in caplog.records
        if r.name.startswith("custom_components.charity_checker") and r.levelname != "DEBUG"
    )
    assert not [secret for secret in SECRETS if secret in logged]

    cbf()
    await coordinator.async_refresh()
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result[roster]["last_unreadable_page"] is None
    assert result[roster]["last_success"] <= dt_util.utcnow().isoformat()
