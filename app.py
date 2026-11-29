"""
app.py - Streamlit front end for Group AL's pension-fund portfolio.

Run locally:   streamlit run app.py
All calculations come from portfolio.py (same formulas as the Colab notebook).
"""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import portfolio as pf

st.set_page_config(page_title='Pension fund portfolio - backtest', page_icon='📈', layout='wide')

BLUE, ORANGE, GREY = '#1f4e79', '#c55a11', '#8c8c8c'
ASSET_COLORS = ['#1f4e79', '#5b9bd5', '#548235', '#a9d18e', '#bf9000', '#ffd966',
                '#7030a0', '#c9a0dc']                    # enough colours for up to 8 assets
DATA_START = '2008-01-01'        # all six ETFs trade from Jan 2008; ACWI (benchmark) from Mar 2008
PROSPECTUS_END = pd.Timestamp('2026-10-01')              # last month used in the prospectus
TICKERS = list(pf.ASSETS)
CLASSES = {t: pf.ASSETS[t][1] for t in TICKERS}


# ---------------------------------------------------------------------------
# 1. Data: downloaded once and cached for 12 hours.
#    Streamlit re-runs the script after every click; without caching we would
#    hit Yahoo, the ECB and FRED on every slider move.
# ---------------------------------------------------------------------------
@st.cache_data(ttl=12 * 3600, show_spinner='Downloading prices (Yahoo Finance) and interest rates (ECB, FRED)...')
def load_data():
    end = pd.Timestamp.today().normalize().replace(day=1).strftime('%Y-%m-%d')   # only complete months
    prices = pf.load_prices(DATA_START, end)
    rf_eur = pf.load_rf_eur(prices.index)
    rf_usd = pf.load_rf_usd(prices.index)
    return prices, rf_eur, rf_usd


try:
    prices_all, rf_eur_all, rf_usd_all = load_data()
except Exception as e:
    st.error(f'Could not download the data ({e}). Please reload the page in a minute.')
    st.stop()


# ---------------------------------------------------------------------------
# 2. Sidebar: assumptions the user can change
# ---------------------------------------------------------------------------
st.sidebar.title('Your assumptions')

st.sidebar.subheader('1. Portfolio mix')
mode = st.sidebar.radio('How do you want to set the weights?',
                        ['Equity share (simple)', 'Custom weight per ETF'], index=0,
                        help='The simple mode keeps the mix inside each group (equities; bonds and liquidity) '
                             'and only changes how much is in equities.')

base = pd.Series(pf.STRATEGY_WEIGHTS)
is_eq = pd.Series({t: CLASSES[t] == 'Equities' for t in TICKERS})
base_equity = base[is_eq].sum()

if mode == 'Equity share (simple)':
    equity = st.sidebar.slider('Equities (%)', 0, 100, int(round(base_equity * 100)), 5,
                               help=f'Our strategy uses {base_equity:.0%}. The equity and non-equity '
                                    'parts are each split in the same proportions as in our strategy.') / 100
    w = pd.Series(0.0, index=TICKERS)
    w[is_eq] = base[is_eq] / base[is_eq].sum() * equity
    w[~is_eq] = base[~is_eq] / base[~is_eq].sum() * (1 - equity)
else:
    w = pd.Series({t: st.sidebar.number_input(f'{t} - {pf.ASSETS[t][0]} (%)', 0.0, 100.0,
                                              round(pf.STRATEGY_WEIGHTS[t] * 100, 1), 5.0) / 100
                   for t in TICKERS})
    if w.sum() == 0:
        st.sidebar.error('Please give at least one ETF a positive weight.')
        st.stop()
    if abs(w.sum() - 1) > 1e-9:
        st.sidebar.warning(f'Weights add up to {w.sum():.0%}; they are rescaled to 100%.')
        w = w / w.sum()
weights = w[TICKERS].values

st.sidebar.subheader('2. Currency')
hedged = st.sidebar.toggle('Hedge the US-dollar assets into euros', value=False,
                           help='Base case: unhedged. Hedged returns are approximated as the dollar return '
                                'plus the gap between the euro and dollar 3-month rates (cost of hedging).')

st.sidebar.subheader('3. Rebalancing and costs')
schedule = st.sidebar.selectbox('Rebalancing schedule', list(pf.REBALANCE_SCHEDULES), index=0)
use_band = st.sidebar.checkbox('Also rebalance when a weight drifts too far', value=False,
                               help='At any month-end, trade back to target if any ETF is more than '
                                    'the band away from its target weight.')
band = st.sidebar.slider('Tolerance band (percentage points)', 1, 15, 5) / 100 if use_band else None
tc = st.sidebar.slider('Transaction cost (% of amount traded)', 0.0, 1.0, pf.STRATEGY_TC * 100, 0.05) / 100

