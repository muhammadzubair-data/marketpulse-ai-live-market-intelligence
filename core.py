"""MarketPulse AI core: public market-data ingestion and statistics.

Only public, unauthenticated, free endpoints are used. Data is never
synthesised: if every provider fails, ProviderError is raised.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

import pandas as pd
import requests

SYMBOLS = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT']
NAMES = {'BTCUSDT': 'Bitcoin', 'ETHUSDT': 'Ethereum', 'SOLUSDT': 'Solana'}
COINBASE_PRODUCTS = {'BTCUSDT': 'BTC-USD', 'ETHUSDT': 'ETH-USD', 'SOLUSDT': 'SOL-USD'}

BINANCE_URL = 'https://api.binance.com/api/v3/klines'
COINBASE_URL = 'https://api.exchange.coinbase.com/products/{product}/candles'

TIMEOUT = 8          # seconds per request
MAX_ATTEMPTS = 3     # bounded retries per provider
BACKOFF = 0.8        # seconds, doubled each retry
STALE_AFTER = 180    # seconds since last closed candle before a stale warning
USER_AGENT = 'MarketPulseAI-ZubairLabs/1.0 (+https://zubairlabs.com)'

COLUMNS = ['time', 'open', 'high', 'low', 'close', 'volume']


class ProviderError(RuntimeError):
    """Raised when a market-data provider cannot deliver valid candles."""


@dataclass
class Result:
    data: pd.DataFrame
    provider: str
    quote: str
    fetched_at: pd.Timestamp
    errors: list = field(default_factory=list)  # failures of providers tried earlier


def _get_json(url, params, session=None, sleep=time.sleep):
    """GET with timeout, bounded retries, exponential backoff and rate-limit handling."""
    http = session or requests
    last = None
    for attempt in range(MAX_ATTEMPTS):
        try:
            r = http.get(url, params=params, timeout=TIMEOUT, headers={'User-Agent': USER_AGENT})
            if r.status_code in (418, 429):
                wait = min(float(r.headers.get('Retry-After', BACKOFF * 2 ** attempt)), 10)
                last = ProviderError(f'Rate limited (HTTP {r.status_code})')
                if attempt < MAX_ATTEMPTS - 1:
                    sleep(wait)
                continue
            if r.status_code == 451 or r.status_code == 403:
                raise ProviderError(f'Access restricted from this region (HTTP {r.status_code})')
            r.raise_for_status()
            return r.json()
        except ProviderError:
            raise
        except (requests.Timeout, requests.ConnectionError) as e:
            last = ProviderError(f'Network error: {type(e).__name__}')
        except (requests.HTTPError, ValueError) as e:
            last = ProviderError(f'Bad response: {e}')
        if attempt < MAX_ATTEMPTS - 1:
            sleep(BACKOFF * 2 ** attempt)
    raise last or ProviderError('Unknown provider failure')


def _finish(rows, closed_before_ms):
    d = pd.DataFrame(rows, columns=COLUMNS + ['end'])
    d = d[d.end <= closed_before_ms].drop(columns='end')
    d = d.drop_duplicates('time').sort_values('time').reset_index(drop=True)
    if d.empty:
        raise ProviderError('No closed candles returned')
    return d


def parse_binance(rows, now_ms):
    if not isinstance(rows, list) or not rows:
        raise ProviderError('Binance returned no data')
    try:
        parsed = [(pd.to_datetime(x[0], unit='ms', utc=True), float(x[1]), float(x[2]),
                   float(x[3]), float(x[4]), float(x[5]), int(x[6])) for x in rows]
    except (IndexError, TypeError, ValueError) as e:
        raise ProviderError(f'Unexpected Binance payload: {e}')
    return _finish(parsed, now_ms)


def parse_coinbase(rows, now_ms):
    """Coinbase rows: [start_s, low, high, open, close, volume], newest first."""
    if not isinstance(rows, list) or not rows:
        raise ProviderError('Coinbase returned no data')
    try:
        parsed = [(pd.to_datetime(x[0], unit='s', utc=True), float(x[3]), float(x[2]),
                   float(x[1]), float(x[4]), float(x[5]), int(x[0]) * 1000 + 59_999) for x in rows]
    except (IndexError, TypeError, ValueError) as e:
        raise ProviderError(f'Unexpected Coinbase payload: {e}')
    return _finish(parsed, now_ms)


def fetch_binance(symbol, session=None, now_ms=None, sleep=time.sleep):
    rows = _get_json(BINANCE_URL, {'symbol': symbol, 'interval': '1m', 'limit': 240}, session, sleep)
    return parse_binance(rows, now_ms or int(time.time() * 1000))


def fetch_coinbase(symbol, session=None, now_ms=None, sleep=time.sleep):
    url = COINBASE_URL.format(product=COINBASE_PRODUCTS[symbol])
    now_ms = now_ms or int(time.time() * 1000)
    # Coinbase's CDN caches identical URLs for up to 5 minutes (max-age=300). An explicit,
    # per-request start/end window changes the URL so the response reflects the latest candles.
    iso = lambda ms: pd.to_datetime(ms, unit='ms', utc=True).strftime('%Y-%m-%dT%H:%M:%SZ')
    params = {'granularity': 60, 'start': iso(now_ms - 240 * 60_000), 'end': iso(now_ms)}
    rows = _get_json(url, params, session, sleep)
    return parse_coinbase(rows, now_ms)


PROVIDERS: list[tuple[str, str, Callable]] = [
    ('Binance Spot', 'USDT', fetch_binance),
    ('Coinbase Exchange', 'USD', fetch_coinbase),
]


def fetch(symbol, providers=None):
    """Return a Result from the first provider that works. Raises ProviderError listing all failures."""
    if symbol not in SYMBOLS:
        raise ValueError('Unsupported symbol')
    errors = []
    for name, quote, fn in (providers or PROVIDERS):
        try:
            return Result(fn(symbol), name, quote, pd.Timestamp.now(tz='UTC'), errors)
        except ProviderError as e:
            errors.append(f'{name}: {e}')
    raise ProviderError(' | '.join(errors))


def freshness(d, now=None):
    """Seconds since the latest closed candle ended, and whether it is stale."""
    now = now or pd.Timestamp.now(tz='UTC')
    age = (now - (d.time.iloc[-1] + pd.Timedelta(minutes=1))).total_seconds()
    return max(age, 0.0), age > STALE_AFTER


def analyze(d):
    d = d.copy().sort_values('time').reset_index(drop=True)
    if d.empty or d.time.duplicated().any() or not (d.close > 0).all() or not (d.volume >= 0).all():
        raise ValueError('Invalid candles')
    d['return_pct'] = d.close.pct_change() * 100
    d['ma20'] = d.close.rolling(20).mean()
    d['ma50'] = d.close.rolling(50).mean()
    d['volatility'] = d.return_pct.rolling(30).std()
    d['vol_ma20'] = d.volume.rolling(20).mean()
    past = d.return_pct.shift(1).rolling(30)
    d['zscore'] = (d.return_pct - past.mean()) / past.std().replace(0, float('nan'))
    d['anomaly'] = d.zscore.abs() > 3
    return d


def report_csv(d, symbol, provider, quote):
    """CSV report with provenance header lines."""
    head = (f'# MarketPulse AI | ZubairLabs\n# symbol={symbol} provider={provider} quote={quote}\n'
            f'# generated_utc={pd.Timestamp.now(tz="UTC").isoformat()}\n# closed 1-minute candles only; not investment advice\n')
    return head + d.to_csv(index=False)
