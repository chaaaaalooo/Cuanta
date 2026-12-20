#!/usr/bin/env python3
"""Cuanta: gestor de inversiones cuantitativo que vive en Obsidian.

Lee tu cartera (_datos/cartera.csv), descarga precios de mercado, y escribe en tu vault:
  - 10 Mi cartera/Cartera.md   valor, rentabilidad, pesos reales vs objetivo, plan de rebalanceo
  - 10 Mi cartera/Riesgo.md    volatilidad, drawdown, VaR/CVaR, beta, correlaciones, contribución al riesgo
  - 10 Mi cartera/Tareas.md    tareas fechadas (rebalanceos, aportaciones, alertas, revisiones)
  - 30 Backtests/<id>.md       backtests de estrategias con métricas y gráficos, vs un índice

Uso:
    python3 cuanta.py todo                      # precios + cartera + riesgo + backtests + tareas
    python3 cuanta.py cartera | riesgo | tareas
    python3 cuanta.py backtest momentum_dual --activos SPY,EFA --refugio AGG --cash BIL
    python3 cuanta.py estrategias               # lista de estrategias disponibles
    python3 cuanta.py senales | proyeccion | optimizar | fiscal
    python3 cuanta.py operar comprar VWCE.DE 2 112.5 --comision 1 --nota "aportación"

Requiere Python 3.9+ y numpy. Datos: Yahoo Finance (gratis, sin clave), con caché local.
Cuanta es una herramienta de análisis: no da recomendaciones de inversión personalizadas.
"""
import argparse
import csv
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analitica as AN  # noqa: E402

VERSION = "0.3.0"
PTR = os.path.expanduser("~/.config/cuanta/vault.txt")
DIAS_ANIO = 252

CONFIG_BASE = {
    "moneda": "EUR",
    "benchmark": "VWCE.DE",
    "libre_riesgo": 0.02,
    "aportacion_mensual": 300,
    "dia_aportacion": 1,
    "banda_rebalanceo": 0.05,
    "efectivo": 0,
    "coste_operacion": 0.001,
    "alerta_caida": 0.20,
    "backtests": [
        {"id": "Comprar y mantener S&P 500", "estrategia": "comprar_mantener", "activos": ["SPY"]},
        {"id": "Cartera 60-40", "estrategia": "cartera_fija", "activos": ["SPY", "AGG"], "pesos": [0.6, 0.4],
         "rebal": "mensual"},
        {"id": "Tendencia SMA200", "estrategia": "tendencia", "activos": ["SPY"], "refugio": "BIL", "sma": 200},
        {"id": "Momentum dual (GEM)", "estrategia": "momentum_dual", "activos": ["SPY", "EFA"], "refugio": "AGG",
         "cash": "BIL", "meses": 12},
        {"id": "Volatilidad inversa", "estrategia": "volatilidad_inversa", "activos": ["SPY", "TLT", "GLD", "EFA"],
         "ventana": 63},
        {"id": "Rotación por momentum", "estrategia": "rotacion", "activos": ["SPY", "EFA", "EEM", "TLT", "GLD"],
         "top": 2, "meses": 6, "cash": "BIL"},
    ],
    "benchmark_backtests": "SPY",
    "horizonte_anios": 25,
    "gasto_anual_objetivo": 24000,
    "inflacion": 0.025,
    "crecimiento_aportacion": 0.02,
    "tope_peso": 0.6,
    "indices_regimen": ["SPY", "VWCE.DE"],
}

CARTERA_EJEMPLO = """ticker,nombre,clase,cantidad,coste_medio,peso_objetivo
VWCE.DE,Vanguard FTSE All-World,Renta variable global,40,110.00,0.60
IS3N.DE,iShares MSCI EM IMI,Renta variable emergente,60,30.00,0.10
VAGF.DE,Vanguard Global Aggregate Bond EUR-H,Renta fija,120,24.50,0.20
4GLD.DE,Xetra-Gold,Oro,25,60.00,0.05
BTC-EUR,Bitcoin,Cripto,0.01,60000,0.05
# EJEMPLO: sustituye estas filas por tus posiciones reales y borra esta línea,,,,,
"""


# ===================================================================== utilidades
def eur(v, moneda="€", signo=False):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    t = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if v < 0:
        return f"−{t} {moneda}"
    return f"+{t} {moneda}" if signo and v > 0 else f"{t} {moneda}"


def pct(v, dec=1, signo=False):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    s = f"{abs(v) * 100:.{dec}f}".replace(".", ",") + " %"
    if v < 0:
        return "−" + s
    return ("+" + s) if signo and v > 0 else s


def num(v, dec=2):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    return f"{v:.{dec}f}".replace(".", ",")


def escribir(ruta, texto):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(texto)
    os.replace(tmp, ruta)


def leer(ruta, defecto=""):
    if not os.path.exists(ruta):
        return defecto
    with open(ruta, encoding="utf-8") as f:
        return f.read()


def slug(s):
    return re.sub(r"\s+", " ", re.sub(r"[^\w.\- ]+", "", s)).strip()


def md(s):
    return str(s).replace("|", "/")


def link(texto, ruta_rel):
    return f"[{texto}]({urllib.parse.quote(ruta_rel)})"


# ===================================================================== vault
class Vault:
    def __init__(self, raiz):
        self.raiz = os.path.abspath(os.path.expanduser(raiz))
        self.datos = os.path.join(self.raiz, "_datos")
        self.cache = os.path.join(self.datos, "precios")
        self.cartera_csv = os.path.join(self.datos, "cartera.csv")
        self.config_json = os.path.join(self.datos, "config.json")
        self.dir_cartera = os.path.join(self.raiz, "10 Mi cartera")
        self.dir_bt = os.path.join(self.raiz, "30 Backtests")
        self.dir_fin = os.path.join(self.raiz, "40 Finanzas personales")

    def config(self):
        cfg = dict(CONFIG_BASE)
        if os.path.exists(self.config_json):
            cfg.update(json.loads(leer(self.config_json)))
        return cfg

    def iniciar(self):
        os.makedirs(self.cache, exist_ok=True)
        creados = []
        if not os.path.exists(self.config_json):
            escribir(self.config_json, json.dumps(CONFIG_BASE, ensure_ascii=False, indent=2))
            creados.append("_datos/config.json")
        if not os.path.exists(self.cartera_csv):
            escribir(self.cartera_csv, CARTERA_EJEMPLO)
            creados.append("_datos/cartera.csv (EJEMPLO: pon tus posiciones)")
        os.makedirs(os.path.dirname(PTR), exist_ok=True)
        with open(PTR, "w", encoding="utf-8") as f:
            f.write(self.raiz)
        return creados


def resolver_vault(arg):
    if arg:
        return Vault(arg)
    if os.environ.get("CUANTA_VAULT"):
        return Vault(os.environ["CUANTA_VAULT"])
    if os.path.exists(PTR):
        return Vault(leer(PTR).strip())
    return Vault("~/Documents/Cuanta")


# ===================================================================== datos de mercado
class Serie:
    def __init__(self, ticker, fechas, precio, moneda, nombre):
        self.ticker, self.fechas, self.precio, self.moneda, self.nombre = ticker, fechas, precio, moneda, nombre


def _descargar_yahoo(ticker):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(ticker) +
           f"?period1=0&period2={int(time.time())}&interval=1d&events=div%2Csplit&includeAdjustedClose=true")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (cuanta)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.loads(r.read().decode())
    res = (d.get("chart") or {}).get("result")
    if not res:
        raise ValueError(f"Yahoo no devuelve datos para {ticker}")
    res = res[0]
    meta = res.get("meta", {})
    ts = res.get("timestamp") or []
    ind = res.get("indicators", {})
    adj = (ind.get("adjclose") or [{}])[0].get("adjclose") or ind.get("quote", [{}])[0].get("close") or []
    off = meta.get("gmtoffset", 0)
    filas = []
    for t, p in zip(ts, adj):
        if p is None or p <= 0:
            continue
        filas.append((datetime.utcfromtimestamp(t + off).date().isoformat(), float(p)))
    # una fila por día (Yahoo a veces repite el último)
    dedup = {}
    for f, p in filas:
        dedup[f] = p
    filas = sorted(dedup.items())
    if len(filas) > 60:
        d = np.diff(np.array([f for f, _ in filas[-60:]], dtype="datetime64[D]")).astype(int)
        if np.median(d) > 3:
            raise ValueError(f"{ticker}: Yahoo devolvió datos no diarios")
    return filas, meta.get("currency", ""), meta.get("longName") or meta.get("shortName") or ticker


def _descargar_bce(desde, hacia):
    """Tipos de cambio oficiales del BCE (vía Frankfurter, MIT; datos del BCE de reutilización libre)."""
    url = f"https://api.frankfurter.dev/v1/1999-01-04..?from={desde}&to={hacia}"
    req = urllib.request.Request(url, headers={"User-Agent": "cuanta"})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.loads(r.read().decode())
    filas = sorted((f, float(x[hacia])) for f, x in d["rates"].items() if hacia in x)
    if len(filas) < 100:
        raise ValueError("BCE: pocos datos")
    return filas, hacia, f"{desde}/{hacia} (BCE)"


def precios(v, ticker, max_horas=12):
    os.makedirs(v.cache, exist_ok=True)
    ruta = os.path.join(v.cache, slug(ticker) + ".csv")
    meta_ruta = ruta[:-4] + ".json"
    fresco = os.path.exists(ruta) and (time.time() - os.path.getmtime(ruta)) < max_horas * 3600
    if not fresco:
        try:
            fx = re.match(r"^([A-Z]{3})([A-Z]{3})=X$", ticker)
            try:
                filas, moneda, nombre = _descargar_bce(fx.group(1), fx.group(2)) if fx else _descargar_yahoo(ticker)
            except Exception:
                if not fx:
                    raise
                filas, moneda, nombre = _descargar_yahoo(ticker)
            with open(ruta, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["fecha", "precio_ajustado"])
                w.writerows(filas)
            escribir(meta_ruta, json.dumps({"moneda": moneda, "nombre": nombre}))
        except Exception as e:
            if not os.path.exists(ruta):
                raise RuntimeError(f"No hay datos de {ticker}: {e}")
            print(f"  ! {ticker}: sin conexión, uso la caché ({e})", file=sys.stderr)
    with open(ruta, encoding="utf-8") as f:
        filas = list(csv.reader(f))[1:]
    meta = json.loads(leer(meta_ruta, "{}") or "{}")
    fechas = np.array([r[0] for r in filas], dtype="datetime64[D]")
    return Serie(ticker, fechas, np.array([float(r[1]) for r in filas]), meta.get("moneda", ""),
                 meta.get("nombre", ticker))


def alinear(series):
    """Fechas comunes a todas las series -> (fechas, matriz precios n×k)."""
    comunes = series[0].fechas
    for s in series[1:]:
        comunes = np.intersect1d(comunes, s.fechas)
    cols = []
    for s in series:
        idx = np.searchsorted(s.fechas, comunes)
        cols.append(s.precio[idx])
    return comunes, np.column_stack(cols)


