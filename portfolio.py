"""
portfolio.py - the calculation engine of the app.

Everything that produces a number lives here, and nothing in this file knows
about Streamlit. The formulas (currency conversion, backtest loop, performance
measures) must be the SAME as in our Colab notebook, so that the app and the
prospectus cannot drift apart. If you change the strategy, change it HERE.
"""
import numpy as np
import pandas as pd
import yfinance as yf

# ---------------------------------------------------------------------------
# 1. The strategy (Group AL - pension fund portfolio)
# ---------------------------------------------------------------------------
# ticker: (description, asset class, currency the ETF is priced in)
ASSETS = {
    'SDY':     ('US dividend equities (SPDR S&P Dividend)',          'Equities',  'USD'),
    'EZU':     ('Eurozone equities (iShares MSCI Eurozone)',         'Equities',  'USD'),
    'EXHA.DE': ('German government bonds (iShares eb.rexx Germany)', 'Bonds',     'EUR'),
    'IBCI.MI': ('Euro inflation-linked bonds (iShares)',             'Bonds',     'EUR'),
    'IEF':     ('US Treasuries 7-10 years (iShares)',                'Bonds',     'USD'),
    'SHV':     ('US Treasury bills, liquidity reserve (iShares)',    'Liquidity', 'USD'),
}
STRATEGY_WEIGHTS = {'SDY': 0.20, 'EZU': 0.20, 'EXHA.DE': 0.25, 'IBCI.MI': 0.15, 'IEF': 0.10, 'SHV': 0.10}
STRATEGY_REBALANCE_MONTHS = [12]       # once a year, at the end of December
STRATEGY_TC = 0.001                    # 0.10% of the amount traded

# The client's own targets (Section 1 of the prospectus)
TARGET_RETURN = 0.05                   # about 5% a year
MAX_VOLATILITY = 0.10                  # volatility below about 10%
MAX_DRAWDOWN = -0.20                   # no loss greater than 20% from a peak

# ---------------------------------------------------------------------------
# 2. Benchmarks (components are Yahoo tickers; weights are rebalanced monthly)
#    >>> The group must confirm the benchmark and use the same one in the notebook. <<<
# ---------------------------------------------------------------------------
BENCHMARK_PRICES = {'ACWI': 'USD'}     # extra tickers needed only for benchmarks
BENCHMARKS = {
    '40/60 balanced: 40% MSCI ACWI / 60% German govt bonds': {'ACWI': 0.40, 'EXHA.DE': 0.60},
    'MSCI ACWI (global equities)':                           {'ACWI': 1.00},
    'German government bonds (EXHA.DE)':                     {'EXHA.DE': 1.00},
}

FX_TICKER = 'EURUSD=X'                 # US dollars per 1 euro
# Euro risk-free rate: 3-month Euribor, monthly average, ECB Data Portal API (% per year)
ECB_URL = ('https://data-api.ecb.europa.eu/service/data/FM/'
           'M.U2.EUR.RT.MM.EURIBOR3MD_.HSTA?format=csvdata')
# US risk-free rate, only needed for the "hedged" option: 3-month T-bill, FRED (% per year)
FRED_URL = 'https://fred.stlouisfed.org/graph/fredgraph.csv?id=TB3MS'

REBALANCE_SCHEDULES = {
    'Annual (every December)': [12],
    'Semi-annual (June, December)': [6, 12],
    'Quarterly': [3, 6, 9, 12],
    'Monthly': list(range(1, 13)),
    'Never (buy and hold)': [],
}


# ---------------------------------------------------------------------------
# 3. Data
# ---------------------------------------------------------------------------
def _monthly_close(ticker, start, end):
    """Month-end adjusted close of one ticker, indexed by the first day of the month."""
    data = yf.download(ticker, start=start, end=end, interval='1mo', auto_adjust=True, progress=False)
    close = data['Close']
    if isinstance(close, pd.DataFrame):          # newer yfinance returns a one-column frame
        close = close.iloc[:, 0]
    idx = pd.to_datetime(close.index)
    if idx.tz is not None:                       # European listings come in local time
        idx = idx.tz_localize(None)
    close.index = idx.to_period('M').to_timestamp()
    close = close[~close.index.duplicated(keep='last')]
    return close.rename(ticker)


def load_prices(start, end):
    """
    Monthly prices in their own currency for all assets, benchmark components and EUR/USD.
    Downloaded one ticker at a time: US and European listings have different time zones,
    and aligning them on the month avoids mismatched rows.
    Only complete months are kept (the month of `end` and later are dropped).
    """
    tickers = list(ASSETS) + list(BENCHMARK_PRICES) + [FX_TICKER]
    prices = pd.concat([_monthly_close(t, start, end) for t in tickers], axis=1)
    prices = prices[prices.index < pd.Timestamp(end)]
    return prices


