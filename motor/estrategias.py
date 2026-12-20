"""Estrategias: cada una convierte un Panel en pesos objetivo W (T, N).

Regla única: W[t] solo puede usar datos hasta el cierre de t. El motor ejecuta W[t] en la apertura
de t+1, así que una estrategia que cumpla la regla no puede mirar el futuro. Los tests lo comprueban
recalculando W con el panel recortado.

Pesos: fracción del capital. Positivo largo, negativo corto. El motor limita el apalancamiento.
"""
import numpy as np


class Estrategia:
    nombre = "estrategia"
    descripcion = ""
    parametros = {}  # nombre -> valor por defecto
    rejilla = {}     # parámetros que el walk-forward prueba por defecto
    exploracion = {} # rejilla amplia para el mapa de parámetros, el PBO y el CPCV

    def __init__(self, **p):
        desconocidos = set(p) - set(self.parametros)
        if desconocidos:
            raise ValueError(f"{self.nombre}: unknown parameters {sorted(desconocidos)}")
        self.p = {**self.parametros, **p}

    def pesos(self, panel):
        raise NotImplementedError

    def __repr__(self):
        return f"{self.nombre}({', '.join(f'{k}={v}' for k, v in self.p.items())})"


# ---------------------------------------------------------------- utilidades (por columna, sin futuro)
def _rendimientos_log(cf):
    r = np.full_like(cf, np.nan)
    r[1:] = np.log(cf[1:] / cf[:-1])
    return r


def media_movil(x, n):
    """Media de las últimas n observaciones válidas de cada columna, en cada fila."""
    out = np.full_like(x, np.nan)
    for j in range(x.shape[1]):
        col = x[:, j]
        ok = ~np.isnan(col)
        v = np.where(ok, col, 0.0)
        cs, cn = np.cumsum(v), np.cumsum(ok)
        s = cs - np.concatenate([np.zeros(n), cs[:-n]]) if len(cs) > n else cs
        k = cn - np.concatenate([np.zeros(n), cn[:-n]]) if len(cn) > n else cn
        out[:, j] = np.where((k == n) & ok, s / np.maximum(k, 1), np.nan)
    return out


def desviacion_movil(x, n):
    m = media_movil(x, n)
    m2 = media_movil(x * x, n)
    return np.sqrt(np.maximum(m2 - m * m, 0) * n / max(n - 1, 1))


def retraso(x, n):
    out = np.full_like(x, np.nan)
    if n < len(x):
        out[n:] = x[:-n] if n else x
    return out


