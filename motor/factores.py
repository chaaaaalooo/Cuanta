"""Análisis de factores (la idea de alphalens): ¿ordena bien un factor los activos por lo que van a rendir?

Un factor es una matriz F (T, N) con una puntuación por activo y día, calculada solo con datos hasta
el cierre de t. Se compara con la rentabilidad de los h días siguientes:
- IC: correlación de rangos (Spearman) entre factor y rentabilidad futura, cada día. Su media, su
  t-estadístico y el IR (media/desviación) dicen si predice y con qué constancia.
- Cuantiles: rentabilidad media de los activos en cada cuantil del factor. Un factor útil sube de
  forma monótona del primero al último.
- Largo-corto: comprar el cuantil alto y vender el bajo cada día, sin costes.
- Rotación del cuantil alto: qué parte cambia de un día a otro (lo que costaría seguirlo).
Necesita bastantes activos para ser fiable: con menos de 10 las cifras son orientativas.
"""
import math

import numpy as np

from .estrategias import desviacion_movil, media_movil, retraso, rsi


def _rendimientos_log(cf):
    r = np.full_like(cf, np.nan)
    r[1:] = np.log(cf[1:] / cf[:-1])
    return r


FACTORES = {
    "momento_12_1": ("Momentum 12-1", "12-month return excluding the last month.",
                     lambda p: retraso(p.cf, 21) / retraso(p.cf, 252) - 1),
    "momento_6_1": ("Momentum 6-1", "6-month return excluding the last month.",
                    lambda p: retraso(p.cf, 21) / retraso(p.cf, 126) - 1),
    "reversion_1m": ("1-month reversal", "The biggest losers of the last month score highest.",
                     lambda p: -(p.cf / retraso(p.cf, 21) - 1)),
    "baja_volatilidad": ("Low volatility", "Lower 60-session volatility scores higher.",
                         lambda p: -desviacion_movil(_rendimientos_log(p.cf), 60)),
    "tendencia_200": ("Distance to 200-day average", "Price relative to its 200-session average.",
                      lambda p: p.cf / media_movil(p.cf, 200) - 1),
    "rsi_14": ("RSI 14 (contrarian)", "Lower RSI scores higher.", lambda p: -rsi(p.cf, 14)),
}


def _rangos(x):
    """Rangos 1..n por fila ignorando NaN (empates promediados)."""
    out = np.full_like(x, np.nan)
    for t in range(x.shape[0]):
        ok = ~np.isnan(x[t])
        v = x[t, ok]
        if len(v) < 2:
            continue
        orden = v.argsort(kind="mergesort")
        r = np.empty(len(v))
        r[orden] = np.arange(1, len(v) + 1)
        for val in np.unique(v[np.diff(np.sort(v), prepend=np.nan) == 0]) if len(v) != len(np.unique(v)) else []:
            m = v == val
            r[m] = r[m].mean()
        out[t, ok] = r
    return out


def analizar(panel, F, horizontes=(1, 5, 21), cuantiles=5, desde=0):
    F = np.asarray(F, float).copy()
    F[~panel.hay] = np.nan
    F[:desde] = np.nan
    cf = panel.cf
    validos = (~np.isnan(F)).sum(1)
    q = int(min(cuantiles, max(2, np.median(validos[validos > 0]) if (validos > 0).any() else 2)))
    rF = _rangos(F)
    out = {"activos_medios": float(validos[validos > 0].mean()) if (validos > 0).any() else 0.0, "cuantiles": q, "horizontes": {}}
    for h in horizontes:
        fut = np.full_like(cf, np.nan)
        fut[:-h] = cf[h:] / cf[:-h] - 1
        fut[np.isnan(F)] = np.nan
        rR = _rangos(np.where(np.isnan(F), np.nan, fut))
        ics, fechas_ic = [], []
        for t in range(panel.T):
            ok = ~np.isnan(rF[t]) & ~np.isnan(rR[t])
            if ok.sum() < 3:
                continue
            a, b = rF[t, ok], rR[t, ok]
            sa, sb = a.std(), b.std()
            if sa == 0 or sb == 0:
                continue
            ics.append(((a - a.mean()) * (b - b.mean())).mean() / (sa * sb))
            fechas_ic.append(panel.fechas[t])
        ic = np.array(ics)
        # cuantiles por fila
        medias = [[] for _ in range(q)]
        for t in range(panel.T):
            ok = ~np.isnan(rF[t]) & ~np.isnan(fut[t])
            n = ok.sum()
            if n < q:
                continue
            cuant = np.ceil(rF[t, ok] / n * q).astype(int).clip(1, q) - 1
            r = fut[t, ok]
            for k in range(q):
                if (cuant == k).any():
                    medias[k].append(r[cuant == k].mean())
        por_cuantil = [float(np.mean(m)) / h if m else None for m in medias]  # por vela
        n_ic = len(ic)
        out["horizontes"][h] = {
            "ic_medio": float(ic.mean()) if n_ic else None,
            "ic_desv": float(ic.std(ddof=1)) if n_ic > 1 else None,
            "ic_ir": float(ic.mean() / ic.std(ddof=1)) if n_ic > 1 and ic.std() > 0 else None,
            # los IC de horizontes solapados no son independientes: n efectivo = n / h
            "t_estadistico": float(ic.mean() / ic.std(ddof=1) * math.sqrt(n_ic / h)) if n_ic > 1 and ic.std() > 0 else None,
            "ic_positivo": float((ic > 0).mean()) if n_ic else None,
            "dias": n_ic,
            "por_cuantil": por_cuantil,
            "ic_fechas": fechas_ic,
            "ic": ic.tolist(),
        }
    # largo-corto diario y rotación del cuantil alto, con el horizonte de 1 vela
    r1 = np.full_like(cf, np.nan)
    r1[:-1] = cf[1:] / cf[:-1] - 1
    ls, rot, prev = np.zeros(panel.T), [], None
    for t in range(panel.T - 1):
        ok = ~np.isnan(rF[t]) & ~np.isnan(r1[t])
        n = ok.sum()
        if n < 2:
            prev = None
            continue
        idx = np.where(ok)[0]
        cuant = np.ceil(rF[t, ok] / n * q).astype(int).clip(1, q) - 1
        alto, bajo = idx[cuant == q - 1], idx[cuant == 0]
        if len(alto) and len(bajo):
            ls[t + 1] = r1[t, alto].mean() - r1[t, bajo].mean()
        s = set(alto.tolist())
        if prev is not None and s:
            rot.append(1 - len(s & prev) / len(s))
        prev = s
    out["largo_corto"] = np.cumprod(1 + ls).tolist()
    out["rotacion_alto"] = float(np.mean(rot)) if rot else None
    return out
