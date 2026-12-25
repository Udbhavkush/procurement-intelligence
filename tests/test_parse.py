from datetime import date

import pytest

from procurement.ingest import parse


@pytest.mark.parametrize(
    "value", ["2023-07-05T00:00:00Z", "07/05/2023", "05-Jul-2023", "7/5/2023 12:00:00 AM"]
)
def test_dates_from_every_source_agree(value):
    assert parse.parse_date(value) == date(2023, 7, 5)


def test_blank_date_is_missing_but_garbage_is_an_error():
    assert parse.parse_date(" ") is None
    with pytest.raises(ValueError):
        parse.parse_date("soon")


def test_reference_key_ignores_punctuation_and_case():
    assert parse.reference_key("KE-MOH-34776-GO-RFB") == parse.reference_key("ke/moh 34776 go rfb")


@pytest.mark.parametrize("value", [None, "", "-", "1.2"])
def test_references_too_short_to_identify_a_tender_are_dropped(value):
    assert parse.reference_key(value) is None


NOTICE, DEADLINE = date(2023, 1, 1), date(2023, 2, 1)


@pytest.mark.parametrize(
    ("notice", "deadline", "signed", "expected"),
    [
        (NOTICE, DEADLINE, date(2023, 5, 1), ("usable", 120)),
        (NOTICE, None, date(2023, 5, 1), ("usable", 120)),
        (NOTICE, DEADLINE, None, ("no_contract", None)),
        (NOTICE, DEADLINE, date(2022, 12, 1), ("signed_before_notice", -31)),
        (NOTICE, DEADLINE, date(2023, 1, 20), ("signed_before_deadline", 19)),
        (DEADLINE, DEADLINE, date(2023, 5, 1), ("notice_after_deadline", 89)),
        (NOTICE, DEADLINE, date(2028, 1, 1), ("too_long", 1826)),
    ],
)
def test_duration_status(notice, deadline, signed, expected):
    assert parse.duration_status(notice, deadline, signed) == expected


def test_country_codes_match_the_governance_data():
    assert parse.country_code("ZR") == "CD"
    assert parse.country_code("", "Cote d'Ivoire") == "CI"
    assert parse.country_code("KE") == "KE"
    assert parse.country_code("", "Western Balkans") is None


def test_emails_are_removed_from_descriptions():
    assert parse.public_text("Send bids to a.person@moh.go.ke today") == (
        "Send bids to [email removed] today"
    )
