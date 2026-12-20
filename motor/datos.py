"""Datos para el motor: proveedores de velas y el panel alineado que usan estrategias y backtest.

Un proveedor solo tiene que devolver velas con la forma de `yahoo.ohlc`:
{"ticker", "t": [fechas ISO], "o", "h", "l", "c", "v", y opcionalmente "moneda", "nombre"}.
Así cambiar de fuente (Yahoo para desarrollo, Polygon o Binance con la clave del cliente) no toca
nada más del motor.
"""
import csv
import json
import os

import numpy as np

from . import yahoo


class ProveedorCache:
    """Lee las velas ya guardadas en disco (carpeta `ohlc/` de la caché). No descarga nada."""

    nombre = "cache"

    def __init__(self, dir_cache):
        self.dir = dir_cache

    def velas(self, ticker, intervalo="1d"):
        base = os.path.join(self.dir, "ohlc", f"{yahoo._slug(ticker.strip().upper())}.{intervalo}")
        if not os.path.exists(base + ".csv"):
            raise ValueError(f"No cached data for {ticker} ({intervalo})")
        with open(base + ".csv", encoding="utf-8") as f:
            filas = list(csv.reader(f))[1:]
        info = json.load(open(base + ".json", encoding="utf-8")) if os.path.exists(base + ".json") else {}
        out = {"ticker": ticker.upper(), "intervalo": intervalo, **info, "t": [], "o": [], "h": [], "l": [], "c": [], "v": []}
        for r in filas:
            out["t"].append(r[0])
            for k, x in zip("ohlc", r[1:5]):
                out[k].append(float(x))
            out["v"].append(int(float(r[5])))
        return out


class ProveedorYahoo(ProveedorCache):
    """Descarga de Yahoo Finance con caché. Solo uso personal y desarrollo."""

    nombre = "yahoo"

    def velas(self, ticker, intervalo="1d"):
        return yahoo.ohlc(self.dir, ticker, intervalo)


class Panel:
    """Velas de varios activos sobre un calendario común (la unión de sus fechas).

    o, h, l, c, v: matrices (T, N). NaN donde el activo no tiene vela ese día (no cotiza: fin de
    semana para una acción, o antes de salir a bolsa). `cf` es el cierre arrastrado hacia delante,
    que sirve para valorar posiciones los días sin vela. `hay[t, i]` dice si se puede operar.
    """

    def __init__(self, fechas, tickers, o, h, l, c, v, info=None):
        self.fechas, self.tickers = list(fechas), list(tickers)
        self.o, self.h, self.l, self.c, self.v = o, h, l, c, v
        self.hay = ~np.isnan(o) & ~np.isnan(c)
        self.cf = _ffill(c)
        self.info = info or {}

    @property
    def T(self):
        return len(self.fechas)

    @property
    def N(self):
        return len(self.tickers)

    def recortar(self, fin):
        """El panel hasta la fila `fin` (excluida): lo que se sabía en ese momento."""
        s = slice(0, fin)
        return Panel(self.fechas[s], self.tickers, self.o[s], self.h[s], self.l[s], self.c[s], self.v[s], self.info)


def construir_panel(series, desde=None, hasta=None):
    """series: lista de velas (dicts de un proveedor) -> Panel."""
    fechas = sorted({t for s in series for t in s["t"] if (not desde or t >= desde) and (not hasta or t <= hasta)})
    pos = {f: i for i, f in enumerate(fechas)}
    T, N = len(fechas), len(series)
    m = {k: np.full((T, N), np.nan) for k in "ohlcv"}
    for j, s in enumerate(series):
        for i, t in enumerate(s["t"]):
            r = pos.get(t)
            if r is not None:
                for k in "ohlcv":
                    m[k][r, j] = s[k][i]
    info = {s["ticker"]: {"nombre": s.get("nombre", s["ticker"]), "moneda": s.get("moneda", "")} for s in series}
    return Panel(fechas, [s["ticker"] for s in series], m["o"], m["h"], m["l"], m["c"], m["v"], info)


def cargar_panel(proveedor, tickers, intervalo="1d", desde=None, hasta=None):
    return construir_panel([proveedor.velas(t, intervalo) for t in tickers], desde, hasta)


def _ffill(a):
    a = a.copy()
    for j in range(a.shape[1]):
        col = a[:, j]
        ok = ~np.isnan(col)
        idx = np.where(ok, np.arange(len(col)), 0)
        np.maximum.accumulate(idx, out=idx)
        rell = col[idx]
        rell[np.cumsum(ok) == 0] = np.nan
        a[:, j] = rell
    return a