def en_moneda(v, serie, base):
    """Convierte una serie a la moneda base con el tipo de cambio diario."""
    mon = (serie.moneda or base).upper()
    if mon in ("", base.upper()):
        return serie
    factor = 1.0
    if mon == "GBP" and serie.moneda == "GBp":  # peniques
        factor = 0.01
    fx = precios(v, f"{mon}{base.upper()}=X")
    idx = np.searchsorted(fx.fechas, serie.fechas, side="right") - 1
    ok = idx >= 0
    p = serie.precio[ok] * fx.precio[idx[ok]] * factor
    return Serie(serie.ticker, serie.fechas[ok], p, base, serie.nombre)


# ===================================================================== métricas
def metricas(valor, fechas, rf=0.0):
    r = valor[1:] / valor[:-1] - 1
    anios = max((fechas[-1] - fechas[0]).astype(int) / 365.25, 1e-9)
    cagr = (valor[-1] / valor[0]) ** (1 / anios) - 1
    vol = r.std(ddof=1) * math.sqrt(DIAS_ANIO) if len(r) > 1 else float("nan")
    exceso = r - rf / DIAS_ANIO
    sharpe = exceso.mean() / r.std(ddof=1) * math.sqrt(DIAS_ANIO) if r.std() > 0 else float("nan")
    neg = r[r < 0]
    dd_std = math.sqrt((np.minimum(r, 0) ** 2).mean()) * math.sqrt(DIAS_ANIO) if len(neg) else float("nan")
    sortino = (r.mean() * DIAS_ANIO - rf) / dd_std if dd_std and not math.isnan(dd_std) else float("nan")
    pico = np.maximum.accumulate(valor)
    dd = valor / pico - 1
    maxdd = dd.min()
    calmar = cagr / abs(maxdd) if maxdd < 0 else float("nan")
    # años naturales
    anios_ret = {}
    ys = fechas.astype("datetime64[Y]").astype(int) + 1970
    for y in np.unique(ys):
        sel = np.where(ys == y)[0]
        ini = valor[sel[0] - 1] if sel[0] > 0 else valor[sel[0]]
        anios_ret[int(y)] = valor[sel[-1]] / ini - 1
    ms = fechas.astype("datetime64[M]")
    fin_mes = np.r_[ms[1:] != ms[:-1], True]
    vm = valor[fin_mes]
    rm = vm[1:] / vm[:-1] - 1
    return {"cagr": cagr, "vol": vol, "sharpe": sharpe, "sortino": sortino, "maxdd": maxdd, "calmar": calmar,
            "total": valor[-1] / valor[0] - 1, "anios": anios, "dd": dd, "por_anio": anios_ret,
            "meses_pos": float((rm > 0).mean()) if len(rm) else float("nan"),
            "var95": float(np.percentile(r, 5)) if len(r) > 20 else float("nan"),
            "cvar95": float(r[r <= np.percentile(r, 5)].mean()) if len(r) > 20 else float("nan")}


# ===================================================================== motor de backtest
def fines_de_mes(fechas):
    m = fechas.astype("datetime64[M]")
    return np.r_[m[1:] != m[:-1], True]


def simular(P, objetivos, coste):
    """P: n×k precios. objetivos: n×k pesos decididos al cierre de t (NaN = no operar).
    Se ejecutan al cierre de t+1 (sin mirar al futuro). Devuelve curva de valor y rotación anual."""
    n, k = P.shape
    valor = np.full(n, np.nan)
    unidades = np.zeros(k)
    caja = 1.0
    pendiente = None
    rotacion = 0.0
    ini = None
    for t in range(n):
        if pendiente is not None:
            v = caja + unidades @ P[t]
            nuevas = pendiente * v / P[t]
            negociado = np.abs(nuevas - unidades) @ P[t]
            c = coste * negociado
            v_neto = v - c
            unidades = pendiente * v_neto / P[t]
            caja = v_neto - unidades @ P[t]
            rotacion += negociado / max(v, 1e-12)
            pendiente = None
            if ini is None:
                ini = t
        valor[t] = caja + unidades @ P[t]
        if not np.isnan(objetivos[t]).any():
            pendiente = np.nan_to_num(objetivos[t])
    if ini is None:
        raise RuntimeError("La estrategia nunca llegó a invertir (historia demasiado corta)")
    return valor, rotacion, ini


def _ret_periodo(P, t, dias):
    return P[t] / P[t - dias] - 1 if t >= dias else np.full(P.shape[1], np.nan)


ESTRATEGIAS = {
    "comprar_mantener": "Compra los activos a partes iguales el primer día y no vuelve a operar.",
    "cartera_fija": "Pesos fijos (p. ej. 60/40) con rebalanceo mensual, trimestral o anual.",
    "tendencia": "Cada fin de mes: si el activo está sobre su media de N días, invertido; si no, al refugio.",
    "momentum_dual": "Cada fin de mes: el mejor activo por momentum de N meses si bate al cash; si no, refugio (GEM).",
    "volatilidad_inversa": "Cada fin de mes, pesos inversamente proporcionales a la volatilidad reciente.",
    "rotacion": "Cada fin de mes, los N activos con mejor momentum que superan al cash; el resto, a cash.",
}


def construir(spec, P, fechas, tickers):
    n, k = P.shape
    O = np.full((n, k), np.nan)
    fm = fines_de_mes(fechas)
    e = spec["estrategia"]
    ix = {t: i for i, t in enumerate(tickers)}
    act = [ix[a] for a in spec["activos"]]
    if e == "comprar_mantener":
        w = np.zeros(k)
        w[act] = 1 / len(act)
        O[0] = w
    elif e == "cartera_fija":
        pesos = np.array(spec.get("pesos") or [1 / len(act)] * len(act), dtype=float)
        pesos = pesos / pesos.sum()
        reb = spec.get("rebal", "mensual")
        m = fechas.astype("datetime64[M]").astype(int)
        for t in range(n):
            if not fm[t]:
                continue
            mes = m[t] % 12 + 1
            if reb == "mensual" or (reb == "trimestral" and mes % 3 == 0) or (reb == "anual" and mes == 12) or t == 0:
                w = np.zeros(k)
                w[act] = pesos
                O[t] = w
        w = np.zeros(k)
        w[act] = pesos
        O[0] = w
    elif e == "tendencia":
        a, ref, N = act[0], ix[spec["refugio"]], int(spec.get("sma", 200))
        cs = np.cumsum(P[:, a])
        for t in range(N, n):
            if fm[t]:
                sma = (cs[t] - cs[t - N]) / N
                w = np.zeros(k)
                w[a if P[t, a] > sma else ref] = 1
                O[t] = w
    elif e == "momentum_dual":
        d = int(spec.get("meses", 12)) * 21
        cash, ref = ix[spec["cash"]], ix[spec["refugio"]]
        for t in range(d, n):
            if fm[t]:
                r = _ret_periodo(P, t, d)
                mejor = max(act, key=lambda i: r[i])
                w = np.zeros(k)
                w[mejor if r[mejor] > r[cash] else ref] = 1
                O[t] = w
    elif e == "volatilidad_inversa":
        N = int(spec.get("ventana", 63))
        R = P[1:] / P[:-1] - 1
        for t in range(N + 1, n):
            if fm[t]:
                vol = R[t - N:t][:, act].std(axis=0, ddof=1)
                inv = 1 / np.maximum(vol, 1e-6)
                w = np.zeros(k)
                w[act] = inv / inv.sum()
                O[t] = w
    elif e == "rotacion":
        d = int(spec.get("meses", 6)) * 21
        top = int(spec.get("top", 2))
        cash = ix[spec["cash"]]
        for t in range(d, n):
            if fm[t]:
                r = _ret_periodo(P, t, d)
                orden = sorted(act, key=lambda i: -r[i])[:top]
                w = np.zeros(k)
                for i in orden:
                    w[i if r[i] > r[cash] else cash] += 1 / top
                O[t] = w
    else:
        raise ValueError(f"Estrategia desconocida: {e}. Opciones: {', '.join(ESTRATEGIAS)}")
    return O


def tickers_de(spec):
    ts = list(spec["activos"])
    for c in ("refugio", "cash"):
        if spec.get(c) and spec[c] not in ts:
            ts.append(spec[c])
    return ts


def backtest(v, spec, cfg):
    tick = tickers_de(spec)
    bench = spec.get("benchmark") or cfg.get("benchmark_backtests", "SPY")
    todas = tick + ([bench] if bench not in tick else [])
    series = [precios(v, t) for t in todas]
    fechas, P = alinear(series)
    if len(fechas) < 300:
        raise RuntimeError("Historia común demasiado corta (< 300 días)")
    O = construir(spec, P, fechas, todas)
    valor, rot, ini = simular(P, O, cfg.get("coste_operacion", 0.001))
    valor, f = valor[ini:], fechas[ini:]
    valor = valor / valor[0]
    b = P[ini:, todas.index(bench)]
    b = b / b[0]
    rf = cfg.get("libre_riesgo", 0.0)
    m, mb = metricas(valor, f, rf), metricas(b, f, rf)
    m["rotacion"] = rot / max(m["anios"], 1e-9)
    rf_ = rf
    # pesos actuales (última decisión)
    dec = O[~np.isnan(O).any(axis=1)]
    dec_f = fechas[~np.isnan(O).any(axis=1)]
    ult = dec[-1] if len(dec) else None
    prev = dec[-2] if len(dec) > 1 else None
    return {"spec": spec, "fechas": f, "valor": valor, "bench": b, "bench_t": bench, "m": m, "mb": mb,
            "tickers": todas, "ultimos_pesos": ult, "pesos_previos": prev,
            "fecha_decision": str(dec_f[-1]) if len(dec_f) else "", "rf": rf_,
            "nombres": {s.ticker: s.nombre for s in series}}


# ===================================================================== gráficos SVG
COLORES = ["#7c5cff", "#9a9a9a", "#2fb39a", "#e0623b", "#3ba5e0", "#e0c33b", "#d65db1", "#56c271"]


