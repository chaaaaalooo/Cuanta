"""Motor cuantitativo de Cuanta: datos, estrategias, backtest, validación y paper trading.

    from motor import ProveedorYahoo, cargar_panel, backtest, estrategias as E
    panel = cargar_panel(ProveedorYahoo("cache"), ["SPY", "TLT", "GLD", "BTC-USD"])
    res = backtest(panel, E.Tendencia(ventana=252), frecuencia="semanal")
    res.metricas()["sharpe"]
"""
from . import estrategias  # noqa: F401
from . import cartera, factores, rapido, robustez  # noqa: F401
from .backtest import Reglas, Resultado, backtest  # noqa: F401
from .costes import SIN_COSTES, ModeloCostes, clase_de  # noqa: F401
from .datos import Panel, ProveedorCache, ProveedorYahoo, cargar_panel, construir_panel  # noqa: F401
from .metricas import metricas, riesgo, sharpe_deflactado, sharpe_probabilistico  # noqa: F401
from .paper import CuentaPaper  # noqa: F401
from .validacion import rejilla, walk_forward  # noqa: F401

__version__ = "0.8.0"
