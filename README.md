# Cuanta

Quantitative research, backtesting and paper trading that runs on your own machine. You write a strategy as a sentence, and every result comes with an out-of-sample test and a test of how much of it is luck.

![Backtest](docs/backtest.png)

**Status:** early, built by one person, published to collect feedback. Issues and suggestions are welcome: what is wrong, what is missing, what you would never trust.

## Run it

Python 3.9+ and numpy. Nothing else.

```bash
git clone <this repo> && cd cuanta
pip install numpy
python3 app/cuanta_app.py
```

It opens in your browser on `127.0.0.1`. Prices are downloaded from Yahoo Finance on first use and cached in `datos/`. On macOS, `mac/construir.sh` builds a small native wrapper (`~/Applications/Cuanta.app`).

Tests: `python3 -m unittest test_motor test_motor_pro test_cuanta test_analitica`

## What it does

**Research.** Multi-pane candlestick terminal: moving averages, Bollinger, RSI, MACD, drawdown, rolling volatility, beta, ATR, return distribution against a normal curve, monthly returns.

![Research](docs/terminal.png)

**Backtest.** Decide at the close, execute at the next open. Then:

- **Execution:** commissions and slippage per asset class, square-root market impact, a cap on participation in daily volume (unfilled orders carry over), intrabar stop, target and trailing stop with gap fills, cash interest and borrow costs.
- **Weighting:** as the strategy says, equal, inverse volatility, risk parity, HRP or minimum variance, with Ledoit-Wolf covariance.
- **Is it real or is it luck?** Walk-forward with the deflated Sharpe ratio, probability of backtest overfitting (PBO via CSCV), combinatorial purged cross-validation (CPCV), stationary bootstrap, and a parameter map that shows whether your result is a plateau or a lone peak.

**Factors.** Alphalens-style analysis: Spearman IC by horizon with overlap-corrected t-statistics, returns by quantile, rolling IC and a long-short curve.

![Factors](docs/factors.png)

**Paper.** The same step function as the backtest, run bar by bar with simulated money. No order ever reaches a broker.

## Layout

- `motor/`: the engine. Data providers, costs, strategies, event-driven backtest, fast vectorized sweep, portfolio construction, robustness tests, factor analysis, paper trading.
- `app/`: local server (standard library only) and the web interface.
- `mac/`: native macOS wrapper.
- `analitica.py`: optimizers, Monte Carlo and other analytics shared with the engine.
- `cuanta.py`: the original command-line tool (legacy, Spanish output).

Identifiers and code comments are in Spanish; the interface is in English.

## Data

Yahoo Finance is an unofficial API, fine for personal use and development, not for redistribution. Licensed data providers are next on the roadmap; their keys will live in a local `.env` (see `.env.example`), which is never committed.

## License

[PolyForm Noncommercial 1.0.0](LICENSE.md). You may use, study and modify Cuanta for any noncommercial purpose. Commercial use needs a separate license.

Not financial advice. Cuanta is analysis software.