st.sidebar.subheader('4. Benchmark and period')
bench_name = st.sidebar.selectbox('Benchmark', list(pf.BENCHMARKS), index=0)
months = [m for m in prices_all.dropna().index]          # months where every series has a price
default_end = PROSPECTUS_END if PROSPECTUS_END in months else months[-1]
start_m, end_m = st.sidebar.select_slider('Sample period (month-end prices)', options=months,
                                          value=(months[0], default_end),
                                          format_func=lambda d: d.strftime('%b %Y'))

st.sidebar.subheader('5. Pension payouts')
initial = st.sidebar.number_input('Fund size at the start (EUR million)', 1, 100_000, 100, 10)
payout = st.sidebar.slider('Pensions paid per year (% of the starting fund size)', 0.0, 10.0, 4.0, 0.5) / 100


# ---------------------------------------------------------------------------
# 3. Calculations (all in portfolio.py)
# ---------------------------------------------------------------------------
prices = prices_all.loc[start_m:end_m]
rf_eur = rf_eur_all.loc[start_m:end_m]
rf_usd = rf_usd_all.loc[start_m:end_m]
rets = pf.to_euro_returns(prices, rf_eur, rf_usd, hedged=hedged).dropna()
if len(rets) < 36:
    st.warning('Please choose a sample of at least 3 years (36 months) so that the statistics mean something.')
    st.stop()

asset_rets = rets[TICKERS]
rf = rf_eur.loc[rets.index]
bench = pf.benchmark_returns(rets, bench_name)

strat, w_hist, turnover = pf.backtest(asset_rets, weights, pf.REBALANCE_SCHEDULES[schedule], tc, band)
perf_s = pf.performance(strat, bench, rf)
perf_b = pf.performance(bench, bench, rf)

# reference: the strategy exactly as in the prospectus (unhedged), same period
ref_rets = pf.to_euro_returns(prices, rf_eur, rf_usd, hedged=False).dropna()
ref_w = np.array([pf.STRATEGY_WEIGHTS[t] for t in TICKERS])
ref, _, _ = pf.backtest(ref_rets[TICKERS], ref_w, pf.STRATEGY_REBALANCE_MONTHS, pf.STRATEGY_TC)
perf_ref = pf.performance(ref, pf.benchmark_returns(ref_rets, bench_name), rf)


# ---------------------------------------------------------------------------
# 4. Page
# ---------------------------------------------------------------------------
st.title('A 40/60 income portfolio for a Portuguese pension fund')
st.caption(f'Backtest {rets.index[0]:%b %Y} – {rets.index[-1]:%b %Y} ({len(rets)} months), monthly total returns '
           f'in EUR ({"USD assets hedged" if hedged else "unhedged"}). Benchmark: {bench_name}. '
           'With the default settings the numbers match our prospectus.')

mix = ' · '.join(f'{t} {v:.0%}' for t, v in zip(TICKERS, weights) if v > 0)
st.markdown(f'**Your portfolio:** {mix}  |  **Rebalancing:** {schedule}'
            + (f' + {band:.0%} band' if band else '') + f'  |  **Cost:** {tc:.2%} per trade')

# the client's targets
t1, t2, t3 = st.columns(3)
ok = lambda cond: '✅ met' if cond else '❌ missed'
t1.metric('Target: ~5% a year (CAGR)', f"{perf_s['CAGR']:.2%}", ok(perf_s['CAGR'] >= pf.TARGET_RETURN),
          delta_color='off')
t2.metric('Limit: volatility < 10%', f"{perf_s['Annualized volatility']:.2%}",
          ok(perf_s['Annualized volatility'] < pf.MAX_VOLATILITY), delta_color='off')
t3.metric('Limit: drawdown > -20%', f"{perf_s['Maximum drawdown']:.1%}",
          ok(perf_s['Maximum drawdown'] > pf.MAX_DRAWDOWN), delta_color='off')

c1, c2, c3, c4 = st.columns(4)
c1.metric('Growth of EUR 1', f"{perf_s['Final value of 1 EUR']:.2f}",
          f"{perf_s['Final value of 1 EUR'] - perf_b['Final value of 1 EUR']:+.2f} vs benchmark")
c2.metric('Sharpe ratio', f"{perf_s['Sharpe ratio']:.2f}", f"{perf_s['Sharpe ratio'] - perf_b['Sharpe ratio']:+.2f}")
c3.metric('Beta', f"{perf_s['Beta']:.2f}")
c4.metric('Alpha (annualized)', f"{perf_s['Alpha (annualized)']:.2%}")