def to_euro_returns(prices, rf_eur=None, rf_usd=None, hedged=False):
    """
    Simple monthly returns, all measured in EUR.
    - unhedged (base case): a USD price is converted to EUR at the month-end rate,
      P_EUR = P_USD / EURUSD, so the return includes the dollar's moves;
    - hedged (approximation): USD-asset return in dollars + (euro rate - dollar rate),
      i.e. the investor removes the currency move and earns the interest-rate gap.
    """
    fx = prices[FX_TICKER]
    currencies = {t: c for t, (_, _, c) in ASSETS.items()}
    currencies.update(BENCHMARK_PRICES)
    rets = {}
    for t, cur in currencies.items():
        p = prices[t]
        if cur == 'EUR':
            rets[t] = p.pct_change()
        elif hedged:
            rets[t] = p.pct_change() + (rf_eur - rf_usd)
        else:
            rets[t] = (p / fx).pct_change()
    return pd.DataFrame(rets)


def load_rf_eur(index):
    """3-month Euribor (ECB), % per year -> decimal per month, aligned to `index`."""
    df = pd.read_csv(ECB_URL)
    rf = pd.Series(pd.to_numeric(df['OBS_VALUE'], errors='coerce').values,
                   index=pd.to_datetime(df['TIME_PERIOD']))
    return (rf / 100 / 12).reindex(index).ffill()


def load_rf_usd(index):
    """3-month US T-bill (FRED TB3MS), % per year -> decimal per month, aligned to `index`."""
    rf = pd.read_csv(FRED_URL, index_col=0, parse_dates=True).iloc[:, 0]
    return (pd.to_numeric(rf, errors='coerce') / 100 / 12).reindex(index).ffill()


def benchmark_returns(rets, name):
    """Benchmark = fixed weights on its components, rebalanced monthly."""
    comp = BENCHMARKS[name]
    return sum(w * rets[t] for t, w in comp.items()).rename('benchmark')


# ---------------------------------------------------------------------------
# 4. Backtest  (identical to the notebook when band=None)
# ---------------------------------------------------------------------------
def backtest(asset_rets, weights, rebalance_months, tc, band=None):
    """
    Track the euro value held in each asset month by month.
    - holdings drift with each asset's own return;
    - at the close of a rebalancing month (or, if `band` is set, whenever any
      weight is more than `band` away from its target) we trade back to the
      target weights and pay `tc` x (fraction of the portfolio traded).
    Decisions use only month-end prices that are already known -> no look-ahead.
    """
    weights = np.asarray(weights, dtype=float)
    holdings = weights * 1.0
    port_rets, turnover, weights_hist = [], [], []

    for date, r in asset_rets.iterrows():
        value_start = holdings.sum()
        holdings = holdings * (1 + r.values)
        value_end = holdings.sum()
        current_w = holdings / value_end
        weights_hist.append(current_w)

        scheduled = date.month in rebalance_months
        drifted = band is not None and np.abs(current_w - weights).max() > band
        traded = 0.0
        if scheduled or drifted:
            target = weights * value_end
            traded = np.abs(target - holdings).sum() / value_end
            value_end = value_end * (1 - tc * traded)
            holdings = weights * value_end

        port_rets.append(value_end / value_start - 1)
        turnover.append(traded)

    port_rets = pd.Series(port_rets, index=asset_rets.index, name='strategy')
    turnover = pd.Series(turnover, index=asset_rets.index, name='turnover')
    weights_hist = pd.DataFrame(weights_hist, index=asset_rets.index, columns=asset_rets.columns)
    return port_rets, weights_hist, turnover


# ---------------------------------------------------------------------------
# 5. Performance measures (identical to the notebook)
# ---------------------------------------------------------------------------
def drawdown(r):
    wealth = (1 + r).cumprod()
    return wealth / np.maximum(wealth.cummax(), 1) - 1


def performance(r, bench, rf):
    ex = r - rf
    ex_b = bench - rf
    beta = np.cov(ex, ex_b)[0, 1] / np.var(ex_b, ddof=1)
    alpha_m = ex.mean() - beta * ex_b.mean()
    resid = ex - alpha_m - beta * ex_b
    wealth = (1 + r).cumprod()
    return pd.Series({
        'Annualized average return': 12 * r.mean(),
        'Annualized volatility': np.sqrt(12) * r.std(),
        'Sharpe ratio': 12 * ex.mean() / (np.sqrt(12) * ex.std()),
        'Beta': beta,
        'Alpha (annualized)': 12 * alpha_m,
        'Information ratio': 12 * alpha_m / (np.sqrt(12) * resid.std()) if resid.std() > 1e-12 else np.nan,
        'CAGR': wealth.iloc[-1] ** (12 / len(r)) - 1,
        'Maximum drawdown': drawdown(r).min(),
        'Final value of 1 EUR': wealth.iloc[-1],
    })


def payout_plan(r, initial=100.0, annual_payout_rate=0.04):
    """
    Pension-fund view: start with `initial` (e.g. EUR 100m) and pay out
    `annual_payout_rate` x initial every year, in 12 equal month-end payments.
    Returns the value path (never below zero).
    """
    value, path = float(initial), []
    payment = initial * annual_payout_rate / 12
    for ret in r:
        value = max(value * (1 + ret) - payment, 0.0)
        path.append(value)
    return pd.Series(path, index=r.index)


def self_check(asset_rets, weights):
    """With monthly rebalancing and no costs the loop must equal weights @ returns."""
    r, _, _ = backtest(asset_rets, weights, list(range(1, 13)), 0.0)
    return float(np.abs(r - asset_rets @ np.asarray(weights)).max())
