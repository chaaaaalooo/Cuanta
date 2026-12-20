"""Barrido vectorizado de parámetros (la idea de vectorbt): muchas combinaciones a la vez.

El motor por eventos (`backtest`) es el que manda: órdenes, stops, volumen, paper. Para explorar
cientos de combinaciones basta una aproximación vectorizada que use las mismas reglas de tiempo:
- los pesos decididos al cierre de t-1 se ejecutan en la apertura de t, solo en velas de rebalanceo;
- el hueco de la noche (cierre t-1 → apertura t) lo gana la cartera anterior; la sesión
  (apertura t → cierre t) la cartera nueva;
- coste = rotación × (comisión + deslizamiento) del activo.
No modela los stops, el impacto ni el tope de volumen: por eso los
resultados se parecen al motor (el test lo comprueba) pero no son idénticos. Sirve para el mapa de
parámetros y para el PBO; la cifra final siempre sale del motor por eventos.
"""
import math

import numpy as np

from .backtest import cambia_periodo
from .costes import ModeloCostes
from .validacion import rejilla


def _mascara_rebalanceo(fechas, frecuencia, inicio):
    m = np.zeros(len(fechas), bool)
    for t in range(max(inicio, 1), len(fechas)):
        m[t] = t == inicio or cambia_periodo(fechas[t - 1], fechas[t], frecuencia)
    return m


def rendimientos(panel, Ws, frecuencia="diaria", costes=None, inicio=1, apalancamiento_max=1.0, umbral=0.01):
    """Ws: (K, T, N) pesos objetivo. Devuelve R (K, T) rendimientos por vela (0 antes de `inicio`).

    Bucle en el tiempo, vectorizado en combinaciones y activos: los pesos derivan con los precios
    entre rebalanceos, igual que en el motor por eventos.
    """
    costes = costes or ModeloCostes()
    K, T, N = Ws.shape
    inicio = max(inicio, 1)
    reb = _mascara_rebalanceo(panel.fechas, frecuencia, inicio)
    W = np.nan_to_num(Ws)
    bruto = np.abs(W).sum(2, keepdims=True)
    W = np.where(bruto > apalancamiento_max, W * apalancamiento_max / np.maximum(bruto, 1e-12), W)
    cf = panel.cf
    o = np.where(panel.hay, panel.o, cf)
    with np.errstate(invalid="ignore", divide="ignore"):
        noche = np.nan_to_num(o[1:] / cf[:-1] - 1)
        sesion = np.nan_to_num(cf[1:] / o[1:] - 1)
    cpb = np.array([(costes.de(t)["comision_pb"] + costes.de(t)["deslizamiento_pb"]) / 1e4 for t in panel.tickers])
    R = np.zeros((K, T))
    h = np.zeros((K, N))
    for t in range(inicio, T):
        g = noche[t - 1]
        rp = h @ g
        h = h * (1 + g) / (1 + rp)[:, None]
        coste = 0.0
        if reb[t]:
            obj = W[:, t - 1]
            d = obj - h
            mover = panel.hay[t][None, :] & ((np.abs(d) >= umbral) | (obj == 0))
            d = np.where(mover, d, 0.0)
            coste = np.abs(d) @ cpb
            h = h + d
        s = sesion[t - 1]
        rs = h @ s
        h = h * (1 + s) / (1 + rs)[:, None]
        R[:, t] = (1 + rp) * (1 - coste) * (1 + rs) - 1
    return R


def barrido(panel, clase, espacio, fijos=None, frecuencia="diaria", costes=None, inicio=1, ppa=None, envolver=None):
    """Prueba todas las combinaciones de `espacio`. Devuelve combos, R (K, T) y métricas por combo.

    envolver(estrategia) permite aplicar el mismo reparto o volatilidad de cartera a cada combinación.
    """
    fijos = fijos or {}
    combos = rejilla(espacio)
    envolver = envolver or (lambda e: e)
    Ws = np.stack([envolver(clase(**{**fijos, **c})).pesos(panel) for c in combos])
    R = rendimientos(panel, Ws, frecuencia, costes, inicio)
    if ppa is None:
        from .metricas import periodos_por_anio
        ppa = periodos_por_anio(panel.fechas[max(inicio, 1) - 1:])
    r = R[:, max(inicio, 1):]
    m = r.mean(1)
    s = r.std(1, ddof=1)
    eq = np.cumprod(1 + r, 1)
    pico = np.maximum.accumulate(eq, 1)
    anios = r.shape[1] / ppa
    return {
        "combos": combos,
        "R": R,
        "sharpe": np.where(s > 0, m / np.where(s > 0, s, 1) * math.sqrt(ppa), 0.0),
        "cagr": eq[:, -1] ** (1 / anios) - 1,
        "caida_maxima": (eq / pico - 1).min(1),
        "inicio": max(inicio, 1),
        "ppa": ppa,
    }