def line_chart(df, title, yfmt=None, log=False, colors=(BLUE, ORANGE, GREY), hline=None):
    fig = go.Figure()
    for col, color in zip(df.columns, colors):
        fig.add_trace(go.Scatter(x=df.index, y=df[col], name=col, mode='lines', line=dict(color=color, width=2)))
    if hline is not None:
        fig.add_hline(y=hline, line_dash='dot', line_color='black')
    fig.update_layout(title=title, height=420, hovermode='x unified', legend=dict(orientation='h', y=-0.15),
                      margin=dict(l=10, r=10, t=50, b=10))
    if yfmt:
        fig.update_yaxes(tickformat=yfmt)
    if log:
        fig.update_yaxes(type='log')
    return fig


tab1, tab2, tab3, tab4, tab5 = st.tabs(['Performance', 'Risk', 'Holdings & trading', 'Pension payouts',
                                        'Method & assumptions'])

with tab1:
    start_row = pd.DataFrame(1.0, index=[prices.index[0]], columns=['Your portfolio', 'Benchmark'])
    cum = pd.concat([start_row, pd.DataFrame({'Your portfolio': (1 + strat).cumprod(),
                                              'Benchmark': (1 + bench).cumprod()})])
    log = st.toggle('Logarithmic scale', value=False)
    st.plotly_chart(line_chart(cum, f'Growth of EUR 1 (both series start at 1) — benchmark: {bench_name}', log=log),
                    use_container_width=True)

    table = pd.DataFrame({'Your portfolio': perf_s, 'Benchmark': perf_b, 'Our strategy (prospectus)': perf_ref})
    pct = ['Annualized average return', 'Annualized volatility', 'Alpha (annualized)', 'CAGR', 'Maximum drawdown']
    shown = table.copy().astype(object)
    for row in table.index:
        shown.loc[row] = ['n/a' if pd.isna(v) else (f'{v:.2%}' if row in pct else f'{v:.2f}') for v in table.loc[row]]
    st.subheader('Performance measures')
    st.dataframe(shown, use_container_width=True)
    st.caption('Risk-free rate: 3-month Euribor (ECB). Sharpe ratio, alpha and information ratio use excess returns. '
               'Alpha and beta come from regressing the portfolio\'s excess return on the benchmark\'s; '
               'alpha is annualized x12, beta is not annualized. IR = annualized alpha / annualized residual volatility.')

    yearly = pd.DataFrame({'Your portfolio': (1 + strat).groupby(strat.index.year).prod() - 1,
                           'Benchmark': (1 + bench).groupby(bench.index.year).prod() - 1})
    fig = go.Figure([go.Bar(x=yearly.index, y=yearly[c], name=c, marker_color=col)
                     for c, col in zip(yearly.columns, [BLUE, ORANGE])])
    fig.update_layout(title='Calendar-year returns (first and last year are partial)', barmode='group',
                      height=380, yaxis_tickformat='.0%', legend=dict(orientation='h', y=-0.15),
                      margin=dict(l=10, r=10, t=50, b=10))
    st.plotly_chart(fig, use_container_width=True)

with tab2:
    dd = pd.DataFrame({'Your portfolio': pf.drawdown(strat), 'Benchmark': pf.drawdown(bench)})
    st.plotly_chart(line_chart(dd, 'Drawdown: loss from the previous peak (dotted line: the fund\'s -20% limit)',
                               yfmt='.0%', hline=pf.MAX_DRAWDOWN), use_container_width=True)
    worst = dd['Your portfolio'].idxmin()
    st.markdown(f"Worst loss of your portfolio: **{dd['Your portfolio'].min():.1%}** (trough in {worst:%B %Y}).")

    vol12 = (strat.rolling(12).std() * np.sqrt(12)).dropna().to_frame('Rolling 12-month volatility')
    st.plotly_chart(line_chart(vol12, 'Rolling 12-month volatility (dotted line: the fund\'s 10% limit)',
                               yfmt='.0%', hline=pf.MAX_VOLATILITY), use_container_width=True)
    if len(strat) >= 72:
        ex_s, ex_b = strat - rf, bench - rf
        rb = (ex_s.rolling(60).cov(ex_b) / ex_b.rolling(60).var()).dropna().to_frame('Rolling 60-month beta')
        st.plotly_chart(line_chart(rb, 'Rolling 60-month beta vs the benchmark'), use_container_width=True)

    st.subheader('Each ETF on its own (in EUR)')
    per_asset = pd.DataFrame({t: pf.performance(asset_rets[t], bench, rf) for t in TICKERS}).T
    per_asset = per_asset[['Annualized average return', 'Annualized volatility', 'Sharpe ratio',
                           'Beta', 'Maximum drawdown']]
    st.dataframe(per_asset.style.format({'Annualized average return': '{:.2%}', 'Annualized volatility': '{:.2%}',
                                         'Sharpe ratio': '{:.2f}', 'Beta': '{:.2f}', 'Maximum drawdown': '{:.1%}'}),
                 use_container_width=True)
    st.markdown('**Correlation of monthly returns (EUR)**')
    st.dataframe(asset_rets.corr().round(2), use_container_width=True)

