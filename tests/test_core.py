import pandas as pd
import pytest
from core import analyze,fetch

def sample():
    return pd.DataFrame({'time':pd.date_range('2025-01-01',periods=60,freq='min',tz='UTC'),'close':[100+i%3 for i in range(60)],'volume':[10]*60})
def test_return():
    assert analyze(sample()).return_pct.iloc[1]==pytest.approx(1)
def test_average():
    assert analyze(sample()).ma20.iloc[19]==pytest.approx(sample().close.iloc[:20].mean())
def test_invalid():
    d=sample();d.loc[0,'close']=0
    with pytest.raises(ValueError): analyze(d)
def test_duplicate():
    d=sample();d.loc[1,'time']=d.loc[0,'time']
    with pytest.raises(ValueError): analyze(d)
def test_symbol():
    with pytest.raises(ValueError): fetch('INVALID')
def test_anomaly():
    d=sample();d.loc[59,'close']=200
    assert bool(analyze(d).anomaly.iloc[-1])
def test_no_lookahead():
    d=sample(); a=analyze(d);d.loc[59,'close']=200;b=analyze(d)
    pd.testing.assert_series_equal(a.zscore.iloc[:59],b.zscore.iloc[:59])


# ---- provider / ingestion tests (deterministic fixtures, no network) ----
import requests
import core
from core import ProviderError, parse_binance, parse_coinbase, fetch_binance, fetch_coinbase, freshness, report_csv

NOW = 1_700_000_000_000 + 10 * 60_000


class Resp:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code, self._p, self.headers = status, payload, headers or {}
    def json(self):
        return self._p
    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f'{self.status_code}')


class Sess:
    def __init__(self, *items):
        self.items, self.calls = list(items), 0
    def get(self, *a, **k):
        self.calls += 1
        it = self.items.pop(0)
        if isinstance(it, Exception):
            raise it
        return it


def bn_rows(n=5, start=1_700_000_000_000):
    return [[start + i * 60_000, '100', '101', '99', str(100 + i), '2.5', start + i * 60_000 + 59_999] for i in range(n)]


def test_binance_parse_and_closed_only():
    rows = bn_rows(12)  # last candle ends after NOW -> excluded
    d = parse_binance(rows, NOW)
    assert list(d.columns) == ['time', 'open', 'high', 'low', 'close', 'volume']
    assert len(d) == 10 and d.close.iloc[0] == 100 and d.time.is_monotonic_increasing


def test_coinbase_parse_order_and_columns():
    rows = [[1_700_000_000 + i * 60, 99, 101, 100, 100 + i, 3] for i in range(5)][::-1]  # newest first
    d = parse_coinbase(rows, NOW)
    assert d.time.is_monotonic_increasing and d.open.iloc[0] == 100 and d.high.iloc[0] == 101 and d.low.iloc[0] == 99


def test_malformed_payload():
    with pytest.raises(ProviderError): parse_binance([['x']], NOW)
    with pytest.raises(ProviderError): parse_coinbase({'message': 'err'}, NOW)
    with pytest.raises(ProviderError): parse_binance([], NOW)


def test_retry_then_success():
    s = Sess(requests.Timeout(), Resp(200, bn_rows(12)))
    d = fetch_binance('BTCUSDT', s, NOW, sleep=lambda x: None)
    assert s.calls == 2 and len(d) == 10


def test_retries_are_bounded():
    s = Sess(*[requests.ConnectionError() for _ in range(core.MAX_ATTEMPTS)])
    with pytest.raises(ProviderError): fetch_binance('BTCUSDT', s, NOW, sleep=lambda x: None)
    assert s.calls == core.MAX_ATTEMPTS


def test_rate_limit_respects_retry_after():
    waits = []
    s = Sess(Resp(429, None, {'Retry-After': '2'}), Resp(200, bn_rows(12)))
    fetch_binance('BTCUSDT', s, NOW, sleep=waits.append)
    assert waits == [2.0]


def test_region_block_not_retried():
    s = Sess(Resp(451))
    with pytest.raises(ProviderError, match='restricted'): fetch_binance('BTCUSDT', s, NOW)
    assert s.calls == 1


def test_fallback_provider_used_and_labelled():
    def bad(sym): raise ProviderError('blocked')
    good = lambda sym: pd.DataFrame({'time': pd.date_range('2025-01-01', periods=3, freq='min', tz='UTC'),
                                     'open': 1., 'high': 1., 'low': 1., 'close': 1., 'volume': 1.})
    r = fetch('BTCUSDT', [('A', 'USDT', bad), ('B', 'USD', good)])
    assert r.provider == 'B' and r.quote == 'USD'


def test_all_fail_never_synthetic():
    def bad(sym): raise ProviderError('down')
    with pytest.raises(ProviderError, match='A: down.*B: down'):
        fetch('ETHUSDT', [('A', 'USDT', bad), ('B', 'USD', bad)])


def test_freshness_flags():
    d = sample()
    last_end = d.time.iloc[-1] + pd.Timedelta(minutes=1)
    assert freshness(d, last_end + pd.Timedelta(seconds=30)) == (30.0, False)
    assert freshness(d, last_end + pd.Timedelta(seconds=600))[1] is True


def test_zero_volatility_no_crash_and_ma50():
    d = sample(); d['close'] = 100.0
    a = analyze(d)
    assert not a.anomaly.any() and a.ma50.iloc[49] == pytest.approx(100)


def test_report_csv_provenance():
    out = report_csv(analyze(sample()), 'BTCUSDT', 'Binance Spot', 'USDT')
    assert 'provider=Binance Spot' in out and 'time,close' in out.replace('"', '')


def test_fallback_records_primary_error():
    def bad(sym): raise ProviderError('blocked')
    good = lambda sym: pd.DataFrame({'time': pd.date_range('2025-01-01', periods=3, freq='min', tz='UTC'),
                                     'open': 1., 'high': 1., 'low': 1., 'close': 1., 'volume': 1.})
    assert fetch('BTCUSDT', [('A', 'USDT', bad), ('B', 'USD', good)]).errors == ['A: blocked']


def test_coinbase_request_window_defeats_cdn_cache():
    seen = []
    class S2(Sess):
        def get(self, url, params=None, **k):
            seen.append(params); return Resp(200, [[1_700_000_000, 99, 101, 100, 100, 3]])
    fetch_coinbase('BTCUSDT', S2(), NOW)
    assert seen[0]['granularity'] == 60 and seen[0]['start'] < seen[0]['end'] and seen[0]['end'].endswith('Z')
