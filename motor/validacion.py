"""Validación fuera de muestra: walk-forward y Sharpe deflactado.

Un backtest optimizado sobre toda la historia siempre sale bien. El walk-forward elige los
parámetros con una ventana de entrenamiento, los prueba en la ventana siguiente que no ha visto, y
cose solo esos tramos de prueba. El Sharpe deflactado descuenta cuántas combinaciones se probaron.
"""
import itertools
import math

import numpy as np

from .backtest import backtest
from .metricas import metricas, sharpe_deflactado


def rejilla(espacio):
    """{"ventana": [126, 252], "top": [2, 3]} -> lista de diccionarios de parámetros."""
    claves = list(espacio)
    return [dict(zip(claves, v)) for v in itertools.product(*(espacio[k] for k in claves))]


def _puntuar(res, criterio):
    r = res.rendimientos()
    if len(r) < 2 or r.std() == 0:
        return -math.inf
    m = res.metricas()
    return m[criterio]


def walk_forward(panel, clase, espacio, entreno=756, prueba=126, criterio="sharpe", fijos=None, desde_fila=0, envolver=None, **kw):
    """Devuelve dict con la curva fuera de muestra, los tramos y las métricas.

    entreno, prueba: longitud de las ventanas en velas. kw se pasa al backtest (costes, frecuencia…).
    """
    fijos = fijos or {}
    combos = rejilla(espacio)
    envolver = envolver or (lambda e: e)
    Ws = {i: envolver(clase(**{**fijos, **p})).pesos(panel) for i, p in enumerate(combos)}
    tramos, curva, fechas = [], [], []
    sharpes_por_combo = {i: [] for i in Ws}
    capital = kw.pop("capital", 100_000.0)
    inicio = desde_fila + entreno
    while inicio + 2 <= panel.T:
        fin = min(inicio + prueba, panel.T)
        mejor, mejor_p = -math.inf, 0
        for i in Ws:
            res = backtest(panel, None, capital=capital, inicio=inicio - entreno, fin=inicio, W=Ws[i], **kw)
            s = _puntuar(res, criterio)
            if s > mejor:
                mejor, mejor_p = s, i
        cap0 = curva[-1] if curva else capital
        res = backtest(panel, None, capital=cap0, inicio=inicio, fin=fin, W=Ws[mejor_p], **kw)
        # Para el Sharpe deflactado: cómo habría ido cada combinación en este mismo tramo de prueba
        for i in Ws:
            ri = backtest(panel, None, capital=cap0, inicio=inicio, fin=fin, W=Ws[i], **kw).rendimientos()
            sharpes_por_combo[i].append(ri)
        tramos.append({"desde": panel.fechas[inicio], "hasta": panel.fechas[fin - 1], "parametros": combos[mejor_p],
                       "entreno": mejor, "prueba": res.metricas()["sharpe"] if fin - inicio > 2 else float("nan")})
        curva += list(res.capital)
        fechas += res.fechas
        inicio = fin
    if not curva:
        raise ValueError("Not enough history for one training window and one test window")
    eq = np.array(curva)
    r = eq[1:] / eq[:-1] - 1
    sr_combo = []
    for i, partes in sharpes_por_combo.items():
        x = np.concatenate(partes) if partes else np.array([])
        sr_combo.append(x.mean() / x.std(ddof=1) if len(x) > 2 and x.std() > 0 else float("nan"))
    m = metricas(eq, fechas)
    m["sharpe_deflactado"] = sharpe_deflactado(r, sr_combo)
    m["combinaciones"] = len(combos)
    return {"fechas": fechas, "capital": eq, "tramos": tramos, "metricas": m}