with tab3:
    fig = go.Figure()
    for t, col in zip(TICKERS, ASSET_COLORS):
        fig.add_trace(go.Scatter(x=w_hist.index, y=w_hist[t], name=t, stackgroup='one', mode='none', fillcolor=col))
    fig.update_layout(title='Portfolio weights at each month-end (before rebalancing)', height=420,
                      yaxis_tickformat='.0%', legend=dict(orientation='h', y=-0.15), margin=dict(l=10, r=10, t=50, b=10))
    st.plotly_chart(fig, use_container_width=True)

    eq_share = w_hist.loc[:, is_eq.values].sum(axis=1)
    st.markdown(f'Equity share between rebalancing dates ranged from **{eq_share.min():.1%}** to '
                f'**{eq_share.max():.1%}** (target {weights[is_eq.values].sum():.0%}).')
    n_years = len(turnover) / 12
    a, b, c = st.columns(3)
    a.metric('Rebalancing trades', int((turnover > 0).sum()))
    b.metric('Turnover per year', f'{turnover.sum() / n_years:.1%}')
    c.metric('Cost drag per year', f'{tc * turnover.sum() / n_years:.3%}')
    st.caption('Turnover = value bought + value sold, as a fraction of the portfolio. '
               'Hedging costs, taxes and custody fees are not included.')

with tab4:
    plan_s = pf.payout_plan(strat, initial, payout)
    plan_b = pf.payout_plan(bench, initial, payout)
    paid = pd.Series(initial * payout / 12 * np.arange(1, len(strat) + 1), index=strat.index)
    plan = pd.DataFrame({'Your portfolio': plan_s, 'Benchmark': plan_b, 'Pensions paid so far': paid})
    st.plotly_chart(line_chart(plan, 'Fund value while paying pensions (EUR million)'), use_container_width=True)
    a, b, c = st.columns(3)
    a.metric('Pensions paid', f'€{paid.iloc[-1]:,.1f}m')
    b.metric('Fund value at the end', f'€{plan_s.iloc[-1]:,.1f}m', f'{plan_s.iloc[-1] / initial - 1:+.0%} vs start')
    c.metric('Benchmark at the end', f'€{plan_b.iloc[-1]:,.1f}m')
    st.caption('Pensions are paid in 12 equal month-end instalments, after that month\'s return. '
               'Amounts are nominal (not inflation-adjusted) and ignore new contributions.')

with tab5:
    st.markdown(f"""
**Data.** Monthly month-end prices from Yahoo Finance (`yfinance`, `auto_adjust=True`: adjusted for splits and
dividends, so returns are total returns, net of ETF fees). US-listed ETFs (SDY, EZU, IEF, SHV, ACWI) are converted
to euros with the month-end EUR/USD rate (`EURUSD=X`); EXHA.DE and IBCI.MI are already in euros.
Risk-free rate: 3-month Euribor from the ECB Data Portal. The "hedged" option also uses the 3-month US T-bill
rate (FRED `TB3MS`). Data are cached for 12 hours.

**Backtest.** The euro value held in each ETF grows with its own return. On a rebalancing date (month-end close),
the portfolio is traded back to the target weights and pays *cost × amount traded*. Decisions use only prices
already known at that close, so there is no look-ahead bias. The benchmark keeps fixed weights (rebalanced monthly).

**Measures.** Simple monthly returns in EUR. Average return ×12, volatility ×√12, Sharpe ratio on excess returns
over Euribor, beta = cov/var of excess returns (not annualized), alpha annualized ×12, information ratio =
alpha / residual volatility (annualized).

**Client targets** (from the prospectus): about {pf.TARGET_RETURN:.0%} a year, volatility below
{pf.MAX_VOLATILITY:.0%}, no drawdown worse than {pf.MAX_DRAWDOWN:.0%}.

**Limitations.** One historical path (2008–2026); hedged returns are an approximation (ACWI is treated as a US-dollar asset); no taxes or custody fees.
This app is a university project, not investment advice.
""")
    out = pd.DataFrame({'portfolio_return': strat, 'benchmark_return': bench, 'risk_free_eur': rf,
                        'turnover': turnover})
    st.download_button('Download monthly results (CSV)', out.to_csv().encode(), 'backtest_results.csv', 'text/csv')
    st.caption(f'Self-check: monthly-rebalanced loop vs weights @ returns, max difference = '
               f'{pf.self_check(asset_rets, weights):.1e}')
