import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from core import NAMES, SYMBOLS, ProviderError, analyze, fetch, freshness, report_csv

st.set_page_config(page_title='MarketPulse AI | ZubairLabs', page_icon='📈', layout='wide')

THEMES = {
    'Dark': dict(bg='#0b1220', card='#121a2b', text='#e6edf7', mute='#8fa1bd', up='#22c55e', down='#ef4444',
                 acc='#38bdf8', grid='#1f2a40', tpl='plotly_dark'),
    'Light': dict(bg='#f5f7fb', card='#ffffff', text='#0f172a', mute='#5b6b85', up='#16a34a', down='#dc2626',
                  acc='#0369a1', grid='#e2e8f0', tpl='plotly_white'),
}

st.sidebar.markdown('### MarketPulse AI')
theme_name = st.sidebar.radio('Theme', list(THEMES), horizontal=True)
T = THEMES[theme_name]
symbol = st.sidebar.selectbox('Market', SYMBOLS, format_func=lambda s: f'{NAMES[s]} ({s[:-4]})')
refresh = st.sidebar.selectbox('Auto refresh (seconds)', [15, 30, 60, 120], index=1)
st.sidebar.caption('Polling of public candle APIs, not a continuous WebSocket stream.')
st.sidebar.markdown('[ZubairLabs](https://zubairlabs.com)')

st.markdown(f"""
<style>
.stApp {{background:{T['bg']};color:{T['text']}}}
[data-testid=stHeader] {{background:{T['bg']}}}
[data-testid=stSidebar] label, [data-testid=stSidebar] p, [data-testid=stSidebar] span, [data-testid=stWidgetLabel] p,
.stMarkdown, .stCaption, [data-testid=stCaptionContainer], h1, h2, h3 {{color:{T['text']}}}
[data-testid=stSidebar] [data-baseweb=select] span, [data-testid=stSidebar] [data-baseweb=select] div {{color:#0f172a}}
[data-testid=stSidebar] a, .stMarkdown a {{color:{T['acc']}}}
.stDownloadButton button {{background:{T['card']};border:1px solid {T['acc']}}}
.stDownloadButton button, .stDownloadButton button p {{color:{T['text']}}}
[data-testid=stSidebar] {{background:{T['card']}}}
.hero {{background:linear-gradient(120deg,{T['card']},{T['bg']});border:1px solid {T['grid']};
  border-radius:14px;padding:18px 22px;margin-bottom:14px}}
.hero h1 {{margin:0;font-size:1.8rem;color:{T['text']}}} .hero p {{margin:4px 0 0;color:{T['mute']}}}
.kpi {{background:{T['card']};border:1px solid {T['grid']};border-radius:12px;padding:14px 16px}}
.kpi .l {{color:{T['mute']};font-size:.78rem;text-transform:uppercase;letter-spacing:.06em}}
.kpi .v {{font-size:clamp(1rem,1.7vw,1.45rem);font-weight:700;color:{T['text']};white-space:nowrap}} .kpi .s {{font-size:.8rem;color:{T['mute']}}}
.badge {{display:inline-block;padding:3px 10px;border-radius:999px;font-size:.78rem;font-weight:600;margin-right:6px}}
.b-live {{background:{T['up']}22;color:{T['up']}}} .b-delayed {{background:#f59e0b22;color:#f59e0b}}
.b-closed {{background:{T['acc']}22;color:{T['acc']}}}
@media (max-width:640px){{.hero h1{{font-size:1.3rem}} .kpi .v{{font-size:1.2rem}}}}
</style>""", unsafe_allow_html=True)

st.markdown("""<div class="hero"><h1>MarketPulse AI</h1>
<p>Near-real-time cryptocurrency analytics · public market-data polling · by ZubairLabs</p></div>""",
            unsafe_allow_html=True)


@st.cache_data(ttl=20, show_spinner=False)
def cached_fetch(sym):
    r = fetch(sym)
    return r.data, r.provider, r.quote, r.fetched_at, r.errors


def kpi(col, label, value, sub=''):
    col.markdown(f'<div class="kpi"><div class="l">{label}</div><div class="v">{value}</div>'
                 f'<div class="s">{sub}</div></div>', unsafe_allow_html=True)


