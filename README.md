<p align="center"><img src="assets/banner.svg" alt="MarketPulse AI by ZubairLabs" width="100%"></p>

<p align="center">
  <a href="https://github.com/muhammadzubair-data/marketpulse-ai-live-market-intelligence/actions"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/muhammadzubair-data/marketpulse-ai-live-market-intelligence/ci.yml?branch=main&label=tests"></a>
  <img alt="Python" src="https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white">
  <img alt="Streamlit" src="https://img.shields.io/badge/built%20with-Streamlit-FF4B4B?logo=streamlit&logoColor=white">
  <img alt="Plotly" src="https://img.shields.io/badge/charts-Plotly-3F4F75?logo=plotly&logoColor=white">
  <img alt="No paid APIs" src="https://img.shields.io/badge/APIs-free%20%26%20public-22c55e">
  <a href="https://marketpulse-ai-zubairlabs.streamlit.app/"><img alt="Live demo" src="https://img.shields.io/badge/live%20demo-Streamlit-FF4B4B?logo=streamlit&logoColor=white"></a>
</p>

# MarketPulse AI | ZubairLabs

**Live demo: [marketpulse-ai-zubairlabs.streamlit.app](https://marketpulse-ai-zubairlabs.streamlit.app/)**

**Near-real-time cryptocurrency analytics** built on public exchange candle data. The app **polls** public REST endpoints on a configurable interval while a dashboard session is open. It is **not** a continuous WebSocket stream and not a persistent backend service. No credentials, no paid APIs, no trading.

## Features
- **Genuine market data only.** If every provider fails, an error is shown. Synthetic data is never substituted.
- **Bitcoin, Ethereum and Solana** selection.
- **Interactive candlestick chart** with MA20 / MA50, volume with volume MA, and anomaly markers.
- **KPI cards:** price, window change, 1-minute return, 30-minute volatility, window high/low, anomaly count.
- **Data-status badges** that separate live polling, delayed/stale data, and completed 1-minute candles.
- **Freshness handling:** last successful update time, stale-data warning after 180 s, and, on provider failure, the last real data fetched is shown clearly marked as not live.
- **Configurable auto-refresh** (15 / 30 / 60 / 120 s), dark and light themes, responsive layout.
- **Downloadable CSV report** with provenance header (symbol, provider, quote currency, timestamp).

## Screenshots
Captured from the deployed app on 29 Nov 2026. Binance returned HTTP 451 from the Streamlit Cloud region, so these show the labelled Coinbase fallback.

![Bitcoin dashboard, dark theme](assets/screenshots/01-desktop-dark-bitcoin.jpg)
![Candlestick, moving averages and volume](assets/screenshots/02-candlestick-volume.jpg)
![Anomaly table and CSV export](assets/screenshots/03-anomalies-export.jpg)
![Ethereum, dark theme](assets/screenshots/04-ethereum-dark.jpg)
![Solana, light theme](assets/screenshots/05-solana-light.jpg)
<p align="center"><img src="assets/screenshots/06-mobile-width.jpg" alt="Mobile-width layout" width="360"></p>

## Architecture
```mermaid
flowchart LR
  A[Binance Spot public klines] -->|primary| C
  B[Coinbase Exchange public candles] -->|fallback, labelled| C
  C[Closed-candle ingestion<br/>timeout, retries, rate-limit handling] --> D[Validation]
  D --> E[Rolling statistics<br/>returns, MA, volatility, z-score]
  E --> F[Streamlit dashboard<br/>cached, auto-refresh]
  F --> G[CSV report]
```

## Live data ingestion workflow
1. `fetch()` tries **Binance Spot** first. Binance blocks some regions (HTTP 451/403), which is common on US cloud hosts.
2. On failure it falls back to **Coinbase Exchange** public candles. The dashboard always labels which provider and quote currency (USDT or USD) is in use.
3. Each request has an 8 s timeout, up to 3 attempts with exponential backoff, and honours `Retry-After` on HTTP 429/418. Region blocks are not retried.
4. Only **closed** one-minute candles are kept. The in-progress minute is dropped, rows are de-duplicated and sorted by time.
5. Results are cached for 20 s (`st.cache_data`) so refreshes and multiple viewers do not hammer the APIs.

## API documentation
| Provider | Endpoint | Used for |
|---|---|---|
| Binance Spot | `GET https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=240` | Primary: last 240 one-minute candles |
| Coinbase Exchange | `GET https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=60&start=…&end=…` | Fallback: last 240 one-minute candles. An explicit start/end window is sent because Coinbase's CDN caches identical URLs for up to 5 minutes |

Internal API (`core.py`): `fetch(symbol) -> Result(data, provider, quote, fetched_at)`, `analyze(df)`, `freshness(df)`, `report_csv(...)`.
Provider terms apply; check each provider's API terms before commercial use.

## Statistical methodology
- **Return:** percentage change of close vs previous close.
- **Moving averages:** simple 20- and 50-period means of close.
- **Volatility:** standard deviation of the last 30 one-minute returns, **not annualized**.
- **Anomaly flag:** absolute z-score above 3, where each return is compared with the mean and standard deviation of the **previous** 30 returns, so there is no look-ahead. Flat windows (zero deviation) yield no flag.
- No predictive model and no trading recommendations.

## Technology stack
Python 3.11 · Streamlit · pandas · Plotly · requests · pytest · GitHub Actions

## Installation
```sh
git clone https://github.com/muhammadzubair-data/marketpulse-ai-live-market-intelligence.git
cd marketpulse-ai-live-market-intelligence
pip install -r requirements.txt
python -m pytest -q
streamlit run app.py
```

## Automated testing
`python -m pytest -q` runs 23 deterministic tests with no network access: return, MA, volatility and anomaly maths, look-ahead safety, input validation, Binance and Coinbase payload parsing, closed-candle filtering, retry limits, `Retry-After` handling, region-block handling, provider fallback, no-synthetic-data guarantee, freshness flags, CSV provenance, and Streamlit `AppTest` rendering for both success and failure paths. Latest CI status is shown by the badge above.

## Deployment
Deployed on Streamlit Community Cloud (Python 3.11, main file `app.py`) at https://marketpulse-ai-zubairlabs.streamlit.app/. On Streamlit Cloud, Binance currently answers HTTP 451 (region restriction), so the app serves Coinbase Exchange data and says so on screen. Verify that at least one provider is reachable from your deployment region.

## Known limitations
- Polling, not streaming; data is as fresh as the last successful poll plus provider latency.
- Binance may be unavailable from some regions; the Coinbase fallback quotes in USD rather than USDT, so prices differ slightly.
- One-minute window of about 4 hours (240 candles); statistics are descriptive, not predictive.
- Statistical anomaly flags are not trading signals. **Not investment advice.**

## Author
**Muhammad Zubair** · ZubairLabs · [zubairlabs.com](https://zubairlabs.com) · [LinkedIn](https://www.linkedin.com/in/xubbiofficial/) · [Upwork](https://www.upwork.com/freelancers/xubbiofficial)