def svg_lineas(fechas, series, titulo, log=True, ancho=760, alto=320, formato=None):
    izq, der, arr, abj = 60, 20, 40, 30
    ys = [np.log(s) if log else s for _, s in series]
    lo = min(float(np.nanmin(y)) for y in ys)
    hi = max(float(np.nanmax(y)) for y in ys)
    hi = hi if hi > lo else lo + 1
    n = len(fechas)
    paso = max(1, n // 600)
    X = lambda i: izq + (ancho - izq - der) * i / max(n - 1, 1)
    Y = lambda y: arr + (alto - arr - abj) * (1 - (y - lo) / (hi - lo))
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ancho} {alto}" '
           f'font-family="-apple-system,Segoe UI,sans-serif" font-size="12">',
           f'<text x="0" y="18" font-size="15" font-weight="600" fill="#888">{titulo}</text>']
    for j in range(5):
        yv = lo + (hi - lo) * j / 4
        etiqueta = formato(math.exp(yv) if log else yv) if formato else f"{math.exp(yv) if log else yv:.2f}"
        out.append(f'<line x1="{izq}" x2="{ancho - der}" y1="{Y(yv):.1f}" y2="{Y(yv):.1f}" stroke="#8884" />')
        out.append(f'<text x="{izq - 6}" y="{Y(yv) + 4:.1f}" text-anchor="end" fill="#888">{etiqueta}</text>')
    anios = fechas.astype("datetime64[Y]")
    cambios = np.where(np.r_[True, anios[1:] != anios[:-1]])[0]
    salto = max(1, len(cambios) // 8)
    for i in cambios[::salto]:
        out.append(f'<text x="{X(i):.1f}" y="{alto - 8}" text-anchor="middle" fill="#888">{str(anios[i])}</text>')
    for c, ((nombre, _), y) in enumerate(zip(series, ys)):
        pts = " ".join(f"{X(i):.1f},{Y(y[i]):.1f}" for i in range(0, n, paso) if not np.isnan(y[i]))
        out.append(f'<polyline points="{pts}" fill="none" stroke="{COLORES[c % 8]}" stroke-width="{2.2 if c == 0 else 1.6}"/>')
        out.append(f'<rect x="{ancho - 240 + c * 0}" y="{8 + c * 16}" width="10" height="10" fill="{COLORES[c % 8]}"/>'
                   f'<text x="{ancho - 225}" y="{17 + c * 16}" fill="#888">{nombre}</text>')
    out.append("</svg>")
    return "\n".join(out)


def svg_drawdown(fechas, dd, titulo, ancho=760, alto=200):
    izq, der, arr, abj = 60, 20, 30, 25
    lo = min(float(dd.min()), -0.01)
    n = len(dd)
    paso = max(1, n // 600)
    X = lambda i: izq + (ancho - izq - der) * i / max(n - 1, 1)
    Y = lambda y: arr + (alto - arr - abj) * (y / lo)
    pts = [f"{X(0):.1f},{Y(0):.1f}"] + [f"{X(i):.1f},{Y(dd[i]):.1f}" for i in range(0, n, paso)] + [f"{X(n - 1):.1f},{Y(0):.1f}"]
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ancho} {alto}" '
           f'font-family="-apple-system,Segoe UI,sans-serif" font-size="12">',
           f'<text x="0" y="16" font-size="14" font-weight="600" fill="#888">{titulo}</text>',
           f'<polygon points="{" ".join(pts)}" fill="#e0623b55" stroke="#e0623b" stroke-width="1.2"/>']
    for j in range(4):
        yv = lo * j / 3
        out.append(f'<text x="{izq - 6}" y="{Y(yv) + 4:.1f}" text-anchor="end" fill="#888">{pct(yv, 0)}</text>')
    out.append("</svg>")
    return "\n".join(out)


def svg_pesos(filas, titulo, ancho=760):
    """filas: [(nombre, real, objetivo)]"""
    h = 34
    alto = 50 + h * len(filas)
    izq = 190
    mx = max(max(r, o) for _, r, o in filas) or 1
    W = ancho - izq - 90
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ancho} {alto}" '
           f'font-family="-apple-system,Segoe UI,sans-serif" font-size="12">',
           f'<text x="0" y="18" font-size="15" font-weight="600" fill="#888">{titulo}</text>',
           f'<rect x="{ancho - 230}" y="8" width="10" height="10" fill="#7c5cff"/><text x="{ancho - 215}" y="17" fill="#888">Real</text>',
           f'<rect x="{ancho - 160}" y="8" width="10" height="3" y2="0" fill="#e0c33b"/><text x="{ancho - 145}" y="17" fill="#888">Objetivo</text>']
    for i, (nombre, r, o) in enumerate(filas):
        y = 36 + i * h
        out.append(f'<text x="{izq - 8}" y="{y + 15}" text-anchor="end" fill="#888">{md(nombre)[:26]}</text>')
        out.append(f'<rect x="{izq}" y="{y + 3}" width="{W * r / mx:.1f}" height="16" rx="3" fill="#7c5cff"/>')
        out.append(f'<rect x="{izq + W * o / mx - 1.5:.1f}" y="{y}" width="3" height="22" fill="#e0c33b"/>')
        out.append(f'<text x="{izq + W * max(r, o) / mx + 8:.1f}" y="{y + 15}" fill="#888">{pct(r)} / {pct(o)}</text>')
    out.append("</svg>")
    return "\n".join(out)


# ===================================================================== cartera
def leer_cartera(v):
    with open(v.cartera_csv, encoding="utf-8") as f:
        filas = [r for r in csv.DictReader(f) if r.get("ticker", "").strip() and not r["ticker"].startswith("#")]
    pos = []
    for r in filas:
        pos.append({"ticker": r["ticker"].strip(), "nombre": (r.get("nombre") or r["ticker"]).strip(),
                    "clase": (r.get("clase") or "").strip(), "cantidad": float(r.get("cantidad") or 0),
                    "coste_medio": float(r.get("coste_medio") or 0),
                    "objetivo": float(r.get("peso_objetivo") or 0)})
    tot = sum(p["objetivo"] for p in pos)
    if tot > 0:
        for p in pos:
            p["objetivo"] /= tot
    return pos


def estado_cartera(v, cfg):
    base = cfg["moneda"]
    pos = leer_cartera(v)
    for p in pos:
        s_orig = precios(v, p["ticker"])
        s = en_moneda(v, s_orig, base)
        p["serie"] = s
        p["moneda_orig"] = s_orig.moneda
        p["precio"] = float(s.precio[-1])
        p["precio_orig"] = float(s_orig.precio[-1])
        p["fecha"] = str(s.fechas[-1])
        p["valor"] = p["cantidad"] * p["precio"]
        p["coste"] = p["cantidad"] * p["coste_medio"]
        cs = s.precio
        p["sma200"] = float(cs[-200:].mean()) if len(cs) >= 200 else float("nan")
        p["max52"] = float(cs[-252:].max())
        p["ret_1a"] = float(cs[-1] / cs[-253] - 1) if len(cs) > 253 else float("nan")
    efectivo = float(cfg.get("efectivo", 0))
    total = sum(p["valor"] for p in pos) + efectivo
    for p in pos:
        p["peso"] = p["valor"] / total if total else 0
        p["desv"] = p["peso"] - p["objetivo"]
    return pos, total, efectivo


def plan_aportacion(pos, total, aporte):
    """Reparte una aportación entre los activos más infraponderados (rebalanceo con flujos, sin vender)."""
    nuevo_total = total + aporte
    falta = {p["ticker"]: max(0.0, p["objetivo"] * nuevo_total - p["valor"]) for p in pos}
    s = sum(falta.values())
    if s <= 0:
        return {p["ticker"]: aporte * p["objetivo"] for p in pos}
    return {t: aporte * f / s for t, f in falta.items() if f > 0}


def plan_rebalanceo(pos, total, banda):
    """Órdenes para volver al objetivo cuando alguna posición se sale de la banda."""
    if not any(abs(p["desv"]) > banda for p in pos):
        return []
    return [(p["ticker"], p["nombre"], p["objetivo"] * total - p["valor"], p["precio"]) for p in pos
            if abs(p["objetivo"] * total - p["valor"]) > 1]


def cmd_cartera(v, cfg, quiet=False):
    pos, total, efectivo = estado_cartera(v, cfg)
    base = "€" if cfg["moneda"] == "EUR" else cfg["moneda"]
    coste = sum(p["coste"] for p in pos)
    pyg = sum(p["valor"] for p in pos) - coste
    banda = cfg["banda_rebalanceo"]
    graf = os.path.join(v.dir_cartera, "graficos")
    escribir(os.path.join(graf, "pesos.svg"),
             svg_pesos([(p["nombre"], p["peso"], p["objetivo"]) for p in pos], "Pesos reales vs objetivo"))
    clases = {}
    for p in pos:
        clases.setdefault(p["clase"] or "Sin clase", [0, 0])
        clases[p["clase"] or "Sin clase"][0] += p["peso"]
        clases[p["clase"] or "Sin clase"][1] += p["objetivo"]
    hoy = date.today().isoformat()
    ejemplo = "# EJEMPLO" in leer(v.cartera_csv)
    L = ["---", 'title: "Cartera"', f"date: {hoy}", "tags: [cuanta, cartera]", "tipo: cartera",
         f"valor: {total:.2f}", f"coste: {coste:.2f}", f"pyg: {pyg:.2f}",
         f"pyg_pct: {pyg / coste if coste else 0:.4f}", "generado_por: cuanta", "---", "", "# Cartera", ""]
    if ejemplo:
        L += ["> [!WARNING] Cartera de EJEMPLO", "> Edita `_datos/cartera.csv` con tus posiciones reales y vuelve a ejecutar `cuanta.py todo`.", ""]
    L += [f"Actualizado {hoy} con precios de cierre. Moneda: {cfg['moneda']}.", "",
          "| Valor | Invertido | Resultado | Efectivo |", "|---|---|---|---|",
          f"| **{eur(total, base)}** | {eur(coste, base)} | {eur(pyg, base, True)} ({pct(pyg / coste if coste else 0, 1, True)}) | {eur(efectivo, base)} |",
          "", "![Pesos](graficos/pesos.svg)", "",
          "## Posiciones", "",
          "| Activo | Precio | Valor | Peso | Objetivo | Desv. | Resultado | 1 año | Tendencia |",
          "|---|---|---|---|---|---|---|---|---|"]
    for p in sorted(pos, key=lambda p: -p["valor"]):
        r = p["valor"] - p["coste"]
        tend = "—" if math.isnan(p["sma200"]) else ("↗ sobre SMA200" if p["precio"] > p["sma200"] else "↘ bajo SMA200")
        alerta = " " if abs(p["desv"]) > banda else ""
        precio_txt = eur(p["precio_orig"], p["moneda_orig"] or base)
        L.append(f"| **{md(p['nombre'])}** `{p['ticker']}` | {precio_txt} | {eur(p['valor'], base)} | {pct(p['peso'])} | "
                 f"{pct(p['objetivo'])} | {pct(p['desv'], 1, True)}{alerta} | {eur(r, base, True)} | {pct(p['ret_1a'], 1, True)} | {tend} |")
    L += ["", "## Por clase de activo", "", "| Clase | Real | Objetivo |", "|---|---|---|"]
    for c, (r, o) in sorted(clases.items(), key=lambda x: -x[1][0]):
        L.append(f"| {md(c)} | {pct(r)} | {pct(o)} |")
    reb = plan_rebalanceo(pos, total, banda)
    L += ["", f"## Rebalanceo (banda ±{pct(banda, 0)})", ""]
    if reb:
        L.append("Alguna posición está fuera de la banda. Para volver al objetivo:")
        L.append("")
        for t, nombre, delta, precio in sorted(reb, key=lambda x: x[2]):
            accion = "Comprar" if delta > 0 else "Vender"
            L.append(f"- {accion} {eur(abs(delta), base)} de {md(nombre)} (≈ {abs(delta) / precio:.4g} uds.)")
        L.append("")
        L.append("> [!TIP] Antes de vender, mira si basta con dirigir las aportaciones al activo infraponderado (sin coste fiscal).")
    else:
        L.append("Todo dentro de la banda. No hace falta operar.")
    ap = plan_aportacion(pos, total, cfg["aportacion_mensual"])
    L += ["", f"## Próxima aportación ({eur(cfg['aportacion_mensual'], base)})", "",
          "Reparto que acerca la cartera al objetivo sin vender nada:", ""]
    for t, x in sorted(ap.items(), key=lambda x: -x[1]):
        p = next(p for p in pos if p["ticker"] == t)
        L.append(f"- {md(p['nombre'])}: {eur(x, base)} (≈ {x / p['precio']:.4g} uds.)")
    precios_ = {p["ticker"]: p["precio"] for p in pos}
    frac = {p["ticker"]: ("-" in p["ticker"] or "cripto" in p["clase"].lower()) for p in pos}
    uds, sobra = AN.asignacion_discreta(ap, precios_, frac, cfg["aportacion_mensual"])
    orden = [(t, q) for t, q in uds.items() if q > 0]
    if orden:
        L += ["", "**Orden concreta** (participaciones enteras; lo fraccionable, en decimales):", "",
              "| Activo | Unidades | Importe |", "|---|---|---|"]
        for t, q in sorted(orden, key=lambda x: -x[1] * precios_[x[0]]):
            L.append(f"| {md(next(p['nombre'] for p in pos if p['ticker'] == t))} | {q:.6g} | {eur(q * precios_[t], base)} |")
        L.append(f"| Queda en efectivo | | {eur(sobra, base)} |")
    L += ["", "Related: [Riesgo](Riesgo.md) · [Tareas](Tareas.md) · [Reglas de inversión](Reglas%20de%20inversi%C3%B3n.md)", ""]
    escribir(os.path.join(v.dir_cartera, "Cartera.md"), "\n".join(L))
    if not quiet:
        print(f"  Cartera: {eur(total, base)} ({pct(pyg / coste if coste else 0, 1, True)})")
    return pos, total


