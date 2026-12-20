"""Proveedor Yahoo Finance: velas OHLCV (diarias e intradía) con caché local.

Fuente: API pública no oficial de gráficos de Yahoo Finance. Solo para uso personal y desarrollo:
un producto de pago debe usar un proveedor con licencia (ver motor/datos.py). Los precios diarios se ajustan
por dividendos y splits (factor adjclose/close aplicado a apertura, máximo, mínimo y cierre).
"""
import csv
import json
import os
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

VIGILAR_BASE = ["^GSPC", "^NDX", "^STOXX50E", "^IBEX", "EURUSD=X", "GC=F", "BTC-USD", "^VIX"]
INTERVALOS = {"1d": ("1d", None, 6 * 3600), "5m": ("5m", "5d", 300), "1h": ("60m", "1mo", 1800)}


def _slug(t):
    return re.sub(r"[^\w.\-^=]+", "_", t)


def _descargar(ticker, intervalo):
    iv, rango, _ = INTERVALOS[intervalo]
    q = f"interval={iv}&includePrePost=false&events=div%2Csplit&includeAdjustedClose=true"
    q += f"&range={rango}" if rango else f"&period1=0&period2={int(time.time())}"
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(ticker) + "?" + q
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (cuanta)"})
    with urllib.request.urlopen(req, timeout=25) as r:
        d = json.loads(r.read().decode())
    err = (d.get("chart") or {}).get("error")
    res = (d.get("chart") or {}).get("result")
    if err or not res:
        raise ValueError(f"No data for {ticker}")
    res = res[0]
    meta = res.get("meta", {})
    ts = res.get("timestamp") or []
    qd = (res.get("indicators", {}).get("quote") or [{}])[0]
    adj = ((res.get("indicators", {}).get("adjclose") or [{}])[0]).get("adjclose")
    off = meta.get("gmtoffset", 0)
    filas, vistos = [], {}
    for i, t in enumerate(ts):
        o, h, l, c, v = (qd.get(k, [None] * len(ts))[i] for k in ("open", "high", "low", "close", "volume"))
        if c is None or c <= 0:
            continue
        o = o if o and o > 0 else c
        h = h if h and h > 0 else max(o, c)
        l = l if l and l > 0 else min(o, c)
        f = adj[i] / c if (intervalo == "1d" and adj and adj[i]) else 1.0
        if intervalo == "1d":
            clave = datetime.fromtimestamp(t + off, tz=timezone.utc).date().isoformat()
        else:
            clave = datetime.fromtimestamp(t + off, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        vistos[clave] = (clave, round(o * f, 6), round(max(h, o, c) * f, 6), round(min(l, o, c) * f, 6), round(c * f, 6), int(v or 0))
    filas = sorted(vistos.values())
    info = {"moneda": meta.get("currency", ""), "nombre": meta.get("longName") or meta.get("shortName") or ticker,
            "mercado": meta.get("fullExchangeName") or meta.get("exchangeName", ""), "tipo": meta.get("instrumentType", ""),
            "precio": meta.get("regularMarketPrice"), "cierre_previo": meta.get("chartPreviousClose") if intervalo != "1d" else None,
            "zona": meta.get("exchangeTimezoneName", ""), "actualizado": int(time.time())}
    return filas, info


def ohlc(dir_cache, ticker, intervalo="1d", forzar=False):
    if intervalo not in INTERVALOS:
        raise ValueError("invalid interval")
    ticker = ticker.strip().upper()
    carpeta = os.path.join(dir_cache, "ohlc")
    os.makedirs(carpeta, exist_ok=True)
    base = os.path.join(carpeta, f"{_slug(ticker)}.{intervalo}")
    ruta, ruta_meta = base + ".csv", base + ".json"
    fresco = os.path.exists(ruta) and time.time() - os.path.getmtime(ruta) < INTERVALOS[intervalo][2]
    if forzar or not fresco:
        try:
            filas, info = _descargar(ticker, intervalo)
            with open(ruta, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["t", "o", "h", "l", "c", "v"])
                w.writerows(filas)
            with open(ruta_meta, "w", encoding="utf-8") as f:
                json.dump(info, f, ensure_ascii=False)
        except Exception:
            if not os.path.exists(ruta):
                raise
    with open(ruta, encoding="utf-8") as f:
        filas = list(csv.reader(f))[1:]
    info = json.load(open(ruta_meta, encoding="utf-8")) if os.path.exists(ruta_meta) else {}
    out = {"ticker": ticker, "intervalo": intervalo, **info, "t": [], "o": [], "h": [], "l": [], "c": [], "v": []}
    for r in filas:
        out["t"].append(r[0])
        for k, x in zip("ohlc", r[1:5]):
            out[k].append(float(x))
        out["v"].append(int(r[5]))
    if not out["t"]:
        raise ValueError(f"No data for {ticker}")
    return out


def resumen_ticker(dir_cache, ticker):
    """Último precio y variaciones para la lista de vigilancia."""
    try:
        d = ohlc(dir_cache, ticker, "1d")
    except Exception as e:
        return {"ticker": ticker, "error": str(e)}
    c = d["c"]
    def var(n):
        return c[-1] / c[-1 - n] - 1 if len(c) > n and c[-1 - n] else None
    return {"ticker": ticker, "nombre": d.get("nombre", ticker), "moneda": d.get("moneda", ""), "precio": c[-1],
            "fecha": d["t"][-1], "d1": var(1), "m1": var(21), "a1": var(252), "spark": c[-60:]}


def resumen_lista(dir_cache, tickers):
    with ThreadPoolExecutor(max_workers=6) as ex:
        return list(ex.map(lambda t: resumen_ticker(dir_cache, t), tickers))
