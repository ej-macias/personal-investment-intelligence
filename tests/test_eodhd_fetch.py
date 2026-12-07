from datetime import date

import httpx
import pytest

from invest_intel.ingestion.eodhd import BASE_URL, fetch_available

TODAY = date(2026, 12, 7)
START = date(2026, 12, 1)
PRICE = {"date": "2026-12-04", "close": 100.0}


def _client(statuses: dict[str, int]) -> httpx.Client:
    def respond(request: httpx.Request) -> httpx.Response:
        status = statuses[request.url.path.rsplit("/", 1)[-1]]
        return httpx.Response(status, json=[PRICE] if status == 200 else {})

    return httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(respond))


def test_an_unknown_symbol_is_skipped_and_the_others_still_load():
    with _client({"BTC-EUR.CC": 200, "ETH-EUR.CC": 404}) as client:
        rows, not_found = fetch_available(
            client, [("ETH-EUR.CC", START), ("BTC-EUR.CC", START)], TODAY
        )
    assert rows == [("BTC-EUR.CC", "2026-12-04", PRICE)]
    assert not_found == 1


def test_other_errors_still_stop_the_fetch():
    with _client({"BTC-EUR.CC": 401}) as client, pytest.raises(httpx.HTTPStatusError):
        fetch_available(client, [("BTC-EUR.CC", START)], TODAY)