# ===================================================================== riesgo
def cmd_riesgo(v, cfg, pos=None, total=None):
    if pos is None:
        pos, total, _ = estado_cartera(v, cfg)
    base = "€" if cfg["moneda"] == "EUR" else cfg["moneda"]
    bench = en_moneda(v, precios(v, cfg["benchmark"]), cfg["moneda"])
    series = [p["serie"] for p in pos] + [bench]
    fechas, P = alinear(series)
    fechas, P = fechas[-756:], P[-756:]  # 3 años
    R = P[1:] / P[:-1] - 1
    w = np.array([p["peso"] for p in pos])
    w = w / w.sum() if w.sum() else w
    rp = (R[:, :-1] * w).sum(axis=1)
    rb = R[:, -1]
    valor = np.r_[1, np.cumprod(1 + rp)]
    m = metricas(valor, fechas, cfg["libre_riesgo"])
    beta = float(np.cov(rp, rb)[0, 1] / np.var(rb, ddof=1)) if np.var(rb) > 0 else float("nan")
    corr = np.corrcoef(R[:, :-1].T) if len(pos) > 1 else np.array([[1.0]])
    cov = np.cov(R[:, :-1].T) * DIAS_ANIO if len(pos) > 1 else np.array([[R[:, 0].var() * DIAS_ANIO]])
    var_p = float(w @ cov @ w)
    contrib = w * (cov @ w) / var_p if var_p > 0 else w
    graf = os.path.join(v.dir_cartera, "graficos")
    vb = np.r_[1, np.cumprod(1 + rb)]
    escribir(os.path.join(graf, "riesgo_curva.svg"),
             svg_lineas(fechas, [("Cartera actual (pesos de hoy)", valor), (f"Índice {cfg['benchmark']}", vb)],
                        "Cómo habría ido la cartera actual en 3 años", formato=lambda x: f"{x:.2f}"))
    escribir(os.path.join(graf, "riesgo_dd.svg"), svg_drawdown(fechas, m["dd"], "Caídas desde máximos"))
    hoy = date.today().isoformat()
    L = ["---", 'title: "Riesgo"', f"date: {hoy}", "tags: [cuanta, riesgo]", "tipo: riesgo",
         f"volatilidad: {m['vol']:.4f}", f"max_drawdown: {m['maxdd']:.4f}", f"sharpe: {m['sharpe']:.3f}",
         f"beta: {beta:.3f}", "generado_por: cuanta", "---", "", "# Riesgo de la cartera", "",
         f"Calculado con los pesos de hoy sobre los últimos 3 años ({str(fechas[0])} → {str(fechas[-1])}), en {cfg['moneda']}.", "",
         "| Métrica | Cartera | Qué significa |", "|---|---|---|",
         f"| Rentabilidad anual (CAGR) | {pct(m['cagr'], 1, True)} | Lo que habría crecido al año |",
         f"| Volatilidad anual | {pct(m['vol'])} | Cuánto se mueve; ~2/3 de los años, dentro de ±1 vol |",
         f"| Sharpe | {num(m['sharpe'])} | Rentabilidad por unidad de riesgo (>1 bueno) |",
         f"| Sortino | {num(m['sortino'])} | Igual, pero solo penaliza las caídas |",
         f"| Máxima caída | {pct(m['maxdd'])} | Peor momento desde un máximo |",
         f"| VaR 95 % (1 día) | {pct(m['var95'])} ≈ {eur(m['var95'] * total, base)} | 1 de cada 20 días se pierde al menos esto |",
         f"| CVaR 95 % (1 día) | {pct(m['cvar95'])} ≈ {eur(m['cvar95'] * total, base)} | Pérdida media en esos días malos |",
         f"| Beta vs {cfg['benchmark']} | {num(beta)} | 1 = se mueve como el índice |", "",
         "![Curva](graficos/riesgo_curva.svg)", "", "![Caídas](graficos/riesgo_dd.svg)", "",
         "## Contribución al riesgo", "", "Qué parte del riesgo total aporta cada posición (diversificar es que no lo aporte solo una).", "",
         "| Activo | Peso | Contribución al riesgo |", "|---|---|---|"]
    for p, wi, ci in sorted(zip(pos, w, contrib), key=lambda x: -x[2]):
        L.append(f"| {md(p['nombre'])} | {pct(wi)} | {pct(ci)}{' ' if ci > 0.5 else ''} |")
    if len(pos) > 1:
        L += ["", "## Correlaciones (3 años, diarias)", "", "| | " + " | ".join(p["ticker"] for p in pos) + " |",
              "|---|" + "---|" * len(pos)]
        for i, p in enumerate(pos):
            L.append(f"| **{p['ticker']}** | " + " | ".join(num(corr[i, j]) for j in range(len(pos))) + " |")
    L += ["", "> [!NOTE]", "> Pasado ≠ futuro. Estas cifras describen el comportamiento histórico, no predicen.", "",
          "Related: [Cartera](Cartera.md) · [Tareas](Tareas.md)", ""]
    escribir(os.path.join(v.dir_cartera, "Riesgo.md"), "\n".join(L))
    print(f"  Riesgo: vol {pct(m['vol'])}, caída máx {pct(m['maxdd'])}, Sharpe {num(m['sharpe'])}")
    m["corr"], m["beta"], m["contrib"] = corr, beta, contrib
    return m


# ===================================================================== backtests
def cmd_backtest(v, cfg, spec, quiet=False):
    res = backtest(v, spec, cfg)
    m, mb = res["m"], res["mb"]
    nombre = spec.get("id") or f"{spec['estrategia']} {'-'.join(spec['activos'])}"
    archivo = slug(nombre) + " (backtest)"
    graf = os.path.join(v.dir_bt, "graficos")
    escribir(os.path.join(graf, archivo + ".svg"),
             svg_lineas(res["fechas"], [(nombre, res["valor"]), (f"{res['bench_t']} (comprar y mantener)", res["bench"])],
                        "Crecimiento de 1 (escala logarítmica)", formato=lambda x: f"{x:.1f}×"))
    escribir(os.path.join(graf, archivo + "_dd.svg"), svg_drawdown(res["fechas"], m["dd"], "Caídas desde máximos"))
    f0, f1 = str(res["fechas"][0]), str(res["fechas"][-1])
    pesos = ""
    if res["ultimos_pesos"] is not None:
        pesos = ", ".join(f"{t} {pct(w, 0)}" for t, w in zip(res["tickers"], res["ultimos_pesos"]) if w > 0.001)
    hoy = date.today().isoformat()
    params = {k: v_ for k, v_ in spec.items() if k not in ("id",)}
    gana = m["sharpe"] > mb["sharpe"]
    L = ["---", f'title: "{nombre}"', f"date: {hoy}", "tags: [cuanta, backtest]", "tipo: backtest",
         f"estrategia: {spec['estrategia']}", f"activos: [{', '.join(tickers_de(spec))}]", f"desde: {f0}", f"hasta: {f1}",
         f"cagr: {m['cagr']:.4f}", f"volatilidad: {m['vol']:.4f}", f"sharpe: {m['sharpe']:.3f}",
         f"max_drawdown: {m['maxdd']:.4f}", f"calmar: {m['calmar']:.3f}", f"bate_indice: {str(gana).lower()}",
         "robustez: __ROB__",
         "generado_por: cuanta", "---", "", f"# {nombre}", "",
         f"**{ESTRATEGIAS[spec['estrategia']]}**", "",
         f"Periodo {f0} → {f1} ({num(m['anios'], 1)} años). Costes de {pct(cfg['coste_operacion'], 2)} por operación. "
         "Las señales se calculan al cierre y se ejecutan al cierre del día siguiente.", "",
         "| Métrica | Estrategia | " + res["bench_t"] + " |", "|---|---|---|",
         f"| Rentabilidad anual (CAGR) | **{pct(m['cagr'], 1, True)}** | {pct(mb['cagr'], 1, True)} |",
         f"| Rentabilidad total | {pct(m['total'], 0, True)} | {pct(mb['total'], 0, True)} |",
         f"| Volatilidad | {pct(m['vol'])} | {pct(mb['vol'])} |",
         f"| Sharpe | **{num(m['sharpe'])}** | {num(mb['sharpe'])} |",
         f"| Sortino | {num(m['sortino'])} | {num(mb['sortino'])} |",
         f"| Máxima caída | **{pct(m['maxdd'])}** | {pct(mb['maxdd'])} |",
         f"| Calmar | {num(m['calmar'])} | {num(mb['calmar'])} |",
         f"| Meses positivos | {pct(m['meses_pos'], 0)} | {pct(mb['meses_pos'], 0)} |",
         f"| Rotación anual | {pct(m['rotacion'], 0)} | — |", "",
         f"![Curva]({urllib.parse.quote('graficos/' + archivo + '.svg')})", "",
         f"![Caídas]({urllib.parse.quote('graficos/' + archivo + '_dd.svg')})", "",
         "## Año a año", "", "| Año | Estrategia | " + res["bench_t"] + " |", "|---|---|---|"]
    for y in sorted(m["por_anio"], reverse=True):
        L.append(f"| {y} | {pct(m['por_anio'][y], 1, True)} | {pct(mb['por_anio'].get(y), 1, True)} |")
    mx, mxb = AN.metricas_extra(res["valor"], res["fechas"]), AN.metricas_extra(res["bench"], res["fechas"])
    escribir(os.path.join(graf, archivo + "_meses.svg"),
             AN.svg_mapa_calor(AN.retornos_mes_a_mes(res["valor"], res["fechas"]), "Rentabilidad mes a mes (%)"))
    L += ["", "## Métricas avanzadas", "", f"| Métrica | Estrategia | {res['bench_t']} | Qué mide |", "|---|---|---|---|",
          f"| Omega | {num(mx['omega'])} | {num(mxb['omega'])} | Suma de ganancias / suma de pérdidas diarias |",
          f"| Tail ratio | {num(mx['tail_ratio'])} | {num(mxb['tail_ratio'])} | Días muy buenos vs muy malos (>1 mejor) |",
          f"| Ulcer index | {pct(mx['ulcer'])} | {pct(mxb['ulcer'])} | Profundidad y duración de las caídas |",
          f"| Recovery factor | {num(mx['recovery'])} | {num(mxb['recovery'])} | Ganancia total / peor caída |",
          f"| Asimetría | {num(mx['asimetria'])} | {num(mxb['asimetria'])} | <0: sustos grandes y alegrías pequeñas |",
          f"| Curtosis | {num(mx['curtosis'], 1)} | {num(mxb['curtosis'], 1)} | >3: colas gordas |",
          f"| Mejor / peor mes | {pct(mx['mejor_mes'], 1, True)} / {pct(mx['peor_mes'], 1, True)} | {pct(mxb['mejor_mes'], 1, True)} / {pct(mxb['peor_mes'], 1, True)} | |",
          f"| Días ganadores | {pct(mx['dias_ganadores'], 0)} | {pct(mxb['dias_ganadores'], 0)} | |",
          f"| Racha bajo el máximo | {mx['dias_bajo_agua_max']} días | {mxb['dias_bajo_agua_max']} días | Lo más largo sin marcar máximo |",
          "", f"![Mes a mes]({urllib.parse.quote('graficos/' + archivo + '_meses.svg')})"]
    rob_lineas, rob = seccion_robustez(v, cfg, spec, res, archivo)
    res["robustez"] = rob
    L += rob_lineas
    L += ["", "## Posición actual de la estrategia", "", pesos or "—", "",
          "## Parámetros", "", "```json", json.dumps(params, ensure_ascii=False), "```", "",
          "> [!WARNING]", "> Un backtest no es una garantía: ver [Backtest no es garantía](../50%20Investigaci%C3%B3n/Backtest%20no%20es%20garant%C3%ADa.md).", "",
          "Related: [Backtests](INDEX.md) · [Estrategias](../20%20Estrategias/INDEX.md)", ""]
    escribir(os.path.join(v.dir_bt, archivo + ".md"), "\n".join(L).replace("__ROB__", rob["nivel"]))
    if not quiet:
        print(f"  {nombre}: CAGR {pct(m['cagr'], 1, True)}, Sharpe {num(m['sharpe'])}, caída máx {pct(m['maxdd'])}")
    return archivo, nombre, res


