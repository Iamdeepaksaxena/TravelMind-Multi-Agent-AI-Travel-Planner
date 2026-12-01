"""Destination -> currency mapping and the exchange-rate client (network mocked)."""
import pytest

from common.custom_exceptions import CustomException
from tools import currency_tool
from tools.currency_tool import convert_currency, currency_for_destination


@pytest.mark.parametrize(
    "destination, code",
    [
        ("dubai", "AED"), ("Dubai", "AED"), ("abu dhabi", "AED"), ("tokyo", "JPY"), ("japan", "JPY"),
        ("singapore", "SGD"), ("bangkok", "THB"), ("thailand", "THB"), ("bali", "IDR"),
        ("london", "GBP"), ("uk", "GBP"), ("paris", "EUR"), ("rome", "EUR"), ("europe", "EUR"),
        ("new york", "USD"), ("sydney", "AUD"), ("istanbul", "TRY"), ("maldives", "MVR"),
        ("kathmandu", "NPR"), ("cape town", "ZAR"), ("seoul", "KRW"), ("hong kong", "HKD"),
    ],
)
def test_known_destinations(destination, code):
    assert currency_for_destination(destination) == code


@pytest.mark.parametrize("destination", ["", None, "somewhere unknown", "xyzzy"])
def test_unknown_destination_uses_default(destination):
    assert currency_for_destination(destination) == "USD"
    assert currency_for_destination(destination, default="EUR") == "EUR"


def test_destination_inside_longer_text():
    assert currency_for_destination("a trip to dubai marina") == "AED"


class FakeResponse:
    def __init__(self, payload=None, bad_json=False):
        self.payload, self.bad_json = payload, bad_json

    def json(self):
        if self.bad_json:
            raise ValueError("not json")
        return self.payload


OK = {"result": "success", "rates": {"USD": 0.012, "AED": 0.044}}


def test_convert_currency_success(monkeypatch):
    monkeypatch.setattr(currency_tool.requests, "get", lambda *a, **k: FakeResponse(OK))
    result = convert_currency(1000, "inr", "usd")
    assert result == {
        "amount": 1000, "from_currency": "INR", "to_currency": "USD",
        "exchange_rate": 0.012, "converted_amount": 12.0,
    }


def test_unknown_target_currency_is_an_error(monkeypatch):
    monkeypatch.setattr(currency_tool.requests, "get", lambda *a, **k: FakeResponse(OK))
    with pytest.raises(CustomException, match="not found"):
        convert_currency(1, "INR", "ZZZ")


def test_api_error_payload_is_an_error_and_not_retried(monkeypatch):
    calls = []
    monkeypatch.setattr(
        currency_tool.requests, "get",
        lambda *a, **k: calls.append(1) or FakeResponse({"result": "error", "error-type": "unsupported-code"}),
    )
    with pytest.raises(CustomException, match="unsupported-code"):
        convert_currency(1, "XXX", "USD")
    assert len(calls) == 1


def test_invalid_json_is_an_error(monkeypatch):
    monkeypatch.setattr(currency_tool.requests, "get", lambda *a, **k: FakeResponse(bad_json=True))
    with pytest.raises(CustomException, match="invalid JSON"):
        convert_currency(1, "INR", "USD")


def test_network_failures_are_retried_then_reported(monkeypatch):
    calls = []

    def boom(*args, **kwargs):
        calls.append(1)
        raise currency_tool.requests.exceptions.ConnectionError("down")

    monkeypatch.setattr(currency_tool.requests, "get", boom)
    monkeypatch.setattr(currency_tool.time, "sleep", lambda s: None)
    with pytest.raises(CustomException, match="after retries"):
        convert_currency(1, "INR", "USD")
    assert len(calls) == currency_tool.MAX_RETRIES


def test_recovers_after_a_transient_failure(monkeypatch):
    attempts = []

    def flaky(*args, **kwargs):
        attempts.append(1)
        if len(attempts) < 2:
            raise currency_tool.requests.exceptions.Timeout("slow")
        return FakeResponse(OK)

    monkeypatch.setattr(currency_tool.requests, "get", flaky)
    monkeypatch.setattr(currency_tool.time, "sleep", lambda s: None)
    assert convert_currency(1, "INR", "AED")["converted_amount"] == 0.044
    assert len(attempts) == 2
