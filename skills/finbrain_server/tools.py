"""MCP tools that expose finbrain-server analytics not covered elsewhere."""

import json
from typing import Any
from urllib.parse import quote

from langchain_core.tools import tool

from clients.finbrain_server.client import (
    FinbrainServerClient,
    get_finbrain_server_client,
)
from clients.finbrain_server.errors import FinbrainServerError

TICKER_SAFE_CHARACTERS = "^=."


def _client_for_tools() -> FinbrainServerClient:
    """Return the shared finbrain-server client.

    Returns
    -------
    FinbrainServerClient
        Client used by every tool in this module.
    """
    return get_finbrain_server_client()


def _call_server(
    method: str,
    path: str,
    params: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
) -> str:
    """Call finbrain-server and serialize the outcome for the model.

    Parameters
    ----------
    method : str
        HTTP method, ``GET`` or ``POST``.
    path : str
        Path of the endpoint, starting with ``/api/v1``.
    params : dict[str, Any] | None
        Query string parameters for GET requests.
    body : dict[str, Any] | None
        JSON body for POST requests.

    Returns
    -------
    str
        JSON document with the server answer, or with an ``error`` key
        when the call fails. Failures never raise to the MCP client.

    Example
    -------
    >>> _call_server("GET", "/api/v1/health")
    """
    try:
        client = _client_for_tools()
        if method == "GET":
            result = client.get(path, params)
        else:
            result = client.post(path, body or {})
    except FinbrainServerError as error:
        return json.dumps({"error": str(error)})
    return json.dumps(result, ensure_ascii=False)


def _clean_ticker(ticker: str) -> str:
    """Strip spaces from a ticker and reject an empty one.

    Parameters
    ----------
    ticker : str
        Yahoo Finance ticker, such as ``PETR4.SA`` or ``^BVSP``.

    Returns
    -------
    str
        The ticker without surrounding spaces.

    Raises
    ------
    ValueError
        When the ticker is empty after removing the spaces.
    """
    cleaned = ticker.strip()
    if not cleaned:
        raise ValueError("The ticker must not be empty.")
    return cleaned


def _asset_path(ticker: str, resource: str) -> str:
    """Build the path of an asset resource with a URL-safe ticker.

    Parameters
    ----------
    ticker : str
        Yahoo Finance ticker, already validated.
    resource : str
        Resource name placed after the ticker, such as ``risk``.

    Returns
    -------
    str
        Path such as ``/api/v1/assets/PETR4.SA/risk``.
    """
    encoded = quote(ticker, safe=TICKER_SAFE_CHARACTERS)
    return f"/api/v1/assets/{encoded}/{resource}"


def _input_error(error: ValueError) -> str:
    """Serialize an input validation error for the model.

    Parameters
    ----------
    error : ValueError
        Validation error raised while preparing the request.

    Returns
    -------
    str
        JSON document with an ``error`` key.
    """
    return json.dumps({"error": str(error)})


@tool
def get_asset_indicators(ticker: str, period: str = "6mo") -> str:
    """Bollinger Bands, ATR, ADX, directional and stochastic indicators.

    The values are computed by finbrain-server for one asset.

    Parameters: ticker in Yahoo Finance format (e.g. 'PETR4.SA', 'AAPL');
    period such as '3mo', '6mo' or '1y'.
    """
    try:
        path = _asset_path(_clean_ticker(ticker), "indicators")
    except ValueError as error:
        return _input_error(error)
    return _call_server("GET", path, params={"period": period})


@tool
def get_asset_risk_metrics(
    ticker: str,
    period: str = "1y",
    risk_free: float = 0.0,
    benchmark: str = "^BVSP",
) -> str:
    """Risk and performance metrics of one asset.

    Covers volatility, drawdown, risk-adjusted ratios and beta against a
    benchmark. The values are computed by finbrain-server.

    Parameters: ticker in Yahoo Finance format; period such as '1y';
    risk_free as an annual rate (0.1 means 10%); benchmark ticker used
    for beta, default '^BVSP' (Ibovespa).
    """
    try:
        path = _asset_path(_clean_ticker(ticker), "risk")
    except ValueError as error:
        return _input_error(error)
    return _call_server(
        "GET",
        path,
        params={
            "period": period,
            "risk_free": risk_free,
            "benchmark": benchmark,
        },
    )