def indice_backtests(v, filas):
    L = ["---", 'title: "Backtests"', "tags: [cuanta, indice]", "---", "", "# Backtests", "",
         "Generados por `cuanta.py`. Tabla filtrable: [Backtests.base](Backtests.base). Ordenados por Sharpe.", "",
         "| Estrategia | Periodo | CAGR | Volatilidad | Sharpe | Caída máx | Robustez | Sharpe deflactado |", "|---|---|---|---|---|---|---|---|"]
    probados, rf = [], filas[0][2].get("rf", 0.0) if filas else 0.0
    for _, _, res in filas:
        probados.append(res["m"]["sharpe"])
        probados += res.get("sharpes_variantes", [])
    for archivo, nombre, res in sorted(filas, key=lambda x: -x[2]["m"]["sharpe"]):
        m = res["m"]
        dsr, sr0 = AN.sharpe_deflactado(res["valor"], probados, rf)
        rob = res.get("robustez", {})
        L.append(f"| {link(nombre, archivo + '.md')} | {str(res['fechas'][0])[:4]}–{str(res['fechas'][-1])[:4]} | "
                 f"{pct(m['cagr'], 1, True)} | {pct(m['vol'])} | {num(m['sharpe'])} | {pct(m['maxdd'])} | "
                 f"{rob.get('icono', '')} {rob.get('nivel', '')} | {pct(dsr, 0)} |")
    L += ["", f"> [!NOTE] Sharpe deflactado: {len(probados)} variantes probadas",
          f"> Si pruebas muchas estrategias, alguna sale bien por suerte. Con {len(probados)} pruebas, el Sharpe que cabe esperar "
          f"por azar es ≈ {num(sr0)}. La columna dice la probabilidad de que cada estrategia supere ese listón de verdad "
          "(Bailey y López de Prado, 2014). Por encima del 95 % es una señal seria; por debajo del 50 %, probablemente suerte."]
    L += ["", "Related: [Estrategias](../20%20Estrategias/INDEX.md) · [Inicio](../INICIO.md)", ""]
    escribir(os.path.join(v.dir_bt, "INDEX.md"), "\n".join(L))
    base = os.path.join(v.dir_bt, "Backtests.base")
    if "robustez" not in leer(base):
        escribir(base, """filters:
  and:
    - 'tipo == "backtest"'
views:
  - type: table
    name: Por Sharpe
    order:
      - file.name
      - estrategia
      - cagr
      - volatilidad
      - sharpe
      - max_drawdown
      - bate_indice
      - robustez
    sort:
      - property: sharpe
        direction: DESC
""")


# ===================================================================== tareas
def proxima_fecha(dia):
    hoy = date.today()
    d = min(dia, 28)
    f = hoy.replace(day=d)
    if f < hoy:
        f = (hoy.replace(day=1) + timedelta(days=32)).replace(day=d)
    return f


def cmd_tareas(v, cfg, pos=None, total=None, extra=None):
    if pos is None:
        pos, total, _ = estado_cartera(v, cfg)
    base = "€" if cfg["moneda"] == "EUR" else cfg["moneda"]
    hoy = date.today()
    T = []  # (fecha, prioridad, texto)
    for t, nombre, delta, precio in plan_rebalanceo(pos, total, cfg["banda_rebalanceo"]):
        T.append((hoy, "", f"Rebalanceo: {'comprar' if delta > 0 else 'vender'} {eur(abs(delta), base)} de {nombre} (≈ {abs(delta) / precio:.4g} uds.)"))
    fa = proxima_fecha(int(cfg["dia_aportacion"]))
    ap = plan_aportacion(pos, total, cfg["aportacion_mensual"])
    reparto = ", ".join(f"{next(p['nombre'] for p in pos if p['ticker'] == t)} {eur(x, base)}" for t, x in sorted(ap.items(), key=lambda x: -x[1]))
    T.append((fa, "", f"Aportación mensual {eur(cfg['aportacion_mensual'], base)}: {reparto}"))
    for p in pos:
        if not math.isnan(p["sma200"]) and p["precio"] < p["sma200"]:
            T.append((hoy, "", f"Revisar {p['nombre']}: bajo su media de 200 días ({pct(p['precio'] / p['sma200'] - 1, 1, True)}). Señal informativa; aplica tus reglas."))
        caida = p["precio"] / p["max52"] - 1
        if caida <= -cfg["alerta_caida"]:
            T.append((hoy, "", f"Alerta {p['nombre']}: {pct(caida)} desde su máximo de 52 semanas."))
    fin_mes = (hoy.replace(day=1) + timedelta(days=32)).replace(day=1)
    T.append((fin_mes, "", "Revisión mensual: leer Cartera, Riesgo y el informe de gastos; apuntar 1 decisión en el diario"))
    if os.path.isdir(v.dir_fin):
        mes = hoy.strftime("%Y-%m")
        if not os.path.exists(os.path.join(v.dir_fin, "Meses", f"{mes}.md")):
            T.append((hoy + timedelta(days=3), "", "Finanzas personales: exportar CSV del banco e importar (finanzas.py importar && informe)"))
    viejo = [f for f in os.listdir(v.dir_bt) if f.endswith(".md") and f != "INDEX.md" and
             time.time() - os.path.getmtime(os.path.join(v.dir_bt, f)) > 30 * 86400] if os.path.isdir(v.dir_bt) else []
    if viejo:
        T.append((hoy, "", f"Re-ejecutar backtests ({len(viejo)} con más de 30 días)"))
    T += extra or []

    ruta = os.path.join(v.dir_cartera, "Tareas.md")
    previo = leer(ruta)
    ini, fin = "<!-- cuanta:mis-tareas -->", "<!-- /cuanta:mis-tareas -->"
    mias = previo.split(ini)[1].split(fin)[0].strip() if ini in previo and fin in previo else "- [ ] "
    grupos = [("Hoy", lambda f: f <= hoy), ("Esta semana", lambda f: hoy < f <= hoy + timedelta(days=7)),
              ("Más adelante", lambda f: f > hoy + timedelta(days=7))]
    L = ["---", 'title: "Tareas"', f"date: {hoy.isoformat()}", "tags: [cuanta, tareas]", "tipo: tareas",
         f"pendientes: {len(T)}", "generado_por: cuanta", "---", "", "# Tareas de inversión", "",
         "Las genera `cuanta.py tareas` a partir de tu cartera, tus reglas y el calendario. "
         "Formato compatible con el plugin Tasks (fecha, prioridad).", ""]
    for titulo, cond in grupos:
        sel = sorted([t for t in T if cond(t[0])], key=lambda t: (t[0], t[1]))
        if not sel:
            continue
        L += [f"## {titulo}", ""]
        for f, prio, texto in sel:
            L.append(f"- [ ] {md(texto)} {prio} {f.isoformat()} #cuanta")
        L.append("")
    L += ["## Mis tareas (no se borran al regenerar)", "", ini, mias, fin, "",
          "Related: [Cartera](Cartera.md) · [Riesgo](Riesgo.md) · [Reglas de inversión](Reglas%20de%20inversi%C3%B3n.md)", ""]
    escribir(ruta, "\n".join(L))
    print(f"  Tareas: {len(T)} generadas")
    return T


# ===================================================================== robustez de backtests
PARAMS_ROBUSTEZ = {"tendencia": ("sma", [50, 100, 150, 200, 250, 300]),
                   "momentum_dual": ("meses", [3, 6, 9, 12]),
                   "rotacion": ("meses", [3, 6, 9, 12]),
                   "volatilidad_inversa": ("ventana", [21, 63, 126, 252])}


