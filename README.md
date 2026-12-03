# Pension-fund portfolio — interactive backtest (Group AL)

A Streamlit app for our 2270 Financial Modeling group assignment (Master's in Finance, Nova SBE).
It backtests a 40/60 income portfolio for a Portuguese pension fund, with all returns measured in euros, and lets the user change the main assumptions.

* **Live app:** https://prospectus-portfolio-novasbe-algroup.streamlit.app/
* **Group AL:** Adalberto Bellantone, Devan Ameetkumar, Jorge Sequeira, Jénifer Veríssimo, Maria Constança Leitão, Maria Inês Leitão

## The strategy

Six ETFs at fixed target weights, rebalanced once a year at the end of December:

| Asset class | ETF | Ticker | Currency | Weight |
|---|---|---|---|---|
| Equities (40%) | SPDR S&P Dividend (US dividend aristocrats) | SDY | USD | 20% |
| | iShares MSCI Eurozone | EZU | USD | 20% |
| Bonds (50%) | iShares eb.rexx Government Germany | EXHA.DE | EUR | 25% |
| | iShares EUR Inflation Linked Govt Bond | IBCI.MI | EUR | 15% |
| | iShares 7–10 Year Treasury Bond | IEF | USD | 10% |
| Liquidity (10%) | iShares Short Treasury Bond (T-bills) | SHV | USD | 10% |

The client's targets: about 5% a year, volatility below 10%, no drawdown worse than −20%.

## What the user can change

1. **Portfolio mix** — one equity-share slider (keeps the mix inside equities and inside bonds + liquidity), or a custom weight per ETF.
2. **Currency hedging** — unhedged (base case) or US-dollar assets hedged into euros.
3. **Rebalancing rule** — annual, semi-annual, quarterly, monthly or never, optionally with a tolerance band.
4. **Transaction cost** per trade.
5. **Benchmark** — 40/60 MSCI ACWI / German government bonds (default), MSCI ACWI, or German government bonds.
6. **Sample period.**
7. **Pension payouts** — fund size and the share paid out in pensions each year.

The app shows whether the client's three targets are met, growth of €1 against the benchmark (both start at 1), the performance table (average return, volatility, Sharpe ratio, alpha, beta, information ratio, CAGR, maximum drawdown), calendar-year returns, drawdowns against the −20% limit, rolling volatility against the 10% limit, rolling beta, per-ETF statistics and correlations, weight drift and turnover, and the fund's value while paying pensions.

## Run it locally (Windows)

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

(macOS/Linux: `source .venv/bin/activate`.) The app opens at http://localhost:8501 and needs internet access (Yahoo Finance, ECB, FRED).

## Deploy on Streamlit Community Cloud

1. Push this folder to a **public** GitHub repository (`app.py`, `portfolio.py`, `requirements.txt`, `.streamlit/config.toml`, `README.md`).
2. Go to https://share.streamlit.io, sign in with GitHub, **Create app → Deploy a public app from GitHub**.
3. Repository: this repo · Branch: `main` · Main file: `app.py` → **Deploy**.
4. Copy the app URL into this README, the prospectus and the notebook.

## Design rationale

**Two files, two jobs.** `portfolio.py` holds the strategy definition (tickers, weights, benchmark, client targets) and every calculation; `app.py` only handles inputs and charts. To change the strategy you edit the top of `portfolio.py` only. The assignment asks that the app stays consistent with the notebook, so the notebook and `portfolio.py` must use the same functions.

**Everything in euros.** The fund pays pensions in euros, so US-listed ETFs are converted with the month-end EUR/USD rate: P(EUR) = P(USD) / EURUSD. EZU is listed in New York, but converting it back to euros recovers the return of euro-area shares for a euro investor. The risk-free rate is the 3-month Euribor from the ECB, not the US T-bill rate.

**Hedging as an option.** The prospectus discusses hedging the dollar exposure. A hedged return is approximated as the dollar return plus the gap between the euro and dollar 3-month rates (the cost or gain of a rolling forward hedge).

**One ticker at a time.** US and European listings come from Yahoo in different time zones; downloading each ticker separately and aligning them on the calendar month avoids mismatched rows. Only complete months are kept.

**The backtest tracks holdings, not weights.** `weights @ returns` every month would assume monthly rebalancing at zero cost. The loop tracks the euro value held in each ETF, lets it drift, and trades back to target only on rebalancing dates, paying a cost proportional to the amount traded. A self-check (bottom of the *Method* tab) confirms that monthly rebalancing with zero cost reproduces `weights @ returns` exactly.

**No look-ahead.** Rebalancing uses the month-end close just observed; the new weights only earn later returns.

**Client-centred output.** The first thing on the page is whether the fund's own targets (5% return, 10% volatility, −20% drawdown) are met, and a payout tab shows the fund paying pensions, because that is the decision a pension trustee actually faces.

**Caching.** Data are downloaded once and cached for 12 hours (`st.cache_data`), so slider changes only re-run the fast backtest.

## Files

```
app.py                  Streamlit interface
portfolio.py            strategy definition and calculation engine (same formulas as the notebook)
requirements.txt        Python dependencies
.streamlit/config.toml  colour theme
```

## Data and disclaimer

Prices: Yahoo Finance via `yfinance` (monthly, adjusted for splits and dividends). EUR/USD: Yahoo `EURUSD=X`. Euro risk-free rate: 3-month Euribor, ECB Data Portal. US rate (hedging option only): FRED `TB3MS`.
University project, not investment advice. Past performance does not guarantee future results.

## Use of generative AI

The app was written with the help of an AI coding assistant (Claude). The group reviewed the code, checked that the default output matches the notebook, and tested the inputs.
