"""Past/invalid date detection (deterministic - no LLM or network)."""
from datetime import date

import pytest

from agent.validation import RequestRejected, check_dates

TODAY = date(2026, 12, 1)

ALLOWED = [
    "trip to Goa",
    "Goa tomorrow",
    "last minute deal to Goa",
    "trip in December 2026",
    "trip on 20 December 2026",
    "fly on 1 Dec 2026",  # today is still valid
    "Paris in June 2027",
    "fly 5/1/2027",
    "fly 2027-03-15",
    "go Jan 3rd, 2027",
    "3rd January 2027",
    "leaving 28 Dec 2026 and returning 2 Jan 2027",
    "Bali next March",
    "Diwali 2027",
    "budget 2026 rupees",
    "trip for 10 days in April 2027",
    "Sept 2027 holiday",
    "September 15, 2027",
    "15 sept 2027",
    "29 Feb 2028 leap day trip",
    "Hindi: Goa jana hai 25 December 2026 ko",
]

DENIED = [
    "yesterday I wanted to go to Goa",
    "last week trip to Paris",
    "last month holiday in Bali",
    "last year vacation to Dubai",
    "went 3 days ago",
    "trip 2 weeks ago to Goa",
    "plan trip 10 March 2026",
    "trip on March 10, 2026",
    "fly 2025-12-01",
    "fly 30/11/2026",
    "trip in November 2026",
    "Nov 2026 holiday",
    "Paris in June 2025",
    "fly 31 Feb 2027",
    "fly 2027-02-30",
    "fly 31/04/2027",
    "fly 32 January 2027",
    "fly 29 Feb 2027",
    "fly 1 Jan 2020",
    "return on 5/1/2020",
]


@pytest.mark.parametrize("text", ALLOWED)
def test_allows_present_and_future_dates(text):
    check_dates(text, TODAY)  # must not raise


@pytest.mark.parametrize("text", DENIED)
def test_rejects_past_or_invalid_dates(text):
    with pytest.raises(RequestRejected):
        check_dates(text, TODAY)


def test_rejection_message_names_todays_date():
    with pytest.raises(RequestRejected, match="01 Dec 2026"):
        check_dates("trip on 10 March 2026", TODAY)


def test_past_month_message_mentions_month_is_past():
    with pytest.raises(RequestRejected, match="month is in the past"):
        check_dates("trip in June 2025", TODAY)