@tool
def get_portfolio_risk(
    positions: list[dict[str, Any]],
    period: str = "1y",
    risk_free: float = 0.0,
    benchmark: str = "^BVSP",
) -> str:
    """Risk and performance metrics of a portfolio.

    Computed by finbrain-server.

    Parameters: positions is a list of objects with 'ticker' (Yahoo
    Finance format) and 'weight' (fraction between 0 and 1), e.g.
    [{"ticker": "PETR4.SA", "weight": 0.6},
     {"ticker": "VALE3.SA", "weight": 0.4}];
    period such as '1y'; risk_free as an annual rate; benchmark ticker.
    """
    body = {
        "positions": positions,
        "period": period,
        "risk_free": risk_free,
        "benchmark": benchmark,
    }
    return _call_server("POST", "/api/v1/portfolio/risk", body=body)


@tool
def get_ibov_last() -> str:
    """Last traded value of the Ibovespa index, from finbrain-server."""
    return _call_server("GET", "/api/v1/indices/ibov/last")


@tool
def get_market_dashboard(tickers: str = "", period: str = "1y") -> str:
    """Watchlist quotes and Brazilian rates in one request.

    Served by finbrain-server.

    Parameters: tickers is a comma-separated list of Yahoo Finance tickers
    (up to 20), e.g. 'PETR4.SA,VALE3.SA,^BVSP'. Leave it empty to use the
    server default watchlist. period such as '1y'.
    """
    params = {"period": period}
    if tickers.strip():
        params["tickers"] = tickers.strip()
    return _call_server("GET", "/api/v1/dashboard", params=params)


@tool
def get_brazil_macro_summary() -> str:
    """Latest Selic rate, CDI, 12-month IPCA and real interest rate.

    Served by finbrain-server.
    """
    return _call_server("GET", "/api/v1/macro/brasil/summary")


@tool
def list_bcb_series() -> str:
    """List the Central Bank of Brazil series that can be read.

    Use it to find the series name before calling get_bcb_series.
    Served by finbrain-server.
    """
    return _call_server("GET", "/api/v1/macro/brasil/series")


@tool
def simulate_asset_garch(
    ticker: str,
    horizon_days: int = 126,
    n_paths: int = 500,
    history_period: str = "2y",
    seed: int | None = None,
) -> str:
    """Simulate future prices of a real asset with a GARCH(1,1) model.

    The model is fitted on the asset history by finbrain-server.

    Parameters: ticker in Yahoo Finance format; horizon_days is the number
    of trading days to simulate (default 126); n_paths is the number of
    simulated paths (default 500); history_period is the history used to
    fit the model (default '2y'); seed makes the result reproducible.
    """
    try:
        cleaned_ticker = _clean_ticker(ticker)
    except ValueError as error:
        return _input_error(error)
    body = {
        "ticker": cleaned_ticker,
        "horizon_days": horizon_days,
        "n_paths": n_paths,
        "history_period": history_period,
    }
    if seed is not None:
        body["seed"] = seed
    return _call_server(
        "POST",
        "/api/v1/simulations/garch/asset",
        body=body,
    )


@tool
def get_fundamental_analysis_with_peers(
    ticker: str,
    frequency: str = "annual",
    periods: int = 4,
    peers: str = "",
) -> str:
    """Fundamental analysis of a company compared with its peers.

    Computed by finbrain-server.

    Parameters: ticker in Yahoo Finance format; frequency 'annual' or
    'quarterly'; periods is the number of periods to compare (default 4);
    peers is an optional comma-separated list of peer tickers, e.g.
    'ITUB4.SA,BBDC4.SA'. Leave it empty to let the server choose them.
    """
    try:
        cleaned_ticker = _clean_ticker(ticker)
    except ValueError as error:
        return _input_error(error)
    body = {
        "ticker": cleaned_ticker,
        "frequency": frequency,
        "periods": periods,
    }
    peer_list = [item.strip() for item in peers.split(",") if item.strip()]
    if peer_list:
        body["peers"] = peer_list
    return _call_server("POST", "/api/v1/analysis/fundamental", body=body)


FINBRAIN_SERVER_TOOLS = [
    get_asset_indicators,
    get_asset_risk_metrics,
    get_portfolio_risk,
    get_ibov_last,
    get_market_dashboard,
    get_brazil_macro_summary,
    list_bcb_series,
    simulate_asset_garch,
    get_fundamental_analysis_with_peers,
]
