from streamlit.testing.v1 import AppTest
import pandas as pd
import core, pathlib
APP = str(pathlib.Path(__file__).resolve().parent.parent / 'app.py')


def fake_fetch(sym, providers=None):
    t = pd.date_range(end=pd.Timestamp.now(tz='UTC').floor('min') - pd.Timedelta(minutes=1), periods=120, freq='min')
    c = [100 + (i % 7) * .3 for i in range(120)]
    df = pd.DataFrame({'time': t, 'open': c, 'high': [x + .2 for x in c], 'low': [x - .2 for x in c], 'close': c, 'volume': 5.})
    return core.Result(df, 'TestFixture', 'USD', pd.Timestamp.now(tz='UTC'))


def test_app_renders_with_fixture(monkeypatch):
    import streamlit as st; st.cache_data.clear()
    monkeypatch.setattr(core, 'fetch', fake_fetch)
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception and 'TestFixture' in ''.join(m.value for m in at.markdown)


def test_app_shows_error_not_fake_data(monkeypatch):
    import streamlit as st; st.cache_data.clear()
    def boom(sym, providers=None): raise core.ProviderError('all down')
    monkeypatch.setattr(core, 'fetch', boom)
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert at.error and 'No synthetic fallback' in at.error[0].value