def rsi(c, n=14):
    d = np.full_like(c, np.nan)
    d[1:] = c[1:] - c[:-1]
    sube, baja = np.where(d > 0, d, 0.0), np.where(d < 0, -d, 0.0)
    sube[np.isnan(d)] = np.nan
    baja[np.isnan(d)] = np.nan
    ms, mb = media_movil(sube, n), media_movil(baja, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(mb == 0, 100.0, 100 - 100 / (1 + ms / mb))


def _periodos_por_anio(panel):
    """Factor de anualización fijo (no puede depender de fechas futuras): 365 si hay cripto en el
    panel (cotiza todos los días), 252 si no; en intradía, por las velas del primer día."""
    from .costes import clase_de
    dias = 365 if any(clase_de(t) == "cripto" for t in panel.tickers) else 252
    if panel.fechas and len(panel.fechas[0]) > 10:
        primero = panel.fechas[0][:10]
        return dias * max(sum(1 for f in panel.fechas[:500] if f[:10] == primero), 1)
    return dias


def _limpio(W, panel):
    W = np.where(np.isnan(W), 0.0, W)
    W[np.isnan(panel.cf)] = 0.0
    return W


# ---------------------------------------------------------------- estrategias de serie
class CompraMantener(Estrategia):
    nombre = "compra_mantener"
    descripcion = "Equal weight in every asset from the day it starts trading. The baseline to compare against."
    parametros = {}

    def pesos(self, panel):
        vivos = ~np.isnan(panel.cf)
        n = vivos.sum(1, keepdims=True)
        return np.where(vivos, 1.0 / np.maximum(n, 1), 0.0)


class Tendencia(Estrategia):
    nombre = "tendencia"
    descripcion = ("Time-series momentum: long if the asset rose over the lookback, flat (or short) if it fell. "
                   "Each position is scaled to contribute the same volatility.")
    parametros = {"ventana": 252, "vol_objetivo": 0.10, "ventana_vol": 60, "largo_corto": False}
    rejilla = {"ventana": [63, 126, 252]}
    exploracion = {"ventana": [21, 42, 63, 105, 126, 189, 252, 315]}

    def pesos(self, panel):
        p, cf = self.p, panel.cf
        senal = np.sign(cf / retraso(cf, p["ventana"]) - 1)
        if not p["largo_corto"]:
            senal = np.maximum(senal, 0)
        vol = desviacion_movil(_rendimientos_log(cf), p["ventana_vol"]) * np.sqrt(_periodos_por_anio(panel))
        vivos = (~np.isnan(senal)).sum(1, keepdims=True)
        with np.errstate(divide="ignore", invalid="ignore"):
            W = senal * p["vol_objetivo"] / vol / np.maximum(vivos, 1)
        return _limpio(W, panel)


class CruceMedias(Estrategia):
    nombre = "cruce_medias"
    descripcion = "Long when the fast average is above the slow one. Equal weight across assets with a signal."
    parametros = {"rapida": 50, "lenta": 200, "largo_corto": False}
    rejilla = {"rapida": [20, 50], "lenta": [100, 200]}
    exploracion = {"rapida": [10, 20, 30, 50, 75], "lenta": [100, 150, 200, 250]}

    def pesos(self, panel):
        p = self.p
        r, l = media_movil(panel.cf, p["rapida"]), media_movil(panel.cf, p["lenta"])
        senal = np.where(np.isnan(r) | np.isnan(l), np.nan, np.where(r > l, 1.0, -1.0 if p["largo_corto"] else 0.0))
        n = (~np.isnan(senal)).sum(1, keepdims=True)
        return _limpio(senal / np.maximum(n, 1), panel)


class ReversionRSI(Estrategia):
    nombre = "reversion_rsi"
    descripcion = "Buys when the RSI drops below the entry level and sells when it rises above the exit level."
    parametros = {"n": 14, "entrada": 30.0, "salida": 55.0}
    rejilla = {"entrada": [25.0, 30.0, 35.0], "salida": [50.0, 60.0]}
    exploracion = {"entrada": [20.0, 25.0, 30.0, 35.0, 40.0], "salida": [50.0, 55.0, 60.0, 70.0]}

    def pesos(self, panel):
        p = self.p
        x = rsi(panel.cf, p["n"])
        dentro = np.zeros(panel.N, bool)
        S = np.zeros_like(x)
        for t in range(panel.T):
            v = x[t]
            dentro = np.where(~dentro & (v < p["entrada"]), True, dentro)
            dentro = np.where(dentro & (v > p["salida"]), False, dentro)
            S[t] = dentro
        return _limpio(S / max(panel.N, 1), panel)


# ---------------------------------------------------------------- estrategias de sección cruzada
class MomentoRelativo(Estrategia):
    nombre = "momento_relativo"
    descripcion = ("Buys the k assets that rose most over the lookback, skipping the last month "
                   "(which tends to revert). Optional: only if their return is positive.")
    parametros = {"ventana": 252, "saltar": 21, "top": 3, "solo_positivos": True}
    rejilla = {"ventana": [126, 252], "top": [1, 2, 3]}
    exploracion = {"ventana": [63, 126, 189, 252, 315], "top": [1, 2, 3, 4]}

    def pesos(self, panel):
        p, cf = self.p, panel.cf
        ret = retraso(cf, p["saltar"]) / retraso(cf, p["ventana"]) - 1
        W = np.zeros_like(cf)
        for t in range(panel.T):
            r = ret[t]
            ok = ~np.isnan(r)
            if p["solo_positivos"]:
                ok &= r > 0
            idx = np.where(ok)[0]
            if not len(idx):
                continue
            elegidos = idx[np.argsort(-r[idx])[: p["top"]]]
            W[t, elegidos] = 1.0 / p["top"]
        return _limpio(W, panel)


class VolatilidadObjetivo(Estrategia):
    """Envoltorio: escala otra estrategia para que la cartera apunte a una volatilidad anual fija."""
    nombre = "vol_objetivo"
    descripcion = "Scales another strategy's total exposure to hold a target annual volatility."
    parametros = {"base": None, "vol_objetivo": 0.10, "ventana": 60, "maximo": 1.5}

    def pesos(self, panel):
        p = self.p
        W = p["base"].pesos(panel)
        r = _rendimientos_log(panel.cf)
        r = np.where(np.isnan(r), 0.0, r)
        rc = np.zeros(panel.T)
        rc[1:] = (W[:-1] * r[1:]).sum(1)  # rentabilidad de la cartera con los pesos de ayer
        vol = desviacion_movil(rc[:, None], p["ventana"])[:, 0] * np.sqrt(_periodos_por_anio(panel))
        with np.errstate(divide="ignore", invalid="ignore"):
            k = np.clip(np.where(vol > 0, p["vol_objetivo"] / vol, 0.0), 0, p["maximo"])
        k = np.where(np.isnan(k), 0.0, k)
        return W * k[:, None]


CATALOGO = {c.nombre: c for c in (CompraMantener, Tendencia, CruceMedias, ReversionRSI, MomentoRelativo)}