def seccion_robustez(v, cfg, spec, res, archivo):
    """¿El resultado depende de la suerte del periodo o del parámetro elegido?"""
    rf = cfg.get("libre_riesgo", 0.0)
    a, b = AN.mitades(res["valor"], res["fechas"], metricas, rf)
    ab, bb = AN.mitades(res["bench"], res["fechas"], metricas, rf)
    h = len(res["fechas"]) // 2
    L = ["", "## Robustez", "",
         "Un buen backtest debe aguantar fuera del periodo en que se diseñó y no depender de un parámetro mágico.", "",
         f"| Periodo | Estrategia CAGR | Sharpe | Caída máx | {res['bench_t']} Sharpe |", "|---|---|---|---|---|",
         f"| 1.ª mitad ({str(res['fechas'][0])[:4]}–{str(res['fechas'][h])[:4]}) | {pct(a['cagr'], 1, True)} | {num(a['sharpe'])} | {pct(a['maxdd'])} | {num(ab['sharpe'])} |",
         f"| 2.ª mitad ({str(res['fechas'][h])[:4]}–{str(res['fechas'][-1])[:4]}) | {pct(b['cagr'], 1, True)} | {num(b['sharpe'])} | {pct(b['maxdd'])} | {num(bb['sharpe'])} |"]
    puntos = 0
    if b["sharpe"] >= 0.6 * a["sharpe"] and b["sharpe"] > 0:
        puntos += 1
    if b["sharpe"] >= bb["sharpe"] - 0.05:
        puntos += 1
    rs = AN.rolling_sharpe(res["valor"])
    rsb = AN.rolling_sharpe(res["bench"])
    if rs is not None:
        gana = float((rs > rsb).mean())
        L += ["", f"Sharpe a 3 años móvil: entre **{num(float(rs.min()))}** y **{num(float(rs.max()))}**; "
                  f"supera al índice el **{pct(gana, 0)}** del tiempo."]
        if gana >= 0.5:
            puntos += 1
    sens = None
    if spec["estrategia"] in PARAMS_ROBUSTEZ:
        clave, valores = PARAMS_ROBUSTEZ[spec["estrategia"]]
        actual = spec.get(clave, {"sma": 200, "meses": 12, "ventana": 63}[clave])
        sh = []
        for val in valores:
            s2 = dict(spec, **{clave: val})
            try:
                sh.append(backtest(v, s2, cfg)["m"]["sharpe"])
            except Exception:
                sh.append(float("nan"))
        sh_ok = [x for x in sh if not math.isnan(x)]
        if sh_ok:
            sens = (min(sh_ok), max(sh_ok))
            escribir(os.path.join(v.dir_bt, "graficos", archivo + "_param.svg"),
                     AN.svg_barras_param([str(x) for x in valores], [0 if math.isnan(x) else x for x in sh],
                                         f"Sharpe según el parámetro «{clave}» (amarillo = el elegido)",
                                         marcado=str(actual)))
            L += ["", f"![Sensibilidad]({urllib.parse.quote('graficos/' + archivo + '_param.svg')})", "",
                  f"Con «{clave}» entre {valores[0]} y {valores[-1]} el Sharpe va de {num(sens[0])} a {num(sens[1])}."]
            if sens[0] > 0.6 * sens[1]:
                puntos += 1
            res["sharpes_variantes"] = sh_ok
    else:
        puntos += 1
    psr = AN.sharpe_probabilistico(res["valor"], 0.0, rf)
    L += ["", f"**Sharpe probabilístico:** {pct(psr, 0)} de probabilidad de que el Sharpe real sea mayor que 0 "
              "(corrige por asimetría y colas; Bailey y López de Prado)."]
    nivel = ["baja", "baja", "media", "alta", "alta"][min(puntos, 4)]
    icono = {"alta": "", "media": "", "baja": ""}[nivel]
    L += ["", f"> [!NOTE] Robustez {icono} {nivel}",
          "> Puntúa: aguanta en la 2.ª mitad, iguala al índice fuera de muestra, gana en ventanas de 3 años y no depende del parámetro."]
    return L, {"nivel": nivel, "icono": icono, "is": a, "oos": b, "sens": sens, "psr": psr}


# ===================================================================== señales y régimen
def cmd_senales(v, cfg, resultados, pos=None):
    hoy = date.today().isoformat()
    L = ["---", 'title: "Señales"', f"date: {hoy}", "tags: [cuanta, senales]", "tipo: senales", "generado_por: cuanta",
         "---", "", "# Señales", "",
         "Qué dice hoy cada regla: el régimen del mercado y la posición que tomaría cada estrategia probada. "
         "Son reglas mecánicas, no consejos: decide con tus [Reglas de inversión](Reglas%20de%20inversi%C3%B3n.md).", "",
         "## Régimen de mercado", "", "| Índice | Estado | vs SMA200 | Volatilidad 1 mes | Percentil vol. 5 años | Caída 52 sem. | 12 meses |",
         "|---|---|---|---|---|---|---|"]
    regs = {}
    for t in cfg.get("indices_regimen", ["SPY"]):
        try:
            s = precios(v, t)
            r = AN.regimen(s.precio)
            regs[t] = r
            L.append(f"| **{t}** | {r['icono']} {r['estado']} | {pct(r['dist_sma200'], 1, True)} | {pct(r['vol1m'])} | "
                     f"{pct(r['pct_vol'], 0)} | {pct(r['dd_52s'])} | {pct(r['mom12'], 1, True)} |")
        except Exception as e:
            L.append(f"| {t} | sin datos ({md(e)}) | | | | | |")
    L += ["", "> [!TIP] Cómo leerlo",
          "> sobre su media de 200 días y volatilidad normal · sobre la media pero volátil · bajo la media · bajo la media, caída >15 % y volatilidad extrema.", "",
          "## Posición de cada estrategia", "", "| Estrategia | Robustez | Posición hoy | ¿Cambió este mes? | Decidida |", "|---|---|---|---|---|"]
    tareas, cambios = [], []
    for archivo, nombre, res in resultados:
        w, wp = res.get("ultimos_pesos"), res.get("pesos_previos")
        if w is None:
            continue
        pos_txt = ", ".join(f"{t} {pct(x, 0)}" for t, x in zip(res["tickers"], w) if x > 0.001)
        cambio = wp is not None and float(np.abs(w - wp).sum()) > 0.02
        if cambio:
            antes = ", ".join(f"{t} {pct(x, 0)}" for t, x in zip(res["tickers"], wp) if x > 0.001)
            cambios.append((nombre, antes, pos_txt))
            tareas.append((date.today(), "", f"Señal: «{nombre}» cambió de posición ({antes} → {pos_txt}). Revisar si aplica a tu cartera"))
        rob = res.get("robustez", {})
        L.append(f"| {link(nombre, '../30 Backtests/' + archivo + '.md')} | {rob.get('icono', '')} {rob.get('nivel', '—')} | "
                 f"{pos_txt} | {'sí' if cambio else '—'} | {res.get('fecha_decision', '')} |")
    if pos:
        L += ["", "## Tus activos", "", "Indicadores clásicos (fórmulas de la librería open source «ta»). Informativos: ninguno predice solo.", "",
              "| Activo | vs SMA200 | Momentum 12-1 | RSI 14 | MACD | Lectura |", "|---|---|---|---|---|---|"]
        for p in pos:
            pr = p["serie"].precio
            if len(pr) < 260:
                continue
            r14, mh = AN.rsi(pr[-300:]), AN.macd_hist(pr[-400:])
            mom = pr[-22] / pr[-253] - 1
            sma = p["precio"] / p["sma200"] - 1
            lect = []
            if r14 > 70:
                lect.append("sobrecomprado")
            elif r14 < 30:
                lect.append("sobrevendido")
            lect.append("tendencia ↗" if sma > 0 and mom > 0 else ("tendencia ↘" if sma < 0 and mom < 0 else "mixto"))
            L.append(f"| {md(p['nombre'])} | {pct(sma, 1, True)} | {pct(mom, 1, True)} | {num(r14, 0)} | {'▲' if mh > 0 else '▼'} | {', '.join(lect)} |")
    L += ["", "Related: [Cartera](Cartera.md) · [Backtests](../30%20Backtests/INDEX.md)", ""]
    escribir(os.path.join(v.dir_cartera, "Señales.md"), "\n".join(L))
    print(f"  Señales: {len(cambios)} cambios de posición; régimen " +
          ", ".join(f"{t} {r['icono']}" for t, r in regs.items()))
    return regs, cambios, tareas


# ===================================================================== proyección
def serie_cartera(v, cfg, pos):
    """Valor diario de la cartera con los pesos objetivo (o actuales) sobre la historia común."""
    fechas, P = alinear([p["serie"] for p in pos])
    w = np.array([p["objetivo"] or p["peso"] for p in pos])
    w = w / w.sum()
    return fechas, P, w