@st.fragment(run_every=refresh)
def dashboard():
    last_ok = st.session_state.get('last_ok', {})
    try:
        raw, provider, quote, fetched_at, notes = cached_fetch(symbol)
        st.session_state.setdefault('last_ok', {})[symbol] = (raw, provider, quote, fetched_at, notes)
        err = None
    except (ProviderError, ValueError) as e:
        err = str(e)
        if symbol not in last_ok:
            st.error(f'Live feed unavailable: {err}. No synthetic fallback is shown.')
            return
        raw, provider, quote, fetched_at, notes = last_ok[symbol]
    d = analyze(raw)
    age, stale = freshness(d)
    last = d.iloc[-1]

    if err:
        st.warning(f'Provider error ({err}). Showing the last successfully fetched real data '
                   f'from {fetched_at:%H:%M:%S} UTC. Not live.')
    elif stale:
        st.warning(f'Data is stale: the latest closed candle ended {age:.0f}s ago.')

    status = '<span class="badge b-delayed">DELAYED / STALE</span>' if (err or stale) else \
        '<span class="badge b-live">LIVE · polling</span>'
    st.markdown(f'{status}<span class="badge b-closed">CLOSED 1-MIN CANDLES</span>'
                f'Source: {provider} ({quote}) · last successful update {fetched_at:%H:%M:%S} UTC '
                f'· latest candle {last.time:%H:%M} UTC · refresh every {refresh}s', unsafe_allow_html=True)

    if notes:
        st.caption('Fallback in use. Earlier provider failed: ' + '; '.join(notes))
    ret = last.return_pct
    chg = (last.close / d.close.iloc[0] - 1) * 100
    c = st.columns(5)
    kpi(c[0], f'{NAMES[symbol]} price ({quote})', f'{last.close:,.2f}', f'{chg:+.2f}% over window')
    kpi(c[1], '1-min return', f'{ret:+.3f}%' if pd.notna(ret) else 'n/a', 'last closed candle')
    kpi(c[2], '30-min volatility', f'{last.volatility:.3f}%' if pd.notna(last.volatility) else 'n/a',
        'std of returns, not annualized')
    kpi(c[3], 'Window high / low', f'{d.high.max():,.2f}', f'low {d.low.min():,.2f}')
    kpi(c[4], 'Anomaly flags', int(d.anomaly.sum()), '|z| > 3 vs prior 30 returns')

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.72, 0.28], vertical_spacing=0.03)
    fig.add_trace(go.Candlestick(x=d.time, open=d.open, high=d.high, low=d.low, close=d.close, name='OHLC',
                                 increasing_line_color=T['up'], decreasing_line_color=T['down']), 1, 1)
    fig.add_trace(go.Scatter(x=d.time, y=d.ma20, name='MA20', line=dict(color=T['acc'], width=1.5)), 1, 1)
    fig.add_trace(go.Scatter(x=d.time, y=d.ma50, name='MA50', line=dict(color='#f59e0b', width=1.5)), 1, 1)
    an = d[d.anomaly]
    fig.add_trace(go.Scatter(x=an.time, y=an.close, mode='markers', name='Anomaly',
                             marker=dict(color='#a855f7', size=10, symbol='diamond')), 1, 1)
    fig.add_trace(go.Bar(x=d.time, y=d.volume, name='Volume', marker_color=T['acc'], opacity=.7), 2, 1)
    fig.add_trace(go.Scatter(x=d.time, y=d.vol_ma20, name='Vol MA20', line=dict(color='#f59e0b', width=1)), 2, 1)
    fig.update_layout(template=T['tpl'], height=560, margin=dict(l=10, r=10, t=30, b=10),
                      xaxis_rangeslider_visible=False, legend=dict(orientation='h', y=1.06),
                      paper_bgcolor=T['card'], plot_bgcolor=T['card'])
    fig.update_xaxes(gridcolor=T['grid']); fig.update_yaxes(gridcolor=T['grid'])
    st.plotly_chart(fig, width='stretch', theme=None)

    v = go.Figure(go.Scatter(x=d.time, y=d.volatility, line=dict(color=T['acc'])))
    v.update_layout(template=T['tpl'], title='Rolling 30-minute return volatility (%)', height=280,
                    margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor=T['card'], plot_bgcolor=T['card'])
    st.plotly_chart(v, width='stretch', theme=None)

    st.subheader('Unusual returns')
    if an.empty:
        st.info('No anomalies flagged in this window.')
    else:
        st.dataframe(an[['time', 'close', 'return_pct', 'zscore']], width='stretch')
    st.download_button('Download market report (CSV)', report_csv(d, symbol, provider, quote),
                       f'marketpulse_{symbol}.csv', 'text/csv')
    st.caption('Statistical flags are not trading signals. No investment advice. '
               'Only completed candles are analysed; the in-progress minute is excluded.')


dashboard()
st.caption('© ZubairLabs · [zubairlabs.com](https://zubairlabs.com)')
