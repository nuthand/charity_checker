"""Test the parsers and helpers."""
from datetime import date, time

import pytest

from custom_components.charity_checker.api import (
    CbfError,
    CharityStatus,
    PageChangedError,
    PostalCodeNotFoundError,
    parse_collecte,
    parse_quarter_code,
    parse_werving,
)
from custom_components.charity_checker.config_flow import load_gemeenten
from custom_components.charity_checker.const import (
    current_gemeente,
    refresh_delay,
    refresh_times,
    roster_year,
)

from .conftest import MAINTENANCE, TABLE, WERVING, WERVING_NONE, collecte, search


def test_werving():
    """The names are in h5, whatever the classes are."""
    assert parse_werving(WERVING).items == ["Goed Doel"]
    assert parse_werving(WERVING.replace("row", "other")).text == "Goed Doel"
    two = WERVING.replace("</h5>", "</h5><h5> Ander\n Doel </h5>")
    assert parse_werving(two).text == "Goed Doel | Ander Doel"
    none = parse_werving(WERVING_NONE)
    assert (none.status, none.text) == (CharityStatus.NONE_KNOWN, "-")


@pytest.mark.parametrize(
    "page",
    [
        "",
        MAINTENANCE,
        f"<p>Er kan worden aangebeld door:</p><h4>Goed Doel</h4>{TABLE}",
        f"<p>Deze week in uw buurt:</p><h4>Goed Doel</h4>{TABLE}",
    ],
)
def test_werving_unusable(page):
    """Anything else is an error and not "nobody"."""
    with pytest.raises(CbfError):
        parse_werving(page)


@pytest.mark.parametrize(
    ("value", "status", "text"),
    [
        ("-", "none_known", "-"),
        ("", "none_known", "-"),
        ("vrij periode", "free_period", "vrij periode"),
        ("Goed Doel", "reserved", "Goed Doel"),
        ("<a>Goed Doel</a>", "reserved", "Goed Doel"),
        ("<a>Een</a>, <a>Twee</a>", "reserved", "Een | Twee"),
        ("<a>Een</a><span>Stichting Twee</span>", "reserved", "Een | Stichting Twee"),
        ("<div>Een</div>\n<div>Twee</div>", "reserved", "Een | Twee"),
        ("<!--[--><a>Een</a><!--]--><a>Een</a>", "reserved", "Een"),
        ("<p>vrij periode</p><p>Stichting Twee</p>", "reserved", "Stichting Twee"),
        ("Jansen, De Vries en Zonen", "reserved", "Jansen, De Vries en Zonen"),
    ],
)
def test_collecte(value, status, text):
    """Plain text and links are both understood."""
    data = parse_collecte(collecte(value))
    assert (data.status, data.text) == (status, text)


def test_collecte_gemeente():
    """An unknown municipality gives the national roster."""
    for value in ("-", "vrij periode", "Goed Doel"):
        page = f"<h1>Collecterooster</h1><div>{{}}</div>{collecte(value)}"
        assert parse_collecte(page.format("Collecterooster Delft")).gemeente_known
        data = parse_collecte(page.format("Landelijk collecterooster"))
        assert not data.gemeente_known
        assert data.text == value


def test_collecte_missing():
    """A page without current collection gives None."""
    assert parse_collecte(MAINTENANCE) is None


def test_quarter_code():
    """Only the exact postal code counts."""
    assert parse_quarter_code(search(), "1234AB") == "BU00000000-0"
    for body in ("[]", search("1234AC")):
        with pytest.raises(PostalCodeNotFoundError):
            parse_quarter_code(body, "1234AB")
    renamed = '[{"postalCode": "1234AB", "quarterCode": "BU00000000"}]'
    for body in ("<html>", "{}", '["1234AB"]', renamed):
        with pytest.raises(PageChangedError):
            parse_quarter_code(body, "1234AB")


@pytest.mark.parametrize(
    ("first", "hours"),
    [
        (time(8, 0), [8, 12, 16]),
        (time(7, 30), [7, 11, 15]),
        (time(10, 0), [10, 14, 18]),
        (time(10, 1), [10, 14]),
        (time(21, 0), [21]),
        (time(0, 0), [0, 4, 8, 12, 16]),
    ],
)
def test_refresh_hours(first, hours):
    """Every 4 hours, not later than 18:00."""
    assert refresh_times(first) == [time(hour, first.minute) for hour in hours]


def test_refresh_delay():
    """The delay is fixed per installation and spread over 30 minutes."""
    delays = [refresh_delay(f"entry {i}") for i in range(3000)]
    assert delays == [refresh_delay(f"entry {i}") for i in range(3000)]
    assert 0 <= min(delays) and max(delays) < 1800
    per_minute = [sum(d // 60 == minute for d in delays) for minute in range(30)]
    assert min(per_minute) > 50 and max(per_minute) < 150

    assert refresh_times(time(8, 45), 1205) == [
        time(9, 5, 5), time(13, 5, 5), time(17, 5, 5),
    ]
    assert refresh_times(time(23, 50), 1200) == [time(0, 10)]


@pytest.mark.parametrize(
    ("day", "year"),
    [
        (date(2026, 12, 31), 2026),
        (date(2027, 1, 2), 2026),
        (date(2027, 1, 3), 2027),
        (date(2027, 12, 31), 2027),
        (date(2028, 1, 1), 2027),
    ],
)
def test_roster_year(day, year):
    """Weeks run from Sunday to Saturday and belong to the year they start in."""
    assert roster_year(day) == year


def test_gemeenten():
    """The typing error is repaired and Wijdemeren disappears in 2027."""
    old, new = date(2026, 12, 31), date(2027, 1, 1)
    assert current_gemeente("loser", old) == "losser"
    assert current_gemeente("wijdemeren", old) == "wijdemeren"
    assert current_gemeente("wijdemeren", new) == "hilversum"
    assert len(load_gemeenten(old)) == 342
    assert load_gemeenten(old)["losser"] == "Losser"
    assert "wijdemeren" not in load_gemeenten(new)