def cmd_proyeccion(v, cfg, pos, total):
    base = "€" if cfg["moneda"] == "EUR" else cfg["moneda"]
    fechas, P, w = serie_cartera(v, cfg, pos)
    rm = AN.retornos_mensuales(fechas, P) @ w
    anios = int(cfg.get("horizonte_anios", 25))
    objetivo = float(cfg.get("gasto_anual_objetivo", 0)) * 25 or None
    V = AN.montecarlo(rm, total, cfg["aportacion_mensual"], anios, inflacion=cfg.get("inflacion", 0.025),
                      crecimiento_aporte=cfg.get("crecimiento_aportacion", 0.0))
    s = AN.resumen_mc(V, objetivo)
    fmt = lambda x: f"{x / 1000:,.0f} k".replace(",", ".")
    escribir(os.path.join(v.dir_cartera, "graficos", "proyeccion.svg"),
             AN.svg_abanico(np.arange(V.shape[1]), s, f"Patrimonio en € de hoy · {len(V):,} simulaciones".replace(",", "."),
                            objetivo, fmt=fmt))
    hoy = date.today().isoformat()
    aportado = total + sum(cfg["aportacion_mensual"] * (1 + cfg.get("crecimiento_aportacion", 0)) ** (m // 12) for m in range(anios * 12))
    filas = []
    for a in (5, 10, 15, 20, 25, 30, 40):
        if a <= anios:
            i = a * 12
            filas.append(f"| {a} años | {eur(s['p10'][i], base)} | **{eur(s['p50'][i], base)}** | {eur(s['p90'][i], base)} |")
    hist = len(rm) / 12
    L = ["---", 'title: "Proyección"', f"date: {hoy}", "tags: [cuanta, proyeccion]", "tipo: proyeccion",
         f"horizonte: {anios}", f"mediana_final: {s['p50'][-1]:.0f}",
         f"prob_objetivo: {s.get('prob_objetivo', 0):.3f}", "generado_por: cuanta", "---", "", "# Proyección", "",
         f"¿A dónde puede llegar la cartera en {anios} años aportando {eur(cfg['aportacion_mensual'], base)}/mes "
         f"(+{pct(cfg.get('crecimiento_aportacion', 0), 0)} al año)? 5.000 futuros posibles construidos remuestreando "
         f"por bloques de 6 meses los **{num(hist, 1)} años** de historia real de tus activos con los pesos objetivo. "
         f"Cifras en euros de hoy (inflación {pct(cfg.get('inflacion', 0.025), 1)}).", "",
         f"![Proyección](graficos/proyeccion.svg)", "",
         "| Horizonte | Escenario malo (10 %) | Mediana | Escenario bueno (90 %) |", "|---|---|---|---|"] + filas
    if objetivo:
        meses = s.get("meses_mediana")
        cuando = f"en unos **{num(meses / 12, 1)} años** (mediana)" if meses is not None else f"en menos de la mitad de los escenarios dentro de {anios} años"
        L += ["", f"> [!TIP] Objetivo de libertad financiera: {eur(objetivo, base)}",
              f"> Es 25 × tu gasto anual objetivo ({eur(cfg['gasto_anual_objetivo'], base)}, regla del 4 %). "
              f"Probabilidad de alcanzarlo en {anios} años: **{pct(s['prob_objetivo'], 0)}**. Se alcanza {cuando}."]
    L += ["", f"Dinero que habrás puesto tú (nominal): {eur(aportado, base)}. Caída máxima típica por el camino: {pct(s['dd_mediana'])}.", "",
          "## Qué mueve la aguja", "",
          "- **Aportación**: cambia `aportacion_mensual` en `_datos/config.json` y vuelve a ejecutar.",
          "- **Tiempo**: cada 5 años extra suelen pesar más que cualquier optimización.",
          "- **Costes**: un 1 % anual de comisiones se come ~20 % del resultado a 25 años.", "",
          "> [!WARNING]",
          f"> El futuro no tiene por qué parecerse a estos {num(hist, 1)} años. Si la historia común es corta (cripto, ETFs recientes), "
          "el abanico es demasiado optimista o pesimista. Es un escenario, no una promesa.", "",
          "Related: [Cartera](Cartera.md) · [Interés compuesto](../50%20Investigaci%C3%B3n/Inter%C3%A9s%20compuesto.md)", ""]
    escribir(os.path.join(v.dir_cartera, "Proyección.md"), "\n".join(L))
    print(f"  Proyección: mediana a {anios} años {eur(s['p50'][-1], base)}"
          + (f", prob. objetivo {pct(s['prob_objetivo'], 0)}" if objetivo else ""))
    return s, objetivo


# ===================================================================== optimización
def cmd_optimizar(v, cfg, pos, total):
    base = "€" if cfg["moneda"] == "EUR" else cfg["moneda"]
    fechas, P = alinear([p["serie"] for p in pos])
    fechas, P = fechas[-1260:], P[-1260:]  # 5 años
    R = P[1:] / P[:-1] - 1
    mu = R.mean(axis=0) * DIAS_ANIO
    S, intensidad = AN.ledoit_wolf(R)
    S = S * DIAS_ANIO
    w_hrp, orden_hrp = AN.hrp(S)
    rf = cfg.get("libre_riesgo", 0.0)
    tope = float(cfg.get("tope_peso", 0.6))
    k = len(pos)
    carteras = [("Actual", np.array([p["peso"] for p in pos]), "#9a9a9a"),
                ("Objetivo", np.array([p["objetivo"] for p in pos]), "#e0c33b"),
                ("Partes iguales", np.ones(k) / k, "#d65db1"),
                ("Mínima varianza", AN.min_varianza(S, tope), "#5ad1ff"),
                ("Paridad de riesgo", AN.paridad_riesgo(S), "#3ee6a8"),
                ("HRP (jerárquica)", w_hrp, "#f2c14e"),
                ("Sharpe prudente", AN.max_sharpe(mu, S, tope, rf), "#8b7bff")]
    carteras = [(n, w / w.sum(), c) for n, w, c in carteras if w.sum() > 0]
    st = [(n, w, c, AN.stats_cartera(w, mu, S, rf)) for n, w, c in carteras]
    vol, ret = AN.frontera(mu, S)
    escribir(os.path.join(v.dir_cartera, "graficos", "frontera.svg"),
             AN.svg_frontera(vol, ret, [(n, s["vol"], s["ret"], c) for n, w, c, s in st],
                             "Riesgo y rentabilidad (5 años) · puntos = 3.000 carteras al azar"))
    hoy = date.today().isoformat()
    L = ["---", 'title: "Optimización"', f"date: {hoy}", "tags: [cuanta, optimizacion]", "tipo: optimizacion",
         "generado_por: cuanta", "---", "", "# Optimización de la cartera", "",
         f"Con tus mismos activos, ¿qué pesos habrían dado menos riesgo o más rentabilidad por riesgo? "
         f"Últimos 5 años ({str(fechas[0])} → {str(fechas[-1])}), covarianza Ledoit-Wolf (contracción óptima {pct(intensidad, 0)}) y tope de {pct(tope, 0)} por activo.", "",
         "![Frontera](graficos/frontera.svg)", "",
         "| Cartera | Rentab. anual | Volatilidad | Sharpe | " + " | ".join(p["ticker"] for p in pos) + " |",
         "|---|---|---|---|" + "---|" * k]
    for n, w, c, s in st:
        L.append(f"| **{n}** | {pct(s['ret'], 1, True)} | {pct(s['vol'])} | {num(s['sharpe'])} | " + " | ".join(pct(x, 0) for x in w) + " |")
    obj = next(s for n, w, c, s in st if n == "Objetivo")
    mejor = max(st, key=lambda x: x[3]["sharpe"])
    L += ["", "## Lectura", "",
          f"- Tu **objetivo** tiene Sharpe {num(obj['sharpe'])} con volatilidad {pct(obj['vol'])}.",
          f"- **Paridad de riesgo** reparte el riesgo a partes iguales: es la más estable de un periodo a otro.",
          f"- **HRP** (López de Prado) agrupa los activos que se mueven juntos ({' → '.join(pos[i]['ticker'] for i in orden_hrp)}) "
          "y reparte el riesgo entre grupos; no necesita invertir la covarianza, así que es robusta con pocos datos.",
          f"- **Sharpe prudente** busca la mejor rentabilidad por riesgo, pero con los retornos esperados contraídos a la media "
          "(los históricos son muy ruidosos), así que no siempre gana en esta tabla histórica: es a propósito.",
          f"- La de mejor Sharpe en estos 5 años es **{mejor[0]}** ({num(mejor[3]['sharpe'])}). Que gane en el pasado no dice que gane en el futuro.", "",
          "> [!WARNING]",
          "> Optimizar sobre el pasado sobreajusta. Úsalo para entender tu cartera (qué activo aporta riesgo), "
          "no para cambiar pesos cada mes. Las decisiones, según tus [Reglas de inversión](Reglas%20de%20inversi%C3%B3n.md).", "",
          "Related: [Riesgo](Riesgo.md) · [Cartera](Cartera.md)", ""]
    escribir(os.path.join(v.dir_cartera, "Optimización.md"), "\n".join(L))
    print(f"  Optimización: objetivo Sharpe {num(obj['sharpe'])}; paridad de riesgo "
          f"{num(next(s for n, w, c, s in st if n == 'Paridad de riesgo')['sharpe'])}")
    return st


# ===================================================================== operaciones
def cmd_operar(v, cfg, a):
    ruta_ops = os.path.join(v.datos, "operaciones.csv")
    r = AN.registrar_operacion(ruta_ops, v.cartera_csv, a.tipo, a.ticker, a.cantidad, a.precio, a.comision or 0.0,
                               a.nota or "", a.fecha, a.nombre, a.clase)
    base = "€" if cfg["moneda"] == "EUR" else cfg["moneda"]
    titulo = f"{r['fecha']} {a.tipo} {a.ticker}"
    ruta = os.path.join(v.dir_cartera, "Operaciones", slug(titulo) + ".md")
    n = 2
    while os.path.exists(ruta):
        ruta = os.path.join(v.dir_cartera, "Operaciones", slug(titulo) + f" ({n}).md")
        n += 1
    L = ["---", f'title: "{titulo}"', f"date: {r['fecha']}", "tags: [trading, operacion]", "tipo: operacion",
         f"fecha: {r['fecha']}", f"activo: {a.ticker}", f"direccion: {'compra' if a.tipo == 'comprar' else 'venta'}",
         "estrategia: ", f"entrada: {a.precio}", "stop: ", "salida: ", "riesgo_eur: ",
         "resultado_eur: __RES__",
         f'leccion: "{md(a.nota or "")}"', "generado_por: cuanta", "---", "", f"# {titulo}", "",
         f"- **{a.tipo.capitalize()}** {a.cantidad:g} × {a.ticker} a {a.precio:g} (comisión {a.comision or 0:g}).",
         f"- Posición después: {r['cantidad_final']:g} uds., coste medio {r['coste_medio']:g}."]
    if a.tipo == "vender":
        _, ventas = AN.lotes_fifo(AN.leer_operaciones(ruta_ops))
        vf = ventas[-1]
        r["realizado"] = vf["resultado"]
        L.append(f"- Resultado fiscal (FIFO, el método de Hacienda): **{eur(vf['resultado'], base, True)}** "
                 f"(transmisión {eur(vf['transmision'], base)} − adquisición {eur(vf['adquisicion'], base)}).")
        if vf["dos_meses"]:
            L.append("- Pérdida con recompra en ±2 meses: no computa este año (regla de los dos meses).")
    L += ["", "## Antes de entrar", "- Tesis (por qué):", "- ¿Cumple mis reglas? sí/no", "", "## Después", "- Qué pasó:",
          "- Qué haría distinto:", "", "Related: [Operaciones](INDEX.md) · [Cartera](../Cartera.md)", ""]
    escribir(ruta, "\n".join(L).replace("__RES__", f"{r['realizado']:.2f}" if a.tipo == "vender" else ""))
    # índice de operaciones
    ops = AN.leer_operaciones(ruta_ops)
    I = ["---", 'title: "Operaciones"', f"date: {date.today().isoformat()}", "tags: [indice, trading]", "---", "", "# Operaciones", "",
         "Se registran con `cuanta.py operar comprar|vender TICKER CANTIDAD PRECIO`: actualiza `_datos/cartera.csv` "
         "(coste medio) y crea una nota por operación. Tabla: [Diario de trading.base](../Diario%20de%20trading.base).", "",
         "| Fecha | Tipo | Activo | Cantidad | Precio |", "|---|---|---|---|---|"]
    for o in reversed(ops[-50:]):
        I.append(f"| {o['fecha']} | {o['tipo']} | {o['ticker']} | {o['cantidad']} | {o['precio']} |")
    I += ["", "Related: [Reglas de inversión](../Reglas%20de%20inversi%C3%B3n.md)", ""]
    escribir(os.path.join(v.dir_cartera, "Operaciones", "INDEX.md"), "\n".join(I))
    print(f"  {titulo}: posición {r['cantidad_final']:g} uds." + (f", realizado {eur(r['realizado'], base, True)}" if a.tipo == "vender" else ""))


def ejecutar_scripts_vault(v):
    for s in ("mapa.py",):
        ruta = os.path.join(v.raiz, ".scripts", s)
        if os.path.exists(ruta):
            import subprocess
            r = subprocess.run([sys.executable, ruta, "--no-abrir"], capture_output=True, text=True)
            print("  " + (r.stdout.strip() or r.stderr.strip()[-200:]))


# ===================================================================== fiscalidad (España)
def cmd_fiscal(v, cfg, pos):
    """Ganancias y pérdidas realizadas por año (FIFO), plusvalías latentes y estimación del IRPF del ahorro."""
    base = "€" if cfg["moneda"] == "EUR" else cfg["moneda"]
    ops = AN.leer_operaciones(os.path.join(v.datos, "operaciones.csv"))
    lotes, ventas = AN.lotes_fifo(ops)
    hoy = date.today()
    anio = hoy.year
    L = ["---", 'title: "Fiscalidad"', f"date: {hoy.isoformat()}", "tags: [cuanta, fiscalidad]", "tipo: fiscalidad",
         "generado_por: cuanta", "---", "", "# Fiscalidad", "",
         "Ganancias y pérdidas patrimoniales con el método **FIFO** (las primeras participaciones que compraste son las "
         "primeras que vendes, art. 37.2 LIRPF), a partir de las operaciones registradas con `cuanta.py operar`.", ""]
    por_anio = {}
    for x in ventas:
        y = int(x["fecha"][:4])
        d = por_anio.setdefault(y, {"g": 0.0, "p": 0.0, "bloq": 0.0, "n": 0})
        d["n"] += 1
        if x["resultado"] >= 0:
            d["g"] += x["resultado"]
        elif x["dos_meses"]:
            d["bloq"] += x["resultado"]
        else:
            d["p"] += x["resultado"]
    if por_anio:
        L += ["## Realizado por año", "", "| Año | Ventas | Ganancias | Pérdidas | Pérdidas aplazadas (2 meses) | Neto | IRPF ahorro estimado |",
              "|---|---|---|---|---|---|---|"]
        for y in sorted(por_anio, reverse=True):
            d = por_anio[y]
            neto = d["g"] + d["p"]
            L.append(f"| {y} | {d['n']} | {eur(d['g'], base)} | {eur(d['p'], base)} | {eur(d['bloq'], base)} | "
                     f"**{eur(neto, base, True)}** | {eur(AN.cuota_ahorro(max(neto, 0)), base)} |")
        L += ["", "## Ventas", "", "| Fecha | Activo | Cantidad | Transmisión | Adquisición (FIFO) | Resultado | Nota |", "|---|---|---|---|---|---|---|"]
        for x in sorted(ventas, key=lambda x: x["fecha"], reverse=True)[:40]:
            nota = "regla 2 meses" if x["dos_meses"] else ("faltan lotes" if x["sin_lotes"] else "")
            L.append(f"| {x['fecha']} | {x['ticker']} | {x['cantidad']:g} | {eur(x['transmision'], base)} | "
                     f"{eur(x['adquisicion'], base)} | {eur(x['resultado'], base, True)} | {nota} |")
    else:
        L += ["> [!NOTE] Aún no hay ventas registradas",
              "> Registra cada compra y venta con `cuanta.py operar comprar|vender TICKER CANTIDAD PRECIO --comision X`.", ""]
    # plusvalías latentes: lotes abiertos (o la cartera si aún no hay diario)
    L += ["", "## Plusvalías latentes (si vendieras hoy)", "", "| Activo | Unidades | Coste | Valor hoy | Latente |", "|---|---|---|---|---|"]
    tareas, perd_lat, gan_lat = [], 0.0, 0.0
    for p in pos:
        ls = lotes.get(p["ticker"])
        q, coste = (sum(l[1] for l in ls), sum(l[1] * l[2] for l in ls)) if ls else (p["cantidad"], p["coste"])
        if q <= 0:
            continue
        lat = q * p["precio"] - coste
        perd_lat += min(lat, 0)
        gan_lat += max(lat, 0)
        L.append(f"| {md(p['nombre'])} | {q:.6g} | {eur(coste, base)} | {eur(q * p['precio'], base)} | {eur(lat, base, True)} |")
    neto_anio = (por_anio.get(anio, {}).get("g", 0) + por_anio.get(anio, {}).get("p", 0))
    L += ["", f"Latente total: ganancias {eur(gan_lat, base)}, pérdidas {eur(perd_lat, base)}.", "",
          f"> [!TIP] Antes del 31 de diciembre",
          f"> Este año llevas {eur(neto_anio, base, True)} realizados. Si tienes ganancias realizadas y pérdidas latentes, vender lo que "
          "está en pérdidas compensa impuestos, pero **no recompres ese mismo valor en 2 meses** o la pérdida no computa. "
          "Pérdidas netas se compensan hasta 4 años y con hasta el 25 % de los rendimientos del capital (dividendos, intereses).", "",
          "## Tramos del ahorro usados", "", "| Base liquidable del ahorro | Tipo |", "|---|---|"]
    prev = 0
    for tope, tipo in AN.TRAMOS_AHORRO_ES:
        L.append(f"| {eur(prev, base)} – {'en adelante' if tope == float('inf') else eur(tope, base)} | {pct(tipo, 0)} |")
        prev = tope
    L += ["", "> [!WARNING]",
          "> Estimación orientativa con los tramos estatales+autonómicos generales del ahorro. No incluye dividendos, "
          "traspasos entre fondos (no tributan), cripto en otros exchanges ni tu situación personal. Confírmalo con tu asesor o con Renta Web.", "",
          "Related: [Operaciones](Operaciones/INDEX.md) · [Cartera](Cartera.md)", ""]
    escribir(os.path.join(v.dir_cartera, "Fiscalidad.md"), "\n".join(L))
    if hoy.month == 12 and gan_lat + neto_anio > 0 and perd_lat < 0:
        tareas.append((hoy + timedelta(days=2), "", f"Fiscalidad: tienes {eur(perd_lat, base)} en pérdidas latentes; revisa si compensar antes del 31/12 (sin recomprar en 2 meses)"))
    print(f"  Fiscalidad: {len(ventas)} ventas registradas; latente {eur(gan_lat + perd_lat, base, True)}")
    return tareas


# ===================================================================== CLI
def spec_desde_args(a):
    spec = {"estrategia": a.estrategia, "activos": [x.strip() for x in a.activos.split(",")]}
    for k in ("refugio", "cash", "rebal", "benchmark", "id"):
        if getattr(a, k, None):
            spec[k] = getattr(a, k)
    for k in ("sma", "meses", "ventana", "top"):
        if getattr(a, k, None) is not None:
            spec[k] = getattr(a, k)
    if a.pesos:
        spec["pesos"] = [float(x) for x in a.pesos.split(",")]
    return spec


def main(argv=None):
    p = argparse.ArgumentParser(prog="cuanta.py", description="Cuanta: gestor de inversiones cuantitativo en Obsidian")
    p.add_argument("--vault", help="Ruta del vault (se recuerda tras 'iniciar')")
    p.add_argument("--version", action="version", version=f"Cuanta {VERSION}")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("iniciar", help="Crea _datos/config.json y una cartera de ejemplo")
    sub.add_parser("todo", help="Cartera + riesgo + backtests de la config + tareas")
    sub.add_parser("cartera")
    sub.add_parser("riesgo")
    sub.add_parser("tareas")
    sub.add_parser("estrategias", help="Lista estrategias")
    sub.add_parser("senales", help="Régimen de mercado y posición de cada estrategia")
    sub.add_parser("proyeccion", help="Monte Carlo del patrimonio futuro")
    sub.add_parser("optimizar", help="Pesos alternativos: mínima varianza, paridad de riesgo, máximo Sharpe")
    sub.add_parser("fiscal", help="Ganancias realizadas (FIFO), plusvalías latentes y estimación del IRPF del ahorro")
    o = sub.add_parser("operar", help="Registrar una compra o venta")
    o.add_argument("tipo", choices=["comprar", "vender"])
    o.add_argument("ticker")
    o.add_argument("cantidad", type=float)
    o.add_argument("precio", type=float)
    o.add_argument("--comision", type=float)
    o.add_argument("--fecha")
    o.add_argument("--nota")
    o.add_argument("--nombre")
    o.add_argument("--clase")
    b = sub.add_parser("backtest", help="Backtest de una estrategia")
    b.add_argument("estrategia", choices=list(ESTRATEGIAS))
    b.add_argument("--activos", required=True)
    b.add_argument("--pesos")
    for k in ("refugio", "cash", "rebal", "benchmark", "id"):
        b.add_argument("--" + k)
    for k in ("sma", "meses", "ventana", "top"):
        b.add_argument("--" + k, type=int)
    a = p.parse_args(argv)
    v = resolver_vault(a.vault)
    if a.cmd == "iniciar":
        for c in v.iniciar():
            print("  creado", c)
        print(f"Vault: {v.raiz}")
        return
    if a.cmd == "estrategias":
        for k, d in ESTRATEGIAS.items():
            print(f"  {k:<22} {d}")
        return
    if not os.path.exists(v.config_json):
        v.iniciar()
    cfg = v.config()
    if a.cmd == "cartera":
        cmd_cartera(v, cfg)
    elif a.cmd == "riesgo":
        cmd_riesgo(v, cfg)
    elif a.cmd == "tareas":
        cmd_tareas(v, cfg)
    elif a.cmd == "backtest":
        cmd_backtest(v, cfg, spec_desde_args(a))
    elif a.cmd == "operar":
        cmd_operar(v, cfg, a)
        cmd_cartera(v, cfg)
    elif a.cmd == "fiscal":
        pos, total, _ = estado_cartera(v, cfg)
        cmd_fiscal(v, cfg, pos)
    elif a.cmd in ("proyeccion", "optimizar"):
        pos, total, _ = estado_cartera(v, cfg)
        (cmd_proyeccion if a.cmd == "proyeccion" else cmd_optimizar)(v, cfg, pos, total)
    elif a.cmd in ("todo", "senales"):
        pos, total = cmd_cartera(v, cfg, quiet=a.cmd != "todo")
        m_r = cmd_riesgo(v, cfg, pos, total)
        filas = []
        for spec in cfg.get("backtests", []):
            try:
                filas.append(cmd_backtest(v, cfg, spec, quiet=a.cmd != "todo"))
            except Exception as e:
                print(f"  {spec.get('id')}: {e}")
        if filas:
            indice_backtests(v, filas)
        regs, cambios, t_sen = cmd_senales(v, cfg, filas, pos)
        t_sen += cmd_fiscal(v, cfg, pos)
        if a.cmd == "senales":
            return
        proy, objetivo = cmd_proyeccion(v, cfg, pos, total)
        cmd_optimizar(v, cfg, pos, total)
        T = cmd_tareas(v, cfg, pos, total, t_sen)
        ejecutar_scripts_vault(v)
        print(f"Listo: {v.raiz}")


if __name__ == "__main__":
    main()
