import json
from typing import Any

import httpx
import pytest

from skills.finbrain_server import tools as finbrain_tools
from clients.finbrain_server.client import FinbrainServerClient
from clients.finbrain_server.token_provider import StaticTokenProvider


@pytest.fixture
def captured_requests(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    client = FinbrainServerClient(
        "https://fb.test",
        StaticTokenProvider(None),
        transport=httpx.MockTransport(handler),
    )
    monkeypatch.setattr(
        finbrain_tools,
        "get_finbrain_server_client",
        lambda: client,
    )
    return requests


def _invoke(tool_object: Any, arguments: dict[str, Any]) -> Any:
    return json.loads(tool_object.invoke(arguments))


def test_asset_indicators_calls_the_indicators_endpoint(
    captured_requests: list[httpx.Request],
) -> None:
    result = _invoke(
        finbrain_tools.get_asset_indicators,
        {"ticker": "PETR4.SA", "period": "3mo"},
    )

    assert result == {"ok": True}
    assert captured_requests[0].url.path == "/api/v1/assets/PETR4.SA/indicators"
    assert captured_requests[0].url.params["period"] == "3mo"


def test_asset_path_keeps_index_tickers_readable(
    captured_requests: list[httpx.Request],
) -> None:
    _invoke(finbrain_tools.get_asset_risk_metrics, {"ticker": "^BVSP"})

    assert captured_requests[0].url.path == "/api/v1/assets/^BVSP/risk"


def test_asset_risk_sends_period_risk_free_and_benchmark(
    captured_requests: list[httpx.Request],
) -> None:
    _invoke(
        finbrain_tools.get_asset_risk_metrics,
        {
            "ticker": "VALE3.SA",
            "period": "2y",
            "risk_free": 0.1,
            "benchmark": "^GSPC",
        },
    )

    params = captured_requests[0].url.params
    assert params["period"] == "2y"
    assert params["risk_free"] == "0.1"
    assert params["benchmark"] == "^GSPC"


@pytest.mark.parametrize(
    "tool_name",
    [
        "get_asset_indicators",
        "get_asset_risk_metrics",
        "get_fundamental_analysis_with_peers",
        "simulate_asset_garch",
    ],
)
def test_blank_ticker_is_rejected_without_calling_the_server(
    tool_name: str,
    captured_requests: list[httpx.Request],
) -> None:
    tool_object = next(
        item
        for item in finbrain_tools.FINBRAIN_SERVER_TOOLS
        if item.name == tool_name
    )

    result = _invoke(tool_object, {"ticker": "   "})

    assert "must not be empty" in result["error"]
    assert captured_requests == []


def test_portfolio_risk_posts_positions_and_parameters(
    captured_requests: list[httpx.Request],
) -> None:
    positions = [
        {"ticker": "PETR4.SA", "weight": 0.6},
        {"ticker": "VALE3.SA", "weight": 0.4},
    ]

    _invoke(finbrain_tools.get_portfolio_risk, {"positions": positions})

    request = captured_requests[0]
    assert request.method == "POST"
    assert request.url.path == "/api/v1/portfolio/risk"
    body = json.loads(request.content)
    assert body["positions"] == positions
    assert body["period"] == "1y"
    assert body["benchmark"] == "^BVSP"


def test_ibov_last_calls_the_index_endpoint(
    captured_requests: list[httpx.Request],
) -> None:
    _invoke(finbrain_tools.get_ibov_last, {})

    assert captured_requests[0].url.path == "/api/v1/indices/ibov/last"


def test_market_dashboard_omits_tickers_when_empty(
    captured_requests: list[httpx.Request],
) -> None:
    _invoke(finbrain_tools.get_market_dashboard, {"tickers": "  "})

    assert captured_requests[0].url.path == "/api/v1/dashboard"
    assert "tickers" not in captured_requests[0].url.params
    assert captured_requests[0].url.params["period"] == "1y"


def test_market_dashboard_sends_the_watchlist(
    captured_requests: list[httpx.Request],
) -> None:
    _invoke(
        finbrain_tools.get_market_dashboard,
        {"tickers": "PETR4.SA,VALE3.SA"},
    )

    assert captured_requests[0].url.params["tickers"] == "PETR4.SA,VALE3.SA"


def test_brazil_macro_summary_calls_the_summary_endpoint(
    captured_requests: list[httpx.Request],
) -> None:
    _invoke(finbrain_tools.get_brazil_macro_summary, {})

    assert captured_requests[0].url.path == "/api/v1/macro/brasil/summary"


def test_list_bcb_series_calls_the_series_endpoint(
    captured_requests: list[httpx.Request],
) -> None:
    _invoke(finbrain_tools.list_bcb_series, {})

    assert captured_requests[0].url.path == "/api/v1/macro/brasil/series"


def test_garch_simulation_posts_defaults_without_seed(
    captured_requests: list[httpx.Request],
) -> None:
    _invoke(finbrain_tools.simulate_asset_garch, {"ticker": "PETR4.SA"})

    body = json.loads(captured_requests[0].content)
    assert captured_requests[0].url.path == "/api/v1/simulations/garch/asset"
    assert body == {
        "ticker": "PETR4.SA",
        "horizon_days": 126,
        "n_paths": 500,
        "history_period": "2y",
    }


def test_garch_simulation_sends_seed_when_given(
    captured_requests: list[httpx.Request],
) -> None:
    _invoke(
        finbrain_tools.simulate_asset_garch,
        {"ticker": "PETR4.SA", "seed": 42},
    )

    assert json.loads(captured_requests[0].content)["seed"] == 42


def test_fundamental_analysis_splits_peers_and_drops_blanks(
    captured_requests: list[httpx.Request],
) -> None:
    _invoke(
        finbrain_tools.get_fundamental_analysis_with_peers,
        {"ticker": "ITUB4.SA", "peers": "BBDC4.SA, ,BBAS3.SA"},
    )

    body = json.loads(captured_requests[0].content)
    assert captured_requests[0].url.path == "/api/v1/analysis/fundamental"
    assert body["peers"] == ["BBDC4.SA", "BBAS3.SA"]


def test_fundamental_analysis_without_peers_omits_the_field(
    captured_requests: list[httpx.Request],
) -> None:
    _invoke(
        finbrain_tools.get_fundamental_analysis_with_peers,
        {"ticker": "ITUB4.SA"},
    )

    assert "peers" not in json.loads(captured_requests[0].content)


def test_server_failure_is_returned_as_an_error_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "upstream down"})

    client = FinbrainServerClient(
        "https://fb.test",
        StaticTokenProvider(None),
        transport=httpx.MockTransport(handler),
    )
    monkeypatch.setattr(
        finbrain_tools,
        "get_finbrain_server_client",
        lambda: client,
    )

    result = _invoke(finbrain_tools.get_ibov_last, {})

    assert "HTTP 503" in result["error"]
    assert "upstream down" in result["error"]


def test_tool_names_are_unique_and_do_not_clash_with_existing_tools() -> None:
    names = [item.name for item in finbrain_tools.FINBRAIN_SERVER_TOOLS]
    existing = {
        "collect_yfinance_data",
        "collect_fundamental_indicators",
        "collect_technical_indicators",
        "compare_assets",
        "get_bcb_series",
        "get_ptax_dolar_periodo",
        "get_market_expectations",
        "get_world_bank_indicator",
        "search_world_bank_indicator",
        "compare_countries_latest",
    }

    assert len(names) == len(set(names))
    assert existing.isdisjoint(names)
