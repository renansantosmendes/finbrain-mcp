# FinBrain MCP

![Python](https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-0.139.2-009688?logo=fastapi&logoColor=white) ![uvicorn](https://img.shields.io/badge/uvicorn-0.51.0-499848) ![Langfuse](https://img.shields.io/badge/Langfuse-4.14.1-000000) ![pytest](https://img.shields.io/badge/pytest-8.4.1-0A9EDC?logo=pytest&logoColor=white) ![pandas](https://img.shields.io/badge/pandas-2.3.1-150458?logo=pandas&logoColor=white) ![yfinance](https://img.shields.io/badge/yfinance-1.5.1-400080) ![Vercel](https://img.shields.io/badge/Vercel-deploy-000000?logo=vercel&logoColor=white) ![GitHub Actions](https://img.shields.io/badge/GitHub_Actions-CI-2088FF?logo=githubactions&logoColor=white)

FinBrain is an **MCP (Model Context Protocol)** server that exposes a set of
financial analysis tools (skills) for stocks, cryptocurrencies and
macroeconomics, to any MCP-compatible client (AI agents, IDEs, deep agents,
and so on). The server is built on `FastMCP` (the official MCP SDK) and runs
as a **FastAPI** application, so it can run locally with `uvicorn` or as a
serverless function on **Vercel**.

In other words, FinBrain is not a traditional REST API with many business
routes. It is a single MCP endpoint (`/mcp`) where any client discovers and
calls the available tools using the MCP protocol (JSON-RPC over HTTP, with
Streamable HTTP transport).

## Contents

- [Architecture](#architecture)
- [Skills and available tools](#skills-and-available-tools)
- [Running locally](#running-locally)
- [Environment variables](#environment-variables)
- [Deployment](#deployment)
- [Observability (Langfuse)](#observability-langfuse)
- [Testing the server](#testing-the-server)
- [Code conventions](#code-conventions)
- [API documentation](#api-documentation)

## Architecture

```mermaid
flowchart TB
    client["MCP client<br/>(agents, IDEs, deep agents)"]
    subgraph app["FastAPI app: mcp_server.py"]
        fastmcp["FastMCP<br/>streamable_http_app"]
        mount["app.mount('/')"]
        lc["LANGCHAIN_TOOLS<br/>registered with mcp.tool(...)"]
        trace["Langfuse observe<br/>per tool call"]
    end
    subgraph skills["skills/NAME/tools.py"]
        stock["stock_analysis"]
        fund["fundamental_analysis"]
        tech["technical_analysis"]
        comp["asset_comparison"]
        mb["macro_brasil"]
        mg["macro_global"]
        fbs["finbrain_server"]
    end
    subgraph clients["clients/finbrain_server"]
        fbc["FinbrainServerClient<br/>GET and POST, error mapping"]
        auth["ServiceAccountTokenProvider<br/>login, refresh, cache"]
    end
    subgraph data["External data"]
        yahoo["Yahoo Finance<br/>(yfinance)"]
        bcb["Banco Central<br/>SGS, PTAX, Focus"]
        wb["World Bank<br/>(wbdata)"]
        fbserver["finbrain-server<br/>(/api/v1, Bearer token)"]
        authsvc["auth_service<br/>(/api/v1/auth)"]
    end

    client -->|"POST /mcp (JSON-RPC)"| mount --> fastmcp
    fastmcp --> lc --> trace
    trace --> stock & fund & tech & comp & mb & mg & fbs
    stock & fund & tech & comp --> yahoo
    mb --> bcb
    mg --> wb
    fbs --> fbc
    fbc --> auth
    fbc -->|"HTTPS"| fbserver
    auth -->|"login, refresh"| authsvc
```

- Each **skill** is a folder in `skills/` with a `tools.py` file that contains
  one or more functions decorated with `@tool` (from `langchain_core.tools`).
- `mcp_server.py` imports these functions and registers them in `FastMCP` with
  `mcp.tool(...)`, wrapping each call with Langfuse tracing.
- `FastMCP` builds an ASGI application (`streamable_http_app`) that is mounted
  at the root of the FastAPI application (`app.mount("/", mcp_asgi_app)`). This
  exposes the MCP protocol over **Streamable HTTP** at `/mcp`.
- There are no business REST routes (for example `/stocks` or `/crypto`). All
  capabilities are MCP *tools*, reached through the single `/mcp` endpoint. See
  [API documentation](#api-documentation).

## Skills and available tools

| Skill | Folder | What it does |
|---|---|---|
| Stock analysis | `skills/stock_analysis` | Real-time and historical price data from Yahoo Finance |
| Fundamental analysis | `skills/fundamental_analysis` | Fundamental indicators (P/E, P/B, ROE, net margin, dividend yield, and others) |
| Technical analysis | `skills/technical_analysis` | Moving averages, RSI and MACD calculated from price history |
| Asset comparison | `skills/asset_comparison` | Compares several tickers side by side |
| Brazil macroeconomics | `skills/macro_brasil` | Central Bank series (SGS), PTAX and market expectations (Focus survey) |
| Global macroeconomics | `skills/macro_global` | World Bank indicators, indicator search and country comparison |
| Cryptocurrencies (disabled) | `skills/cripto` | Price, candles (OHLCV) and order book via `ccxt`. Code kept, but outside the tool registry (`mcp_server.py`) and outside `requirements.txt` |
| Synthetic series (disabled) | `skills/synthetic_series` | Generates N synthetic price series with a GARCH(1,1) model (`arch`). Code kept, but outside the tool registry and outside `requirements.txt` |
| finbrain-server analytics | `skills/finbrain_server` | Tools that call `finbrain-server`: asset indicators and risk, portfolio risk, Ibovespa, market dashboard, Brazil macro summary, BCB series list, GARCH simulation of a real asset, fundamental analysis with peers. Uses the client in `clients/finbrain_server` |

The `finbrain-server` tools need the server URL and a token. See
[Environment variables](#environment-variables). Without a token they still
work when `finbrain-server` runs with authentication turned off, which is not
the case in production.

The two disabled skills were removed from the deployment because their
dependencies (`ccxt`, and `arch` with `scipy` and `statsmodels`) exceeded the
Vercel installation size limit. To enable them again, import and register their
tools in `LANGCHAIN_TOOLS` in `mcp_server.py`, and add the dependencies back to
`requirements.txt`. Their tests still run with `requirements-dev.txt`.

Each skill exposes one or more MCP *tools*. The full list of tools, their
parameters and return formats is documented in English in
[`docs/API.md`](docs/API.md). The project convention (code and technical
documentation in English, business-facing layer in Portuguese) is described in
[`AGENTS.md`](AGENTS.md).

## Running locally

Prerequisite: Python 3.11+.

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # Linux/Mac

pip install -r requirements.txt
cp .env.example .env          # fill in the Langfuse keys (optional)

python mcp_server.py
```

The server starts at `http://0.0.0.0:8000`, and the MCP endpoint is available at
`http://localhost:8000/mcp`.

## Environment variables

Set in `.env` (see `.env.example`):

| Variable | Required | Description |
|---|---|---|
| `LANGFUSE_PUBLIC_KEY` | No | Langfuse public key, used for tracing tool calls |
| `LANGFUSE_SECRET_KEY` | No | Langfuse secret key |
| `LANGFUSE_HOST` | No | Host of the Langfuse instance (cloud or self-hosted) |
| `FINBRAIN_SERVER_URL` | No | Base URL of `finbrain-server`. Default `https://finbrain-server.vercel.app` |
| `FINBRAIN_SERVER_TOKEN` | No | Static bearer token sent to `finbrain-server`. Takes precedence over the service account |
| `FINBRAIN_SERVICE_EMAIL` | No | E-mail of the service account that signs in to `auth_service` |
| `FINBRAIN_SERVICE_PASSWORD` | No | Password of the service account. Never commit it |
| `AUTH_SERVICE_URL` | No | Base URL of `auth_service`. Default `https://authservice-delta.vercel.app` |

The service account needs active access to the `finbrain` application in
`auth_service`. The server signs in with `application: "finbrain"`, keeps the
access token in memory, renews it with the refresh token before it expires,
and signs in again if the renewal fails. Without `FINBRAIN_SERVER_TOKEN` and
without the service account variables, requests are sent with no token.

Without these variables the server works normally; only the tool tracing is
disabled.

## Deployment

The project is ready for serverless deployment on **Vercel**:

- `api/index.py` imports the FastAPI app from `mcp_server.py` and exposes it as
  a serverless function.
- Vercel detects the FastAPI app automatically (zero-config) and routes all
  paths to it. **Do not** use `rewrites` in `vercel.json` for this. In projects
  with a detected backend framework, Vercel passes the rewrite destination as
  the internal request path. A rewrite `"/(.*)" -> "/api/index"` therefore sends
  every route to the app as `/api/index`, which breaks routing. This caused a
  production 404 on every route, including `/mcp`.
- `vercel.json` only sets `maxDuration: 30` seconds for the function
  (`functions["api/index.py"]`).
- Caches that would normally be written to the user directory (`wbdata`,
  `yfinance`) are redirected to `/tmp`, the only writable directory in
  serverless runtimes such as Vercel.

```mermaid
flowchart LR
    push["git push"] --> vercel["Vercel: zero-config FastAPI detection"]
    vercel --> fn["Function api/index.py<br/>maxDuration 30 s"]
    fn --> routes["All paths routed to the app<br/>(no rewrites)"]
    fn --> tmp["Caches in /tmp<br/>(wbdata, yfinance)"]
    routes --> mcp["/mcp"]
```

Deploy with `vercel --prod`, or through the Git integration with the repository.

## Observability (Langfuse)

All tools are automatically instrumented with [Langfuse](https://langfuse.com/)
through the `observe` decorator. Each tool call creates an observation of type
`tool`, flushed synchronously at the end of the execution. This matters in
serverless environments, where the process can end right after the response.

## Testing the server

The script `list_mcp_tools.py` connects to an MCP server (local or remote) and
lists its tools:

```bash
python list_mcp_tools.py                                   # uses the production deployment
python list_mcp_tools.py http://localhost:8000/mcp          # uses the local server
```

Unit tests (`pytest`) cover the skills that have their own logic beyond direct
calls to external APIs, such as `skills/synthetic_series`:

```bash
pip install -r requirements-dev.txt   # installs requirements.txt + pytest
python -m pytest tests/
```

`pytest` is kept in `requirements-dev.txt`, so it is not deployed to Vercel,
which uses only `requirements.txt`.

## Code conventions

Naming, language, docstring and skill structure conventions are defined in
[`AGENTS.md`](AGENTS.md). In short: **code in English, business layer in
Portuguese**. Function, variable and docstring names are in English. Any layer
meant for the people who operate the agent day to day is in Portuguese.

## API documentation

The full technical documentation of the HTTP endpoint and of all MCP tools
(name, parameters, types and return values) is in [`docs/API.md`](docs/API.md),
written in English.
