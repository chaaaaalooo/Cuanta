# Credits

Cuanta has no third-party code as a dependency besides numpy. Some algorithms were rewritten in numpy from permissively licensed open-source projects or from the academic literature:

| What | Source | License |
|---|---|---|
| Ledoit-Wolf covariance (optimal shrinkage) | scikit-learn `ledoit_wolf_shrinkage`; used by PyPortfolioOpt | BSD-3-Clause / MIT |
| Hierarchical Risk Parity | PyPortfolioOpt `HRPOpt` (López de Prado, 2016) | MIT |
| Discrete allocation (whole shares) | PyPortfolioOpt `DiscreteAllocation.greedy_portfolio` | MIT |
| Report metrics (Omega, tail ratio, ulcer, recovery, Kelly, monthly map) | QuantStats / empyrical-reloaded | Apache-2.0 |
| Probabilistic and deflated Sharpe ratio | Bailey and López de Prado (2012, 2014) | published formulas |
| Probability of backtest overfitting (CSCV) | Bailey, Borwein, López de Prado and Zhu (2015) | published method |
| Combinatorial purged cross-validation | López de Prado, *Advances in Financial Machine Learning* (2018) | published method |
| Stationary bootstrap | Politis and Romano (1994) | published method |
| Square-root market impact | Almgren et al. (2005); Tóth et al. (2011) | published model |
| Factor analysis (IC, quantiles) | ideas from alphalens | Apache-2.0 |
| Vectorized parameter sweep | ideas from vectorbt (no code used) | — |
| RSI, EMA, MACD | `ta` library (bukosabino) | MIT |
| FIFO tax lots | idea from rp2 (eprbell) | Apache-2.0 |
| Daily FX rates | European Central Bank via Frankfurter | ECB data / MIT |
| Inverse normal | P. J. Acklam's approximation | public domain |

Not used because of their licenses: backtrader, freqtrade, cvxportfolio (GPL-3.0); backtesting.py, OpenBB (AGPL); vectorbt code (Commons Clause).
